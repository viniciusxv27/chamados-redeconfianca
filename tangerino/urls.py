from django.urls import path

from . import views

app_name = 'tangerino'

urlpatterns = [
    # Ponto
    path('ponto/', views.meu_ponto, name='meu_ponto'),
    path('ponto/bloqueado/', views.bloqueado, name='bloqueado'),
    path('ponto/equipe/', views.ponto_equipe, name='ponto_equipe'),
    path('ponto/folhas/', views.folhas_sincronizadas, name='folhas_sincronizadas'),
    path('ponto/relatorio/', views.relatorio, name='relatorio'),
    path('ponto/relatorio.xlsx', views.relatorio_excel, name='relatorio_excel'),
    path('ponto/faltas/', views.faltas_semana, name='faltas_semana'),
    path('ponto/assiduidade/', views.assiduidade, name='assiduidade'),
    path('ponto/ajustes/', views.ajustes, name='ajustes'),
    path('ponto/ajustes/solicitar/', views.ajuste_solicitar, name='ajuste_solicitar'),
    path('ponto/ajustes/dia/', views.ajuste_dia, name='ajuste_dia'),
    path('ponto/ajustes/<int:pk>/decidir/', views.ajuste_decidir, name='ajuste_decidir'),

    # Escala (quadro semanal montado no portal)
    path('ponto/escala/', views.escala, name='escala'),
    path('ponto/escala/salvar/', views.escala_salvar, name='escala_salvar'),
    path('ponto/escala/replicar/', views.escala_replicar, name='escala_replicar'),
    path('ponto/escala/sem-cadastro/', views.escala_avulsa_adicionar, name='escala_avulsa_adicionar'),
    path('ponto/escala/sem-cadastro/<int:pk>/remover/', views.escala_avulsa_remover, name='escala_avulsa_remover'),
    path('ponto/escala/sem-cadastro/<int:pk>/atrelar/', views.escala_avulsa_atrelar, name='escala_avulsa_atrelar'),
    path('ponto/escala/gestores/', views.escala_gestores, name='escala_gestores'),
    # Modelos de escala ligados à Sólides e os pedidos ao DP (09/12/2026).
    # Grupos de escala por loja (09/12/2026): os "modelos" viraram grupos; as URLs antigas continuam valendo.
    path('ponto/escala/grupos/', views.escala_modelos, name='escala_modelos'),
    path('ponto/escala/grupos/', views.escala_modelos, name='escala_grupos'),
    path('ponto/escala/grupos/montar/', views.escala_grupos_montar, name='escala_grupos_montar'),
    path('ponto/escala/grupos/aprovacao/', views.escala_grupos_aprovacao, name='escala_grupos_aprovacao'),
    path('ponto/escala/grupos/novo/', views.escala_modelo_form, name='escala_modelo_novo'),
    path('ponto/escala/grupos/novo/', views.escala_modelo_form, name='escala_grupo_novo'),
    path('ponto/escala/grupos/<int:pk>/', views.escala_modelo_form, name='escala_modelo_editar'),
    path('ponto/escala/grupos/<int:pk>/', views.escala_modelo_form, name='escala_grupo_editar'),
    path('ponto/escala/grupos/<int:pk>/copiar/', views.escala_grupo_copiar, name='escala_grupo_copiar'),
    path('ponto/escala/grupos/<int:pk>/excluir/', views.escala_grupo_excluir, name='escala_grupo_excluir'),
    path('ponto/escala/grupos/importar/', views.escala_modelos_importar, name='escala_modelos_importar'),
    path('ponto/escala/grupos/pessoas-solides/', views.escala_modelos_pessoas_solides, name='escala_modelos_pessoas_solides'),
    path('ponto/escala/modelos/', views.escala_modelos_antigo, name='escala_modelos_antigo'),
    path('ponto/escala/modelos/novo/', views.escala_modelo_form),
    path('ponto/escala/modelos/<int:pk>/', views.escala_modelo_form),
    path('ponto/escala/modelos/importar/', views.escala_modelos_importar),
    path('ponto/escala/modelos/pessoas-solides/', views.escala_modelos_pessoas_solides),
    path('ponto/escala/pedidos-dp/', views.escala_pedidos, name='escala_pedidos'),
    path('ponto/escala/acessos/', views.escala_acessos, name='escala_acessos'),
    path('ponto/escala/alertas/', views.escala_alertas, name='escala_alertas'),
    path('ponto/escala/lojas/', views.escala_lojas, name='escala_lojas'),
    path('ponto/escala/lojas/<int:setor_id>/', views.escala_loja_form, name='escala_loja_form'),
    path('ponto/escala/lojas/<int:setor_id>/fechada/', views.escala_loja_fechada, name='escala_loja_fechada'),
    path('ponto/escala/irregularidades/', views.escala_irregularidades, name='escala_irregularidades'),
    path('ponto/escala/sinalizacoes/<int:pk>/corrigida/', views.escala_sinalizacao_corrigida,
         name='escala_sinalizacao_corrigida'),
    path('ponto/escala/grupos/solides-chave/', views.escala_modelos_solides_chave, name='escala_modelos_solides_chave'),
    path('ponto/escala/grupos/<int:pk>/criar-na-solides/', views.escala_modelo_criar_solides, name='escala_modelo_criar_solides'),
    path('ponto/escala/grupos/<int:pk>/trocar-na-solides/', views.escala_modelo_trocar_solides, name='escala_modelo_trocar_solides'),
    path('ponto/escala/modelos/solides-chave/', views.escala_modelos_solides_chave),
    path('ponto/escala/modelos/<int:pk>/criar-na-solides/', views.escala_modelo_criar_solides),
    path('ponto/escala/modelos/<int:pk>/trocar-na-solides/', views.escala_modelo_trocar_solides),

    # Férias
    path('ferias/', views.minhas_ferias, name='minhas_ferias'),
    path('ferias/equipe/', views.ferias_equipe, name='ferias_equipe'),
    path('ferias/em-ferias/', views.em_ferias, name='em_ferias'),
    # Programação de Férias do DP (planilha do Domínio), 18/12/2026.
    path('ferias/planilha/', views.ferias_planilha_importar, name='ferias_planilha'),
    path('ferias/planilha/vinculos/', views.ferias_planilha_vinculos, name='ferias_planilha_vinculos'),

    # Administração
    path('ponto/configuracao/', views.configuracao, name='configuracao'),
    path('ponto/configuracao/sincronizar/', views.sincronizar_dados, name='sincronizar_dados'),
    path('ponto/vinculos/', views.vinculos, name='vinculos'),
    path('ponto/vinculos/sincronizar/', views.sincronizar, name='sincronizar'),
    path('ponto/vinculos/vincular/', views.vincular_manual, name='vincular_manual'),

    # APIs usadas pelo widget e pelo popup
    path('api/tangerino/ponto/status/', views.api_ponto_status, name='api_ponto_status'),
    path('api/tangerino/ponto/bater/', views.api_bater_ponto, name='api_bater_ponto'),
    path('api/tangerino/ferias/popup/', views.api_ferias_popup, name='api_ferias_popup'),
]
