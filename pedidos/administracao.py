"""Bounded equivalents of existing ModelAdmin operations, with native forms/hooks/permissions.
No credential, numbering, historical revert or arbitrary-model mutation endpoint.
"""
import hashlib,json,copy
from html import unescape
from django.utils.html import strip_tags
from django import forms
from django.contrib import admin,messages
from django.contrib.admin.utils import flatten_fieldsets
from django.contrib.messages import get_messages
from django.core import signing
from django.core.exceptions import PermissionDenied,ValidationError
from django.db import models,transaction
from django.db.models.deletion import ProtectedError
from django.http import Http404
from django.core.paginator import Paginator,InvalidPage
from .api_campo import esquema
from .seguranca_dados import campo_publico,sensivel,texto,valor as sanitizar,contem_credencial
from .projecao_interface import acao,campo,oculto
from .perfis import perfil

# Operational support forms plus the existing restricted descriptive edit of a financial movement.
FORMULARIOS={
 'recibos.rede','recibos.rota','recibos.escola','recibos.modalidade','recibos.precorede','recibos.documentossemana','recibos.modelorecibo',
 'fornecimentos.tabelapreco','fornecimentos.programa','fornecimentos.regralimite','fornecimentos.comprador','fornecimentos.compromisso','fornecimentos.empenho','fornecimentos.itemprogramado',
 'financeiro.conta','financeiro.categoria','financeiro.itemorcamento','financeiro.projeto','financeiro.movimento',
 'cooperados.unidadeprodutiva','cooperados.propriedade','cooperados.talhao',
 'pedidos.produto','pedidos.chamada',
}
# Read-only counterparts do not claim replacement of native add/delete branches that remain technical.
CONSULTAS={'pedidos.pedido','fornecimentos.fornecimento','trator.servico','trator.ordemservico','trator.vistoria','recibos.recibo','recibos.entrega','recibos.itementrega','recibos.numeracaosemana','recibos.importacao','recibos.lotesmed','recibos.decisaocoluna','recibos.nomeproduto','recibos.alteracaosemana','recibos.alteracaoitem'}
SALT='coopema-administracao-proposta-v1'
P='/api/v1/administracao/';UI='/app/administracao/'

def staff(request):
 if not admin.site.has_permission(request):raise PermissionDenied

def label(model):return model._meta.label_lower

def registrados():return {label(m):(m,a) for m,a in admin.site._registry.items()}

def escrita_papel(request):return perfil(request.user) not in {'conselho_fiscal','contador'}

def obter(request,app,nome,pk=None,gravar=False,adicionar=False):
 staff(request)
 if (gravar or adicionar) and not escrita_papel(request):raise PermissionDenied
 key=app+'.'+nome;entry=registrados().get(key)
 if not entry:raise Http404
 m,a=entry
 if key not in FORMULARIOS|CONSULTAS:raise PermissionDenied('Operação técnica em continuidade no Django.')
 if gravar and key not in FORMULARIOS:raise PermissionDenied
 obj=None
 if pk is not None:
  q=a.get_queryset(request)
  if gravar:q=q.select_for_update()
  try:obj=q.get(pk=pk)
  except m.DoesNotExist:raise Http404
 if adicionar:
  if not a.has_add_permission(request):raise PermissionDenied
 elif not a.has_view_or_change_permission(request,obj):raise PermissionDenied
 return m,a,obj

def versao(obj):
 if obj is None:return ''
 histories=[str(obj.history.first().history_id) if hasattr(obj,'history') and obj.history.first() else str(obj.pk)]
 # Inline changes must also invalidate an already-open parent task.
 for rel in obj._meta.related_objects:
  if rel.many_to_many:continue
  child=rel.related_model
  if hasattr(child,'history'):
   from django.db.models import Max
   histories.append(child._meta.label_lower+':'+str(child.history.filter(**{rel.field.attname:obj.pk}).aggregate(v=Max('history_id'))['v'] or 0))
 return hashlib.sha256('|'.join(histories).encode()).hexdigest()

