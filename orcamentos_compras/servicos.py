"""Regras dos Orçamentos de Compras: lançar, mandar para o grupo, votar, responder e comentar."""
import logging
import os
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from .models import (AnexoOrcamento, AnexoPedido, ConfigCompras, Observacao, OpcaoOrcamento, PedidoCompra,
                     RespostaCompra, Voto)

logger = logging.getLogger(__name__)
P = PedidoCompra
MAX_OPCOES = 6
# Anexos de cada orçamento (14/12/2026).
MAX_ANEXOS = 10
MAX_MB_ANEXO = 25
EXTENSOES_ANEXO = ('.pdf', '.jpg', '.jpeg', '.png', '.webp', '.heic', '.doc', '.docx', '.xls', '.xlsx')

EMOJI_PRIORIDADE = {P.URGENTE: '🔴', P.ALTA: '🟠', P.MEDIA: '🟡', P.BAIXA: '🟢'}
EMOJI_RESPOSTA = {P.APROVADO: '✅', P.NEGADO: '❌', P.PARALISADO: '⏸️'}


R = RespostaCompra


class Invalido(Exception):
    pass


class JaRespondido(Invalido):
    pass


def nome(user):
    return (user.get_full_name() or user.email) if user else 'alguém'


def brl(valor):
    if valor is None:
        return '—'
    texto = f'{valor:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
    return f'R$ {texto}'


def ler_valor(texto):
    """'1.234,56', '1234,56', '1234.56', 'R$ 1.234' -> Decimal (None se vazio). Levanta Invalido."""
    texto = re.sub(r'[^\d,.\-]', '', str(texto or ''))
    if not texto:
        return None
    if ',' in texto:
        texto = texto.replace('.', '').replace(',', '.')
    elif texto.count('.') > 1 or re.fullmatch(r'\d{1,3}(\.\d{3})+', texto):
        texto = texto.replace('.', '')
    try:
        valor = Decimal(texto).quantize(Decimal('0.01'))
    except InvalidOperation:
        raise Invalido(f'Valor inválido: {texto}')
    if valor < 0:
        raise Invalido('Valor não pode ser negativo.')
    return valor


# ---------------------------------------------------------------------------
# Lançar
# ---------------------------------------------------------------------------
def ler_anexos(arquivos, campo, dono):
    """Os anexos de um campo, conferidos (quantidade, tamanho e tipo). ``dono`` abre o aviso. Levanta Invalido."""
    lista = arquivos.getlist(campo) if hasattr(arquivos, 'getlist') else [a for a in [arquivos.get(campo)] if a]
    lista = [a for a in lista if a]
    if len(lista) > MAX_ANEXOS:
        raise Invalido(f'{dono}: no máximo {MAX_ANEXOS} anexos.')
    for a in lista:
        if os.path.splitext(a.name)[1].lower() not in EXTENSOES_ANEXO:
            raise Invalido(f'{dono}: "{a.name}" não é PDF, imagem, Word nem Excel.')
        if a.size > MAX_MB_ANEXO * 1024 * 1024:
            raise Invalido(f'{dono}: "{a.name}" passa de {MAX_MB_ANEXO} MB.')
    return lista


def ler_opcoes(dados, arquivos):
    """As linhas de orçamento do formulário (opcao-N-*). Linha sem fornecedor e sem preço é ignorada."""
    opcoes = []
    for i in range(MAX_OPCOES):
        g = lambda campo: (dados.get(f'opcao-{i}-{campo}') or '').strip()  # noqa: E731
        fornecedor = ' '.join(g('fornecedor').split())[:200]
        avista, parcelado = ler_valor(g('avista')), ler_valor(g('parcelado'))
        parcelas = g('parcelas')
        if not (fornecedor or avista or parcelado):
            continue
        if not fornecedor:
            raise Invalido(f'Orçamento {len(opcoes) + 1}: informe o fornecedor.')
        if avista is None and parcelado is None:
            raise Invalido(f'Orçamento de {fornecedor}: informe o preço à vista ou o parcelado.')
        n = int(parcelas) if parcelas.isdigit() and int(parcelas) > 0 else None
        if parcelado is not None and n is None:
            n = 1
        opcoes.append({'fornecedor': fornecedor, 'valor_avista': avista, 'valor_parcelado': parcelado,
                       'parcelas': n if parcelado is not None else None, 'prazo_entrega': g('prazo')[:120],
                       'observacao': g('obs')[:500], 'anexos': ler_anexos(arquivos, f'opcao-{i}-arquivo', f'Orçamento de {fornecedor}')})
    if not opcoes:
        raise Invalido('Coloque pelo menos um orçamento (fornecedor e preço).')
    return opcoes


