from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.paginator import Paginator
from django.http import JsonResponse, HttpResponse
from django.db.models import Count, Sum, Q, Prefetch
from django.utils import timezone
from django.template.loader import render_to_string
from django.views.decorators.http import require_POST
from django.urls import reverse
from .models import (
    KnowledgeTrail, TrailModule, Lesson, QuizQuestion, QuizOption, QuizAnswer,
    TrailProgress, LessonProgress, Certificate
)
from .modulo import pode_gerir_trilhas
from users.models import Sector, User
import json


def _can_manage_trail(user, trail):
    """Verifica se o usuário pode gerenciar/avaliar uma trilha específica."""
    if not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser or getattr(user, 'hierarchy', None) in ['SUPERADMIN', 'ADMIN']:
        return True
    if getattr(user, 'hierarchy', None) == 'SUPERVISOR':
        user_sectors = list(user.sectors.all())
        if user.sector:
            user_sectors.append(user.sector)
        return trail.sector in user_sectors
    return False


def _compute_quiz_score(lesson, user, attempt_number):
    """Calcula a pontuação (%) de uma tentativa com base nos pontos concedidos.

    Múltipla escolha pontua automaticamente; discursivas pontuam após a
    avaliação do gestor (awarded_points). Antes da avaliação valem 0.
    """
    questions = list(lesson.quiz_questions.all())
    total_points = sum(q.points for q in questions)
    if total_points <= 0:
        return 0
    earned = QuizAnswer.objects.filter(
        user=user,
        question__lesson=lesson,
        attempt_number=attempt_number,
    ).aggregate(total=Sum('awarded_points'))['total'] or 0
    return min(round(earned / total_points * 100), 100)


@login_required
def trails_dashboard(request):
    """Dashboard principal de trilhas de conhecimento"""
    user = request.user
    
    # Buscar todas as trilhas ativas
    trails = KnowledgeTrail.objects.filter(is_active=True).select_related('sector').prefetch_related(
        'modules__lessons'
    ).annotate(
        total_modules=Count('modules', filter=Q(modules__is_active=True)),
        total_lessons=Count('modules__lessons', filter=Q(
            modules__is_active=True,
            modules__lessons__is_active=True
        ))
    )
    
    # Determinar setores que o usuário pode gerenciar
    user_sectors = []
    if hasattr(user, 'hierarchy'):
        if user.hierarchy in ['SUPERADMIN', 'ADMIN'] or user.is_superuser:
            # SUPERADMIN e ADMIN veem todas as trilhas
            user_sectors = None  # None significa todos
        elif user.hierarchy == 'SUPERVISOR':
            # SUPERVISOR vê apenas trilhas do seu setor
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
    
    # Adicionar progresso do usuário
    trail_data = []
    # Só lê. get_progress grava linha "não iniciado" em toda trilha, e esta tela é
    # a entrada de Trilhas e Treinamentos: quem só veio ver um treinamento inflaria
    # o total de manage_trail e impediria apagar a trilha (delete_trail olha isso).
    progresso_por_trilha = {
        p.trail_id: p for p in TrailProgress.objects.filter(user=user, trail__in=[t.pk for t in trails])
    }
    for trail in trails:
        progress = progresso_por_trilha.get(trail.pk)
        completion = trail.get_completion_percentage(user)
        
        # Determinar se pode gerenciar esta trilha
        can_manage = False
        if user_sectors is None:  # SUPERADMIN
            can_manage = True
        elif user_sectors and trail.sector in user_sectors:  # SUPERVISOR do setor
            can_manage = True
        
        trail_data.append({
            'trail': trail,
            'progress': progress,
            'completion': completion,
            'can_manage': can_manage
        })
    
    # Estatísticas do usuário
    user_stats = {
        'total_trails_started': TrailProgress.objects.filter(
            user=user,
            status__in=['in_progress', 'completed']
        ).count(),
        'total_trails_completed': TrailProgress.objects.filter(
            user=user,
            status='completed'
        ).count(),
        'total_points': TrailProgress.objects.filter(user=user).aggregate(
            total=Sum('total_points_earned')
        )['total'] or 0,
        'total_lessons_completed': LessonProgress.objects.filter(
            user=user,
            completed=True
        ).count(),
    }
    
    # Certificados do usuário
    certificates = Certificate.objects.filter(user=user).select_related('trail').order_by('-issued_at')[:5]
    
    # Verificar se pode criar trilhas
    can_create = pode_gerir_trilhas(user)

    context = {
        'trail_data': trail_data,
        'user_stats': user_stats,
        'certificates': certificates,
        'can_create': can_create,
    }
    
    return render(request, 'knowledge_trails/dashboard.html', context)


@login_required
def trail_detail(request, trail_id):
    """Visualização detalhada de uma trilha com minimapa"""
    trail = get_object_or_404(
        KnowledgeTrail.objects.prefetch_related(
            Prefetch('modules', queryset=TrailModule.objects.filter(is_active=True).prefetch_related(
                Prefetch('lessons', queryset=Lesson.objects.filter(is_active=True))
            ))
        ),
        id=trail_id,
        is_active=True
    )
    
    user = request.user
    progress = trail.get_progress(user)
    completion = trail.get_completion_percentage(user)
    
    # Verificar permissão de gerenciamento
    can_manage = False
    if hasattr(user, 'hierarchy'):
        if user.hierarchy in ['SUPERADMIN', 'ADMIN'] or user.is_superuser:
            # SUPERADMIN e ADMIN podem gerenciar todas as trilhas
            can_manage = True
        elif user.hierarchy == 'SUPERVISOR':
            # SUPERVISOR pode gerenciar trilhas do seu setor
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            can_manage = trail.sector in user_sectors
    
    # Preparar dados dos módulos
    modules_data = []
    for module in trail.modules.all():
        is_unlocked = module.is_unlocked_for_user(user)
        lessons_data = []
        
        for lesson in module.lessons.all():
            lesson_progress = LessonProgress.objects.filter(
                lesson=lesson,
                user=user
            ).first()
            
            lessons_data.append({
                'lesson': lesson,
                'progress': lesson_progress,
                'is_unlocked': lesson.is_unlocked_for_user(user) if is_unlocked else False,
                'completed': lesson_progress.completed if lesson_progress else False
            })
        
        completed_lessons = sum(1 for l in lessons_data if l['completed'])
        total_lessons = len(lessons_data)
        
        modules_data.append({
            'module': module,
            'is_unlocked': is_unlocked,
            'lessons': lessons_data,
            'completed_lessons': completed_lessons,
            'total_lessons': total_lessons,
            'completion_percentage': round((completed_lessons / total_lessons * 100)) if total_lessons > 0 else 0
        })
    
    # Assinatura: só aparece quando a trilha pede e a pessoa concluiu — é o
    # fecho da conclusão, não um campo a mais no meio do caminho.
    assinatura = trail.signatures.filter(user=request.user).first()
    context = {
        'trail': trail,
        'progress': progress,
        'completion': completion,
        'modules_data': modules_data,
        'can_manage': can_manage,
        'assinatura': assinatura,
        'pode_assinar': (trail.require_signature and not assinatura
                         and bool(progress and progress.status == 'completed')),
        'nome_para_assinar': request.user.get_full_name(),
    }
    
    return render(request, 'knowledge_trails/trail_detail.html', context)


