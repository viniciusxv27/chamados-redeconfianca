import re
from html import unescape
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import JsonResponse
from django.views.decorators.http import require_POST, require_http_methods
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.db import models
from django.db.models import Q
from django.core.paginator import Paginator
from django.utils import timezone
from datetime import timedelta
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
import json

from .models import Communication, CommunicationRead, CommunicationComment, CommunicationGroup
from .serializers import CommunicationSerializer
from users.models import User, Sector
from core.middleware import log_action


# Setores que acompanham a janela de experiência dos novos (ids do cadastro):
# Inteligência, RH, Diretoria, Departamento Pessoal e Comercial.
SETORES_PAINEL_EXPERIENCIA = (2, 3, 4, 13, 36)


def _ve_painel_de_experiencia(user):
    """Quem recebe o painel de janela de experiência na home.

    Os setores de sempre, mais quem administra os módulos de pessoal
    (`can_manage_rh`: SUPERADMIN e a hierarquia ADMINISTRAÇÃO) — é essa turma
    que cobra o fim da janela, esteja lotada onde estiver. Antes a lista era
    só de ids de setor, e uma pessoa do DP lotada em outro setor ficava sem
    ver. Falha para False: o painel nunca derruba a home.
    """
    if not (user and getattr(user, 'is_authenticated', False)):
        return False
    try:
        if user.can_manage_rh():
            return True
        ids = set(user.sectors.values_list('id', flat=True))
        if user.sector_id:
            ids.add(user.sector_id)
        return bool(ids & set(SETORES_PAINEL_EXPERIENCIA))
    except Exception:  # noqa: BLE001
        return False


def _get_experience_window_alerts_for_dp():
    """Retorna usuários com janela de experiência ativa (1a e 2a), destacando alertas (<= 10 dias)."""
    today = timezone.localdate()
    first_window_active = []
    second_window_active = []

    users = User.objects.filter(
        is_active=True,
        has_experience_window=True,
        admission_date__isnull=False,
    ).filter(
        Q(demission_date__isnull=True) | Q(demission_date__gte=today)
    ).order_by('admission_date', 'first_name', 'last_name')


    for user in users:
        days_since_admission = (today - user.admission_date).days - 1
        if days_since_admission < 0:
            continue

        primary_sector = user.primary_sector
        sector_name = primary_sector.name if primary_sector else user.sectors_display
        if not sector_name or sector_name == 'Nenhum setor':
            sector_name = 'Sem setor'

        if days_since_admission <= 45:
            window_name = '1a janela (45 dias)'
            days_remaining = 44 - days_since_admission - 1
            window_end_date = user.admission_date + timedelta(days=44)
            window_key = 'FIRST'
        elif days_since_admission <= 90:
            window_name = '2a janela (90 dias)'
            days_remaining = 89 - days_since_admission - 1
            window_end_date = user.admission_date + timedelta(days=89)
            window_key = 'SECOND'
        else:
            continue

        # Não exibir no popup quem já passou da janela (days_remaining negativo)
        if days_remaining < 0:
            continue


        item = {
            'user_id': user.id,
            'full_name': user.full_name or user.email,
            'sector_name': sector_name,
            'admission_date': user.admission_date,
            'window_name': window_name,
            'days_remaining': days_remaining,
            'window_end_date': window_end_date,
            'is_last_10_days_alert': 0 <= days_remaining <= 10,
        }


        if window_key == 'FIRST':
            first_window_active.append(item)
        else:
            second_window_active.append(item)

    first_window_active.sort(
        key=lambda item: (not item['is_last_10_days_alert'], item['days_remaining'], item['full_name'])
    )
    second_window_active.sort(
        key=lambda item: (not item['is_last_10_days_alert'], item['days_remaining'], item['full_name'])
    )

    return {
        'first_window_active': first_window_active,
        'second_window_active': second_window_active,
        'alerts_count': sum(
            1 for item in (first_window_active + second_window_active) if item['is_last_10_days_alert']
        ),
    }


def _avisos_ocultos(user):
    try:
        from portal_popups.context_processors import avisos_ocultos_do_superadmin
        return avisos_ocultos_do_superadmin(user)
    except Exception:
        return []


def _saudacao():
    hora = timezone.localtime().hour
    return 'Bom dia' if 5 <= hora < 12 else 'Boa tarde' if 12 <= hora < 18 else 'Boa noite'


COMUNICADOS_NA_HOME = 12      # fecha as linhas de três (celular) e de quatro quadradinhos
DIAS_DE_NOVO = 30             # depois disso o quadradinho perde o selo, mesmo sem ter sido aberto


def _por_situacao(comunicados, user):
    """Põe em cada comunicado a ``situacao`` dele para a pessoa e se é recente e ela não abriu (``novo``), numa consulta só; devolve a lista."""
    comunicados, desde = list(comunicados), timezone.now() - timedelta(days=DIAS_DE_NOVO)
    leituras = dict(CommunicationRead.objects.filter(
        user=user, communication_id__in=[c.id for c in comunicados]).values_list('communication_id', 'status'))
    for c in comunicados:
        c.situacao, c.novo = leituras.get(c.id, 'NAO_VISUALIZADO'), c.id not in leituras and c.created_at >= desde
    return comunicados


