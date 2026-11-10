"""One immutable consultation over existing histories, filtered before counting/pagination/export."""
import csv,io,json
from datetime import date,datetime,time,timedelta
from heapq import merge
from itertools import islice
from django.apps import apps
from django.core.exceptions import PermissionDenied,ValidationError
from django.core.paginator import Paginator,InvalidPage
from django.db import models
from django.http import Http404,HttpResponse
from django.urls import reverse
from django.utils import timezone
from . import auditoria as origem
from .perfis import pode
from .seguranca_dados import sensivel,texto,campo_publico

PERMISSOES={'cooperados':'cooperados.ver','fornecimentos':'fornecimentos.ver','financeiro':'financeiro.ver','assembleias':'assembleias.ver','atendimento':'atendimento.ver','caderno':'caderno.ver','trator':'trator.ver','fiscal':'fiscal.ver','recibos':'recibos.ver','pedidos':'pedidos','auth':'equipe'}
# Model labels are fixed metadata, never constructed from arbitrary app/model paths.
def fontes(user):
 if not pode(user,'auditoria'):raise PermissionDenied
 all_models=list(origem.MODELOS)+[m for m in apps.get_app_config('recibos').get_models() if not m.__name__.startswith('Historical') and hasattr(m,'history')]
 saida=[]
 for m in dict.fromkeys(all_models):
  perm='equipe' if m._meta.label_lower in {'auth.user','pedidos.membroequipe'} else 'fiscal.configurar' if m._meta.label_lower=='fiscal.configuracao' else PERMISSOES.get(m._meta.app_label)
  if perm and pode(user,perm):saida.append(m)
 return saida

def ler_filtros(request,user):
 fs=fontes(user);out={k:request.GET.get(k,'').strip() for k in ('inicio','fim','modelo','autor','acao','objeto','q')}
 if len(out['q'])>200:raise ValidationError('Busca muito longa.')
 if out['modelo'] and out['modelo'] not in {m._meta.label_lower for m in fs}:raise PermissionDenied
 if out['acao'] and out['acao'] not in origem.ACOES:raise ValidationError('Ação inválida.')
 for k in ('autor','objeto'):
  if out[k] and (not out[k].isascii() or not out[k].isdigit()):raise ValidationError('Informe identificador válido.')
 for k in ('inicio','fim'):
  if out[k]:
   try:
    from .filtros_origem import data_iso
    data_iso(out[k])
   except ValueError:raise ValidationError('Informe datas válidas.')
 if out['inicio'] and out['fim'] and out['inicio']>out['fim']:raise ValidationError('O início é posterior ao fim.')
 return fs,out

def anteriores(registro):
 return registro.prev_record if registro.history_type!='+' else None

def campos(registro):
 if registro is None:return None
 out={}
 for f in registro.instance_type._meta.fields:
  if not campo_publico(f):continue
  k=f.attname;v=getattr(registro,k,None)
  if f.name in {'cpf','documento','dados_bancarios'}:v='[informação restrita; consultar origem]' if v else ''
  if isinstance(v,str):v=texto(v)
  out[f.name]=v
 return out

def destino(registro,user):
 label=registro.instance_type._meta.label_lower;pk=registro.id
 maps={'pedidos.pedido':f'/app/pedidos/pedidos/{pk}/','pedidos.cliente':f'/app/pedidos/cadastros/clientes/{pk}/','cooperados.cooperado':f'/app/cooperados/cooperados/{pk}/','fornecimentos.fornecimento':f'/app/fornecimentos/detalhe/{pk}/','financeiro.movimento':f'/app/financeiro/consulta/{pk}/','fiscal.nota':f'/app/fiscal/notas/{pk}/','atendimento.solicitacao':f'/app/atendimento/atendimento/{pk}/','caderno.ciclo':f'/app/caderno/caderno/ciclos/{pk}/','trator.servico':f'/app/trator/trator/servicos/{pk}/','assembleias.encontro':f'/app/assembleias/assembleias/{pk}/','recibos.recibo':f'/api/v1/recibos/{pk}/pdf/'}
 return maps.get(label)

