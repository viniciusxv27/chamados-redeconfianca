from django.urls import path
from . import anexos, views, views_google

app_name = 'agenda'

urlpatterns = [
    # Agenda principal (calendário)
    path('', views.calendar_view, name='calendar'),

    # API JSON para eventos (FullCalendar)
    path('api/events/', views.api_events, name='api_events'),
    path('api/events/create/', views.api_event_create, name='api_event_create'),
    path('api/events/<int:pk>/update/', views.api_event_update, name='api_event_update'),
    path('api/events/<int:pk>/delete/', views.api_event_delete, name='api_event_delete'),
    path('api/events/<int:pk>/', views.api_event_detail, name='api_event_detail'),
    
    # API para convites de eventos
    path('api/invitations/', views.api_event_invitations, name='api_event_invitations'),
    path('api/invitations/<int:pk>/respond/', views.api_event_invitation_respond, name='api_event_invitation_respond'),

    # Google Agenda de cada pessoa (28/12/2026)
    path('google/conectar/', views_google.conectar, name='google_conectar'),
    path('google/retorno/', views_google.retorno, name='google_retorno'),
    path('google/desconectar/', views_google.desconectar, name='google_desconectar'),
    path('google/eventos/', views_google.api_eventos, name='google_eventos'),
    path('google/agendas/', views_google.api_agendas, name='google_agendas'),
    path('google/configurar/', views_google.config, name='google_config'),

    # Anexos no dia, só da própria pessoa (28/12/2026)
    path('anexos/', anexos.lista, name='anexos'),
    path('anexos/enviar/', anexos.enviar, name='anexo_enviar'),
    path('anexos/<int:pk>/', anexos.abrir, name='anexo'),
    path('anexos/<int:pk>/remover/', anexos.remover, name='anexo_remover'),

    # Horários disponíveis de outro usuário
    path('disponibilidade/<int:user_id>/', views.user_availability, name='user_availability'),

    # Solicitar reunião
    path('solicitar/<int:user_id>/', views.request_meeting, name='request_meeting'),

    # Minhas solicitações (enviadas e recebidas)
    path('solicitacoes/', views.meeting_requests_list, name='meeting_requests'),
    path('solicitacoes/<int:pk>/aceitar/', views.meeting_request_accept, name='meeting_request_accept'),
    path('solicitacoes/<int:pk>/recusar/', views.meeting_request_reject, name='meeting_request_reject'),
    path('solicitacoes/<int:pk>/cancelar/', views.meeting_request_cancel, name='meeting_request_cancel'),

    # Superadmin: ver agenda de qualquer um
    path('usuario/<int:user_id>/', views.view_user_calendar, name='view_user_calendar'),

    # Transcrição de reuniões
    path('transcricoes/', views.transcription_list, name='transcription_list'),
    path('transcricoes/nova/', views.transcription_new, name='transcription_new'),
    path('transcricoes/gravador/', views.transcription_recorder, name='transcription_recorder'),
    path('transcricoes/<int:pk>/', views.transcription_detail, name='transcription_detail'),
    path('api/transcricoes/upload/', views.api_transcription_upload, name='api_transcription_upload'),
    path('api/transcricoes/upload/chunk/', views.api_transcription_upload_chunk, name='api_transcription_upload_chunk'),
    path('api/transcricoes/upload/finalize/', views.api_transcription_upload_finalize, name='api_transcription_upload_finalize'),
    path('api/transcricoes/gravacao/iniciar/', views.api_gravacao_iniciar, name='api_gravacao_iniciar'),
    path('api/transcricoes/pendentes/', views.api_transcricoes_pendentes, name='api_transcricoes_pendentes'),
    path('api/transcricoes/<int:pk>/status/', views.api_transcription_status, name='api_transcription_status'),
    path('api/transcricoes/<int:pk>/descartar/', views.api_transcription_discard, name='api_transcription_discard'),
    path('api/transcricoes/<int:pk>/agendar/', views.api_transcription_schedule, name='api_transcription_schedule'),
    path('api/transcricoes/<int:pk>/tasks/<int:task_id>/assign/', views.api_transcription_assign_task, name='api_transcription_assign_task'),
    path('api/transcricoes/<int:pk>/tasks/<int:task_id>/impulso/', views.api_transcription_task_impulso, name='api_transcription_task_impulso'),
    path('api/transcricoes/<int:pk>/reprocess/', views.api_transcription_reprocess, name='api_transcription_reprocess'),
    path('api/transcricoes/<int:pk>/compartilhar/', views.api_transcription_share, name='api_transcription_share'),
    path('api/transcricoes/<int:pk>/link/', views.api_transcription_link, name='api_transcription_link'),
    # Link aberto (sem login): a transcrição só para leitura.
    path('t/<str:token>/', views.transcricao_publica, name='transcricao_publica'),
]