@login_required
def home_feed(request):
    """View principal da home com feed de comunicados"""
    # Colaborador PADRÃO em janela de experiência ou com curso a fazer começa a
    # home dentro de /cursos/. Nunca derruba a home: erro no módulo de cursos é
    # ignorado e o feed carrega normalmente.
    try:
        from cursos.permissions import deve_ir_para_cursos
        if deve_ir_para_cursos(request.user):
            return redirect('cursos:meus_cursos')
    except Exception:
        pass

    # Comunicados fixados
    pinned_communications = Communication.objects.filter(
        is_pinned=True
    ).filter(
        Q(send_to_all=True) | Q(recipients=request.user)
    ).distinct().select_related('sender').prefetch_related('images', 'liked_by').order_by('-created_at')[:3]

    # Feed de comunicados (não fixados)
    communications_list = Communication.objects.filter(
        is_pinned=False
    ).filter(
        Q(send_to_all=True) | Q(recipients=request.user)
    ).distinct().select_related('sender').prefetch_related('images', 'liked_by', 'comments').order_by('-created_at')
    
    # Reconhecimento (antes "Elogios Recentes"): a faixa da home mostra os mais
    # recentes e o "Ver todos" leva ao mural com todos (compliments:mural).
    recent_compliments = []
    total_reconhecimentos = 0
    try:
        from compliments.models import Compliment
        reconhecimentos = Compliment.objects.filter(is_active=True)
        recent_compliments = list(reconhecimentos.select_related(
            'from_user', 'to_user', 'to_user__sector', 'to_sector'
        ).order_by('-created_at')[:12])
        total_reconhecimentos = reconhecimentos.count()
    except ImportError:
        # App de elogios não disponível
        pass
    
    # Feed da rede (25/11/2026): as publicações mais recentes, com a caixa de publicar.
    feed_posts, feed_tem_mais = [], False
    try:
        from social.servicos import pagina_do_feed
        feed_posts, feed_tem_mais = pagina_do_feed(request.user, limite=3)
    except Exception:  # noqa: BLE001 — a home não cai por causa do feed
        import logging
        logging.getLogger(__name__).warning('Home: feed da rede não carregou', exc_info=True)

    # Paginação
    paginator = Paginator(communications_list, COMUNICADOS_NA_HOME)
    page_number = request.GET.get('page')
    communications = paginator.get_page(page_number)
    communications.object_list = _por_situacao(communications.object_list, request.user)

    # Quem recebe o painel pode desligar o popup em Meu perfil (vem ligado para todos).
    show_experience_window_popup = (_ve_painel_de_experiencia(request.user)
                                    and getattr(request.user, 'popup_janela_experiencia', True))
    experience_window_data = _get_experience_window_alerts_for_dp() if show_experience_window_popup else {
        'first_window_active': [],
        'second_window_active': [],
        'alerts_count': 0,
    }
    
    # Trilhas obrigatórias pendentes (popup na Home)
    mandatory_trails_pending = []
    try:
        from knowledge_trails.models import KnowledgeTrail
        mandatory_trails_pending = KnowledgeTrail.get_pending_mandatory_for_user(request.user)
    except Exception:
        mandatory_trails_pending = []

    # Resgates aprovados aguardando retirada na SEDE (popup na home)
    from prizes.models import Redemption
    pickup_redemptions = Redemption.objects.filter(
        user=request.user,
        status='APROVADO',
        pickup_notified_at__isnull=False,
        pickup_deadline__isnull=False,
    ).select_related('prize').order_by('pickup_deadline')

    context = {
        'pinned_communications': pinned_communications,
        'communications': communications,
        'recent_compliments': recent_compliments,
        'total_reconhecimentos': total_reconhecimentos,
        'feed_posts': feed_posts,
        'feed_tem_mais': feed_tem_mais,
        'feed_ultimo': feed_posts[-1].pk if feed_posts else '',
        'avisos_ocultos': _avisos_ocultos(request.user),
        'saudacao': _saudacao(),
        'pickup_redemptions': pickup_redemptions,
        'mandatory_trails_pending': mandatory_trails_pending,
        'show_mandatory_trails_popup': bool(mandatory_trails_pending),
        'show_experience_window_popup': show_experience_window_popup and (
            bool(experience_window_data['first_window_active'])
            or bool(experience_window_data['second_window_active'])
        ),
        'experience_window_alerts': (
            experience_window_data['first_window_active'] + experience_window_data['second_window_active']
        ),
        'experience_window_first_active': experience_window_data['first_window_active'],
        'experience_window_second_active': experience_window_data['second_window_active'],
        'experience_window_alerts_count': experience_window_data['alerts_count'],
    }
    return render(request, 'home.html', context)


@login_required
@require_http_methods(["POST"])
@ensure_csrf_cookie
def communication_react(request, communication_id):
    """Endpoint para reações nos comunicados"""
    communication = get_object_or_404(Communication, id=communication_id)
    
    try:
        data = json.loads(request.body)
        reaction = data.get('reaction')
        
        
        if reaction not in ['like']:
            return JsonResponse({'success': False, 'error': 'Reação inválida'})
        
        # Mapear reação para campo do modelo
        reaction_field_map = {
            'like': 'liked_by'
        }
        
        reaction_field = getattr(communication, reaction_field_map[reaction])
        
        # Toggle da reação
        if reaction_field.filter(id=request.user.id).exists():
            reaction_field.remove(request.user)
            added = False
        else:
            reaction_field.add(request.user)
            added = True
        
        # Retornar nova contagem
        count = reaction_field.count()
        
        
        return JsonResponse({
            'success': True,
            'added': added,
            'count': count,
            'reaction': reaction
        })
        
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})


