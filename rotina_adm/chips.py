"""Chips e Películas com os consultores (Visão Guardião, 09/12/2026).

Pedido: digitalizar o controle de chips e películas entregues aos consultores, ligando cada ICCID ou
serial ao vendedor responsável, e usar a conciliação SAP × Vivo GO da Visão SAP para achar sozinho as
divergências e o consultor que recebeu o item.

**De onde vem cada coisa**

- Entrega, transferência e devolução: a loja registra aqui (``ItemConsultor`` + ``MovimentoItemConsultor``).
- Divergências que a Visão SAP já guarda no Postgres (``auditoria_sap.LinhaAuditoria``, espelho da
  vw_auditoria_visao_geral): "VENDA NÃO ENCONTRADA NO VIVO GO" e "SERIAL ERRADO NO VIVO GO" (o serial
  foi faturado no SAP e não está numa venda do Vivo GO) e "VENDA NÃO ENCONTRADA NO SAP" (vendido no
  Vivo GO, com o vendedor, sem lançamento no SAP). Esse cruzamento roda em toda abertura da tela, sem
  consultar o SAP (``conferir(..., com_sap=False)``).
- Venda conciliada (o serial no Vivo GO e no SAP, com o vendedor e o CPF dele): o espelho do Postgres só
  guarda as linhas com erro, então a venda que bateu só existe na ``vw_conferencia_vendas_produtos`` do
  MySQL do SAP (a mesma que a Visão SAP lê). É lida na conferência completa: botão "Conferir com o SAP"
  ou sozinha, em segundo plano, quando a tela abre e a última conferência da loja tem mais de
  ``VALIDADE_CONFERENCIA``. Uma consulta só para a rede (~7 s para 90 dias de chips e películas).
- Estoque: a fotografia do /sap/estoque/ (MB52 + IQ09 da última carga, ``auditoria_sap.estoque``). Item
  entregue, sem venda e fora do estoque de todos os centros vira "Saiu do estoque do SAP sem venda".

**Serial comparável** (``chave_de``): a IQ09 guarda o ICCID sem o "89" do começo (18 dígitos; a venda e a
ZS103 trazem os 20) e a película às vezes vem com zeros à esquerda ("000220232620047745"). A chave tira
os dois.

**Película sem serial**: a película "de máquina" (Ovvi GShield) tem serial no SAP e no Vivo GO e entra
por serial; a de vidro só existe na MB52 por quantidade e a venda dela não traz serial nem vendedor.
Ela entra como lote por quantidade (descrição + quantidade), sem conciliação automática: a loja devolve,
transfere ou dá baixa como vendida.

As divergências automáticas são refeitas a cada conferência (somem sozinhas quando o Vivo GO ou o SAP
são corrigidos). A loja pode tratar uma divergência (vendido, devolvido ou continua com o consultor);
o motivo tratado não volta a ser marcado para aquele item.
"""
import logging
import re
import threading
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from django.core.cache import cache
from django.db import IntegrityError, close_old_connections, transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

VALIDADE_CONFERENCIA = timedelta(hours=2)   # a tela dispara a conferência completa quando passa disso
JANELA_MAXIMA = 180                         # dias de vendas lidas no máximo
MIN_CODIGO = 6
MAX_CODIGO = 40
MAX_POR_ENTREGA = 1000
TRAVA = 'rotina_adm:chips:conferindo:{}'
TEMPO_TRAVA = 15 * 60
ESPERA = 'rotina_adm:chips:sap-fora:{}'     # SAP fora do ar: a tela não tenta de novo por TEMPO_ESPERA
TEMPO_ESPERA = 10 * 60


class SapForaDoAr(RuntimeError):
    """Não deu para ler as vendas do SAP agora."""


# ── Códigos ────────────────────────────────────────────────────────────────
def normalizar(codigo):
    """O que o leitor manda (espaço, hífen, minúsculas) vira só letras e números, em maiúsculas."""
    return re.sub(r'[^0-9A-Z]', '', str(codigo or '').upper())[:MAX_CODIGO]


def chave_de(codigo):
    """Serial comparável entre a entrega, a venda do Vivo GO, a ZS103 e a IQ09."""
    c = normalizar(codigo)
    if c.isdigit() and len(c) in (19, 20) and c.startswith('8955'):
        c = c[2:]                    # ICCID: a IQ09 guarda sem o "89"
    return c.lstrip('0') or c


