from django.urls import path

from . import views, views_smed, views_fiscais

urlpatterns = [
    path('recibos/controle-fiscal/', views_fiscais.painel, name='recibos_controle_fiscal'),
    path('recibos/controle-fiscal/<int:caso_id>/demonstrativo.pdf', views_fiscais.demonstrativo, name='recibos_regularizacao_pdf'),
    path('recibos/', views.painel, name='recibos'),
    path('recibos/previa/', views.previa, name='recibos_previa'),
    path('recibos/emitir/', views.emitir, name='recibos_emitir'),
    path('recibos/imprimir/', views.imprimir, name='recibos_imprimir'),
    path('recibos/<int:recibo_id>/anular/', views.anular, name='recibos_anular'),
    path('recibos/entrega/<int:entrega_id>/', views.entrega, name='recibos_entrega'),
    path('recibos/importar/', views.importar, name='recibos_importar'),
    path('recibos/importacao/<int:importacao_id>/', views.importacao, name='recibos_importacao'),
    path('recibos/modelos/', views.modelos, name='recibos_modelos'),
    path('recibos/smed/', views_smed.lotes, name='recibos_lotes'),
    path('recibos/smed/<int:lote_id>/', views_smed.lote, name='recibos_lote'),
    path('recibos/alteracoes/', views_smed.alteracoes_lista, name='recibos_alteracoes'),
    path('empenhos-smed/', views_smed.empenhos, name='recibos_empenhos'),
    path('recibos/configuracao/', views_smed.configuracao, name='recibos_configuracao'),
    path('recibos/trilha/', views_smed.trilha, name='recibos_trilha'),
    path('recibos/documentos/', views_smed.documentos, name='recibos_documentos'),
    path('recibos/alteracoes/<int:alteracao_id>/', views_smed.alteracao, name='recibos_alteracao'),
]
