"""Caderno tasks over native views; queued sends keep their canonical native URLs."""
from django.urls import path
from django.utils import timezone
from django.http import Http404,JsonResponse
from pedidos.api_interface import contrato
from pedidos.api_projecao import executar
from pedidos.api_campo import resposta,esquema,acao,campo,oculto,escolha,versao,conferir_versao,formulario_captura
from pedidos.perfis import pode
P='/api/v1/caderno/'

def construir(request,match,c):
 n=match.url_name;url=request.path+('?' +request.GET.urlencode() if request.GET else '');actions=[];files=[];links=[];filters=[];capture=None;portal=n.startswith('meu') or n=='caderno_campo';edit=pode(request.user,'caderno.editar');cfg=pode(request.user,'caderno.configurar')
 obj=next((c[k] for k in ('ciclo','cultura','responsavel','reuniao') if c.get(k) is not None),None)
 def add(title,fs=(),code='',u=url,e='Registra no caderno com estado, fonte, autoria e histórico nativos. Não comprova documento oficial.'):
  fields=list(fs)
  if obj is not None and not portal:fields.append(oculto('versao',versao(obj)))
  actions.append(acao(title,u,fields,code,e))
 def link(t,p):links.append({'titulo':t,'url':'/app/caderno/'+p})
 if n=='caderno':
  filters=[campo('q','Cooperado, propriedade ou lote',c['busca']),campo('situacao','Situação',c['situacao'],tipo='select',opcoes=[{'id':'ativos','rotulo':'Ativos'}]+[{'id':k,'rotulo':v} for k,v in c['status']]),escolha('cultura','Cultura',c['culturas'],request.GET.get('cultura',''))]
  if edit:link('Novo compromisso de plantio','caderno/ciclos/novo/')
 if n=='ciclo_novo':
  filters=[escolha('cooperado','Cooperado',c['cooperados'],request.GET.get('cooperado','')),escolha('reuniao','Reunião de origem',c['reunioes'],request.GET.get('reuniao',''))]
  if c.get('formset'):
   fs=esquema(c['formset'].management_form)
   for i,f in enumerate(c['formset'].forms,1):
    for x in esquema(f):x['label']='Linha '+str(i)+' · '+x['label'];x['obrigatorio']=False;fs.append(x)
   if c.get('reuniao'):fs.append(oculto('reuniao',c['reuniao'].pk))
   fs.append(campo('proximo','Abrir próximo cooperado após registrar',tipo='checkbox'))
   add('Registrar compromissos',fs,e='Aplica todas as linhas ou nenhuma; pode gerar solicitações de trator do modelo da cultura, sem aprovar ou cobrar serviço.')
 if n in {'ciclo','meu_ciclo'}:
  ci=c['ciclo'];effect=f'{ci}; estado {ci.get_status_display()}; área {ci.area}; unidade {ci.cultura.unidade()}. '
  if c['pode_registrar']:
   names={'plantio':'Registrar plantio','aplicacao':'Registrar aplicação de insumo','operacao':'Registrar trato cultural','colheita':'Registrar colheita e lote','ocorrencia':'Registrar ocorrência'}
   for key,form in c['forms'].items():
    if key=='plantio' and ci.status!='planejado' or key=='colheita' and not ci.plantio:continue
    add(names[key],esquema(form),key,e=effect+'O servidor confere datas, campos e o ciclo; registre apenas dados fictícios.')
  if edit and not portal and c['ativo']:
   if ci.status=='planejado':add('Reprogramar plantio',[campo('data','Nova data',tipo='date',obrigatorio=True),campo('motivo','Motivo',obrigatorio=True)],'reprogramar',e=effect+'Reprograma pedidos de trator ainda não agendados; agendados exigem combinação com a equipe.')
   else:add('Encerrar ciclo',code='encerrar',e=effect+'Impede novos registros; mantém histórico e documentos.')
   add('Cancelar compromisso',[campo('motivo','Motivo',obrigatorio=True)],'cancelar',e=effect+'Cancela ciclo e pedidos de trator que não começaram; não apaga o histórico.')
  for ev in c['eventos']:
   o=ev['obj'];tipo='receituario' if ev['tipo']=='aplicacao' else 'ocorrencia' if ev['tipo']=='ocorrencia' else None
   if tipo and bool(getattr(o,'receituario_arquivo',None) if tipo=='receituario' else getattr(o,'foto',None)):files.append({'titulo':'Arquivo: '+str(o),'url':P+f'caderno/arquivos/{tipo}/{o.pk}/'})
  c={**c,'servicos_trator':[{'rotulo':str(s),'status':s.status,'data_agendada':s.data_agendada,'data_desejada':s.data_desejada} for s in c['servicos_trator']]}
 if n in {'reuniao_nova','reuniao_editar'} and edit:add('Salvar reunião de planejamento',esquema(c['form']))
 if n=='reunioes' and edit:link('Nova reunião de planejamento','caderno/reunioes/nova/')
 if n=='reuniao':
  r=c['reuniao']
  if edit:link('Editar reunião',f'caderno/reunioes/{r.pk}/editar/');link('Compromissos desta reunião',f'caderno/ciclos/novo/?reuniao={r.pk}')
  if r.ata:files.append({'titulo':'Ata de planejamento anexada','url':P+f'caderno/arquivos/ata/{r.pk}/'})
 if n=='culturas' and cfg:link('Nova cultura','caderno/culturas/nova/')
 if n in {'cultura_nova','cultura_editar'} and cfg:
  add('Salvar cultura', [oculto('form','cultura'),*esquema(c['form'])])
  if c['cultura']:
   add('Incluir operação no modelo',[oculto('form','operacao'),*esquema(c['operacao_form'])],e='Afeta novos compromissos; pode gerar solicitação futura de trator, sem cobrança automática.')
   for o in c['operacoes']:add('Retirar operação '+str(o.pk),[oculto('remover',o.pk)])
 if n=='responsaveis' and cfg:link('Novo responsável técnico','caderno/responsaveis/novo/')
 if n in {'responsavel_novo','responsavel_editar'} and cfg:add('Salvar responsável técnico',esquema(c['form']))
 if n=='previsao_colheita':filters=[campo('inicio','Início das oito semanas',request.GET.get('inicio',''),tipo='date')];link('Oito semanas anteriores','caderno/previsao/?inicio='+c['anterior'].isoformat());link('Próximas oito semanas','caderno/previsao/?inicio='+c['proxima'].isoformat())
 if n in {'caderno_cooperado','meu_caderno'}:
  co=c['cooperado']
  if edit or portal:add('Guardar nota de insumo',esquema(c['form']))
  files += [{'titulo':'Nota de insumo '+str(x),'url':P+f'caderno/arquivos/nota/{x.pk}/'} for x in c['notas'] if x.arquivo]
  files.append({'titulo':'Imprimir caderno','url':P+('portal/caderno/imprimir/' if portal else f'caderno/cooperados/{co.pk}/imprimir/')})
  if portal:link('Registrar no campo sem internet','portal/caderno/campo/')
 if n in {'meus_lotes','lotes_entrega'}:
  f=c['f'];add('Vincular lotes à entrega',[campo('lotes','Lotes desta entrega',[str(x) for x in c['marcados']],tipo='select',multiplo=True,opcoes=[{'id':x.pk,'rotulo':str(x)} for x in c['possiveis']])],e=f'Entrega {f}; lotes precisam corresponder ao produtor, produto e data; seleção substitui vínculo, com histórico.')
 if n=='caderno_campo':capture={'tipo':'caderno','estado':c['estado'],'formularios':[formulario_captura(form,key,key) for key,form in c['forms'].items()]}
 titles={'caderno':'Caderno de campo','ciclo_novo':'Compromissos de plantio','ciclo':'Ciclo, registros e rastreabilidade','meu_ciclo':'Minha lavoura','reunioes':'Planejamento e reuniões','reuniao':'Reunião e compromissos','culturas':'Culturas e modelos','responsaveis':'Responsáveis técnicos','previsao_colheita':'Previsão de colheita','meu_caderno':'Meu caderno de campo','caderno_cooperado':'Caderno do associado','caderno_campo':'Registrar no campo','meus_lotes':'Lotes da entrega'}
 return resposta(titles.get(n,'Caderno de campo'),c,actions,files,links,filters,portal,capture)
@contrato(metodo=('GET','POST'))
def interface(request,caminho='caderno/'):
 import re
 m=re.fullmatch(r'caderno/entregas/(\d+)/lotes/',caminho)
 if m and request.method=='GET':
  from django.core.exceptions import PermissionDenied
  from django.shortcuts import get_object_or_404
  from fornecimentos.models import Fornecimento
  from . import servicos
  from types import SimpleNamespace
  if not pode(request.user,'fornecimentos.editar'):raise PermissionDenied
  f=get_object_or_404(Fornecimento,pk=int(m[1]))
  c={'f':f,'possiveis':servicos.lotes_possiveis(f),'marcados':set(f.lotes.values_list('colheita_id',flat=True))}
  return JsonResponse(construir(request,SimpleNamespace(url_name='lotes_entrega'),c),json_dumps_params={'ensure_ascii':False})
 return executar(request,'caderno',caminho,construir,antes=lambda m:conferir_versao(request,'caderno',m))
urlpatterns=[path('',interface),path('<path:caminho>',interface)]
