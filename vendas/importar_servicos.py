"""Importa o "relatório analítico de serviços" do Vivo GO (CSV) como vendas do portal.

Feito para a Loja Montserrat (18/12/2026), que vendia sem lançar no /vendas/: cada "Nº da Venda" do
relatório vira uma Venda da loja, e cada linha um VendaServico, já com tipo e segmentação do SLV para o
Painel Diário contar no pilar certo. Só serviços (o relatório não traz produto).

- Vendedor: o usuário com o "CPF do Vendedor" (mesmo desligado); sem usuário, a venda vai sem vendedor.
- Migração, upgrade e downgrade: plano anterior = "Tipo Troca/Migração" sem a palavra UPGRADE/DOWNGRADE,
  valor anterior = "Valor Troca/Migração" e delta = valor do plano − anterior (o painel só soma delta > 0).
- Troca Fidelizada (troca de aparelho com fidelidade) entra sem tipo: aparece na venda, fora dos pilares.
- Status BKO "Improcedente" entra como os outros (a auditoria D-1 decide); o status fica na observação.
- Venda já importada (mesmo Nº da Venda na observação, mesma loja) é pulada: rodar de novo não duplica.

Uso: ``manage.py importar_servicos_vivogo <arquivo.csv> --loja <id>`` só mostra o que faria;
``--gravar`` grava.
"""
import csv
import io
import re
import unicodedata
from collections import Counter, OrderedDict
from datetime import datetime
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

MARCA = 'Importada do relatório analítico de serviços do Vivo GO'
OPERADORAS = {'CLARO': 'CLARO', 'OI': 'OI', 'TIM': 'TIM'}


def _norm(txt):
    txt = unicodedata.normalize('NFKD', str(txt or '')).encode('ascii', 'ignore').decode()
    return re.sub(r'\s+', ' ', txt).strip().upper()


def _dig(txt):
    return re.sub(r'\D', '', str(txt or ''))


def _limpo(txt):
    """Tira o apóstrofo que o Vivo GO põe na frente de ICCID/IMEI/protocolo."""
    return str(txt or '').strip().lstrip("'").strip()


def _valor(txt):
    t = str(txt or '').strip().replace('R$', '').replace(' ', '')
    if not t or t == '-':
        return None
    if ',' in t:
        t = t.replace('.', '').replace(',', '.')
    try:
        return Decimal(t).quantize(Decimal('0.01'))
    except InvalidOperation:
        return None


def _data(txt):
    try:
        return datetime.strptime(str(txt or '').strip()[:10], '%d/%m/%Y').date()
    except ValueError:
        return None


def ler_csv(conteudo):
    """Linhas do CSV (bytes ou texto; ; como separador; latin-1 ou utf-8)."""
    if isinstance(conteudo, bytes):
        try:
            conteudo = conteudo.decode('utf-8-sig')
        except UnicodeDecodeError:
            conteudo = conteudo.decode('latin-1')
    return list(csv.DictReader(io.StringIO(conteudo), delimiter=';'))


def _segmentacao(linha):
    servico, grupo, seg = _norm(linha.get('Serviço')), _norm(linha.get('Grupamento Plano')), _norm(linha.get('Segmento'))
    if seg == 'FIXA':
        return 'FIBRA'
    if seg in ('SVA', 'SEGURO'):
        return ''
    if 'CONTROLE' in grupo:
        return 'CONTROLE'
    if grupo:
        return 'POS'
    # Sem grupamento: o nome do serviço diz (Pré-Controle termina em Controle).
    destino = servico.rsplit('-', 1)[-1]
    if 'CONTROLE' in destino:
        return 'CONTROLE'
    if 'POS' in destino:
        return 'POS'
    return ''


