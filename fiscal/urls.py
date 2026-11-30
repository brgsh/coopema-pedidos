from django.urls import path

from . import views, views_smed

urlpatterns = [
    path('notas/', views.notas, name='fiscal_notas'),
    path('notas/nova/', views.nota_nova, name='fiscal_nota_nova'),
    path('notas/gerar/<slug:origem>/', views.gerar, name='fiscal_gerar'),
    path('notas/entrada/<int:cooperado_id>/', views.entrada, name='fiscal_entrada'),
    path('notas/<int:nota_id>/', views.nota, name='fiscal_nota'),
    path('notas/<int:nota_id>/xml/', views.xml, name='fiscal_xml'),
    path('notas/<int:nota_id>/xml/<slug:qual>/', views.xml, name='fiscal_xml_de'),
    path('notas/<int:nota_id>/cce/<int:sequencia>/xml/', views.xml, name='fiscal_xml_cce'),
    path('notas/<int:nota_id>/danfe.pdf', views.danfe, name='fiscal_danfe'),
    path('notas/testar-conexao/', views.testar_conexao, name='fiscal_testar_conexao'),
    path('notas/contingencia/', views.contingencia, name='fiscal_contingencia'),
    path('notas/inutilizacoes/', views.inutilizacoes, name='fiscal_inutilizacoes'),
    path('notas/inutilizacoes/<int:inutilizacao_id>/xml/', views.xml_inutilizacao, name='fiscal_xml_inutilizacao'),
    path('notas/cadastros/', views.cadastros, name='fiscal_cadastros'),
    path('notas/empenho/', views.nota_do_empenho, name='fiscal_nota_empenho'),
    path('nota-da-smed/', views_smed.nota_da_smed, name='fiscal_nota_smed'),
    path('nota-dos-pedidos/', views_smed.nota_dos_pedidos, name='fiscal_nota_pedidos'),
    path('notas/programas/', views.programas, name='fiscal_programas'),
    path('notas/configuracao/', views.configuracao, name='fiscal_configuracao'),
    path('notas/regras/', views.regras, name='fiscal_regras'),
    path('notas/regras/nova/', views.regra_form, name='fiscal_regra_nova'),
    path('notas/regras/<int:regra_id>/', views.regra_form, name='fiscal_regra'),
    path('notas/produtos/', views.produtos, name='fiscal_produtos'),
    path('notas/destinatarios/', views.participantes, name='fiscal_participantes'),
    path('notas/destinatarios/novo/', views.participante_form, name='fiscal_participante_novo'),
    path('notas/destinatarios/<int:participante_id>/', views.participante_form, name='fiscal_participante'),
]