@login_required
def communication_list(request):
    """Lista todos os comunicados do usuário"""
    if request.user.hierarchy == 'SUPERADMIN':
        communications = Communication.objects.all().select_related('sender').prefetch_related(
            'viewed_by', 'liked_by', 'comments', 'images'
        ).order_by('-created_at')
    else:
        # Para outros usuários, mostrar apenas comunicados gerais e destinados a ele que estão ativos
        from django.utils import timezone
        now = timezone.now()
        
        communications = Communication.objects.filter(
            Q(send_to_all=True) | Q(recipients=request.user) | Q(sender=request.user)
        ).filter(
            Q(active_from__isnull=True) | Q(active_from__lte=now)
        ).filter(
            Q(active_until__isnull=True) | Q(active_until__gte=now)
        ).select_related('sender').prefetch_related(
            'viewed_by', 'liked_by', 'comments', 'images'
        ).distinct().order_by('-created_at')
    
    communications = _por_situacao(communications, request.user)
    status_counts = {
        'NAO_VISUALIZADO': 0,
        'ESTOU_CIENTE': 0,
        'ESTOU_COM_DUVIDA': 0
    }
    for comm in communications:
        status_counts[comm.situacao] = status_counts.get(comm.situacao, 0) + 1
    
    return render(request, 'communications/list.html', {
        'communications': communications,
        'status_counts': status_counts,
    })


# Anexos do comunicado: imagem, vídeo e PDF (18/11/2026); Word e Excel (09/12/2026).
LIMITE_DO_ANEXO = {'imagem': 20 * 1024 * 1024, 'video': 100 * 1024 * 1024, 'pdf': 30 * 1024 * 1024,
                   'documento': 20 * 1024 * 1024}
ROTULO_DO_LIMITE = {'imagem': 'imagem', 'video': 'vídeo', 'pdf': 'PDF', 'documento': 'Word/Excel'}
MAXIMO_DE_ANEXOS = 20
from .models import EXTENSOES_IMAGEM, EXTENSOES_VIDEO, EXTENSOES_PDF, EXTENSOES_DOCUMENTO  # noqa: E402

# Imagem sem extensão (colada, câmera do celular) entra pelo tipo — mas só os de bitmap:
# SVG é XML com script e o anexo é servido pelo próprio portal.
TIPOS_DE_IMAGEM_SEM_EXTENSAO = {'image/jpeg': '.jpg', 'image/png': '.png', 'image/gif': '.gif',
                                'image/webp': '.webp', 'image/heic': '.heic', 'image/heif': '.heif'}
EXTENSOES_ACEITAS = EXTENSOES_IMAGEM + EXTENSOES_VIDEO + EXTENSOES_PDF + EXTENSOES_DOCUMENTO
ZIP = b'PK\x03\x04'                       # .docx e .xlsx
OLE = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'   # .doc e .xls antigos


def _erro_do_anexo(arquivo):
    """O que impede o arquivo de entrar no comunicado — ou None.

    Só entra extensão da lista (imagem, vídeo, PDF, Word, Excel/CSV) e o começo do arquivo
    tem que bater com o tipo: o anexo é servido pelo próprio portal.
    """
    import os
    from .models import tipo_do_anexo
    nome = arquivo.name or ''
    ext = os.path.splitext(nome)[1].lower()
    if not ext and (arquivo.content_type or '').lower() in TIPOS_DE_IMAGEM_SEM_EXTENSAO:
        arquivo.name = nome = (nome or 'imagem') + TIPOS_DE_IMAGEM_SEM_EXTENSAO[arquivo.content_type.lower()]
        ext = os.path.splitext(nome)[1].lower()
    if ext not in EXTENSOES_ACEITAS:
        return f'"{nome}" não é um tipo aceito (imagem, vídeo, PDF, Word ou Excel).'
    tipo = tipo_do_anexo(nome)
    if not arquivo.size:
        return f'"{nome}" chegou vazio.'
    limite = LIMITE_DO_ANEXO[tipo]
    if arquivo.size > limite:
        return (f'"{nome}" tem {arquivo.size / 1024 / 1024:.0f} MB — o limite para '
                f'{ROTULO_DO_LIMITE[tipo]} é {limite // 1024 // 1024} MB.')
    inicio = arquivo.read(2048)
    arquivo.seek(0)
    if tipo == 'pdf' and b'%PDF' not in inicio[:1024]:
        return f'"{nome}" não é um PDF válido.'
    if ext in ('.docx', '.xlsx') and not inicio.startswith(ZIP):
        return f'"{nome}" não é um arquivo {"Word" if ext == ".docx" else "Excel"} válido.'
    if ext in ('.doc', '.xls') and not inicio.startswith(OLE):
        return f'"{nome}" não é um arquivo {"Word" if ext == ".doc" else "Excel"} válido.'
    if ext == '.csv' and b'\x00' in inicio:
        return f'"{nome}" não é um CSV de texto.'
    return None


def _anexar(communication, arquivo, legenda, ordem):
    """Cria o anexo guardando o nome original e o tamanho (o caminho no storage vira uuid)."""
    from .models import CommunicationImage
    legenda = (legenda or '').strip()[:200]
    if not legenda and arquivo.name.lower().endswith('.pdf'):
        # Como sempre foi: o PDF sem legenda leva o nome do arquivo.
        legenda = arquivo.name.rsplit('.', 1)[0][:200]
    return CommunicationImage.objects.create(
        communication=communication, image=arquivo, caption=legenda, order=ordem,
        nome_arquivo=(arquivo.name or '')[-255:], tamanho=arquivo.size)


