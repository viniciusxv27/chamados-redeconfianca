from django.urls import include, path
from django.views.generic import RedirectView
from . import views
from . import colaborador
from . import commission_views
from .commission_somente import mascarar
from . import commission_projection_views
from . import commission_historico
from . import commission_coordenacoes_views

urlpatterns = [
    path('', views.dashboard_view, name='dashboard'),
    path('login/', views.login_view, name='login'),
    path('forgot-password/', views.forgot_password_view, name='forgot_password'),
    path('reset-password/<uidb64>/<token>/', views.reset_password_view, name='reset_password'),
    path('logout/', views.logout_view, name='logout'),

    # Consulta de CEP do pré-cadastro (público, como a própria tela)
    path('cep/<str:cep>/', views.consultar_cep_view, name='consultar_cep'),

    # Pré-cadastro público (link enviado ao novo colaborador, sem login)
    path('pre-cadastro/concluido/', views.pre_registration_success_view, name='pre_registration_success'),
    path('pre-cadastro/ajustar/', views.adjust_pre_registration_view, name='adjust_pre_registration'),
    path('pre-cadastro/<str:token>/', views.complete_pre_registration_view, name='complete_pre_registration'),
    
    # Profile URLs
    path('profile/', views.profile_view, name='profile'),
    path('colaborador/<int:user_id>/', colaborador.ficha, name='colaborador'),  # ficha por nível de acesso (nome clicável)
    path('profile/update/', views.update_profile_view, name='update_profile'),
    path('profile/photo/', views.upload_profile_photo_ajax, name='upload_profile_photo'),
    path('profile/favoritos/', views.salvar_menu_favoritos, name='salvar_menu_favoritos'),
    path('profile/popup-experiencia/', views.salvar_popup_experiencia, name='salvar_popup_experiencia'),
    path('settings/', views.settings_view, name='settings'),
    path('settings/update/', views.update_settings_view, name='update_settings'),
    path('settings/tema/', views.set_theme_view, name='set_theme'),
    path('my-cs/', views.my_cs_statement_view, name='my_cs_statement'),
    path('help/', views.help_view, name='help_tutorials'),
    path('help/tutorial/<int:tutorial_id>/', views.tutorial_detail_view, name='tutorial_detail'),
    path('change-password/', views.change_password_view, name='change_password'),
    
    # Comissionamento
    path('commission/', mascarar(commission_views.commission_view), name='commission'),
    # 13/11/2026: o Histórico por cargo virou a tela principal (é para ela que o menu leva);
    # as Médias de Comissão ganharam endereço próprio. O endereço antigo do histórico
    # redireciona mantendo os filtros (?cargo=…&setor=…) de quem salvou o link.
    path('commission/projecao/', commission_historico.commission_history_view, name='commission_history'),
    path('commission/projecao/medias/', commission_projection_views.commission_projection_view, name='commission_projection'),
    path('commission/projecao/historico/',
         RedirectView.as_view(pattern_name='commission_history', query_string=True, permanent=False),
         name='commission_history_antigo'),
    path('commission/refresh/', commission_views.commission_refresh, name='commission_refresh'),
    path('commission/coordenacoes/', commission_coordenacoes_views.commission_coordenacoes_view,
         name='commission_coordenacoes'),
    path('commission/export/', mascarar(commission_views.export_commission_excel, recusar=True), name='commission_export'),
    path('api/commission/', mascarar(commission_views.commission_api, recusar=True), name='commission_api'),
    path('api/vendas-pilar/', mascarar(commission_views.api_vendas_por_pilar), name='api_vendas_pilar'),
    path('api/vendas-pilar/export/', mascarar(commission_views.export_vendas_pilar_excel, recusar=True), name='export_vendas_pilar'),
    
    # Admin URLs - usando 'manage' para evitar conflito com django admin
    path('manage/', views.admin_panel_view, name='admin_panel'),
    path('manage/users/', views.manage_users_view, name='manage_users'),
    path('manage/users/create/', views.create_user_view, name='create_user'),
    path('manage/users/pre-register/', views.pre_register_user_view, name='pre_register_user'),
    # Guia de exame admissional, clínicas conveniadas e editar/excluir Empresa/Cargo (app admissional).
    path('manage/admissional/', include('admissional.urls')),
    path('manage/users/<int:user_id>/edit/', views.edit_user_view, name='edit_user'),
    path('manage/users/<int:user_id>/grupos/', views.edit_user_group_view, name='edit_user_group'),
    path('manage/users/<int:user_id>/delete/', views.delete_user_view, name='delete_user'),
    path('manage/users/<int:user_id>/profile/', views.view_user_profile_view, name='view_user_profile'),
    path('manage/users/<int:user_id>/profile/print/', views.print_user_profile_view, name='print_user_profile'),
    path('manage/users/<int:user_id>/pre-register-link/', views.pre_register_link_view, name='pre_register_link'),
    path('manage/users/<int:user_id>/pre-register/approve/', views.approve_pre_registration_view, name='approve_pre_registration'),
    path('manage/users/<int:user_id>/pre-register/reject/', views.reject_pre_registration_view, name='reject_pre_registration'),
    path('manage/users/<int:user_id>/documents/upload/', views.admin_upload_user_document_view, name='admin_upload_user_document'),
    path('manage/users/<int:user_id>/documents/download-all/', views.download_user_documents_zip, name='download_user_documents_zip'),
    path('manage/user-documents/<int:document_id>/categoria/', views.user_document_categoria_view, name='user_document_categoria'),
    path('manage/user-documents/<int:document_id>/delete/', views.delete_user_document_view, name='delete_user_document'),
    path('manage/user-documents/<int:document_id>/arquivo/', views.user_document_arquivo_view, name='user_document_arquivo'),
    path('manage/documentos/permissoes/', views.documentos_permissoes_view, name='documentos_permissoes'),
    path('manage/documentos/categorias/nova/', views.documento_categoria_nova_view, name='documento_categoria_nova'),
    path('manage/documentos/categorias/<str:chave>/editar/', views.documento_categoria_editar_view, name='documento_categoria_editar'),
    path('manage/required-documents/', views.manage_required_documents_view, name='manage_required_documents'),
    path('manage/required-documents/<int:doc_id>/edit/', views.edit_required_document_view, name='edit_required_document'),
    path('manage/required-documents/<int:doc_id>/delete/', views.delete_required_document_view, name='delete_required_document'),
    path('manage/users/<int:user_id>/change-password/', views.admin_change_user_password, name='admin_change_user_password'),
    path('manage/users/<int:user_id>/photo/', views.admin_upload_user_photo, name='admin_upload_user_photo'),
    path('manage/sessions/', views.manage_sessions_view, name='manage_sessions'),
    path('manage/sessions/terminate/', views.terminate_session_view, name='terminate_session'),
    path('manage/users/export-excel/', views.export_users_excel, name='export_users_excel'),
    path('manage/users/import-excel/', views.import_users_excel, name='import_users_excel'),
    path('manage/users/import-colaboradores/', views.import_colaboradores_csv, name='import_colaboradores_csv'),
    path('manage/cs/', views.manage_cs_view, name='manage_cs'),
    path('manage/cs/<int:user_id>/add/', views.add_cs_view, name='add_cs'),
    path('manage/cs/<int:user_id>/remove/', views.remove_cs_view, name='remove_cs'),
    path('manage/cs/<int:user_id>/statement/', views.user_cs_statement_view, name='user_cs_statement'),
    path('manage/cs/export-excel/', views.export_cs_excel, name='export_cs_excel'),
    path('manage/cs/import-excel/', views.import_cs_excel_view, name='import_cs_excel'),
    path('manage/sectors/', views.manage_sectors_view, name='manage_sectors'),
    path('manage/sectors/create/', views.create_sector_view, name='create_sector'),
    path('manage/sectors/<int:sector_id>/edit/', views.edit_sector_view, name='edit_sector'),
    path('manage/sectors/<int:sector_id>/foto/', views.foto_sector_view, name='foto_sector'),
    path('manage/sectors/<int:sector_id>/delete/', views.delete_sector_view, name='delete_sector'),
    path('manage/categories/', views.manage_categories_view, name='manage_categories'),
    path('manage/categories/create/', views.create_category_view, name='create_category'),
    path('manage/categories/<int:category_id>/edit/', views.edit_category_view, name='edit_category'),
    path('manage/categories/<int:category_id>/delete/', views.delete_category_view, name='delete_category'),
    path('manage/webhooks/', views.manage_webhooks_view, name='manage_webhooks'),
    path('manage/webhooks/create/', views.create_webhook_view, name='create_webhook'),
    # Conferência mensal do quadro (HC), em árvore por loja.
    path('manage/hc/', views.hc_view, name='hc'),
    path('manage/hc/<int:sector_id>/validar/', views.hc_validar_view, name='hc_validar'),
    path('manage/system-config/', views.system_config_view, name='system_config'),
    path('manage/system-config/liberar-comissionamento/', views.release_commission_view, name='release_commission'),
    path('manage/system-config/informativo-comissao/', views.informativo_comissao_view,
         name='informativo_comissao'),
    path('manage/system-config/visoes-comissionamento/', views.commission_visoes_config_view, name='commission_visoes_config'),
    path('manage/system-config/sync-table/', views.sync_commission_table_view, name='sync_commission_table'),
    path('manage/system-config/previa-planilha/', views.previa_planilha_view, name='system_config_previa'),
    path('manage/comissionamento-a-parte/', views.aparte_config_view, name='aparte_config'),
    path('manage/tutorials/', views.manage_tutorials_view, name='manage_tutorials'),
    path('manage/tutorials/create/', views.create_tutorial_view, name='create_tutorial'),
    path('manage/training-categories/', views.manage_training_categories_view, name='manage_training_categories'),
    path('manage/training-categories/create/', views.create_training_category_view, name='create_training_category'),
    path('manage/training-categories/<int:category_id>/edit/', views.edit_training_category_view, name='edit_training_category'),
    path('manage/prizes/', views.manage_prizes_view, name='manage_prizes'),
    path('manage/prizes/create/', views.create_prize_view, name='create_prize'),
    path('manage/prizes/<int:prize_id>/edit/', views.edit_prize_view, name='edit_prize'),
    path('manage/prizes/<int:prize_id>/toggle-status/', views.toggle_prize_status_view, name='toggle_prize_status'),
    path('manage/prizes/<int:prize_id>/redemptions/', views.prize_redemptions_view, name='prize_redemptions'),
    path('manage/redemptions/', views.manage_redemptions_view, name='manage_redemptions'),
    path('manage/groups/', views.manage_groups_view, name='manage_groups'),
    path('manage/groups/create/', views.create_group_view, name='create_group'),
    path('manage/groups/<int:group_id>/edit/', views.edit_group_view, name='edit_group'),
    path('manage/groups/<int:group_id>/delete/', views.delete_group_view, name='delete_group'),
    path('manage/prize-categories/', views.manage_prize_categories_view, name='manage_prize_categories'),
    path('manage/prize-categories/create/', views.create_prize_category_view, name='create_prize_category'),
    path('manage/prize-categories/<int:category_id>/edit/', views.edit_prize_category_view, name='edit_prize_category'),
    path('manage/prize-categories/<int:category_id>/delete/', views.delete_prize_category_view, name='delete_prize_category'),
    
    # C$ Approval System
    path('manage/cs-transactions/', views.pending_cs_transactions_view, name='pending_cs_transactions'),
    path('manage/cs-transactions/<int:transaction_id>/approve/', views.approve_cs_transaction, name='approve_cs_transaction'),
    path('manage/cs-transactions/<int:transaction_id>/reject/', views.reject_cs_transaction, name='reject_cs_transaction'),
    path('manage/cs-transactions/<int:transaction_id>/edit/', views.edit_cs_transaction, name='edit_cs_transaction'),
    
    # Checklist URLs
    path('checklist/', views.checklist_dashboard_view, name='checklist_dashboard'),
    path('checklist/sector/', views.sector_checklists_view, name='sector_checklists'),
    path('checklist/<int:checklist_id>/', views.checklist_detail_view, name='checklist_detail'),
    path('checklist/<int:checklist_id>/delete/', views.delete_checklist, name='delete_checklist'),
    path('checklist/item/<int:item_id>/update-status/', views.update_checklist_item_status, name='update_checklist_item_status'),
    path('checklist/item/<int:item_id>/upload-evidence/', views.api_upload_checklist_item_evidence, name='api_upload_checklist_item_evidence'),
    path('checklist/evidence/<int:evidence_id>/delete/', views.api_delete_checklist_item_evidence, name='api_delete_checklist_item_evidence'),
    
    # Tasks URLs
    path('tasks/', views.tasks_dashboard_view, name='tasks_dashboard'),
    path('tasks/<int:task_id>/update-status/', views.update_task_status, name='update_task_status'),
    
    # Admin Checklist & Tasks Management
    path('manage/checklists/', views.manage_checklists_view, name='manage_checklists'),
    path('manage/checklists/create-daily/', views.create_daily_checklist, name='create_daily_checklist'),
    path('manage/checklists/template/<int:template_id>/', views.checklist_template_detail, name='checklist_template_detail'),
    path('manage/checklists/template/<int:template_id>/edit/', views.edit_checklist_template, name='edit_checklist_template'),
    path('manage/checklists/template/<int:template_id>/delete/', views.delete_checklist_template, name='delete_checklist_template'),
    path('manage/tasks/', views.manage_tasks_view, name='manage_tasks'),
    path('manage/tasks/create/', views.create_task_view, name='create_task'),
    path('manage/tasks/<int:task_id>/delete/', views.delete_task, name='delete_task'),
    path('tasks/<int:task_id>/detail/', views.task_detail_view, name='task_detail'),
    path('tasks/<int:task_id>/messages/', views.task_messages_api, name='task_messages_api'),
    path('tasks/<int:task_id>/send-message/', views.send_task_message, name='send_task_message'),
    path('tasks/<int:task_id>/add-attachment/', views.add_task_attachment, name='add_task_attachment'),
    path('tasks/attachment/<int:attachment_id>/delete/', views.delete_task_attachment, name='delete_task_attachment'),
    
    # Subtarefas
    path('tasks/<int:task_id>/subtasks/', views.get_task_subtasks, name='get_task_subtasks'),
    path('tasks/<int:task_id>/subtasks/add/', views.add_task_subtask, name='add_task_subtask'),
    path('tasks/subtasks/<int:subtask_id>/toggle/', views.toggle_task_subtask, name='toggle_task_subtask'),
    path('tasks/subtasks/<int:subtask_id>/delete/', views.delete_task_subtask, name='delete_task_subtask'),
    
    # API Endpoints
    path('api/daily-automation/', views.daily_automation_api, name='daily_automation_api'),
    
    # Debug & Test Endpoints
    path('debug/webhooks/', views.debug_webhooks_view, name='debug_webhooks'),
]
