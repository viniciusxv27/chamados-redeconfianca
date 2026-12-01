"""Câmeras no app — o resto de /cameras/: alertas em lote, nova análise da IA, áreas e nome das câmeras,
aprendizado, configuração (ligar/desligar, avisos, atualização automática, importar planilha),
ajustes da loja (gravador), token e instalador, exportar indicadores e o pedido leve de estado.

Entrada: a mesma de todo o módulo — ``e_superadmin`` (cameras/permissoes.py:7), o teste do
``@exige_superadmin`` (cameras/permissoes.py:12) que fecha todas as views web; ``permissao('cameras')``
em todo endpoint usa o ``pode_entrar`` de cameras.py.

Gravação: NADA de regra reescrita. Cada ação chama a própria view do portal com o usuário do token
(``_chamar_portal``): alertas_lote (cameras/views.py:268), alerta_ia (:363), canal_salvar (:132),
configuracao (:472), importar (:522), gravador_editar (:543), gravador_instalador (:592) e
gravador_token (:608). Os recados (messages) que a view deixaria na tela viram a resposta. O registro
de acesso (AcessoCamera, LGPD) é o que a própria view grava, marcado "pelo app".

Comandos à loja: o portal nunca chama o agente da loja (ele só responde ao sinal que o agente manda,
servicos.resposta_do_sinal). O que muda o agente — ligar/desligar o módulo, atualização automática,
áreas/análise da câmera, ajustes do gravador, token novo — vale no próximo sinal dele. No app, toda
ação dessas pede confirmação antes.
"""
import copy
import io
import json
import re
from datetime import timedelta

from django.contrib.messages import constants as niveis
from django.contrib.messages.storage.base import BaseStorage
from django.contrib.sessions.backends.base import SessionBase
from django.db.models import Count, Q
from django.http import Http404, QueryDict
from django.urls import path
from django.utils import timezone
from django.utils.datastructures import MultiValueDict
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from cameras import aprendizado, servicos
from cameras import views as web
from cameras.models import AcessoCamera, AlertaCamera, Canal, ConfigCameras, Gravador
from cameras.permissoes import e_superadmin
from users.models import Sector

from .. import dados
from ..arquivos import link, registrar
from ..autenticacao import TokenMobileAuthentication
from . import permissao

_PERM = [permissao('cameras')]
_AUTH = [TokenMobileAuthentication]


def _api(metodos=('GET',)):
    def decorar(funcao):
        funcao = parser_classes([JSONParser, FormParser, MultiPartParser])(funcao)
        funcao = permission_classes(_PERM)(funcao)
        funcao = authentication_classes(_AUTH)(funcao)
        return api_view(list(metodos))(funcao)
    return decorar


def _erro(mensagem, codigo=400):
    return Response({'erro': mensagem}, status=codigo)


def _corpo(request):
    return request.data if isinstance(request.data, dict) or hasattr(request.data, 'getlist') else {}


# ── A view do portal chamada pelo app ────────────────────────────────────────

class _Recados(BaseStorage):
    """Recolhe o ``messages.success/error`` da view do portal (não vai para cookie nem sessão)."""

    def _get(self, *args, **kwargs):
        return [], True

    def _store(self, messages, response, *args, **kwargs):
        return []


def _limpar(texto):
    return re.sub(r'\s+', ' ', str(texto)).strip()


def _chamar_portal(request, view, *args, post=None, files=None, json_corpo=None):
    """Roda a view web com o usuário do token. Devolve (resposta, [(nivel, texto)], sessão descartável).

    Cópia do request: sessão descartável (nada de sessão nova gravada para a API) e os recados da
    view recolhidos aqui. ``json_corpo`` vira o corpo cru (views que leem ``request.body``).
    """
    bruto = copy.copy(request._request)
    bruto.user = request.user
    bruto.method = 'POST'
    campos = QueryDict('', mutable=True)
    for chave, valor in (post or {}).items():
        campos.setlist(chave, [str(v) for v in valor] if isinstance(valor, list) else ['' if valor is None else str(valor)])
    bruto._post = campos
    bruto._files = files if files is not None else MultiValueDict()
    if json_corpo is not None:
        bruto._body = json.dumps(json_corpo).encode('utf-8')
        bruto.META = {**bruto.META, 'CONTENT_TYPE': 'application/json'}
    bruto.session = SessionBase()
    recados = _Recados(bruto)
    bruto._messages = recados
    antes = AcessoCamera.objects.filter(user=request.user).order_by('-id').values_list('id', flat=True).first() or 0
    resposta = view(bruto, *args)
    # O registro (LGPD) é o da própria view; aqui só se marca que veio do app, como em cameras.py.
    for acesso in AcessoCamera.objects.filter(user=request.user, id__gt=antes).exclude(detalhe__endswith='pelo app'):
        AcessoCamera.objects.filter(pk=acesso.pk).update(detalhe=f'{acesso.detalhe} pelo app'.strip()[:160])
    textos = [(r.level, _limpar(r.message)) for r in [*recados._loaded_messages, *recados._queued_messages]]
    return resposta, textos, bruto.session


