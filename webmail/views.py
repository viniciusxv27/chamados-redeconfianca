"""Telas e API do e-mail.

A página é uma só (``caixa``); pastas, lista, leitura e envio vêm por fetch.
Toda chamada usa a conta do próprio usuário logado — não existe parâmetro de
conta, então ninguém lê a caixa de outro trocando um número na URL.
"""
import json
import logging
import mimetypes
import re

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from . import cliente
from .conteudo import limpar_assinatura
from .models import ContaEmail

logger = logging.getLogger(__name__)

TENTATIVAS = 5              # senhas erradas seguidas antes de esperar
CONTADOR_SEGUNDOS = 90      # quanto tempo o número do menu vale sem ir ao servidor
JANELA_TENTATIVAS = 15 * 60


def _dominios():
    return [d.strip().lower() for d in (settings.WEBMAIL_DOMINIOS or '').split(',') if d.strip()]


def _conta(request):
    return ContaEmail.objects.filter(usuario=request.user).select_related('usuario').first()


def _esquecer_menu(user_id):
    from .context_processors import chave_tem_conta
    cache.delete_many([chave_tem_conta(user_id), chave_nao_lidas(user_id), chave_contador_falhou(user_id)])


def _erro(exc, conta=None):
    """Erro do servidor de e-mail → JSON; senha recusada pede para entrar de novo."""
    if isinstance(exc, cliente.SenhaRecusada) and conta is not None:
        ContaEmail.objects.filter(pk=conta.pk).update(senha_recusada=True, ultimo_erro=str(exc)[:300])
        cliente.esquecer(conta.pk)
        _esquecer_menu(conta.usuario_id)
        return JsonResponse({'ok': False, 'erro': str(exc), 'reconectar': True}, status=401)
    if isinstance(exc, cliente.ServidorFora) and conta is not None:
        ContaEmail.objects.filter(pk=conta.pk).update(ultimo_erro=str(exc)[:300])
    return JsonResponse({'ok': False, 'erro': str(exc)}, status=getattr(exc, 'status', 400))


def _api(funcao):
    """Exige conta conectada, roda a função e transforma erro em JSON."""
    def embrulho(request, *args, **kwargs):
        conta = _conta(request)
        if conta is None or conta.senha_recusada:
            return JsonResponse({'ok': False, 'erro': 'Conecte seu e-mail.', 'reconectar': True}, status=401)
        try:
            resposta = funcao(request, conta, *args, **kwargs)
        except cliente.ErroEmail as exc:
            return _erro(exc, conta)
        agora = timezone.now()
        if not conta.ultimo_acesso or (agora - conta.ultimo_acesso).total_seconds() > 300:
            ContaEmail.objects.filter(pk=conta.pk).update(ultimo_acesso=agora, ultimo_erro='')
        return resposta
    embrulho.__name__ = funcao.__name__
    embrulho.__doc__ = funcao.__doc__
    return login_required(embrulho)


# ── Páginas ───────────────────────────────────────────────────────────────

@login_required
def caixa(request):
    conta = _conta(request)
    if conta is None or conta.senha_recusada:
        return render(request, 'webmail/conectar.html', {
            'conta': conta,
            'dominio': (_dominios() or [''])[0],
            'servidor': cliente._host_imap('@' + ((_dominios() or [''])[0]))[0],
        })
    nome = conta.remetente or conta.email
    return render(request, 'webmail/caixa.html', {
        'conta': conta,
        'iniciais': ''.join(p[0] for p in nome.split()[:2]).upper() or conta.email[:1].upper(),
        'assinatura_padrao': _assinatura_padrao(request.user, conta),
    })


COR_ASSINATURA = '#581c81'
ENDERECO_ASSINATURA = 'Rua das Palmeiras, 710 - 1º Andar Sala 101 - Santa Lúcia<br>CEP 29056-210 | Vitória - ES'


