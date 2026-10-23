from django.urls import path

from . import views

urlpatterns = [
    # Equipe
    path('trator/', views.agenda, name='trator'),
    path('trator/servicos/', views.servicos_lista, name='servicos_trator'),
    path('trator/servicos/novo/', views.servico_novo_equipe, name='servico_trator_novo'),
    path('trator/servicos/<int:servico_id>/', views.servico_detalhe, name='servico_trator'),
    path('trator/equipamentos/', views.equipamentos, name='equipamentos'),
    path('trator/equipamentos/novo/', views.equipamento_form, name='equipamento_novo'),
    path('trator/equipamentos/<int:equipamento_id>/', views.equipamento_detalhe, name='equipamento'),
    path('trator/equipamentos/<int:equipamento_id>/editar/', views.equipamento_form, name='equipamento_editar'),
    path('trator/precos/', views.precos, name='trator_precos'),
    path('trator/precos/<int:tipo_id>/', views.precos, name='trator_preco_editar'),

    # Equipe e o próprio cooperado (a view confere)
    path('trator/servicos/<int:servico_id>/foto/', views.servico_foto, name='servico_trator_foto'),
    path('trator/servicos/<int:servico_id>/comprovante/', views.comprovante, name='servico_trator_comprovante'),

    # Portal do Cooperado
    path('portal/trator/', views.meus_servicos, name='meus_servicos'),
    path('portal/trator/<int:servico_id>/', views.meu_servico, name='meu_servico'),
]
