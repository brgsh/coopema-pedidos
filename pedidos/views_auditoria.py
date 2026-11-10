from django.shortcuts import render
from .perfis import requer
from . import consulta_auditoria as consulta
@requer('auditoria')
def lista(request):
 r=consulta.buscar(request)
 if request.GET.get('formato')=='csv':return consulta.exportar(request,r)
 return render(request,'pedidos/auditoria.html',r)
@requer('auditoria')
def detalhe(request,app,modelo,history_id):
 return render(request,'pedidos/auditoria_detalhe.html',{'evento':consulta.registro(request,app,modelo,history_id)})
