"""Auditoria D-1 das vendas do portal (/vendas/d1/).

A mesma esteira da Auditoria D-1 do Vivo GO (/auditoria-d1/), agora em cima das vendas lançadas
aqui: o gestor de D-1 (ou o SUPERADMIN) percorre as vendas do dia, marca conforme ou divergente e,
quando diverge, corrige a própria venda. Cada correção guarda o valor de antes; o vendedor é avisado
e pode contestar; contestação procedente desfaz a correção.

Tudo fica em três rastros: ``VerificacaoD1`` (a situação atual), ``LogD1`` (cada ação, com quem e
quando) e o ``RegistroAlteracao`` da venda (o mesmo histórico da edição pelo SUPERADMIN).

Serviços e produtos (02/01/2027): a venda que tem os dois aparece como a mesma venda, com uma conferência para cada
parte. Cada uma tem a situação, as correções, a reabertura e a contestação dela. CPF, data, loja e vendedor são da venda
inteira: corrigem-se em uma das partes, e a outra avisa onde foi.

Excluir no D-1 (venda inexistente, inelegível, duplicada) não apaga o item: marca ``d1_excluido`` e
ele sai das contas do Painel Diário e das Parciais.
"""
import logging
import re
import unicodedata
import uuid
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from . import slv

logger = logging.getLogger(__name__)
ZERO = Decimal('0')

# chave: rótulo, alvo ('produto' | 'servico' | 'item' = qualquer item | 'venda'), campos, exclui, ação
CORRECOES = {
    'VENDA_INEXISTENTE': ('Venda inexistente', 'item', [], True, 'EXCLUIR VENDA',
                          'A venda não existe: o item sai da conta.'),
    'MOVIMENTO_INELEGIVEL': ('Movimento inelegível', 'servico', ['penalidade'], True, 'EXCLUIR VENDA',
                             'Movimento não elegível à remuneração. Informe a penalidade.'),
    'DUPLICIDADE': ('Venda em duplicidade', 'item', [], True, 'EXCLUIR VENDA',
                    'O mesmo item foi lançado mais de uma vez: esta cópia sai da conta.'),
    'VALOR_INCORRETO': ('Valor incorreto', 'item', ['valor'], False, 'CORRIGIR RECEITA',
                        'O valor lançado não confere com o real.'),
    'PLANO_INCORRETO': ('Plano incorreto', 'servico', ['plano', 'valor?'], False, 'CORRIGIR PLANO',
                        'O plano lançado não é o plano ativado.'),
    'LINHA_INCORRETA': ('Linha incorreta', 'servico', ['linha'], False, 'ALTERAR Nº ACESSO',
                        'O número de acesso lançado está errado.'),
    'PRODUTO_INCORRETO': ('Produto incorreto', 'produto', ['produto'], False, 'CORRIGIR PRODUTO',
                          'O produto lançado não é o que foi faturado.'),
    'SERIAL_INCORRETO': ('Serial errado', 'produto', ['serial'], False, 'CORRIGIR SERIAL',
                         'O serial/IMEI lançado está errado.'),
    'DOCUMENTO_INCORRETO': ('Divergência cadastral', 'venda', ['documento'], False, 'CORRIGIR DOCUMENTO',
                            'CPF/CNPJ do cliente diferente do titular.'),
    'DATA_INCORRETA': ('Data incorreta', 'venda', ['data'], False, 'CORRIGIR DATA',
                       'A venda foi feita em outro dia.'),
    'LOJA_INCORRETA': ('Loja incorreta', 'venda', ['loja'], False, 'CORRIGIR LOJA',
                       'A venda é de outra loja.'),
    'VENDEDOR_INCORRETO': ('Vendedor incorreto', 'venda', ['vendedor'], False, 'CORRIGIR VENDEDOR',
                           'A venda é de outro vendedor.'),
}
ORDEM = list(CORRECOES)
SERVICOS, PRODUTOS = 'SERVICOS', 'PRODUTOS'
PARTES = {SERVICOS: 'Serviços', PRODUTOS: 'Produtos'}
INICIAL = {SERVICOS: 'S', PRODUTOS: 'P'}          # como começa a referência do item (S12, P34)
PENALIDADES = ['MD DE UP', 'MD DE BAIXA', 'MD DE ALTA', 'MESMO NUMERO', 'REALTA', 'PREMATURA DE UP',
               'ORDEM REEMITIDA', 'MD MIGRACAO', 'SUSPENSAO DE ALTA', 'INVERSÃO TITULARIDADE',
               'SUSPENSAO DE MIGRACAO', 'SUSPENSAO', 'PREMATURA DE MIGRACAO', 'SUSPENSAO DE UP', 'IP',
               'SEM ASSINATURA DIGITAL', 'REPROVADO', 'SVA NÃO REMUNERADO', 'FORA DA CARÊNCIA',
               'FIBRA CANCELADA', 'DOWNGRADE COM INCLUSÃO SVA', 'SVA NÃO ATIVADO']
OBS_MAXIMO = 1000


class D1Invalido(Exception):
    pass