def descrever(registro,user,detalhe=False):
 m=registro.instance_type;label=m._meta.label_lower;before=anteriores(registro);old=campos(before);now=None if registro.history_type=='-' else campos(registro);changed=[]
 if registro.history_type=='~' and old is not None:
  for f in m._meta.fields:
   if f.name in (now or {}) and old.get(f.name)!=now.get(f.name):changed.append({'campo':str(f.verbose_name),'nome':f.name,'anterior':old.get(f.name),'posterior':now.get(f.name)})
 if registro.history_type=='-':old=campos(registro)
 motivo=texto(registro.history_change_reason);who=texto(registro.history_user.get_full_name() or registro.history_user.username) if registro.history_user_id else 'sistema'
 row={'id':str(registro.history_id),'modelo':label,'fonte':label+'.history','objeto':str(registro.id),'quando':registro.history_date,'quem':who,'autor_id':registro.history_user_id,'codigo_acao':registro.history_type,'acao':origem.ACOES[registro.history_type],'alvo':f'{m._meta.verbose_name} #{registro.id}','motivo':motivo,'detalhes':('; '.join(([f'motivo: {motivo}'] if motivo else [])+[f'{x["campo"]}: {x["anterior"]} → {x["posterior"]}' for x in changed])),'url_detalhe':f'/app/auditoria/{m._meta.app_label}/{m._meta.model_name}/{registro.history_id}/','url_nativa':f'/admin-auditoria/{m._meta.app_label}/{m._meta.model_name}/{registro.history_id}/','url_origem':destino(registro,user),'registro_removido':registro.history_type=='-'}
 if detalhe:row.update(anterior=old,posterior=now,alteracoes=changed,campos_omitidos='Credenciais, arquivos, XML e estruturas JSON não são expostos; documentos continuam nos geradores autenticados de origem.')
 return row

def buscar(request):
 fs,f=ler_filtros(request,request.user);sets=[]
 for m in fs:
  if f['modelo'] and m._meta.label_lower!=f['modelo']:continue
  q=m.history.select_related('history_user').order_by('-history_date','-history_id')
  if f['inicio']:q=q.filter(history_date__gte=timezone.make_aware(datetime.combine(date.fromisoformat(f['inicio']),time.min)))
  if f['fim']:q=q.filter(history_date__lt=timezone.make_aware(datetime.combine(date.fromisoformat(f['fim'])+timedelta(days=1),time.min)))
  if f['autor']:q=q.filter(history_user_id=int(f['autor']))
  if f['acao']:q=q.filter(history_type=f['acao'])
  if f['objeto']:q=q.filter(id=int(f['objeto']))
  if f['q']:
   conditions=models.Q(history_change_reason__icontains=f['q'])
   for field in m._meta.fields:
    if isinstance(field,(models.CharField,models.TextField)) and campo_publico(field) and field.name not in {'cpf','documento','dados_bancarios'}:conditions|=models.Q(**{field.name+'__icontains':f['q']})
   q=q.filter(conditions)
  sets.append(q[:origem.LIMITE+1])
 combined=list(islice(merge(*sets,key=lambda r:(r.history_date,r.history_id,r.instance_type._meta.label_lower),reverse=True),origem.LIMITE+1));truncado=len(combined)>origem.LIMITE;combined=combined[:origem.LIMITE]
 try:page=Paginator(combined,50).page(request.GET.get('pagina','1'))
 except InvalidPage:raise ValidationError('Página inválida. Volte à primeira página.')
 q=request.GET.copy();q['pagina']=str(page.previous_page_number()) if page.has_previous() else '1';anterior='?'+q.urlencode();q['pagina']=str(page.next_page_number()) if page.has_next() else str(page.number);proxima='?'+q.urlencode();q.pop('pagina',None);q['formato']='csv';csv_url='?'+q.urlencode()
 return {'anterior_url':anterior,'proxima_url':proxima,'csv_url':csv_url,'registros':combined,'pagina':page,'eventos':[descrever(r,request.user) for r in page],'filtros':f,'fontes':[{'id':m._meta.label_lower,'rotulo':str(m._meta.verbose_name_plural)} for m in fs],'truncado':truncado,'limite':origem.LIMITE}

def registro(request,app,modelo,history_id):
 allowed={m._meta.label_lower:m for m in fontes(request.user)};m=allowed.get(app+'.'+modelo)
 if not m:raise PermissionDenied
 try:r=m.history.select_related('history_user').get(history_id=history_id)
 except m.history.model.DoesNotExist:raise Http404
 return descrever(r,request.user,True)

def exportar(request,result):
 out=io.StringIO();w=csv.writer(out,delimiter=';');w.writerow(['Fonte','Registro histórico','Objeto','Autor','Instante','Ação','Motivo','Detalhes'])
 def seguro(v):
  s=texto(v);return "'"+s if s[:1] in ('=','+','-','@','\t','\r') else s
 for reg in result['registros']:
  r=descrever(reg,request.user);w.writerow([seguro(r[k]) for k in ('fonte','id','objeto','quem','quando','acao','motivo','detalhes')])
 response=HttpResponse('\ufeff'+out.getvalue(),content_type='text/csv; charset=utf-8');response['Content-Disposition']='attachment; filename="auditoria_filtrada.csv"';return response