def pode_ver_comunicado(user, communication):
    """Quem pode abrir os anexos: os mesmos que recebem o comunicado (todos, ou os
    destinatários), quem enviou, o SUPERADMIN e quem gerencia usuários (que já comenta)."""
    if not (user and user.is_authenticated):
        return False
    if (user.is_superuser or getattr(user, 'hierarchy', '') == 'SUPERADMIN'
            or communication.sender_id == user.id or communication.send_to_all):
        return True
    if communication.recipients.filter(pk=user.pk).exists():
        return True
    try:
        return bool(user.can_manage_users())
    except Exception:  # noqa: BLE001
        return False


def _anexo_permitido(request, communication_id, anexo_id):
    from django.http import Http404
    from .models import CommunicationImage
    anexo = get_object_or_404(CommunicationImage.objects.select_related('communication'),
                              pk=anexo_id, communication_id=communication_id)
    # 404 (e não 403) para quem não recebe: não confirma que o comunicado existe.
    if not anexo.image or not pode_ver_comunicado(request.user, anexo.communication):
        raise Http404('Anexo não encontrado.')
    return anexo


@login_required
@xframe_options_sameorigin
def communication_attachment_view(request, communication_id, anexo_id):
    """Serve o anexo pelo próprio portal — só para quem pode ver o comunicado.

    O PDF é desenhado na tela pelo PDF.js, que precisa ler o arquivo da mesma origem
    (o MinIO é outro endereço e não manda CORS). Também é o "abrir em tela cheia".
    ``?baixar=1`` devolve como download, com o nome original. Word e Excel saem sempre
    como download; inline só imagem, vídeo e PDF.
    """
    from django.http import FileResponse, Http404

    anexo = _anexo_permitido(request, communication_id, anexo_id)
    try:
        arquivo = anexo.image.open('rb')
    except Exception:
        raise Http404('Arquivo do anexo não encontrado.')
    baixar = request.GET.get('baixar') == '1' or anexo.e_documento
    resposta = FileResponse(arquivo, content_type=anexo.tipo_do_arquivo, as_attachment=baixar,
                            filename=anexo.nome_para_baixar)
    resposta['Cache-Control'] = 'private, max-age=3600'
    resposta['X-Content-Type-Options'] = 'nosniff'
    return resposta


@login_required
def communication_attachment_preview(request, communication_id, anexo_id):
    """Prévia de Word (.docx), Excel (.xlsx) e CSV em JSON — o "Visualizar" desenha na tela."""
    from django.http import Http404
    from . import previa

    anexo = _anexo_permitido(request, communication_id, anexo_id)
    if anexo.ver_na_tela != 'previa':
        raise Http404('Este anexo não tem prévia.')
    try:
        with anexo.image.open('rb') as arquivo:
            dados = previa.previa_do_arquivo(arquivo, anexo.extensao)
    except Exception:  # noqa: BLE001 — arquivo estranho: a tela oferece o download
        import logging
        logging.getLogger(__name__).warning('Prévia do anexo %s falhou', anexo.pk, exc_info=True)
        dados = {'tipo': 'erro', 'mensagem': 'Não deu para mostrar a prévia deste arquivo. Baixe para abrir.'}
    dados['nome'] = anexo.nome_para_baixar
    return JsonResponse(dados)


@login_required
def communication_detail_view(request, communication_id):
    """View to display a single communication with details"""
    communication = get_object_or_404(Communication.objects.prefetch_related('images'), pk=communication_id)
    
    # Mark as read for current user
    if request.user.is_authenticated:
        CommunicationRead.objects.get_or_create(
            communication=communication, 
            user=request.user,
            defaults={'read_at': timezone.now()}
        )
    
    # Get user's status for this communication
    communication_status = {'status': 'NAO_VISUALIZADO', 'status_display': 'Não visualizado'}
    if request.user.is_authenticated:
        try:
            read_obj = CommunicationRead.objects.get(user=request.user, communication=communication)
            communication_status = {
                'status': read_obj.status,
                'status_display': read_obj.get_status_display()
            }
        except CommunicationRead.DoesNotExist:
            pass
    
    # Get all reactions info with user details
    reactions_info = {
        'likes': {
            'count': communication.liked_by.count(),
            'users': communication.liked_by.select_related().all()[:10]
        },
        'views': {
            'count': communication.viewed_by.count(),
            'users': communication.viewed_by.select_related().all()[:10]
        }
    }
    
    # Get status information
    from django.db.models import Q
    status_reads = CommunicationRead.objects.filter(communication=communication).select_related('user')
    
    ciente_users = [read.user for read in status_reads if read.status == 'ESTOU_CIENTE']
    duvida_users = [read.user for read in status_reads if read.status == 'ESTOU_COM_DUVIDA']
    
    status_info = {
        'ciente': {
            'count': len(ciente_users),
            'users': ciente_users[:10]
        },
        'duvida': {
            'count': len(duvida_users),
            'users': duvida_users[:10]
        }
    }
    
    # Get comments for this communication
    comments = communication.comments.select_related('user').order_by('created_at')

    # Status de cada destinatário, detalhado (24/11/2026): o SUPERADMIN vê todos os que
    # marcaram "Estou ciente" (e os demais); quem enviou também — o painel já existia
    # no template, mas a view nunca mandava os dados.
    pode_ver_status = _pode_ver_status_dos_destinatarios(request.user, communication)
    users_status, status_counts = ([], {})
    if pode_ver_status:
        users_status, status_counts = _status_dos_destinatarios(communication, status_reads)
        if request.GET.get('exportar') == 'status':
            return _exportar_status_csv(communication, users_status)

    context = {
        'communication': communication,
        'communication_status': communication_status,
        'reactions_info': reactions_info,
        'status_info': status_info,
        'comments': comments,
        'is_sender': pode_ver_status,
        'users_status': users_status,
        'status_counts': status_counts,
    }
    
    return render(request, 'communications/detail.html', context)