def rotulo(tipo):
    return CORRECOES.get(tipo, (tipo,))[0]


def _nome(user):
    if not user:
        return ''
    return ((getattr(user, 'full_name', None) or user.get_full_name() or user.username or '').strip())[:200]


def _sem_acento(texto):
    texto = unicodedata.normalize('NFKD', str(texto or ''))
    return ''.join(c for c in texto if not unicodedata.combining(c)).upper().strip()


def _dinheiro(valor):
    if valor in (None, ''):
        return None
    if isinstance(valor, (int, float, Decimal)):
        return Decimal(str(valor)).quantize(Decimal('0.01'))
    txt = str(valor).replace('R$', '').replace(' ', '').strip()
    if ',' in txt and '.' in txt:
        txt = txt.replace('.', '').replace(',', '.')
    elif ',' in txt:
        txt = txt.replace(',', '.')
    try:
        return Decimal(txt).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError):
        return None


def brl(valor):
    if valor is None:
        return '—'
    v = Decimal(str(valor)).quantize(Decimal('0.01'))
    txt = f'{abs(v):,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
    return f'{"-" if v < 0 else ""}R$ {txt}'


# ---------------------------------------------------------------------------
# Receita da venda (o que entra no painel): produtos + serviços, sem os excluídos no D-1
# ---------------------------------------------------------------------------
def receita_venda(venda, parte=None):
    """A venda inteira ou só uma parte dela."""
    total = ZERO
    for p in venda.produtos.all() if parte != SERVICOS else ():
        if not p.d1_excluido:
            total += p.valor_total
    for s in venda.servicos.all() if parte != PRODUTOS else ():
        if not s.d1_excluido:
            total += s.valor_plano or ZERO
    return total


# ---------------------------------------------------------------------------
# As partes da venda e a situação de cada uma
# ---------------------------------------------------------------------------
def partes_da_venda(venda):
    """As partes que a venda tem, serviços primeiro. Venda sem item nenhum ainda passa pela conferência, numa parte só."""
    return [k for k, itens in ((SERVICOS, venda.servicos), (PRODUTOS, venda.produtos)) if itens.all()] or [SERVICOS]


def verificacoes_da_venda(venda):
    """{parte: VerificacaoD1} das partes já conferidas."""
    return {v.parte: v for v in venda.verificacoes_d1.all()}


def situacao(ver):
    """PENDENTE, CONFORME, DIVERGENTE ou CONTESTADA (correção desfeita)."""
    return 'PENDENTE' if ver is None else 'CONTESTADA' if ver.revertida else ver.status


def situacao_geral(situacoes):
    """A situação da venda a partir das partes: pendente enquanto faltar uma; depois, a que pede mais atenção."""
    return next((s for s in ('PENDENTE', 'DIVERGENTE', 'CONTESTADA') if s in situacoes), 'CONFORME')


def situacoes_da_venda(venda):
    """{parte: situação} de cada parte que a venda tem."""
    vers = verificacoes_da_venda(venda)
    return {p: situacao(vers.get(p)) for p in partes_da_venda(venda)}


# ---------------------------------------------------------------------------
# Alertas automáticos (o que a esteira mostra para o gestor olhar primeiro)
# ---------------------------------------------------------------------------
def documento_suspeito(doc):
    d = slv.so_digitos(doc)
    if len(d) not in (11, 14):
        return False
    if len(set(d)) == 1:
        return True
    return d in '0123456789012345678901234' or d in '9876543210987654321098765'


def indice_do_mes(vendas):
    """Índice das vendas do mês para os alertas que olham as outras vendas (mesmo doc, mesma linha…)."""
    idx = {'nomes_doc': defaultdict(set), 'linhas': defaultdict(list), 'seriais': defaultdict(list),
           'dup_servico': defaultdict(list), 'dup_produto': defaultdict(list)}
    for v in vendas:
        doc = slv.so_digitos(v.cliente_cpf)
        if doc and v.cliente_nome:
            idx['nomes_doc'][doc].add(_sem_acento(v.cliente_nome))
        dia = timezone.localtime(v.data_venda).date() if v.data_venda else None
        for s in v.servicos.all():
            if s.d1_excluido:
                continue
            linha = slv.so_digitos(s.numero_acesso)
            if linha:
                idx['linhas'][linha].append((v.pk, doc))
            chave = (dia, doc, s.tipo_servico, _sem_acento(s.plano_novo or s.servico), s.valor_plano, linha)
            idx['dup_servico'][chave].append((v.pk, s.pk))
        for p in v.produtos.all():
            if p.d1_excluido:
                continue
            serial = (p.serial or '').strip().upper()
            if serial:
                idx['seriais'][serial].append(v.pk)
            chave = (dia, doc, _sem_acento(p.nome_produto), p.valor_venda, serial)
            idx['dup_produto'][chave].append((v.pk, p.pk))
    return idx


