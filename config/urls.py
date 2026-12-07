from django.contrib import admin
from django.urls import include, path

from trator.views import manifesto, offline, service_worker
from pedidos.offline import contexto as contexto_offline

admin.site.site_header = 'COOPEMA — Administração'
admin.site.site_title = 'COOPEMA'

urlpatterns = [
    path('api/v1/layout-visual/', include('editor_visual.urls')),
    path('api/v1/assistente/', include('assistente.api')),
    path('api/v1/gestao/', include('gerencial.api_interface')),
    path('api/v1/auditoria/', include('pedidos.api_auditoria')),
    path('api/v1/administracao/', include('pedidos.api_administracao')),
    path('api/v1/caderno/', include('caderno.api_interface')),
    path('api/v1/trator/', include('trator.api_interface')),
    path('api/v1/cooperados/', include('cooperados.api_interface')),
    path('api/v1/assembleias/', include('assembleias.api_interface')),
    path('api/v1/atendimento/', include('atendimento.api_interface')),
    path('api/v1/fornecimentos/', include('fornecimentos.api_urls')),
    path('api/v1/fiscal/', include('fiscal.api_interface')),
    path('api/v1/financeiro/', include('financeiro.api_interface')),
    path('api/v1/pedidos/', include('pedidos.api_pedidos_urls')),
    path('api/v1/recibos/', include('recibos.api_urls')),
    path('api/v1/', include('pedidos.api_urls')),
    path('_offline/contexto/', contexto_offline, name='offline_contexto'),
    # App instalável: na raiz para valer em todo o site.
    path('sw.js', service_worker, name='service_worker'),
    path('manifest.webmanifest', manifesto, name='manifesto'),
    path('offline/', offline, name='offline'),
    path('admin/', admin.site.urls),
    path('', include('cooperados.urls')),
    path('', include('fornecimentos.urls')),
    path('', include('atendimento.urls')),
    path('', include('trator.urls')),
    path('', include('caderno.urls')),
    path('', include('gerencial.urls')),
    path('', include('assistente.urls')),
    path('', include('entregas.urls')),
    path('', include('ghc.urls')),
    path('', include('protocolos.urls')),
    path('', include('assembleias.urls')),
    path('', include('financeiro.urls')),
    path('', include('fiscal.urls')),
    path('', include('recibos.urls')),
    path('', include('pedidos.urls')),
]