def classificar(linha):
    """(tipo_servico, segmentacao) do SLV para a linha do relatório."""
    servico = _norm(linha.get('Serviço'))
    seg = _segmentacao(linha)
    if servico == 'SEGURO' or _norm(linha.get('Segmento')) == 'SEGURO':
        return 'SEGURO', ''
    if servico.startswith('SVA') or _norm(linha.get('Segmento')) == 'SVA':
        return 'SVA', ''
    if servico.startswith('ALTA INTERNET MOVEL'):
        # Pacote de internet avulso (ex.: "Pacote Giga para Redes Sociais", R$ 5): adicional, não plano.
        return 'SVA', ''
    if 'TROCA FIDELIZADA' in servico:
        return '', seg
    if servico.startswith('MIGRACAO'):
        return 'MIGRACAO', seg
    if servico.startswith(('UPGRADE', 'DOWNGRADE')):
        return 'TROCA_PLANO', seg
    if servico.startswith(('ALTA', 'PORTABILIDADE')):
        if _norm(linha.get('Tipo Habilitação')) == 'REABILITACAO':
            return 'REATIVACAO', seg
        return 'ALTA', seg
    return '', seg


def _plano_anterior(linha):
    txt = str(linha.get('Tipo Troca/Migração') or '').strip()
    if not txt or txt == '-' or _norm(txt) == 'PORTABILIDADE':
        return ''
    txt = re.sub(r'^(UPGRADE|DOWNGRADE)\s+', '', txt, flags=re.I).strip()
    return 'Pré-pago' if _norm(txt) == 'PRE PAGO' else txt


def _servico(linha, planos):
    tipo, seg = classificar(linha)
    valor = _valor(linha.get('Valor Plano')) or Decimal('0')
    anterior_nome = _plano_anterior(linha) if tipo in ('MIGRACAO', 'TROCA_PLANO') else ''
    anterior = None
    delta = None
    if tipo in ('MIGRACAO', 'TROCA_PLANO'):
        anterior = _valor(linha.get('Valor Troca/Migração'))
        if anterior is None and anterior_nome == 'Pré-pago':
            anterior = Decimal('0')
        if anterior is not None:
            delta = valor - anterior
        else:
            delta = _valor(linha.get('Receita'))
    portado = _dig(linha.get('Portabilidade'))
    operadora = ''
    if portado:
        operadora = OPERADORAS.get(_norm(linha.get('Operadora de Origem')), 'OUTROS')
    nome_plano = str(linha.get('Plano') or '').strip()
    return {
        'servico': str(linha.get('Serviço') or '').strip()[:200],
        'servico_tecnico': str(linha.get('Serviço Remuneração') or '').strip()[:200],
        'tipo_servico': tipo, 'segmentacao': seg, 'tipo_plano': seg,
        'plano': planos.get((_norm(nome_plano), seg)) if seg else None,
        'plano_novo': nome_plano[:200], 'grupamento': str(linha.get('Grupamento Plano') or '').strip()[:120],
        'numero_acesso': _dig(linha.get('Acesso'))[:40], 'valor_plano': valor,
        'receita': _valor(linha.get('Receita')),
        'status_servico': str(linha.get('Status do Serviço') or '').strip()[:60],
        'plano_anterior_nome': anterior_nome[:200], 'valor_anterior': anterior, 'delta': delta,
        'serial_simcard': _limpo(linha.get('ICCID'))[:30],
        'ativacao_confirmada': _norm(linha.get('Status do Serviço')) == 'CONFIRMADO',
        'portabilidade': bool(portado), 'operadora_origem': operadora,
        'numero_anterior': portado[:20],
        'data_instalacao': _data(linha.get('Data da Instalação')),
        'linhas': [_dig(linha.get('Acesso'))] if _dig(linha.get('Acesso')) else [],
    }


def _observacao(numero, linhas):
    bko = Counter(str(l.get('Status BKO') or '').strip() for l in linhas)
    partes = [f'{MARCA} (venda nº {numero}).']
    if bko.get('Improcedente'):
        partes.append(f'Status BKO: {bko["Improcedente"]} serviço(s) Improcedente.')
    return ' '.join(partes)