def alertas(venda, idx):
    """[{nivel: alto|medio|baixo, txt, sugere, item}] da venda."""
    a = []
    doc = slv.so_digitos(venda.cliente_cpf)
    if not doc:
        a.append({'nivel': 'medio', 'txt': 'Venda sem CPF/CNPJ do cliente', 'sugere': 'DOCUMENTO_INCORRETO'})
    elif documento_suspeito(doc):
        a.append({'nivel': 'alto', 'txt': 'Documento fake: dígitos repetidos ou em sequência',
                  'sugere': 'DOCUMENTO_INCORRETO'})
    elif not slv.documento_valido(doc):
        a.append({'nivel': 'medio', 'txt': 'CPF/CNPJ com dígito verificador inválido', 'sugere': 'DOCUMENTO_INCORRETO'})
    if doc:
        outros = sorted(n for n in idx['nomes_doc'].get(doc, ()) if n and n != _sem_acento(venda.cliente_nome))
        if outros:
            a.append({'nivel': 'medio', 'txt': f'Documento lançado com outro nome no mês: {", ".join(outros[:3])}',
                      'sugere': 'DOCUMENTO_INCORRETO'})
    if venda.data_venda and venda.created_at:
        atraso = (timezone.localtime(venda.created_at).date() - timezone.localtime(venda.data_venda).date()).days
        if atraso >= 1:
            a.append({'nivel': 'baixo', 'txt': f'Lançada {atraso} dia(s) depois da data da venda',
                      'sugere': 'DATA_INCORRETA'})
    if venda.vendedor_id is None:
        a.append({'nivel': 'medio', 'txt': 'Venda sem vendedor', 'sugere': 'VENDEDOR_INCORRETO'})
    dia = timezone.localtime(venda.data_venda).date() if venda.data_venda else None
    for s in venda.servicos.all():
        if s.d1_excluido:
            continue
        item = f'S{s.pk}'
        nome = s.plano_novo or s.servico
        linha = slv.so_digitos(s.numero_acesso)
        if s.numero_fake or (linha and slv.numero_fake(linha)):
            a.append({'nivel': 'alto', 'txt': f'{nome}: número de acesso fictício', 'sugere': 'LINHA_INCORRETA',
                      'item': item})
        elif linha:
            outras = sorted({vid for vid, d in idx['linhas'].get(linha, []) if vid != venda.pk and d != doc})
            if outras:
                a.append({'nivel': 'medio', 'txt': f'{nome}: linha lançada para outro cliente em {len(outras)} venda(s)'
                          f' do mês (#{", #".join(map(str, outras[:4]))})', 'sugere': 'LINHA_INCORRETA', 'item': item})
        chave = (dia, doc, s.tipo_servico, _sem_acento(s.plano_novo or s.servico), s.valor_plano, linha)
        copias = idx['dup_servico'].get(chave, [])
        if len(copias) > 1 and copias[0] != (venda.pk, s.pk):
            a.append({'nivel': 'alto', 'txt': f'{nome}: mesmo serviço, cliente, plano e valor já lançado na venda '
                      f'#{copias[0][0]}', 'sugere': 'DUPLICIDADE', 'item': item})
        if (s.valor_plano or ZERO) == 0 and s.tipo_servico not in ('TROCA_SIMCARD', 'TROCA_TITULARIDADE', 'TROCA_NUMERO'):
            a.append({'nivel': 'baixo', 'txt': f'{nome}: receita zerada', 'sugere': 'VALOR_INCORRETO', 'item': item})
        if s.segmentacao == 'FIBRA' and s.tipo_servico == 'ALTA' and not s.numero_ordem:
            a.append({'nivel': 'medio', 'txt': f'{nome}: fibra sem número da ordem', 'item': item})
    for p in venda.produtos.all():
        if p.d1_excluido:
            continue
        item = f'P{p.pk}'
        serial = (p.serial or '').strip().upper()
        if p.categoria_slv == 'aparelho' and not serial and not p.prateleira_infinita:
            a.append({'nivel': 'medio', 'txt': f'{p.nome_produto}: aparelho sem IMEI/serial', 'sugere': 'SERIAL_INCORRETO',
                      'item': item})
        if serial:
            outras = sorted({vid for vid in idx['seriais'].get(serial, []) if vid != venda.pk})
            if outras:
                a.append({'nivel': 'alto', 'txt': f'{p.nome_produto}: serial também lançado na venda #{outras[0]}',
                          'sugere': 'SERIAL_INCORRETO', 'item': item})
        chave = (dia, doc, _sem_acento(p.nome_produto), p.valor_venda, serial)
        copias = idx['dup_produto'].get(chave, [])
        if len(copias) > 1 and copias[0] != (venda.pk, p.pk) and serial:
            a.append({'nivel': 'alto', 'txt': f'{p.nome_produto}: mesmo produto e serial já lançado na venda '
                      f'#{copias[0][0]}', 'sugere': 'DUPLICIDADE', 'item': item})
        if p.valor_editado and p.valor_calculado is not None and (p.valor_venda or ZERO) < p.valor_calculado:
            dif = p.valor_calculado - (p.valor_venda or ZERO)
            a.append({'nivel': 'medio', 'txt': f'{p.nome_produto}: valor final editado à mão, {brl(dif)} abaixo do '
                      'calculado', 'sugere': 'VALOR_INCORRETO', 'item': item})
        if (p.valor_venda or ZERO) == 0:
            a.append({'nivel': 'baixo', 'txt': f'{p.nome_produto}: valor zerado', 'sugere': 'VALOR_INCORRETO',
                      'item': item})
    return a


