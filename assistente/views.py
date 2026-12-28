"""Telas do Assistente Claude: conexão (em /users/settings/) e o chat."""
import json
import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import anexos as anexos_chat, claude_client, colaborador
from .models import (MODELO_PADRAO, MODELOS, MODELOS_VALIDOS, AnexoAssistente, AssistenteConexao,
                     AssistenteDocumento, AssistenteMensagem)
from .ressalvas import conversa_sem_ressalva

logger = logging.getLogger(__name__)

HISTORICO_TURNOS = 10   # quantas falas anteriores mandar como contexto


def _linha(dados):
    return json.dumps(dados, ensure_ascii=False) + '\n'


def _transmitir(eventos):
    """Resposta em NDJSON (uma linha por evento), sem buffer no proxy: a tela mostra enquanto chega."""
    resposta = StreamingHttpResponse((_linha(e) for e in eventos), content_type='application/x-ndjson')
    resposta['Cache-Control'] = 'no-cache'
    resposta['X-Accel-Buffering'] = 'no'
    return resposta


def _eventos_do_claude(user, mensagem, historico, ao_terminar, ao_falhar, anexos=None):
    """Repassa os eventos do Claude; no fim chama ``ao_terminar(texto)`` (que devolve o evento final)
    e, se der erro antes de terminar, ``ao_falhar(exc)`` (que devolve o evento de erro)."""
    try:
        extra = {'anexos': anexos} if anexos else {}     # sem anexo, a chamada é a de sempre
        for evento in claude_client.responder_eventos(user, mensagem, historico, **extra):
            if evento['tipo'] == 'fim':
                yield ao_terminar(evento['texto'])
                return
            yield evento
    except Exception as exc:  # noqa: BLE001 — o erro vira evento: a resposta já começou
        yield ao_falhar(exc)


@login_required
@require_POST
def conectar(request):
    """Salva/atualiza a chave do Claude do usuário — testando antes de gravar."""
    conx = claude_client.conexao(request.user)
    chave = (request.POST.get('api_key') or '').strip()
    modelo = (request.POST.get('modelo') or conx.modelo or MODELO_PADRAO).strip()
    if modelo not in MODELOS_VALIDOS:
        modelo = MODELO_PADRAO

    # Sem chave nova: pode ser só troca de modelo de quem já está conectado.
    if not chave:
        if conx.conectado:
            conx.modelo = modelo
            conx.save(update_fields=['modelo', 'atualizado_em'])
            messages.success(request, 'Modelo do assistente atualizado.')
        else:
            messages.error(request, 'Cole a chave da Anthropic (começa com "sk-ant-").')
        return redirect(request.POST.get('voltar') or 'settings')

    ok, msg = claude_client.testar_chave(chave, modelo)
    if not ok:
        messages.error(request, f'Não conectou: {msg}')
        return redirect(request.POST.get('voltar') or 'settings')

    conx.set_api_key(chave)
    conx.modelo = modelo
    conx.ultimo_ok_em = timezone.now()
    conx.save()
    messages.success(request, 'Claude conectado com sucesso! O assistente já está disponível.')
    return redirect(request.POST.get('voltar') or 'settings')


@login_required
@require_POST
def desconectar(request):
    conx = claude_client.conexao(request.user)
    conx.set_api_key('')
    conx.ultimo_ok_em = None
    conx.save()
    messages.success(request, 'Claude desconectado. A chave foi removida.')
    return redirect(request.POST.get('voltar') or 'settings')


@login_required
@require_POST
def testar(request):
    conx = claude_client.conexao(request.user)
    if not conx.conectado:
        messages.error(request, 'Nenhuma chave conectada.')
        return redirect(request.POST.get('voltar') or 'settings')
    ok, msg = claude_client.testar_chave(conx.get_api_key(), conx.modelo)
    if ok:
        conx.ultimo_ok_em = timezone.now()
        conx.save(update_fields=['ultimo_ok_em', 'atualizado_em'])
        messages.success(request, msg)
    else:
        messages.error(request, msg)
    return redirect(request.POST.get('voltar') or 'settings')