def _nome_bonito(nome):
    """'MARIA DA SILVA' → 'Maria da Silva' (como a Central de E-mails faz); nome já escrito fica como está."""
    nome = ' '.join((nome or '').split())
    if not nome or nome != nome.upper():
        return nome
    partes = nome.lower().title().split(' ')
    return ' '.join(p.lower() if i and p.lower() in ('da', 'de', 'do', 'das', 'dos', 'e') else p
                    for i, p in enumerate(partes))


def _telefone_bonito(tel):
    d = re.sub(r'\D', '', tel or '')
    if len(d) > 11 and d.startswith('55'):
        d = d[2:]
    if len(d) == 11:
        return f'({d[:2]}) {d[2]} {d[3:7]}-{d[7:]}', d
    if len(d) == 10:
        return f'({d[:2]}) {d[2:6]}-{d[6:]}', d
    return (tel or '').strip(), d


def assinatura_modelo(nome, cargo, telefone, email):
    """A assinatura padrão da Rede Confiança — o mesmo modelo do webmail do servidor
    (Roundcube, ~/Downloads/migra/webmail/rc_marca/assinatura.php): logo à esquerda; nome,
    cargo, e-mail, telefone e endereço à direita, em roxo.

    A logo vai pelo endereço do estático; no envio ela vira imagem embutida (cid:) da própria
    mensagem (cliente.montar), então aparece para quem recebe sem depender do portal.
    """
    from django.templatetags.static import static
    from django.utils.html import escape as e
    cor = COR_ASSINATURA
    nome, cargo = _nome_bonito(nome), ' '.join((cargo or '').split())
    tel_txt, tel_dig = _telefone_bonito(telefone)
    topo = ''
    if nome:
        topo += (f'<h1 style="margin:0;font-size:18px;font-weight:900;color:{cor};line-height:1;text-align:left">'
                 f'{e(nome)}</h1>')
    if cargo:
        topo += f'<p style="margin:2px 0 0 0;font-size:12px;color:{cor};font-weight:400;text-align:left">{e(cargo)}</p>'
    contato = f'<a style="color:{cor};text-decoration:none" href="mailto:{e(email)}">{e(email)}</a>'
    if tel_txt:
        href = ('tel:+55' if len(tel_dig) >= 10 else 'tel:') + tel_dig
        contato += f'<br><a style="color:{cor};text-decoration:none" href="{e(href)}">{e(tel_txt)}</a>'
    linhas = f'<tr><td style="padding-bottom:4px;text-align:left">{topo}</td></tr>' if topo else ''
    linhas += (f'<tr><td style="padding-bottom:6px;text-align:left"><p style="margin:0;font-size:11px;color:{cor};'
               f'line-height:1.3;text-align:left">{contato}</p></td></tr>'
               f'<tr><td style="text-align:left"><p style="margin:0;font-size:10px;color:{cor};line-height:1.3;'
               f'text-align:left">{ENDERECO_ASSINATURA}<br><a style="color:{cor};text-decoration:none" '
               f'href="https://redeconfianca.com.br/">www.redeconfianca.com.br</a></p></td></tr>')
    return (
        '<div style="max-width:450px;background-color:#ffffff">'
        '<p><span style="font-size:10pt;font-family:Montserrat,Arial,sans-serif;color:#591d82">Atenciosamente,</span></p>'
        '<table style="font-family:Montserrat,Arial,sans-serif;background-color:#ffffff;text-align:left" '
        'border="0" cellspacing="0" cellpadding="0"><tbody><tr>'
        '<td style="padding-right:12px;padding-left:10px;vertical-align:middle;text-align:center;width:120px">'
        f'<img src="{static(cliente.IMAGEM_ASSINATURA)}" width="120" height="67" alt="Rede Confiança"></td>'
        '<td style="vertical-align:middle;text-align:left"><table style="text-align:left" border="0" '
        f'cellspacing="0" cellpadding="0"><tbody>{linhas}</tbody></table></td></tr></tbody></table></div>'
    )


