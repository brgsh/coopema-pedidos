from django.urls import path
from . import api_interface as api
from . import api_rotina

urlpatterns = [
    path('rotina/',api_rotina.rotina),
    path('cadastros/',api_rotina.catalogo),
    path('contexto/', api.contexto, name='api_contexto'),
    path('auth/login/', api.entrar, name='api_login'),
    path('auth/logout/', api.sair, name='api_logout'),
    path('auth/senha/', api.senha, name='api_senha'),
    path('recibos/', api.recibos, name='api_recibos'),
    path('recibos/previa.pdf', api.previa, name='api_recibos_previa'),
    path('recibos/<int:recibo_id>/pdf/', api.reimprimir, name='api_recibos_pdf'),
    path('recibos/emitir/', api.emitir, name='api_recibos_emitir'),
]
