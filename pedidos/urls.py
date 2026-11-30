from django.urls import path
from django.views.generic import RedirectView

from . import cadastros, views

from . import views_auditoria
from . import views_conselhos, views_estado, views_nomes

urlpatterns = [
    path('admin-auditoria/<str:app>/<str:modelo>/<int:history_id>/', views_auditoria.detalhe, name='auditoria_detalhe'),
    path('', views.inicio, name='inicio'),
    path('login/', views.LoginView.as_view(), name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('minha-senha/', views.TrocarSenhaView.as_view(), name='trocar_senha'),

    # Cliente
    path('painel/', views.painel, name='painel'),
    path('historico/', views.historico, name='historico'),
    path('cancelar/<int:pedido_id>/', views.cancelar_pedido, name='cancelar_pedido'),
    path('recibo/<int:pedido_id>/pdf/', views.recibo_pdf, name='recibo_pdf'),
    path('pedido/<int:pedido_id>/af/', views.pedido_af, name='pedido_af'),
    path('pedido/<int:pedido_id>/af/arquivo/', views.af_arquivo, name='af_arquivo'),
    path('contrato/<int:contrato_id>/arquivo/', views.contrato_arquivo, name='contrato_arquivo'),

    # Admin — pedidos e relatórios
    path('admin-painel/', views.admin_painel, name='admin_painel'),
    path('admin-clientes/<int:cliente_id>/pedidos/', views.admin_pedidos_cliente, name='admin_pedidos_cliente'),
    path('admin-clientes/<int:cliente_id>/novo-pedido/', views.admin_novo_pedido, name='admin_novo_pedido'),
    path('admin-clientes/<int:cliente_id>/relatorio/', views.relatorio_cliente_xlsx, name='relatorio_cliente_xlsx'),
    path('admin-cancelar/<int:pedido_id>/', views.admin_cancelar_pedido, name='admin_cancelar_pedido'),
    path('admin-auditoria/', views.auditoria, name='auditoria'),
    path('relatorio/geral/', views.relatorio_geral_xlsx, name='relatorio_geral_xlsx'),
    path('guias/', views.guias_entrega, name='guias_entrega'),
    path('guias/pedido/<int:pedido_id>/', views.guia_pedido, name='guia_pedido'),

    # Admin — cadastros
    path('cadastros/', RedirectView.as_view(pattern_name='clientes_lista'), name='cadastros'),
    path('cadastros/clientes/', cadastros.clientes_lista, name='clientes_lista'),
    path('cadastros/clientes/novo/', cadastros.cliente_form, name='cliente_novo'),
    path('cadastros/clientes/<int:cliente_id>/', cadastros.cliente_form, name='cliente_editar'),
    path('cadastros/clientes/<int:cliente_id>/nova-senha/', cadastros.cliente_nova_senha, name='cliente_nova_senha'),
    path('cadastros/clientes/<int:cliente_id>/acesso/', cadastros.cliente_acesso, name='cliente_acesso'),
    path('cadastros/produtos/', cadastros.produtos_lista, name='produtos_lista'),
    path('cadastros/produtos/novo/', cadastros.produto_form, name='produto_novo'),
    path('cadastros/produtos/<int:produto_id>/', cadastros.produto_form, name='produto_editar'),
    path('cadastros/equipe/', cadastros.equipe_lista, name='equipe_lista'),
    path('cadastros/equipe/novo/', cadastros.equipe_form, name='equipe_novo'),
    path('cadastros/equipe/<int:user_id>/', cadastros.equipe_form, name='equipe_editar'),
    path('cadastros/equipe/<int:user_id>/nova-senha/', cadastros.equipe_nova_senha, name='equipe_nova_senha'),
    path('cadastros/equipe/<int:user_id>/acesso/', cadastros.equipe_acesso, name='equipe_acesso'),
    path('cadastros/acesso-criado/', cadastros.credenciais, name='credenciais'),
    path('cadastros/contratos/', cadastros.contratos_lista, name='contratos_lista'),
    path('cadastros/contratos/novo/', cadastros.contrato_form, name='contrato_novo'),
    path('cadastros/contratos/<int:contrato_id>/', cadastros.contrato_detalhe, name='contrato_detalhe'),
    path('cadastros/contratos/<int:contrato_id>/editar/', cadastros.contrato_form, name='contrato_editar'),
    path('cadastros/chamadas/nova/', cadastros.chamada_form, name='chamada_nova'),
    path('cadastros/chamadas/<int:chamada_id>/', cadastros.chamada_detalhe, name='chamada_detalhe'),
    path('cadastros/chamadas/<int:chamada_id>/editar/', cadastros.chamada_form, name='chamada_editar'),
    path('cadastros/chamadas/<int:chamada_id>/colegios/', cadastros.chamada_adicionar, name='chamada_adicionar'),
    path('cadastros/chamadas/<int:chamada_id>/precos/', cadastros.chamada_precos, name='chamada_precos'),
    path('cadastros/chamadas/<int:chamada_id>/planilha/', cadastros.chamada_planilha, name='chamada_planilha'),
    path('cadastros/chamadas/<int:chamada_id>/importar/', cadastros.chamada_importar, name='chamada_importar'),
    path('documentos-estado/', views_estado.documentos_estado, name='documentos_estado'),
    path('nomes-de-produto/', views_nomes.nomes_produto, name='nomes_produto'),
    path('conselhos/', views_conselhos.conselhos, name='conselhos'),
]