@login_required
def lesson_view(request, lesson_id):
    """Visualização de uma lição específica"""
    lesson = get_object_or_404(
        Lesson.objects.select_related('module__trail').prefetch_related('quiz_questions__options'),
        id=lesson_id,
        is_active=True
    )
    
    user = request.user
    trail = lesson.module.trail
    
    # Verificar se a lição está desbloqueada
    if not lesson.is_unlocked_for_user(user):
        messages.error(request, 'Esta lição ainda está bloqueada. Complete as lições anteriores primeiro.')
        return redirect('knowledge_trails:trail_detail', trail_id=trail.id)
    
    # Buscar ou criar progresso
    lesson_progress, created = LessonProgress.objects.get_or_create(
        lesson=lesson,
        user=user
    )
    
    # Se for POST, processar conclusão ou quiz
    if request.method == 'POST':
        action = request.POST.get('action')
        
        if action == 'complete' and lesson.lesson_type != 'quiz':
            # Marcar como concluída
            lesson_progress.mark_completed()
            messages.success(request, f'✅ Lição "{lesson.title}" concluída! Você ganhou {lesson.points} pontos!')
            
            # Verificar se a trilha foi concluída
            trail_progress = trail.get_progress(user)
            if trail_progress.status == 'completed' and trail.enable_certificate:
                # Gerar certificado
                certificate, cert_created = Certificate.objects.get_or_create(
                    trail_progress=trail_progress,
                    user=user,
                    trail=trail
                )
                if cert_created:
                    messages.success(request, '🎉 Parabéns! Você concluiu a trilha e recebeu um certificado!')
                    return redirect('knowledge_trails:certificate_view', certificate_id=certificate.id)
            
            # Ir para próxima lição ou voltar à trilha
            next_lesson = Lesson.objects.filter(
                module=lesson.module,
                order__gt=lesson.order,
                is_active=True
            ).first()
            
            if next_lesson:
                return redirect('knowledge_trails:lesson_view', lesson_id=next_lesson.id)
            else:
                # Próximo módulo
                next_module = TrailModule.objects.filter(
                    trail=trail,
                    order__gt=lesson.module.order,
                    is_active=True
                ).first()
                
                if next_module:
                    first_lesson = next_module.lessons.filter(is_active=True).first()
                    if first_lesson and first_lesson.is_unlocked_for_user(user):
                        return redirect('knowledge_trails:lesson_view', lesson_id=first_lesson.id)
                
                return redirect('knowledge_trails:trail_detail', trail_id=trail.id)
        
        elif action == 'submit_quiz' and lesson.lesson_type == 'quiz':
            # Processar quiz
            quiz_questions = list(lesson.quiz_questions.all())
            total_points = sum(q.points for q in quiz_questions)
            has_discursive = any(q.question_type == 'discursive' for q in quiz_questions)

            # Incrementar tentativa antes de salvar respostas
            lesson_progress.quiz_attempts += 1
            attempt_number = lesson_progress.quiz_attempts

            earned_points = 0
            for question in quiz_questions:
                if question.question_type == 'discursive':
                    # Resposta aberta: aguarda avaliação do gestor (0 pontos provisórios)
                    answer_text = (request.POST.get(f'question_{question.id}_text') or '').strip()
                    QuizAnswer.objects.create(
                        user=user,
                        question=question,
                        selected_option=None,
                        answer_text=answer_text,
                        is_correct=False,
                        grading_status='pending',
                        awarded_points=0,
                        attempt_number=attempt_number,
                    )
                else:
                    selected_option_id = request.POST.get(f'question_{question.id}')
                    selected_option = QuizOption.objects.filter(
                        id=selected_option_id, question=question
                    ).first() if selected_option_id else None
                    is_correct = bool(selected_option and selected_option.is_correct)
                    awarded = question.points if is_correct else 0
                    earned_points += awarded
                    QuizAnswer.objects.create(
                        user=user,
                        question=question,
                        selected_option=selected_option,
                        is_correct=is_correct,
                        grading_status='auto',
                        awarded_points=awarded,
                        attempt_number=attempt_number,
                    )

            score = min(round(earned_points / total_points * 100), 100) if total_points > 0 else 0
            lesson_progress.quiz_score = score

            if has_discursive:
                # Conclui ao enviar: as discursivas serão avaliadas pelo gestor depois
                lesson_progress.mark_completed()
                messages.success(
                    request,
                    f'✅ Quiz enviado! Você ganhou {lesson.points} pontos. '
                    'As respostas discursivas serão avaliadas pelo gestor da trilha '
                    f'(pontuação parcial: {score}%).'
                )

                trail_progress = trail.get_progress(user)
                if trail_progress.status == 'completed' and trail.enable_certificate:
                    certificate, cert_created = Certificate.objects.get_or_create(
                        trail_progress=trail_progress,
                        user=user,
                        trail=trail
                    )
                    if cert_created:
                        messages.success(request, '🎉 Parabéns! Você concluiu a trilha e recebeu um certificado!')
                        return redirect('knowledge_trails:certificate_view', certificate_id=certificate.id)

                return redirect('knowledge_trails:trail_detail', trail_id=trail.id)

            # Quiz apenas de múltipla escolha: mantém o critério de 70% para aprovar
            if score >= 70:
                lesson_progress.mark_completed()
                messages.success(request, f'✅ Quiz concluído! Pontuação: {score}%. Você ganhou {lesson.points} pontos!')

                # Verificar conclusão da trilha
                trail_progress = trail.get_progress(user)
                if trail_progress.status == 'completed' and trail.enable_certificate:
                    certificate, cert_created = Certificate.objects.get_or_create(
                        trail_progress=trail_progress,
                        user=user,
                        trail=trail
                    )
                    if cert_created:
                        messages.success(request, '🎉 Parabéns! Você concluiu a trilha e recebeu um certificado!')
                        return redirect('knowledge_trails:certificate_view', certificate_id=certificate.id)

                return redirect('knowledge_trails:trail_detail', trail_id=trail.id)
            else:
                lesson_progress.save()
                messages.warning(request, f'⚠️ Pontuação: {score}%. Você precisa de pelo menos 70% para passar. Tente novamente!')
    
    # Buscar próxima lição
    next_lesson = Lesson.objects.filter(
        module=lesson.module,
        order__gt=lesson.order,
        is_active=True
    ).first()
    
    # Buscar imagens de slide se for tipo slides_images
    slide_images = []
    if lesson.lesson_type == 'slides_images':
        slide_images = lesson.slide_images.filter(
            image__isnull=False
        ).exclude(
            image=''
        ).order_by('order', 'id')
    
    context = {
        'lesson': lesson,
        'trail': trail,
        'lesson_progress': lesson_progress,
        'next_lesson': next_lesson,
        'slide_images': slide_images,
    }
    
    return render(request, 'knowledge_trails/lesson_view.html', context)


@login_required
def leaderboard(request, trail_id):
    """Ranking de usuários em uma trilha"""
    trail = get_object_or_404(KnowledgeTrail, id=trail_id, is_active=True)
    
    # Buscar progresso de usuários
    leaderboard_data = TrailProgress.objects.filter(
        trail=trail
    ).select_related('user').order_by('-total_points_earned', 'completed_at')[:50]
    
    # Posição do usuário atual
    user_progress = trail.get_progress(request.user)
    user_rank = TrailProgress.objects.filter(
        trail=trail,
        total_points_earned__gt=user_progress.total_points_earned
    ).count() + 1
    
    context = {
        'trail': trail,
        'leaderboard': leaderboard_data,
        'user_progress': user_progress,
        'user_rank': user_rank,
    }
    
    return render(request, 'knowledge_trails/leaderboard.html', context)


@login_required
def certificate_view(request, certificate_id):
    """Visualização de certificado"""
    certificate = get_object_or_404(
        Certificate.objects.select_related('user', 'trail'),
        id=certificate_id
    )
    
    # Verificar se o usuário pode ver este certificado
    if certificate.user != request.user and not request.user.is_superuser:
        messages.error(request, 'Você não tem permissão para ver este certificado.')
        return redirect('knowledge_trails:dashboard')
    
    context = {
        'certificate': certificate,
        'cantos': ('tl', 'tr', 'bl', 'br'),
        'licoes_concluidas': LessonProgress.objects.filter(
            lesson__module__trail=certificate.trail, user=certificate.user, completed=True
        ).count(),
    }
    
    return render(request, 'knowledge_trails/certificate.html', context)


_MESES_PT = ('janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho',
             'agosto', 'setembro', 'outubro', 'novembro', 'dezembro')


def _data_por_extenso(dt):
    dt = timezone.localtime(dt) if timezone.is_aware(dt) else dt
    return f'{dt.day:02d} de {_MESES_PT[dt.month - 1]} de {dt.year}'