def dto(obj,request=None):
 if obj is None:return None
 out={'id':obj.pk,'rotulo':texto(obj),'url_tarefa':UI+obj._meta.app_label+'/'+obj._meta.model_name+'/'+str(obj.pk)+'/'}
 for f in obj._meta.fields:
  if not campo_publico(f):continue
  out[f.name]=texto(getattr(obj,f.name)) if f.is_relation and getattr(obj,f.attname) is not None else sanitizar(getattr(obj,f.name))
 return out

def catalogo(request):
 staff(request);rows=[]
 for key,(m,a) in registrados().items():
  if not a.has_module_permission(request) or not (a.has_view_or_change_permission(request) or a.has_add_permission(request)):continue
  rows.append({'id':key,'rotulo':str(m._meta.verbose_name_plural),'modulo':m._meta.app_label,'escrita_permitida_pelo_papel':escrita_papel(request),'operacoes_nativas':{'consultar':a.has_view_permission(request),'adicionar':a.has_add_permission(request),'alterar':a.has_change_permission(request),'excluir':a.has_delete_permission(request)},'url_tarefa':UI+m._meta.app_label+'/'+m._meta.model_name+('/' if a.has_view_or_change_permission(request) else '/novo/') if key in FORMULARIOS|CONSULTAS else None,'url_continuidade':None if key in FORMULARIOS else '/admin/'+m._meta.app_label+'/'+m._meta.model_name+'/','situacao':'Formulários e regras nativas disponíveis; ver aceite por operação' if key in FORMULARIOS else 'Consulta equivalente; mutações técnicas em continuidade' if key in CONSULTAS else 'Operação técnica no Django; uso residual e retirada dependem de decisão'})
 return {'versao':1,'titulo':'Cadastros e operações administrativas','dados':{'catalogo':sorted(rows,key=lambda x:(x['modulo'],x['rotulo']))},'acoes':[],'links':[],'arquivos':[],'limites':'As permissões de modelo e objeto são verificadas em cada operação. Listagem não certifica criação, exclusão, ação em lote ou restauração histórica. Operações técnicas continuam disponíveis para decisão específica.'}

def _escopo(request,a,qs=None):
 qs=a.get_queryset(request) if qs is None else qs
 # Object-level overrides are honored before totals and choices become observable.
 return qs.filter(pk__in=[o.pk for o in qs if a.has_view_or_change_permission(request,o)])

def inlines(request,a,obj,post=False):
 out=[]
 for inline,FormSet in [(i,f) for f,i in a.get_formsets_with_inlines(request,obj)]:
  fs=FormSet(data=request.POST if post else None,files=request.FILES if post else None,instance=obj,prefix=FormSet.get_default_prefix(),queryset=inline.get_queryset(request))
  if not post and inline.has_add_permission(request,obj):fs.extra=max(fs.extra,3)
  out.append((inline,fs))
 return out

def permitido_inline(request,inline,obj):return {'adicionar':inline.has_add_permission(request,obj),'alterar':inline.has_change_permission(request,obj),'excluir':inline.has_delete_permission(request,obj)}

def proteger_form(request,form):
 # Configuration containing credentials is a technical operation, never an implicit redacted edit.
 for name,f in list(form.fields.items()):
  if isinstance(f,forms.DecimalField):f.localize=True
  if sensivel(name) or isinstance(f,forms.JSONField) and contem_credencial(form.initial.get(name)):
   form.fields.pop(name);continue
  if isinstance(f,forms.ModelChoiceField):
   related=admin.site._registry.get(f.queryset.model)
   if related:
    allowed=_escopo(request,related)
    f.queryset=f.queryset.filter(pk__in=allowed.values('pk'))
 return form