# ---------------------------------------------------------------------------
# Aplicar e desfazer correções
# ---------------------------------------------------------------------------
def _ser(valor):
    """Valor de campo para guardar no JSON (e voltar depois)."""
    if valor is None:
        return None
    if isinstance(valor, Decimal):
        return str(valor)
    if isinstance(valor, datetime):
        return valor.isoformat()
    return valor


def _des(campo, valor):
    if valor is None:
        return None
    if campo in ('valor_venda', 'valor_plano', 'delta'):
        return Decimal(str(valor))
    if campo == 'data_venda':
        return datetime.fromisoformat(valor)
    return valor


def _item(venda, ref):
    from .models import VendaProduto, VendaServico
    ref = str(ref or '')
    if ref[:1] == 'P' and ref[1:].isdigit():
        return VendaProduto.objects.filter(venda=venda, pk=int(ref[1:])).first()
    if ref[:1] == 'S' and ref[1:].isdigit():
        return VendaServico.objects.filter(venda=venda, pk=int(ref[1:])).first()
    return None


def _rotulo_item(obj):
    from .models import VendaProduto
    if obj is None:
        return 'Venda'
    if isinstance(obj, VendaProduto):
        return f'Produto: {obj.nome_produto}'
    return f'Serviço: {obj.plano_novo or obj.servico}'


ROTULOS_CAMPO = {
    'd1_excluido': 'Excluído no D-1', 'valor_venda': 'Valor de venda', 'valor_plano': 'Valor do plano',
    'delta': 'Delta', 'plano_id': 'Plano', 'plano_novo': 'Plano (texto)', 'segmentacao': 'Segmentação',
    'numero_acesso': 'Nº de acesso', 'nome_produto': 'Produto', 'serial': 'Serial', 'cliente_cpf': 'CPF/CNPJ',
    'data_venda': 'Data da venda', 'loja_id': 'Loja', 'pdv_nome': 'PDV (texto)', 'vendedor_id': 'Vendedor',
}


