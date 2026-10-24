"""/admin/ do Django para casos especiais. Encontros e atas mudam pelas telas, que aplicam as regras."""

from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import Cooperativa, Encontro, ItemPauta, Modelo, Presenca

for modelo in (Cooperativa, Modelo, Encontro, ItemPauta, Presenca):
    admin.site.register(modelo, SimpleHistoryAdmin)
