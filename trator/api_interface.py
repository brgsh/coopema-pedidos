"""Trator operational contracts. Offline writes stay at native, proof-checked endpoints."""
from django.urls import path
from pedidos.api_interface import contrato
from pedidos.api_projecao import executar
from pedidos.api_campo import resposta,esquema,acao,campo,oculto,escolha,versao,conferir_versao,formulario_captura
from pedidos.perfis import pode
from .views import _pode_registrar
P='/api/v1/trator/'

def construir(request,match,c):
 n=match.url_name;url=request.path+('?' +request.GET.urlencode() if request.GET else '');actions=[];files=[];links=[];filters=[];capture=None;portal=n in {'meus_servicos','meu_servico'};gerir=pode(request.user,'trator.gerir');operar=pode(request.user,'trator.operar');config=pode(request.user,'configuracao')
 obj=next((c[k] for k in ('servico','equipamento','pergunta','tipo') if c.get(k) is not None),None)
 def add(t,fs=(),a='',e='O sistema confere permissão, objeto e estado antes de gravar; somente dados fictícios.'):
  ff=list(fs)
  if obj is not None and not portal:ff.append(oculto('versao',versao(obj)))
  actions.append(acao(t,url,ff,a,e))
 def link(t,p):links.append({'titulo':t,'url':'/app/trator/'+p})
 if n=='trator':filters=[campo('data','Dia da agenda',str(c.get('dia','')),tipo='date')]
 if n=='servicos_trator':filters=[campo('conferido_inicio','Conferido a partir de',c.get('conferido_inicio',''),tipo='date'),campo('conferido_fim','Conferido até',c.get('conferido_fim',''),tipo='date'),campo('q','Protocolo, associado ou local',c.get('busca','')),campo('situacao','Situação',c.get('situacao',''),tipo='select',opcoes=[{'id':k,'rotulo':v} for k,v in [*c.get('status',[]),*c.get('cobrancas',[])]])]
 if n in {'trator','servicos_trator'} and gerir:link('Registrar solicitação pela equipe','trator/servicos/novo/')
 if n in {'servico_trator_novo','meus_servicos'}:add('Solicitar serviço de trator',esquema(c['form']),e='Cria solicitação; horário, equipamento e valor ainda dependem da aprovação/agendamento. Não envia mensagem ou cobrança real.')
 if n in {'servico_trator','meu_servico'}:
  s=c['servico'];ef=f'{s}; estado {s.get_status_display()}; origem {s.ciclo_id or "solicitação"}. '
  c={**c,'estimativa':{k+'_centavos':int(v*100) for k,v in s.estimativa().items()},'valor_calculado':{'horas':s.horas(),'horas_a_cobrar':s.horas_a_cobrar(),'valor_hora_centavos':int(s.valor_hora*100) if s.valor_hora is not None else None,'valor_total_centavos':int(s.valor_total()*100) if s.horas() is not None else None,'cobranca':s.get_cobranca_display()}}
  if s.foto:files.append({'titulo':'Foto do serviço','url':P+f'trator/servicos/{s.pk}/foto/'})
  if s.mostra_comprovante():files.append({'titulo':'Comprovante autenticado','url':P+f'trator/servicos/{s.pk}/comprovante/'})
  for o in c['ordens']:
   if o.status=='finalizada':files.append({'titulo':'Imprimir OS '+o.numero(),'url':P+f'trator/os/{o.pk}/imprimir/'})
  if portal:
   if s.status in ('solicitado','agendado'):add('Cancelar solicitação',[campo('motivo','Motivo',obrigatorio=True)],'cancelar',ef+'Cancela antes da execução; mantém histórico.')
   if s.status=='executado':add('Confirmar serviço executado',a='confirmar',e=ef+'Confirma horas/serviço; cobrança exige conferência da equipe.');add('Apontar divergência',[campo('texto','O que está diferente',tipo='textarea',obrigatorio=True)],'divergencia',e=ef+'Registra divergência antes da conferência.')
  else:
   if gerir and s.status in ('solicitado','agendado'):
    add('Aprovar e agendar serviço',esquema(c['agendar_form']),'agendar',e=ef+'Copia preço e taxa atuais; conflito de agenda gera aviso conforme regra nativa, manutenção impede agendamento.')
    for code,title in [('recusar','Recusar solicitação'),('cancelar','Cancelar a pedido do associado')]:add(title,[campo('motivo','Motivo',obrigatorio=True)],code,e=ef+'Registra o motivo visível ao associado.')
   if gerir and s.a_conferir():add('Conferir serviço e cobrança',esquema(c['conferir_form']),'conferir',e=ef+'Calcula valor no servidor; cobrança em extrato gera desconto no extrato fictício do associado. Não envia cobrança externa.')
   if gerir and s.cobranca=='a_parte':add('Marcar pagamento registrado',a='pago',e=ef+'Registra pagamento informado; não executa operação bancária.')
   if operar and _pode_registrar(request.user,s) and s.status in ('agendado','andamento'):link('Executar serviço, com fila offline',f'trator/servicos/{s.pk}/executar/')
 if n=='ordem_servico':
  s=c['servico'];o=c['ordem']
  if c['pode_registrar']:link('Registrar próxima etapa',f'trator/servicos/{s.pk}/executar/')
  files.append({'titulo':'Imprimir ordem de serviço','url':P+f'trator/os/{o.pk}/imprimir/'})
  for r in c['registros']:
   for qual,field in [('trator',r.foto_trator),('horimetro',r.foto_horimetro)]:
    if field:files.append({'titulo':'Foto '+qual+' · '+r.etapa,'url':P+f'trator/registros/{r.pk}/foto/{qual}/'})
 if n=='equipamentos' and gerir:link('Novo equipamento','trator/equipamentos/novo/')
 if n in {'equipamento_novo','equipamento_editar'} and gerir:add('Salvar equipamento',esquema(c['form']))
 if n=='equipamento':
  e=c['equipamento'];filters=[campo('ano','Ano',str(c['ano']))]
  if gerir:
   link('Editar equipamento',f'trator/equipamentos/{e.pk}/editar/');add('Registrar manutenção',esquema(c['form']),e='Registra manutenção e indisponibilidade; não cria pagamento financeiro automaticamente.')
   for m in c['manutencoes']:
    if not m.fim:add('Liberar equipamento da manutenção '+str(m.pk),[oculto('liberar',m.pk)],e=f'{e}: encerra esta manutenção na data atual; a vistoria do dia continua necessária.')
  for v in c['vistorias']:
   for qual,f in [('equipamento',v.foto),('horimetro',v.foto_horimetro)]:
    if f:files.append({'titulo':'Foto da vistoria '+str(v.pk)+' · '+qual,'url':P+f'trator/vistorias/{v.pk}/foto/{qual}/'})
 if n in {'trator_checklist','trator_pergunta'} and gerir:add('Salvar pergunta de checklist',esquema(c['form']),e='Altera o checklist usado pelos próximos registros; não reescreve snapshots recebidos. Confira pendências offline antes de mudar configuração.')
 if n in {'trator_precos','trator_preco_editar'} and config:
  add('Salvar tipo e valor do serviço',[oculto('form','tipo'),*esquema(c['form'])],e='Vale para próximos agendamentos; valores já agendados não são recalculados.')
  add('Salvar expediente e deslocamento',[oculto('form','taxa'),*esquema(c['taxa_form'])],e='Altera configuração futura de atendimento e taxa; não cobra serviço existente.')
 if n=='executar':capture={'tipo':'execucao','estado':c['estado'],'formularios':[formulario_captura(form,key,title) for key,title,form in c['formularios']]}
 if n=='vistoria':capture={'tipo':'vistoria','estado':c['estado'],'blocos':[{'id':b['equipamento'].pk,'nome':str(b['equipamento']),'tipo':b['equipamento'].tipo,'horimetro':str(b['equipamento'].horimetro),'url':f'/trator/vistoria/{b["equipamento"].pk}/enviar/','formulario':formulario_captura(b['form'],'vistoria','Vistoria')} for b in c['blocos']]}
 titles={'trator':'Agenda do trator','servicos_trator':'Solicitações e serviços','servico_trator':'Serviço, execução e conferência','meu_servico':'Meu serviço de trator','meus_servicos':'Meus serviços de trator','equipamentos':'Equipamentos e disponibilidade','equipamento':'Equipamento, manutenção e vistorias','trator_checklist':'Checklist do operador','trator_pergunta':'Pergunta de checklist','trator_precos':'Preços e atendimento','trator_preco_editar':'Editar serviço e preço','executar':'Execução do serviço','vistoria':'Vistoria da manhã','ordem_servico':'Ordem de serviço'}
 return resposta(titles.get(n,'Trator'),c,actions,files,links,filters,portal,capture)
@contrato(metodo=('GET','POST'))
def interface(request,caminho='trator/'):
 return executar(request,'trator',caminho,construir,antes=lambda m:conferir_versao(request,'trator',m))
urlpatterns=[path('',interface),path('<path:caminho>',interface)]
