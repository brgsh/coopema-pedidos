from pathlib import Path
from django.conf import settings
from django.http import JsonResponse,FileResponse,Http404
from django.core.exceptions import PermissionDenied,ValidationError
from django.db.models.deletion import ProtectedError
from django.db import models
from django.urls import path
from django.contrib import admin
from django.core.paginator import Paginator,InvalidPage
from simple_history.admin import SimpleHistoryAdmin
from .api_interface import contrato,corpo
from . import administracao as servico
from .seguranca_dados import sensivel

def entrada(request):
 if request.method=='POST' and request.content_type=='application/json':
  from django.http import QueryDict
  q=QueryDict(mutable=True)
  for k,v in corpo(request).items():
   if isinstance(v,list) and k=='selecionados':q.setlist(k,[str(x) for x in v])
   elif v is None:q[k]=''
   elif isinstance(v,bool):q[k]='on' if v else ''
   elif type(v) in (str,int,float):q[k]=str(v)
   else:raise ValidationError('Envie campos simples ou a seleção de registros.')
  _=request.FILES
  request.POST=q

def resposta(value):return JsonResponse(value,json_dumps_params={'ensure_ascii':False})
@contrato()
def catalogo(request):return resposta(servico.catalogo(request))
@contrato(metodo=('GET','POST'))
def cadastro(request,app,nome,pk=None,novo=False):
 entrada(request)
 if request.method=='POST':
  if request.POST.get('acao')!='salvar':raise PermissionDenied
  return resposta(servico.salvar(request,app,nome,pk))
 return resposta(servico.consultar(request,app,nome,pk,novo))
@contrato(metodo=('GET','POST'))
def lote(request,app,nome,pk=None):
 entrada(request)
 if request.method=='POST' and request.POST.get('acao')=='executar_lote':return resposta(servico.executar_lote(request,app,nome))
 if pk is not None:return resposta(servico.preparar(request,app,nome,[pk],'excluir_lote'))
 if request.method!='POST' or request.POST.get('acao')!='preparar_lote':raise PermissionDenied
 ids=request.POST.getlist('selecionados')
 if any(not x.isascii() or not x.isdigit() for x in ids):raise ValidationError('Seleção inválida.')
 return resposta(servico.preparar(request,app,nome,[int(x) for x in ids],request.POST.get('operacao')))
@contrato()
def historico(request,app,nome,pk):
 removido=False
 try:m,a,obj=servico.obter(request,app,nome,pk)
 except Http404:
  # A deleted record can be read using its existing native history permission.
  # A hidden live record, or a custom queryset whose historical scope is unknown, stays inaccessible.
  servico.staff(request);entry=servico.registrados().get(app+'.'+nome)
  if not entry or app+'.'+nome not in servico.FORMULARIOS|servico.CONSULTAS:raise Http404
  m,a=entry
  if m._base_manager.filter(pk=pk).exists() or type(a).get_queryset is not admin.ModelAdmin.get_queryset or not hasattr(m,'history'):raise Http404
  reg=m.history.filter(**{m._meta.pk.attname:pk}).first()
  if not reg:raise Http404
  obj=reg.instance;removido=True
  if not a.has_view_or_change_permission(request,obj):raise PermissionDenied
 if isinstance(a,SimpleHistoryAdmin) and not a.has_view_history_or_change_history_permission(request,obj):raise PermissionDenied
 q=obj.history.select_related('history_user') if hasattr(obj,'history') else []
 if isinstance(a,SimpleHistoryAdmin):q=a.get_history_queryset(request,obj.history,m._meta.pk.attname,pk).select_related('history_user')
 try:p=Paginator(q,getattr(a,'history_list_per_page',100)).page(request.GET.get('pagina',request.GET.get('p','1')))
 except InvalidPage:raise ValidationError('Página fora do histórico. Volte à primeira página.')
 from .consulta_auditoria import campos
 rows=[{'id':reg.history_id,'quando':reg.history_date,'autor':str(reg.history_user) if reg.history_user_id else 'sistema','acao':reg.history_type,'motivo':servico.texto(reg.history_change_reason),'valores':campos(reg)} for reg in p]
 return resposta({'versao':1,'titulo':'Histórico do cadastro','dados':{'objeto':{'id':pk,'rotulo':str(m._meta.verbose_name)+' #'+str(pk),'removido':True} if removido else servico.dto(obj,request),'historico':rows},'acoes':[],'paginacao':{'pagina':p.number,'paginas':p.paginator.num_pages,'total':p.paginator.count,'tamanho':p.paginator.per_page},'links':[{'titulo':'Voltar ao cadastro' if removido else 'Voltar ao objeto','url':servico.UI+app+'/'+nome+'/'+('' if removido else str(pk)+'/')}],'arquivos':[],'limites':'Consulta paginada à trilha nativa, inclusive do registro removido quando o escopo é verificável. Restauração de versão histórica permanece operação técnica separada; credenciais, arquivos, XML e JSON continuam nas fontes específicas autenticadas.'})
@contrato()
def arquivo(request,app,nome,pk,campo):
 m,a,obj=servico.obter(request,app,nome,pk)
 try:f=m._meta.get_field(campo)
 except Exception:raise Http404
 if not isinstance(f,models.FileField) or sensivel(campo):raise Http404
 value=getattr(obj,campo)
 if not value:raise Http404
 try:
  path=Path(value.path).resolve();root=Path(settings.MEDIA_ROOT).resolve()
  if not path.is_relative_to(root):raise Http404
  return FileResponse(value.open('rb'),as_attachment=True,filename=Path(value.name).name)
 except (OSError,ValueError):raise Http404
urlpatterns=[path('',catalogo),path('<str:app>/<str:nome>/',cadastro),path('<str:app>/<str:nome>/novo/',cadastro,{'novo':True}),path('<str:app>/<str:nome>/lote/',lote),path('<str:app>/<str:nome>/<int:pk>/',cadastro),path('<str:app>/<str:nome>/<int:pk>/historico/',historico),path('<str:app>/<str:nome>/<int:pk>/excluir/',lote),path('<str:app>/<str:nome>/<int:pk>/arquivo/<str:campo>/',arquivo)]
