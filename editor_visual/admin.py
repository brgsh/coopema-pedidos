from django.contrib import admin
from .models import TelaPerfil,Publicacao
class HistoricoSomenteLeitura(admin.ModelAdmin):
    actions=None
    def has_add_permission(self,request):return False
    def has_change_permission(self,request,obj=None):return False
    def has_delete_permission(self,request,obj=None):return False
    def has_view_permission(self,request,obj=None):
        from pedidos.perfis import pode
        return pode(request.user,'layout.editar')
@admin.register(TelaPerfil)
class TelaAdmin(HistoricoSomenteLeitura):
    list_display=('tela','perfil','revisao','publicada','editado_por','editado_em')
    list_filter=('perfil',)
@admin.register(Publicacao)
class PublicacaoAdmin(HistoricoSomenteLeitura):
    list_display=('tela_perfil','numero','acao','autor_nome','criada_em')
