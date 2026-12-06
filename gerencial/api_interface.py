"""Indicators retain native sources and their own periods; heterogeneous facts are never summed."""
from datetime import date
from decimal import Decimal
from django.db import transaction
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator,InvalidPage
from django.http import JsonResponse
from django.urls import path
from django.utils import timezone
from pedidos.api_interface import contrato
from pedidos.perfis import pode
from pedidos.links_interface import link
from pedidos.projecao_interface import campo
from . import resumo, servicos
from urllib.parse import urlencode

def periodo(request):
 try:
  ano=int(request.GET.get('ano') or timezone.localdate().year);mes=int(request.GET['mes']) if request.GET.get('mes') else None
 except ValueError:raise ValidationError('Informe ano e mês válidos.')
 if not 2020<=ano<=2100 or mes is not None and not 1<=mes<=12:raise ValidationError('Período fora do intervalo disponível.')
 return ano,mes

def valor(v):
 if isinstance(v,Decimal):return str(v)
 if isinstance(v,dict):return {str(k):valor(x) for k,x in v.items()}
 if isinstance(v,(list,tuple)):return [valor(x) for x in v]
 if hasattr(v,'_meta'):return {'id':v.pk,'rotulo':str(v)}
 return v

def numero(id,titulo,v,unidade,periodo,estado,fonte,url,user):
 return {'id':id,'titulo':titulo,'valor':str(v) if isinstance(v,Decimal) else v,'centavos':int(v*100) if isinstance(v,Decimal) else None,'unidade':unidade,'periodo':periodo,'estado':estado,'fonte':fonte,'url_origem':link(user,url)}

def numeros(user,ano,mes):
 n=servicos.numeros(ano,mes);p=f'{mes:02d}/{ano}' if mes else str(ano);a=[]
 meta=[('bruto','Vendido em entregas conferidas',p,'conferido','Fornecimento.CONFERIDO → soma valor_bruto()','/fornecimentos/?situacao=conferido'),('taxa','Taxa administrativa das vendas conferidas',p,'conferido','Mesmas entregas → soma valor_taxa()','/fornecimentos/?situacao=conferido'),('liquido','Devido aos cooperados pelas vendas',p,'conferido','Bruto menos taxa das mesmas entregas','/fornecimentos/?situacao=conferido'),('a_caminho','Fornecimentos a caminho no ano',str(ano),'confirmado/entregue','Fornecimento confirmado/entregue por ano, sem filtro mensal nativo','/fornecimentos/?situacao=andamento'),('a_repassar','Saldos positivos a repassar hoje','saldo atual, todos os períodos','saldo positivo','Extrato de cada cooperado ativo, descontados repasses/adiantamentos/descontos','/portal/'),('trator_a_receber','Trator a receber à parte','saldo atual, todos os períodos','a_parte','Serviço.cobranca=a_parte; não é receita bancária confirmada','/trator/servicos/?situacao=a_parte'),('trator_no_extrato','Trator descontado no extrato',p,'extrato','Serviço.cobranca=extrato por conferido_em; já compõe o saldo do associado','/trator/servicos/?situacao=extrato')]
 for k,t,per,status,source,url in meta:a.append(numero(k,t,n[k],'BRL',per,status,source,url,user))
 a.append(numero('entregas','Entregas conferidas',n['entregas'],'entregas',p,'conferido','Quantidade das mesmas entregas que compõem vendido','/fornecimentos/?situacao=conferido',user))
 a.append(numero('n_a_caminho','Fornecimentos a caminho',n['n_a_caminho'],'fornecimentos',str(ano),'confirmado/entregue','Quantidade de fornecimentos confirmados/entregues no ano','/fornecimentos/?situacao=andamento',user))
 return contextualizar(a,ano,mes),n


def contextualizar(a,ano,mes):
 # Add period/context to all source links, with the same native date semantics as the metric.
 from calendar import monthrange
 start=date(ano,mes or 1,1);end=date(ano,mes or 12,monthrange(ano,mes or 12)[1])
 from urllib.parse import urlencode,urlsplit,parse_qs
 for metric in a:
  metric['comparacao_nativa']='/legado/gestao/numeros/?'+urlencode({'ano':ano,**({'mes':mes} if mes else {})})
  if metric['id'] in ('a_caminho','n_a_caminho') and metric['url_origem']:
   metric['url_origem']=metric['url_origem'].replace('situacao=andamento','estados=confirmado%2Centregue')
  if metric['url_origem'] and metric['id'] in ('bruto','taxa','liquido','entregas','a_caminho','n_a_caminho'):
   y=urlsplit(metric['url_origem']);q=parse_qs(y.query);q.update(inicio=[str(start if metric['id'] not in ('a_caminho','n_a_caminho') else date(ano,1,1))],fim=[str(end if metric['id'] not in ('a_caminho','n_a_caminho') else date(ano,12,31))]);metric['url_origem']=y.path+'?'+urlencode(q,doseq=True)
 for metric in a:
  if metric['id']=='trator_no_extrato' and metric['url_origem']:metric['url_origem']+='&'+urlencode({'conferido_inicio':str(start),'conferido_fim':str(end)})
 return a