ORDEM_DO_STATUS = {'ESTOU_CIENTE': 0, 'ESTOU_COM_DUVIDA': 1, 'ABRIU': 2, 'NAO_ABRIU': 3}
ROTULO_DO_STATUS = {'ESTOU_CIENTE': 'Ciente', 'ESTOU_COM_DUVIDA': 'Com dúvida',
                    'ABRIU': 'Abriu, sem marcar', 'NAO_ABRIU': 'Não abriu'}


def _pode_ver_status_dos_destinatarios(user, communication):
    return bool(user.is_superuser or getattr(user, 'hierarchy', '') == 'SUPERADMIN'
                or communication.sender_id == user.id)


def _status_dos_destinatarios(communication, status_reads):
    """[{user, status, status_display, aberto_em, respondido_em}] de todos os destinatários + contagens.

    Destinatário = todo usuário ativo (send_to_all) ou os recipients; quem respondeu sem estar
    na lista (ex.: foi tirado depois) também entra. Ciente primeiro, do mais recente ao mais antigo.
    """
    leituras = {r.user_id: r for r in status_reads}
    if communication.send_to_all:
        pessoas = User.objects.filter(is_active=True)
    else:
        pessoas = communication.recipients.all()
    pessoas = list(pessoas.select_related('sector'))
    vistos = {u.id for u in pessoas}
    # Fora da lista só entra quem respondeu (abrir para conferir, como o SUPERADMIN faz, não conta).
    pessoas += [r.user for r in status_reads
                if r.user_id not in vistos and r.status in ('ESTOU_CIENTE', 'ESTOU_COM_DUVIDA')]
    linhas = []
    for u in pessoas:
        r = leituras.get(u.id)
        if r is None:
            status = 'NAO_ABRIU'
        elif r.status in ('ESTOU_CIENTE', 'ESTOU_COM_DUVIDA'):
            status = r.status
        else:
            status = 'ABRIU'
        linhas.append({
            'user': u, 'status': status, 'status_display': ROTULO_DO_STATUS[status],
            'aberto_em': r.read_at if r else None,
            'respondido_em': r.updated_at if r and status in ('ESTOU_CIENTE', 'ESTOU_COM_DUVIDA') else None,
        })
    def quando(x):
        d = x['respondido_em'] or x['aberto_em']
        return -d.timestamp() if d else 0
    linhas.sort(key=lambda x: (ORDEM_DO_STATUS[x['status']], quando(x), (x['user'].get_full_name() or '').lower()))
    contagem = {k: 0 for k in ORDEM_DO_STATUS}
    for x in linhas:
        contagem[x['status']] += 1
    status_counts = {'aware': contagem['ESTOU_CIENTE'], 'with_doubt': contagem['ESTOU_COM_DUVIDA'],
                     'opened': contagem['ABRIU'], 'not_viewed': contagem['NAO_ABRIU'], 'total': len(linhas)}
    return linhas, status_counts


def _exportar_status_csv(communication, users_status):
    import csv
    from django.http import HttpResponse
    resposta = HttpResponse(content_type='text/csv; charset=utf-8')
    resposta['Content-Disposition'] = f'attachment; filename="comunicado-{communication.id}-status.csv"'
    resposta.write('\ufeff')
    w = csv.writer(resposta, delimiter=';')
    w.writerow(['Nome', 'E-mail', 'Cargo', 'Setor', 'Status', 'Abriu em', 'Marcou em'])
    fmt = lambda d: timezone.localtime(d).strftime('%d/%m/%Y %H:%M') if d else ''
    for x in users_status:
        u = x['user']
        w.writerow([u.get_full_name(), u.email, getattr(u, 'job_title', '') or '', u.sector.name if u.sector_id else '',
                    x['status_display'], fmt(x['aberto_em']), fmt(x['respondido_em'])])
    return resposta


COR_HEX = re.compile(r'^#[0-9A-Fa-f]{6}$')


def _cor_do_titulo(request):
    """Lê a cor escolhida para o título, aceitando só hex válido.

    O valor é escrito dentro de um atributo ``style`` no template, então
    qualquer coisa fora de ``#RRGGBB`` é descartada em vez de ser confiada.
    Vazio significa "usa a cor padrão do tema".
    """
    bruto = (request.POST.get('title_color') or '').strip()
    return bruto if COR_HEX.match(bruto) else ''


# Esquemas que não podem virar href: um "javascript:" num link publicado roda
# script no navegador de quem só clicou no comunicado. A checagem do editor
# (static/js/editor-link.js) já barra na origem; esta aqui é a que vale, porque
# é a única que um POST forjado não consegue pular.
HREF_PERIGOSO = re.compile(
    r"""href\s*=\s*(?P<aspas>["'])(?P<valor>[^"']*)(?P=aspas)""", re.I)
ESQUEMA_PERIGOSO = re.compile(r'^(javascript|vbscript|data|file)$', re.I)


def _limpar_links(html):
    """Tira o href de links com esquema perigoso, preservando o resto do HTML.

    Não é um sanitizador completo — o corpo do comunicado é HTML de editor e
    quem cria já precisa de permissão de gestão. O alvo aqui é só o vetor que a
    função de link introduz.
    """
    if not html:
        return html

    def trocar(m):
        valor = unescape(m.group('valor'))
        # "java\tscript:" e "  javascript :" contam como javascript.
        limpo = re.sub(r'[\s\x00-\x20]+', '', valor)
        esquema = limpo.split(':', 1)[0] if ':' in limpo else ''
        if esquema and ESQUEMA_PERIGOSO.match(esquema):
            return 'data-href-removido="1"'
        return m.group(0)

    return HREF_PERIGOSO.sub(trocar, html)