def _resposta_dos_recados(textos, extra=None):
    """Erro da view → 400 com o texto dela; senão 200 com a mensagem de sucesso (e avisos)."""
    erros = [t for n, t in textos if n >= niveis.ERROR]
    if erros:
        return _erro(' '.join(erros))
    corpo = {'ok': True, 'mensagem': ' '.join(t for n, t in textos if n == niveis.SUCCESS) or 'Feito.',
             'avisos': [t for n, t in textos if n == niveis.WARNING]}
    corpo.update(extra or {})
    return Response(corpo)


def _gravador(pk):
    g = Gravador.objects.select_related('setor').filter(pk=pk).first()
    if g is None:
        raise Http404('Loja não encontrada.')
    return g


def _hora(valor):
    if not valor:
        return None
    return valor.strftime('%H:%M') if hasattr(valor, 'strftime') else str(valor)[:5]


# ── Estado (o pedido leve das telas abertas, cameras/views.py:58) ────────────

@_api()
def estado(request):
    novos = AlertaCamera.objects.filter(status=AlertaCamera.Status.NOVO).select_related('gravador', 'canal')
    ultimo = novos.first()
    return Response({
        'novos': novos.count(),
        'ultimo': {'id': ultimo.pk, 'loja': ultimo.gravador.loja, 'canal': ultimo.canal.titulo if ultimo.canal else None,
                   'tipo': ultimo.get_tipo_display(), 'confianca': ultimo.confianca,
                   'criado_em': dados.iso(ultimo.criado_em)} if ultimo else None,
        'lojas': {str(g.id): g.situacao for g in Gravador.objects.all()},
    })


# ── Alertas: lote e nova análise da IA ───────────────────────────────────────

FILTROS_LOTE = ('status', 'loja', 'tipo', 'de', 'ate')


@_api(('POST',))
def alertas_lote(request):
    """cameras/views.py:268 (alertas_lote): apagar, falso alarme (motivo obrigatório) ou em análise,
    nos marcados (``ids``) ou em todos os do filtro (``todos_do_filtro`` + os filtros da lista)."""
    corpo = _corpo(request)
    acao = str(corpo.get('acao') or '')
    if acao not in ('apagar', 'FALSO', 'ANALISE'):
        return _erro('Ação desconhecida.')
    post = {'acao': acao, 'motivo_falso': str(corpo.get('motivo_falso') or '')}
    if str(corpo.get('todos_do_filtro') or '') in ('1', 'true', 'True'):
        post['todos_do_filtro'] = '1'
        filtros = corpo.get('filtros') if isinstance(corpo.get('filtros'), dict) else corpo
        for campo in FILTROS_LOTE:
            if filtros.get(campo) not in (None, ''):
                post[campo] = str(filtros.get(campo))
        post.setdefault('status', 'abertos')
    else:
        ids = corpo.getlist('ids') if hasattr(corpo, 'getlist') else corpo.get('ids')
        post['ids'] = [str(i) for i in (ids if isinstance(ids, list) else []) if str(i).isdigit()][:1000]
    _resposta, textos, _ = _chamar_portal(request, web.alertas_lote, post=post)
    return _resposta_dos_recados(textos)


@_api(('GET', 'POST'))
def alerta_ia(request, pk):
    """cameras/views.py:363 (alerta_ia). GET: em que pé está a análise. POST: analisar de novo (a IA roda
    em segundo plano, ia.disparar; o registro 'reanalisar_alerta' é o da view)."""
    alerta = AlertaCamera.objects.filter(pk=pk).first()
    if alerta is None:
        raise Http404('Alerta não encontrado.')
    if request.method == 'POST':
        _resposta, textos, _ = _chamar_portal(request, web.alerta_ia, pk)
        alerta.refresh_from_db(fields=['ia_status'])
        return _resposta_dos_recados(textos, {'ia_status': alerta.ia_status or None})
    return Response({'ia_status': alerta.ia_status or None, 'video_status': alerta.video_status})