def validar_relacoes(form,sets):
 obj=form.instance;key=obj._meta.label_lower;rede=getattr(obj,'rede_id',None)
 if key=='recibos.escola' and obj.rota_padrao_id and obj.rota_padrao.rede_id!=rede:
  raise ValidationError('A rota deve pertencer à mesma rede da escola.')
 if key=='recibos.documentossemana' and obj.modalidade.rede_id!=rede:
  raise ValidationError('A modalidade deve pertencer à rede dos documentos.')
 if key=='recibos.escola':
  for inline,fs in sets:
   for f in fs.forms:
    if not f.cleaned_data or f.cleaned_data.get('DELETE'):continue
    child=f.instance
    if hasattr(child,'modalidade_id') and child.modalidade_id and child.modalidade.rede_id!=rede:
     raise ValidationError('O vínculo de modalidade deve pertencer à rede da escola.')
 if obj.pk and key in {'recibos.escola','recibos.modalidade','recibos.rota'}:
  old=type(obj).objects.get(pk=obj.pk)
  if old.rede_id!=rede:
   # Moving an identity with existing delivery/document references requires a separate reviewed maintenance.
   from recibos.models import Entrega,Recibo,DocumentosSemana
   campo={'recibos.escola':'escola_id','recibos.modalidade':'modalidade_id','recibos.rota':'rota_id'}[key]
   if Entrega.objects.filter(**{campo:obj.pk}).exists() or key!='recibos.rota' and Recibo.objects.filter(**{campo:obj.pk}).exists() or key=='recibos.modalidade' and DocumentosSemana.objects.filter(modalidade_id=obj.pk).exists():
    raise ValidationError('Há documentos ou entregas vinculados; mudança de rede exige revisão específica.')


def campos_form(request,a,obj,form,formsets):
 fields=esquema(proteger_form(request,form))
 for f in fields:
  if f['tipo']=='hidden':f.pop('opcoes',None)
 for inline,fs in formsets:
  caps=permitido_inline(request,inline,obj);fields.extend(esquema(fs.management_form))
  for i,f in enumerate(fs.forms,1):
   for c in esquema(proteger_form(request,f)):
    c['label']=str(inline.model._meta.verbose_name)+' '+str(i)+' · '+c['label'];c['obrigatorio']=False
    if c['tipo']=='hidden':c.pop('opcoes',None)
    if not caps['alterar'] and f.instance.pk and c['tipo']!='hidden':c['desabilitado']=True
    fields.append(c)
 return fields

def arquivos(request,obj):
 return [{'titulo':str(f.verbose_name),'url':P+obj._meta.app_label+'/'+obj._meta.model_name+'/'+str(obj.pk)+'/arquivo/'+f.name+'/'} for f in obj._meta.fields if isinstance(f,models.FileField) and not sensivel(f.name) and getattr(obj,f.name)] if obj else []

def filtros(request,a,m):
 fields=[campo('q','Buscar no cadastro',request.GET.get('q',''))] if a.search_fields else []
 for key in a.list_filter:
  if not isinstance(key,str) or '__' in key:continue
  f=m._meta.get_field(key);name=key+'__id__exact' if f.is_relation else key+'__exact'
  if f.is_relation:
   related=admin.site._registry.get(f.remote_field.model);q=related.get_queryset(request) if related else f.remote_field.model.objects.all()
   if related:q=_escopo(request,related,q)
   options=[{'id':str(o.pk),'rotulo':str(o)} for o in q]
  elif isinstance(f,models.BooleanField):options=[{'id':'1','rotulo':'Sim'},{'id':'0','rotulo':'Não'}]
  elif f.choices:options=[{'id':str(k),'rotulo':str(v)} for k,v in f.flatchoices]
  else:
   if isinstance(f,(models.DateField,models.DateTimeField)):
    fields.extend([campo(key+'__gte',str(f.verbose_name)+' a partir de',request.GET.get(key+'__gte',''),tipo='date'),campo(key+'__lte',str(f.verbose_name)+' até (inclusive)',request.GET.get(key+'__lte',''),tipo='date')]);continue
   options=[]
  fields.append(campo(name,str(f.verbose_name),request.GET.get(name,''),tipo='select' if options else 'text',opcoes=options))
 return fields