def importar(conteudo, loja, *, gravar=False):
    """Devolve o resumo; com ``gravar`` cria as vendas (tudo numa transação)."""
    from django.contrib.auth import get_user_model

    from .models import Cliente, Plano, Venda, VendaServico
    from .slv import formatar_cpf

    linhas = ler_csv(conteudo)
    vendas = OrderedDict()
    for ln in linhas:
        numero = str(ln.get('Nº da Venda') or '').strip()
        if numero:
            vendas.setdefault(numero, []).append(ln)

    ja = set()
    for obs in Venda.objects.filter(loja=loja, observacao__startswith=MARCA).values_list('observacao', flat=True):
        m = re.search(r'venda nº (\d+)', obs)
        if m:
            ja.add(m.group(1))

    User = get_user_model()
    cpfs = {_dig(ln.get('CPF do Vendedor')) for ln in linhas} - {''}
    usuarios = {}
    for u in User.objects.filter(cpf__in=cpfs | {formatar_cpf(c) for c in cpfs}):
        usuarios.setdefault(_dig(u.cpf), u)
    clientes = {c.cpf: c for c in Cliente.objects.filter(cpf__in={_dig(ln.get('CPF/CNPJ')) for ln in linhas})}
    planos = {}
    for p in Plano.objects.all():
        planos.setdefault((_norm(p.nome), p.segmentacao), p)

    tz = timezone.get_current_timezone()
    resumo = {'linhas': len(linhas), 'vendas': len(vendas), 'novas': 0, 'servicos': 0, 'puladas': 0,
              'sem_vendedor': Counter(), 'por_vendedor': Counter(), 'por_tipo': Counter(), 'sem_data': 0,
              'improcedentes': 0, 'criadas': []}
    with transaction.atomic():
        for numero, itens in vendas.items():
            if numero in ja:
                resumo['puladas'] += 1
                continue
            cab = itens[0]
            dia = _data(cab.get('Data'))
            if not dia:
                resumo['sem_data'] += 1
                continue
            try:
                hora = datetime.strptime(str(cab.get('Hora da Venda') or '').strip()[:8], '%H:%M:%S').time()
            except ValueError:
                hora = datetime.min.time()
            quando = timezone.make_aware(datetime.combine(dia, hora), tz)
            cpf_v = _dig(cab.get('CPF do Vendedor'))
            vendedor = usuarios.get(cpf_v)
            nome_v = str(cab.get('Vendedor') or '').strip()
            if vendedor is None:
                resumo['sem_vendedor'][nome_v] += 1
            resumo['por_vendedor'][nome_v] += 1
            cpf_c = _dig(cab.get('CPF/CNPJ'))
            servicos = [_servico(ln, planos) for ln in itens]
            for s in servicos:
                resumo['por_tipo'][s['tipo_servico'] or '(sem tipo)'] += 1
            resumo['improcedentes'] += sum(1 for ln in itens if str(ln.get('Status BKO') or '').strip() == 'Improcedente')
            resumo['novas'] += 1
            resumo['servicos'] += len(servicos)
            if not gravar:
                continue
            venda = Venda.objects.create(
                loja=loja, pdv_nome=loja.name, uf=str(cab.get('UF') or '')[:2], vendedor=vendedor,
                created_by=None, data_venda=quando, cliente=clientes.get(cpf_c),
                cliente_nome=str(cab.get('Nome Cliente') or '').strip()[:200],
                cliente_cpf=formatar_cpf(cpf_c) if cpf_c else '', tipo_venda='Serviço',
                observacao=_observacao(numero, itens))
            VendaServico.objects.bulk_create([VendaServico(venda=venda, **s) for s in servicos])
            resumo['criadas'].append(venda.pk)
        if gravar:
            # bulk_create não dispara o sinal do painel.
            from .indicadores import tocar
            transaction.on_commit(tocar)
    return resumo
