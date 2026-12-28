"""
URL configuration for redeconfianca project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.shortcuts import redirect
from django.urls import path, include, re_path
from django.views.generic import TemplateView

from core import busca as core_busca
from django.conf import settings
from django.conf.urls.static import static
from django.views.static import serve
from django.http import HttpResponse, Http404
from rest_framework.routers import DefaultRouter
from users.views import UserViewSet, SectorViewSet, login_view, logout_view
from tickets.views import TicketViewSet, CategoryViewSet
from communications.views import home_feed
import os

# Router para API REST (com autenticação)
router = DefaultRouter()
router.register(r'users', UserViewSet)
router.register(r'sectors', SectorViewSet)
router.register(r'tickets', TicketViewSet)
router.register(r'categories', CategoryViewSet)

# Router para API pública (sem autenticação - para produção)
from rest_framework import permissions
from users.views import PublicUserViewSet, PublicSectorViewSet
from tickets.views import PublicTicketViewSet, PublicCategoryViewSet

public_router = DefaultRouter()
public_router.register(r'users', PublicUserViewSet, basename='public-users')
public_router.register(r'sectors', PublicSectorViewSet, basename='public-sectors')
public_router.register(r'tickets', PublicTicketViewSet, basename='public-tickets')
public_router.register(r'categories', PublicCategoryViewSet, basename='public-categories')

try:
    from tickets.views import WebhookViewSet
    router.register(r'webhooks', WebhookViewSet)
except ImportError:
    pass

try:
    from communications.views import CommunicationViewSet
    router.register(r'communications', CommunicationViewSet)
except ImportError:
    pass

# View para servir o service worker da raiz
def service_worker_view(request):
    """Serve the service worker from the root directory"""
    sw_path = os.path.join(settings.BASE_DIR, 'sw.js')
    
    if os.path.exists(sw_path):
        with open(sw_path, 'r', encoding='utf-8') as f:
            content = f.read()
        response = HttpResponse(content, content_type='application/javascript')
        response['Service-Worker-Allowed'] = '/'
        response['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        return response
    else:
        raise Http404("Service worker not found")

# View para servir o OneSignal Service Worker
def onesignal_worker_view(request):
    """Serve the OneSignal service worker from the root directory"""
    sw_path = os.path.join(settings.BASE_DIR, 'OneSignalSDKWorker.js')
    
    if os.path.exists(sw_path):
        with open(sw_path, 'r', encoding='utf-8') as f:
            content = f.read()
        response = HttpResponse(content, content_type='application/javascript')
        response['Service-Worker-Allowed'] = '/'
        response['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        return response
    else:
        raise Http404("OneSignal Service worker not found")

urlpatterns = [
    path('admin/', admin.site.urls),
    path('sw.js', service_worker_view, name='service_worker'),  # Service Worker na raiz
    path('OneSignalSDKWorker.js', onesignal_worker_view, name='onesignal_worker'),  # OneSignal Service Worker
    path('', home_feed, name='home'),  # Home feed como página inicial
    # Política de privacidade pública (Play Store / App Store exigem; sem login) — 23/11/2026.
    path('privacidade/', TemplateView.as_view(template_name='privacidade.html'), name='privacidade'),
    path('login/', login_view, name='login'),  # Login na raiz
    path('logout/', logout_view, name='logout'),  # Logout na raiz
    path('commission/', include('users.urls_commission')),  # Comissionamento na raiz
    path('users/', include('users.urls')),
    path('tickets/', include('tickets.urls')),
    path('communications/', include('communications.urls')),
    path('prizes/', include('prizes.urls')),
    path('projects/', include('projects.urls')),
    path('assets/', include('assets.urls')),
    path('files/', include('files.urls')),
    path('trainings/', include('trainings.urls')),
    path('suppliers/', include('suppliers.urls')),
    path('notifications/', include('notifications.urls')),
    path('compliments/', include('compliments.urls')),  # Sistema de elogios
    path('checklists/', include('checklists.urls')),  # Sistema de checklists
    path('benefits/', include('benefits.urls')),  # Clube de Benefícios
    path('trilhas/', include('knowledge_trails.urls')),  # Trilhas de Conhecimento
    path('agenda/', include('agenda.urls')),  # Agenda / Calendário
    path('agendas/', lambda request: redirect('agenda:calendar')),  # como muita gente digita
    path('contestacao/', include('contestacao.urls')),  # Contestação de Exclusões
    path('contracheque/', include('contracheque.urls')),  # Contracheques
    path('folha-ponto/', include('folhaponto.urls')),  # Folha de Ponto
    path('experiencia/', include('experiencia.urls')),  # Experiência Vivo
    path('limpeza/', include('limpeza.urls')),  # Checklist de Limpeza
    path('power-bi/', include('power_bi.urls')),  # Dashboards Power BI
    path('simulator/', include('simulator.urls')),  # Simulador
    path('social/', include('social.urls')),  # Feed da rede (25/11/2026)
    path('feedback/', include('feedback.urls')),  # Módulo de Feedback Geral
    path('fibras/', include('fibras.urls')),
    path('acompanhamento-fibras/', include('acompanhamento_fibras.urls')),  # Kanban das fibras para os gerentes
    path('validad1/', include('validad1.urls')),  # Validação D-1
    path('popups/', include('portal_popups.urls')),  # Popups configuráveis do portal
    path('documentos/', include('documentos.urls')),  # Documentos para assinatura digital
    path('impulso/', include('impulso.urls')),  # Impulso ADM (metas, conexão, inovação, faixas)
    path('cartoes/', include('cartoes.urls')),  # Cartões de crédito corporativos
    path('vendas/', include('vendas.urls')),  # Lançamento de vendas + tabela de preços
    path('email/', include('webmail.urls')),  # E-mail institucional (poste.io)
    path('financeiro/', include('financeiro.urls')),  # Financeiro (SUPERADMIN + liberados)
    path('orcamentos/', include('orcamentos.urls')),  # Orçamentos (saiu de Vendas)
    path('acess/', include('acess.urls')),  # Confiança Acess (SUPERADMIN + liberados)
    path('contagem-caixa/', include('contagem_caixa.urls')),  # Contagem de Caixa
    path('sap/', include('auditoria_sap.urls')),  # Visão SAP (auditoria SAP x Vivo go)
    # Módulo oculto: não aparece em menu nenhum, acesso conferido na view.
    path('maps/', include('maps.urls')),
    path('cursos/', include('cursos.urls')),
    path('quiz/', include('quiz.urls')),
    path('talentos/', include('curriculos.urls')),  # Banco de Talentos (RH)
    path('reunioes/', include('reunioes.urls')),  # Reuniões com sala de vídeo
    path('drive/', include('drive.urls')),  # Drive: espelho do Google Drive (fora do menu)
    path('assistente/', include('assistente.urls')),  # Assistente Claude do usuário
    path('renova/', include('renova.urls')),  # Vini Renova (avaliação de aparelho usado)
    path('cameras/', include('cameras.urls')),  # Câmeras das lojas (SUPERADMIN)
    path('rotina-adm/', include('rotina_adm.urls')),  # Rotina ADM (central do ADM de loja)
    path('rotina-gerencial/', include('rotina.urls')),  # Rotina Gerencial
    path('contas-a-pagar/', include('contas_pagar.urls')),  # Contas a Pagar (BI)
    path('auditoria-d1/', include('auditoria_d1.urls')),  # Auditoria D-1
    path('apresentacoes/', include('apresentacoes.urls')),  # Assistente de Apresentações
    path('busca-global/', core_busca.busca_global, name='busca_global'),  # busca do menu superior
    path('quadro-hc/', include('quadro_hc.urls')),  # Quadro de HC (só SUPERADMIN)
    path('progresso/', include('carreira.urls')),  # Progresso: plano de carreira até Pleno
    path('uniformes/', include('uniformes.urls')),  # Uniformes (SUPERADMIN + liberados)
    path('evidencias/', include('evidencias.urls')),  # Evidências semanais dos sistemas do Acess
    path('advertencias/', include('advertencias.urls')),  # Advertências (SUPERADMIN + gestores)
    path('orcamentos-compras/', include('orcamentos_compras.urls')),  # Orçamentos de Compras
    path('rescisoes/', include('rescisoes.urls')),  # Rescisões (DP, gestores aprovadores e Contas a Pagar)
    path('gestao-metas/', include('gestao_metas.urls')),  # Gerenciamento de metas (SUPERADMIN + liberados)
    path('facilitador/', include('facilitador.urls')),  # Facilitador: arquivos e links úteis
    path('contatos/', include('contatos_adm.urls')),  # Contatos do ADM: quem resolve o quê
    path('bugs/', include('bugs.urls')),  # Bugs: relato → correção do Claude → aprovação do SUPERADMIN → GitHub
    path('ponto/', include('solicitacoes_dp.urls')),  # Solicitações ao DP: ajuste de ponto, atestados, declarações
    path('', include('tangerino.urls')),  # Ponto e Férias (integração Tangerino)
    path('reports/', include('core.reports_urls')),  # Sistema de denúncias
    path('groups/', include('core.group_urls')),  # Sistema de gerenciamento de grupos
    path('', include('core.urls')),  # Inclui marketplace, dashboard, training
    path('api/mobile/v1/', include('api_mobile.urls')),  # app mobile (Expo)
    path('api/', include(router.urls)),
    path('api/public/', include(public_router.urls)),  # APIs públicas para produção
    path('api-auth/', include('rest_framework.urls')),
]

# Forçar servir arquivos de mídia sempre que necessário
# Em produção real, configure nginx/apache para servir estes arquivos
urlpatterns += [
    re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
]

if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATICFILES_DIRS[0])
else:
    # Em produção, usar arquivos coletados
    urlpatterns += [
        re_path(r'^static/(?P<path>.*)$', serve, {'document_root': settings.STATIC_ROOT}),
    ]
