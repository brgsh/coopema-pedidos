from django.urls import path

from . import views, views_associados as associados, views_capital as capital

urlpatterns = [
    # Equipe
    path('cooperados/', views.cooperados_lista, name='cooperados_lista'),
    path('cooperados/novo/', views.cooperado_form, name='cooperado_novo'),
    path('cooperados/importar/', views.importar, name='cooperados_importar'),
    path('cooperados/importar/modelo.xlsx', views.planilha_modelo, name='cooperados_modelo'),
    path('cooperados/<int:cooperado_id>/', views.cooperado_form, name='cooperado_editar'),
    path('cooperados/<int:cooperado_id>/criar-acesso/', views.cooperado_criar_acesso, name='cooperado_criar_acesso'),
    path('cooperados/<int:cooperado_id>/nova-senha/', views.cooperado_nova_senha, name='cooperado_nova_senha'),
    path('cooperados/<int:cooperado_id>/acesso/', views.cooperado_acesso, name='cooperado_acesso'),
    path('cooperados/<int:cooperado_id>/unidade/', views.cooperado_vincular, name='cooperado_vincular'),
    path('cooperados/<int:cooperado_id>/representantes/', views.representante_novo, name='representante_novo'),
    path('cooperados/<int:cooperado_id>/documentos/', views.documento_novo, name='documento_novo'),
    path('cooperados/vinculos/<int:vinculo_id>/remover/', views.vinculo_remover, name='vinculo_remover'),
    path('cooperados/representantes/<int:representante_id>/remover/', views.representante_remover,
         name='representante_remover'),
    path('cooperados/documentos/<int:documento_id>/arquivo/', views.documento_arquivo, name='documento_arquivo'),

    path('unidades/', views.unidades_lista, name='unidades_lista'),
    path('unidades/<int:unidade_id>/', views.unidade_form, name='unidade_editar'),
    path('unidades/<int:unidade_id>/propriedades/', views.propriedade_nova, name='propriedade_nova'),
    path('propriedades/<int:propriedade_id>/', views.propriedade_form, name='propriedade_editar'),
    path('propriedades/<int:propriedade_id>/talhoes/', views.talhao_novo, name='talhao_novo'),
    path('talhoes/<int:talhao_id>/ativo/', views.talhao_ativo, name='talhao_ativo'),

    # Setores, admissão e desligamento (Estatuto, art. 3º a 15)
    path('setores/', associados.setores_lista, name='setores_lista'),
    path('setores/novo/', associados.setor_form, name='setor_novo'),
    path('setores/<int:setor_id>/', associados.setor_form, name='setor_editar'),
    path('admissoes/', associados.admissoes_lista, name='admissoes_lista'),
    path('admissoes/nova/', associados.admissao_nova, name='admissao_nova'),
    path('admissoes/<int:admissao_id>/<str:acao>/', associados.admissao_acao, name='admissao_acao'),
    path('desligamentos/', associados.desligamentos_lista, name='desligamentos_lista'),
    path('desligamentos/novo/', associados.desligamento_novo, name='desligamento_novo'),
    path('desligamentos/<int:desligamento_id>/<str:acao>/', associados.desligamento_acao, name='desligamento_acao'),

    # Capital social e Livro de Matrícula (Estatuto, art. 16 e 47)
    path('capital/', capital.painel, name='capital_painel'),
    path('capital/livro-de-matricula/', capital.livro, name='livro_de_matricula'),
    path('capital/chamada/', capital.chamada, name='capital_chamada'),
    path('capital/parcelas/<int:parcela_id>/receber/', capital.receber, name='capital_receber'),
    path('capital/<int:cooperado_id>/', capital.socio, name='capital_socio'),
    path('capital/<int:cooperado_id>/subscrever/', capital.subscrever, name='capital_subscrever'),
    path('capital/<int:cooperado_id>/transferir/', capital.transferir, name='capital_transferir'),
    path('capital/parcelas/<int:parcela_id>/pagar-restituicao/', capital.pagar_restituicao, name='capital_pagar_restituicao'),
    path('capital/<int:cooperado_id>/programar/', capital.programar, name='capital_programar'),
    path('capital/<int:cooperado_id>/restituir/', capital.restituir, name='capital_restituir'),

    # Portal do Cooperado
    path('meu-cadastro/', views.meu_cadastro, name='meu_cadastro'),
]