@contrato(permissao='gerencial.ver')
def pendencias(request):
 with transaction.atomic():
  groups=servicos.pendencias(request.user);visible=[]
  for g in groups:
   if request.GET.get('area') and request.GET['area']!=g['area']:continue
   itens=[]
   for i in g['itens']:
    if request.GET.get('gravidade') and i['gravidade']!=request.GET['gravidade']:continue
    if request.GET.get('q') and request.GET['q'].casefold() not in i['texto'].casefold():continue
    itens.append({**i,'url_nativa':i['url'] if link(request.user,i['url']) else None,'url':link(request.user,i['url']),'orientacao':'Abrir a tarefa de origem' if link(request.user,i['url']) else 'A execução desta tarefa exige outro papel autorizado.'})
   visible.extend({'area':g['area'],**i,'unidade':'ocorrências no alerta','fonte':'gerencial.servicos.pendencias; regras e consultas do módulo de origem','periodo':'situação atual'} for i in itens)
  if request.GET.get('gravidade') and request.GET['gravidade'] not in ('urgente','atencao','info'):raise ValidationError('Gravidade inválida.')
  try:p=Paginator(visible,12).page(request.GET.get('pagina','1'))
  except InvalidPage:raise ValidationError('Página fora do resultado.')
  indicators=[]
  if pode(request.user,'gerencial.financeiro'):indicators,_=numeros(request.user,timezone.localdate().year,timezone.localdate().month)
  atual=timezone.now()
 resumos=[r for r in (resumo.ultimo('diario'),resumo.ultimo('semanal')) if r] if pode(request.user,'gerencial.financeiro') else None
 return JsonResponse({'versao':1,'resumos':resumos,'pode_gerar_resumo':pode(request.user,'gerencial.financeiro'),'titulo':'Gestão e pendências','periodo':'situação atual','atualizado_em':atual,'fontes':['gerencial.servicos.pendencias','gerencial.servicos.numeros quando autorizado'],'indicadores':indicators,'pendencias':list(p),'totais':{'alertas_filtrados':len(visible),'ocorrencias_nos_alertas':sum(x['n'] for x in visible),'urgentes_filtrados':sum(x['gravidade']=='urgente' for x in visible)},'areas':[g['area'] for g in groups],'filtros':{'area':request.GET.get('area',''),'gravidade':request.GET.get('gravidade',''),'q':request.GET.get('q','')},'paginacao':{'pagina':p.number,'paginas':p.paginator.num_pages,'total':p.paginator.count,'tamanho':12},'pode_numeros':pode(request.user,'gerencial.financeiro'),'limites':'Um fato pode gerar mais de um alerta. Taxa e devido ao cooperado compõem o vendido. Repasses, documentos fiscais e pagamentos têm fontes e estados próprios; os indicadores não são parcelas de um único total.'},json_dumps_params={'ensure_ascii':False})

@contrato(permissao='gerencial.financeiro')
def painel_numeros(request):
 ano,mes=periodo(request)
 with transaction.atomic():a,n=numeros(request.user,ano,mes);atual=timezone.now()
 a=contextualizar(a,ano,mes)
 return JsonResponse({'versao':1,'titulo':'Números e fontes','ano':ano,'mes':mes,'atualizado_em':atual,'indicadores':a,'estados_por_fonte':fatos(request.user,ano,mes),'decomposicao':valor({k:n[k] for k in ('por_programa','por_cooperado','por_produto','meses','devedores')}),'limites':'Os recortes são nativos: confirmado/entregue usa o ano, vendido usa ano/mês; saldos atuais abrangem todos os períodos. Os grupos por cooperado/produto mostram os dez maiores, como na tela de origem. Não representam autorização fiscal, repasse ou pagamento bancário.'},json_dumps_params={'ensure_ascii':False})



