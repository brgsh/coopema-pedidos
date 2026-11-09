"""Native presentation contexts projected as explicit, authenticated v1 contracts.
Normal Django rendering is unchanged. No HTML is parsed or injected in Next.
"""
from functools import wraps
from decimal import Decimal
from datetime import date,datetime
from django import forms
from django.db import models,transaction
from django.http import HttpResponse
from django.shortcuts import render as django_render
from pedidos.api_pedidos import esquema as campos_nativos

class Projecao(HttpResponse):
    def __init__(self,template,context):
        super().__init__('');self.template=template;self.contexto=context

def render(request,template,context=None,*args,**kwargs):
    if getattr(request,'_projecao_interface_v1',False):return Projecao(template,context or {})
    return django_render(request,template,context,*args,**kwargs)

def escrita_atomica(view):
    @wraps(view)
    def executar(request,*args,**kwargs):
        if request.method=='POST':
            with transaction.atomic():return view(request,*args,**kwargs)
        return view(request,*args,**kwargs)
    return executar

# Only business models of the two domains and their identity/origin relations.
PERMITIDOS={'fiscal','financeiro','pedidos','cooperados','fornecimentos','assembleias'}
OCULTOS={'xml','xml_autorizado','xml_cancelamento','historico','ncm_historico','password','last_login','email','arquivo','anexo','comprovante','configuracao'}
def publico(v,nivel=0):
    if nivel>7:return 'Detalhe disponível na tarefa de origem'
    if isinstance(v,models.Model):
        if v._meta.app_label not in PERMITIDOS:return str(v)
        r={'id':v.pk,'rotulo':v.nome() if v._meta.label_lower=='fiscal.itemnota' else str(v)}
        routes={'fiscal.nota':'fiscal/notas/','fiscal.regrafiscal':'fiscal/notas/regras/','fiscal.participante':'fiscal/notas/destinatarios/','financeiro.movimento':'financeiro/consulta/','financeiro.conta':'financeiro/cadastros/contas/','financeiro.categoria':'financeiro/cadastros/categorias/','financeiro.projeto':'financeiro/viabilidade/'}
        if v._meta.label_lower in routes:r['url_tarefa']='/app/'+routes[v._meta.label_lower]+str(v.pk)+'/'
        if v._meta.label_lower=='fiscal.participante':r['url_tarefa']+='consulta/'
        for f in v._meta.fields:
            if isinstance(f,models.JSONField) and v._meta.label_lower=='financeiro.apuracao' and f.name=='detalhe':r['detalhe_apurado']=publico(getattr(v,f.name),nivel+1)
            if f.name in OCULTOS or f.name.startswith('xml') or isinstance(f,(models.FileField,models.JSONField)):continue
            if f.is_relation:
                if getattr(v,f.attname,None):r[f.name]=str(getattr(v,f.name));r[f.attname]=getattr(v,f.attname)
            else:
                val=getattr(v,f.name);r[f.name]=val
                if isinstance(f,models.DecimalField) and f.decimal_places<=2 and f.name in ('valor','valor_total','saldo_inicial','valor_unitario','investimento','receita_anual','custo_anual','valor_residual'):r[f.name+'_centavos']=int(val*100) if val is not None else None
        if v._meta.label_lower=='financeiro.movimento':
            from financeiro.servicos import situacao
            r['situacao_financeira']=situacao(v)
        if hasattr(v,'history') and nivel<=1:
            r['historico_resumido']=[{'instante':h.history_date,'autor':str(h.history_user) if h.history_user_id else 'sistema','motivo':h.history_change_reason or '', 'acao':h.history_type} for h in v.history.select_related('history_user')[:100]]
        return r
    if isinstance(v,dict):return {str(k):publico(x,nivel+1) for k,x in v.items() if str(k) not in OCULTOS and not isinstance(x,forms.BaseForm)}
    if isinstance(v,(models.QuerySet,list,tuple,range,set)):return [publico(x,nivel+1) for x in list(v)[:500]]
    if v is None or isinstance(v,(str,int,float,bool,Decimal,date,datetime)):return v
    return str(v)

def esquema(form):
    campos=campos_nativos(form)
    for c in campos:
        if c['nome'] not in form.fields:
            c['nome']=form.add_prefix(c['nome']);continue
        f=form.fields[c['nome']];b=form[c['nome']];c['label']=str(b.label);c['nome']=b.html_name
        if isinstance(f,forms.DateTimeField):
            from django.utils import timezone
            valor=b.value();c['tipo']='datetime-local'
            if isinstance(valor,datetime):c['valor']=(timezone.localtime(valor) if timezone.is_aware(valor) else valor).strftime('%Y-%m-%dT%H:%M')
        elif isinstance(f,forms.TimeField):c['tipo']='time'
        if isinstance(f,(forms.ModelMultipleChoiceField,forms.MultipleChoiceField)):c.update(multiplo=True,valor=[str(x) for x in (b.value() or [])])
        if isinstance(f,forms.FileField):c['aceita']=f.widget.attrs.get('accept','')
    return campos

def campo(nome,label,valor='',**k):return {'nome':nome,'label':label,'valor':valor,**k}
def oculto(nome,valor):return campo(nome,nome,str(valor),tipo='hidden')
def escolha(nome,label,qs,valor='',multiplo=False):return campo(nome,label,valor,tipo='select',multiplo=multiplo,opcoes=[{'id':x.pk,'rotulo':str(x)} for x in qs])
def acao(titulo,url,campos=(),codigo='',efeito='O servidor confere permissões, vínculos e estado antes de gravar.'):
    return {'titulo':titulo,'url':url,'acao':codigo,'campos':list(campos),'confirmacao':efeito}
