"""Regras dos Orçamentos de Compras: lançar, mandar para o grupo, votar, responder e comentar."""
import logging
import os
import re
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from .models import AnexoOrcamento, ConfigCompras, Observacao, OpcaoOrcamento, PedidoCompra, Voto

logger = logging.getLogger(__name__)
P = PedidoCompra
MAX_OPCOES = 6
# Anexos de cada orçamento (14/12/2026).
MAX_ANEXOS = 10
MAX_MB_ANEXO = 25
EXTENSOES_ANEXO = ('.pdf', '.jpg', '.jpeg', '.png', '.webp', '.heic', '.doc', '.docx', '.xls', '.xlsx')

EMOJI_PRIORIDADE = {P.URGENTE: '🔴', P.ALTA: '🟠', P.MEDIA: '🟡', P.BAIXA: '🟢'}
EMOJI_RESPOSTA = {P.APROVADO: '✅', P.NEGADO: '❌', P.PARALISADO: '⏸️'}


class Invalido(Exception):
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
def ler_anexos(arquivos, campo, fornecedor):
    """Os anexos de um orçamento, conferidos (quantidade, tamanho e tipo). Levanta Invalido."""
    lista = arquivos.getlist(campo) if hasattr(arquivos, 'getlist') else [a for a in [arquivos.get(campo)] if a]
    lista = [a for a in lista if a]
    if len(lista) > MAX_ANEXOS:
        raise Invalido(f'Orçamento de {fornecedor}: no máximo {MAX_ANEXOS} anexos.')
    for a in lista:
        if os.path.splitext(a.name)[1].lower() not in EXTENSOES_ANEXO:
            raise Invalido(f'Orçamento de {fornecedor}: "{a.name}" não é PDF, imagem, Word nem Excel.')
        if a.size > MAX_MB_ANEXO * 1024 * 1024:
            raise Invalido(f'Orçamento de {fornecedor}: "{a.name}" passa de {MAX_MB_ANEXO} MB.')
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
                       'observacao': g('obs')[:500], 'anexos': ler_anexos(arquivos, f'opcao-{i}-arquivo', fornecedor)})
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
    pedido = P.objects.create(titulo=titulo, descricao=(dados.get('descricao') or '').strip()[:5000],
                              prioridade=prioridade, criado_por=usuario)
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
def link(pedido):
    base = getattr(settings, 'BASE_URL', '').rstrip('/')
    return f'{base}{reverse("orcamentos_compras:detalhe", args=[pedido.pk])}'


def mensagem(pedido, lembrete=False):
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
    linhas.append(f'👉 Responder (Aprovado, Negado ou Paralisar): {link(pedido)}')
    return '\n'.join(linhas)


def mensagem_resposta(pedido):
    linhas = [f'{EMOJI_RESPOSTA.get(pedido.status, "")} *Orçamento #{pedido.pk} — {pedido.get_status_display()}*',
              f'📦 {pedido.titulo}']
    if pedido.status == P.APROVADO and pedido.opcao_aprovada_id:
        o = pedido.opcao_aprovada
        linhas.append(f'Escolhido: *{o.fornecedor}* ({brl(o.menor_valor)})')
    if pedido.decisao_obs:
        linhas.append(f'💬 {pedido.decisao_obs[:500]}')
    linhas.append(f'Respondido por {nome(pedido.decidido_por)}')
    linhas.append(link(pedido))
    return '\n'.join(linhas)


def grupo():
    config = ConfigCompras.atual()
    return config.grupo_jid.strip(), config.grupo_nome


def _mandar(pedido_id, texto, registro):
    """Envia para o grupo e anota no pedido (roda em segundo plano)."""
    from core import evolution
    pedido = P.objects.filter(pk=pedido_id).first()
    if pedido is None:
        return
    jid, nome_grupo = grupo()
    if not jid:
        ok, detalhe = False, 'Nenhum grupo escolhido (o SUPERADMIN escolhe em Configurações).'
    else:
        ok, detalhe = evolution.enviar_texto(jid, texto)
    agora = timezone.now()
    if ok:
        P.objects.filter(pk=pedido_id).update(envios=pedido.envios + 1, enviado_em=agora, envio_erro='')
        Observacao.objects.create(pedido=pedido, sistema=True, texto=f'{registro} no grupo {nome_grupo or jid}.')
    else:
        P.objects.filter(pk=pedido_id).update(envio_erro=(detalhe or 'Falha no envio')[:300])
        Observacao.objects.create(pedido=pedido, sistema=True,
                                  texto=f'Não foi para o WhatsApp: {(detalhe or "falha no envio")[:250]}')
        logger.warning('Orçamentos de compras: envio do #%s falhou: %s', pedido_id, detalhe)


def enviar_para_o_grupo(pedido, lembrete=False):
    from core.utils import em_segundo_plano
    texto = mensagem(pedido, lembrete=lembrete)
    registro = '🔔 Reenviado (lembrete)' if lembrete else 'Enviado'
    em_segundo_plano(_mandar, pedido.pk, texto, registro, nome=f'orcamento-compra-{pedido.pk}')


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


def votar(pedido, usuario, resposta, opcao_id=None, comentario=''):
    if resposta not in dict(P.RESPOSTAS):
        raise Invalido('Escolha Aprovado, Negado ou Paralisar.')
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
    return voto


@transaction.atomic
def decidir(pedido, usuario, resposta, opcao_id=None, comentario='', avisar=True):
    """Resposta definitiva. Pode ser trocada depois (ex.: um Paralisado que volta e é aprovado)."""
    if resposta not in dict(P.RESPOSTAS):
        raise Invalido('Escolha Aprovado, Negado ou Paralisar.')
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
    pedido.save()
    texto = f'Resposta definitiva: {pedido.get_status_display()}' + (f' — {opcao.fornecedor}' if opcao else '')
    if pedido.decisao_obs:
        texto += f'. "{pedido.decisao_obs}"'
    Observacao.objects.create(pedido=pedido, user=usuario, sistema=True, texto=texto)
    if avisar:
        transaction.on_commit(lambda: avisar_resposta(pedido))
    return pedido


def reabrir(pedido, usuario):
    pedido.status = P.PENDENTE
    pedido.opcao_aprovada = None
    pedido.decidido_por = None
    pedido.decidido_em = None
    pedido.save()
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