def parece_iccid(codigo):
    c = chave_de(codigo)
    return c.isdigit() and 17 <= len(c) <= 18 and c.startswith('55')


def ler_codigos(texto):
    """Os códigos bipados ou colados (um por linha, ou separados por espaço, vírgula ou ponto e vírgula),
    sem repetição e na ordem em que vieram."""
    vistos, saida = set(), []
    for parte in re.split(r'[\s,;]+', str(texto or '')):
        c = normalizar(parte)
        if not c:
            continue
        k = chave_de(c)
        if k in vistos:
            continue
        vistos.add(k)
        saida.append(c)
    return saida


def _sem_acento(texto):
    t = unicodedata.normalize('NFKD', str(texto or ''))
    return ' '.join(''.join(ch for ch in t if not unicodedata.combining(ch)).upper().split())


def _so_digitos(texto):
    return ''.join(ch for ch in str(texto or '') if ch.isdigit())


def nome_de(user):
    if user is None:
        return ''
    return (user.get_full_name() or user.username).strip()


def mesmo_vendedor(consultor, nome, cpf=''):
    """O vendedor da venda é o consultor? Pelo CPF quando os dois têm; senão pelo nome completo."""
    if consultor is None:
        return False
    cpf_venda, cpf_cons = _so_digitos(cpf), _so_digitos(getattr(consultor, 'cpf', ''))
    if len(cpf_venda) >= 11 and len(cpf_cons) >= 11:
        return cpf_venda[-11:].zfill(11) == cpf_cons[-11:].zfill(11)
    alvo = _sem_acento(nome)
    if not alvo:
        return False
    return alvo == _sem_acento(nome_de(consultor))


# ── Registro (entrega, transferência, devolução) ───────────────────────────
def _mov(item, acao, por, de=None, para=None, quantidade=None, observacao=''):
    from .models import MovimentoItemConsultor
    return MovimentoItemConsultor.objects.create(
        item=item, acao=acao, por=por if getattr(por, 'pk', None) else None, de=de, para=para,
        quantidade=item.quantidade if quantidade is None else quantidade, observacao=(observacao or '')[:2000])


# Como cada tipo aparece no plural/singular nas mensagens e no resumo (18/12/2026).
NOMES_TIPO = {'CHIP': ('chip', 'chips'), 'PELICULA': ('película', 'películas'), 'APARELHO': ('smartphone', 'smartphones'),
              'ELETRO': ('eletrônico', 'eletrônicos'), 'ACESSOR': ('acessório', 'acessórios'),
              'OUTRO': ('outro produto', 'outros produtos')}


# O que aparece no cartão "Entrega ao consultor": (tipo, nome, ícone, dica).
TIPOS_ENTREGA = [('CHIP', 'Chip', 'fa-sim-card', 'pelo ICCID'),
                 ('PELICULA', 'Película', 'fa-layer-group', 'com ou sem serial'),
                 ('APARELHO', 'Smartphone', 'fa-mobile-screen-button', 'pelo IMEI / serial'),
                 ('ELETRO', 'Eletrônico', 'fa-headphones', 'fone, relógio, caixa de som'),
                 ('ACESSOR', 'Acessório', 'fa-plug', 'capa, carregador, cabo'),
                 ('OUTRO', 'Outro produto', 'fa-box', 'o que mais a loja entregar')]


def nome_tipo(tipo, n=2):
    um, varios = NOMES_TIPO.get(tipo, ('item', 'itens'))
    return um if n == 1 else varios