def tem_conhecimento(user):
    """O atalho do Conhecimento no chat: a gestão sempre; o consultor, quando já há orientação publicada."""
    from django.db import DatabaseError, transaction

    from .conhecimento import consultaveis, e_gestao
    try:
        with transaction.atomic():      # savepoint: no Postgres, a falha não envenena a transação da página
            return e_gestao(user) or consultaveis().exists()
    except DatabaseError:               # sem a tabela (migração pendente) o chat abre igual
        return False


def tem_modo_claude(user):
    """Quem tem o Assistente Claude: o SUPERADMIN (menu), quem conectou a própria chave ou —
    com a chave da empresa configurada — todo mundo."""
    if user.is_superuser or getattr(user, 'hierarchy', '') == 'SUPERADMIN':
        return True
    return claude_client.pode_usar(user)


def _e_superadmin(user):
    return bool(user.is_superuser or getattr(user, 'hierarchy', '') == 'SUPERADMIN')


@login_required
@require_POST
def empresa_salvar(request):
    """SUPERADMIN: chave da empresa (para todos). Testa antes de gravar; em branco só troca o modelo."""
    from .models import ChaveClaudeEmpresa
    voltar = request.POST.get('voltar') or 'settings'
    if not _e_superadmin(request.user):
        messages.error(request, 'Só o SUPERADMIN configura a chave da empresa.')
        return redirect(voltar)
    empresa = ChaveClaudeEmpresa.get()
    chave = (request.POST.get('api_key') or '').strip()
    modelo = (request.POST.get('modelo') or empresa.modelo or MODELO_PADRAO).strip()
    if modelo not in MODELOS_VALIDOS:
        modelo = MODELO_PADRAO
    if not chave:
        if not empresa.configurada:
            messages.error(request, 'Cole a chave da Anthropic (começa com "sk-ant-").')
            return redirect(voltar)
        empresa.modelo = modelo
        empresa.save(update_fields=['modelo'])
        messages.success(request, 'Modelo da chave da empresa atualizado.')
        return redirect(voltar)
    ok, msg = claude_client.testar_chave(chave, modelo)
    if not ok:
        messages.error(request, f'A chave da empresa não foi salva: {msg}')
        return redirect(voltar)
    empresa.set_api_key(chave, request.user)
    empresa.modelo = modelo
    empresa.ultimo_ok_em = timezone.now()
    empresa.save()
    messages.success(request, 'Chave da empresa salva: a partir de agora todos usam esta na Conf.IA.')
    return redirect(voltar)


@login_required
@require_POST
def empresa_remover(request):
    from .models import ChaveClaudeEmpresa
    voltar = request.POST.get('voltar') or 'settings'
    if not _e_superadmin(request.user):
        messages.error(request, 'Só o SUPERADMIN configura a chave da empresa.')
        return redirect(voltar)
    empresa = ChaveClaudeEmpresa.get()
    empresa.set_api_key('')
    empresa.save()
    messages.success(request, 'Chave da empresa removida. Cada um volta a usar a própria chave.')
    return redirect(voltar)


@login_required
@require_POST
def empresa_testar(request):
    from .models import ChaveClaudeEmpresa
    voltar = request.POST.get('voltar') or 'settings'
    if not _e_superadmin(request.user):
        return redirect(voltar)
    empresa = ChaveClaudeEmpresa.get()
    if not empresa.configurada:
        messages.error(request, 'Nenhuma chave da empresa configurada.')
        return redirect(voltar)
    ok, msg = claude_client.testar_chave(empresa.get_api_key(), empresa.modelo)
    if ok:
        empresa.ultimo_ok_em = timezone.now()
        empresa.save(update_fields=['ultimo_ok_em'])
        messages.success(request, f'Chave da empresa: {msg}')
    else:
        messages.error(request, f'Chave da empresa: {msg}')
    return redirect(voltar)


@login_required
def chat(request):
    # Para os outros, a página é o modo colaborador: sem ferramenta e sem dado de terceiros.
    if not tem_modo_claude(request.user):
        return render(request, 'assistente/colaborador.html', {'tem_conhecimento': tem_conhecimento(request.user)})
    conx = claude_client.conexao(request.user)
    historico = list(AssistenteMensagem.objects.filter(user=request.user).order_by('criado_em')
                     .prefetch_related('anexos'))
    return render(request, 'assistente/chat.html', {
        'anexos_aceitos': anexos_chat.ACEITOS,
        'anexos_max': anexos_chat.MAX_POR_MENSAGEM,
        'conexao': conx,
        'pode_usar': claude_client.pode_usar(request.user),
        'modelos': MODELOS,
        'historico': conversa_sem_ressalva(historico[-60:]),
        'tem_conhecimento': tem_conhecimento(request.user),
    })


