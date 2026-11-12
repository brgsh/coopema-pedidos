"""/admin/ do Django para casos especiais. O financeiro muda pelas telas e pelos serviços, que aplicam as regras:
aqui o lançamento só aceita texto (descrição, contraparte, documento, observações, anexo), pelo mesmo serviço."""

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from simple_history.admin import SimpleHistoryAdmin

from . import servicos
from .models import Categoria, Conta, ItemOrcamento, LinhaExtrato, Movimento, Projeto

for modelo in (Conta, Categoria, ItemOrcamento, Projeto):
    admin.site.register(modelo, SimpleHistoryAdmin)


@admin.register(Movimento)
class MovimentoAdmin(SimpleHistoryAdmin):
    list_display = ('descricao', 'tipo', 'valor', 'data', 'data_pagamento', 'cancelado')
    list_filter = ('tipo', 'cancelado')
    search_fields = ('descricao', 'contraparte', 'documento')
    TRAVADOS = servicos.FINANCEIROS + ('data_pagamento', 'cancelado', 'motivo_cancelamento', 'origem', 'origem_id',
                                       'grupo_parcelas', 'justificativa_duplicidade', 'criado_por', 'criado_em')

    def get_readonly_fields(self, request, obj=None):
        return self.TRAVADOS

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        if not change:
            raise PermissionDenied
        dados = {c: form.cleaned_data[c] for c in form.changed_data if c in servicos.DESCRITIVOS}
        try:
            servicos.editar(obj, request.user, dados)
        except ValidationError as erro:
            self.message_user(request, ' '.join(erro.messages), level=messages.ERROR)


@admin.register(LinhaExtrato)
class LinhaExtratoAdmin(SimpleHistoryAdmin):
    """A ligação com o lançamento só nasce de "conciliar" e "criar lançamento" nas telas do extrato."""

    list_display = ('data', 'descricao', 'valor', 'conta', 'movimento', 'ignorada')
    readonly_fields = ('conta', 'data', 'descricao', 'valor', 'id_externo', 'movimento', 'importacao',
                       'excluida_em', 'excluida_por', 'reimportada_de')

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
