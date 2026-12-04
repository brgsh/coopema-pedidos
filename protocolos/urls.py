from django.urls import path

from . import views

urlpatterns = [
    path('protocolos/', views.painel, name='protocolos_painel'),
    path('protocolos/nota/<int:nota_id>/', views.preparar, name='protocolos_preparar'),
    path('protocolos/nota/<int:nota_id>/pacote.zip', views.pacote, name='protocolos_pacote'),
    path('protocolos/anexo/<int:pk>/', views.anexo, name='protocolos_anexo'),
    path('protocolos/certidoes/', views.certidoes, name='protocolos_certidoes'),
    path('protocolos/certidoes/<int:pk>/arquivo/', views.certidao_arquivo, name='protocolos_certidao_arquivo'),
    path('protocolos/processo/<int:pk>/', views.processo, name='protocolos_processo'),
]
