from django.urls import path

from . import views

urlpatterns = [
    path('', views.inicio, name='inicio'),
    path('login/', views.LoginView.as_view(), name='login'),
    path('logout/', views.logout_view, name='logout'),

    # Cliente
    path('painel/', views.painel, name='painel'),
    path('historico/', views.historico, name='historico'),
    path('cancelar/<int:pedido_id>/', views.cancelar_pedido, name='cancelar_pedido'),
    path('recibo/<int:pedido_id>/pdf/', views.recibo_pdf, name='recibo_pdf'),

    # Admin
    path('admin-painel/', views.admin_painel, name='admin_painel'),
    path('admin-clientes/', views.listar_clientes, name='listar_clientes'),
    path('admin-clientes/<int:cliente_id>/produtos/', views.gerenciar_produtos_cliente, name='gerenciar_produtos_cliente'),
    path('admin-clientes/<int:cliente_id>/pedidos/', views.admin_pedidos_cliente, name='admin_pedidos_cliente'),
    path('admin-clientes/<int:cliente_id>/novo-pedido/', views.admin_novo_pedido, name='admin_novo_pedido'),
    path('admin-clientes/<int:cliente_id>/relatorio/', views.relatorio_cliente_xlsx, name='relatorio_cliente_xlsx'),
    path('admin-cancelar/<int:pedido_id>/', views.admin_cancelar_pedido, name='admin_cancelar_pedido'),
    path('admin-auditoria/', views.auditoria, name='auditoria'),
    path('relatorio/geral/', views.relatorio_geral_xlsx, name='relatorio_geral_xlsx'),
]