def entregar(loja, consultor, tipo, texto, por, quando=None, observacao='', descricao=''):
    """Entrega os códigos bipados/colados ao consultor. Devolve {'entregues', 'recusados': [(código, por quê)]}.

    Já com outro consultor: recusa (use Transferir). Devolvido: volta a ser entregue (mesma linha, o histórico
    continua). Vendido: recusa. ``descricao`` (opcional) é o produto, ex.: "Galaxy A57 128GB" (vale para todos
    os códigos desta entrega; chip não usa).
    """
    from .models import ItemConsultor as I, MovimentoItemConsultor as M
    quando = quando or timezone.now()
    codigos = ler_codigos(texto)
    descricao = '' if tipo == I.CHIP else ' '.join(str(descricao or '').split())[:200]
    entregues, recusados = [], []
    if not codigos:
        return {'entregues': [], 'recusados': [('', 'Bipe ou cole ao menos um ICCID/serial.')]}
    if len(codigos) > MAX_POR_ENTREGA:
        return {'entregues': [], 'recusados': [('', f'No máximo {MAX_POR_ENTREGA} códigos por entrega.')]}
    existentes = {i.chave: i for i in I.objects.filter(loja=loja, chave__in=[chave_de(c) for c in codigos])
                  .select_related('consultor')}
    for codigo in codigos:
        chave = chave_de(codigo)
        if len(chave) < MIN_CODIGO:
            recusados.append((codigo, 'curto demais para ser ICCID/serial'))
            continue
        if tipo == I.CHIP and not parece_iccid(codigo):
            recusados.append((codigo, 'não parece um ICCID de chip (89 55…)'))
            continue
        if tipo != I.CHIP and parece_iccid(codigo):
            recusados.append((codigo, f'é um ICCID de chip, não {nome_tipo(tipo, 1)}'))
            continue
        item = existentes.get(chave)
        if item is not None:
            if item.situacao == I.VENDIDO:
                recusados.append((codigo, f'já vendido{" em " + item.venda_data.strftime("%d/%m") if item.venda_data else ""}'))
                continue
            if item.situacao in (I.COM_CONSULTOR, I.DIVERGENTE):
                if item.consultor_id == consultor.id:
                    recusados.append((codigo, 'já está com este consultor'))
                else:
                    recusados.append((codigo, f'está com {nome_de(item.consultor) or "outro consultor"}: use Transferir'))
                continue
            with transaction.atomic():      # devolvido: entrega de novo
                item.tipo, item.consultor, item.situacao, item.motivo, item.detalhe = tipo, consultor, I.COM_CONSULTOR, '', ''
                if descricao:
                    item.descricao = descricao
                item.entregue_em, item.entregue_por, item.observacao, item.tratado_motivo = quando, por, (observacao or '')[:2000], ''
                item.venda_id, item.venda_data, item.venda_vendedor, item.venda_nf, item.conferido_em = '', None, '', '', None
                item.save()
                _mov(item, M.ENTREGA, por, para=consultor, observacao=observacao)
            entregues.append(item)
            continue
        try:
            with transaction.atomic():
                item = I.objects.create(loja=loja, tipo=tipo, codigo=codigo, chave=chave, consultor=consultor,
                                        descricao=descricao, entregue_em=quando, entregue_por=por,
                                        observacao=(observacao or '')[:2000])
                _mov(item, M.ENTREGA, por, para=consultor, observacao=observacao)
        except IntegrityError:              # outra pessoa registrou o mesmo serial no mesmo instante
            recusados.append((codigo, 'acabou de ser registrado por outra pessoa'))
            continue
        entregues.append(item)
    return {'entregues': entregues, 'recusados': recusados}


def entregar_quantidade(loja, consultor, descricao, quantidade, por, quando=None, observacao='', tipo='PELICULA'):
    """Item sem serial (película, acessório, eletrônico, outro): um lote por quantidade. Devolve (item, erro)."""
    from .models import ItemConsultor as I, MovimentoItemConsultor as M
    if tipo == I.CHIP:
        return None, 'Chip é sempre pelo ICCID: bipe os chips.'
    if tipo not in dict(I.TIPOS):
        return None, 'Escolha o que está entregando.'
    descricao = ' '.join(str(descricao or '').split())[:200]
    if not descricao:
        exemplo = 'Película de vidro iPhone 15' if tipo == I.PELICULA else 'Carregador turbo USB-C 25W'
        return None, f'Escreva qual produto (ex.: "{exemplo}").'
    if not quantidade or quantidade < 1 or quantidade > MAX_POR_ENTREGA:
        return None, f'Informe a quantidade (1 a {MAX_POR_ENTREGA}).'
    with transaction.atomic():
        item = I.objects.create(loja=loja, tipo=tipo, descricao=descricao, quantidade=quantidade,
                                consultor=consultor, entregue_em=quando or timezone.now(), entregue_por=por,
                                observacao=(observacao or '')[:2000])
        _mov(item, M.ENTREGA, por, para=consultor, observacao=observacao)
    return item, ''


