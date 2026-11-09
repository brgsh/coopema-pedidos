"""Field domain presentation: native form fields, explicit versions and minimal related identities."""
from django import forms
from django.db import models
from django.core.exceptions import ValidationError
from pedidos.projecao_interface import esquema as base_esquema,acao,campo,oculto,escolha
from pedidos.api_governanca import paginar
from pedidos.perfis import pode

def esquema(form):
 out=base_esquema(form)
 for f in out:
  original=next((n for n in form.fields if form[n].html_name==f['nome']),None)
  if not original:continue
  bound=form[original];native=form.fields[original];f['id']=bound.auto_id
  if isinstance(native.widget,forms.HiddenInput):f['tipo']='hidden'
  if isinstance(native,(forms.ChoiceField,forms.ModelChoiceField)):
   def opcoes(choices,prefix=''):
    out=[]
    for k,label in choices:
     if isinstance(label,(list,tuple)):out.extend(opcoes(label,str(k)+' · '))
     elif str(k):out.append({'id':str(k),'rotulo':prefix+str(label)})
    return out
   f['opcoes']=opcoes(native.choices)
 return out

def versao(obj):
 if obj is None:return ''
 h=obj.history.first() if hasattr(obj,'history') else None
 token=str(h.history_id) if h else ''
 if obj._meta.label_lower=='trator.equipamento':
  from trator.models import Manutencao,Vistoria
  from django.db.models import Max
  token+=':'+str(Manutencao.history.filter(equipamento_id=obj.pk).aggregate(v=Max('history_id'))['v'] or 0)+':'+str(Vistoria.history.filter(equipamento_id=obj.pk).aggregate(v=Max('history_id'))['v'] or 0)
 return token

def conferir_versao(request,modulo,match):
 if request.method!='POST':return
 maps={'caderno':{'ciclo':('ciclo_id','Ciclo'),'reuniao_editar':('reuniao_id','Reuniao'),'cultura_editar':('cultura_id','Cultura'),'responsavel_editar':('responsavel_id','ResponsavelTecnico')},'trator':{'servico_trator':('servico_id','Servico'),'equipamento_editar':('equipamento_id','Equipamento'),'equipamento':('equipamento_id','Equipamento'),'trator_pergunta':('pergunta_id','PerguntaChecklist'),'trator_preco_editar':('tipo_id','TipoServico')}}
 entry=maps[modulo].get(match.url_name)
 perm='caderno.editar' if modulo=='caderno' else ('configuracao' if match.url_name=='trator_preco_editar' else 'trator.gerir')
 if entry and pode(request.user,perm):
  from django.apps import apps
  from django.shortcuts import get_object_or_404
  obj=get_object_or_404(apps.get_model(modulo,entry[1]),pk=match.kwargs[entry[0]])
  if request.POST.get('versao')!=versao(obj):raise ValidationError('O registro foi alterado. Atualize a tarefa e confira os dados antes de reenviar.')

