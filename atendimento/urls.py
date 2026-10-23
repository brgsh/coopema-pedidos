from django.urls import path

from . import views

urlpatterns = [
    # Equipe
    path('atendimento/', views.solicitacoes, name='solicitacoes'),
    path('atendimento/nova/', views.solicitacao_nova_equipe, name='solicitacao_nova_equipe'),
    path('atendimento/<int:solicitacao_id>/', views.solicitacao_detalhe, name='solicitacao_detalhe'),
    path('atendimento/avisos/', views.avisos, name='avisos'),
    path('atendimento/avisos/novo/', views.aviso_novo, name='aviso_novo'),
    path('atendimento/avisos/<int:aviso_id>/', views.aviso_detalhe, name='aviso_detalhe'),
    path('atendimento/avisos/<int:aviso_id>/acao/', views.aviso_acao, name='aviso_acao'),

    # Arquivos (equipe e cooperado; a view confere quem pode)
    path('atendimento/mensagens/<int:mensagem_id>/anexo/', views.mensagem_anexo, name='mensagem_anexo'),
    path('avisos/<int:aviso_id>/anexo/', views.aviso_anexo, name='aviso_anexo'),

    # Portal do Cooperado
    path('minhas-solicitacoes/', views.minhas_solicitacoes, name='minhas_solicitacoes'),
    path('minhas-solicitacoes/<int:solicitacao_id>/', views.minha_solicitacao, name='minha_solicitacao'),
    path('avisos/', views.meus_avisos, name='meus_avisos'),
    path('avisos/<int:aviso_id>/ciente/', views.dar_ciencia, name='dar_ciencia'),
]