def _desenhar_certificado(p, certificate, width, height):
    """Desenha o certificado (A4 paisagem) no canvas — mesmo visual da tela."""
    import math
    from io import BytesIO
    from reportlab.lib.colors import HexColor
    from reportlab.lib.units import cm
    from reportlab.lib.utils import ImageReader, simpleSplit
    from reportlab.pdfbase.pdfmetrics import stringWidth

    navy, navy2 = HexColor('#1b2a4a'), HexColor('#2c3e66')
    gold, gold_claro = HexColor('#b08a3e'), HexColor('#d8b968')
    tinta, cinza = HexColor('#3d3d3d'), HexColor('#6b6b6b')
    cx = width / 2

    def centro(texto, y, fonte, tam, cor, espaco=0):
        p.setFillColor(cor)
        if not espaco:
            p.setFont(fonte, tam)
            p.drawCentredString(cx, y, texto)
            return
        p.saveState()  # o espaçamento entre letras não pode vazar para o resto
        t = p.beginText()
        t.setFont(fonte, tam)
        t.setCharSpace(espaco)
        w = stringWidth(texto, fonte, tam) + espaco * (len(texto) - 1)
        t.setTextOrigin(cx - w / 2, y)
        t.textOut(texto)
        p.drawText(t)
        p.restoreState()

    def ajustar(texto, fonte, tam, largura, minimo):
        while tam > minimo and stringWidth(texto, fonte, tam) > largura:
            tam -= 1
        return tam

    def losango(x, y, r, cor):
        p.setFillColor(cor)
        path = p.beginPath()
        path.moveTo(x, y + r); path.lineTo(x + r, y); path.lineTo(x, y - r); path.lineTo(x - r, y); path.close()
        p.drawPath(path, stroke=0, fill=1)

    # Papel
    p.setFillColor(HexColor('#fbf7ec'))
    p.rect(0, 0, width, height, stroke=0, fill=1)
    p.setStrokeColor(HexColor('#efe6cf'))
    p.setLineWidth(0.4)
    passo = 0.32 * cm
    for i in range(-int(height / passo), int(width / passo) + 1):
        x0 = i * passo
        p.line(x0, 0, x0 + height, height)

    # Molduras: navy grossa, dourada fina, filete
    m = 0.62 * cm
    p.setStrokeColor(navy); p.setLineWidth(5)
    p.rect(m, m, width - 2 * m, height - 2 * m, stroke=1, fill=0)
    m2 = m + 0.27 * cm
    p.setStrokeColor(gold); p.setLineWidth(1.4)
    p.rect(m2, m2, width - 2 * m2, height - 2 * m2, stroke=1, fill=0)
    m3 = m + 0.45 * cm
    p.setLineWidth(0.5)
    p.rect(m3, m3, width - 2 * m3, height - 2 * m3, stroke=1, fill=0)

    # Cantos ornamentais
    tam = 2.0 * cm
    off = m + 0.75 * cm
    for sx, sy, ox, oy in ((1, 1, off, off), (-1, 1, width - off, off),
                           (1, -1, off, height - off), (-1, -1, width - off, height - off)):
        p.saveState()
        p.translate(ox, oy)
        p.scale(sx, sy)
        p.setStrokeColor(gold)
        p.setLineWidth(1.6)
        p.line(0, 0, 0, tam); p.line(0, 0, tam, 0)
        p.setLineWidth(0.7)
        p.line(0.22 * cm, 0.22 * cm, 0.22 * cm, tam * 0.72); p.line(0.22 * cm, 0.22 * cm, tam * 0.72, 0.22 * cm)
        losango(0.42 * cm, 0.42 * cm, 0.13 * cm, gold)
        p.setFillColor(gold)
        p.circle(0, tam, 0.06 * cm, stroke=0, fill=1); p.circle(tam, 0, 0.06 * cm, stroke=0, fill=1)
        p.restoreState()

    # Marca d'água
    p.setStrokeColor(HexColor('#f3ecda')); p.setLineWidth(4)
    p.circle(cx, height * 0.47, 4.6 * cm, stroke=1, fill=0)

    # Topo: logo da trilha ou nome da rede
    topo = height - 2.55 * cm
    logo_ok = False
    if certificate.trail.certificate_logo:
        try:
            with certificate.trail.certificate_logo.open('rb') as f:
                logo = ImageReader(BytesIO(f.read()))
            lw, lh = logo.getSize()
            h = 1.35 * cm
            w = min(h * lw / lh, 5 * cm)
            h = w * lh / lw
            p.drawImage(logo, cx - w / 2, topo - h / 2, width=w, height=h, mask='auto')
            logo_ok = True
        except Exception:
            logo_ok = False
    if not logo_ok:
        centro('REDE CONFIANÇA', topo - 4, 'Times-Roman', 10.5, navy2, espaco=4)

    # Título
    centro('CERTIFICADO', height - 4.45 * cm, 'Times-Bold', 44, navy, espaco=9)
    sub_y = height - 5.35 * cm
    centro('DE CONCLUSÃO', sub_y, 'Times-Roman', 12.5, gold, espaco=5)
    sw = stringWidth('DE CONCLUSÃO', 'Times-Roman', 12.5) + 5 * 11
    p.setStrokeColor(gold); p.setLineWidth(0.8)
    p.line(cx - sw / 2 - 2.4 * cm, sub_y + 4, cx - sw / 2 - 0.35 * cm, sub_y + 4)
    p.line(cx + sw / 2 + 0.35 * cm, sub_y + 4, cx + sw / 2 + 2.4 * cm, sub_y + 4)

    # Texto
    centro('Certificamos que', height - 7.35 * cm, 'Times-Italic', 16, cinza)
    nome = certificate.user.get_full_name() or certificate.user.username
    largura_util = width - 7 * cm
    tn = ajustar(nome, 'Times-BoldItalic', 38, largura_util, 20)
    nome_y = height - 8.9 * cm
    centro(nome, nome_y, 'Times-BoldItalic', tn, navy)
    nw = min(stringWidth(nome, 'Times-BoldItalic', tn) + 1.6 * cm, largura_util)
    p.setStrokeColor(gold); p.setLineWidth(1)
    p.line(cx - nw / 2, nome_y - 0.38 * cm, cx + nw / 2, nome_y - 0.38 * cm)

    centro('concluiu com êxito a trilha de conhecimento', height - 10.35 * cm, 'Times-Roman', 16, tinta)
    titulo = certificate.trail.title
    # Título longo quebra em até duas linhas antes de diminuir a letra
    for tt in range(22, 13, -1):
        linhas = simpleSplit(titulo, 'Times-Bold', tt, largura_util)
        if len(linhas) <= 2:
            break
    linhas = linhas[:2]
    y = height - 11.45 * cm
    for linha in linhas:
        centro(linha, y, 'Times-Bold', tt, navy2)
        y -= tt * 1.15

    partes = [f'Carga horária {certificate.trail.estimated_hours}h',
              f'{certificate.trail_progress.total_points_earned} pontos conquistados']
    if certificate.trail.sector_id:
        partes.append(certificate.trail.sector.name)
    meta_y = y - 0.3 * cm
    fonte_meta, tm, gap = 'Times-Roman', 12.5, 0.9 * cm
    larguras = [stringWidth(t, fonte_meta, tm) for t in partes]
    total = sum(larguras) + gap * (len(partes) - 1)
    x = cx - total / 2
    p.setFont(fonte_meta, tm); p.setFillColor(cinza)
    for i, (t, w) in enumerate(zip(partes, larguras)):
        p.setFillColor(cinza)
        p.drawString(x, meta_y, t)
        x += w
        if i < len(partes) - 1:
            losango(x + gap / 2, meta_y + 3.6, 2.6, gold)
            x += gap

    # Rodapé: data | selo | assinatura
    base = 3.55 * cm
    col = 8.2 * cm
    for xc, alto, baixo in ((cx - col, _data_por_extenso(certificate.issued_at), 'DATA DE EMISSÃO'),
                            (cx + col, 'Rede Confiança',
                             (certificate.trail.sector.name.upper() if certificate.trail.sector_id
                              else 'TRILHAS DE CONHECIMENTO'))):
        p.setFillColor(navy); p.setFont('Times-Italic', 15)
        p.drawCentredString(xc, base + 0.35 * cm, alto)
        p.setStrokeColor(navy); p.setLineWidth(0.7)
        p.line(xc - 3.3 * cm, base, xc + 3.3 * cm, base)
        p.setFillColor(cinza); p.setFont('Times-Roman', 8.5)
        p.saveState()
        txt = p.beginText(); txt.setFont('Times-Roman', 8.5); txt.setCharSpace(2)
        bw = stringWidth(baixo, 'Times-Roman', 8.5) + 2 * (len(baixo) - 1)
        txt.setTextOrigin(xc - bw / 2, base - 0.48 * cm); txt.textOut(baixo); p.drawText(txt)
        p.restoreState()

    # Selo
    sy = base + 0.55 * cm
    r_ext, r_int = 1.62 * cm, 1.42 * cm
    path = p.beginPath()
    pontas = 24
    for i in range(pontas * 2):
        ang = math.pi / 2 + i * math.pi / pontas
        r = r_ext if i % 2 == 0 else r_int
        px, py = cx + r * math.cos(ang), sy + r * math.sin(ang)
        (path.moveTo if i == 0 else path.lineTo)(px, py)
    path.close()
    p.setFillColor(HexColor('#c9a250'))
    p.drawPath(path, stroke=0, fill=1)
    p.setFillColor(navy)
    p.circle(cx, sy, 1.2 * cm, stroke=0, fill=1)
    p.setStrokeColor(gold_claro); p.setLineWidth(0.9)
    p.circle(cx, sy, 1.09 * cm, stroke=1, fill=0)
    p.setDash(1, 2); p.setLineWidth(0.4)
    p.circle(cx, sy, 0.99 * cm, stroke=1, fill=0)
    p.setDash()
    try:
        from django.contrib.staticfiles import finders
        caminho = finders.find('images/logo-t.png')
        if caminho:
            lado = 1.35 * cm
            p.drawImage(ImageReader(caminho), cx - lado / 2, sy - lado / 2, width=lado, height=lado, mask='auto')
    except Exception:
        pass

    # Código
    rotulo = 'Código de verificação  '
    codigo = certificate.certificate_code or ''
    w1 = stringWidth(rotulo, 'Times-Roman', 9)
    w2 = stringWidth(codigo, 'Courier-Bold', 9.5)
    x = cx - (w1 + w2) / 2
    cy_ = 1.62 * cm
    p.setFillColor(cinza); p.setFont('Times-Roman', 9); p.drawString(x, cy_, rotulo)
    p.setFillColor(navy); p.setFont('Courier-Bold', 9.5); p.drawString(x + w1, cy_, codigo)


