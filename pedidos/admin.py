"""
/admin/ do Django: usado para cadastrar usuários, clientes e produtos.

Pedidos ficam só para consulta aqui: criar, alterar e cancelar passam pelas
telas do sistema, que aplicam as regras de saldo e prazo.
"""

from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import Chamada, Cliente, ClienteProduto, Contrato, ItemPedido, NomeProdutoComprador, Pedido, Produto


class ContratoInline(admin.TabularInline):
    model = ClienteProduto
    extra = 1
    fields = ('contrato', 'produto', 'quantidade_total', 'preco')
    autocomplete_fields = ('produto',)


@admin.register(Cliente)
class ClienteAdmin(SimpleHistoryAdmin):
    list_display = ('nome', 'usuario', 'telefone', 'ativo')
    search_fields = ('nome', 'user__username', 'telefone', 'documento')
    autocomplete_fields = ('user',)
    inlines = [ContratoInline]

    @admin.display(description='Usuário', ordering='user__username')
    def usuario(self, obj):
        return obj.user.username

    @admin.display(description='Pode entrar', boolean=True)
    def ativo(self, obj):
        return obj.user.is_active


@admin.register(Produto)
class ProdutoAdmin(SimpleHistoryAdmin):
    list_display = ('nome', 'unidade', 'preco_padrao', 'ativo')
    list_filter = ('ativo',)
    search_fields = ('nome',)


@admin.register(Chamada)
class ChamadaAdmin(SimpleHistoryAdmin):
    list_display = ('nome', 'inicio', 'fim')
    search_fields = ('nome',)


@admin.register(Contrato)
class ContratoAdmin(SimpleHistoryAdmin):
    list_display = ('__str__', 'chamada', 'inicio', 'fim')
    list_filter = ('chamada',)
    search_fields = ('numero', 'cliente__nome')
    autocomplete_fields = ('cliente',)


@admin.register(ClienteProduto)
class ClienteProdutoAdmin(SimpleHistoryAdmin):
    list_display = ('cliente', 'produto', 'contrato', 'quantidade_total', 'preco', 'consumido', 'saldo')
    list_filter = ('contrato', 'produto')
    search_fields = ('cliente__nome', 'produto__nome')
    autocomplete_fields = ('cliente', 'produto')


class ItemPedidoInline(admin.TabularInline):
    model = ItemPedido
    fields = ('produto', 'quantidade', 'preco')
    readonly_fields = fields
    extra = 0
    can_delete = False


@admin.register(Pedido)
class PedidoAdmin(SimpleHistoryAdmin):
    list_display = ('__str__', 'data', 'data_entrega', 'status', 'total')
    list_filter = ('status', 'data_entrega')
    search_fields = ('cliente__nome',)
    date_hierarchy = 'data_entrega'
    inlines = [ItemPedidoInline]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(NomeProdutoComprador)
class NomeProdutoCompradorAdmin(SimpleHistoryAdmin):
    list_display = ['origem', 'nome', 'produto', 'confirmado_por', 'confirmado_em']
    list_filter = ['origem']
    search_fields = ['nome', 'produto__nome']