def _mudancas(venda, c, usuario, parte):
    """Lista de (objeto, campo, valor novo) de uma correção. Levanta D1Invalido com a mensagem para a tela."""
    from django.contrib.auth import get_user_model

    from users.models import Sector

    from .models import Plano, VendaProduto, VendaServico
    tipo = c.get('tipo')
    if tipo not in CORRECOES:
        raise D1Invalido('Escolha o tipo de correção.')
    rot, alvo, campos, exclui, _acao, _dica = CORRECOES[tipo]
    obj = None
    if alvo == 'venda':
        # A mesma informação corrigida nas duas partes se atropelaria na hora de desfazer.
        for outra in venda.verificacoes_d1.exclude(parte=parte).filter(revertida=False):
            if any(x.get('tipo') == tipo for x in outra.correcoes):
                raise D1Invalido(f'{rot}: já foi corrigida nesta venda, na conferência de {PARTES[outra.parte].lower()}. '
                                 'Para mudar de novo, reabra aquela conferência.')
    else:
        obj = _item(venda, c.get('item'))
        if obj is None:
            raise D1Invalido(f'{rot}: escolha o item da venda.')
        if alvo == 'produto' and not isinstance(obj, VendaProduto):
            raise D1Invalido(f'{rot}: vale só para produto.')
        if alvo == 'servico' and not isinstance(obj, VendaServico):
            raise D1Invalido(f'{rot}: vale só para serviço.')
        if str(c.get('item'))[:1] != INICIAL[parte]:
            outra = PRODUTOS if parte == SERVICOS else SERVICOS
            raise D1Invalido(f'{rot}: este item é da conferência de {PARTES[outra].lower()}.')
        if obj.d1_excluido and not exclui:
            raise D1Invalido(f'{rot}: o item já está excluído no D-1.')
    if 'penalidade' in campos and (c.get('penalidade') or '') not in PENALIDADES:
        raise D1Invalido(f'{rot}: escolha a penalidade.')
    if exclui:
        return obj, [(obj, 'd1_excluido', True)]
    if tipo == 'VALOR_INCORRETO':
        valor = _dinheiro(c.get('valor'))
        if valor is None or valor < 0:
            raise D1Invalido(f'{rot}: informe o valor correto.')
        if isinstance(obj, VendaProduto):
            return obj, [(obj, 'valor_venda', valor)]
        muda = [(obj, 'valor_plano', valor)]
        if obj.valor_anterior is not None or obj.delta is not None:
            muda.append((obj, 'delta', slv.delta(valor, obj.valor_anterior)))
        return obj, muda
    if tipo == 'PLANO_INCORRETO':
        plano = Plano.objects.filter(pk=c.get('plano') if str(c.get('plano') or '').isdigit() else None).first()
        if plano is None:
            raise D1Invalido(f'{rot}: escolha o plano correto.')
        valor = _dinheiro(c.get('valor'))
        valor = plano.valor if valor is None else valor
        muda = [(obj, 'plano_id', plano.pk), (obj, 'plano_novo', plano.nome[:200]),
                (obj, 'segmentacao', plano.segmentacao), (obj, 'valor_plano', valor)]
        if obj.valor_anterior is not None or obj.delta is not None:
            muda.append((obj, 'delta', slv.delta(valor, obj.valor_anterior)))
        return obj, muda
    if tipo == 'LINHA_INCORRETA':
        linha = slv.so_digitos(c.get('linha'))
        if len(linha) not in (10, 11):
            raise D1Invalido(f'{rot}: informe DDD + número.')
        return obj, [(obj, 'numero_acesso', linha)]
    if tipo == 'PRODUTO_INCORRETO':
        nome = (c.get('produto') or '').strip()[:200]
        if len(nome) < 2:
            raise D1Invalido(f'{rot}: informe o produto correto.')
        return obj, [(obj, 'nome_produto', nome)]
    if tipo == 'SERIAL_INCORRETO':
        serial = re.sub(r'\s+', '', c.get('serial') or '').upper()[:120]
        if len(serial) < 4:
            raise D1Invalido(f'{rot}: informe o serial/IMEI correto.')
        return obj, [(obj, 'serial', serial)]
    if tipo == 'DOCUMENTO_INCORRETO':
        doc = slv.so_digitos(c.get('documento'))
        if not slv.documento_valido(doc):
            raise D1Invalido(f'{rot}: CPF/CNPJ inválido.')
        return None, [(venda, 'cliente_cpf', doc)]
    if tipo == 'DATA_INCORRETA':
        try:
            dia = datetime.strptime(str(c.get('data') or ''), '%Y-%m-%d').date()
        except ValueError:
            raise D1Invalido(f'{rot}: informe a data correta.')
        if dia > timezone.localdate():
            raise D1Invalido(f'{rot}: a data não pode ser futura.')
        hora = timezone.localtime(venda.data_venda).time() if venda.data_venda else time(12, 0)
        return None, [(venda, 'data_venda', timezone.make_aware(datetime.combine(dia, hora)))]
    if tipo == 'LOJA_INCORRETA':
        loja = Sector.objects.filter(pk=c.get('loja') if str(c.get('loja') or '').isdigit() else None).first()
        if loja is None:
            raise D1Invalido(f'{rot}: escolha a loja correta.')
        return None, [(venda, 'loja_id', loja.pk), (venda, 'pdv_nome', loja.name[:120])]
    if tipo == 'VENDEDOR_INCORRETO':
        pk = c.get('vendedor')
        pessoa = get_user_model().objects.filter(pk=pk if str(pk or '').isdigit() else None).first()
        if pessoa is None:
            raise D1Invalido(f'{rot}: escolha o vendedor correto.')
        return None, [(venda, 'vendedor_id', pessoa.pk)]
    raise D1Invalido(f'{rot}: correção sem regra.')


def _rotulo_valor(campo, valor):
    from django.contrib.auth import get_user_model

    from users.models import Sector

    from .models import Plano
    if valor is None or valor == '':
        return ''
    if campo in ('valor_venda', 'valor_plano', 'delta'):
        return brl(Decimal(str(valor)))
    if campo == 'd1_excluido':
        return 'sim' if valor else 'não'
    if campo == 'data_venda':
        v = datetime.fromisoformat(valor) if isinstance(valor, str) else valor
        return timezone.localtime(v).strftime('%d/%m/%Y')
    if campo == 'plano_id':
        p = Plano.objects.filter(pk=valor).first()
        return p.nome if p else f'#{valor}'
    if campo == 'loja_id':
        s = Sector.objects.filter(pk=valor).first()
        return s.name if s else f'#{valor}'
    if campo == 'vendedor_id':
        u = get_user_model().objects.filter(pk=valor).first()
        return _nome(u) if u else f'#{valor}'
    if campo == 'cliente_cpf':
        return slv.formatar_cpf(valor)
    return str(valor)


def _gravar(venda, mudancas, usuario, motivo, lote):
    """Aplica [(obj, campo, valor)] e grava no histórico da venda. Devolve as mudanças com o antes."""
    from .models import VendaProduto
    feitas = []
    por_obj = defaultdict(list)
    for obj, campo, novo in mudancas:
        por_obj[id(obj)].append((obj, campo, novo))
    pdv = venda.pdv_nome or (venda.loja.name if venda.loja_id and venda.loja else '')
    extra = {'venda_id': venda.pk, 'motivo': motivo, 'lote': lote}
    for lista in por_obj.values():
        obj = lista[0][0]
        historico = []
        campos = []
        for _o, campo, novo in lista:
            antes = getattr(obj, campo)
            if _ser(antes) == _ser(novo):
                continue
            setattr(obj, campo, novo)
            campos.append(campo)
            ref = 'V' if obj is venda else (('P' if isinstance(obj, VendaProduto) else 'S') + str(obj.pk))
            feitas.append({'obj': ref, 'campo': campo, 'antes': _ser(antes), 'depois': _ser(novo)})
            historico.append((campo, ROTULOS_CAMPO.get(campo, campo), _rotulo_valor(campo, _ser(antes)),
                              _rotulo_valor(campo, _ser(novo))))
        if not campos:
            continue
        obj.save(update_fields=campos + (['updated_at'] if obj is venda else []))
        tipo = 'VENDA' if obj is venda else ('VENDA_PRODUTO' if isinstance(obj, VendaProduto) else 'VENDA_SERVICO')
        rot = f'Venda #{venda.pk}' + ('' if obj is venda else f' · {_rotulo_item(obj).lower()}')
        slv.registrar_alteracoes(tipo, obj, historico, usuario, pdv=pdv, rotulo=rot, extra=extra)
    return feitas