def _parte(item, quantidade):
    """Lote: separa ``quantidade`` unidades numa linha nova e a devolve (o histórico da entrega fica no lote
    de origem; a linha nova começa com o movimento que a separou). Item com serial, ou quantidade igual
    ao lote: o próprio item."""
    if item.codigo or quantidade is None or quantidade >= item.quantidade:
        return item
    from .models import ItemConsultor
    nova = ItemConsultor.objects.get(pk=item.pk)
    nova.pk = nova.id = None
    nova.quantidade = quantidade
    nova.observacao = (f'Separado do lote #{item.pk}. ' + (nova.observacao or ''))[:2000]
    nova.save()
    item.quantidade -= quantidade
    item.save(update_fields=['quantidade', 'atualizado_em'])
    return nova


def _quantidade(item, texto):
    if item.codigo:
        return None
    try:
        q = int(str(texto or '').strip())
    except ValueError:
        return None
    return q if 0 < q < item.quantidade else None


def transferir(itens, para, por, quantidade='', observacao=''):
    """Passa itens de um consultor para outro (mesma loja). Devolve (feitos, erros)."""
    from .models import ItemConsultor as I, MovimentoItemConsultor as M
    feitos, erros = 0, []
    for item in itens:
        if item.situacao not in (I.COM_CONSULTOR, I.DIVERGENTE):
            erros.append(f'{item.codigo or item.descricao}: {item.get_situacao_display().lower()}, não transfere')
            continue
        if item.consultor_id == para.id:
            erros.append(f'{item.codigo or item.descricao}: já está com {nome_de(para)}')
            continue
        with transaction.atomic():
            parte = _parte(item, _quantidade(item, quantidade))
            de = parte.consultor
            parte.consultor = para
            parte.save(update_fields=['consultor', 'atualizado_em'])
            _mov(parte, M.TRANSFERENCIA, por, de=de, para=para, observacao=observacao)
        feitos += 1
    return feitos, erros


def devolver(itens, por, quantidade='', observacao=''):
    """O consultor devolveu à loja. Devolve (feitos, erros)."""
    from .models import ItemConsultor as I, MovimentoItemConsultor as M
    feitos, erros = 0, []
    for item in itens:
        if item.situacao not in (I.COM_CONSULTOR, I.DIVERGENTE):
            erros.append(f'{item.codigo or item.descricao}: {item.get_situacao_display().lower()}, não se devolve')
            continue
        with transaction.atomic():
            parte = _parte(item, _quantidade(item, quantidade))
            parte.situacao, parte.motivo = I.DEVOLVIDO, ''
            parte.save(update_fields=['situacao', 'motivo', 'atualizado_em'])
            _mov(parte, M.DEVOLUCAO, por, de=parte.consultor, observacao=observacao)
        feitos += 1
    return feitos, erros


def baixar(itens, por, quantidade='', observacao=''):
    """Item sem serial: dá baixa como vendido (não há venda com serial para conciliar)."""
    from .models import ItemConsultor as I, MovimentoItemConsultor as M
    feitos, erros = 0, []
    for item in itens:
        if item.codigo:
            erros.append(f'{item.codigo}: tem serial — a venda é achada sozinha na conferência com o SAP')
            continue
        if item.situacao != I.COM_CONSULTOR:
            erros.append(f'{item.descricao}: {item.get_situacao_display().lower()}')
            continue
        with transaction.atomic():
            parte = _parte(item, _quantidade(item, quantidade))
            parte.situacao = I.VENDIDO
            parte.save(update_fields=['situacao', 'atualizado_em'])
            _mov(parte, M.BAIXA, por, de=parte.consultor, observacao=observacao)
        feitos += 1
    return feitos, erros


RESOLUCOES = [('VENDIDO', 'Era venda do consultor (dar como vendido)'),
              ('DEVOLVIDO', 'Voltou para a loja (devolvido)'),
              ('COM_CONSULTOR', 'Continua com o consultor (alerta resolvido)')]


def tratar(item, resolucao, observacao, por):
    """A loja trata uma divergência. Devolve o erro ('' se deu certo)."""
    from .models import ItemConsultor as I, MovimentoItemConsultor as M
    observacao = (observacao or '').strip()
    if item.situacao != I.DIVERGENTE:
        return 'Este item não está divergente.'
    if resolucao not in dict(RESOLUCOES):
        return 'Escolha como a divergência foi resolvida.'
    if not observacao:
        return 'Conte o que foi feito (é a evidência).'
    motivo = item.get_motivo_display()
    with transaction.atomic():
        item.tratado_motivo, item.situacao, item.motivo = item.motivo, resolucao, ''
        item.save(update_fields=['tratado_motivo', 'situacao', 'motivo', 'atualizado_em'])
        _mov(item, M.TRATADA, por, de=item.consultor,
             observacao=f'{motivo} → {dict(I.SITUACOES)[resolucao]}: {observacao}')
    return ''


