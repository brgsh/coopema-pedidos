from django.contrib import admin
from django.urls import include, path

admin.site.site_header = 'COOPEMA — Administração'
admin.site.site_title = 'COOPEMA'

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('cooperados.urls')),
    path('', include('fornecimentos.urls')),
    path('', include('atendimento.urls')),
    path('', include('trator.urls')),
    path('', include('pedidos.urls')),
]