@transaction.atomic
def criar_pedido(dados, arquivos, usuario):
    titulo = ' '.join((dados.get('titulo') or '').split())[:200]
    if not titulo:
        raise Invalido('Diga qual é o serviço ou produto.')
    prioridade = dados.get('prioridade') if dados.get('prioridade') in dict(P.PRIORIDADES) else P.MEDIA
    opcoes = ler_opcoes(dados, arquivos)
    da_descricao = ler_anexos(arquivos, 'descricao-arquivo', 'Detalhes')
    pedido = P.objects.create(titulo=titulo, descricao=(dados.get('descricao') or '').strip()[:5000],
                              prioridade=prioridade, criado_por=usuario)
    for a in da_descricao:
        AnexoPedido.objects.create(pedido=pedido, arquivo=a, nome=os.path.basename(a.name)[:255])
    for ordem, o in enumerate(opcoes, start=1):
        anexos = o.pop('anexos')
        opcao = OpcaoOrcamento(pedido=pedido, ordem=ordem, **o)
        if anexos:
            opcao.arquivo = anexos[0]
        opcao.save()
        for a in anexos[1:]:
            AnexoOrcamento.objects.create(opcao=opcao, arquivo=a, nome=os.path.basename(a.name)[:255])
    return pedido


# ---------------------------------------------------------------------------
# WhatsApp
# ---------------------------------------------------------------------------
def link(pedido, tela='detalhe', **parametros):
    base = getattr(settings, 'BASE_URL', '').rstrip('/')
    busca = f'?{urlencode(parametros)}' if parametros else ''
    return f'{base}{reverse(f"orcamentos_compras:{tela}", args=[pedido.pk])}{busca}'


def legenda(pedido, lembrete=False):
    """O texto que acompanha o PDF no grupo: curto, porque os preços estão no PDF."""
    opcoes = [o for o in pedido.opcoes.all() if o.menor_valor is not None]
    linhas = ['🔔 *Lembrete: este orçamento ainda está sem resposta*', ''] if lembrete else []
    linhas += [f'🛒 *Orçamento de compra #{pedido.pk}*', f'📦 *{pedido.titulo}*',
               f'{EMOJI_PRIORIDADE.get(pedido.prioridade, "")} Prioridade: *{pedido.get_prioridade_display()}*']
    if opcoes:
        menor, maior = min(opcoes, key=lambda o: o.menor_valor), max(opcoes, key=lambda o: o.menor_valor)
        linhas.append(f'💵 {brl(menor.menor_valor)} ({menor.fornecedor})' if len(opcoes) == 1 else
                      f'💵 {len(opcoes)} orçamentos, de {brl(menor.menor_valor)} ({menor.fornecedor}) a {brl(maior.menor_valor)}')
    linhas += ['', '👉 *Toque para responder* (ou use os botões do PDF):', link(pedido, 'responder'), '', f'Enviado por {nome(pedido.criado_por)}']
    return '\n'.join(linhas)


def mensagem(pedido, lembrete=False):
    """O orçamento inteiro em texto: vai só quando o PDF não pôde ir."""
    linhas = []
    if lembrete:
        linhas.append('🔔 *Lembrete: este orçamento ainda está sem resposta*')
        linhas.append('')
    linhas.append(f'🛒 *Orçamento de compra #{pedido.pk}*')
    linhas.append(f'{EMOJI_PRIORIDADE.get(pedido.prioridade, "")} Prioridade: *{pedido.get_prioridade_display()}*')
    linhas.append(f'📦 *{pedido.titulo}*')
    if pedido.descricao:
        linhas.append(pedido.descricao[:800])
    for o in pedido.opcoes.all():
        linhas.append('')
        linhas.append(f'*{o.ordem}) {o.fornecedor}*')
        if o.valor_avista is not None:
            linhas.append(f'💵 À vista: {brl(o.valor_avista)}')
        if o.valor_parcelado is not None:
            parc = f' em {o.parcelas}x de {brl(o.valor_parcela)}' if o.parcelas and o.parcelas > 1 else ''
            linhas.append(f'💳 Parcelado: {brl(o.valor_parcelado)}{parc}')
        if o.prazo_entrega:
            linhas.append(f'🚚 Entrega: {o.prazo_entrega}')
        if o.observacao:
            linhas.append(f'📝 {o.observacao}')
    linhas.append('')
    linhas.append(f'Enviado por {nome(pedido.criado_por)}')
    linhas.append(f'👉 Responder (Aprovado, Negado ou Paralisar): {link(pedido, "responder")}')
    return '\n'.join(linhas)