# ── Câmera: nome, análise ligada e áreas (cameras/views.py:132) ──────────────

def _canal_json(request, c):
    foto = servicos.fotos_dos_canais([c.pk]).get(c.pk) if c.ativo else None
    return {
        'id': c.pk, 'numero': c.numero, 'nome': c.nome or '', 'titulo': c.titulo, 'ativo': c.ativo,
        'ia_ativa': c.ia_ativa, 'zonas': c.zonas or [],
        'loja': {'id': c.gravador_id, 'nome': c.gravador.loja},
        'foto': link(request, 'cameras_foto', c.pk) if foto else None,
        'tipos_zona': [{'valor': v, 'rotulo': r} for v, r in web.TIPOS_DE_ZONA.items()],
        'sentidos': list(web.SENTIDOS),
        'maximo_zonas': 12,
        'caminho_web': f'/cameras/loja/{c.gravador_id}/',
    }


@_api(('GET', 'POST'))
def canal(request, pk):
    c = Canal.objects.select_related('gravador').filter(pk=pk).first()
    if c is None:
        raise Http404('Câmera não encontrada.')
    if request.method == 'GET':
        servicos.marcar_vendo_loja(c.gravador_id, c.pk)   # como a janela da câmera na web (fotos?foco=)
        return Response(_canal_json(request, c))
    corpo = _corpo(request)
    enviar = {k: corpo[k] for k in ('nome', 'ia_ativa', 'zonas') if k in corpo}
    if not enviar:
        return _erro('Nada para salvar.')
    resposta, _textos, _ = _chamar_portal(request, web.canal_salvar, pk, json_corpo=enviar)
    try:
        retorno = json.loads(resposta.content or b'{}')
    except ValueError:
        retorno = {}
    if resposta.status_code != 200 or not retorno.get('ok'):
        return _erro(retorno.get('erro') or 'Não deu para salvar a câmera.', resposta.status_code if resposta.status_code >= 400 else 400)
    c.refresh_from_db()
    saida = _canal_json(request, c)
    saida['mensagem'] = 'Câmera salva. A loja passa a usar no próximo sinal do agente.'
    return Response(saida)


# ── Aprendizado (cameras/views.py:444) ───────────────────────────────────────

@_api()
def aprendizado_tela(request):
    gravadores = Gravador.objects.filter(tem_equipamento=True)
    linhas, totais = aprendizado.quadro_geral(gravadores)
    decididos = AlertaCamera.objects.filter(status__in=['CONFIRMADO', 'FALSO'])
    com_ia = decididos.filter(ia_status=AlertaCamera.Ia.FEITA, ia_risco__isnull=False)
    acertos = com_ia.filter(Q(status='CONFIRMADO', ia_risco__gte=50) | Q(status='FALSO', ia_risco__lt=50)).count()
    total_ia = com_ia.count()
    rotulos = dict(AlertaCamera.MotivoFalso.choices)
    motivos = (decididos.filter(status='FALSO').exclude(motivo_falso='').values('motivo_falso')
               .annotate(n=Count('id')).order_by('-n'))
    return Response({
        'confirmados': totais['confirmados'], 'falsos': totais['falsos'],
        'decididos': totais['confirmados'] + totais['falsos'],
        'acertos_ia': acertos, 'total_ia': total_ia, 'acerto_ia': round(acertos * 100 / total_ia) if total_ia else None,
        'motivos': [{'rotulo': rotulos.get(m['motivo_falso'], m['motivo_falso']), 'quantos': m['n']} for m in motivos],
        'linhas': [{'loja': l['loja'], 'loja_id': l['gravador_id'], 'canal': l['canal'], 'tipo': l['tipo'],
                    'confirmados': l['confirmados'], 'falsos': l['falsos'], 'chance': l['chance'],
                    'rigor': l['rigor'], 'rigor_rotulo': l['rigor_rotulo'],
                    'motivos': [{'rotulo': r, 'quantos': n} for r, n in l['motivos']]} for l in linhas],
        'caminho_web': '/cameras/aprendizado/',
    })


