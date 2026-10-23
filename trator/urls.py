from django.urls import path

from . import views

urlpatterns = [
    # Equipe
    path('trator/', views.agenda, name='trator'),
    path('trator/servicos/', views.servicos_lista, name='servicos_trator'),
    path('trator/servicos/novo/', views.servico_novo_equipe, name='servico_trator_novo'),
    path('trator/servicos/<int:servico_id>/', views.servico_detalhe, name='servico_trator'),
    path('trator/servicos/<int:servico_id>/os/', views.ordem_do_dia, name='ordem_do_dia'),
    path('trator/os/<int:ordem_id>/', views.ordem_servico, name='ordem_servico'),
    path('trator/servicos/<int:servico_id>/executar/', views.executar, name='executar'),
    path('trator/servicos/<int:servico_id>/executar/enviar/', views.executar_enviar, name='executar_enviar'),
    path('trator/vistoria/', views.vistoria, name='vistoria'),
    path('trator/vistoria/<int:equipamento_id>/enviar/', views.vistoria_enviar, name='vistoria_enviar'),
    path('trator/vistorias/<int:vistoria_id>/foto/<str:qual>/', views.vistoria_foto, name='vistoria_foto'),
    path('trator/checklist/', views.checklist, name='trator_checklist'),
    path('trator/checklist/<int:pergunta_id>/', views.checklist, name='trator_pergunta'),
    path('trator/equipamentos/', views.equipamentos, name='equipamentos'),
    path('trator/equipamentos/novo/', views.equipamento_form, name='equipamento_novo'),
    path('trator/equipamentos/<int:equipamento_id>/', views.equipamento_detalhe, name='equipamento'),
    path('trator/equipamentos/<int:equipamento_id>/editar/', views.equipamento_form, name='equipamento_editar'),
    path('trator/precos/', views.precos, name='trator_precos'),
    path('trator/precos/<int:tipo_id>/', views.precos, name='trator_preco_editar'),

    # Equipe e o próprio cooperado (a view confere)
    path('trator/servicos/<int:servico_id>/foto/', views.servico_foto, name='servico_trator_foto'),
    path('trator/servicos/<int:servico_id>/comprovante/', views.comprovante, name='servico_trator_comprovante'),
    path('trator/os/<int:ordem_id>/imprimir/', views.ordem_imprimir, name='ordem_imprimir'),
    path('trator/registros/<int:registro_id>/foto/<str:qual>/', views.registro_foto, name='registro_foto'),

    # Portal do Cooperado
    path('portal/trator/', views.meus_servicos, name='meus_servicos'),
    path('portal/trator/<int:servico_id>/', views.meu_servico, name='meu_servico'),
]
