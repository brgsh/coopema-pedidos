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
    path('entregas/equipe/recibos-assinados/', views.lotes, name='entregas_lotes'),
    path('entregas/equipe/recibos-assinados/<int:lote_id>/', views.lote, name='entregas_lote'),
    path('entregas/equipe/recibos-assinados/<int:lote_id>/original/', views.lote_original, name='entregas_lote_original'),
    path('entregas/recibo-assinado/<int:pagina_id>/', views.recibo_assinado, name='entregas_recibo_assinado'),
    path('entregas/recibo-assinado/<int:pagina_id>/imagem/', views.recibo_assinado, {'qual': 'imagem'},
         name='entregas_recibo_imagem'),
    path('entregas/escola/documentos/', views.escola_documentos, name='entregas_escola_documentos'),
    path('entregas/escola/nota/<int:nota_id>/<slug:formato>/', views.escola_nota, name='entregas_escola_nota'),
    path('entregas/escola/guia/<int:pedido_id>/', views.escola_guia, name='entregas_escola_guia'),
    path('entregas/escola/prestacao-de-contas/', views.escola_prestacao, name='entregas_escola_prestacao'),
    path('entregas/equipe/prestacao-de-contas/', views.prestacao_equipe, name='entregas_prestacao'),
]