# ── Configuração (cameras/views.py:472) ──────────────────────────────────────

def _configuracao_json(request):
    config = ConfigCameras.atual()
    gravadores = list(Gravador.objects.select_related('setor').prefetch_related('canais')
                      .annotate(canais_ativos_qtd=Count('canais', filter=Q(canais__ativo=True))))
    linhas = []
    for g in gravadores:
        linhas.append({
            'id': g.pk, 'loja': g.loja, 'coordenador': g.coordenador or None, 'setor': g.setor.name if g.setor_id else None,
            'tem_equipamento': g.tem_equipamento, 'situacao': g.situacao, 'online': g.online,
            'ultimo_contato': dados.iso(g.ultimo_contato), 'versao_agente': g.versao_agente or None,
            # cameras/views.py:511 — agente mais velho que o instalador publicado.
            'desatualizado': bool(config.instalador_versao and g.versao_agente
                                  and servicos._versao(g.versao_agente) < servicos._versao(config.instalador_versao)),
            'erro_agente': g.erro_agente or None, 'cameras': g.canais_ativos_qtd,
            'serial': g.serial or None, 'serial_detectado': g.serial_detectado or None, 'ip_local': g.ip_local or None,
            'problemas': [{'nivel': n, 'texto': t} for n, t in servicos.problemas_de_saude(g)] if g.online else [],
        })
    return {
        'ativo': config.ativo,
        'alterado_por': config.alterado_por.get_full_name() if config.alterado_por_id else None,
        'alterado_em': dados.iso(config.alterado_em),
        'atualizar_agentes': config.atualizar_agentes,
        'avisos': {'whatsapp': config.aviso_whatsapp, 'prioridade': config.aviso_prioridade,
                   'destino': config.aviso_destino, 'offline': config.aviso_offline,
                   'offline_minutos': config.aviso_offline_minutos},
        'instalador': {'publicado': bool(config.instalador_arquivo), 'versao': config.instalador_versao or None,
                       'em': dados.iso(config.instalador_em), 'tamanho': config.instalador_tamanho or 0},
        'gravadores': linhas,
        'acessos': [{'quem': a.user.get_full_name() if a.user_id else None, 'acao': a.acao,
                     'loja': a.gravador.loja if a.gravador_id else None, 'detalhe': a.detalhe or None,
                     'em': dados.iso(a.em)} for a in AcessoCamera.objects.select_related('user', 'gravador')[:30]],
        'endereco': dados.absoluta(request, '/').rstrip('/'),
        'caminho_web': '/cameras/configuracao/',
    }


def _sim(valor):
    return '1' if str(valor).strip().lower() in ('1', 'true', 'sim', 'on') else '0'


@_api(('GET', 'POST'))
def configuracao(request):
    """GET: o que a tela de configuração mostra. POST com ``bloco``: ``modulo`` (ligar/desligar),
    ``avisos`` ou ``atualizacao`` — a própria view da web grava."""
    if request.method == 'GET':
        return Response(_configuracao_json(request))
    corpo = _corpo(request)
    bloco = str(corpo.get('bloco') or '')
    if bloco == 'modulo':
        post = {'ativo': _sim(corpo.get('ativo'))}
    elif bloco == 'atualizacao':
        post = {'bloco': 'atualizacao', 'atualizar_agentes': _sim(corpo.get('atualizar_agentes'))}
    elif bloco == 'avisos':
        post = {'bloco': 'avisos', 'aviso_whatsapp': _sim(corpo.get('aviso_whatsapp')),
                'aviso_offline': _sim(corpo.get('aviso_offline')),
                'aviso_destino': str(corpo.get('aviso_destino') or ''),
                'aviso_prioridade': str(corpo.get('aviso_prioridade') or ''),
                'aviso_offline_minutos': str(corpo.get('aviso_offline_minutos') or '')}
    else:
        return _erro('Escolha o que salvar.')
    _resposta, textos, _ = _chamar_portal(request, web.configuracao, post=post)
    return _resposta_dos_recados(textos, {'configuracao': _configuracao_json(request)})


@_api(('POST',))
def importar(request):
    """cameras/views.py:522 — a planilha das lojas (.xlsx) pela própria view."""
    arquivo = request.FILES.get('planilha')
    if not arquivo:
        return _erro('Escolha a planilha.')
    _resposta, textos, _ = _chamar_portal(request, web.importar, files=MultiValueDict({'planilha': [arquivo]}))
    return _resposta_dos_recados(textos)


