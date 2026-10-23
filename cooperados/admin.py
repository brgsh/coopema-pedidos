"""/admin/ do Django para casos especiais. O dia a dia é pelas telas de Cooperados."""

from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import Cooperado, DocumentoCooperado, Propriedade, Representante, Talhao, UnidadeProdutiva, VinculoUnidade


class VinculoInline(admin.TabularInline):
    model = VinculoUnidade
    extra = 0
    autocomplete_fields = ('unidade', 'cooperado')


@admin.register(Cooperado)
class CooperadoAdmin(SimpleHistoryAdmin):
    list_display = ('nome', 'cpf', 'matricula', 'situacao')
    list_filter = ('situacao',)
    search_fields = ('nome', 'cpf', 'matricula', 'codigo_ms2')
    autocomplete_fields = ('user',)
    inlines = [VinculoInline]


@admin.register(UnidadeProdutiva)
class UnidadeAdmin(SimpleHistoryAdmin):
    list_display = ('nome', 'caf_numero', 'caf_validade', 'municipio')
    search_fields = ('nome', 'caf_numero')
    inlines = [VinculoInline]


@admin.register(Propriedade)
class PropriedadeAdmin(SimpleHistoryAdmin):
    list_display = ('nome', 'unidade', 'area_ha', 'condicao')
    search_fields = ('nome', 'unidade__nome')


admin.site.register([Talhao, Representante, DocumentoCooperado], SimpleHistoryAdmin)
