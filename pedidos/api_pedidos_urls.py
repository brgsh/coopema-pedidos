from django.urls import path
from . import api_pedidos as a
urlpatterns=[
 path('escola/',a.escola_painel,name='api_pedidos_escola'),
 path('escola/historico/',a.escola_historico,name='api_pedidos_escola_historico'),
 path('pedidos/<int:pk>/',a.detalhe,name='api_pedidos_detalhe'),
 path('pedidos/<int:pk>/comprovante.pdf',a.comprovante,name='api_pedidos_comprovante'),
 path('pedidos/<int:pk>/af/arquivo/',a.af_download,name='api_pedidos_af'),
 path('contratos/<int:pk>/arquivo/',a.contrato_download,name='api_pedidos_contrato_arquivo'),
 path('equipe/',a.equipe_painel,name='api_pedidos_equipe'),
 path('equipe/clientes/<int:pk>/pedido/',a.equipe_cliente,name='api_pedidos_equipe_cliente'),
 path('equipe/clientes/<int:pk>/historico/',a.equipe_historico,name='api_pedidos_equipe_historico'),
 path('equipe/relatorio.xlsx',a.relatorio,name='api_pedidos_relatorio'),
 path('equipe/clientes/<int:pk>/relatorio.xlsx',a.relatorio,name='api_pedidos_relatorio_cliente'),
 path('equipe/guias.pdf',a.guias,name='api_pedidos_guias'),
 path('equipe/pedidos/<int:pk>/guia.pdf',a.guias,name='api_pedidos_guia'),
 path('auditoria/',a.auditoria,name='api_pedidos_auditoria'),
 path('cadastros/<str:tipo>/',a.catalogo,name='api_pedidos_catalogo'),
 path('cadastros/<str:tipo>/<int:pk>/',a.catalogo,name='api_pedidos_catalogo_item'),
 path('credenciais/',a.credenciais,name='api_pedidos_credenciais'),
 path('chamadas/<int:pk>/planilha.xlsx',a.planilha_download,name='api_pedidos_planilha'),
]
