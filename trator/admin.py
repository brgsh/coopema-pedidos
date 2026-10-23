"""/admin/ do Django para casos especiais. Serviços mudam pelas telas, que aplicam as regras e o motivo."""

from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import Configuracao, Equipamento, Manutencao, Servico, TipoServico


@admin.register(Servico)
class ServicoAdmin(SimpleHistoryAdmin):
    list_display = ('__str__', 'cooperado', 'status', 'cobranca', 'data_agendada', 'executado_em')
    list_filter = ('status', 'cobranca', 'tipo', 'trator')
    search_fields = ('cooperado__nome',)

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Equipamento)
class EquipamentoAdmin(SimpleHistoryAdmin):
    list_display = ('nome', 'tipo', 'identificacao', 'horimetro', 'ativo')


@admin.register(Manutencao)
class ManutencaoAdmin(SimpleHistoryAdmin):
    list_display = ('__str__', 'fim', 'horimetro', 'custo')
    list_filter = ('tipo', 'equipamento')


admin.site.register(TipoServico, SimpleHistoryAdmin)
admin.site.register(Configuracao, SimpleHistoryAdmin)
