from django.http import JsonResponse
from django.urls import path
from django.utils import timezone
from .api_interface import contrato
from . import consulta_auditoria as consulta
from .projecao_interface import campo

def contrato_lista(request,r):
 from urllib.parse import urlencode
 retorno='/app/auditoria/'+('?' + request.GET.urlencode() if request.GET else '')
 for evento in r['eventos']:evento['url_detalhe']+='?'+urlencode({'retorno':retorno})
 p=r['pagina'];f=r['filtros'];campos=[campo('inicio','Data inicial',f['inicio'],tipo='date'),campo('fim','Data final',f['fim'],tipo='date'),campo('modelo','Fonte histórica',f['modelo'],tipo='select',opcoes=r['fontes']),campo('autor','Identificador do autor',f['autor']),campo('objeto','Identificador do objeto',f['objeto']),campo('acao','Ação',f['acao'],tipo='select',opcoes=[{'id':k,'rotulo':v} for k,v in consulta.origem.ACOES.items()]),campo('q','Texto ou motivo',f['q'])]
 query=request.GET.copy();query.pop('pagina',None);query['formato']='csv'
 return {'versao':1,'titulo':'Auditoria e histórico','dados':{'eventos':r['eventos']},'eventos':r['eventos'],'filtros':campos,'acoes':[],'links':[{'titulo':'Consultar eventos','url':'/app/auditoria/'}],'arquivos':[{'titulo':'Exportar eventos filtrados em CSV','url':'/api/v1/auditoria/?'+query.urlencode()}],'paginacao':{'pagina':p.number,'paginas':p.paginator.num_pages,'total':p.paginator.count,'tamanho':50},'atualizado_em':timezone.now(),'limites':f'Consulta imutável às trilhas existentes; máximo de {r["limite"]} eventos por filtro. '+('Resultado limitado: refine o período ou a fonte.' if r['truncado'] else 'Dados restritos são omitidos; documento oficial deve ser conferido na origem.')}
@contrato(permissao='auditoria')
def lista(request):
 r=consulta.buscar(request)
 if request.GET.get('formato')=='csv':return consulta.exportar(request,r)
 return JsonResponse(contrato_lista(request,r),json_dumps_params={'ensure_ascii':False})
@contrato(permissao='auditoria')
def detalhe(request,app,modelo,history_id):
 r=consulta.registro(request,app,modelo,history_id)
 retorno=request.GET.get('retorno','/app/auditoria/')
 if not (retorno=='/app/auditoria/' or retorno.startswith('/app/auditoria/?')) or any(x in retorno for x in ('\r','\n')):retorno='/app/auditoria/'
 return JsonResponse({'versao':1,'titulo':'Detalhe do evento histórico','dados':{'evento':r},'acoes':[],'arquivos':[],'links':[{'titulo':'Voltar à consulta','url':retorno}]+([{'titulo':'Abrir origem com permissão','url':r['url_origem']}] if r['url_origem'] and not r['registro_removido'] else []),'limites':'Somente consulta. Não restaura versão, não altera documento e não comprova a legitimidade do registro.'},json_dumps_params={'ensure_ascii':False})
urlpatterns=[path('',lista),path('<str:app>/<str:modelo>/<int:history_id>/',detalhe)]
