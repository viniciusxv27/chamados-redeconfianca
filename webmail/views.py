"""Telas e API do e-mail.

A página é uma só (``caixa``); pastas, lista, leitura e envio vêm por fetch.
Toda chamada usa a conta do próprio usuário logado — não existe parâmetro de
conta, então ninguém lê a caixa de outro trocando um número na URL.
"""
import json
import logging
import mimetypes
import re
import secrets

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.files.storage import default_storage
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from . import cliente
from .conteudo import limpar_assinatura
from .models import ConfigPasta, ContaEmail, RegraPasta

logger = logging.getLogger(__name__)

TENTATIVAS = 5              # senhas erradas seguidas antes de esperar
CONTADOR_SEGUNDOS = 90      # quanto tempo o número do menu vale sem ir ao servidor
JANELA_TENTATIVAS = 15 * 60


def _dominios():
    return [d.strip().lower() for d in (settings.WEBMAIL_DOMINIOS or '').split(',') if d.strip()]


def _conta(request):
    """A conta em uso (a ordenação põe ``em_uso`` primeiro)."""
    return ContaEmail.objects.filter(usuario=request.user).select_related('usuario').first()


def _contas(request):
    return list(ContaEmail.objects.filter(usuario=request.user).order_by('email'))


def _usar(conta):
    """Deixa ``conta`` em uso e as outras da pessoa guardadas."""
    ContaEmail.objects.filter(usuario_id=conta.usuario_id).exclude(pk=conta.pk).update(em_uso=False)
    ContaEmail.objects.filter(pk=conta.pk).update(em_uso=True)
    conta.em_uso = True
    _esquecer_menu(conta.usuario_id)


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
        # A caixa diz de qual conta é: trocou de conta em outra aba, esta não age na caixa errada.
        pedida = request.headers.get('X-Wm-Conta')
        if pedida and pedida != str(conta.pk):
            return JsonResponse({'ok': False, 'trocou': True,
                                 'erro': f'Você trocou para {conta.email} em outra aba. Recarregando…'}, status=409)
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
    nova = request.GET.get('nova') == '1' and conta is not None
    if conta is None or conta.senha_recusada or nova:
        return render(request, 'webmail/conectar.html', {
            'conta': None if nova else conta,
            'nova': nova,
            'outras': [c for c in _contas(request) if nova or c.pk != conta.pk],
            'dominio': (_dominios() or [''])[0],
            'servidor': cliente._host_imap('@' + ((_dominios() or [''])[0]))[0],
        })
    nome = conta.remetente or conta.email
    return render(request, 'webmail/caixa.html', {
        'conta': conta,
        'contas': _contas(request),
        'iniciais': ''.join(p[0] for p in nome.split()[:2]).upper() or conta.email[:1].upper(),
        'assinatura_padrao': _assinatura_padrao(request.user, conta),
        'limite_direto': cliente.LIMITE_ENVIO,
        'limite_grande': cliente.LIMITE_ARQUIVO_GRANDE,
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

    # Mais de um e-mail por pessoa (08/12/2026): o mesmo endereço atualiza a senha; outro endereço
    # vira mais uma conta, e a caixa passa a abrir nela. As regras de cada caixa ficam com ela.
    conta = ContaEmail.objects.filter(usuario=request.user, email=email).first()
    if conta is None:
        conta = ContaEmail(usuario=request.user, email=email, nome_exibicao=request.user.get_full_name() or '')
    conta.definir_senha(senha)
    conta.ultimo_acesso = timezone.now()
    conta.save()
    cliente.esquecer(conta.pk)
    _usar(conta)
    messages.success(request, f'Pronto! {email} está ligado ao seu usuário do portal.')
    return redirect('webmail:caixa')


@login_required
@require_POST
def desconectar(request):
    conta = _conta(request)
    if request.POST.get('conta'):
        conta = ContaEmail.objects.filter(usuario=request.user, pk=request.POST.get('conta')).first()
    if conta is not None:
        cliente.esquecer(conta.pk)
        RegraPasta.objects.filter(conta=conta).delete()
        email = conta.email
        conta.delete()
        _esquecer_menu(request.user.pk)
        outra = ContaEmail.objects.filter(usuario=request.user).first()
        if outra is not None and not outra.em_uso:
            _usar(outra)
        messages.success(request, f'{email} desconectado. A senha foi apagada do portal.'
                         + (f' A caixa agora abre em {outra.email}.' if outra else ''))
    return redirect('webmail:caixa')


@login_required
@require_POST
def trocar(request):
    """Troca a caixa para outro e-mail já ligado (o nome no topo da caixa)."""
    conta = ContaEmail.objects.filter(usuario=request.user, pk=request.POST.get('conta') or 0).first()
    if conta is None:
        messages.error(request, 'Esse e-mail não está ligado ao seu usuário.')
    else:
        _usar(conta)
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
    return JsonResponse({'ok': True, 'pastas': _arvore(conta, pastas)})


# ── Árvore de pastas e configuração de cada uma (09/12/2026) ──────────────
# Pedido: "Subpastas devem ficar recolhidas até serem abertas" e "Deve poder criar subpastas,
# renomear, organizar e mexer na configuração de cada uma".

CORES_PASTA = {'', '#f97316', '#ef4444', '#eab308', '#22c55e', '#06b6d4', '#3b82f6', '#8b5cf6', '#ec4899', '#64748b'}


def _configs(conta):
    from django.db import DatabaseError
    try:
        return {c.pasta: c for c in ConfigPasta.objects.filter(conta=conta)}
    except DatabaseError as exc:                 # tabela ainda não migrada neste banco
        logger.warning('Configuração das pastas indisponível: %s', exc)
        return {}


def _pai_de(p, por_caminho):
    """Id da pasta-mãe (pelo caminho visível), ou ''."""
    d = p.get('delim')
    if not d or d not in p['caminho']:
        return ''
    mae = por_caminho.get(p['caminho'].rsplit(d, 1)[0])
    return mae['id'] if mae else ''


def _arvore(conta, pastas):
    """As pastas com a configuração, a mãe e o número de filhas; em ordem de árvore (irmãs pela ordem)."""
    configs = _configs(conta)
    por_caminho = {p['caminho']: p for p in pastas}
    sistema = [p['id'] for p in pastas if p['papel']]
    for p in pastas:
        c = configs.get(p['id'])
        p['config'] = c.como_dict() if c else {'cor': '', 'contador': 'nao_lidas', 'escondida': False, 'ordem': 0}
        p['pai'] = _pai_de(p, por_caminho)
    filhas = {}
    for p in pastas:
        filhas[p['pai']] = filhas.get(p['pai'], 0) + 1
    por_id = {p['id']: p for p in pastas}

    def chave(p, visto=()):
        propria = ((0, sistema.index(p['id']), '') if p['papel'] and not p['pai']
                   else (1, p['config']['ordem'], p['nome'].lower()))
        mae = por_id.get(p['pai'])
        if mae is None or mae['id'] in visto:
            return (propria,)
        return chave(mae, visto + (p['id'],)) + (propria,)
    for p in pastas:
        p['filhas'] = filhas.get(p['id'], 0)
    return sorted(pastas, key=chave)


def _pasta_mudou(conta, antigo, novo, delim):
    """A pasta ``antigo`` virou ``novo`` (renomeada ou movida): regras e configurações vão junto."""
    if novo == antigo:
        return
    nome = next((p['caminho'] for p in cliente.executar(conta, cliente._listar_pastas) if p['id'] == novo), novo)
    RegraPasta.objects.filter(conta=conta, pasta=antigo).update(pasta=novo, pasta_nome=nome)
    ConfigPasta.objects.filter(conta=conta, pasta=novo).delete()
    ConfigPasta.objects.filter(conta=conta, pasta=antigo).update(pasta=novo)
    if delim:
        for r in RegraPasta.objects.filter(conta=conta, pasta__startswith=antigo + delim):
            r.pasta = novo + r.pasta[len(antigo):]
            r.pasta_nome = ''
            r.save(update_fields=['pasta', 'pasta_nome', 'atualizada_em'])
        for c in ConfigPasta.objects.filter(conta=conta, pasta__startswith=antigo + delim):
            c.pasta = novo + c.pasta[len(antigo):]
            c.save(update_fields=['pasta', 'atualizada_em'])


@_api
@require_POST
def api_mover_pasta(request, conta):
    antigo = (request.POST.get('pasta') or '').strip()
    novo, delim = cliente.executar(conta, lambda s: cliente.mover_pasta(s, antigo, (request.POST.get('pai') or '').strip()))
    _pasta_mudou(conta, antigo, novo, delim)
    return JsonResponse({'ok': True, 'id': novo})


@_api
@require_POST
def api_config_pasta(request, conta):
    pasta = (request.POST.get('pasta') or '').strip()
    p = next((x for x in cliente.executar(conta, cliente._listar_pastas) if x['id'] == pasta), None)
    if p is None:
        return JsonResponse({'ok': False, 'erro': 'Pasta não encontrada.'}, status=404)
    cor = (request.POST.get('cor') or '').strip().lower()
    if cor not in CORES_PASTA:
        return JsonResponse({'ok': False, 'erro': 'Cor inválida.'}, status=400)
    contador = request.POST.get('contador') or 'nao_lidas'
    if contador not in dict(ConfigPasta.CONTADORES):
        return JsonResponse({'ok': False, 'erro': 'Contador inválido.'}, status=400)
    escondida = request.POST.get('escondida') == '1'
    # 10/12/2026: Spam, Lixeira, Enviados… também se escondem do menu; só a Caixa de entrada fica sempre.
    if escondida and ((p.get('id') or '').upper() == 'INBOX' or p.get('papel') == 'entrada'):
        return JsonResponse({'ok': False, 'erro': 'A Caixa de entrada não pode ser escondida.'}, status=400)
    c, _ = ConfigPasta.objects.get_or_create(conta=conta, pasta=pasta)
    c.cor, c.contador, c.escondida = cor, contador, escondida
    c.save()
    return JsonResponse({'ok': True, 'config': c.como_dict()})


@_api
@require_POST
def api_ordenar_pasta(request, conta):
    """Sobe ou desce a pasta entre as irmãs (as do sistema ficam onde estão)."""
    pasta = (request.POST.get('pasta') or '').strip()
    direcao = -1 if request.POST.get('direcao') == 'subir' else 1
    pastas = _arvore(conta, [dict(p) for p in cliente.executar(conta, cliente._listar_pastas)])
    p = next((x for x in pastas if x['id'] == pasta), None)
    if p is None:
        return JsonResponse({'ok': False, 'erro': 'Pasta não encontrada.'}, status=404)
    if cliente.pasta_do_sistema(p) and not p['pai']:
        return JsonResponse({'ok': False, 'erro': 'As pastas do sistema ficam na ordem delas.'}, status=400)
    irmas = [x for x in pastas if x['pai'] == p['pai'] and not (x['papel'] and not x['pai'])]
    i = irmas.index(p)
    j = i + direcao
    if 0 <= j < len(irmas):
        irmas[i], irmas[j] = irmas[j], irmas[i]
        for n, x in enumerate(irmas):
            ConfigPasta.objects.update_or_create(conta=conta, pasta=x['id'], defaults={'ordem': n})
    return JsonResponse({'ok': True})


@_api
@require_POST
def api_criar_pasta(request, conta):
    nome = cliente.executar(conta, lambda s: cliente.criar_pasta(
        s, request.POST.get('nome'), pai=(request.POST.get('pai') or '').strip()))
    return JsonResponse({'ok': True, 'id': nome})


# ── Organizar: pastas e regras (05/12/2026) ───────────────────────────────
# Pedido: "Configurar corretamente as pastas pra ficar organizado, não tem a opção de
# configurar, configurar se sempre os emails daquele endereço especifico vai ir para a
# pasta e essas coisas". Renomear e apagar (vazia) as pastas da pessoa — as do sistema
# não — e regras "e-mails de <endereço ou domínio> vão sempre para a pasta X".

MAX_REGRAS = 100


def _regras(conta, so_ativas=False):
    from django.db import DatabaseError
    qs = RegraPasta.objects.filter(conta=conta)
    if so_ativas:
        qs = qs.filter(ativa=True)
    try:
        return [r.como_dict() for r in qs.order_by('pk')]
    except DatabaseError as exc:          # tabela ainda não migrada neste banco: a caixa segue sem regras
        logger.warning('Regras do e-mail indisponíveis: %s', exc)
        return []


def _registrar_movidas(conta, movidas):
    """Conta o que cada regra moveu e zera o número do menu (a entrada mudou)."""
    if not movidas:
        return 0
    from django.db.models import F
    agora = timezone.now()
    for pk, n in movidas.items():
        RegraPasta.objects.filter(pk=pk, conta=conta).update(movidas=F('movidas') + n, ultima_aplicacao=agora)
    cache.delete(chave_nao_lidas(conta.usuario_id))
    return sum(movidas.values())


def _ignorados(conta):
    """Mensagens que a pessoa pôs de volta na entrada (restaurou, desfez): a regra automática não as leva."""
    from .avisos import chave_ignorar
    return cache.get(chave_ignorar(conta.pk)) or []


@_api
@require_POST
def api_renomear_pasta(request, conta):
    antigo = (request.POST.get('pasta') or '').strip()
    novo, delim = cliente.executar(conta, lambda s: cliente.renomear_pasta(s, antigo, request.POST.get('nome')))
    # As regras e a configuração dela (e das subpastas) seguem a pasta.
    _pasta_mudou(conta, antigo, novo, delim)
    return JsonResponse({'ok': True, 'id': novo})


@_api
@require_POST
def api_apagar_pasta(request, conta):
    pasta = (request.POST.get('pasta') or '').strip()
    cliente.executar(conta, lambda s: cliente.apagar_pasta(s, pasta))
    regras = RegraPasta.objects.filter(conta=conta, pasta=pasta).delete()[0]
    ConfigPasta.objects.filter(conta=conta, pasta=pasta).delete()
    return JsonResponse({'ok': True, 'regras_apagadas': regras})


@_api
@require_GET
def api_regras(request, conta):
    return JsonResponse({'ok': True, 'regras': _regras(conta)})


@_api
@require_POST
def api_regra_salvar(request, conta):
    """Cria ou altera uma regra. ``aplicar=1``: move já o que está na caixa de entrada."""
    p = request.POST
    regra = None
    if p.get('id'):
        regra = RegraPasta.objects.filter(conta=conta, pk=_int(p.get('id'), 0)).first()
        if regra is None:
            return JsonResponse({'ok': False, 'erro': 'Regra não encontrada.'}, status=404)
    if regra is not None and 'remetente' not in p:
        regra.ativa = p.get('ativa') == '1'          # só ligar/desligar
        regra.save(update_fields=['ativa', 'atualizada_em'])
        return JsonResponse({'ok': True, 'regra': regra.como_dict(), 'movidas': 0})

    remetente = cliente.normalizar_remetente(p.get('remetente'))
    assunto = ' '.join((p.get('assunto') or '').split())[:200]
    pasta = (p.get('pasta') or '').strip()
    destino = next((x for x in cliente.executar(conta, cliente._listar_pastas) if x['id'] == pasta), None)
    if destino is None:
        return JsonResponse({'ok': False, 'erro': 'Escolha a pasta para onde os e-mails vão.'}, status=400)
    if destino['papel'] == 'entrada':
        return JsonResponse({'ok': False, 'erro': 'Escolha uma pasta diferente da caixa de entrada.'}, status=400)
    if regra is None:
        # A mesma regra de novo (mesmo remetente e assunto): só troca a pasta.
        regra = RegraPasta.objects.filter(conta=conta, remetente=remetente, assunto__iexact=assunto).first()
    if regra is None:
        if RegraPasta.objects.filter(conta=conta).count() >= MAX_REGRAS:
            return JsonResponse({'ok': False, 'erro': f'Limite de {MAX_REGRAS} regras: apague alguma antes.'},
                                status=400)
        regra = RegraPasta(conta=conta)
    regra.remetente, regra.assunto, regra.pasta = remetente, assunto, pasta
    regra.pasta_nome = destino['caminho'] if not destino['papel'] else destino['nome']
    if 'ativa' in p or not regra.pk:
        regra.ativa = p.get('ativa', '1') == '1'
    regra.save()
    movidas = 0
    if p.get('aplicar') == '1' and regra.ativa:
        movidas = _registrar_movidas(conta, cliente.executar(
            conta, lambda s: cliente.aplicar_regras(s, [regra.como_dict()])))
        regra.refresh_from_db()
    return JsonResponse({'ok': True, 'regra': regra.como_dict(), 'movidas': movidas})


@_api
@require_POST
def api_regra_apagar(request, conta):
    apagadas = RegraPasta.objects.filter(conta=conta, pk=_int(request.POST.get('id'), 0)).delete()[0]
    if not apagadas:
        return JsonResponse({'ok': False, 'erro': 'Regra não encontrada.'}, status=404)
    return JsonResponse({'ok': True})


@_api
@require_POST
def api_regras_aplicar(request, conta):
    """"Aplicar agora às mensagens que já estão na caixa": todas as regras ativas (ou só ``id``)."""
    regras = _regras(conta, so_ativas=True)
    if request.POST.get('id'):
        regras = [r for r in regras if r['id'] == _int(request.POST.get('id'), 0)]
    if not regras:
        return JsonResponse({'ok': True, 'movidas': 0, 'regras': _regras(conta)})
    movidas = _registrar_movidas(conta, cliente.executar(conta, lambda s: cliente.aplicar_regras(s, regras)))
    return JsonResponse({'ok': True, 'movidas': movidas, 'regras': _regras(conta)})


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
    if pasta == cliente.TODAS:
        # Busca em todas as pastas (09/12/2026): cada mensagem vem com a pasta dela.
        dados = cliente.executar(conta, lambda s: cliente.listar_todas(s, _int(request.GET.get('pagina')), busca, filtro))
        return JsonResponse({'ok': True, **dados, 'regras_movidas': 0})
    no_texto = None
    if busca and request.GET.get('texto') == '1':
        # O que a busca no corpo (api_busca_texto, em segundo plano) já achou para esta marca da pasta.
        def no_texto(marca):
            achado = cache.get(_chave_texto(conta, pasta, busca, filtro, marca))
            return achado.get('uids') if isinstance(achado, dict) else None
    # Regras de pasta (05/12/2026): a entrada listada já vem arrumada — o que chegou e bate com
    # uma regra vai para a pasta dela antes de a lista ser montada. Falha da regra não trava a caixa.
    regras = _regras(conta, so_ativas=True) if pasta == 'INBOX' else []
    ignorar = _ignorados(conta) if regras else []
    movidas = {}

    def rodar(s):
        if regras:
            try:
                movidas.update(cliente.aplicar_regras(s, regras, so_novas=True, ignorar=ignorar))
            except cliente.ErroEmail as exc:
                logger.warning('Regras do e-mail não aplicadas (conta %s): %s', conta.pk, exc)
        return cliente.listar(s, pasta, _int(request.GET.get('pagina')), busca, filtro, no_texto=no_texto)
    dados = cliente.executar(conta, rodar)
    return JsonResponse({'ok': True, **dados, 'regras_movidas': _registrar_movidas(conta, movidas)})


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


PESSOAS_VISIVEIS = 3


def _compactar(pessoas, limite=PESSOAS_VISIVEIS):
    """Para/Cc longos (05/12/2026, "reduzir a visualização das pessoas em cópia"): as primeiras
    ``limite`` pessoas e o resto atrás de um "+N". Sobra de uma só aparece direto (sem "+1")."""
    pessoas = list(pessoas or [])
    if len(pessoas) <= limite + 1:
        return {'visiveis': pessoas, 'resto': []}
    return {'visiveis': pessoas[:limite], 'resto': pessoas[limite:]}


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
            msg['para_compacto'] = _compactar(msg.get('para'))
            msg['cc_compacto'] = _compactar(msg.get('cc'))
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


def _nome_seguro(nome):
    """O nome do arquivo para o caminho no MinIO: acentos ficam, o resto que atrapalha num link vira "-"."""
    nome = (nome or '').replace('\\', '/').rsplit('/', 1)[-1].strip() or 'arquivo'
    base, ponto, ext = nome.rpartition('.')
    if not ponto:
        base, ext = nome, ''
    base = re.sub(r'[^\w.-]+', '-', base, flags=re.UNICODE).strip('-.') or 'arquivo'
    ext = re.sub(r'[^\w]+', '', ext, flags=re.UNICODE)[:12]
    return base[:100] + ('.' + ext if ext else '')


@_api
@require_POST
def api_arquivo_grande(request, conta):
    """Arquivo que não cabe no e-mail (22/12/2026): vai para o MinIO e volta o link para o corpo.

    Sobe uma vez, na hora de anexar — o rascunho salvo a cada 30 s leva só o link, não o arquivo de novo.
    Qualquer pessoa com e-mail conectado pode usar; até ``cliente.LIMITE_ARQUIVO_GRANDE`` por arquivo.
    """
    arquivo = request.FILES.get('arquivo')
    if arquivo is None:
        return JsonResponse({'ok': False, 'erro': 'Nenhum arquivo chegou.'}, status=400)
    limite = cliente.LIMITE_ARQUIVO_GRANDE
    if arquivo.size <= 0:
        return JsonResponse({'ok': False, 'erro': f'"{arquivo.name}" chegou vazio.'}, status=400)
    if arquivo.size > limite:
        return JsonResponse({'ok': False, 'erro': f'"{arquivo.name}" tem {arquivo.size / 1048576:.0f} MB; '
                                                  f'o limite é {limite // 1048576} MB.'}, status=400)
    caminho = default_storage.save(
        f'{cliente.PASTA_ARQUIVOS_GRANDES}/{secrets.token_hex(16)}/{_nome_seguro(arquivo.name)}', arquivo)
    url = default_storage.url(caminho)
    if url.startswith('/'):
        url = request.build_absolute_uri(url)
    logger.info('E-mail: arquivo grande de %s (%s, %.1f MB) em %s', conta.email, request.user.pk,
                arquivo.size / 1048576, caminho)
    return JsonResponse({'ok': True, 'url': url, 'nome': arquivo.name, 'tamanho': arquivo.size})


@_api
@require_POST
def api_rascunho(request, conta):
    msg, _ = _ler_envio(request, conta, rascunho=True)
    uid = cliente.executar(conta, lambda s: cliente.salvar_rascunho(s, msg, request.POST.get('rascunho_uid') or None))
    return JsonResponse({'ok': True, 'uid': uid})
