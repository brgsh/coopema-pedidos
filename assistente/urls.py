from django.urls import path

from . import views

urlpatterns = [path('assistente/uso/', views.uso, name='assistente_uso')]