# ── Conferência ────────────────────────────────────────────────────────────
def ler_vendas(desde):
    """Itens de chip e película vendidos no Vivo GO desde a data, com o vendedor e a situação no SAP
    (vw_conferencia_vendas_produtos — a mesma ponte que a Visão SAP usa). Levanta ``SapForaDoAr``."""
    from auditoria_sap import mysql
    try:
        return mysql._consultar(
            "SELECT PDV, ID_VENDA, DATA_VENDA, TIPO_PRODUTO, NOME_COMERCIAL_PRODUTO, IMEI_ORIGINAL, IMEI_CONSULTA, "
            "HEXADECIMAL_SAP, VENDEDOR, CPF_VENDEDOR, NUM_FAT_SAP, STATUS_LOCALIZACAO, MATERIAL_SAP, COD_MATERIAL_SAP "
            "FROM vw_conferencia_vendas_produtos WHERE ORIGEM_REGISTRO = 'VIVOGO' AND DATA_VENDA >= %s AND "
            "(TIPO_PRODUTO LIKE 'Sim Card%%' OR SUBCATEGORIA = 'Películas' OR NOME_COMERCIAL_PRODUTO LIKE 'Pel%%cula%%')",
            (desde,))
    except Exception as exc:  # noqa: BLE001
        logger.warning('Chips e Películas: vendas do SAP não lidas: %s', exc)
        raise SapForaDoAr('Não deu para ler as vendas do SAP agora. Tente de novo em alguns minutos.') from exc


def ler_estoque():
    """(seriais comparáveis em estoque em qualquer centro, {chave: (material, nome)}, quando da carga) pela
    fotografia do /sap/estoque/; (None, {}, None) se não der."""
    try:
        from auditoria_sap import estoque
        foto = estoque.fotografia()
    except Exception:  # noqa: BLE001 — sem estoque, só não avisa "fora do estoque"
        logger.info('Chips e Películas: fotografia do estoque indisponível', exc_info=True)
        return None, {}, None
    seriais, nomes = set(), {}
    for u in foto.get('unidades') or []:
        material, serial = u[0], u[1]
        k = chave_de(serial)
        if k:
            seriais.add(k)
            nomes.setdefault(k, (material, (foto.get('descricoes') or {}).get(material, '')))
    return seriais, nomes, foto.get('quando_iq09')


def _data(valor):
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    texto = str(valor or '').strip()[:10]
    for formato in ('%Y-%m-%d', '%d/%m/%Y'):
        try:
            return datetime.strptime(texto, formato).date()
        except ValueError:
            continue
    return None


def _vendas_por_chave(linhas, chaves):
    """{chave: venda} — a conciliada (ENCONTRADO) vale mais; entre iguais, a mais nova."""
    saida = {}
    for r in linhas:
        ks = {chave_de(r.get(c)) for c in ('IMEI_ORIGINAL', 'IMEI_CONSULTA', 'HEXADECIMAL_SAP')} - {''}
        for k in ks & chaves:
            atual = saida.get(k)
            nova = (str(r.get('STATUS_LOCALIZACAO') or '').upper() == 'ENCONTRADO', _data(r.get('DATA_VENDA')) or date.min)
            if atual is None or nova > atual[0]:
                saida[k] = (nova, r)
    return {k: v[1] for k, v in saida.items()}