@login_required
def create_communication_view(request):
    """Criar novo comunicado"""
    if not request.user.can_create_communications():
        messages.error(request, 'Você não tem permissão para criar comunicados.')
        return redirect('dashboard')
    
    if request.method == 'POST':
        title = request.POST.get('title')
        message = _limpar_links(request.POST.get('message'))
        send_to_all = request.POST.get('send_to_all') == 'on'
        recipient_ids = request.POST.getlist('recipients')
        communication_group_ids = request.POST.getlist('communication_groups')  # Múltiplos grupos
        is_pinned = request.POST.get('is_pinned') == 'on'
        is_popup = request.POST.get('is_popup') == 'on'
        obrigatorio = request.POST.get('obrigatorio') == 'on'
        sender_group = request.POST.get('sender_group', '')
        custom_group_id = request.POST.get('custom_group', '')  # Manter para compatibilidade
        active_from = request.POST.get('active_from')
        active_until = request.POST.get('active_until')
        
        # Os anexos são conferidos antes de criar o comunicado: um arquivo recusado
        # não pode deixar um comunicado pela metade (nem disparar o aviso no WhatsApp).
        anexos = request.FILES.getlist('photos')
        problema = (f'Máximo de {MAXIMO_DE_ANEXOS} anexos por comunicado.' if len(anexos) > MAXIMO_DE_ANEXOS
                    else next((e for e in map(_erro_do_anexo, anexos) if e), None))
        if problema:
            messages.error(request, f'Comunicado não criado: {problema}')
            return redirect('communications:create_communication')

        try:
            communication = Communication.objects.create(
                title=title,
                title_color=_cor_do_titulo(request),
                message=message,
                sender=request.user,
                send_to_all=send_to_all,
                is_pinned=is_pinned,
                is_popup=is_popup,
                obrigatorio=obrigatorio,
                sender_group=sender_group if sender_group else None,
                custom_group_id=custom_group_id if custom_group_id else None,
                active_from=active_from if active_from else None,
                active_until=active_until if active_until else None
            )
            
            # Processar upload de imagens múltiplas
            if 'photos' in request.FILES:
                photos = request.FILES.getlist('photos')
                
                if photos:
                    # Se tem anexos, forçar is_popup para False
                    communication.is_popup = False
                    communication.save()
                    
                    for index, photo in enumerate(photos):
                        _anexar(communication, photo, request.POST.get(f'caption-{index}', ''), index)
            
            # Manter compatibilidade com imagem única
            elif 'photo' in request.FILES:
                communication.image = request.FILES['photo']
                # Se tem imagem, forçar is_popup para False
                communication.is_popup = False
                communication.save()
            
            # Adicionar destinatários baseado na lógica
            all_recipients = set()
            
            # Processar múltiplos grupos de comunicação
            if communication_group_ids:
                for group_id in communication_group_ids:
                    try:
                        group = CommunicationGroup.objects.get(id=group_id)
                        group_members = group.members.all()
                        all_recipients.update(group_members)
                    except CommunicationGroup.DoesNotExist:
                        continue
                
                # Adicionar todos os destinatários únicos dos grupos
                if all_recipients:
                    communication.recipients.add(*all_recipients)
                    communication.send_to_all = False
                    communication.save()
            
            elif custom_group_id:
                # Se foi selecionado um grupo personalizado (compatibilidade), adicionar apenas os membros do grupo
                custom_group = CommunicationGroup.objects.get(id=custom_group_id)
                communication.recipients.add(*custom_group.members.all())
                communication.send_to_all = False
                communication.save()
            elif not send_to_all and recipient_ids:
                # Adicionar usuários individuais
                recipients = User.objects.filter(id__in=recipient_ids)
                communication.recipients.add(*recipients)
            
            log_action(
                request.user, 
                'COMMUNICATION_CREATE', 
                f'Comunicado criado: {communication.title}',
                request
            )

            # Avisar os destinatários no WhatsApp com link direto para o comunicado.
            try:
                from django.urls import reverse
                from .whatsapp import enviar_whatsapp_comunicado
                link = request.build_absolute_uri(
                    reverse('communications:communication_detail',
                            kwargs={'communication_id': communication.id})
                )
                if communication.send_to_all:
                    audiencia = User.objects.filter(is_active=True).exclude(id=request.user.id)
                else:
                    audiencia = communication.recipients.exclude(id=request.user.id)
                enviar_whatsapp_comunicado(communication.title, audiencia, link,
                                           obrigatorio=communication.obrigatorio)
            except Exception:
                pass

            messages.success(request, f'Comunicado "{communication.title}" criado com sucesso!')
            return redirect('communications:communications_list')
            
        except Exception as e:
            messages.error(request, f'Erro ao criar comunicado: {str(e)}')
    
    # Preparar grupos para o usuário (apenas grupos em que ele é membro)
    user_groups = []
    if request.user.hierarchy in ['GERENTE', 'COORDENACAO', 'DIRETORIA', 'SUPERADMIN', 'ADMIN', 'SUPERVISOR', 'ADMINISTRATIVO']:
        # Mostrar grupos baseado na hierarquia do usuário
        hierarchy_groups = {
            'GERENTE': [('GERENTES', 'Gerentes')],
            'COORDENACAO': [('COORDENACAO', 'Coordenação'), ('GERENTES', 'Gerentes')],
            'DIRETORIA': [('DIRETORIA', 'Diretoria'), ('COORDENACAO', 'Coordenação'), ('GERENTES', 'Gerentes')],
            'SUPERVISOR': [('SUPERVISORES', 'Supervisores')],
            'ADMINISTRATIVO': [('ADMINISTRATIVO', 'Administrativo')],
            'SUPERADMIN': Communication.SENDER_GROUP_CHOICES,
            'ADMIN': Communication.SENDER_GROUP_CHOICES,
        }
        user_groups = hierarchy_groups.get(request.user.hierarchy, [])
    
    context = {
        'users': User.objects.filter(is_active=True).order_by('first_name', 'last_name'),
        'communication_groups': CommunicationGroup.objects.filter(is_active=True).order_by('name'),
        'user_groups': user_groups,
        'user': request.user,
    }
    return render(request, 'communications/create.html', context)


