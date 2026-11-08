from django.urls import path
from . import api

urlpatterns=[
    path('importacoes/',api.importacoes,name='api_recibos_importacoes'),
    path('importacoes/<int:pk>/',api.importacao,name='api_recibos_importacao'),
    path('smed/',api.lotes,name='api_recibos_lotes'),
    path('smed/<int:pk>/',api.lote,name='api_recibos_lote'),
    path('alteracoes/',api.alteracoes,name='api_recibos_alteracoes'),
    path('alteracoes/<int:pk>/',api.alteracao,name='api_recibos_alteracao'),
    path('configuracao/',api.configuracao,name='api_recibos_configuracao'),
    path('documentos/',api.documentos,name='api_recibos_documentos'),
    path('entregas/<int:pk>/',api.entrega,name='api_recibos_entrega'),
    path('documentos-emitidos/<int:pk>/',api.recibo,name='api_recibos_recibo'),
    path('trilha/',api.trilha,name='api_recibos_trilha'),
    path('modelos/',api.modelos,name='api_recibos_modelos'),
    path('controle-fiscal/',api.fiscal,name='api_recibos_fiscal'),
    path('controle-fiscal/<int:pk>/demonstrativo.pdf',api.demonstrativo,name='api_recibos_demonstrativo'),
    path('imprimir/',api.imprimir,name='api_recibos_imprimir'),
    path('anexos/<str:tipo>/<int:pk>/',api.download,name='api_recibos_download'),
]
