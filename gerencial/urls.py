from django.urls import path

from . import views

urlpatterns = [
    path('gestao/', views.visao_geral, name='visao_geral'),
    path('gestao/numeros/', views.numeros, name='gestao_numeros'),
]