def _desfazer(venda, correcoes, usuario, motivo):
    """Volta cada campo ao valor de antes (do último para o primeiro)."""
    lote = uuid.uuid4().hex
    mudancas = []
    for c in reversed(correcoes):
        for m in reversed(c.get('mudancas', [])):
            obj = venda if m['obj'] == 'V' else _item(venda, m['obj'])
            if obj is None:
                continue
            mudancas.append((obj, m['campo'], _des(m['campo'], m['antes'])))
    return _gravar(venda, mudancas, usuario, motivo, lote)


def _log(venda_id, acao, usuario, texto='', detalhe=None, parte=''):
    """O texto começa pela parte: "Serviços: Valor incorreto…"."""
    from .models import LogD1
    texto = ': '.join(x for x in (PARTES.get(parte, ''), texto) if x)
    return LogD1.objects.create(venda_id=venda_id, acao=acao, texto=texto[:4000],
                                detalhe={**(detalhe or {}), **({'parte': parte} if parte else {})},
                                usuario=usuario, usuario_nome=_nome(usuario))


def _travar(venda_id):
    from .models import Venda
    return (Venda.objects.do_portal().select_for_update(of=('self',)).select_related('loja', 'vendedor')
            .prefetch_related('produtos', 'servicos').get(pk=venda_id))


def resumo_correcao(c):
    partes = [c.get('rotulo') or rotulo(c.get('tipo'))]
    if c.get('item_rotulo') and c.get('item_rotulo') != 'Venda':
        partes.append(c['item_rotulo'])
    detalhes = []
    for m in c.get('mudancas', []):
        if m['campo'] in ('plano_novo', 'segmentacao', 'pdv_nome', 'delta'):
            continue
        if m['campo'] == 'd1_excluido':
            detalhes.append('item excluído da conta')
            continue
        detalhes.append(f"{ROTULOS_CAMPO.get(m['campo'], m['campo'])}: {_rotulo_valor(m['campo'], m['antes']) or '—'}"
                        f" → {_rotulo_valor(m['campo'], m['depois']) or '—'}")
    if c.get('penalidade'):
        detalhes.append(f"penalidade {c['penalidade']}")
    return ' · '.join(partes) + (f" ({'; '.join(detalhes)})" if detalhes else '')


def _parte_pedida(parte):
    parte = str(parte or '').strip().upper()
    if parte and parte not in PARTES:
        raise D1Invalido('Escolha os serviços ou os produtos da venda.')
    return parte


def verificar(venda_id, usuario, status, correcoes=None, observacao='', parte=''):
    """Grava a conferência de uma parte da venda. Divergente aplica as correções e avisa o vendedor.

    Parte já conferida precisa ser reaberta antes (assim as correções antigas voltam primeiro). Sem dizer a parte (o aplicativo
    antigo), vale para todas as que faltam: cada correção vai para a parte do item dela, e a parte sem correção fica conforme.
    Devolve a lista das verificações gravadas.
    """
    parte = _parte_pedida(parte)
    correcoes = [c for c in correcoes or [] if isinstance(c, dict)]
    with transaction.atomic():
        venda = _travar(venda_id)
        tem, feitas = partes_da_venda(venda), verificacoes_da_venda(venda)
        if parte:
            if parte not in tem:
                raise D1Invalido(f'Esta venda não tem {PARTES[parte].lower()}.')
            return [_verificar_parte(venda_id, usuario, status, correcoes, observacao, parte)]
        faltam = [p for p in tem if p not in feitas]
        if len(faltam) < 2:
            return [_verificar_parte(venda_id, usuario, status, correcoes, observacao, (faltam or tem)[0])]
        por_parte = {p: [c for c in correcoes if str(c.get('item') or '')[:1] == INICIAL[p]] for p in faltam}
        por_parte[faltam[0]] += [c for c in correcoes if str(c.get('item') or '')[:1] not in INICIAL.values()]
        saida = []
        for p in faltam:
            conforme = status == 'DIVERGENTE' and correcoes and not por_parte[p]
            saida.append(_verificar_parte(venda_id, usuario, 'CONFORME' if conforme else status, por_parte[p],
                                          '' if conforme else observacao, p))
        return saida