def _assinatura_padrao(user, conta):
    return assinatura_modelo(user.get_full_name() or conta.remetente or user.username,
                             getattr(user, 'job_title', '') or '', '', conta.email)


@login_required
@require_POST
def conectar(request):
    email = (request.POST.get('email') or '').strip().lower()
    senha = request.POST.get('senha') or ''
    dominios = _dominios()
    if email and '@' not in email and dominios:
        email = f'{email}@{dominios[0]}'          # como no webmail: "joao" vale joao@redeconfianca.com
    if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
        messages.error(request, 'Digite o e-mail completo, como nome@' + (dominios[0] if dominios else 'empresa.com.br') + '.')
        return redirect('webmail:caixa')
    if dominios and email.split('@')[-1] not in dominios:
        messages.error(request, 'Use o seu e-mail institucional (@' + ', @'.join(dominios) + ').')
        return redirect('webmail:caixa')
    if not senha:
        messages.error(request, 'Digite a senha do e-mail.')
        return redirect('webmail:caixa')

    chave = f'webmail:tentativas:{request.user.pk}'
    tentativas = cache.get(chave, 0)
    if tentativas >= TENTATIVAS:
        messages.error(request, 'Muitas tentativas com senha errada. Espere 15 minutos e tente de novo.')
        return redirect('webmail:caixa')
    try:
        cliente.testar_login(email, senha)
    except cliente.SenhaRecusada:
        cache.set(chave, tentativas + 1, JANELA_TENTATIVAS)
        messages.error(request, 'E-mail ou senha não conferem no servidor de e-mail.')
        return redirect('webmail:caixa')
    except cliente.ErroEmail as exc:
        messages.error(request, f'Não consegui falar com o servidor de e-mail: {exc}')
        return redirect('webmail:caixa')
    cache.delete(chave)

    conta = ContaEmail.objects.filter(usuario=request.user).first() or ContaEmail(usuario=request.user)
    trocou = conta.pk and conta.email != email
    conta.email = email
    conta.definir_senha(senha)
    if trocou or not conta.pk:
        conta.nome_exibicao = request.user.get_full_name() or ''
    conta.ultimo_acesso = timezone.now()
    conta.save()
    cliente.esquecer(conta.pk)
    _esquecer_menu(request.user.pk)
    messages.success(request, f'Pronto! {email} está ligado ao seu usuário do portal.')
    return redirect('webmail:caixa')


@login_required
@require_POST
def desconectar(request):
    conta = _conta(request)
    if conta is not None:
        cliente.esquecer(conta.pk)
        conta.delete()
        _esquecer_menu(request.user.pk)
        messages.success(request, 'E-mail desconectado. A senha foi apagada do portal.')
    return redirect('webmail:caixa')


@login_required
@require_POST
def preferencias(request):
    conta = _conta(request)
    if conta is None:
        return JsonResponse({'ok': False, 'erro': 'Conecte seu e-mail.'}, status=401)
    conta.nome_exibicao = (request.POST.get('nome_exibicao') or '').strip()[:150]
    conta.assinatura = limpar_assinatura(request.POST.get('assinatura') or '')[:20000]
    campos = ['nome_exibicao', 'assinatura', 'atualizada_em']
    if 'avisar_novos' in request.POST:
        conta.avisar_novos = request.POST.get('avisar_novos') == '1'
        campos.append('avisar_novos')
    conta.save(update_fields=campos)
    return JsonResponse({'ok': True, 'assinatura': conta.assinatura, 'nome_exibicao': conta.nome_exibicao,
                         'avisar_novos': conta.avisar_novos})


@login_required
@require_GET
def assinatura(request):
    """A assinatura padrão montada com o nome, o cargo e o telefone digitados na tela."""
    conta = _conta(request)
    if conta is None:
        return JsonResponse({'ok': False, 'erro': 'Conecte seu e-mail.'}, status=401)
    g = request.GET
    return JsonResponse({'ok': True, 'html': assinatura_modelo(
        g.get('nome', '')[:80], g.get('cargo', '')[:80], g.get('telefone', '')[:30], conta.email)})


