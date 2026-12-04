from django.urls import path

from . import views

urlpatterns = [
    path('ghc/', views.painel, name='ghc_painel'),
    path('ghc/afm/<int:pk>/', views.afm, name='ghc_afm'),
    path('ghc/configuracao/', views.configuracao, name='ghc_configuracao'),
    path('ghc/retencao/<int:pk>/', views.comprovante, name='ghc_comprovante'),
]
