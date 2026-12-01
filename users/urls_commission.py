from django.urls import path
from . import commission_views
from .commission_somente import mascarar

urlpatterns = [
    path('', mascarar(commission_views.commission_view), name='commission'),
    path('refresh/', commission_views.commission_refresh, name='commission_refresh'),
    path('export/', mascarar(commission_views.export_commission_excel, recusar=True), name='commission_export'),
    path('api/', mascarar(commission_views.commission_api, recusar=True), name='commission_api'),
]
