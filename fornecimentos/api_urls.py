from django.urls import path
from . import api as a
urlpatterns=[
 path('distribuir/',a.distribuir,name='api_fornecimentos_distribuir'),
 path('lista/',a.lista,name='api_fornecimentos_lista'),
 path('meus/',a.lista,{'meus':True},name='api_fornecimentos_meus'),
 path('detalhe/<int:pk>/',a.detalhe,name='api_fornecimentos_detalhe'),
 path('notas/',a.notas,name='api_fornecimentos_notas'),
 path('minhas-notas/',a.notas,{'meus':True},name='api_fornecimentos_minhas_notas'),
 path('notas/<int:pk>/',a.nota,name='api_fornecimentos_nota'),
 path('notas/<int:pk>/arquivo/',a.arquivo,{'tipo':'nota'},name='api_fornecimentos_nota_arquivo'),
 path('extrato/<int:pk>/',a.extrato,name='api_fornecimentos_extrato'),
 path('meu-extrato/',a.extrato,name='api_fornecimentos_meu_extrato'),
 path('comprovantes/<int:pk>/',a.arquivo,{'tipo':'comprovante'},name='api_fornecimentos_comprovante'),
 path('empenhos/<int:pk>/arquivo/',a.arquivo,{'tipo':'empenho'},name='api_fornecimentos_empenho_arquivo'),
 path('portal/',a.portal,name='api_fornecimentos_portal'),
 path('cadastros/<str:tipo>/',a.catalogo,name='api_fornecimentos_catalogo'),
 path('cadastros/<str:tipo>/<int:pk>/',a.catalogo,name='api_fornecimentos_catalogo_item'),
 path('compromissos/<int:pk>/',a.compromissos,name='api_fornecimentos_compromissos'),
 path('cotas/',a.cotas,name='api_fornecimentos_cotas'),
 path('cooperados/',a.cooperados,name='api_fornecimentos_cooperados'),
]
