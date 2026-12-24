"""Aviso no grupo do WhatsApp quando um suporte é aberto (24/12/2026).

Cada categoria tem o ID do grupo da Evolution e uma chave de ligar, na edição da categoria em
/projects/support/admin/template/. O envio roda em segundo plano: falha do WhatsApp não atrapalha a abertura e fica
escrita na categoria, para quem gere ver.
"""
import logging
import re

from django.conf import settings

logger = logging.getLogger(__name__)

ID_DE_GRUPO = re.compile(r'(\d{15,25}|\d{8,15}-\d{8,12})@g\.us')
CPF = re.compile(r'(?<!\d)\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)')


def ler_id(texto):
    """O ID como a Evolution entende (aceita sem o ``@g.us`` e no formato da Z-API). '' se vazio; None se não é de grupo."""
    from cursos.models import jid_do_grupo
    jid = jid_do_grupo(str(texto or ''))
    return jid if not jid or ID_DE_GRUPO.fullmatch(jid) else None


def aplicar(categoria, dados):
    """Põe na categoria (sem salvar) o que veio da edição. Devolve o erro, ou ''."""
    if 'grupo_whatsapp' not in dados and 'avisar_grupo' not in dados:
        return ''
    grupo = ler_id(dados.get('grupo_whatsapp', categoria.grupo_whatsapp))
    if grupo is None:
        return 'Este ID não é de um grupo do WhatsApp. Ele se parece com 120363000000000000@g.us.'
    ligado = bool(dados.get('avisar_grupo', categoria.avisar_grupo))
    if ligado and not grupo:
        return 'Para ativar a mensagem, informe o ID do grupo.'
    if grupo != categoria.grupo_whatsapp or not ligado:
        categoria.grupo_whatsapp_erro = ''
    categoria.grupo_whatsapp, categoria.avisar_grupo = grupo, ligado
    return ''


def _sem_cpf(texto):
    from vendas.slv import cpf_valido
    return CPF.sub(lambda m: '(CPF no suporte)' if cpf_valido(m.group()) else m.group(), texto)


def mensagem(chat, texto):
    texto = _sem_cpf((texto or '').strip())
    quem = chat.user.get_full_name() or chat.user.username
    loja = getattr(chat.user, 'sector', None)
    base = (getattr(settings, 'BASE_URL', '') or '').rstrip('/')
    return '\n'.join([
        '🎧 *Novo suporte aberto*',
        f'*{chat.category.name}* · {chat.category.sector.name}',
        f'Protocolo: {chat.protocol}',
        f'Aberto por: {quem}' + (f' ({loja.name})' if loja else ''),
        f'Assunto: {_sem_cpf(chat.title)}',
        '',
        texto[:600] + ('…' if len(texto) > 600 else ''),
        '',
        f'👉 Atender: {base}/projects/support/admin/template/',
    ])


def _enviar(chat_id, texto):
    from core import evolution

    from .models_chat import SupportCategory, SupportChat
    try:
        chat = SupportChat.objects.select_related('user__sector', 'category__sector').get(pk=chat_id)
        categoria = chat.category
        if not (categoria and categoria.avisar_grupo and categoria.grupo_whatsapp):
            return
        ok, detalhe = evolution.enviar_texto(categoria.grupo_whatsapp, mensagem(chat, texto))
        erro = '' if ok else (detalhe or 'Falha no envio')[:300]
        if erro != categoria.grupo_whatsapp_erro:
            # Só se o grupo ainda é o mesmo: trocado no meio do caminho, a falha é do antigo.
            SupportCategory.objects.filter(pk=categoria.pk, grupo_whatsapp=categoria.grupo_whatsapp).update(
                grupo_whatsapp_erro=erro)
        if erro:
            logger.warning('Suporte %s: aviso no grupo da categoria %s falhou: %s', chat.protocol, categoria.pk, erro)
    except Exception:  # noqa: BLE001
        logger.exception('Suporte %s: aviso no grupo falhou', chat_id)


def avisar_abertura(chat, texto):
    """Chamado por quem abre o suporte, depois de gravar. Nunca levanta erro nem segura quem abriu."""
    if chat.category_id and chat.category.avisar_grupo and chat.category.grupo_whatsapp:
        from core.utils import em_segundo_plano
        em_segundo_plano(_enviar, chat.pk, texto, nome='suporte-aviso-grupo')
