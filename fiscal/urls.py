from django.urls import path

from . import views

urlpatterns = [
    path('notas/', views.notas, name='fiscal_notas'),
    path('notas/nova/', views.nota_nova, name='fiscal_nota_nova'),
    path('notas/gerar/<slug:origem>/', views.gerar, name='fiscal_gerar'),
    path('notas/entrada/<int:cooperado_id>/', views.entrada, name='fiscal_entrada'),
    path('notas/<int:nota_id>/', views.nota, name='fiscal_nota'),
    path('notas/<int:nota_id>/xml/', views.xml, name='fiscal_xml'),
    path('notas/configuracao/', views.configuracao, name='fiscal_configuracao'),
    path('notas/regras/', views.regras, name='fiscal_regras'),
    path('notas/regras/nova/', views.regra_form, name='fiscal_regra_nova'),
    path('notas/regras/<int:regra_id>/', views.regra_form, name='fiscal_regra'),
    path('notas/produtos/', views.produtos, name='fiscal_produtos'),
    path('notas/destinatarios/', views.participantes, name='fiscal_participantes'),
    path('notas/destinatarios/novo/', views.participante_form, name='fiscal_participante_novo'),
    path('notas/destinatarios/<int:participante_id>/', views.participante_form, name='fiscal_participante'),
]