def _anexos_do_corpo(user, ids, enviados=False):
    """(anexos, erro) dos ids que vieram com a mensagem: só os da própria pessoa e, fora ``enviados``, ainda não usados."""
    ids = ids or []
    if not isinstance(ids, list) or not all(type(i) is int for i in ids):
        return [], 'Anexos inválidos.'
    ids = list(dict.fromkeys(ids))
    if len(ids) > anexos_chat.MAX_POR_MENSAGEM:
        return [], f'Até {anexos_chat.MAX_POR_MENSAGEM} anexos por mensagem.'
    anexos = list(AnexoAssistente.objects.filter(user=user, mensagem__isnull=not enviados, pk__in=ids)) if ids else []
    if len(anexos) != len(ids) and not enviados:
        return [], 'Um dos anexos não está mais disponível. Anexe de novo.'
    return sorted(anexos, key=lambda a: ids.index(a.pk)), ''


@login_required
@require_POST
def enviar(request):
    """Recebe a mensagem, roda o assistente e devolve a resposta (JSON)."""
    if not claude_client.pode_usar(request.user):
        return JsonResponse({'erro': 'Conecte o seu Claude em Configurações primeiro.',
                             'precisa_conectar': True}, status=400)

    try:
        corpo = json.loads(request.body or '{}')
    except ValueError:
        corpo = {}
    if not isinstance(corpo, dict):
        corpo = {}
    mensagem = corpo.get('mensagem')
    mensagem = mensagem.strip() if isinstance(mensagem, str) else ''
    anexos, erro = _anexos_do_corpo(request.user, corpo.get('anexos'))
    if erro:
        return JsonResponse({'erro': erro}, status=400)
    if not mensagem and not anexos:
        return JsonResponse({'erro': 'Escreva uma mensagem.'}, status=400)
    if len(mensagem) > 4000:
        return JsonResponse({'erro': 'Mensagem muito longa.'}, status=400)

    historico = _historico(request.user)
    fala = AssistenteMensagem.objects.create(user=request.user, papel='user', conteudo=mensagem)
    blocos = None
    if anexos:
        AnexoAssistente.objects.filter(pk__in=[a.pk for a in anexos]).update(mensagem=fala)
        blocos = anexos_chat.blocos(anexos)
        mensagem = mensagem or 'Veja o que eu anexei.'
    if corpo.get('stream'):
        user = request.user

        def terminou(texto):
            AssistenteMensagem.objects.create(user=user, papel='assistant', conteudo=texto)
            return {'tipo': 'fim', 'resposta': texto}

        def falhou(exc):
            if isinstance(exc, claude_client.NaoConectado):
                return {'tipo': 'erro', 'erro': str(exc), 'precisa_conectar': True}
            if isinstance(exc, RuntimeError):
                return {'tipo': 'erro', 'erro': str(exc)}
            logger.exception('Assistente falhou: %s', exc)
            return {'tipo': 'erro', 'erro': 'Erro inesperado no assistente.'}

        return _transmitir(_eventos_do_claude(user, mensagem, historico, terminou, falhou, anexos=blocos))
    try:
        resposta = claude_client.responder(request.user, mensagem, historico, **({'anexos': blocos} if blocos else {}))
    except claude_client.NaoConectado as exc:
        return JsonResponse({'erro': str(exc), 'precisa_conectar': True}, status=400)
    except RuntimeError as exc:
        return JsonResponse({'erro': str(exc)}, status=502)
    except Exception as exc:  # noqa: BLE001
        logger.exception('Assistente falhou: %s', exc)
        return JsonResponse({'erro': 'Erro inesperado no assistente.'}, status=500)

    AssistenteMensagem.objects.create(user=request.user, papel='assistant', conteudo=resposta)
    return JsonResponse({'resposta': resposta})


