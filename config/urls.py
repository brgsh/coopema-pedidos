from django.contrib import admin
from django.urls import include, path

from trator.views import service_worker

admin.site.site_header = 'COOPEMA — Administração'
admin.site.site_title = 'COOPEMA'

urlpatterns = [
    # Na raiz para valer em todo o site (a tela de execução do trator abre sem internet).
    path('sw.js', service_worker, name='service_worker'),
    path('admin/', admin.site.urls),
    path('', include('cooperados.urls')),
    path('', include('fornecimentos.urls')),
    path('', include('atendimento.urls')),
    path('', include('trator.urls')),
    path('', include('pedidos.urls')),
]