# ── Ajustes da loja (gravador), token e instalador ───────────────────────────

CAMPOS_TEXTO = ('loja', 'coordenador', 'serial', 'usuario', 'ip_local', 'caminho_rtsp')
CAMPOS_HORA = ('abre_as', 'fecha_as', 'matinal_inicio', 'matinal_fim')


def _gravador_json(request, g):
    return {
        'id': g.pk, 'loja': g.loja, 'coordenador': g.coordenador, 'serial': g.serial, 'usuario': g.usuario,
        'ip_local': g.ip_local, 'porta_rtsp': g.porta_rtsp, 'caminho_rtsp': g.caminho_rtsp,
        'tem_equipamento': g.tem_equipamento, 'setor': {'id': g.setor_id, 'nome': g.setor.name} if g.setor_id else None,
        'abre_as': _hora(g.abre_as), 'fecha_as': _hora(g.fecha_as),
        'matinal_inicio': _hora(g.matinal_inicio), 'matinal_fim': _hora(g.matinal_fim),
        'matinal_minutos': g.matinal_minutos, 'tolerancia_horario': g.tolerancia_horario,
        'alerta_fora_horario': g.alerta_fora_horario, 'alerta_permanencia': g.alerta_permanencia,
        # A senha nunca volta para a tela (cameras/views.py:571): só se há uma guardada.
        'tem_senha': bool(g.senha_cifrada),
        'canais': g.canais.filter(ativo=True).count() or 1,
        'tem_token': bool(g.token_hash),
        'situacao': g.situacao, 'versao_agente': g.versao_agente or None, 'erro_agente': g.erro_agente or None,
        'serial_detectado': g.serial_detectado or None, 'modelo_detectado': g.modelo_detectado or None,
        'descoberta_em': dados.iso(g.descoberta_em), 'ao_vivo_situacao': g.ao_vivo_situacao or None,
        'log_agente': g.log_agente or None, 'log_agente_em': dados.iso(g.log_agente_em),
        'setores': [{'id': s.pk, 'nome': s.name} for s in Sector.objects.order_by('name')],
        'instalador_publicado': bool(ConfigCameras.atual().instalador_arquivo),
        'caminho_web': f'/cameras/configuracao/{g.pk}/',
        'conexao_direta': _conexao_direta_json(request, g),
        'conexao_api': _conexao_api_json(g),
    }


def _conexao_api_json(g):
    """O card "Conexão automática (API Intelbras)" de templates/cameras/gravador_form.html (commit 75635f3c): a tela
    pede, o agente da loja (3.2+) lê o gravador (modelo, câmeras) e configura o Upload HTTP; o resultado volta
    em ``api_resultado``. ``versao_ok`` = cameras/views.py gravador_editar (``api_versao_ok``)."""
    r = g.api_resultado if isinstance(g.api_resultado, dict) else {}
    upload = r.get('upload') if isinstance(r.get('upload'), dict) else {}
    return {
        'versao_ok': servicos._versao(g.versao_agente) >= web.VERSAO_COM_API,
        'versao_minima': '.'.join(str(n) for n in web.VERSAO_COM_API),
        'esperando': g.api_esperando,
        'pedido_em': dados.iso(g.api_pedido_em),
        'lido_em': dados.iso(g.api_em),
        'pode_pedir': bool(g.ip_local),           # sem o IP do gravador o botão da web fica desligado
        'resultado': {
            'erro': r.get('erro') or None, 'modelo': r.get('modelo') or None, 'firmware': r.get('firmware') or None,
            'serial': r.get('serial') or None,
            'canais': [{'numero': c.get('numero'), 'nome': c.get('nome') or ''} for c in r.get('canais') or []
                       if isinstance(c, dict)],
            'upload_estado': upload.get('estado') or None, 'upload_mensagem': upload.get('mensagem') or None,
        } if g.api_em else None,
    }