def _verificar_parte(venda_id, usuario, status, correcoes, observacao, parte):
    from .models import VerificacaoD1
    observacao = (observacao or '').strip()[:OBS_MAXIMO]
    if status not in (VerificacaoD1.CONFORME, VerificacaoD1.DIVERGENTE):
        raise D1Invalido('Escolha conforme ou divergente.')
    if status == VerificacaoD1.DIVERGENTE and not correcoes and not observacao:
        raise D1Invalido('Divergente: escolha a correção (ou explique na observação).')
    if status == VerificacaoD1.CONFORME:
        correcoes = []
    with transaction.atomic():
        venda = _travar(venda_id)
        if VerificacaoD1.objects.filter(venda_id=venda.pk, parte=parte).exists():
            raise D1Invalido(f'{PARTES[parte]} desta venda já verificados. Reabra antes de verificar de novo.')
        receita_antes = receita_venda(venda, parte)
        lote = uuid.uuid4().hex
        aplicadas = []
        vistos = set()
        for c in correcoes:
            obj, mudancas = _mudancas(venda, c, usuario, parte)
            chave = (c.get('tipo'), c.get('item') or 'V')
            if chave in vistos:
                raise D1Invalido(f'{rotulo(c.get("tipo"))}: correção repetida.')
            vistos.add(chave)
            motivo = f'Auditoria D-1 · {rotulo(c["tipo"])}' + (f' ({c["penalidade"]})' if c.get('penalidade') else '')
            feitas = _gravar(venda, mudancas, usuario, motivo, lote)
            aplicadas.append({'tipo': c['tipo'], 'rotulo': rotulo(c['tipo']), 'acao': CORRECOES[c['tipo']][4],
                              'item': c.get('item') or 'V', 'item_rotulo': _rotulo_item(obj),
                              'penalidade': c.get('penalidade') or '', 'mudancas': feitas})
        venda = _travar(venda_id)
        receita_depois = receita_venda(venda, parte)
        ver = VerificacaoD1.objects.create(venda=venda, parte=parte, status=status, correcoes=aplicadas, observacao=observacao,
                                           receita_antes=receita_antes, receita_depois=receita_depois,
                                           verificado_por=usuario, verificado_em=timezone.now())
        texto = '; '.join(resumo_correcao(c) for c in aplicadas)
        _log(venda.pk, status, usuario, parte=parte, texto=(texto + (f' — {observacao}' if observacao else '')).strip(' —'),
             detalhe={'correcoes': aplicadas, 'receita_antes': str(receita_antes), 'receita_depois': str(receita_depois)})
        if status == VerificacaoD1.DIVERGENTE and aplicadas:
            transaction.on_commit(lambda: avisar_vendedor(ver.pk, usuario))
    return ver


def reabrir(venda_id, usuario, motivo='', parte=''):
    """Desfaz as correções da parte e a volta a pendente. Sem dizer a parte, todas as conferidas."""
    from .models import ContestacaoD1, VerificacaoD1
    with transaction.atomic():
        venda = _travar(venda_id)
        vers = VerificacaoD1.objects.filter(venda=venda)
        parte = _parte_pedida(parte)
        vers = list(vers.filter(parte=parte) if parte else vers)
        if not vers:
            raise D1Invalido(f'{PARTES[parte]} desta venda já pendentes.' if parte else 'A venda já está pendente.')
        if ContestacaoD1.objects.filter(verificacao__in=vers, status=ContestacaoD1.ABERTA).exists():
            raise D1Invalido('Há uma contestação aberta: decida a contestação antes de reabrir.')
        for ver in vers:
            desfeitas = []
            if ver.status == VerificacaoD1.DIVERGENTE and not ver.revertida:
                desfeitas = _desfazer(venda, ver.correcoes, usuario, f'Auditoria D-1 · reaberta{": " + motivo if motivo else ""}')
            ver.delete()
            _log(venda.pk, 'REABRIU', usuario, parte=ver.parte, texto=motivo or 'Voltou para pendente', detalhe={'desfeitas': desfeitas})
    return True


def contestar(verificacao_id, usuario, texto):
    """O vendedor (ou quem lançou) contesta o que o D-1 mudou. Uma contestação por verificação."""
    from .models import ContestacaoD1, VerificacaoD1
    texto = (texto or '').strip()
    if len(texto) < 10:
        raise D1Invalido('Explique o motivo da contestação (pelo menos 10 letras).')
    with transaction.atomic():
        ver = VerificacaoD1.objects.select_for_update().select_related('venda').filter(pk=verificacao_id).first()
        if ver is None:
            raise D1Invalido('Verificação não encontrada.')
        venda = ver.venda
        if usuario.pk not in (venda.vendedor_id, venda.created_by_id):
            raise D1Invalido('Só quem fez ou lançou a venda pode contestar.')
        if ver.status != VerificacaoD1.DIVERGENTE or not ver.correcoes or ver.revertida:
            raise D1Invalido('Esta venda não tem correção do D-1 para contestar.')
        if ver.contestacoes.exists():
            raise D1Invalido('Esta correção já foi contestada.')
        c = ContestacaoD1.objects.create(verificacao=ver, venda=venda, autor=usuario, texto=texto[:4000])
        _log(venda.pk, 'CONTESTOU', usuario, parte=ver.parte, texto=texto[:4000], detalhe={'contestacao': c.pk})
    return c


