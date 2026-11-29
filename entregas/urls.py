from django.urls import path

from . import views

urlpatterns = [
    path('entregas/', views.inicio, name='entregas_inicio'),
    path('entregas/termo/', views.termo, name='entregas_termo'),
    path('entregas/viagem/<int:viagem_id>/', views.viagem, name='entregas_viagem'),
    path('entregas/enviar/', views.enviar, name='entregas_enviar'),
    path('entregas/meu-extrato/', views.meu_extrato, name='entregas_meu_extrato'),
    path('entregas/r/<str:codigo>/', views.abrir_qr, name='entregas_qr'),
    path('entregas/escola/', views.escola, name='entregas_escola'),
    path('entregas/equipe/', views.acompanhar, name='entregas_acompanhar'),
    path('entregas/equipe/entrega/<int:entrega_id>/', views.entrega, name='entregas_entrega'),
    path('entregas/equipe/entrega/<int:entrega_id>/foto/', views.foto, name='entregas_foto'),
    path('entregas/equipe/rotas/', views.rotas, name='entregas_rotas'),
    path('entregas/equipe/rotas/<int:rota_id>/', views.rota, name='entregas_rota'),
    path('entregas/equipe/entregadores/', views.entregadores, name='entregas_entregadores'),
    path('entregas/equipe/entregadores/<int:entregador_id>/', views.entregador, name='entregas_entregador'),
    path('entregas/equipe/ocorrencias/', views.ocorrencias, name='entregas_ocorrencias'),
]