def dados(v,portal=False,nivel=0):
 if nivel>7:return 'Confira na tarefa de origem'
 if isinstance(v,forms.BaseForm):return None
 if isinstance(v,models.Model):
  if v._meta.app_label not in {'caderno','trator'}:
   if v._meta.label_lower=='cooperados.cooperado':return {'id':v.pk,'rotulo':v.nome,'nome':v.nome,'matricula':v.matricula}
   if v._meta.label_lower in {'cooperados.unidadeprodutiva','cooperados.propriedade','cooperados.talhao'}:
    campos={'cooperados.unidadeprodutiva':('nome','caf_numero','caf_validade','municipio','localidade'),'cooperados.propriedade':('nome','municipio','localidade','area_ha','latitude','longitude','ccir','car'),'cooperados.talhao':('nome','area_ha','ativo')}[v._meta.label_lower]
    r={'id':v.pk,'rotulo':str(v),**{k:getattr(v,k) for k in campos}}
    if v._meta.label_lower=='cooperados.unidadeprodutiva':r['propriedades']=dados(list(v.propriedades.all()),portal,nivel+1)
    return r
   return {'id':v.pk,'rotulo':str(v)}
  r={'id':v.pk,'rotulo':str(v)}
  for f in v._meta.fields:
   if isinstance(f,models.FileField) or f.name in {'password','configuracao'}:continue
   if portal and (f.name.startswith('combustivel') or f.name in {'prioridade','solicitado_por','conferido_por'}):continue
   x=getattr(v,f.name)
   if f.is_relation:
    if x is not None:r[f.name]=str(x);r[f.attname]=getattr(v,f.attname)
   else:r[f.name]=x
  label=v._meta.label_lower
  routes={'caderno.ciclo':('caderno','portal/caderno/ciclos' if portal else 'caderno/ciclos'),'caderno.cultura':('caderno','caderno/culturas'),'caderno.reuniao':('caderno','caderno/reunioes'),'caderno.responsaveltecnico':('caderno','caderno/responsaveis'),'trator.servico':('trator','portal/trator' if portal else 'trator/servicos'),'trator.ordemservico':('trator','trator/os'),'trator.equipamento':('trator','trator/equipamentos')}
  if label in routes:
   m,p=routes[label];r['url_tarefa']=f'/app/{m}/{p}/{v.pk}/'
  if label=='caderno.cultura':r['unidade']=v.unidade()
  if label=='caderno.ciclo':r.update(producao_prevista=v.producao_prevista(),colhido=v.colhido())
  return r
 if isinstance(v,dict):return {str(k):dados(x,portal,nivel+1) for k,x in v.items() if not isinstance(x,forms.BaseForm)}
 if isinstance(v,(list,tuple,models.QuerySet,set,range)):return [dados(x,portal,nivel+1) for x in list(v)[:500]]
 return v

def resposta(titulo,c,actions=(),files=(),links=(),filters=(),portal=False,captura=None):
 hidden={'area','aba','form','forms','formset','operacao_form','taxa_form','agendar_form','conferir_form','formularios','blocos','estado','historico','tem_ciclos','culturas','status','cobrancas','cooperados','reunioes'}
 # Collection pages retain their actual business list; form choices never become unrestricted model DTOs.
 safe={k:v for k,v in c.items() if k not in hidden and not isinstance(v,forms.BaseForm)}
 if not portal and c.get('historico') is not None:
  safe['historico_resumido']=[{'instante':h.history_date,'autor':str(h.history_user) if h.history_user_id else 'sistema','motivo':h.history_change_reason,'acao':h.history_type} for h in c['historico'][:100]]
 for k in ('culturas','reunioes'):
  if k in c and not c.get('cooperado') and not c.get('formset') and not c.get('ciclos') and not c.get('form'):safe[k]=c[k]
 return {'versao':1,'titulo':titulo,'dados':dados(safe,portal),'acoes':list(actions),'arquivos':list(files),'links':list(links),'filtros':list(filters),'captura':captura,'limites':'Ensaio com dados fictícios. Confira datas, documentos, responsável e efeito antes de registrar.'}

def perguntas(form):
 return {bound.html_name:{'texto':p.texto,'tipo':p.tipo,'obrigatoria':bool(p.obrigatoria),'esperada':p.esperada,'bloqueia':bool(p.bloqueia)} for p,bound in form.checklist_itens()} if hasattr(form,'checklist_itens') and callable(form.checklist_itens) else {bound.html_name:{'texto':p.texto,'tipo':p.tipo,'obrigatoria':bool(p.obrigatoria),'esperada':p.esperada,'bloqueia':bool(p.bloqueia)} for p,bound in getattr(form,'checklist_itens',[])}

def formulario_captura(form,tipo,nome):
 campos=esquema(form);q=perguntas(form)
 for f in campos:
  original=next((k for k in form.fields if form[k].html_name==f['nome']),None)
  if original and isinstance(form.fields[original].widget,forms.RadioSelect):f['tipo']='radio'
  if f['nome'] in q:f['pergunta']=q[f['nome']]
 return {'tipo':tipo,'nome':nome,'campos':campos}
