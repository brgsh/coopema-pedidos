from django.urls import path

from . import views

urlpatterns = [
    path('assembleias/', views.encontros, name='encontros'),
    path('assembleias/novo/', views.encontro_novo, name='encontro_novo'),
    path('assembleias/<int:encontro_id>/', views.encontro, name='encontro'),
    path('assembleias/<int:encontro_id>/edital/', views.imprimir_edital, name='encontro_edital'),
    path('assembleias/<int:encontro_id>/ata/', views.imprimir_ata, name='encontro_ata'),
    path('assembleias/<int:encontro_id>/presenca/', views.imprimir_presenca, name='encontro_presenca'),
    path('assembleias/<int:encontro_id>/ata-assinada/', views.ata_arquivo, name='encontro_ata_arquivo'),
    path('assembleias/cooperativa/', views.cooperativa, name='assembleias_cooperativa'),
    path('assembleias/livros/', views.livros, name='assembleias_livros'),
    path('assembleias/livros/novo/', views.livro_form, name='assembleias_livro_novo'),
    path('assembleias/livros/<int:livro_id>/', views.livro_form, name='assembleias_livro'),
    path('assembleias/modelos/', views.modelos, name='assembleias_modelos'),
    path('assembleias/modelos/<int:modelo_id>/', views.modelo_form, name='assembleias_modelo'),
]
