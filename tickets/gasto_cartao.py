"""Chamado de "Compras no Cartão de Crédito" (categoria 99) vira gasto no cartão (/cartoes/).

Pedido (14/12/2026): "em /tickets/ (categoria: 99) deve ter também o de importar gasto diretamente e poder
selecionar qual cartão de crédito vai (opções em /cartoes/), que deve estar sincronizado com /financeiro/cartoes".

Ao lado do "Inserir despesa através deste chamado" (conta_pagar.py) entra "Importar gasto no cartão": um pop-up
com o que deu para ler do chamado (valor, data, parcelas, estabelecimento, CNPJ, categoria, descrição) e a
lista dos cartões ativos de /cartoes/ — já escolhido o do final citado no chamado. O gasto nasce ligado ao
chamado (``Gasto.ticket``), por isso aparece no extrato do cartão, na conciliação da fatura e em
/financeiro/cartoes/credito/ sem cópia nenhuma. Chamado que já tem gasto (o Robô de Cartões abre o chamado a
partir do gasto) mostra "Gasto no cartão final …" em vez do botão.
"""
import os
import re
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .conta_pagar import _documento, _vazio, data_do_texto, e_cartao, ler_campos, texto_puro, valor_em_reais
from .models import Ticket, TicketLog
from .permissions import pode_ver_chamado

EXTENSOES = ('.pdf', '.png', '.jpg', '.jpeg', '.webp', '.heic')
TAMANHO_MAXIMO = 15 * 1024 * 1024


# ── Quem e qual chamado ─────────────────────────────────────────────────────
def pode_importar_gasto(user):
    """Quem gere os cartões, quem concilia cartões no Financeiro ou quem lança contas a pagar."""
    if not (user and user.is_authenticated):
        return False
    from cartoes.permissions import pode_gerir_cartoes
    from financeiro.permissoes import pode
    return pode_gerir_cartoes(user) or pode(user, 'cartoes.conciliar') or pode(user, 'pagar.editar')


def gasto_do_chamado(ticket):
    from cartoes.models import Gasto
    return Gasto.objects.select_related('cartao').filter(ticket=ticket).order_by('pk').first()


def cartoes_para_escolher():
    """As opções de /cartoes/: os cartões ativos, com o responsável."""
    from cartoes.models import Cartao
    return list(Cartao.objects.filter(ativo=True).select_related('responsavel').order_by('apelido', 'last4'))


def rotulo_cartao(cartao):
    dono = cartao.responsavel.get_full_name() or cartao.responsavel.username if cartao.responsavel_id else ''
    partes = [f'{cartao.get_bandeira_display()} •••• {cartao.last4}']
    if cartao.apelido:
        partes.append(cartao.apelido)
    if dono:
        partes.append(dono)
    return ' · '.join(partes)


# ── Leitura do chamado ──────────────────────────────────────────────────────
def _final_do_cartao(lido, texto):
    """Os 4 últimos dígitos citados no chamado ("CARTÃO 4 ULT. DÍGITOS", "•••• 1234", "final 1234")."""
    for bruto in (lido.get('cartao_final'), lido.get('cartao')):
        digitos = re.findall(r'\d{4}', bruto or '')
        if digitos:
            return digitos[-1]
    m = re.search(r'(?:•{2,}|\*{2,}|final\s*)\s*(\d{4})\b', texto, re.I)
    return m.group(1) if m else ''


def extrair(ticket):
    """O que dá para preencher no gasto a partir do texto do chamado."""
    texto = texto_puro(ticket.description)
    texto = re.sub(r'(?im)^\s*-\s*Aberto por .*$', '', texto)
    lido = ler_campos(texto)
    aberto_em = ticket.created_at.date() if ticket.created_at else date.today()
    data = data_do_texto(lido.get('data_compra'), aberto_em) if lido.get('data_compra') else None
    valor = valor_em_reais(lido.get('valor')) if not _vazio(lido.get('valor')) else None
    if not lido['_tem_modelo']:
        m = re.search(r'R\$\s*(\d[\d.,]*)', texto)
        valor = valor_em_reais(m.group(1)) if m else None
    m = re.search(r'\d+', lido.get('parcelas') or '')
    parcelas = min(max(int(m.group(0)), 1), 24) if m else 1   # PARCELAS_MAX dos cartões
    estabelecimento = '' if _vazio(lido.get('recebedor')) else (lido.get('recebedor') or '')
    descricao = lido.get('descricao') if lido['_tem_modelo'] else ''
    if not descricao or _vazio(descricao):
        descricao = re.sub(r'\s+', ' ', ticket.title or '').strip()
    categoria = '' if _vazio(lido.get('categoria')) else (lido.get('categoria') or '')
    return {
        'valor': f'{valor:.2f}'.replace('.', ',') if valor else '',
        'data_gasto': (data or aberto_em).isoformat(),
        'parcelas': parcelas,
        'estabelecimento': estabelecimento[:200],
        'documento': _documento(lido.get('documento')),
        'categoria': categoria[:120],
        'descricao': descricao[:2000],
        'final': _final_do_cartao(lido, texto),
    }


