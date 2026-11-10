from django.urls import path
from . import api
urlpatterns=[path('inicio/',api.atual,name='layout_inicio'),path('editor/',api.consultar,name='editor_consultar'),path('editor/salvar/',api.salvar,name='editor_salvar'),path('editor/publicar/',api.publicar,name='editor_publicar'),path('editor/reverter/',api.reverter,name='editor_reverter'),path('editor/padrao/',api.restaurar_padrao,name='editor_padrao')]