@login_required
def download_certificate_pdf(request, certificate_id):
    """Download do certificado em PDF"""
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.pdfgen import canvas
    from io import BytesIO
    
    certificate = get_object_or_404(
        Certificate.objects.select_related('user', 'trail'),
        id=certificate_id
    )
    
    # Verificar permissão
    if certificate.user != request.user and not request.user.is_superuser:
        messages.error(request, 'Você não tem permissão para baixar este certificado.')
        return redirect('knowledge_trails:dashboard')
    
    # Criar PDF
    buffer = BytesIO()
    p = canvas.Canvas(buffer, pagesize=landscape(A4))
    width, height = landscape(A4)
    
    _desenhar_certificado(p, certificate, width, height)
    p.setTitle(f'Certificado - {certificate.trail.title}')
    
    p.showPage()
    p.save()
    
    buffer.seek(0)
    response = HttpResponse(buffer.read(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="certificado_{certificate.certificate_code}.pdf"'
    
    return response


# ============= VIEWS DE GERENCIAMENTO (SUPERVISORES) =============

@login_required
def manage_trails(request):
    """A aba "Gerenciar trilhas": todas as que a pessoa cuida, inclusive as inativas.

    A tela da trilha continua sendo manage_trail. Aqui é só a lista que levava
    até ela — o painel mostra apenas as ativas, e a inativa só era achada no Admin.
    """
    user = request.user
    if not pode_gerir_trilhas(user):
        messages.error(request, 'Você não tem permissão para gerenciar trilhas.')
        return redirect('knowledge_trails:dashboard')

    trilhas = KnowledgeTrail.objects.select_related('sector').order_by('-is_active', 'title')
    if not (user.is_superuser or user.hierarchy in ('SUPERADMIN', 'ADMIN')):
        # Mesma conta de _can_manage_trail: setores adicionais + setor principal.
        setores = list(user.sectors.all())
        if user.sector:
            setores.append(user.sector)
        trilhas = trilhas.filter(sector__in=setores)

    stats = {
        'total': trilhas.count(),
        'active': trilhas.filter(is_active=True).count(),
        'inactive': trilhas.filter(is_active=False).count(),
    }

    status_filter = request.GET.get('status', 'all')
    if status_filter == 'active':
        trilhas = trilhas.filter(is_active=True)
    elif status_filter == 'inactive':
        trilhas = trilhas.filter(is_active=False)

    search = request.GET.get('search', '').strip()
    if search:
        trilhas = trilhas.filter(title__icontains=search)

    trilhas = trilhas.annotate(
        # "not_started" fica de fora: a linha nasce só de abrir a trilha.
        pessoas=Count('user_progresses', filter=Q(user_progresses__status__in=['in_progress', 'completed']), distinct=True),
        concluiram=Count('user_progresses', filter=Q(user_progresses__status='completed'), distinct=True),
    )
    return render(request, 'knowledge_trails/manage_trails.html', {
        'page_obj': Paginator(trilhas, 20).get_page(request.GET.get('page')),
        'stats': stats,
        'status_filter': status_filter,
        'search': search,
    })


@login_required
def manage_trail(request, trail_id):
    """Área de gerenciamento de trilha para supervisores"""
    trail = get_object_or_404(KnowledgeTrail, id=trail_id)
    user = request.user
    
    # Verificar permissão
    can_manage = False
    if hasattr(user, 'hierarchy'):
        if user.hierarchy in ['SUPERADMIN', 'ADMIN'] or user.is_superuser:
            # SUPERADMIN e ADMIN podem gerenciar todas as trilhas
            can_manage = True
        elif user.hierarchy == 'SUPERVISOR':
            # SUPERVISOR pode gerenciar trilhas do seu setor
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            can_manage = trail.sector in user_sectors
    
    if not can_manage:
        messages.error(request, 'Você não tem permissão para gerenciar esta trilha.')
        return redirect('knowledge_trails:dashboard')
    
    # Estatísticas
    total_users = TrailProgress.objects.filter(trail=trail).count()
    completed_users = TrailProgress.objects.filter(trail=trail, status='completed').count()
    in_progress_users = TrailProgress.objects.filter(trail=trail, status='in_progress').count()
    
    # Usuários que concluíram
    completed_list = TrailProgress.objects.filter(
        trail=trail,
        status='completed'
    ).select_related('user').order_by('-completed_at')[:20]
    
    # Ranking
    leaderboard = TrailProgress.objects.filter(
        trail=trail
    ).select_related('user').order_by('-total_points_earned')[:10]
    
    context = {
        'trail': trail,
        'total_users': total_users,
        'completed_users': completed_users,
        'in_progress_users': in_progress_users,
        'completion_rate': round((completed_users / total_users * 100)) if total_users > 0 else 0,
        'completed_list': completed_list,
        'leaderboard': leaderboard,
    }
    
    return render(request, 'knowledge_trails/manage_trail.html', context)


@login_required
def edit_trail_map(request, trail_id):
    """Editor do minimapa da trilha"""
    trail = get_object_or_404(KnowledgeTrail, id=trail_id)
    user = request.user
    
    # Verificar permissão
    can_manage = False
    if hasattr(user, 'hierarchy'):
        if user.hierarchy in ['SUPERADMIN', 'ADMIN'] or user.is_superuser:
            # SUPERADMIN e ADMIN podem gerenciar todas as trilhas
            can_manage = True
        elif user.hierarchy == 'SUPERVISOR':
            # SUPERVISOR pode gerenciar trilhas do seu setor
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            can_manage = trail.sector in user_sectors
    
    if not can_manage:
        messages.error(request, 'Você não tem permissão para editar esta trilha.')
        return redirect('knowledge_trails:dashboard')
    
    if request.method == 'POST':
        # Atualizar posições dos módulos
        modules_data = json.loads(request.POST.get('modules_data', '[]'))
        
        for module_data in modules_data:
            module = TrailModule.objects.filter(id=module_data['id'], trail=trail).first()
            if module:
                module.map_x = module_data['x']
                module.map_y = module_data['y']
                module.save()
        
        messages.success(request, '✅ Minimapa atualizado com sucesso!')
        return redirect('knowledge_trails:manage_trail', trail_id=trail.id)
    
    modules = trail.modules.filter(is_active=True).prefetch_related('lessons')
    
    context = {
        'trail': trail,
        'modules': modules,
    }
    
    return render(request, 'knowledge_trails/edit_trail_map.html', context)


# ============= VIEWS DE CRUD DE TRILHAS =============

@login_required
def create_trail(request):
    """Criar nova trilha"""
    user = request.user
    
    # Verificar permissão
    can_create = False
    user_sectors = []
    if hasattr(user, 'hierarchy'):
        if user.hierarchy in ['SUPERADMIN', 'ADMIN'] or user.is_superuser:
            can_create = True
            user_sectors = Sector.objects.all()
        elif user.hierarchy == 'SUPERVISOR':
            can_create = True
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
    
    if not can_create:
        messages.error(request, 'Você não tem permissão para criar trilhas.')
        return redirect('knowledge_trails:dashboard')
    
    if request.method == 'POST':
        title = request.POST.get('title')
        description = request.POST.get('description')
        sector_id = request.POST.get('sector')
        icon_emoji = request.POST.get('icon_emoji', '📚')
        icon_image = request.FILES.get('icon_image')
        color = request.POST.get('color', '#6366f1')
        difficulty = request.POST.get('difficulty', 'beginner')
        estimated_hours = request.POST.get('estimated_hours', 1)
        enable_certificate = request.POST.get('enable_certificate') == 'on'
        mandatory_user_ids = request.POST.getlist('mandatory_users')
        mandatory_start_date = request.POST.get('mandatory_start_date') or None
        mandatory_end_date = request.POST.get('mandatory_end_date') or None
        # Travar o portal é só de gestor: supervisor cria trilha obrigatória,
        # mas não tranca ninguém. A conferência é aqui, não só na tela.
        from .bloqueio import pode_travar_portal
        blocks_portal = (request.POST.get('blocks_portal') == 'on'
                         and pode_travar_portal(request.user))
        require_signature = request.POST.get('require_signature') == 'on'

        # Validar campos obrigatórios
        if not title or not sector_id:
            messages.error(request, 'Título e Setor são obrigatórios.')
        else:
            sector = get_object_or_404(Sector, id=sector_id)

            # Verificar se supervisor pode criar trilha neste setor
            if user.hierarchy == 'SUPERVISOR':
                if sector not in user_sectors:
                    messages.error(request, 'Você não tem permissão para criar trilhas neste setor.')
                    return redirect('knowledge_trails:create_trail')

            trail = KnowledgeTrail.objects.create(
                title=title,
                description=description,
                sector=sector,
                icon_emoji=icon_emoji,
                icon=icon_image,
                color=color,
                difficulty=difficulty,
                estimated_hours=estimated_hours,
                enable_certificate=enable_certificate,
                mandatory_start_date=mandatory_start_date,
                mandatory_end_date=mandatory_end_date,
                blocks_portal=blocks_portal,
                require_signature=require_signature,
                created_by=user
            )
            if mandatory_user_ids:
                trail.mandatory_users.set(mandatory_user_ids)

            messages.success(request, f'✅ Trilha "{trail.title}" criada com sucesso!')
            return redirect('knowledge_trails:edit_trail', trail_id=trail.id)

    context = {
        'sectors': user_sectors,
        'difficulty_choices': KnowledgeTrail.DIFFICULTY_CHOICES,
        'available_users': User.objects.filter(is_active=True).order_by('first_name', 'last_name'),
    }

    # Só gestor vê a opção de travar o portal (e a view confere de novo).
    from .bloqueio import pode_travar_portal
    context['pode_travar_portal'] = pode_travar_portal(request.user)

    return render(request, 'knowledge_trails/create_trail.html', context)


@login_required
def edit_trail(request, trail_id):
    """Editar trilha existente"""
    trail = get_object_or_404(KnowledgeTrail, id=trail_id)
    user = request.user
    
    # Verificar permissão
    can_manage = False
    user_sectors = []
    if hasattr(user, 'hierarchy'):
        if user.hierarchy in ['SUPERADMIN', 'ADMIN'] or user.is_superuser:
            can_manage = True
            user_sectors = Sector.objects.all()
        elif user.hierarchy == 'SUPERVISOR':
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            can_manage = trail.sector in user_sectors
    
    if not can_manage:
        messages.error(request, 'Você não tem permissão para editar esta trilha.')
        return redirect('knowledge_trails:dashboard')
    
    if request.method == 'POST':
        trail.title = request.POST.get('title', trail.title)
        trail.description = request.POST.get('description', trail.description)
        sector_id = request.POST.get('sector')
        
        if sector_id:
            sector = get_object_or_404(Sector, id=sector_id)
            # Verificar permissão para este setor
            if user.hierarchy == 'SUPERVISOR' and sector not in user_sectors:
                messages.error(request, 'Você não tem permissão para mover trilhas para este setor.')
            else:
                trail.sector = sector
        
        trail.icon_emoji = request.POST.get('icon_emoji', trail.icon_emoji)
        icon_image = request.FILES.get('icon_image')
        if icon_image:
            trail.icon = icon_image
        if request.POST.get('remove_icon_image') == 'on':
            trail.icon = None
        trail.color = request.POST.get('color', trail.color)
        trail.difficulty = request.POST.get('difficulty', trail.difficulty)
        trail.estimated_hours = request.POST.get('estimated_hours', trail.estimated_hours)
        trail.enable_certificate = request.POST.get('enable_certificate') == 'on'
        trail.is_active = request.POST.get('is_active') == 'on'
        from .bloqueio import pode_travar_portal
        if pode_travar_portal(request.user):
            trail.blocks_portal = request.POST.get('blocks_portal') == 'on'
        trail.require_signature = request.POST.get('require_signature') == 'on'
        trail.mandatory_start_date = request.POST.get('mandatory_start_date') or None
        trail.mandatory_end_date = request.POST.get('mandatory_end_date') or None

        trail.save()

        trail.mandatory_users.set(request.POST.getlist('mandatory_users'))

        messages.success(request, f'✅ Trilha "{trail.title}" atualizada com sucesso!')
        return redirect('knowledge_trails:manage_trail', trail_id=trail.id)

    context = {
        'trail': trail,
        'sectors': user_sectors,
        'difficulty_choices': KnowledgeTrail.DIFFICULTY_CHOICES,
        'modules': trail.modules.filter(is_active=True).prefetch_related('lessons'),
        'available_users': User.objects.filter(is_active=True).order_by('first_name', 'last_name'),
        'selected_user_ids': list(trail.mandatory_users.values_list('id', flat=True)),
    }

    # Só gestor vê a opção de travar o portal (e a view confere de novo).
    from .bloqueio import pode_travar_portal
    context['pode_travar_portal'] = pode_travar_portal(request.user)

    return render(request, 'knowledge_trails/edit_trail.html', context)


@login_required
@require_POST
def delete_trail(request, trail_id):
    """Excluir trilha"""
    trail = get_object_or_404(KnowledgeTrail, id=trail_id)
    user = request.user
    
    # Verificar permissão
    can_delete = False
    if hasattr(user, 'hierarchy'):
        if user.hierarchy in ['SUPERADMIN', 'ADMIN'] or user.is_superuser:
            can_delete = True
        elif user.hierarchy == 'SUPERVISOR':
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            can_delete = trail.sector in user_sectors
    
    if not can_delete:
        messages.error(request, 'Você não tem permissão para excluir esta trilha.')
        return redirect('knowledge_trails:dashboard')
    
    # Verificar se há usuários com progresso
    has_progress = TrailProgress.objects.filter(trail=trail).exists()
    
    if has_progress:
        # Apenas desativar se houver progresso
        trail.is_active = False
        trail.save()
        messages.warning(request, f'⚠️ Trilha "{trail.title}" foi desativada pois há usuários com progresso.')
    else:
        # Pode excluir permanentemente
        trail_title = trail.title
        trail.delete()
        messages.success(request, f'✅ Trilha "{trail_title}" foi excluída permanentemente.')
    
    return redirect('knowledge_trails:dashboard')


@login_required
def create_module(request, trail_id):
    """Criar novo módulo em uma trilha"""
    trail = get_object_or_404(KnowledgeTrail, id=trail_id)
    user = request.user
    
    # Verificar permissão
    can_manage = False
    if hasattr(user, 'hierarchy'):
        if user.hierarchy in ['SUPERADMIN', 'ADMIN'] or user.is_superuser:
            can_manage = True
        elif user.hierarchy == 'SUPERVISOR':
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            can_manage = trail.sector in user_sectors
    
    if not can_manage:
        messages.error(request, 'Você não tem permissão para adicionar módulos nesta trilha.')
        return redirect('knowledge_trails:dashboard')
    
    if request.method == 'POST':
        title = request.POST.get('title')
        description = request.POST.get('description', '')
        icon_emoji = request.POST.get('icon_emoji', '📖')
        logo_image = request.FILES.get('logo_image')
        order = request.POST.get('order', 0)
        
        if not title:
            messages.error(request, 'Título é obrigatório.')
        else:
            # Posição padrão no minimapa (centro)
            module = TrailModule.objects.create(
                trail=trail,
                title=title,
                description=description,
                icon_emoji=icon_emoji,
                logo_image=logo_image,
                order=order,
                map_x=50,
                map_y=50
            )
            
            messages.success(request, f'✅ Módulo "{module.title}" criado com sucesso!')
            return redirect('knowledge_trails:edit_trail', trail_id=trail.id)
    
    context = {
        'trail': trail,
    }
    
    return render(request, 'knowledge_trails/create_module.html', context)


@login_required
def edit_module(request, module_id):
    """Editar módulo existente"""
    module = get_object_or_404(TrailModule.objects.select_related('trail'), id=module_id)
    trail = module.trail
    user = request.user

    can_manage = False
    if hasattr(user, 'hierarchy'):
        if user.hierarchy in ['SUPERADMIN', 'ADMIN'] or user.is_superuser:
            can_manage = True
        elif user.hierarchy == 'SUPERVISOR':
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            can_manage = trail.sector in user_sectors

    if not can_manage:
        messages.error(request, 'Você não tem permissão para editar este módulo.')
        return redirect('knowledge_trails:dashboard')

    if request.method == 'POST':
        module.title = request.POST.get('title', module.title)
        module.description = request.POST.get('description', module.description)
        module.icon_emoji = request.POST.get('icon_emoji', module.icon_emoji)
        module.order = request.POST.get('order', module.order)
        module.is_active = request.POST.get('is_active') == 'on'

        logo_image = request.FILES.get('logo_image')
        if logo_image:
            module.logo_image = logo_image
        if request.POST.get('remove_logo_image') == 'on':
            module.logo_image = None

        module.save()
        messages.success(request, f'✅ Módulo "{module.title}" atualizado com sucesso!')
        return redirect('knowledge_trails:edit_trail', trail_id=trail.id)

    context = {
        'module': module,
        'trail': trail,
    }
    return render(request, 'knowledge_trails/edit_module.html', context)


@login_required
@require_POST
def delete_module(request, module_id):
    """Excluir módulo"""
    module = get_object_or_404(TrailModule, id=module_id)
    trail = module.trail
    user = request.user
    
    # Verificar permissão
    can_manage = False
    if hasattr(user, 'hierarchy'):
        if user.hierarchy in ['SUPERADMIN', 'ADMIN'] or user.is_superuser:
            can_manage = True
        elif user.hierarchy == 'SUPERVISOR':
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            can_manage = trail.sector in user_sectors
    
    if not can_manage:
        messages.error(request, 'Você não tem permissão para excluir este módulo.')
        return redirect('knowledge_trails:dashboard')
    
    module_title = module.title
    module.delete()
    messages.success(request, f'✅ Módulo "{module_title}" excluído com sucesso!')
    
    return redirect('knowledge_trails:edit_trail', trail_id=trail.id)


# ============= VIEWS DE CRUD DE LIÇÕES =============

@login_required
def create_lesson(request, module_id):
    """Criar nova lição em um módulo"""
    from .forms import LessonForm
    
    module = get_object_or_404(TrailModule.objects.select_related('trail'), id=module_id)
    trail = module.trail
    user = request.user
    
    # Verificar permissão
    can_manage = False
    if hasattr(user, 'hierarchy'):
        if user.hierarchy in ['SUPERADMIN', 'ADMIN'] or user.is_superuser:
            can_manage = True
        elif user.hierarchy == 'SUPERVISOR':
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            can_manage = trail.sector in user_sectors
    
    if not can_manage:
        messages.error(request, 'Você não tem permissão para adicionar lições neste módulo.')
        return redirect('knowledge_trails:dashboard')
    
    if request.method == 'POST':
        form = LessonForm(request.POST, request.FILES)
        if form.is_valid():
            lesson = form.save(commit=False)
            lesson.module = module
            lesson.save()
            
            # Salvar imagens de slide se for tipo slides_images
            if lesson.lesson_type == 'slides_images':
                from .models import SlideImage
                images = request.FILES.getlist('slide_images')
                for i, image in enumerate(images):
                    SlideImage.objects.create(
                        lesson=lesson,
                        image=image,
                        order=i
                    )
            
            # Salvar PDF como documento se for tipo slides_pdf ou document
            if lesson.lesson_type in ['slides_pdf', 'document']:
                file_field_name = 'slides_pdf_file' if lesson.lesson_type == 'slides_pdf' else 'document_file'
                doc_file = request.FILES.get(file_field_name)
                if doc_file:
                    lesson.document_file = doc_file
                    lesson.save()
            
            messages.success(request, f'✅ Lição "{lesson.title}" criada com sucesso!')
            
            # Se for quiz, redirecionar para adicionar questões
            if lesson.lesson_type == 'quiz':
                return redirect('knowledge_trails:edit_lesson_quiz', lesson_id=lesson.id)
            
            return redirect('knowledge_trails:edit_trail', trail_id=trail.id)
    else:
        form = LessonForm()
    
    context = {
        'form': form,
        'module': module,
        'trail': trail,
    }
    
    return render(request, 'knowledge_trails/create_lesson.html', context)


@login_required
def edit_lesson(request, lesson_id):
    """Editar lição existente"""
    from .forms import LessonForm
    
    lesson = get_object_or_404(Lesson.objects.select_related('module__trail'), id=lesson_id)
    module = lesson.module
    trail = module.trail
    user = request.user
    
    # Verificar permissão
    can_manage = False
    if hasattr(user, 'hierarchy'):
        if user.hierarchy in ['SUPERADMIN', 'ADMIN'] or user.is_superuser:
            can_manage = True
        elif user.hierarchy == 'SUPERVISOR':
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            can_manage = trail.sector in user_sectors
    
    if not can_manage:
        messages.error(request, 'Você não tem permissão para editar esta lição.')
        return redirect('knowledge_trails:dashboard')
    
    if request.method == 'POST':
        form = LessonForm(request.POST, request.FILES, instance=lesson)
        if form.is_valid():
            lesson = form.save()
            
            # Atualizar imagens de slide se for tipo slides_images
            if lesson.lesson_type == 'slides_images':
                from .models import SlideImage
                images = request.FILES.getlist('slide_images')
                if images:
                    # Remover imagens anteriores e adicionar novas
                    lesson.slide_images.all().delete()
                    for i, image in enumerate(images):
                        SlideImage.objects.create(
                            lesson=lesson,
                            image=image,
                            order=i
                        )
            
            # Atualizar PDF/Documento se for tipo slides_pdf ou document
            if lesson.lesson_type in ['slides_pdf', 'document']:
                file_field_name = 'slides_pdf_file' if lesson.lesson_type == 'slides_pdf' else 'document_file'
                doc_file = request.FILES.get(file_field_name)
                if doc_file:
                    lesson.document_file = doc_file
                    lesson.save()
            
            messages.success(request, f'✅ Lição "{lesson.title}" atualizada com sucesso!')
            return redirect('knowledge_trails:edit_trail', trail_id=trail.id)
    else:
        form = LessonForm(instance=lesson)
    
    context = {
        'form': form,
        'lesson': lesson,
        'module': module,
        'trail': trail,
    }
    
    return render(request, 'knowledge_trails/edit_lesson.html', context)


@login_required
def edit_lesson_quiz(request, lesson_id):
    """Editar questões do quiz de uma lição"""
    from .forms import QuizQuestionForm, QuizOptionForm
    
    lesson = get_object_or_404(
        Lesson.objects.select_related('module__trail').prefetch_related('quiz_questions__options'),
        id=lesson_id
    )
    module = lesson.module
    trail = module.trail
    user = request.user
    
    # Verificar permissão
    can_manage = False
    if hasattr(user, 'hierarchy'):
        if user.hierarchy in ['SUPERADMIN', 'ADMIN'] or user.is_superuser:
            can_manage = True
        elif user.hierarchy == 'SUPERVISOR':
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            can_manage = trail.sector in user_sectors
    
    if not can_manage:
        messages.error(request, 'Você não tem permissão para editar este quiz.')
        return redirect('knowledge_trails:dashboard')
    
    if lesson.lesson_type != 'quiz':
        messages.error(request, 'Esta lição não é um quiz.')
        return redirect('knowledge_trails:edit_lesson', lesson_id=lesson.id)
    
    # Buscar questões existentes
    questions = lesson.quiz_questions.all().prefetch_related('options')
    
    context = {
        'lesson': lesson,
        'module': module,
        'trail': trail,
        'questions': questions,
    }
    
    return render(request, 'knowledge_trails/edit_lesson_quiz.html', context)


@login_required
def create_quiz_question(request, lesson_id):
    """Criar nova questão de quiz"""
    from .forms import QuizQuestionForm
    
    lesson = get_object_or_404(Lesson.objects.select_related('module__trail'), id=lesson_id)
    module = lesson.module
    trail = module.trail
    user = request.user
    
    # Verificar permissão
    can_manage = False
    if hasattr(user, 'hierarchy'):
        if user.hierarchy in ['SUPERADMIN', 'ADMIN'] or user.is_superuser:
            can_manage = True
        elif user.hierarchy == 'SUPERVISOR':
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            can_manage = trail.sector in user_sectors
    
    if not can_manage:
        messages.error(request, 'Você não tem permissão para adicionar questões neste quiz.')
        return redirect('knowledge_trails:dashboard')
    
    if request.method == 'POST':
        form = QuizQuestionForm(request.POST)
        if form.is_valid():
            question = form.save(commit=False)
            question.lesson = lesson
            question.save()
            
            messages.success(request, '✅ Questão criada com sucesso!')
            return redirect('knowledge_trails:edit_quiz_question', question_id=question.id)
    else:
        form = QuizQuestionForm()
    
    context = {
        'form': form,
        'lesson': lesson,
        'module': module,
        'trail': trail,
    }
    
    return render(request, 'knowledge_trails/create_quiz_question.html', context)


@login_required
def edit_quiz_question(request, question_id):
    """Editar questão de quiz e suas alternativas"""
    from .forms import QuizQuestionForm, QuizOptionForm
    
    question = get_object_or_404(
        QuizQuestion.objects.select_related('lesson__module__trail').prefetch_related('options'),
        id=question_id
    )
    lesson = question.lesson
    module = lesson.module
    trail = module.trail
    user = request.user
    
    # Verificar permissão
    can_manage = False
    if hasattr(user, 'hierarchy'):
        if user.hierarchy in ['SUPERADMIN', 'ADMIN'] or user.is_superuser:
            can_manage = True
        elif user.hierarchy == 'SUPERVISOR':
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            can_manage = trail.sector in user_sectors
    
    if not can_manage:
        messages.error(request, 'Você não tem permissão para editar esta questão.')
        return redirect('knowledge_trails:dashboard')
    
    if request.method == 'POST':
        action = request.POST.get('action')
        
        if action == 'update_question':
            form = QuizQuestionForm(request.POST, instance=question)
            if form.is_valid():
                form.save()
                messages.success(request, '✅ Questão atualizada com sucesso!')
        
        elif action == 'add_option':
            option_text = request.POST.get('option_text')
            is_correct = request.POST.get('is_correct') == 'on'
            
            if option_text:
                QuizOption.objects.create(
                    question=question,
                    option_text=option_text,
                    is_correct=is_correct
                )
                messages.success(request, '✅ Alternativa adicionada com sucesso!')
        
        elif action == 'delete_option':
            option_id = request.POST.get('option_id')
            option = QuizOption.objects.filter(id=option_id, question=question).first()
            if option:
                option.delete()
                messages.success(request, '✅ Alternativa excluída!')
        
        return redirect('knowledge_trails:edit_quiz_question', question_id=question.id)
    
    form = QuizQuestionForm(instance=question)
    options = question.options.all()
    
    # Verificar se existe pelo menos uma alternativa correta
    has_no_correct = options.exists() and not options.filter(is_correct=True).exists()
    
    context = {
        'form': form,
        'question': question,
        'options': options,
        'lesson': lesson,
        'module': module,
        'trail': trail,
        'has_no_correct': has_no_correct,
    }
    
    return render(request, 'knowledge_trails/edit_quiz_question.html', context)


@login_required
@require_POST
def delete_lesson(request, lesson_id):
    """Excluir lição"""
    lesson = get_object_or_404(Lesson.objects.select_related('module__trail'), id=lesson_id)
    module = lesson.module
    trail = module.trail
    user = request.user
    
    # Verificar permissão
    can_manage = False
    if hasattr(user, 'hierarchy'):
        if user.hierarchy in ['SUPERADMIN', 'ADMIN'] or user.is_superuser:
            can_manage = True
        elif user.hierarchy == 'SUPERVISOR':
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            can_manage = trail.sector in user_sectors
    
    if not can_manage:
        messages.error(request, 'Você não tem permissão para excluir esta lição.')
        return redirect('knowledge_trails:dashboard')
    
    lesson_title = lesson.title
    lesson.delete()
    messages.success(request, f'✅ Lição "{lesson_title}" excluída com sucesso!')
    
    return redirect('knowledge_trails:edit_trail', trail_id=trail.id)


@login_required
@require_POST
def delete_quiz_question(request, question_id):
    """Excluir questão de quiz"""
    question = get_object_or_404(QuizQuestion.objects.select_related('lesson__module__trail'), id=question_id)
    lesson = question.lesson
    trail = lesson.module.trail
    user = request.user
    
    # Verificar permissão
    can_manage = False
    if hasattr(user, 'hierarchy'):
        if user.hierarchy in ['SUPERADMIN', 'ADMIN'] or user.is_superuser:
            can_manage = True
        elif user.hierarchy == 'SUPERVISOR':
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            can_manage = trail.sector in user_sectors
    
    if not can_manage:
        messages.error(request, 'Você não tem permissão para excluir esta questão.')
        return redirect('knowledge_trails:dashboard')
    
    question.delete()
    messages.success(request, '✅ Questão excluída com sucesso!')
    
    return redirect('knowledge_trails:edit_lesson_quiz', lesson_id=lesson.id)


@login_required
def quiz_answers_view(request, lesson_id):
    """Visualizar respostas de um quiz por todos os usuários"""
    lesson = get_object_or_404(
        Lesson.objects.select_related('module__trail'),
        id=lesson_id,
        lesson_type='quiz'
    )
    trail = lesson.module.trail
    user = request.user

    if not _can_manage_trail(user, trail):
        messages.error(request, 'Você não tem permissão para ver as respostas deste quiz.')
        return redirect('knowledge_trails:dashboard')

    questions = lesson.quiz_questions.all().prefetch_related('options')
    total_questions = questions.count()

    # Buscar todos os usuários que responderam o quiz
    user_progresses = LessonProgress.objects.filter(
        lesson=lesson,
        quiz_attempts__gt=0
    ).select_related('user').order_by('-quiz_score', 'completed_at')

    users_data = []
    total_correct = 0
    total_answered = 0
    pending_total = 0
    for progress in user_progresses:
        user_answers = list(QuizAnswer.objects.filter(
            user=progress.user,
            question__lesson=lesson,
            attempt_number=progress.quiz_attempts  # Última tentativa
        ).select_related('question', 'selected_option'))

        answered = len(user_answers)
        correct = sum(1 for a in user_answers if a.is_correct)
        wrong = sum(
            1 for a in user_answers
            if not a.is_correct and a.grading_status != 'pending'
        )
        pending = sum(1 for a in user_answers if a.grading_status == 'pending')
        last_answer = max((a.answered_at for a in user_answers), default=None)

        total_correct += correct
        total_answered += answered
        pending_total += pending

        users_data.append({
            'user': progress.user,
            'progress': progress,
            'correct': correct,
            'wrong': wrong,
            'pending': pending,
            'answered': answered,
            'percentage': progress.quiz_score or 0,
            'attempt': progress.quiz_attempts,
            'last_answer': last_answer,
        })

    context = {
        'lesson': lesson,
        'trail': trail,
        'questions': questions,
        'users_data': users_data,
        'total_users': len(users_data),
        'total_questions': total_questions,
        'total_correct': total_correct,
        'total_answered': total_answered,
        'pending_total': pending_total,
    }

    return render(request, 'knowledge_trails/quiz_answers.html', context)


@login_required
def user_quiz_detail(request, lesson_id, user_id):
    """Ver detalhes das respostas de um usuário e avaliar questões discursivas"""
    lesson = get_object_or_404(
        Lesson.objects.select_related('module__trail'),
        id=lesson_id,
        lesson_type='quiz'
    )
    trail = lesson.module.trail
    current_user = request.user
    target_user = get_object_or_404(User, id=user_id)

    can_manage = _can_manage_trail(current_user, trail)
    can_view = can_manage or (current_user == target_user)

    if not can_view:
        messages.error(request, 'Você não tem permissão para ver estas respostas.')
        return redirect('knowledge_trails:dashboard')

    # Progresso do usuário
    lesson_progress = LessonProgress.objects.filter(
        lesson=lesson,
        user=target_user
    ).first()

    if not lesson_progress:
        messages.error(request, 'Este usuário ainda não respondeu o quiz.')
        return redirect('knowledge_trails:quiz_answers', lesson_id=lesson.id)

    # Tentativa selecionada (última por padrão)
    selected_attempt = request.GET.get('attempt', lesson_progress.quiz_attempts)
    try:
        selected_attempt = int(selected_attempt)
    except (TypeError, ValueError):
        selected_attempt = lesson_progress.quiz_attempts

    # Avaliação de respostas discursivas (apenas gestores)
    if request.method == 'POST':
        if not can_manage:
            messages.error(request, 'Você não tem permissão para avaliar respostas.')
            return redirect('knowledge_trails:user_quiz_detail', lesson_id=lesson.id, user_id=target_user.id)

        graded_any = False
        discursive_answers = QuizAnswer.objects.filter(
            user=target_user,
            question__lesson=lesson,
            attempt_number=selected_attempt,
            question__question_type='discursive',
        ).select_related('question')

        for answer in discursive_answers:
            raw_points = request.POST.get(f'grade_{answer.id}')
            if raw_points is None or raw_points == '':
                continue
            try:
                points = int(raw_points)
            except (TypeError, ValueError):
                continue
            max_points = answer.question.points
            points = max(0, min(points, max_points))
            answer.awarded_points = points
            answer.is_correct = points > 0
            answer.grader_feedback = (request.POST.get(f'feedback_{answer.id}') or '').strip()
            answer.grading_status = 'graded'
            answer.graded_by = current_user
            answer.graded_at = timezone.now()
            answer.save(update_fields=[
                'awarded_points', 'is_correct', 'grader_feedback',
                'grading_status', 'graded_by', 'graded_at'
            ])
            graded_any = True

        # Recalcular a pontuação da tentativa avaliada
        new_score = _compute_quiz_score(lesson, target_user, selected_attempt)
        if selected_attempt == lesson_progress.quiz_attempts:
            lesson_progress.quiz_score = new_score
            lesson_progress.save(update_fields=['quiz_score'])

        if graded_any:
            messages.success(request, f'✅ Avaliação salva! Nova pontuação da tentativa: {new_score}%.')
        else:
            messages.info(request, 'Nenhuma avaliação foi alterada.')
        return redirect(
            f"{reverse('knowledge_trails:user_quiz_detail', args=[lesson.id, target_user.id])}?attempt={selected_attempt}"
        )

    # Buscar todas as tentativas
    attempts = list(QuizAnswer.objects.filter(
        user=target_user,
        question__lesson=lesson
    ).values_list('attempt_number', flat=True).distinct().order_by('-attempt_number'))

    # Respostas da tentativa selecionada, na ordem das questões
    answers = list(QuizAnswer.objects.filter(
        user=target_user,
        question__lesson=lesson,
        attempt_number=selected_attempt
    ).select_related('question', 'selected_option').prefetch_related('question__options'))
    answers.sort(key=lambda a: (a.question.order, a.question_id))

    # Estatísticas da tentativa (pontos concedidos / pontos possíveis)
    correct_count = sum(1 for a in answers if a.is_correct)
    wrong_count = sum(1 for a in answers if not a.is_correct and a.grading_status != 'pending')
    pending_count = sum(1 for a in answers if a.grading_status == 'pending')
    percentage = _compute_quiz_score(lesson, target_user, selected_attempt)

    context = {
        'lesson': lesson,
        'trail': trail,
        'target_user': target_user,
        'lesson_progress': lesson_progress,
        'answers': answers,
        'attempts': attempts,
        'current_attempt': selected_attempt,
        'selected_attempt': selected_attempt,
        'correct_count': correct_count,
        'wrong_count': wrong_count,
        'pending_count': pending_count,
        'percentage': percentage,
        'can_manage': can_manage,
    }

    return render(request, 'knowledge_trails/user_quiz_detail.html', context)


@login_required
def trail_blocked(request, trail_id):
    """A tela que a pessoa vê enquanto a trilha obrigatória não foi concluída.

    É a saída do bloqueio, não um muro: mostra o que falta e o botão que leva
    direto para a trilha.
    """
    trilha = get_object_or_404(KnowledgeTrail, id=trail_id)
    progresso = TrailProgress.objects.filter(user=request.user, trail=trilha).first()
    assinou = trilha.signatures.filter(user=request.user).exists()
    return render(request, 'knowledge_trails/blocked.html', {
        'trail': trilha,
        'progress': progresso,
        'assinou': assinou,
        'concluiu': bool(progresso and progresso.status == 'completed'),
    })


@login_required
@require_POST
def trail_sign(request, trail_id):
    """A assinatura de quem terminou: "assisti, entendi" com nome e data.

    Só assina quem concluiu — assinatura antes do fim não diria nada. O nome
    digitado tem que bater com o nome do cadastro: é assinatura, não um campo
    de texto qualquer.
    """
    from .bloqueio import limpar_cache
    from .models import TrailSignature

    trilha = get_object_or_404(KnowledgeTrail, id=trail_id)
    progresso = TrailProgress.objects.filter(user=request.user, trail=trilha).first()
    if not (progresso and progresso.status == 'completed'):
        messages.error(request, 'Conclua a trilha antes de assinar.')
        return redirect('knowledge_trails:trail_detail', trail_id=trilha.id)

    digitado = (request.POST.get('typed_name') or '').strip()
    completo = (request.user.get_full_name() or '').strip()
    if not digitado or digitado.casefold() != completo.casefold():
        messages.error(request, f'Digite seu nome completo exatamente como no cadastro: {completo}.')
        return redirect('knowledge_trails:trail_detail', trail_id=trilha.id)
    if (request.POST.get('aceite') or '') != 'on':
        messages.error(request, 'Marque a declaração para assinar.')
        return redirect('knowledge_trails:trail_detail', trail_id=trilha.id)

    declaracao = (f'Declaro que assisti e compreendi o conteúdo da trilha '
                  f'"{trilha.title}" por completo.')
    TrailSignature.objects.get_or_create(
        trail=trilha, user=request.user,
        defaults={
            'typed_name': digitado[:160],
            'declaration': declaracao,
            'ip': (request.META.get('HTTP_X_FORWARDED_FOR', '').split(',')[0].strip()
                   or request.META.get('REMOTE_ADDR') or None),
            'user_agent': (request.META.get('HTTP_USER_AGENT') or '')[:300],
        })
    limpar_cache(request.user.id)
    messages.success(request, 'Assinatura registrada. Obrigado!')
    return redirect('knowledge_trails:trail_detail', trail_id=trilha.id)