def _historico(user):
    """As últimas falas como contexto. A última fala com anexo segue com os anexos inteiros enquanto estiver nas
    últimas ``FALAS_COM_ANEXO`` (dá para perguntar de novo sobre o mesmo arquivo); as outras levam só o nome."""
    anteriores = list(reversed(AssistenteMensagem.objects.filter(user=user).order_by('-criado_em')
                               .prefetch_related('anexos')[:HISTORICO_TURNOS]))
    com_anexo = next((m for m in reversed(anteriores[-anexos_chat.FALAS_COM_ANEXO:])
                      if m.papel == 'user' and m.anexos.all()), None)
    historico = []
    for m in anteriores:
        anexos = list(m.anexos.all()) if m.papel == 'user' else []
        if not anexos:
            historico.append({'role': m.papel, 'content': m.conteudo})
            continue
        historico.append({'role': 'user', 'content': anexos_chat.blocos(anexos, completo=m is com_anexo)
                          + [{'type': 'text', 'text': m.conteudo or 'Veja o que eu anexei.'}]})
    return historico


@login_required
@require_POST
def anexar(request):
    """Um arquivo do chat: confere, guarda e já deixa pronto o que o Claude vai ler."""
    if not tem_modo_claude(request.user) or not claude_client.pode_usar(request.user):
        return JsonResponse({'erro': 'Conecte o seu Claude em Configurações primeiro.'}, status=400)
    enviado = request.FILES.get('arquivo')
    if not enviado:
        return JsonResponse({'erro': 'Escolha um arquivo.'}, status=400)
    try:
        anexo = anexos_chat.preparar(request.user, enviado)
    except anexos_chat.AnexoRecusado as exc:
        return JsonResponse({'erro': str(exc)}, status=400)
    except Exception as exc:  # noqa: BLE001
        logger.exception('Anexo do assistente falhou: %s', exc)
        return JsonResponse({'erro': f'Não consegui preparar "{enviado.name}". Tente de novo.'}, status=500)
    return JsonResponse({'anexo': anexos_chat.para_tela(anexo)})


@login_required
def anexo(request, pk):
    """O arquivo do anexo — só para quem anexou."""
    a = get_object_or_404(AnexoAssistente, pk=pk, user=request.user)
    try:
        arquivo = a.arquivo.open('rb')
    except Exception:  # noqa: BLE001
        raise Http404
    em_linha = a.tipo != AnexoAssistente.DOCUMENTO
    nome = a.nome if a.tipo != AnexoAssistente.VIDEO else a.nome.rsplit('.', 1)[0] + '.jpg'
    resposta = FileResponse(arquivo, content_type=a.mime or 'application/octet-stream',
                            as_attachment=not em_linha, filename=nome)
    resposta['Cache-Control'] = 'private, max-age=86400'
    resposta['X-Content-Type-Options'] = 'nosniff'
    return resposta


@login_required
@require_POST
def anexo_remover(request, pk):
    """Tira o anexo que ainda não foi enviado."""
    a = get_object_or_404(AnexoAssistente, pk=pk, user=request.user, mensagem__isnull=True)
    anexos_chat.apagar(a)
    return JsonResponse({'ok': True})


@login_required
def colaborador_estado(request):
    """O que a janelinha precisa saber. Só é pedido ao abrir: a página não paga por isto."""
    conectado = claude_client.pode_usar(request.user)
    # O clipe da janela só aparece para quem tem o Claude: a orientação simples não lê arquivo.
    anexos = {'url': reverse('assistente:anexar'), 'tirar': reverse('assistente:anexo_remover', args=[0]),
              'aceitos': anexos_chat.ACEITOS, 'max': anexos_chat.MAX_POR_MENSAGEM} if conectado else None
    return JsonResponse({'claude': conectado, 'chave_empresa': claude_client.empresa_configurada(), 'anexos': anexos,
                         'pagina_claude': reverse('assistente:chat') if tem_modo_claude(request.user) else ''})


