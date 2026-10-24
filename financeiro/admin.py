"""/admin/ do Django para casos especiais. O financeiro muda pelas telas, que aplicam as regras."""

from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import Categoria, Conta, ItemOrcamento, LinhaExtrato, Movimento, Projeto

for modelo in (Conta, Categoria, Movimento, LinhaExtrato, ItemOrcamento, Projeto):
    admin.site.register(modelo, SimpleHistoryAdmin)
