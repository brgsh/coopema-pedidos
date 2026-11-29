"""Shared transport around native views; domains supply their task contracts."""
from django.contrib import messages
from django.contrib.messages import get_messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse,QueryDict,Http404
from django.urls import resolve,Resolver404
from pedidos.api_interface import contrato,corpo,erro
from pedidos.projecao_interface import Projecao

def executar(request,modulo,caminho,construir,antes=None):
    original=('/financeiro/' if modulo=='financeiro' else '/')+caminho
    try:match=resolve(original)
    except Resolver404:raise Http404
    permitidos={'cooperados':{'cooperados.views','cooperados.views_associados','cooperados.views_capital'}}
    if match.url_name in {'caderno_enviar','executar_enviar','vistoria_enviar'}:raise Http404
    if match.func.__module__ not in permitidos.get(modulo,{modulo+'.views'}):raise Http404
    if request.method=='POST' and request.content_type=='application/json':
        q=QueryDict(mutable=True)
        for k,v in corpo(request).items():
            if isinstance(v,list) and k in ('entrega','auxiliares','presente','lotes','cooperados','servicos','equipamentos','nota_produtor'):q.setlist(k,[str(x) for x in v])
            elif v is None:q[k]=''
            elif isinstance(v,bool):q[k]='on' if v else ''
            elif type(v) in (str,int,float):q[k]=str(v)
            else:raise ValidationError('Envie campos simples ou a seleção de entregas.')
        request.POST=q
    request._projecao_interface_v1=match.url_name not in {'encontro_edital','encontro_ata','encontro_presenca','caderno_imprimir','meu_caderno_imprimir','ordem_imprimir','servico_trator_comprovante'}
    def chamar():
        if antes:antes(match)
        return match.func(request,**match.kwargs)
    # Native views acquire their rows inside these transactions. Errors caught by
    # native fiscal flows retain the pending/uncertain transmission evidence.
    if request.method=='POST':
        with transaction.atomic():res=chamar()
    else:res=chamar()
    avisos=[{'nivel':m.level,'texto':str(m)} for m in get_messages(request)]
    if isinstance(res,Projecao):
        if res.contexto.get('duplicados'):
            return erro('duplicidade','Há lançamentos semelhantes. Confira os candidatos; somente o papel autorizado pode justificar nova inclusão.',422,{'geral':[str(x['movimento'])+': '+', '.join(x['motivos']) for x in res.contexto['duplicados']]})
        invalidos=[]
        for f in res.contexto.values():
            errors=getattr(f,'errors',None)
            if isinstance(errors,list):
                invalidos.extend(str(e) for linha in errors for es in linha.values() for e in es)
                invalidos.extend(str(e) for e in f.non_form_errors())
            elif hasattr(errors,'values'):invalidos.extend(str(e) for es in errors.values() for e in es)
        if invalidos or any(m['nivel']>=messages.ERROR for m in avisos):return erro('validacao','Confira as pendências antes de continuar.',422,{'geral':invalidos+[m['texto'] for m in avisos if m['nivel']>=messages.ERROR]})
        return JsonResponse(construir(request,match,res.contexto),json_dumps_params={'ensure_ascii':False})
    if res.status_code in (301,302,303):
        errors=[m['texto'] for m in avisos if m['nivel']>=messages.ERROR]
        if errors:return erro('validacao','Confira as pendências antes de continuar.',422,{'geral':errors})
        destino=res.get('Location','').split('#')[0]
        prefix='/api/v1/'+modulo+'/'
        if destino.startswith(prefix):destino=('/financeiro/' if modulo=='financeiro' else '/')+destino[len(prefix):]
        if destino.startswith('//') or not destino.startswith('/'):destino='/notas/' if modulo=='fiscal' else '/financeiro/' if modulo=='financeiro' else '/'+modulo+'/'
        return JsonResponse({'versao':1,'mensagem':' '.join(m['texto'] for m in avisos) or 'Ação registrada.','destino':destino})
    return res