def _espelho_por_chave(chaves, desde):
    """As linhas com erro da Visão SAP (Postgres) que falam de algum dos seriais: {chave: [linha]}."""
    if not chaves:
        return {}
    from auditoria_sap.models import TIPO_NAO_LANCADA_NO_SAP, LinhaAuditoria
    tipos = ('VENDA NÃO ENCONTRADA NO VIVO GO', 'SERIAL ERRADO NO VIVO GO', 'SERIAL AUSENTE NO VIVO GO',
             TIPO_NAO_LANCADA_NO_SAP)
    from auditoria_sap.models import q_achada_em_outro_periodo
    qs = LinhaAuditoria.objects.filter(ativa=True, tipo_erro__in=tipos).exclude(q_achada_em_outro_periodo())
    if desde:
        qs = qs.filter(data_venda__gte=desde)
    achadas = defaultdict(list)
    # Só as colunas do serial para varrer (a linha inteira tem o JSON da view); a linha completa vem depois,
    # só das que bateram.
    for pk, tipo, serial_sap, serial_vivogo in qs.order_by().values_list('pk', 'tipo_erro', 'serial_sap', 'serial_vivogo'):
        texto = serial_vivogo if tipo == TIPO_NAO_LANCADA_NO_SAP else serial_sap
        for s in re.split(r'[\s,;/|]+', texto or ''):
            k = chave_de(s)
            if k in chaves:
                achadas[pk].append(k)
    if not achadas:
        return {}
    saida = defaultdict(list)
    for linha in LinhaAuditoria.objects.filter(pk__in=list(achadas)).order_by('-data_venda', 'pk'):
        for k in achadas[linha.pk]:
            saida[k].append(linha)
    return saida


def _fmt(d):
    return d.strftime('%d/%m/%Y') if d else '—'


def classificar(item, venda=None, linhas=(), em_estoque=None, carga_em=None):
    """(situação, motivo, detalhe, dados da venda) do item pelo que a conferência achou."""
    from auditoria_sap.models import TIPO_NAO_LANCADA_NO_SAP
    from .models import ItemConsultor as I
    if venda is not None:
        vendedor = ' '.join(str(venda.get('VENDEDOR') or '').split())
        dados = {'venda_id': str(venda.get('ID_VENDA') or '')[:60], 'venda_data': _data(venda.get('DATA_VENDA')),
                 'venda_vendedor': vendedor[:180], 'venda_nf': str(venda.get('NUM_FAT_SAP') or '')[:40]}
        dele = mesmo_vendedor(item.consultor, vendedor, venda.get('CPF_VENDEDOR'))
        quem = vendedor.title() or 'vendedor sem nome'
        onde = f"venda {dados['venda_id'] or '?'} de {_fmt(dados['venda_data'])} ({venda.get('PDV') or 'PDV ?'})"
        conciliada = str(venda.get('STATUS_LOCALIZACAO') or '').upper() == 'ENCONTRADO'
        # Fora da ZS103 mas já baixado do estoque: o SAP vendeu (mesma regra da Visão SAP, 23/11/2026).
        baixado = not conciliada and em_estoque is not None and item.chave not in em_estoque
        if conciliada or baixado:
            if dele:
                return I.VENDIDO, '', '', dados
            return I.DIVERGENTE, I.VENDIDO_POR_OUTRO, f'Vendido por {quem} na {onde}, NF {dados["venda_nf"] or "—"}.', dados
        outro = '' if dele else f' Vendido por {quem}, não pelo consultor.'
        return (I.DIVERGENTE, I.VIVOGO_SEM_SAP,
                f'Lançado no Vivo GO na {onde} e não encontrado no SAP.{outro}', dados)
    for linha in linhas:
        if linha.tipo_erro == TIPO_NAO_LANCADA_NO_SAP:
            vendedor = ' '.join(str((linha.dados or {}).get('VENDEDOR') or '').split())
            dados = {'venda_id': linha.id_venda[:60], 'venda_data': linha.data_venda, 'venda_vendedor': vendedor[:180],
                     'venda_nf': ''}
            outro = '' if mesmo_vendedor(item.consultor, vendedor) or not vendedor else f' Vendido por {vendedor.title()}, não pelo consultor.'
            return (I.DIVERGENTE, I.VIVOGO_SEM_SAP,
                    f'Lançado no Vivo GO na venda {linha.id_venda or "?"} de {_fmt(linha.data_venda)} ({linha.pdv}) e não '
                    f'encontrado no SAP (Visão SAP).{outro}', dados)
    for linha in linhas:
        dados = {'venda_id': '', 'venda_data': linha.data_venda, 'venda_vendedor': '', 'venda_nf': linha.num_fat_sap[:40]}
        if linha.tipo_erro.startswith('SERIAL'):
            texto = (f'Faturado no SAP (NF {linha.num_fat_sap or "—"}, {_fmt(linha.data_venda)}, {linha.pdv}), mas a venda '
                     f'{linha.id_venda or "?"} do Vivo GO está com outro serial ({linha.serial_vivogo or "vazio"}).')
            dados['venda_id'] = linha.id_venda[:60]
        else:
            texto = (f'Faturado no SAP (NF {linha.num_fat_sap or "—"}, {_fmt(linha.data_venda)}, {linha.pdv}) sem venda '
                     'no Vivo GO com este serial.')
        return I.DIVERGENTE, I.SAP_SEM_VIVOGO, texto, dados
    vazio = {'venda_id': '', 'venda_data': None, 'venda_vendedor': '', 'venda_nf': ''}
    if em_estoque is not None and item.chave not in em_estoque:
        carga = timezone.localtime(carga_em).strftime('%d/%m %H:%M') if carga_em else 'última carga'
        return (I.DIVERGENTE, I.FORA_DO_ESTOQUE,
                f'Não está no estoque do SAP (carga de {carga}) e não teve venda no Vivo GO.', vazio)
    return I.COM_CONSULTOR, '', '', vazio