# ── API ───────────────────────────────────────────────────────────────────

@_api
@require_GET
def api_pastas(request, conta):
    pastas = cliente.executar(conta, cliente.pastas)
    entrada = next((p for p in pastas if p['papel'] == 'entrada'), None)
    if entrada:
        guardar_nao_lidas(request.user.pk, entrada['nao_lidas'])
    return JsonResponse({'ok': True, 'pastas': pastas})


@_api
@require_POST
def api_criar_pasta(request, conta):
    nome = cliente.executar(conta, lambda s: cliente.criar_pasta(s, request.POST.get('nome')))
    return JsonResponse({'ok': True, 'id': nome})


def _int(valor, padrao=1):
    try:
        return int(valor)
    except (TypeError, ValueError):
        return padrao


@_api
@require_GET
def api_lista(request, conta):
    pasta = request.GET.get('pasta') or 'INBOX'
    busca = (request.GET.get('busca') or '').strip()[:200]
    filtro = request.GET.get('filtro') or ''
    no_texto = None
    if busca and request.GET.get('texto') == '1':
        # O que a busca no corpo (api_busca_texto, em segundo plano) já achou para esta marca da pasta.
        def no_texto(marca):
            achado = cache.get(_chave_texto(conta, pasta, busca, filtro, marca))
            return achado.get('uids') if isinstance(achado, dict) else None
    dados = cliente.executar(conta, lambda s: cliente.listar(
        s, pasta, _int(request.GET.get('pagina')), busca, filtro, no_texto=no_texto))
    return JsonResponse({'ok': True, **dados})


# ── Busca no texto das mensagens (em segundo plano) ───────────────────────
# Assunto/remetente/destinatário respondem em ~0,2 s; o corpo, sem índice de texto no
# servidor, leva segundos. A tela mostra a primeira parte na hora e pergunta por aqui
# até a segunda ficar pronta. O resultado fica no cache compartilhado (Redis) para
# qualquer worker responder, preso à marca da pasta: chegou e-mail, a busca é refeita.

TEXTO_SEGUNDOS = 600
TEXTO_RODANDO_SEGUNDOS = 180


def _chave_texto(conta, pasta, busca, filtro, marca):
    import hashlib
    bruto = f'{conta.pk}|{conta.credencial_em.isoformat()}|{pasta}|{busca.lower()}|{filtro}|{marca}'
    return 'webmail:texto:' + hashlib.sha1(bruto.encode('utf-8')).hexdigest()


def _buscar_texto_em_thread(conta_pk, pasta, busca, filtro, chave):
    from django.db import close_old_connections
    close_old_connections()
    try:
        conta = ContaEmail.objects.select_related('usuario').get(pk=conta_pk)
        cliente.buscar_no_texto(conta, pasta, busca, filtro, ao_achar=lambda uids, parcial: cache.set(
            chave, {'uids': uids, 'parcial': parcial}, TEXTO_SEGUNDOS))
    except cliente.ErroEmail as exc:
        cache.set(chave, {'erro': str(exc)}, 60)
    except Exception as exc:  # noqa: BLE001 — a busca de fundo nunca derruba nada
        logger.warning('Busca no texto falhou: %s', exc, exc_info=True)
        cache.set(chave, {'erro': 'A busca no texto não terminou.'}, 60)
    finally:
        cache.delete(chave + ':rodando')
        close_old_connections()