@login_required
def edit_communication_view(request, communication_id):
    """Editar comunicado existente"""
    communication = get_object_or_404(Communication, id=communication_id)
    
    # Verificar permissões (apenas o criador ou superadmin)
    if communication.sender != request.user and not request.user.hierarchy == 'SUPERADMIN':
        messages.error(request, 'Você não tem permissão para editar este comunicado.')
        return redirect('communications:communications_list')
    
    if request.method == 'POST':
        communication.title = request.POST.get('title')
        communication.title_color = _cor_do_titulo(request)
        communication.message = _limpar_links(request.POST.get('message'))
        communication.send_to_all = request.POST.get('send_to_all') == 'on'
        communication.is_pinned = request.POST.get('is_pinned') == 'on'
        communication.is_popup = request.POST.get('is_popup') == 'on'
        communication.obrigatorio = request.POST.get('obrigatorio') == 'on'
        
        active_from = request.POST.get('active_from')
        active_until = request.POST.get('active_until')
        communication.active_from = active_from if active_from else None
        communication.active_until = active_until if active_until else None
        
        recipient_ids = request.POST.getlist('recipients')

        # Anexos do carrossel (imagem, vídeo e PDF) também na edição — 07/12/2026: "Permita colocar o PDF
        # tambem na parte de edição, está só na hora de adicionar". Confere tudo antes de mexer.
        atuais = list(communication.images.all())
        remover = {int(i) for i in request.POST.getlist('remover_anexo') if i.isdigit()}
        novos = request.FILES.getlist('photos')
        ficam = [a for a in atuais if a.pk not in remover]
        problema = (f'Máximo de {MAXIMO_DE_ANEXOS} anexos por comunicado.'
                    if len(ficam) + len(novos) > MAXIMO_DE_ANEXOS
                    else next((e for e in map(_erro_do_anexo, novos) if e), None))
        if problema:
            messages.error(request, f'Comunicado não salvo: {problema}')
            return redirect('communications:edit_communication', communication_id=communication.id)
        for a in atuais:
            if a.pk in remover:
                try:
                    a.image.delete(save=False)
                except Exception:
                    pass
                a.delete()
        proxima = max((a.order for a in ficam), default=-1) + 1
        for i, arquivo in enumerate(novos):
            _anexar(communication, arquivo, request.POST.get(f'legenda_nova-{i}'), proxima + i)
        if ficam or novos:
            communication.is_popup = False  # como na criação: com anexo, não é pop-up

        # Processar remoção de imagem
        if request.POST.get('remove_photo'):
            if communication.image:
                communication.image.delete()
                communication.image = None
        
        # Processar upload de nova imagem
        if 'photo' in request.FILES:
            # Remover imagem antiga se existir
            if communication.image:
                communication.image.delete()
            communication.image = request.FILES['photo']
        
        try:
            communication.save()
            
            # Atualizar destinatários
            if not communication.send_to_all and recipient_ids:
                recipients = User.objects.filter(id__in=recipient_ids)
                communication.recipients.set(recipients)
            elif communication.send_to_all:
                communication.recipients.clear()
            
            log_action(
                request.user, 
                'COMMUNICATION_UPDATE', 
                f'Comunicado editado: {communication.title}',
                request
            )
            
            messages.success(request, f'Comunicado "{communication.title}" editado com sucesso!')
            return redirect('communications:communication_detail', communication_id=communication.id)
            
        except Exception as e:
            messages.error(request, f'Erro ao editar comunicado: {str(e)}')
    
    context = {
        'communication': communication,
        'users': User.objects.filter(is_active=True).select_related('sector').order_by('first_name', 'last_name'),
        # Um conjunto só: o template perguntava "u in communication.recipients.all" — uma consulta por pessoa.
        'destinatarios': set(communication.recipients.values_list('id', flat=True)),
        'user': request.user,
    }
    return render(request, 'communications/edit.html', context)


@login_required
def delete_communication_view(request, communication_id):
    """Excluir comunicado"""
    communication = get_object_or_404(Communication, id=communication_id)
    
    # Verificar permissões (apenas o criador ou superadmin)
    if communication.sender != request.user and not request.user.hierarchy == 'SUPERADMIN':
        messages.error(request, 'Você não tem permissão para excluir este comunicado.')
        return redirect('communications:communications_list')
    
    if request.method == 'POST':
        title = communication.title
        communication.delete()
        
        log_action(
            request.user, 
            'COMMUNICATION_DELETE', 
            f'Comunicado excluído: {title}',
            request
        )
        
        messages.success(request, f'Comunicado "{title}" excluído com sucesso!')
        return redirect('communications:communications_list')
    
    return render(request, 'communications/delete.html', {
        'communication': communication,
        'user': request.user,
    })