def _desde(itens):
    hoje = timezone.localdate()
    primeira = min((timezone.localtime(i.entregue_em).date() for i in itens), default=hoje)
    return max(primeira - timedelta(days=7), hoje - timedelta(days=JANELA_MAXIMA))


def conferir(lojas, com_sap=True, agora=None):
    """Cruza os itens com consultor (e os divergentes) das lojas com a conciliação. Devolve o resumo.

    ``com_sap=False``: só o espelho da Visão SAP no Postgres (rápido, roda a cada abertura da tela) — só
    marca divergência em quem está com o consultor, nunca desfaz. ``com_sap=True``: lê também as vendas
    (MySQL) e o estoque, e refaz a situação de todos os itens abertos. Levanta ``SapForaDoAr`` se as vendas
    não vierem (nada muda).
    """
    from .models import ItemConsultor as I, MovimentoItemConsultor as M
    agora = agora or timezone.now()
    situacoes = [I.COM_CONSULTOR, I.DIVERGENTE] if com_sap else [I.COM_CONSULTOR]
    itens = list(I.objects.filter(loja__in=lojas, situacao__in=situacoes).exclude(chave='')
                 .select_related('consultor'))
    resumo = Counter(conferidos=len(itens))
    if not itens:
        return dict(resumo)
    chaves = {i.chave for i in itens}
    desde = _desde(itens)
    vendas, em_estoque, nomes, carga_em = {}, None, {}, None
    if com_sap:
        vendas = _vendas_por_chave(ler_vendas(desde), chaves)
        em_estoque, nomes, carga_em = ler_estoque()
    espelho = _espelho_por_chave(chaves, desde)
    for item in itens:
        situacao, motivo, detalhe, dados = classificar(item, vendas.get(item.chave), espelho.get(item.chave, ()),
                                                       em_estoque, carga_em)
        if motivo and motivo == item.tratado_motivo:
            situacao, motivo, detalhe = I.COM_CONSULTOR, '', ''
        if not com_sap and situacao != I.DIVERGENTE:
            continue
        campos = []
        if com_sap:
            item.conferido_em = agora
            campos.append('conferido_em')
            if not item.material and item.chave in nomes:
                item.material, desc = nomes[item.chave][0][:40], nomes[item.chave][1]
                item.descricao = item.descricao or (desc or '')[:200]
                campos += ['material', 'descricao']
        mudou = (situacao, motivo) != (item.situacao, item.motivo)
        if mudou or detalhe != item.detalhe:
            antes = (item.situacao, item.motivo)
            item.situacao, item.motivo, item.detalhe = situacao, motivo, detalhe
            for campo, valor in dados.items():
                setattr(item, campo, valor)
            campos += ['situacao', 'motivo', 'detalhe', *dados.keys()]
            if mudou:
                if situacao == I.VENDIDO:
                    acao, resumo['vendidos'] = M.VENDA, resumo['vendidos'] + 1
                elif situacao == I.DIVERGENTE:
                    acao, resumo['divergentes'] = M.DIVERGENCIA, resumo['divergentes'] + 1
                else:
                    acao, resumo['normalizados'] = M.NORMALIZADO, resumo['normalizados'] + 1
                texto = detalhe or (f"Venda {dados['venda_id']} de {_fmt(dados['venda_data'])}, NF {dados['venda_nf'] or '—'}"
                                    if situacao == I.VENDIDO else
                                    f'Era: {dict(I.MOTIVOS).get(antes[1], dict(I.SITUACOES).get(antes[0]))}')
        if campos:
            item.save(update_fields=sorted(set(campos)) + ['atualizado_em'])
            if mudou:
                _mov(item, acao, None, de=item.consultor, observacao=texto)
    return dict(resumo)


