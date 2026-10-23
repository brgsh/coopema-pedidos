"""/admin/ do Django para casos especiais. Fornecimentos mudam pelas telas, que aplicam as regras e o motivo."""

from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import (Comprador, Compromisso, Empenho, Fornecimento, ItemProgramado, Lancamento, NotaFiscal, PrecoProduto,
                     Programa, RegraLimite, TabelaPreco)


@admin.register(Fornecimento)
class FornecimentoAdmin(SimpleHistoryAdmin):
    list_display = ('pk', 'data_entrega', 'cooperado', 'produto', 'status', 'quantidade_solicitada')
    list_filter = ('status', 'programa', 'origem')
    search_fields = ('cooperado__nome', 'produto__nome')

    def has_change_permission(self, request, obj=None):
        return False


class PrecoInline(admin.TabularInline):
    model = PrecoProduto
    extra = 0
    autocomplete_fields = ('produto',)


@admin.register(TabelaPreco)
class TabelaAdmin(SimpleHistoryAdmin):
    list_display = ('nome', 'grupo', 'inicio', 'fim', 'taxa')
    inlines = [PrecoInline]


admin.site.register([Programa, RegraLimite, NotaFiscal, Lancamento, Compromisso, Comprador, Empenho, ItemProgramado],
                    SimpleHistoryAdmin)