def consultar(request,app,nome,pk=None,novo=False):
 m,a,obj=obter(request,app,nome,pk,adicionar=novo)
 if novo:
  if label(m) not in FORMULARIOS or not a.has_add_permission(request):raise PermissionDenied
  form=a.get_form(request,change=False)();fs=inlines(request,a,m(),False);items=[];pag=None
 else:
  from django.contrib.admin.options import IncorrectLookupParameters
  native=copy.copy(request);query=request.GET.copy();query.pop('pagina',None)
  if 'p' in query:query.pop('p')
  native.GET=query
  try:qs=_escopo(request,a,a.get_changelist_instance(native).queryset)
  except (IncorrectLookupParameters,ValueError,ValidationError):raise ValidationError('Filtro do cadastro inválido.')
  pagina=request.GET.get('pagina')
  if pagina is None:
   try:pagina=str(int(request.GET.get('p','0'))+1)
   except ValueError:raise ValidationError('Página inválida.')
  try:page=Paginator(qs.distinct(),20).page(pagina)
  except InvalidPage:raise ValidationError('Página fora do resultado.')
  items=[dto(o,request) for o in page];pag={'pagina':page.number,'paginas':page.paginator.num_pages,'total':page.paginator.count,'tamanho':20}
  form=a.get_form(request,obj,change=True)(instance=obj) if obj is not None and label(m) in FORMULARIOS and escrita_papel(request) and a.has_change_permission(request,obj) else None;fs=inlines(request,a,obj,False) if obj else []
 actions=[];base=app+'/'+nome+'/';url=P+base+(str(pk)+'/' if pk is not None else 'novo/' if novo else '')
 if form is not None:
  ff=campos_form(request,a,obj,form,fs);ff.append(oculto('_versao',versao(obj)))
  actions.append(acao('Criar registro' if novo else 'Salvar cadastro e relacionados',url,ff,'salvar','Confira os dados e relacionados. As permissões, validações e efeitos são os do cadastro de origem; a gravação é conjunta, com histórico.'))
 links=[{'titulo':'Voltar aos cadastros','url':UI}]
 if not novo and obj is None and escrita_papel(request) and label(m) in FORMULARIOS and a.has_add_permission(request):links.append({'titulo':'Novo registro','url':UI+base+'novo/'})
 if obj is not None:
  links.append({'titulo':'Histórico deste objeto','url':UI+base+str(pk)+'/historico/'})
  if label(m) in FORMULARIOS and escrita_papel(request) and a.has_delete_permission(request,obj):links.append({'titulo':'Conferir impacto da exclusão','url':UI+base+str(pk)+'/excluir/'})
 data={'objeto':dto(obj,request)} if obj else {'registros':items}
 if fs:data['relacionados']=[{'nome':str(i.model._meta.verbose_name_plural),'permissoes':permitido_inline(request,i,obj),'objetos':[dto(f.instance,request) for f in x.initial_forms]} for i,x in fs]
 if obj and form:
  readonly=a.get_readonly_fields(request,obj);data['campos_protegidos']={k:texto(getattr(obj,k)) for k in readonly if hasattr(obj,k) and not sensivel(k) and not isinstance(getattr(m,k,None),models.FileField)}
 if not novo and obj is None and escrita_papel(request) and label(m) in FORMULARIOS:
  batch=[{'id':str(o['id']),'rotulo':o['rotulo']} for o in items];options=[]
  for key,(_,_,title) in a.get_actions(request).items():
   if key=='delete_selected' and a.has_delete_permission(request):options.append({'id':'excluir_lote','rotulo':'Conferir exclusão em lote'})
   elif key=='publicar' and label(m)=='recibos.modelorecibo':options.append({'id':'publicar','rotulo':str(title)})
  if options:actions.append(acao('Conferir ação em lote',P+base+'lote/',[campo('selecionados','Registros desta página',[],tipo='select',multiplo=True,opcoes=batch,obrigatorio=True),campo('operacao','Operação',tipo='select',opcoes=options,obrigatorio=True)],'preparar_lote','Prepara a ação e mostra efeito/dependências. A execução requer uma segunda confirmação e não aceita seleção invisível.'))
 return {'versao':1,'titulo':str(m._meta.verbose_name_plural),'dados':data,'acoes':actions,'links':links,'arquivos':arquivos(request,obj),'filtros':filtros(request,a,m) if obj is None and not novo else [],'paginacao':pag if obj is None and not novo else None,'limites':'Equivalente dos formulários de origem. Operações em lote exigem conferência específica. Credenciais, numeração e restauração histórica permanecem em trilha técnica separada.'}

def verificar_campos(request,form,sets):
 allow=set(form.fields)|{'acao','_versao','csrfmiddlewaretoken'}
 allow|={f+'-clear' for f in form.fields}
 for _,fs in sets:
  allow.update(x.html_name for x in fs.management_form)
  for f in fs.forms:allow.update(x.html_name for x in f);allow.update(x.html_name+'-clear' for x in f)
 extras=(set(request.POST)|set(request.FILES))-allow
 if extras:raise PermissionDenied('Campo não editável neste cadastro.')