def mensagem_resposta(pedido):
    linhas = [f'{EMOJI_RESPOSTA.get(pedido.status, "")} *Orçamento #{pedido.pk} — {pedido.get_status_display()}*',
              f'📦 {pedido.titulo}']
    if pedido.status == P.APROVADO and pedido.opcao_aprovada_id:
        o = pedido.opcao_aprovada
        linhas.append(f'Escolhido: *{o.fornecedor}* ({brl(o.menor_valor)})')
    if pedido.decisao_obs:
        linhas.append(f'💬 {pedido.decisao_obs[:500]}')
    linhas.append(f'Respondido por {nome(pedido.decidido_por)}' + (f' em {timezone.localtime(pedido.decidido_em):%d/%m/%Y às %H:%M}' if pedido.decidido_em else ''))
    linhas.append(link(pedido))
    return '\n'.join(linhas)


def grupo():
    config = ConfigCompras.atual()
    return config.grupo_jid.strip(), config.grupo_nome


def _mandar_pdf(jid, pedido, lembrete):
    """O orçamento em PDF, com os botões de resposta. Se o PDF não for, vai o texto: (ok, detalhe, como foi)."""
    from core import evolution
    from .pdf import gerar_pdf, nome_do_pdf
    try:
        conteudo = gerar_pdf(pedido)
    except Exception:  # noqa: BLE001 — sem o PDF, o grupo ainda recebe o orçamento em texto
        logger.exception('Orçamentos de compras: o PDF do #%s não foi gerado', pedido.pk)
        ok, detalhe = False, 'o PDF não foi gerado'
    else:
        ok, detalhe = evolution.enviar_documento(jid, conteudo, nome_do_pdf(pedido), legenda(pedido, lembrete=lembrete))
        if ok:
            return True, detalhe, ' em PDF'
        if 'timed out' in (detalhe or '').lower():
            # Pode ter chegado: mandar o texto agora repetiria o orçamento no grupo.
            return False, 'A Evolution demorou a responder e o PDF pode ter chegado. Confira no grupo antes de reenviar.', ''
    logger.warning('Orçamentos de compras: o PDF do #%s não foi (%s); vai o texto', pedido.pk, detalhe)
    ok, detalhe = evolution.enviar_texto(jid, mensagem(pedido, lembrete=lembrete))
    return ok, detalhe, ' em texto (o PDF não foi)'


def _mandar(pedido_id, texto, registro, lembrete=False):
    """Envia para o grupo e anota no pedido (roda em segundo plano). Sem ``texto``, vai o orçamento em PDF."""
    from core import evolution
    pedido = P.objects.filter(pk=pedido_id).first()
    if pedido is None:
        return
    jid, nome_grupo = grupo()
    como = ''
    if not jid:
        ok, detalhe = False, 'Nenhum grupo escolhido (o SUPERADMIN escolhe em Configurações).'
    elif texto is None:
        ok, detalhe, como = _mandar_pdf(jid, pedido, lembrete)
    else:
        ok, detalhe = evolution.enviar_texto(jid, texto)
    agora = timezone.now()
    if ok:
        P.objects.filter(pk=pedido_id).update(envios=pedido.envios + 1, enviado_em=agora, envio_erro='')
        Observacao.objects.create(pedido=pedido, sistema=True, texto=f'{registro}{como} no grupo {nome_grupo or jid}.')
    else:
        P.objects.filter(pk=pedido_id).update(envio_erro=(detalhe or 'Falha no envio')[:300])
        Observacao.objects.create(pedido=pedido, sistema=True,
                                  texto=f'Não foi para o WhatsApp: {(detalhe or "falha no envio")[:250]}')
        logger.warning('Orçamentos de compras: envio do #%s falhou: %s', pedido_id, detalhe)


def enviar_para_o_grupo(pedido, lembrete=False):
    from core.utils import em_segundo_plano
    registro = '🔔 Reenviado (lembrete)' if lembrete else 'Enviado'
    em_segundo_plano(_mandar, pedido.pk, None, registro, lembrete=lembrete, nome=f'orcamento-compra-{pedido.pk}')


def avisar_resposta(pedido):
    from core.utils import em_segundo_plano
    em_segundo_plano(_mandar, pedido.pk, mensagem_resposta(pedido), 'Resposta enviada',
                     nome=f'orcamento-compra-resposta-{pedido.pk}')


# ---------------------------------------------------------------------------
# Responder e comentar
# ---------------------------------------------------------------------------
def _opcao(pedido, valor):
    valor = str(valor or '')
    return pedido.opcoes.filter(pk=int(valor)).first() if valor.isdigit() else None


def _anotar(pedido, usuario, tipo, resposta='', opcao=None, comentario='', origem=R.PORTAL):
    """Uma linha no rastro de quem respondeu."""
    return R.objects.create(pedido=pedido, user=usuario, nome=nome(usuario)[:200], tipo=tipo, resposta=resposta, opcao=opcao,
                            fornecedor=opcao.fornecedor if opcao else '', comentario=comentario, origem=origem)


