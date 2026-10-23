"""/admin/ do Django para casos especiais. O caderno muda pelas telas, que aplicam as regras."""

from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import (Aplicacao, Ciclo, Colheita, Cultura, NotaInsumo, Ocorrencia, Operacao, OperacaoModelo,
                     ResponsavelTecnico, Reuniao)


class OperacaoModeloInline(admin.TabularInline):
    model = OperacaoModelo
    extra = 0


@admin.register(Cultura)
class CulturaAdmin(SimpleHistoryAdmin):
    list_display = ('nome', 'sigla', 'produto', 'dias_ate_colheita', 'ativa')
    inlines = [OperacaoModeloInline]


@admin.register(Ciclo)
class CicloAdmin(SimpleHistoryAdmin):
    list_display = ('__str__', 'cooperado', 'status', 'plantio_previsto', 'plantio')
    list_filter = ('status', 'cultura')
    search_fields = ('cooperado__nome',)


for modelo in (Aplicacao, Operacao, Colheita, Ocorrencia, NotaInsumo, Reuniao, ResponsavelTecnico):
    admin.site.register(modelo, SimpleHistoryAdmin)