def erros_form(form,sets):
 out=[str(x) for es in form.errors.values() for x in es]
 for _,fs in sets:
  out.extend(str(x) for es in fs.errors for li in es.values() for x in li);out.extend(str(x) for x in fs.non_form_errors())
 return out

def salvar(request,app,nome,pk=None):
 with transaction.atomic():
  m,a,obj=obter(request,app,nome,pk,True,adicionar=pk is None);change=obj is not None
  if not (a.has_change_permission(request,obj) if change else a.has_add_permission(request)):raise PermissionDenied
  if change and request.POST.get('_versao')!=versao(obj):raise ValidationError('O registro ou seus relacionados mudaram. Atualize e confira antes de gravar.')
  Form=a.get_form(request,obj,change=change);form=proteger_form(request,Form(request.POST,request.FILES,instance=obj));sets=inlines(request,a,obj or m(),True)
  for _,fs in sets:
   for f in fs.forms:proteger_form(request,f)
  verificar_campos(request,form,sets)
  valid=form.is_valid();validsets=all(fs.is_valid() for _,fs in sets)
  if not valid or not validsets:raise ValidationError(erros_form(form,sets) or ['Confira o formulário e os relacionados.'])
  for inline,fs in sets:
   caps=permitido_inline(request,inline,obj)
   permitidos=set(fs.get_queryset().values_list('pk',flat=True))
   for f in fs.initial_forms:
    recebido=f.cleaned_data.get(fs.model._meta.pk.name)
    if recebido is not None and getattr(recebido,'pk',recebido) not in permitidos:raise PermissionDenied('Relacionado fora do objeto selecionado.')
   if (fs.deleted_forms and not caps['excluir']) or (any(f.has_changed() for f in fs.extra_forms) and not caps['adicionar']) or (any(f.has_changed() and f not in fs.deleted_forms for f in fs.initial_forms) and not caps['alterar']):raise PermissionDenied('Operação não permitida no relacionado.')
  if any(isinstance(f,forms.JSONField) and contem_credencial(form.cleaned_data.get(k)) for k,f in form.fields.items()):raise ValidationError('Configuração com credenciais exige manutenção técnica específica.')
  validar_relacoes(form,sets)
  saved=a.save_form(request,form,change=change)
  # Preserve the existing hooks, including the descriptive-only financial service.
  a.save_model(request,saved,form,change=change)
  for _,fs in sets:fs.instance=saved
  a.save_related(request,form,[fs for _,fs in sets],change=change)
  alerts=list(get_messages(request));errors=[str(x) for x in alerts if x.level>=messages.ERROR]
  if errors:raise ValidationError(errors)
  message=a.construct_change_message(request,form,[fs for _,fs in sets],add=not change)
  if change:a.log_change(request,saved,message)
  else:a.log_addition(request,saved,message)
 return {'versao':1,'mensagem':'Cadastro e relacionados registrados.','destino':'/'+app+'/'+nome+'/'+str(saved.pk)+'/'}

def coletar(request,a,objs):
 deleted,count,perms,protected=a.get_deleted_objects(objs,request)
 # Do not expose the dependent objects to a user who cannot perform this graph operation.
 return {'objetos':deleted if not perms else [],'quantidades':count if not perms else {},'protegidos':[texto(x) for x in protected] if not perms else [],'permissoes_pendentes':bool(perms),'bloqueado':bool(perms or protected)}

def efeito_legivel(v):
 # Native Admin formats the collector labels as HTML. Keep the signed native graph,
 # and project only its readable text; the client never renders or parses that HTML.
 if isinstance(v,str):return texto(unescape(strip_tags(v)))
 if isinstance(v,list):return [efeito_legivel(x) for x in v]
 if isinstance(v,dict):return {k:efeito_legivel(x) for k,x in v.items()}
 return v