def decidir(contestacao_id, usuario, procedente, resposta=''):
    from .models import ContestacaoD1
    resposta = (resposta or '').strip()[:4000]
    if not procedente and len(resposta) < 5:
        raise D1Invalido('Improcedente: explique para o vendedor por que a correção fica.')
    with transaction.atomic():
        c = ContestacaoD1.objects.select_for_update().select_related('verificacao').filter(pk=contestacao_id).first()
        if c is None or c.status != ContestacaoD1.ABERTA:
            raise D1Invalido('Esta contestação já foi decidida.')
        ver = c.verificacao
        venda = _travar(c.venda_id)
        desfeitas = []
        if procedente:
            desfeitas = _desfazer(venda, ver.correcoes, usuario, f'Auditoria D-1 · contestação procedente'
                                  f'{": " + resposta if resposta else ""}')
            ver.revertida = True
            venda = _travar(c.venda_id)
            ver.receita_depois = receita_venda(venda, ver.parte)
            ver.save(update_fields=['revertida', 'receita_depois', 'atualizado_em'])
        c.status = ContestacaoD1.PROCEDENTE if procedente else ContestacaoD1.IMPROCEDENTE
        c.resposta = resposta
        c.decidido_por = usuario
        c.decidido_em = timezone.now()
        c.save(update_fields=['status', 'resposta', 'decidido_por', 'decidido_em'])
        _log(venda.pk, c.status, usuario, parte=ver.parte, texto=resposta, detalhe={'contestacao': c.pk, 'desfeitas': desfeitas})
        transaction.on_commit(lambda: avisar_decisao(c.pk))
    return c


# ---------------------------------------------------------------------------
# Avisos (sino do portal)
# ---------------------------------------------------------------------------
def _destinatarios(venda):
    """Quem fez a venda; sem vendedor, quem lançou."""
    return [venda.vendedor_id] if venda.vendedor_id else ([venda.created_by_id] if venda.created_by_id else [])


def avisar_vendedor(verificacao_id, autor=None):
    from django.urls import reverse

    from core.models import Notification

    from .models import VerificacaoD1
    ver = VerificacaoD1.objects.select_related('venda').filter(pk=verificacao_id).first()
    if ver is None:
        return 0
    venda = ver.venda
    texto = '\n'.join('• ' + resumo_correcao(c) for c in ver.correcoes)
    url = reverse('vendas:d1_minhas') + f'?venda={venda.pk}'
    n = 0
    for uid in _destinatarios(venda):
        if autor is not None and uid == autor.pk:
            continue
        Notification.objects.create(
            user_id=uid, title=f'Venda #{venda.pk}: {PARTES[ver.parte].lower()} alterados na auditoria D-1',
            message=(f'A auditoria D-1 alterou os {PARTES[ver.parte].lower()} da sua venda #{venda.pk} ({venda.cliente_nome or "sem cliente"}):\n{texto}'
                     '\n\nSe discordar, abra a venda e conteste.'),
            notification_type='SYSTEM', related_object_id=venda.pk, related_url=url)
        n += 1
    if n:
        _log(venda.pk, 'AVISOU', autor, parte=ver.parte, texto=f'{n} aviso(s) no portal', detalhe={'para': _destinatarios(venda)})
    return n


def avisar_decisao(contestacao_id):
    from django.urls import reverse

    from core.models import Notification

    from .models import ContestacaoD1
    c = ContestacaoD1.objects.select_related('venda').filter(pk=contestacao_id).first()
    if c is None or c.autor_id is None:
        return 0
    titulo = (f'Contestação da venda #{c.venda_id}: procedente' if c.status == ContestacaoD1.PROCEDENTE
              else f'Contestação da venda #{c.venda_id}: improcedente')
    corpo = ('A venda voltou ao que era antes da auditoria D-1.' if c.status == ContestacaoD1.PROCEDENTE
             else 'A correção do D-1 foi mantida.')
    if c.resposta:
        corpo += f'\n\nResposta do gestor: {c.resposta}'
    Notification.objects.create(user_id=c.autor_id, title=titulo, message=corpo, notification_type='SYSTEM',
                                related_object_id=c.venda_id,
                                related_url=reverse('vendas:d1_minhas') + f'?venda={c.venda_id}')
    return 1


# ---------------------------------------------------------------------------
# Leitura para a esteira
# ---------------------------------------------------------------------------
def vendas_entre(inicio, fim):
    from .models import Venda
    tz = timezone.get_current_timezone()
    a = timezone.make_aware(datetime.combine(inicio, time.min), tz)
    b = timezone.make_aware(datetime.combine(fim + timedelta(days=1), time.min), tz)
    return (Venda.objects.do_portal().filter(data_venda__gte=a, data_venda__lt=b)
            .select_related('loja', 'vendedor', 'created_by')
            .prefetch_related('produtos', 'servicos', 'pagamentos'))