def anexos_aproveitaveis(ticket):
    return [a for a in ticket.attachments.all()
            if (a.original_filename or a.file.name or '').lower().endswith(EXTENSOES)
            and (a.file_size or 0) <= TAMANHO_MAXIMO]


def contexto_do_chamado(ticket, user):
    """O que a tela do chamado precisa para o botão e o pop-up (None = sem botão)."""
    if not e_cartao(ticket) or not pode_importar_gasto(user):
        return None
    ja = gasto_do_chamado(ticket)
    if ja is not None:
        return {'ja': ja, 'url': reverse('financeiro:cartoes_credito') + f'?gasto={ja.pk}#gasto-{ja.pk}'}
    from cartoes.models import PARCELAS_MAX
    from cartoes.views import _lista_de_categorias
    campos = extrair(ticket)
    cartoes = cartoes_para_escolher()
    do_final = [c for c in cartoes if campos['final'] and c.last4 == campos['final']]
    return {
        'ja': None,
        'campos': campos,
        'cartoes': [{'id': c.pk, 'rotulo': rotulo_cartao(c)} for c in cartoes],
        'cartao_sugerido': do_final[0].pk if len(do_final) == 1 else (cartoes[0].pk if len(cartoes) == 1 else ''),
        'final_sem_cartao': bool(campos['final']) and not do_final,
        'parcelas_opcoes': range(1, PARCELAS_MAX + 1),
        'categorias': _lista_de_categorias(),
        'anexos': anexos_aproveitaveis(ticket),
        'url': reverse('ticket_importar_gasto_cartao', args=[ticket.pk]),
    }


# ── A importação ────────────────────────────────────────────────────────────
class Invalido(ValueError):
    pass


def _resposta(request, ok, mensagem, ticket, gasto=None, status=200):
    quer_json = (request.headers.get('X-Requested-With') == 'XMLHttpRequest'
                 or 'application/json' in request.headers.get('Accept', ''))
    url = (reverse('financeiro:cartoes_credito') + f'?gasto={gasto.pk}#gasto-{gasto.pk}') if gasto is not None else ''
    if quer_json:
        return JsonResponse({'ok': ok, 'mensagem': mensagem, 'url': url,
                             'gasto': gasto.pk if gasto is not None else None}, status=status)
    (messages.success if ok else messages.error)(request, mensagem)
    return redirect('ticket_detail', ticket_id=ticket.pk)


def _ler_formulario(request):
    from cartoes.ai import documento_valido, e_da_empresa
    from cartoes.models import PARCELAS_MAX, Cartao, fala_em_mercadinho
    from cartoes.views import _parse_valor, padronizar_categoria
    from django.utils.dateparse import parse_date

    bruto = (request.POST.get('cartao') or '').strip()
    cartao = Cartao.objects.filter(pk=int(bruto), ativo=True).first() if bruto.isdigit() else None
    if cartao is None:
        raise Invalido('Escolha o cartão de crédito da compra.')
    valor = _parse_valor(request.POST.get('valor'))
    if valor is None or valor <= 0:
        raise Invalido('Informe o valor da compra.')
    data = parse_date((request.POST.get('data_gasto') or '').strip())
    if data is None:
        raise Invalido('Informe a data da compra.')
    if data > timezone.localdate():
        raise Invalido('A data da compra não pode ser no futuro.')
    bruto = (request.POST.get('parcelas') or '').strip()
    if not bruto.isdigit() or not 1 <= int(bruto) <= PARCELAS_MAX:
        raise Invalido(f'Parcelas: de 1x (à vista) até {PARCELAS_MAX}x.')
    estabelecimento = (request.POST.get('estabelecimento') or '').strip()[:200]
    descricao = (request.POST.get('descricao') or '').strip()
    if not estabelecimento and not descricao:
        raise Invalido('Informe ao menos o estabelecimento ou a descrição da compra.')
    documento_bruto = (request.POST.get('documento') or '').strip()
    documento = documento_valido(documento_bruto) if documento_bruto else ''
    if documento_bruto and not documento:
        raise Invalido(f'O CNPJ/CPF "{documento_bruto}" não é válido. Confira ou deixe em branco.')
    if documento and e_da_empresa(documento):
        raise Invalido(f'O CNPJ {documento} é da própria Rede Confiança (quem comprou). '
                       'Informe o da loja onde a compra foi feita, ou deixe em branco.')
    return {
        'cartao': cartao, 'valor': valor, 'data_gasto': data, 'parcelas': int(bruto),
        'estabelecimento': estabelecimento, 'documento_estabelecimento': documento,
        'categoria_gasto': padronizar_categoria(request.POST.get('categoria') or ''),
        'descricao': descricao,
        'mercadinho': request.POST.get('mercadinho') in ('1', 'on', 'true') or fala_em_mercadinho(descricao),
    }


