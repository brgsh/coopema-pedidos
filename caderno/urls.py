from django.urls import path

from . import views

urlpatterns = [
    # Equipe e responsável técnico
    path('caderno/', views.caderno, name='caderno'),
    path('caderno/ciclos/novo/', views.ciclo_novo, name='ciclo_novo'),
    path('caderno/ciclos/<int:ciclo_id>/', views.ciclo, name='ciclo'),
    path('caderno/reunioes/', views.reunioes, name='reunioes'),
    path('caderno/reunioes/nova/', views.reuniao_form, name='reuniao_nova'),
    path('caderno/reunioes/<int:reuniao_id>/', views.reuniao, name='reuniao'),
    path('caderno/reunioes/<int:reuniao_id>/editar/', views.reuniao_form, name='reuniao_editar'),
    path('caderno/culturas/', views.culturas, name='culturas'),
    path('caderno/culturas/nova/', views.cultura_form, name='cultura_nova'),
    path('caderno/culturas/<int:cultura_id>/', views.cultura_form, name='cultura_editar'),
    path('caderno/responsaveis/', views.responsaveis, name='responsaveis'),
    path('caderno/responsaveis/novo/', views.responsavel_form, name='responsavel_novo'),
    path('caderno/responsaveis/<int:responsavel_id>/', views.responsavel_form, name='responsavel_editar'),
    path('caderno/previsao/', views.previsao, name='previsao_colheita'),
    path('caderno/cooperados/<int:cooperado_id>/', views.caderno_cooperado, name='caderno_cooperado'),
    path('caderno/cooperados/<int:cooperado_id>/imprimir/', views.imprimir, name='caderno_imprimir'),

    path('caderno/entregas/<int:fornecimento_id>/lotes/', views.lotes_entrega, name='lotes_entrega'),

    # Arquivos (equipe e o próprio cooperado; a view confere)
    path('caderno/arquivos/<str:tipo>/<int:objeto_id>/', views.arquivo, name='caderno_arquivo'),

    # Portal do Cooperado
    path('portal/caderno/', views.meu_caderno, name='meu_caderno'),
    path('portal/caderno/ciclos/<int:ciclo_id>/', views.meu_ciclo, name='meu_ciclo'),
    path('portal/caderno/imprimir/', views.meu_caderno_imprimir, name='meu_caderno_imprimir'),
    path('portal/pedidos/<int:fornecimento_id>/lotes/', views.meus_lotes, name='meus_lotes'),
    path('portal/caderno/campo/', views.caderno_campo, name='caderno_campo'),
    path('portal/caderno/campo/enviar/', views.caderno_enviar, name='caderno_enviar'),
    path('portal/caderno/campo/interpretar/', views.caderno_interpretar, name='caderno_interpretar'),
]
