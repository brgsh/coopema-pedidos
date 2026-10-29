from django.urls import path

from . import views

urlpatterns = [
    path('financeiro/', views.painel, name='financeiro'),
    path('financeiro/lancamentos/', views.lancamentos, name='lancamentos'),
    path('financeiro/lancamentos/novo/', views.lancamento_form, name='lancamento_novo'),
    path('financeiro/lancamentos/<int:movimento_id>/', views.lancamento_form, name='lancamento_editar'),
    path('financeiro/lancamentos/<int:movimento_id>/<slug:acao>/', views.lancamento_acao, name='lancamento_acao'),
    path('financeiro/contas/', views.contas, name='contas_financeiras'),
    path('financeiro/contas/nova/', views.conta_form, name='conta_nova'),
    path('financeiro/contas/<int:conta_id>/', views.conta_form, name='conta_editar'),
    path('financeiro/categorias/nova/', views.categoria_form, name='categoria_nova'),
    path('financeiro/categorias/<int:categoria_id>/', views.categoria_form, name='categoria_editar'),
    path('financeiro/extrato/', views.extrato_banco, name='extrato_banco'),
    path('financeiro/extrato/<int:linha_id>/<slug:acao>/', views.extrato_acao, name='extrato_acao'),
    path('financeiro/repasses/', views.trazer_repasses, name='trazer_repasses'),
    path('financeiro/resultado/', views.resultado, name='resultado'),
    path('financeiro/sobras/', views.sobras, name='sobras'),
    path('financeiro/sobras/<int:ano>/<slug:acao>/', views.sobras_acao, name='sobras_acao'),
    path('financeiro/fluxo/', views.fluxo, name='fluxo'),
    path('financeiro/orcamento/', views.orcamento, name='orcamento'),
    path('financeiro/projecao/', views.projecao, name='projecao'),
    path('financeiro/viabilidade/', views.projetos, name='projetos'),
    path('financeiro/viabilidade/novo/', views.projeto_form, name='projeto_novo'),
    path('financeiro/viabilidade/<int:projeto_id>/', views.projeto, name='projeto'),
    path('financeiro/viabilidade/<int:projeto_id>/editar/', views.projeto_form, name='projeto_editar'),
    path('financeiro/exportar/', views.exportar, name='exportar_financeiro'),
]