def _copiar_anexos(gasto, ticket, ids):
    """Os anexos marcados do chamado viram comprovantes do gasto (como vieram) e a 1ª imagem vira a foto."""
    from cartoes.ai import e_pdf
    from cartoes.models import GastoComprovante
    from cartoes.views import _comprovante_para_o_campo

    escolhidos = [a for a in anexos_aproveitaveis(ticket) if str(a.pk) in ids]
    copiados = 0
    for ordem, anexo in enumerate(escolhidos, start=1):
        try:
            with anexo.file.open('rb') as arq:
                conteudo = arq.read()
        except Exception:                                       # noqa: BLE001 — anexo é best-effort
            continue
        if not conteudo:
            continue
        nome = (anexo.original_filename or os.path.basename(anexo.file.name))[:255]
        tipo = 'application/pdf' if e_pdf(conteudo, anexo.content_type or '') else (anexo.content_type or '')
        GastoComprovante.objects.create(gasto=gasto, arquivo=ContentFile(conteudo, name=os.path.basename(nome)),
                                        nome_original=nome, content_type=tipo[:100], ordem=ordem)
        if not gasto.foto:
            arquivo = ContentFile(conteudo, name=os.path.basename(nome))
            arquivo.content_type = tipo
            foto = _comprovante_para_o_campo(arquivo)
            if foto:
                gasto.foto = foto
                gasto.origem = 'FOTO'
                gasto.save(update_fields=['foto', 'origem'])
        copiados += 1
    return copiados


@login_required
@require_POST
def importar_gasto_view(request, ticket_id):
    from cartoes.models import Gasto
    from core.middleware import log_action

    ticket = get_object_or_404(Ticket.objects.select_related('category', 'created_by'), pk=ticket_id)
    if not pode_ver_chamado(request.user, ticket):
        return _resposta(request, False, 'Você não tem permissão para ver este chamado.', ticket, status=403)
    if not e_cartao(ticket):
        return _resposta(request, False, 'Só chamados de Compras no Cartão de Crédito viram gasto no cartão.',
                         ticket, status=400)
    if not pode_importar_gasto(request.user):
        return _resposta(request, False, 'Lançar gasto de cartão não está liberado para o seu usuário.',
                         ticket, status=403)
    try:
        with transaction.atomic():
            Ticket.objects.select_for_update(of=('self',)).filter(pk=ticket.pk).first()  # clique duplo
            ja = gasto_do_chamado(ticket)
            if ja is not None:
                return _resposta(request, False, f'Este chamado já está no cartão final {ja.cartao.last4} '
                                 f'(gasto #{ja.pk}).', ticket, gasto=ja, status=409)
            dados = _ler_formulario(request)
            gasto = Gasto.objects.create(
                criado_por=request.user, ticket=ticket, origem='MANUAL',
                ia_dados={'importado_do_chamado': ticket.pk}, **dados)
            copiados = _copiar_anexos(gasto, ticket, set(request.POST.getlist('anexos')))
            cartao = dados['cartao']
            TicketLog.objects.create(
                ticket=ticket, user=request.user, old_status=ticket.status, new_status=ticket.status,
                observation=(f'Gasto lançado no cartão {cartao.get_bandeira_display()} final {cartao.last4}: '
                             f'R$ {gasto.valor} em {gasto.data_gasto:%d/%m/%Y} ({gasto.parcelas_texto})'
                             + (f', {copiados} comprovante(s) do chamado' if copiados else '') + '.'))
    except Invalido as exc:
        return _resposta(request, False, str(exc), ticket, status=400)
    log_action(request.user, 'TICKET_UPDATE',
               f'Chamado #{ticket.pk} importado como gasto #{gasto.pk} no cartão final {cartao.last4}', request)
    return _resposta(request, True, f'Gasto lançado no cartão final {cartao.last4} (gasto #{gasto.pk}).',
                     ticket, gasto=gasto)