@login_required
def get_unread_communications(request):
    """API para buscar comunicados não lidos (apenas ativos)"""
    from django.utils import timezone
    user = request.user
    now = timezone.now()
    
    # Buscar comunicados não lidos que estão ativos
    unread_communications = Communication.objects.filter(
        models.Q(recipients=user) | models.Q(send_to_all=True)
    ).filter(
        models.Q(active_from__isnull=True) | models.Q(active_from__lte=now)
    ).filter(
        models.Q(active_until__isnull=True) | models.Q(active_until__gte=now)
    ).exclude(
        communicationread__user=user
    ).distinct()
    
    data = []
    for comm in unread_communications[:5]:  # Últimos 5
        data.append({
            'id': comm.id,
            'title': comm.title,
            'message': comm.message[:100] + '...' if len(comm.message) > 100 else comm.message,
            'sender': comm.sender.full_name,
            'created_at': comm.created_at.strftime('%d/%m/%Y %H:%M'),
        })
    
    return JsonResponse({
        'communications': data,
        'count': unread_communications.count()
    })


from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods


@login_required
@require_http_methods(["POST"])
@ensure_csrf_cookie
def update_communication_status(request, communication_id):
    """Atualizar status de confirmação do comunicado"""
    if request.method == 'POST':
        communication = get_object_or_404(Communication, id=communication_id)
        user = request.user
        
        
        # Check if it's an AJAX request
        if request.content_type == 'application/json':
            import json
            data = json.loads(request.body)
            status = data.get('status')
        else:
            status = request.POST.get('status')
        
        if status in ['ESTOU_CIENTE', 'ESTOU_COM_DUVIDA']:
            comm_read, created = CommunicationRead.objects.get_or_create(
                communication=communication,
                user=user,
                defaults={'read_at': timezone.now()}
            )
            comm_read.status = status
            comm_read.save()
            
            
            # If it's an AJAX request, return JSON
            if request.content_type == 'application/json':
                return JsonResponse({
                    'success': True, 
                    'status': status,
                    'status_display': comm_read.get_status_display()
                })
            
            messages.success(request, f'Status atualizado: {comm_read.get_status_display()}')
        else:
            # If it's an AJAX request, return JSON error
            if request.content_type == 'application/json':
                return JsonResponse({'success': False, 'error': 'Status inválido.'})
            
            messages.error(request, 'Status inválido.')
    
    return redirect('communications:communication_detail', communication_id=communication_id)


class CommunicationViewSet(viewsets.ModelViewSet):
    queryset = Communication.objects.all()
    serializer_class = CommunicationSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        user = self.request.user
        if user.can_manage_users():
            return Communication.objects.all()
        else:
            return Communication.objects.filter(
                models.Q(recipients=user) | models.Q(send_to_all=True) | models.Q(sender=user)
            ).distinct()
    
    @action(detail=True, methods=['post'])
    def mark_read(self, request, pk=None):
        communication = self.get_object()
        user = request.user
        
        read_obj, created = CommunicationRead.objects.get_or_create(
            communication=communication,
            user=user
        )
        
        return Response({'message': 'Comunicado marcado como lido'})
    
    @action(detail=False, methods=['get'])
    def unread_count(self, request):
        user = request.user
        count = Communication.objects.filter(
            models.Q(recipients=user) | models.Q(send_to_all=True)
        ).exclude(
            communicationread__user=user
        ).distinct().count()
        
        return Response({'count': count})


@login_required
@require_POST
@login_required
@require_POST
def add_comment(request, communication_id):
    """Adicionar comentário a um comunicado"""
    communication = get_object_or_404(Communication, id=communication_id)
    content = request.POST.get('content', '').strip()
    
    if not content:
        return JsonResponse({'success': False, 'error': 'Comentário não pode estar vazio'})
    
    # Verificar se o usuário pode comentar
    can_comment = (
        communication.send_to_all or 
        communication.recipients.filter(id=request.user.id).exists() or
        communication.sender == request.user or
        request.user.can_manage_users()
    )
    
    if not can_comment:
        return JsonResponse({'success': False, 'error': 'Sem permissão para comentar'})
    
    comment = CommunicationComment.objects.create(
        communication=communication,
        user=request.user,
        content=content
    )
    
    # Preparar avatar do usuário
    if request.user.profile_picture:
        user_avatar = f'<img src="{request.user.profile_picture.url}" alt="{request.user.full_name}" class="w-8 h-8 rounded-full">'
    else:
        initials = f"{request.user.first_name[0].upper()}{request.user.last_name[0].upper()}" if request.user.first_name and request.user.last_name else "U"
        user_avatar = f'''<div class="w-8 h-8 bg-gray-500 rounded-full flex items-center justify-center">
            <span class="text-white text-xs font-medium">{initials}</span>
        </div>'''
    
    return JsonResponse({
        'success': True,
        'comment': {
            'id': comment.id,
            'content': comment.content.replace('\n', '<br>'),
            'user_name': comment.user.full_name,
            'user_avatar': user_avatar,
            'created_at': comment.created_at.strftime('%d/%m/%Y %H:%M')
        }
    })


@login_required
@require_POST
def delete_comment(request, comment_id):
    """Deletar comentário"""
    comment = get_object_or_404(CommunicationComment, id=comment_id)
    
    # Só o autor do comentário ou admin pode deletar
    if comment.user != request.user and not request.user.can_manage_users():
        return JsonResponse({'success': False, 'error': 'Sem permissão'})
    
    comment.delete()
    return JsonResponse({'success': True})
