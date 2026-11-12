"""Private first tasks and canonical support destinations, from existing authorized Django data."""
from django.http import JsonResponse
from django.utils import timezone
from django.db import transaction
from .api_interface import contrato
from .perfis import pode,perfil
from .navegacao import menu,mobile,cadastros,item
from .links_interface import link

def tarefa(titulo,situacao,detalhe,rotulo,href,fonte,periodo='situação atual'):
 return {'titulo':titulo,'situacao':situacao,'detalhe':detalhe,'acao':{'titulo':rotulo,'href':href},'fonte':fonte,'periodo':str(periodo)}

def primeira(user):
 p=perfil(user);hoje=timezone.localdate();co=getattr(user,'cooperado',None)
 fallback=tarefa('Sua rotina começa aqui','Consulta disponível','Escolha uma das tarefas permitidas para sua conta.','Ver opções da conta','/app/conta/','Sessão autenticada')
 if p=='cliente' and co is None:
  escola=getattr(user,'cliente',None)
  if escola is None:return fallback
  from pedidos import prazo
  from .models import Pedido
  ctx=prazo.info_prazo();entrega=ctx['entrega'];pedido=escola.pedidos.filter(status=Pedido.ATIVO,data_entrega=entrega).first()
  info=f'Entrega em {entrega:%d/%m/%Y}. '+('Prazo de pedidos aberto.' if ctx['aberto'] else 'Prazo de pedidos encerrado; consulte a reabertura na tela do pedido.')
  return tarefa('Seu pedido da próxima entrega','Pedido ativo' if pedido else 'Nenhum pedido ativo para a entrega',info,'Abrir pedido e comprovante' if pedido else 'Conferir prazo e fazer pedido',f'/app/pedidos/pedidos/{pedido.pk}/' if pedido else '/app/pedidos/escola/','Pedidos da sua escola e prazo vigente',entrega)
 if p=='cooperado' and co is not None:
  from fornecimentos.models import Fornecimento,NotaFiscal
  f=co.fornecimentos.filter(status=Fornecimento.ATRIBUIDO).order_by('data_entrega','pk').first()
  if f:return tarefa('Uma atribuição espera sua resposta','Aguardando sua resposta',f'{f.produto} · entrega em {f.data_entrega:%d/%m/%Y}. Confira a quantidade e responda.','Abrir atribuição',f'/app/fornecimentos/detalhe/{f.pk}/','Seus fornecimentos atribuídos',f.data_entrega)
  nota=co.notas.filter(status=NotaFiscal.CORRIGIR).first()
  if nota:return tarefa('Confira a pendência da sua nota','Correção solicitada','Consulte o parecer da equipe e os documentos desta nota.','Consultar nota',f'/app/fornecimentos/notas/{nota.pk}/','Suas notas do produtor')
  f=co.fornecimentos.filter(status=Fornecimento.CONFIRMADO,data_entrega__gte=hoje).order_by('data_entrega','pk').first()
  if f:return tarefa('Sua próxima entrega','Confirmada',f'{f.produto} · {f.data_entrega:%d/%m/%Y}.','Abrir entrega',f'/app/fornecimentos/detalhe/{f.pk}/','Seus fornecimentos confirmados',f.data_entrega)
  return tarefa('Seus fornecimentos e documentos','Consulta disponível','Não há atribuição aguardando resposta. Consulte entregas, notas e extrato da sua conta.','Consultar fornecimentos','/app/fornecimentos/portal/','Portal do próprio cooperado')
 if p=='operador' and pode(user,'trator.ver'):
  from trator.models import Servico
  s=Servico.objects.filter(operador=user,status__in=[Servico.AGENDADO,Servico.ANDAMENTO]).order_by('data_agendada','hora_agendada','pk').first()
  if s and pode(user,'trator.operar'):return tarefa('Sua ordem de serviço','Em execução' if s.status==Servico.ANDAMENTO else 'Agendada',f'{s.tipo} · '+(s.data_agendada.strftime('%d/%m/%Y') if s.data_agendada else 'data a conferir')+'. Confira a vistoria do dia e a próxima etapa.','Abrir execução',f'/app/trator/trator/servicos/{s.pk}/executar/','Serviço atribuído ao operador da sessão',s.data_agendada or hoje)
  return tarefa('Agenda de serviços','Consulta disponível','Não há serviço agendado ou em execução atribuído a esta conta. Confira também a fila deste aparelho.','Consultar agenda','/app/trator/trator/','Agenda e operador da sessão')
 if p=='tecnico' and pode(user,'caderno.ver'):
  from caderno.models import Ciclo
  n=Ciclo.objects.filter(status__in=Ciclo.ATIVOS).count()
  return tarefa('Acompanhe os ciclos de produção','Ciclos em andamento' if n else 'Sem ciclos em andamento',f'{n} ciclo(s) planejado(s), plantado(s) ou em colheita no escopo da equipe. Selecione um ciclo para consultar ou registrar.','Consultar ciclos','/app/caderno/caderno/','Ciclos ativos da equipe técnica')
 if p=='administrador' and pode(user,'equipe'):
  return tarefa('Equipe e acessos','Consulta disponível','Confira as responsabilidades, a situação dos acessos e os cadastros de apoio da cooperativa.','Consultar equipe e acessos','/app/pedidos/cadastros/equipe/','Cadastro de equipe autorizado')
 if p=='tesoureiro' and pode(user,'financeiro.ver'):
  from financeiro.models import Movimento,LinhaExtrato
  n=LinhaExtrato.objects.filter(movimento__isnull=True,ignorada=False,excluida_em__isnull=True).count()
  if n:return tarefa('Conferir o extrato bancário','Aguardando conciliação',f'{n} linha(s) sem conciliação ou decisão de ignorar. Repasse e pagamento continuam em etapas separadas.','Abrir conciliação','/app/financeiro/extrato/','Linhas do extrato sem vínculo e não ignoradas')
  n=Movimento.objects.filter(cancelado=False,data_pagamento__isnull=True,tipo__in=['receita','despesa']).count()
  return tarefa('Movimentos a acompanhar','Em aberto' if n else 'Consulta disponível',f'{n} movimento(s) em aberto. Confira competência, vencimento, repasse e pagamento na origem.','Consultar financeiro','/app/financeiro/','Movimentos financeiros não cancelados e sem baixa')
 if p=='contador' and pode(user,'fiscal.ver'):
  from fiscal.models import Nota
  n=Nota.objects.filter(status=Nota.AUTORIZADA,emissao__year=hoje.year,emissao__month=hoje.month).count()
  return tarefa('Documentos fiscais do período','Consulta de documentos',f'{n} NF-e autorizada(s) com emissão neste mês. A autorização da nota e a confirmação de pagamento são registros diferentes.','Consultar NF-e','/app/fiscal/notas/?ano='+str(hoje.year),'NF-e por emissão; consulta conforme autorização',f'{hoje.month:02d}/{hoje.year}')
 if p=='secretario' and pode(user,'assembleias.ver'):
  from assembleias.models import Encontro
  n=Encontro.objects.filter(status__in=[Encontro.RASCUNHO,Encontro.CONVOCADA,Encontro.REALIZADA]).count()
  return tarefa('Assembleias e documentos','Documentação em andamento' if n else 'Consulta disponível',f'{n} encontro(s) em preparação, convocado(s) ou com ata a assinar. Confira versões e decisões antes de concluir.','Consultar assembleias','/app/assembleias/assembleias/','Encontros ainda sem ata assinada')
 if p=='administrativo' and pode(user,'fornecimentos.ver'):
  from fornecimentos.models import Fornecimento
  n=Fornecimento.objects.filter(status=Fornecimento.ENTREGUE).count()
  if n:return tarefa('Conferir entregas dos cooperados','Aguardando conferência',f'{n} fornecimento(s) registrado(s) como entregue(s). Confira quantidade, documento e responsável antes de concluir.','Abrir entregas a conferir','/app/fornecimentos/lista/?situacao=entregue','Fornecimentos com situação entregue')
  if pode(user,'recibos.ver'):
   from recibos.models import Entrega
   e=Entrega.objects.order_by('-data','pk').first()
   return tarefa('Conferência por data','Consulta disponível','Escolha a rede e a data. Situação da entrega, documentação e emissão são verificações separadas.','Conferir Recibos','/app/recibos/'+(f'?rede={e.rede.codigo}&data={e.data}' if e else ''),'Programação de entregas da rede',e.data if e else hoje)
 if pode(user,'gerencial.ver'):
  from gerencial.servicos import pendencias
  candidates=[(g['area'],i) for g in pendencias(user) for i in g['itens'] if link(user,i['url'])]
  candidates.sort(key=lambda pair:{'urgente':0,'atencao':1,'info':2}.get(pair[1]['gravidade'],3))
  if candidates:
   area,i=candidates[0]
   return tarefa(i['texto'],'Consulta de pendência' if p=='conselho_fiscal' else 'Pendência da rotina',f"{i['n']} ocorrência(s) · {area}. Confira o registro de origem e as ações permitidas.",'Consultar origem' if p=='conselho_fiscal' else 'Abrir tarefa de origem',link(user,i['url']),'Pendências da área autorizada: '+area)
  return tarefa('Gestão e pendências','Sem alertas no contexto','Consulte os indicadores com seus períodos e fontes. Contagens de áreas diferentes não formam um total único.','Consultar gestão','/app/gestao/','Pendências permitidas para a sessão')
 return fallback

@contrato()
def rotina(request):
 with transaction.atomic():p=primeira(request.user);groups=menu(request.user,request);atual=timezone.now()
 return JsonResponse({'versao':1,'titulo':'Minha rotina','atualizado_em':atual,'prioridade':p,'rotina':[i for g in groups for i in g['itens'] if i['href'] not in ['/app/',p['acao']['href']]],'mobile':mobile(request.user,request),'limite':'Tarefas calculadas apenas no escopo autorizado. A situação da fila é consultada neste aparelho, para a conta original.'},json_dumps_params={'ensure_ascii':False})
@contrato()
def catalogo(request):
 return JsonResponse({'versao':1,'titulo':'Cadastros gerais','itens':cadastros(request.user,request)},json_dumps_params={'ensure_ascii':False})