@_api
@require_GET
def api_busca_texto(request, conta):
    """Começa (uma vez só) ou acompanha a busca no corpo. {'estado': 'procurando'|'pronto'|'erro'}."""
    import threading
    pasta = request.GET.get('pasta') or 'INBOX'
    busca = (request.GET.get('busca') or '').strip()[:200]
    filtro = request.GET.get('filtro') or ''
    if len(busca) < 2:
        return JsonResponse({'ok': True, 'estado': 'pronto', 'total': 0})
    marca = cliente.executar(conta, lambda s: cliente.marca(s, pasta))
    chave = _chave_texto(conta, pasta, busca, filtro, marca)
    achado = cache.get(chave)
    if isinstance(achado, dict):
        if 'erro' in achado:
            return JsonResponse({'ok': True, 'estado': 'erro', 'erro': achado['erro']})
        if not achado.get('parcial'):
            return JsonResponse({'ok': True, 'estado': 'pronto', 'total': len(achado['uids'])})
        # Os últimos 90 dias já foram; o resto da caixa ainda está sendo lido.
        rodando = cache.get(chave + ':rodando') is not None
        return JsonResponse({'ok': True, 'estado': 'parcial' if rodando else 'erro', 'total': len(achado['uids']),
                             **({} if rodando else {'erro': 'A busca nas mensagens antigas não terminou.'})})
    # cache.add é atômico: só um pedido (de qualquer worker) dispara a busca.
    if cache.add(chave + ':rodando', 1, TEXTO_RODANDO_SEGUNDOS) or cache.get(chave + ':rodando') is None:
        threading.Thread(target=_buscar_texto_em_thread, args=(conta.pk, pasta, busca, filtro, chave),
                         daemon=True, name=f'webmail-texto-{conta.pk}').start()
    return JsonResponse({'ok': True, 'estado': 'procurando'})


@_api
@require_GET
def api_mensagem(request, conta):
    pasta = request.GET.get('pasta') or 'INBOX'
    uid = _int(request.GET.get('uid'), 0)
    if not uid:
        return JsonResponse({'ok': False, 'erro': 'Mensagem inválida.'}, status=400)
    dados = cliente.executar(conta, lambda s: cliente.ler(
        s, pasta, uid, imagens=request.GET.get('imagens') == '1'))
    if dados.get('era_nao_lida') and pasta.upper() == 'INBOX':
        # Acabou de ser lida: o número do menu desce junto, sem ir ao servidor.
        n = cache.get(chave_nao_lidas(request.user.pk))
        if n:
            guardar_nao_lidas(request.user.pk, n - 1)
    return JsonResponse({'ok': True, 'mensagem': dados})


@login_required
@require_GET
def api_csrf(request):
    """Token CSRF novo para a caixa aberta há horas (01/12/2026): o da página pode ter vencido."""
    from django.middleware.csrf import get_token
    return JsonResponse({'ok': True, 'csrf': get_token(request)})


@_api
@require_POST
def api_acao(request, conta):
    try:
        corpo = json.loads(request.body or b'{}')
    except ValueError:
        corpo = {}
    pasta = corpo.get('pasta') or 'INBOX'
    volta = {}
    resultado = cliente.executar(conta, lambda s: cliente.acao(
        s, pasta, corpo.get('uids') or [], corpo.get('acao') or '', corpo.get('destino') or '', volta=volta))
    # Lida/não lida, mover, excluir: o número do menu é recontado na próxima página.
    cache.delete(chave_nao_lidas(request.user.pk))
    if volta.get('pasta') == 'INBOX':
        # Voltou para a entrada pela mão da pessoa (restaurar, desfazer): não é e-mail novo.
        from .avisos import ignorar
        ignorar(conta.pk, volta.get('uids'))
    # ``desfazer``: onde as mensagens foram parar, para o Ctrl+Z da tela trazer de volta.
    return JsonResponse({'ok': True, 'resultado': resultado, 'desfazer': volta or None})


@_api
@require_GET
def api_conversa(request, conta):
    """A linha do tempo da conversa: o que chegou e o que a pessoa respondeu, em ordem."""
    pasta = request.GET.get('pasta') or 'INBOX'
    uid = _int(request.GET.get('uid'), 0)
    if not uid:
        return JsonResponse({'ok': False, 'erro': 'Mensagem inválida.'}, status=400)
    itens = cliente.executar(conta, lambda s: cliente.conversa(s, pasta, uid, eu=conta.email))
    return JsonResponse({'ok': True, 'mensagens': itens})