@login_required
@require_POST
def colaborador_perguntar(request):
    """A pergunta do modo colaborador: busca o que a pessoa pode abrir e orienta."""
    try:
        corpo = json.loads(request.body or '{}')
    except ValueError:
        corpo = {}
    if not isinstance(corpo, dict):
        corpo = {}
    pergunta = corpo.get('mensagem')
    pergunta = pergunta.strip() if isinstance(pergunta, str) else ''
    if not pergunta:
        return JsonResponse({'erro': 'Escreva a sua dúvida.'}, status=400)
    if len(pergunta) > 2000:
        return JsonResponse({'erro': 'A mensagem está muito longa. Resuma em até 2.000 caracteres.'}, status=400)
    try:
        return JsonResponse(colaborador.orientar(request, pergunta, colaborador.historico_valido(corpo.get('historico'))))
    except Exception as exc:  # noqa: BLE001
        logger.exception('Assistente colaborador falhou: %s', exc)
        return JsonResponse({'erro': 'Não consegui responder agora. Tente de novo em instantes.'}, status=500)


@login_required
@require_POST
def perguntar(request):
    """A janela do canto: Orientação e Claude numa conversa só (09/11/2026).

    Quem tem Claude (chave própria ou da empresa) recebe a resposta do Claude — com
    as ferramentas de sempre — já alimentada pela busca da orientação, e a tela
    mostra os cartões de POPs/páginas e o atalho do chamado. Sem Claude, ou se ele
    falhar, a resposta é a orientação de antes: a pessoa nunca fica sem nada.

    Desde 22/12/2026 a janela também anexa: ``anexos`` são os ids desta mensagem (a pergunta pode ir só com eles) e
    ``anexos_antes`` os da última fala com arquivo, para continuar perguntando sobre o mesmo documento.
    """
    try:
        corpo = json.loads(request.body or '{}')
    except ValueError:
        corpo = {}
    if not isinstance(corpo, dict):
        corpo = {}
    pergunta = corpo.get('mensagem')
    pergunta = pergunta.strip() if isinstance(pergunta, str) else ''
    escrito = pergunta
    anexos, erro = _anexos_do_corpo(request.user, corpo.get('anexos'))
    if erro:
        return JsonResponse({'erro': erro}, status=400)
    if not pergunta and not anexos:
        return JsonResponse({'erro': 'Escreva a sua dúvida.'}, status=400)
    if len(pergunta) > 2000:
        return JsonResponse({'erro': 'A mensagem está muito longa. Resuma em até 2.000 caracteres.'}, status=400)
    if anexos and not claude_client.pode_usar(request.user):
        return JsonResponse({'erro': 'Conecte o seu Claude em Configurações para mandar anexos.'}, status=400)
    pergunta = pergunta or 'Veja o que eu anexei.'
    historico = colaborador.historico_valido(corpo.get('historico'))

    def dados_da_orientacao(aviso=''):
        dados = colaborador.orientar(request, pergunta, historico)
        dados['claude'] = False
        if aviso:
            dados['resposta'] = f'{aviso}\n\n{dados.get("resposta") or ""}'.strip()
        return dados

    def so_orientacao(aviso=''):
        return JsonResponse(dados_da_orientacao(aviso))

    fora_do_ar = ('A Conf.IA não respondeu agora e o anexo não foi lido: tente de novo em instantes.' if anexos
                  else 'A Conf.IA não respondeu agora; segue a orientação do portal.')

    def guardar(resposta):
        """A conversa da janela também aparece na página do assistente, com os anexos na fala da pessoa."""
        fala = AssistenteMensagem.objects.create(user=request.user, papel='user', conteudo=escrito)
        if anexos:
            AnexoAssistente.objects.filter(pk__in=[a.pk for a in anexos]).update(mensagem=fala)
        AssistenteMensagem.objects.create(user=request.user, papel='assistant', conteudo=resposta)

    try:
        if not claude_client.pode_usar(request.user):
            return so_orientacao()
        try:
            bloco, tela = colaborador.material_para_claude(request, pergunta, historico)
        except Exception as exc:  # noqa: BLE001 — sem o material, o Claude ainda responde
            logger.warning('Assistente: busca da orientação falhou: %s', exc)
            bloco, tela = '', {'fontes': [], 'paginas': [], 'chamado': None}
        anteriores = [{'role': t['papel'], 'content': t['texto']} for t in historico]
        lidos = anexos or _anexos_do_corpo(request.user, corpo.get('anexos_antes'), enviados=True)[0]
        extra = {}
        if lidos:
            blocos = anexos_chat.blocos(lidos)
            if not anexos:
                blocos.insert(0, {'type': 'text', 'text': '[Arquivos que a pessoa enviou antes nesta conversa]'})
            extra = {'anexos': blocos}
        if corpo.get('stream'):
            user = request.user

            def terminou(texto):
                guardar(texto)
                return {'tipo': 'fim', 'claude': True, 'resposta': texto,
                        **colaborador.filtrar_cartoes(pergunta, texto, tela)}

            def falhou(exc):
                # Claude fora: a pessoa recebe a orientação de antes, como na resposta sem stream.
                if not isinstance(exc, claude_client.NaoConectado):
                    logger.warning('Assistente: Claude falhou na janela, caindo na orientação: %s', exc)
                aviso = '' if isinstance(exc, claude_client.NaoConectado) else fora_do_ar
                if anexos:
                    return {'tipo': 'erro', 'erro': aviso or str(exc), 'anexos_livres': True}
                try:
                    return {'tipo': 'fim', **dados_da_orientacao(aviso)}
                except Exception as erro:  # noqa: BLE001
                    logger.exception('Assistente (janela) falhou: %s', erro)
                    return {'tipo': 'erro', 'erro': 'Não consegui responder agora. Tente de novo em instantes.'}

            return _transmitir(_eventos_do_claude(user, pergunta + bloco, anteriores, terminou, falhou, extra.get('anexos')))
        try:
            resposta = claude_client.responder(request.user, pergunta + bloco, anteriores, **extra)
        except claude_client.NaoConectado as exc:
            if anexos:
                return JsonResponse({'erro': str(exc), 'anexos_livres': True}, status=400)
            return so_orientacao()
        except Exception as exc:  # noqa: BLE001 — Claude fora: cai na orientação
            logger.warning('Assistente: Claude falhou na janela, caindo na orientação: %s', exc)
            if anexos:
                return JsonResponse({'erro': fora_do_ar, 'anexos_livres': True}, status=502)
            return so_orientacao(fora_do_ar)
        guardar(resposta)
        return JsonResponse({'claude': True, 'resposta': resposta, **colaborador.filtrar_cartoes(pergunta, resposta, tela)})
    except Exception as exc:  # noqa: BLE001
        logger.exception('Assistente (janela) falhou: %s', exc)
        return JsonResponse({'erro': 'Não consegui responder agora. Tente de novo em instantes.'}, status=500)


