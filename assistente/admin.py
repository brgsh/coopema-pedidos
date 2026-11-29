from django.contrib import admin

from .models import Sugestao


@admin.register(Sugestao)
class SugestaoAdmin(admin.ModelAdmin):
    list_display = ['criado_em', 'tarefa', 'usuario', 'status', 'segundos']
    list_filter = ['tarefa', 'status']
    search_fields = ['entrada']
    readonly_fields = [f.name for f in Sugestao._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


from .models import Documento  # noqa: E402


@admin.register(Documento)
class DocumentoAdmin(admin.ModelAdmin):
    list_display = ['enviado_em', 'tipo', 'nome_original', 'enviado_por', 'aplicado_em']
    list_filter = ['tipo']
    readonly_fields = [f.name for f in Documento._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