@_api
@require_GET
def api_resumo(request, conta):
    return JsonResponse({'ok': True, **cliente.executar(conta, cliente.resumo)})


@_api
@require_GET
def api_novidades(request, conta):
    dados = cliente.executar(conta, cliente.novidades)
    guardar_nao_lidas(request.user.pk, dados['nao_lidas'])
    return JsonResponse({'ok': True, **dados})


# ── O número do menu lateral ──────────────────────────────────────────────
# Toda página do portal mostra as não lidas ao lado de "E-mail". Ir ao servidor
# de e-mail a cada página seria caro; o número fica no cache por pouco tempo,
# é atualizado por quem já conversa com a caixa (a própria tela do e-mail) e,
# fora dela, por uma chamada leve que a página faz depois de carregar.

def chave_nao_lidas(user_id):
    return f'webmail:nao_lidas:{user_id}'


CONTADOR_FALHOU_SEGUNDOS = 120


def chave_contador_falhou(user_id):
    return f'webmail:contador_falhou:{user_id}'


def guardar_nao_lidas(user_id, n):
    cache.set(chave_nao_lidas(user_id), int(n or 0), CONTADOR_SEGUNDOS)


@login_required
@require_GET
def api_contador(request):
    """Não lidas da caixa de entrada, para a bolinha do menu."""
    n = cache.get(chave_nao_lidas(request.user.pk))
    if n is not None:
        return JsonResponse({'ok': True, 'nao_lidas': n})
    if cache.get(chave_contador_falhou(request.user.pk)):
        return JsonResponse({'ok': False, 'nao_lidas': None})
    conta = _conta(request)
    if conta is None or conta.senha_recusada:
        return JsonResponse({'ok': True, 'nao_lidas': 0, 'conectado': False})
    try:
        n = cliente.executar(conta, cliente.novidades)['nao_lidas']
    except cliente.SenhaRecusada as exc:
        # Senha trocada no servidor: para de tentar (cada tentativa errada conta para o bloqueio do
        # IP do portal inteiro) e a tela do e-mail pede para entrar de novo.
        _erro(exc, conta)
        return JsonResponse({'ok': True, 'nao_lidas': 0, 'conectado': False})
    except cliente.ErroEmail as exc:
        # Sem número novo: não tenta de novo a cada página por CONTADOR_FALHOU_SEGUNDOS.
        cache.set(chave_contador_falhou(request.user.pk), 1, CONTADOR_FALHOU_SEGUNDOS)
        if isinstance(exc, cliente.ServidorFora):
            ContaEmail.objects.filter(pk=conta.pk).update(ultimo_erro=str(exc)[:300])
        return JsonResponse({'ok': False, 'nao_lidas': None})
    guardar_nao_lidas(request.user.pk, n)
    return JsonResponse({'ok': True, 'nao_lidas': n})


@_api
@require_GET
def api_contatos(request, conta):
    """Quem já tem e-mail institucional ligado no portal — para o campo Para."""
    termo = (request.GET.get('q') or '').strip()
    if len(termo) < 2:
        return JsonResponse({'ok': True, 'contatos': []})
    from django.db.models import Q
    contas = (ContaEmail.objects.select_related('usuario', 'usuario__sector')
              .filter(Q(email__icontains=termo) | Q(nome_exibicao__icontains=termo)
                      | Q(usuario__first_name__icontains=termo) | Q(usuario__last_name__icontains=termo))
              .exclude(pk=conta.pk)[:8])
    return JsonResponse({'ok': True, 'contatos': [{
        'nome': c.remetente or c.usuario.get_full_name(),
        'email': c.email,
        'setor': c.usuario.sector.name if c.usuario.sector else '',
    } for c in contas]})


