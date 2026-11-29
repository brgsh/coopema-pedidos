from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import EntregaEscola, Entregador, Ocorrencia, PagamentoEntregador, Parada, Rota, Viagem

for modelo in (Entregador, Rota, Parada, Viagem, EntregaEscola, Ocorrencia, PagamentoEntregador):
    admin.site.register(modelo, SimpleHistoryAdmin)
