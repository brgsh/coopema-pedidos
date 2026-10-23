"""/admin/ do Django para casos especiais. Solicitações e avisos mudam pelas telas, que aplicam as regras."""

from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import Aviso, Ciencia, Mensagem, Solicitacao


class MensagemInline(admin.TabularInline):
    model = Mensagem
    extra = 0
    fields = ('criada_em', 'autor', 'interna', 'status_novo', 'texto')
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Solicitacao)
class SolicitacaoAdmin(SimpleHistoryAdmin):
    list_display = ('__str__', 'cooperado', 'categoria', 'status', 'prioridade', 'atualizada_em')
    list_filter = ('status', 'categoria', 'prioridade')
    search_fields = ('cooperado__nome', 'assunto')
    inlines = [MensagemInline]


@admin.register(Aviso)
class AvisoAdmin(SimpleHistoryAdmin):
    list_display = ('titulo', 'tipo', 'grupo', 'publicado_em', 'retirado_em')
    list_filter = ('tipo',)


@admin.register(Ciencia)
class CienciaAdmin(SimpleHistoryAdmin):
    list_display = ('aviso', 'cooperado', 'em', 'usuario')
    list_filter = ('aviso',)