def _baixar(nome, mime, dado, inline):
    seguro_inline = inline and (mime.startswith('image/') and mime != 'image/svg+xml' or mime == 'application/pdf')
    resposta = HttpResponse(dado, content_type=mime if seguro_inline else (mime or 'application/octet-stream'))
    nome_ascii = re.sub(r'[^\w.\- ]', '_', nome.encode('ascii', 'replace').decode())[:150] or 'anexo'
    from urllib.parse import quote
    resposta['Content-Disposition'] = (
        f'{"inline" if seguro_inline else "attachment"}; filename="{nome_ascii}"; '
        f"filename*=UTF-8''{quote(nome)}")
    resposta['X-Content-Type-Options'] = 'nosniff'
    if mime != 'application/pdf':          # o leitor de PDF do navegador não abre com sandbox
        resposta['Content-Security-Policy'] = "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; sandbox"
    resposta['Cache-Control'] = 'private, max-age=300'
    return resposta


@_api
@require_GET
def anexo(request, conta):
    pasta = request.GET.get('pasta') or 'INBOX'
    nome, mime, dado = cliente.executar(conta, lambda s: cliente.anexo(
        s, pasta, _int(request.GET.get('uid'), 0), request.GET.get('secao') or ''))
    return _baixar(nome, mime, dado, request.GET.get('inline') == '1')


@_api
@require_GET
def original(request, conta):
    pasta = request.GET.get('pasta') or 'INBOX'
    uid = _int(request.GET.get('uid'), 0)
    dado = cliente.executar(conta, lambda s: cliente.original(s, pasta, uid))
    return _baixar(f'mensagem-{uid}.eml', 'message/rfc822', dado, False)


@login_required
@require_GET
def janela(request):
    """O e-mail sozinho, numa janela própria (duplo clique na lista).

    Pedido: "Ao clicar 2 vezes no email, deve abrir o conteudo do email em uma
    outra janela". Mesmo conteúdo limpo da leitura (cliente.ler), sem a caixa em volta.
    """
    conta = _conta(request)
    if conta is None or conta.senha_recusada:
        return redirect('webmail:caixa')
    pasta = request.GET.get('pasta') or 'INBOX'
    uid = _int(request.GET.get('uid'), 0)
    imagens = request.GET.get('imagens') == '1'
    contexto = {'pasta': pasta, 'uid': uid, 'msg': None, 'erro': ''}
    status = 200
    if not uid:
        contexto['erro'], status = 'Mensagem inválida.', 400
    else:
        try:
            msg = cliente.executar(conta, lambda s: cliente.ler(s, pasta, uid, imagens=imagens))
        except cliente.ErroEmail as exc:
            if isinstance(exc, cliente.SenhaRecusada):
                _erro(exc, conta)
                return redirect('webmail:caixa')
            contexto['erro'], status = str(exc), getattr(exc, 'status', 400)
        else:
            if msg.get('era_nao_lida') and pasta.upper() == 'INBOX':
                n = cache.get(chave_nao_lidas(request.user.pk))
                if n:
                    guardar_nao_lidas(request.user.pk, n - 1)
            from urllib.parse import urlencode
            for a in msg.get('anexos') or []:
                base = {'pasta': pasta, 'uid': uid, 'secao': a['secao']}
                a['url'] = f"{reverse('webmail:anexo')}?{urlencode({**base, 'inline': '0'})}"
                if a['mime'].startswith('image/') or a['mime'] == 'application/pdf':
                    a['url_ver'] = f"{reverse('webmail:anexo')}?{urlencode({**base, 'inline': '1'})}"
            if msg.get('data'):
                from datetime import datetime
                try:
                    msg['data_obj'] = timezone.localtime(datetime.fromisoformat(msg['data']))
                except (ValueError, TypeError):
                    msg['data_obj'] = None
            contexto['msg'] = msg
            contexto['url_imagens'] = f"{request.path}?{urlencode({'pasta': pasta, 'uid': uid, 'imagens': '1'})}"
            contexto['url_original'] = f"{reverse('webmail:original')}?{urlencode({'pasta': pasta, 'uid': uid})}"
            contexto['url_caixa'] = reverse('webmail:caixa') + '#' + urlencode(
                {**({'pasta': pasta} if pasta != 'INBOX' else {}), 'm': uid})
    resposta = render(request, 'webmail/janela.html', contexto, status=status)
    resposta['Cache-Control'] = 'private, no-store'
    resposta['Referrer-Policy'] = 'no-referrer'
    return resposta


