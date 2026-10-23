from django.urls import path

from . import views

urlpatterns = [
    # Equipe
    path('fornecimentos/', views.fornecimentos_lista, name='fornecimentos_lista'),
    path('fornecimentos/distribuir/', views.distribuir, name='distribuir'),
    path('fornecimentos/rateio/', views.rateio, name='rateio'),
    path('fornecimentos/compradores/', views.compradores, name='compradores'),
    path('fornecimentos/compradores/novo/', views.comprador_form, name='comprador_novo'),
    path('fornecimentos/compradores/<int:comprador_id>/', views.comprador_form, name='comprador_editar'),
    path('fornecimentos/empenhos/novo/', views.empenho_form, name='empenho_novo'),
    path('fornecimentos/empenhos/<int:empenho_id>/', views.empenho_detalhe, name='empenho_detalhe'),
    path('fornecimentos/empenhos/<int:empenho_id>/editar/', views.empenho_form, name='empenho_editar'),
    path('fornecimentos/empenhos/<int:empenho_id>/arquivo/', views.empenho_arquivo, name='empenho_arquivo'),
    path('cooperados/<int:cooperado_id>/compromissos/', views.compromissos, name='compromissos'),
    path('fornecimentos/<int:fornecimento_id>/', views.fornecimento_detalhe, name='fornecimento_detalhe'),
    path('fornecimentos/<int:fornecimento_id>/<slug:acao>/', views.fornecimento_acao, name='fornecimento_acao'),
    path('fornecimentos/notas/', views.notas_lista, name='notas_lista'),
    path('fornecimentos/notas/<int:nota_id>/', views.nota_detalhe, name='nota_detalhe'),
    path('fornecimentos/notas/<int:nota_id>/arquivo/', views.nota_arquivo, name='nota_arquivo'),
    path('fornecimentos/cotas/', views.cotas, name='cotas'),
    path('fornecimentos/extrato/<int:cooperado_id>/', views.extrato_cooperado, name='extrato_cooperado'),
    path('fornecimentos/extrato/<int:cooperado_id>/lancar/', views.lancamento_novo, name='lancamento_novo'),
    path('fornecimentos/comprovantes/<int:lancamento_id>/', views.comprovante_arquivo, name='comprovante_arquivo'),
    path('fornecimentos/tabelas/', views.tabelas_lista, name='tabelas_lista'),
    path('fornecimentos/tabelas/nova/', views.tabela_form, name='tabela_nova'),
    path('fornecimentos/tabelas/<int:tabela_id>/', views.tabela_precos, name='tabela_precos'),
    path('fornecimentos/tabelas/<int:tabela_id>/editar/', views.tabela_form, name='tabela_editar'),
    path('fornecimentos/grupos/novo/', views.grupo_form, name='grupo_novo'),
    path('fornecimentos/grupos/<int:grupo_id>/', views.grupo_form, name='grupo_editar'),
    path('fornecimentos/limites/', views.limites, name='limites'),
    path('fornecimentos/limites/programa/', views.programa_novo, name='programa_novo'),
    path('fornecimentos/limites/novo/', views.regra_form, name='regra_nova'),
    path('fornecimentos/limites/<int:regra_id>/', views.regra_form, name='regra_editar'),

    # Portal do Cooperado
    path('portal/', views.portal, name='portal'),
    path('portal/pedidos/', views.meus_fornecimentos, name='meus_fornecimentos'),
    path('portal/pedidos/<int:fornecimento_id>/responder/', views.responder, name='responder'),
    path('portal/notas/', views.minhas_notas, name='minhas_notas'),
    path('portal/extrato/', views.meu_extrato, name='meu_extrato'),
]