def fontes_fatos(user):
 from pedidos.models import Pedido
 from fornecimentos.models import Fornecimento,Lancamento,NotaFiscal
 from recibos.models import Entrega,Recibo
 from fiscal.models import Nota
 from financeiro.models import Movimento
 candidates={
  'pedidos':('pedidos',Pedido,'data_entrega',lambda o:o.status,None,lambda o:f'/app/pedidos/pedidos/{o.pk}/'),
  'fornecimentos':('fornecimentos.ver',Fornecimento,'data_entrega',lambda o:o.status,lambda o:o.valor_bruto(),lambda o:f'/app/fornecimentos/detalhe/{o.pk}/'),
  'entregas':('recibos.ver',Entrega,'data',lambda o:o.status,None,lambda o:f'/app/recibos/?rede={o.rede_id}&data={o.data}'),
  'recibos':('recibos.ver',Recibo,'data',lambda o:o.status,lambda o:Decimal(str(o.dados.get('total',0))),lambda o:f'/api/v1/recibos/{o.pk}/pdf/'),
  'nfe':('fiscal.ver',Nota,'emissao__date',lambda o:o.status,lambda o:o.valor_total,lambda o:f'/app/fiscal/notas/{o.pk}/'),
  'notas_produtor':('fornecimentos.ver',NotaFiscal,'emissao',lambda o:o.status,lambda o:o.valor,lambda o:f'/app/fornecimentos/notas/{o.pk}/'),
  'repasses':('fornecimentos.ver',Lancamento,'data',lambda o:o.tipo,lambda o:o.valor,lambda o:f'/app/fornecimentos/cooperados/{o.cooperado_id}/'),
  'movimentos':('financeiro.ver',Movimento,'data',lambda o:o.tipo+' / '+o.situacao(),lambda o:o.valor,lambda o:f'/app/financeiro/consulta/{o.pk}/'),
 }
 return {k:v for k,v in candidates.items() if pode(user,v[0])}

def consulta_fatos(user,tipo,ano,mes):
 from django.core.exceptions import PermissionDenied
 config=fontes_fatos(user).get(tipo)
 if config is None:raise PermissionDenied
 _,m,data,state,value,url=config
 q=m.objects.filter(**{data+'__year':ano})
 if mes:q=q.filter(**{data+'__month':mes})
 return config,q

def fatos(user,ano,mes):
 out=[]
 for tipo in fontes_fatos(user):
  config,qs=consulta_fatos(user,tipo,ano,mes);_,m,data,state,value,url=config;groups={}
  for obj in qs:
   st=state(obj);r=groups.setdefault(st,{'estado':st,'quantidade':0,'valor':Decimal('0') if value else None})
   r['quantidade']+=1
   if value:r['valor']+=value(obj) or Decimal('0')
  rows=[]
  for st,row in sorted(groups.items()):
   rows.append({**row,'valor':str(row['valor']) if row['valor'] is not None else None,'url_origem':'/app/gestao/fontes/'+tipo+'/?'+urlencode({'ano':ano,'mes':mes or '', 'estado':st})})
  out.append({'id':tipo,'titulo':str(m._meta.verbose_name_plural),'fonte':m._meta.label_lower,'campo_periodo':data,'periodo':f'{mes:02d}/{ano}' if mes else str(ano),'estados':rows,'sem_data':m.objects.filter(**{data+'__isnull':True}).count() if m._meta.get_field(data.split('__')[0]).null else 0,'limite':'Fontes distintas: não somar entre módulos. Recibos usam total do snapshot; NF-e autorizada não comprova pagamento; repasse é registro do extrato, movimento usa competência.'})
 return out

@contrato(permissao='gerencial.ver')
def origem_fatos(request,tipo):
 ano,mes=periodo(request);config,q=consulta_fatos(request.user,tipo,ano,mes);_,m,data,state,value,url=config
 estado=request.GET.get('estado','');objects=[o for o in q.order_by('pk') if not estado or state(o)==estado]
 try:p=Paginator(objects,50).page(request.GET.get('pagina','1'))
 except InvalidPage:raise ValidationError('Página fora do resultado.')
 return JsonResponse({'versao':1,'titulo':'Origem · '+str(m._meta.verbose_name_plural),'dados':{'registros':[{'id':o.pk,'estado':state(o),'valor':str(value(o)) if value else None,'url_tarefa':url(o)} for o in p]},'acoes':[],'links':[{'titulo':'Voltar ao período','url':'/app/gestao/numeros/?'+urlencode({'ano':ano,'mes':mes or ''})}],'filtros':[],'arquivos':[],'paginacao':{'pagina':p.number,'paginas':p.paginator.num_pages,'total':p.paginator.count,'tamanho':50},'limites':f'Fonte {m._meta.label_lower}; campo {data}; período {mes or "ano todo"}/{ano}; estado {estado or "todos"}. Documentos permanecem nos emissores autenticados.'},json_dumps_params={'ensure_ascii':False})
@contrato(metodo='POST',permissao='gerencial.financeiro')
def gerar_resumo(request):
 from pedidos.api_interface import corpo
 tipo=corpo(request).get('tipo')
 if tipo not in resumo.TIPOS:raise ValidationError('Tipo de resumo inválido.')
 if resumo.gerando(tipo):return JsonResponse({'ok':True,'mensagem':'O resumo já está sendo escrito. Leva cerca de um minuto.'})
 resumo.gerar(tipo,request.user)
 return JsonResponse({'ok':True,'mensagem':'O assistente está escrevendo o resumo. Leva cerca de um minuto; a página atualiza sozinha.'})
urlpatterns=[path('resumo/gerar/',gerar_resumo),path('',pendencias),path('numeros/',painel_numeros),path('fontes/<str:tipo>/',origem_fatos)]