def _emls(p):
    """[(pasta, uid)] das mensagens encaminhadas como anexo (campo ``encaminhar_eml``, JSON)."""
    try:
        itens = json.loads(p.get('encaminhar_eml') or '[]')
    except ValueError:
        return []
    saida = []
    for item in itens[:20] if isinstance(itens, list) else []:
        if isinstance(item, dict) and _int(item.get('uid'), 0) and item.get('pasta'):
            saida.append((str(item['pasta'])[:300], _int(item['uid'], 0)))
    return saida


def _ler_envio(request, conta, rascunho):
    anexos = []
    for arquivo in request.FILES.getlist('anexos'):
        mime = arquivo.content_type or mimetypes.guess_type(arquivo.name)[0] or 'application/octet-stream'
        anexos.append((arquivo.name, mime, arquivo.read()))
    p = request.POST
    encaminhar = p.get('encaminhar_pasta'), _int(p.get('encaminhar_uid'), 0)
    if encaminhar[1]:
        manter = set(p.getlist('encaminhar_anexo'))
        anexos += [a for a in cliente.executar(conta, lambda s: cliente.anexos_de(s, encaminhar[0], encaminhar[1]))
                   if not manter or a[0] in manter]
    # Várias mensagens encaminhadas de uma vez: cada uma vai inteira, como anexo .eml.
    for pasta, uid in _emls(p):
        dado = cliente.executar(conta, lambda s, pasta=pasta, uid=uid: cliente.original(s, pasta, uid))
        anexos.append((cliente.nome_eml(dado, uid), 'message/rfc822', dado))
    return cliente.montar(
        conta, para=p.get('para', ''), cc=p.get('cc', ''), cco=p.get('cco', ''),
        assunto=p.get('assunto', ''), html_corpo=p.get('corpo', ''), anexos=anexos,
        responde_a=p.get('responde_a', ''), referencias=p.get('referencias', ''), rascunho=rascunho)


@_api
@require_POST
def api_enviar(request, conta):
    msg, destinos = _ler_envio(request, conta, rascunho=False)
    recusados = cliente.enviar(conta, msg, destinos)
    p = request.POST
    respondida = (p.get('respondida_pasta'), p.get('respondida_uid')) if p.get('respondida_uid') else None
    encaminhadas = _emls(p)
    if _int(p.get('encaminhar_uid'), 0):
        encaminhadas.append((p.get('encaminhar_pasta') or 'INBOX', _int(p.get('encaminhar_uid'), 0)))
    aviso = ''
    try:
        aviso = cliente.executar(conta, lambda s: cliente.depois_do_envio(
            s, msg, destinos, rascunho_uid=p.get('rascunho_uid') or None, respondida=respondida,
            encaminhadas=encaminhadas)) or ''
    except cliente.ErroEmail as exc:
        logger.warning('Envio feito; arrumação depois falhou: %s', exc)
        aviso = 'Enviado, mas a cópia não foi guardada em Enviados.'
    return JsonResponse({'ok': True, 'recusados': list(recusados), 'aviso': aviso})


@_api
@require_POST
def api_rascunho(request, conta):
    msg, _ = _ler_envio(request, conta, rascunho=True)
    uid = cliente.executar(conta, lambda s: cliente.salvar_rascunho(s, msg, request.POST.get('rascunho_uid') or None))
    return JsonResponse({'ok': True, 'uid': uid})