def _conexao_direta_json(request, g):
    """O card "Conexão direta Intelbras" de cameras/views.py gravador_editar (commit bdd739c): o gravador
    manda evento + foto para /cameras/intelbras/<chave>/ sem agente. Mesmos dados que a tela mostra."""
    from cameras import intelbras
    chave = g.chave_upload
    servidor = request.get_host().split(':')[0]
    return {
        'ligada': g.conexao_direta,
        'chave': chave or None,
        'servidor': servidor,
        'caminho': intelbras.caminho_de_envio(chave) if chave else None,
        'url': dados.absoluta(request, intelbras.caminho_de_envio(chave)) if chave else None,
        'link_configuracao': intelbras.link_de_configuracao(g, servidor, chave) if chave else None,
        'eventos': list(intelbras.EVENTOS_ENVIADOS),
        'ultimo_envio_em': dados.iso(g.upload_ultimo_em),
        'ultimo_evento': g.upload_ultimo_evento or None,
        'envios': g.upload_recebidos or 0,
        'recente': g.upload_recente,
    }


@_api(('GET', 'POST'))
def gravador(request, pk):
    """cameras/views.py:543 (gravador_editar). O formulário web apaga o que não vem; aqui o que o app
    não mandou fica como está (parte do valor atual) e a view grava como na web."""
    g = _gravador(pk)
    if request.method == 'GET':
        return Response(_gravador_json(request, g))
    corpo = _corpo(request)
    atual = _gravador_json(request, g)
    post = {}
    for campo in CAMPOS_TEXTO:
        post[campo] = str(corpo.get(campo, atual[campo]) or '')
    for campo in CAMPOS_HORA:
        post[campo] = str(corpo.get(campo) or atual[campo] or '')
    for campo in ('porta_rtsp', 'matinal_minutos', 'tolerancia_horario', 'canais'):
        post[campo] = str(corpo.get(campo, atual[campo]))
    for campo in ('tem_equipamento', 'alerta_fora_horario', 'alerta_permanencia'):
        post[campo] = _sim(corpo.get(campo, atual[campo]))
    post['tem_tipos_alerta'] = '1'
    setor = corpo.get('setor', g.setor_id)
    post['setor'] = str(setor) if setor not in (None, '') else ''
    if corpo.get('senha'):
        post['senha'] = str(corpo.get('senha'))
    _resposta, textos, _ = _chamar_portal(request, web.gravador_editar, pk, post=post)
    resposta = _resposta_dos_recados(textos)
    if resposta.status_code == 200:
        resposta.data['gravador'] = _gravador_json(request, _gravador(pk))
    return resposta


@_api(('POST',))
def gravador_token(request, pk):
    """cameras/views.py:608: token novo (o agente com o token antigo para até receber o novo).
    A view guarda o token na sessão para mostrar uma vez; aqui ele volta uma vez na resposta."""
    _gravador(pk)
    _resposta, _textos, sessao = _chamar_portal(request, web.gravador_token, pk)
    novo = sessao.get('cameras_token_novo') or {}
    if not novo.get('token'):
        return _erro('Não deu para gerar o token.')
    return Response({'ok': True, 'loja': novo.get('loja'), 'token': novo['token'],
                     'mensagem': 'Token novo gerado. Ele aparece só agora: copie e coloque no agente da loja.'})


@_api(('POST',))
def gravador_instalador(request, pk):
    """cameras/views.py:592: o mesmo .exe para todas as lojas, com o código da loja no nome do arquivo
    (vale 7 dias). No app volta o link temporário (1 h) para copiar ou mandar a quem está na loja."""
    g = Gravador.objects.filter(pk=pk, tem_equipamento=True).first()
    if g is None:
        raise Http404('Loja sem gravador.')
    resposta, textos, _ = _chamar_portal(request, web.gravador_instalador, pk)
    erros = [t for n, t in textos if n >= niveis.ERROR]
    if erros:
        return _erro(' '.join(erros))
    destino = resposta.get('Location') if resposta.status_code in (301, 302) else None
    if not destino:
        if hasattr(resposta, 'close'):
            resposta.close()
        return _erro('Neste servidor o instalador só baixa pelo portal no computador.', 409)
    return Response({'ok': True, 'link': destino, 'loja': g.loja, 'validade_min': 60,
                     'mensagem': 'Link do instalador pronto (vale 1 hora; o código da loja vale 7 dias). '
                                 'Abra no computador da loja e execute.'})