def precisa_conferir(loja, agora=None):
    """A loja tem item aberto com serial que não passa pela conferência completa há mais de VALIDADE_CONFERENCIA?"""
    from django.db.models import Q
    from .models import ItemConsultor as I
    limite = (agora or timezone.now()) - VALIDADE_CONFERENCIA
    return (I.objects.filter(loja=loja, situacao__in=[I.COM_CONSULTOR, I.DIVERGENTE]).exclude(chave='')
            .filter(Q(conferido_em__isnull=True) | Q(conferido_em__lt=limite)).exists())


def conferir_em_segundo_plano(loja):
    """Dispara a conferência completa da loja numa thread (quem abriu a tela não espera). Uma por loja de
    cada vez (trava no cache); nunca em script de teste. Devolve True se disparou."""
    from core.utils import processo_de_teste
    if processo_de_teste():
        return False
    try:
        if cache.get(ESPERA.format(loja.id)) or not cache.add(TRAVA.format(loja.id), 1, TEMPO_TRAVA):
            return False
    except Exception:  # noqa: BLE001
        return False
    loja_id = loja.id

    def _rodar():
        try:
            close_old_connections()
            conferir([loja_id])
        except SapForaDoAr as exc:
            logger.info('Chips e Películas: conferência automática da loja %s sem SAP: %s', loja_id, exc)
            try:
                cache.set(ESPERA.format(loja_id), 1, TEMPO_ESPERA)
            except Exception:  # noqa: BLE001
                pass
        except Exception:  # noqa: BLE001 — nunca derruba a thread
            logger.exception('Chips e Películas: conferência automática da loja %s quebrou', loja_id)
        finally:
            try:
                cache.delete(TRAVA.format(loja_id))
            except Exception:  # noqa: BLE001
                pass
            close_old_connections()

    transaction.on_commit(lambda: threading.Thread(target=_rodar, name='chips-conferencia', daemon=True).start())
    return True


def conferindo(loja):
    try:
        return bool(cache.get(TRAVA.format(loja.id)))
    except Exception:  # noqa: BLE001
        return False


# ── Resumo ─────────────────────────────────────────────────────────────────
def resumo_por_consultor(itens):
    """[{'consultor', 'recebidos', 'vendidos', 'em_maos', 'divergentes', 'devolvidos'}] (em unidades)."""
    from .models import ItemConsultor as I
    por = {}
    for i in itens:
        linha = por.setdefault(i.consultor_id, {'consultor': i.consultor, 'recebidos': 0, 'vendidos': 0,
                                                'em_maos': 0, 'divergentes': 0, 'devolvidos': 0,
                                                'chips': 0, 'peliculas': 0, 'por_tipo': Counter()})
        q = i.quantidade
        linha['recebidos'] += q
        linha['por_tipo'][i.tipo] += q
        if i.tipo in (I.CHIP, I.PELICULA):
            linha['chips' if i.tipo == I.CHIP else 'peliculas'] += q
        chave = {I.VENDIDO: 'vendidos', I.COM_CONSULTOR: 'em_maos', I.DIVERGENTE: 'divergentes',
                 I.DEVOLVIDO: 'devolvidos'}[i.situacao]
        linha[chave] += q
    linhas = list(por.values())
    ordem = [t for t, _n in I.TIPOS]
    for l in linhas:      # "3 chips · 1 smartphone" na ordem dos tipos
        l['tipos_txt'] = ' · '.join(f'{l["por_tipo"][t]} {nome_tipo(t, l["por_tipo"][t])}' for t in ordem if l['por_tipo'][t])
    linhas.sort(key=lambda l: (-l['divergentes'], -l['em_maos'], nome_de(l['consultor']).upper()))
    return linhas


def totais(itens):
    from .models import ItemConsultor as I
    t = Counter()
    for i in itens:
        t[i.situacao] += i.quantidade
        t['total'] += i.quantidade
    return {'total': t['total'], 'em_maos': t[I.COM_CONSULTOR], 'vendidos': t[I.VENDIDO],
            'divergentes': t[I.DIVERGENTE], 'devolvidos': t[I.DEVOLVIDO]}
