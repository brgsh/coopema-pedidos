"""/admin/ do Django para casos especiais. Serviços mudam pelas telas, que aplicam as regras e o motivo."""

from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import (Configuracao, Equipamento, Manutencao, OrdemServico, PerguntaChecklist, Registro, Servico,
                     TipoServico, Vistoria)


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


class RegistroInline(admin.TabularInline):
    model = Registro
    extra = 0
    fields = ('etapa', 'em', 'usuario', 'horimetro', 'latitude', 'longitude', 'alerta')
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(OrdemServico)
class OrdemServicoAdmin(SimpleHistoryAdmin):
    list_display = ('__str__', 'data', 'status')
    list_filter = ('status',)
    inlines = [RegistroInline]

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(PerguntaChecklist)
class PerguntaAdmin(SimpleHistoryAdmin):
    list_display = ('texto', 'tipo', 'na_saida', 'no_inicio', 'no_fim', 'bloqueia', 'ativa')


@admin.register(Vistoria)
class VistoriaAdmin(SimpleHistoryAdmin):
    list_display = ('__str__', 'usuario', 'reprovada', 'alerta')
    list_filter = ('reprovada', 'equipamento')

    def has_change_permission(self, request, obj=None):
        return False