@_api(('POST',))
def gravador_conexao_direta(request, pk):
    """cameras/views.py gravador_conexao_direta: ``acao`` = ligar | trocar | desligar (a chave antiga para
    de valer ao trocar/desligar). O app pede confirmação antes."""
    _gravador(pk)
    acao = str(_corpo(request).get('acao') or '')
    if acao not in ('ligar', 'trocar', 'desligar'):
        return _erro('Ação inválida.')
    _resposta, textos, _ = _chamar_portal(request, web.gravador_conexao_direta, pk, post={'acao': acao})
    resposta = _resposta_dos_recados(textos)
    if resposta.status_code == 200:
        resposta.data['gravador'] = _gravador_json(request, _gravador(pk))
    return resposta


@_api(('POST',))
def gravador_conectar_api(request, pk):
    """cameras/views.py gravador_conectar_api: pede ao agente da loja a conexão automática pela API Intelbras
    (vale no próximo sinal, cerca de 1 minuto). Agente anterior à 3.2: o pedido fica feito e volta o aviso."""
    g = Gravador.objects.filter(pk=pk, tem_equipamento=True).first()
    if g is None:
        raise Http404('Loja sem gravador.')
    _resposta, textos, _ = _chamar_portal(request, web.gravador_conectar_api, pk)
    resposta = _resposta_dos_recados(textos)
    if resposta.status_code == 200:
        if resposta.data.get('mensagem') == 'Feito.' and resposta.data.get('avisos'):
            resposta.data['mensagem'] = 'Pedido feito.'
        resposta.data['gravador'] = _gravador_json(request, _gravador(pk))
    return resposta


# ── Indicadores em CSV (cameras/views.py:203, ?formato=csv) ──────────────────

@_api()
def indicadores_csv(request):
    hoje = timezone.localdate()
    de = web._data_do_get(request._request, 'de', hoje)
    ate = min(max(web._data_do_get(request._request, 'ate', de), de), de + timedelta(days=92))
    loja_id = request.query_params.get('loja', '')
    chave = f'{de:%Y-%m-%d}|{ate:%Y-%m-%d}|{loja_id if loja_id.isdigit() else ""}'
    return Response({'link': link(request, 'cameras_csv', chave),
                     'nome': f'indicadores-cameras-{de:%Y%m%d}-{ate:%Y%m%d}.csv'})


@registrar('cameras_csv')
def _csv(user, obj_id):
    """O CSV da web (csv_do_periodo), com o registro 'exportar_indicadores' como lá — no momento de baixar."""
    from datetime import date

    from cameras.indicadores import csv_do_periodo, indicadores_do_periodo

    if not (user and user.is_active and e_superadmin(user)):
        raise PermissionDenied('Sem acesso às câmeras.')
    de_txt, ate_txt, loja = (str(obj_id).split('|') + ['', '', ''])[:3]
    de, ate = date.fromisoformat(de_txt), date.fromisoformat(ate_txt)
    conteudo = csv_do_periodo(indicadores_do_periodo(de, ate, int(loja) if loja.isdigit() else None))
    AcessoCamera.objects.create(user=user, acao='exportar_indicadores', detalhe='pelo app')
    bruto = conteudo.encode('utf-8') if isinstance(conteudo, str) else conteudo
    return io.BytesIO(bruto), f'indicadores-cameras-{de:%Y%m%d}-{ate:%Y%m%d}.csv', 'text/csv; charset=utf-8'


urlpatterns = [
    path('estado/', estado, name='m_cameras_estado'),
    path('alertas/lote/', alertas_lote, name='m_cameras_alertas_lote'),
    path('alertas/<int:pk>/ia/', alerta_ia, name='m_cameras_alerta_ia'),
    path('canais/<int:pk>/', canal, name='m_cameras_canal'),
    path('aprendizado/', aprendizado_tela, name='m_cameras_aprendizado'),
    path('configuracao/', configuracao, name='m_cameras_configuracao'),
    path('configuracao/importar/', importar, name='m_cameras_importar'),
    path('gravadores/<int:pk>/', gravador, name='m_cameras_gravador'),
    path('gravadores/<int:pk>/token/', gravador_token, name='m_cameras_gravador_token'),
    path('gravadores/<int:pk>/conexao-direta/', gravador_conexao_direta, name='m_cameras_gravador_conexao_direta'),
    path('gravadores/<int:pk>/conectar-api/', gravador_conectar_api, name='m_cameras_gravador_conectar_api'),
    path('gravadores/<int:pk>/instalador/', gravador_instalador, name='m_cameras_gravador_instalador'),
    path('indicadores/csv/', indicadores_csv, name='m_cameras_indicadores_csv'),
]