def _conferir_pendente(pedido):
    """Trava o pedido e recusa se alguém respondeu antes (duas pessoas com o mesmo PDF aberto)."""
    if P.objects.select_for_update().values_list('status', flat=True).get(pk=pedido.pk) != P.PENDENTE:
        pedido.refresh_from_db()
        raise JaRespondido(f'Este orçamento já foi respondido por {nome(pedido.decidido_por)}: {pedido.get_status_display()}.')


@transaction.atomic
def votar(pedido, usuario, resposta, opcao_id=None, comentario='', origem=R.PORTAL, so_pendente=False):
    if resposta not in dict(P.RESPOSTAS):
        raise Invalido('Escolha Aprovado, Negado ou Paralisar.')
    if so_pendente:
        _conferir_pendente(pedido)
    opcao = _opcao(pedido, opcao_id) if resposta == P.APROVADO else None
    if resposta == P.APROVADO and pedido.opcoes.count() > 1 and opcao is None:
        raise Invalido('Para aprovar, escolha qual orçamento.')
    if resposta == P.APROVADO and opcao is None:
        opcao = pedido.opcoes.first()
    voto, _ = Voto.objects.update_or_create(pedido=pedido, user=usuario, defaults={
        'resposta': resposta, 'opcao': opcao, 'comentario': (comentario or '').strip()[:500]})
    texto = f'Votou: {dict(P.RESPOSTAS)[resposta]}' + (f' — {opcao.fornecedor}' if opcao else '')
    if voto.comentario:
        texto += f'. "{voto.comentario}"'
    Observacao.objects.create(pedido=pedido, user=usuario, sistema=True, texto=texto)
    _anotar(pedido, usuario, R.VOTO, resposta, opcao, voto.comentario, origem)
    return voto


@transaction.atomic
def decidir(pedido, usuario, resposta, opcao_id=None, comentario='', avisar=True, origem=R.PORTAL, so_pendente=False):
    """Resposta definitiva. Pode ser trocada depois (ex.: um Paralisado que volta e é aprovado)."""
    if resposta not in dict(P.RESPOSTAS):
        raise Invalido('Escolha Aprovado, Negado ou Paralisar.')
    if so_pendente:
        _conferir_pendente(pedido)
    opcao = _opcao(pedido, opcao_id) if resposta == P.APROVADO else None
    if resposta == P.APROVADO and opcao is None:
        if pedido.opcoes.count() > 1:
            raise Invalido('Para aprovar, escolha qual orçamento.')
        opcao = pedido.opcoes.first()
    pedido.status = resposta
    pedido.opcao_aprovada = opcao
    pedido.decidido_por = usuario
    pedido.decidido_em = timezone.now()
    pedido.decisao_obs = (comentario or '').strip()[:2000]
    pedido.save(update_fields=['status', 'opcao_aprovada', 'decidido_por', 'decidido_em', 'decisao_obs'])
    texto = f'Resposta definitiva: {pedido.get_status_display()}' + (f' — {opcao.fornecedor}' if opcao else '')
    if pedido.decisao_obs:
        texto += f'. "{pedido.decisao_obs}"'
    Observacao.objects.create(pedido=pedido, user=usuario, sistema=True, texto=texto)
    _anotar(pedido, usuario, R.DEFINITIVA, resposta, opcao, pedido.decisao_obs, origem)
    if avisar:
        transaction.on_commit(lambda: avisar_resposta(pedido))
    return pedido


@transaction.atomic
def reabrir(pedido, usuario, origem=R.PORTAL):
    pedido.status = P.PENDENTE
    pedido.opcao_aprovada = None
    pedido.decidido_por = None
    pedido.decidido_em = None
    pedido.save(update_fields=['status', 'opcao_aprovada', 'decidido_por', 'decidido_em'])
    _anotar(pedido, usuario, R.REABERTURA, origem=origem)
    Observacao.objects.create(pedido=pedido, user=usuario, sistema=True, texto='Voltou para "Aguardando resposta".')


def observar(pedido, usuario, texto):
    texto = (texto or '').strip()
    if not texto:
        raise Invalido('Escreva a observação.')
    return Observacao.objects.create(pedido=pedido, user=usuario, texto=texto[:5000])


def placar(pedido):
    """{'APROVADO': n, 'NEGADO': n, 'PARALISADO': n} dos votos."""
    contagem = {r: 0 for r, _ in P.RESPOSTAS}
    for v in pedido.votos.all():
        contagem[v.resposta] = contagem.get(v.resposta, 0) + 1
    return contagem
