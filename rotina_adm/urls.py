from django.urls import path
from django.views.generic import RedirectView

from . import views, views_chips as vc, views_guardiao as vg, views_lvut as vl

app_name = 'rotina_adm'

urlpatterns = [
    path('', views.painel, name='painel'),
    path('checklist/', views.checklist_editar, name='checklist_editar'),
    path('checklist/<int:item_id>/marcar/', views.checklist_marcar, name='checklist_marcar'),
    # O ranking antigo dos analistas saiu em 27/11/2026: a Missão Guardião é o ranking. A URL velha leva para lá.
    path('ranking/', RedirectView.as_view(pattern_name='rotina_adm:guardiao_destaque', query_string=True)),
    path('estoque/registrar/', views.estoque_registrar, name='estoque_registrar'),
    path('acessos/', views.acessos, name='acessos'),
    # Contagem LVUT por bipagem e Centro de Recuperação LVUT (30/11/2026). Tudo em lvut/ fica livre no
    # popup de quem tem contagem aberta (o resto do portal trava até finalizar).
    path('lvut/', vl.lvut_retomar, name='lvut_retomar'),
    path('lvut/iniciar/', vl.lvut_iniciar, name='lvut_iniciar'),
    path('lvut/<int:contagem_id>/', vl.lvut_contagem, name='lvut_contagem'),
    path('lvut/<int:contagem_id>/bipar/', vl.lvut_bipar, name='lvut_bipar'),
    path('lvut/<int:contagem_id>/desfazer/', vl.lvut_desfazer, name='lvut_desfazer'),
    path('lvut/<int:contagem_id>/estado/', vl.lvut_estado, name='lvut_estado'),
    path('lvut/<int:contagem_id>/finalizar/', vl.lvut_finalizar, name='lvut_finalizar'),
    path('recuperacao/', vl.recuperacao_resolver, name='recuperacao_resolver'),
    # Missão Guardião (26/11/2026)
    path('guardiao/', vg.guardiao_tela, name='guardiao'),
    path('guardiao/missoes/', vg.guardiao_tela, {'aba': 'missoes'}, name='guardiao_missoes'),
    path('guardiao/inovar/', vg.guardiao_tela, {'aba': 'inovar'}, name='guardiao_inovar'),
    path('guardiao/inovar/enviar/', vg.guardiao_ideia, name='guardiao_ideia_enviar'),
    path('guardiao/inovar/<int:pk>/editar/', vg.guardiao_ideia, name='guardiao_ideia_editar'),
    path('guardiao/inovar/<int:pk>/avaliar/', vg.guardiao_ideia_avaliar, name='guardiao_ideia_avaliar'),
    path('guardiao/lvut/', vg.guardiao_tela, {'aba': 'lvut'}, name='guardiao_lvut'),
    path('guardiao/agenda/', vg.guardiao_tela, {'aba': 'agenda'}, name='guardiao_agenda'),
    path('guardiao/destaque/', vg.guardiao_tela, {'aba': 'destaque'}, name='guardiao_destaque'),
    path('guardiao/codigo/', vg.guardiao_codigo, name='guardiao_codigo'),  # saiu em 27/11/2026: redireciona
    path('guardiao/lancar/', vg.guardiao_lancar, name='guardiao_lancar'),
    path('guardiao/contagem/', vg.guardiao_contagem, name='guardiao_contagem'),
    path('guardiao/contagem/<int:contagem_id>/regularizar/', vg.guardiao_regularizar, name='guardiao_regularizar'),
    path('guardiao/missao/', vg.guardiao_missao, name='guardiao_missao'),
    # Ciclo 1 (16/12/2026): fotos da Organização de Loja e fechamento do mês
    path('guardiao/foto/', vg.guardiao_foto, name='guardiao_foto'),
    path('guardiao/fechamento/', vg.guardiao_fechamento, name='guardiao_fechamento'),
    # Chips e Películas com os consultores (09/12/2026)
    path('guardiao/chips/', vc.chips_tela, name='guardiao_chips'),
    path('guardiao/chips/entregar/', vc.chips_entregar, name='guardiao_chips_entregar'),
    path('guardiao/chips/acao/', vc.chips_acao, name='guardiao_chips_acao'),
    path('guardiao/chips/conferir/', vc.chips_conferir, name='guardiao_chips_conferir'),
    path('guardiao/chips/exportar/', vc.chips_exportar, name='guardiao_chips_exportar'),
]
