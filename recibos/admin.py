"""Cadastros de apoio no /admin/. Entregas, recibos e importações só mudam pelas telas (que aplicam as regras)."""

from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from simple_history.admin import SimpleHistoryAdmin

from . import servicos
from .models import (AlteracaoItem, AlteracaoSemana, DecisaoColuna, LoteSmed, NomeProduto, DocumentosSemana, Entrega, Escola, Importacao, ItemEntrega, Modalidade, ModeloRecibo,
                     NomeAlternativo, NumeracaoSemana, PrecoRede, Recibo, Rede, Rota, SequenciaRecibo, VinculoModalidade)


class VinculoInline(admin.TabularInline):
    model = VinculoModalidade
    extra = 0


class NomeInline(admin.TabularInline):
    model = NomeAlternativo
    extra = 0
    fields = ['nome', 'confirmado_por', 'confirmado_em']
    readonly_fields = ['confirmado_por', 'confirmado_em']

    def has_add_permission(self, request, obj=None):
        return False     # nome alternativo nasce da confirmação na importação (fica registrado quem confirmou)


@admin.register(Escola)
class EscolaAdmin(SimpleHistoryAdmin):
    list_display = ['nome', 'rede', 'rota_padrao', 'ativa']
    list_filter = ['rede', 'ativa', 'rota_padrao']
    search_fields = ['nome', 'nomes_alternativos__nome']
    inlines = [VinculoInline, NomeInline]


@admin.register(Modalidade)
class ModalidadeAdmin(SimpleHistoryAdmin):
    list_display = ['nome', 'rede', 'coluna_recibo', 'programa_entrega', 'rotulos_planilha', 'ordem', 'ativa']
    list_filter = ['rede']


@admin.register(Rota)
class RotaAdmin(SimpleHistoryAdmin):
    list_display = ['numero', 'nome', 'rede', 'ativa']
    list_filter = ['rede']


@admin.register(PrecoRede)
class PrecoRedeAdmin(SimpleHistoryAdmin):
    list_display = ['produto', 'rede', 'unidade', 'preco', 'inicio', 'fim']
    list_filter = ['rede']


@admin.register(DocumentosSemana)
class DocumentosSemanaAdmin(SimpleHistoryAdmin):
    list_display = ['data', 'modalidade', 'empenhos', 'notas', 'rede']
    list_filter = ['rede', 'data']


@admin.register(SequenciaRecibo)
class SequenciaAdmin(SimpleHistoryAdmin):
    list_display = ['rede', 'proximo', 'modo']


@admin.register(Rede)
class RedeAdmin(SimpleHistoryAdmin):
    list_display = ['nome', 'codigo', 'comprador', 'programa', 'ativa']


@admin.register(ModeloRecibo)
class ModeloAdmin(SimpleHistoryAdmin):
    list_display = ['nome', 'codigo', 'versao', 'rede', 'status', 'renderizador', 'vigencia_inicio', 'vigencia_fim']
    list_filter = ['rede', 'status']
    readonly_fields = ['status', 'publicado_por', 'publicado_em']
    actions = ['publicar']

    @admin.action(description='Publicar a versão selecionada (só com layout e depois da validação visual)')
    def publicar(self, request, queryset):
        for modelo in queryset:
            try:
                servicos.publicar_modelo(modelo, request.user)
                self.message_user(request, f'{modelo}: publicado.')
            except ValidationError as erro:
                self.message_user(request, f'{modelo}: {" ".join(erro.messages)}', level=messages.ERROR)


class SomenteLeitura(SimpleHistoryAdmin):
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Recibo)
class ReciboAdmin(SomenteLeitura):
    list_display = ['numero', 'escola', 'modalidade', 'data', 'status', 'modelo']
    list_filter = ['rede', 'status', 'data']


@admin.register(Entrega)
class EntregaAdmin(SomenteLeitura):
    list_display = ['data', 'escola', 'modalidade', 'rota', 'status']
    list_filter = ['rede', 'data', 'status']


@admin.register(ItemEntrega)
class ItemEntregaAdmin(SomenteLeitura):
    list_display = ['entrega', 'produto', 'quantidade_original', 'quantidade', 'motivo']


@admin.register(NumeracaoSemana)
class NumeracaoAdmin(SomenteLeitura):
    list_display = ['data', 'rede', 'inicio', 'quantidade']


@admin.register(Importacao)
class ImportacaoAdmin(SomenteLeitura):
    list_display = ['nome_original', 'rede', 'tipo', 'semana', 'status', 'criada_em']


for _modelo, _campos in ((LoteSmed, ['__str__', 'rede', 'status', 'criado_em']),
                         (DecisaoColuna, ['importacao', 'data', 'multiplicador', 'arredondamento', 'decidido_por']),
                         (NomeProduto, ['nome', 'produto', 'confirmado_por']),
                         (AlteracaoSemana, ['data', 'nome_original', 'fonte', 'criada_por']),
                         (AlteracaoItem, ['alteracao', 'tipo', 'escola', 'produto', 'status', 'decidido_por'])):
    admin.site.register(_modelo, type(f'{_modelo.__name__}Admin', (SomenteLeitura,), {'list_display': _campos}))