@login_required
@require_POST
def limpar(request):
    anexos_chat.apagar_da_pessoa(request.user)
    AssistenteMensagem.objects.filter(user=request.user).delete()
    return redirect('assistente:chat')


# ---------------------------------------------------------------------------
# Documentos criados pelo assistente
# ---------------------------------------------------------------------------
@login_required
def documentos(request):
    return render(request, 'assistente/documentos.html', {
        'documentos': AssistenteDocumento.objects.filter(user=request.user)[:200]})


@login_required
def documento(request, pk):
    from django.shortcuts import get_object_or_404
    doc = get_object_or_404(AssistenteDocumento, pk=pk, user=request.user)
    return render(request, 'assistente/documento.html', {'doc': doc, 'imprimir': request.GET.get('imprimir') == '1'})


FORMATOS = {
    'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'md': 'text/markdown; charset=utf-8',
}


@login_required
def documento_baixar(request, pk, formato):
    from django.http import Http404, HttpResponse
    from django.shortcuts import get_object_or_404

    from . import documentos as gerador
    if formato not in FORMATOS:
        raise Http404
    doc = get_object_or_404(AssistenteDocumento, pk=pk, user=request.user)
    conteudo = {'docx': gerador.gerar_docx, 'xlsx': gerador.gerar_xlsx, 'md': gerador.gerar_md}[formato](doc)
    resposta = HttpResponse(conteudo, content_type=FORMATOS[formato])
    resposta['Content-Disposition'] = f'attachment; filename="{gerador.nome_de_arquivo(doc, formato)}"'
    return resposta


@login_required
@require_POST
def documento_excluir(request, pk):
    AssistenteDocumento.objects.filter(pk=pk, user=request.user).delete()
    messages.success(request, 'Documento excluído.')
    return redirect('assistente:documentos')