def proposta(request,app,nome,ids,operacao):
 m,a,_=obter(request,app,nome,gravar=True)
 if not ids or len(ids)>100 or len(set(ids))!=len(ids):raise ValidationError('Selecione de 1 a 100 registros distintos.')
 objs=list(_escopo(request,a).filter(pk__in=ids).select_for_update().order_by('pk'))
 if len(objs)!=len(ids):raise PermissionDenied
 if operacao=='excluir_lote':
  if any(not a.has_delete_permission(request,o) for o in objs):raise PermissionDenied
  effect=coletar(request,a,objs)
 elif operacao=='publicar' and label(m)=='recibos.modelorecibo' and 'publicar' in a.get_actions(request) and all(a.has_change_permission(request,o) for o in objs):effect={'objetos':[texto(o) for o in objs],'bloqueado':False,'efeito':'Publica modelos válidos pelo serviço de recibos; se qualquer item falhar, nenhum é publicado.'}
 else:raise PermissionDenied
 fingerprint=hashlib.sha256(json.dumps(effect,sort_keys=True,default=str).encode()).hexdigest();data={'modelo':label(m),'ids':[o.pk for o in objs],'versoes':[versao(o) for o in objs],'operacao':operacao,'efeito':fingerprint,'usuario':request.user.pk}
 return m,a,objs,efeito_legivel(effect),data

def preparar(request,app,nome,ids,operacao):
 with transaction.atomic():m,a,objs,effect,data=proposta(request,app,nome,ids,operacao)
 token=signing.dumps(data,salt=SALT);base=app+'/'+nome+'/'
 return {'versao':1,'titulo':'Conferir impacto da operação','dados':{'efeito':effect,'registros':[dto(o,request) for o in objs]},'acoes':[] if effect['bloqueado'] else [acao('Executar operação conferida',P+base+'lote/',[oculto('preparacao',token),campo('motivo','Motivo e fonte da operação',tipo='textarea',obrigatorio=True),campo('confirmacao','Digite CONFIRMAR',obrigatorio=True)],'executar_lote','Confira impacto e fonte. Esta operação muda todos os registros selecionados ou nenhum; exclusão não possui desfazer automático. Use apenas os exemplos fictícios deste ensaio.')],'links':[{'titulo':'Voltar ao cadastro','url':UI+base}],'arquivos':[],'limites':'Prévia sem gravação. Relações protegidas e permissões impedem exclusão. A confirmação é específica desta seleção, versão, usuário e validade de dez minutos.'}

def executar_lote(request,app,nome):
 try:data=signing.loads(request.POST.get('preparacao',''),salt=SALT,max_age=600)
 except signing.BadSignature:raise ValidationError('A conferência expirou ou é inválida. Refaça a prévia.')
 if data.get('usuario')!=request.user.pk or data.get('modelo')!=app+'.'+nome:raise PermissionDenied
 if request.POST.get('confirmacao')!='CONFIRMAR' or len(request.POST.get('motivo','').strip())<15:raise ValidationError('Confirme explicitamente e registre motivo com ao menos 15 caracteres.')
 with transaction.atomic():
  m,a,objs,effect,current=proposta(request,app,nome,data['ids'],data['operacao'])
  if current!=data or effect['bloqueado']:raise ValidationError('A seleção, versões ou dependências mudaram; nenhuma ação foi executada. Refaça a prévia.')
  query=a.get_queryset(request).filter(pk__in=[o.pk for o in objs]);reason=texto(request.POST['motivo'])[:100]
  for obj in objs:obj._change_reason=reason
  if data['operacao']=='excluir_lote':
   # The native bulk hook/log remains responsible for deletions; protected references still apply.
   for obj in objs:a.log_change(request,obj,f'Exclusão conferida: {reason}')
   a.log_deletions(request,objs)
   try:
    from .motivo_operacao import motivo_historico
    with motivo_historico(reason,request.user):
     if len(objs)==1:a.delete_model(request,objs[0])
     else:a.delete_queryset(request,query)
   except ProtectedError:raise ValidationError('Há referências protegidas; nenhum registro foi excluído.')
  else:
   a.get_actions(request)['publicar'][0](a,request,query)
   errs=[str(x) for x in get_messages(request) if x.level>=messages.ERROR]
   if errs:raise ValidationError(errs)
   a.log_change(request,objs[0],f'ação publicar em lote: {reason}')
 return {'versao':1,'mensagem':'Operação conferida registrada.','destino':'/'+app+'/'+nome+'/'}
