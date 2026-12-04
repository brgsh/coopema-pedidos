"""Layout nativo com os destinos e condições de acesso anteriores preservados."""
from django import template
from django.urls import reverse
register=template.Library()
def route_name_is_frete(name):
 return str(name or '').startswith('frete_')


@register.simple_tag(takes_context=True)
def navegacao_modelo(context):
 request=context.get('request');user=getattr(request,'user',None)
 if not user or not user.is_authenticated:return {'grupos':[],'mobile':[]}
 perms=context.get('permissoes',set());profile=context.get('perfil_usuario');area=context.get('area') or getattr(getattr(request.resolver_match,'func',None),'__module__','').split('.')[0];name=getattr(request.resolver_match,'url_name','');groups={};items=[]
 if request.path.startswith('/cadastros/'):area='cadastros'
 elif request.path.startswith('/admin-auditoria/'):area='auditoria'
 def add(group,title,route,icon='lista',active=False):
  item={'titulo':title,'href':reverse(route),'icone':icon,'ativo':active};groups.setdefault(group,[]).append(item);items.append(item)
 def badge(key):return ' ('+str(context[key])+')' if context.get(key) else ''
 add('Início','Minha rotina','portal' if profile=='cooperado' and not user.is_staff else 'inicio','inicio',request.path=='/' or name=='portal')
 if user.is_staff:
  for group,title,route,perm,icon,key in [
   ('Pedidos e entregas','Painel','admin_painel','pedidos','pedidos','pedidos'),('Início','Visão geral','visao_geral','gerencial.ver','gestao','gerencial'),('Pedidos e entregas','Fornecimentos','distribuir','fornecimentos.ver','entregas','fornecimentos'),('Pedidos e entregas','Recibos','recibos','recibos.ver','recibos','recibos'),('Fiscal e financeiro','Financeiro','financeiro','financeiro.ver','financeiro','financeiro'),('Fiscal e financeiro','Notas fiscais','fiscal_notas','fiscal.ver','documentos','fiscal'),('Cooperativa','Atas e assembleias','encontros','assembleias.ver','assembleias','assembleias'),('Cooperativa','Atendimento'+badge('novidades_atendimento'),'solicitacoes','atendimento.ver','atendimento','atendimento'),('Cooperativa','Cooperados','cooperados_lista','cooperados.ver','cooperados','cooperados'),('Campo e máquinas','Caderno de campo','caderno','caderno.ver','caderno','caderno'),('Campo e máquinas','Trator'+badge('trator_novidades'),'trator','trator.ver','trator','trator'),('Administração','Cadastros','clientes_lista','pedidos','cadastro','cadastros'),('Administração','Auditoria','auditoria','auditoria','auditoria','auditoria')]:
   if perm in perms:add(group,title,route,icon,key==area or route==name)
  if 'entregas.ver' in perms:add('Pedidos e entregas','Entregas do Estado','entregas_acompanhar','entregas',area=='entregas')
  if 'recibos.ver' in perms:add('Pedidos e entregas','Frete da SMED','frete_romaneio','entregas',route_name_is_frete(name))
  if 'protocolos.ver' in perms:add('Fiscal e financeiro','Protocolos na prefeitura','protocolos_painel','documentos',str(name or '').startswith('protocolos_'))
  if 'ghc.ver' in perms:add('Pedidos e entregas','GHC','ghc_painel','documentos',str(name or '').startswith('ghc_'))
 elif profile=='cooperado':
  for title,route,icon in [('Pedidos','meus_fornecimentos','pedidos'),('Notas fiscais','minhas_notas','documentos'),('Extrato','meu_extrato','financeiro'),('Solicitações'+badge('novas_respostas'),'minhas_solicitacoes','atendimento'),('Caderno de campo','meu_caderno','caderno'),('Trator'+badge('trator_novidades'),'meus_servicos','trator'),('Avisos'+badge('avisos_a_confirmar'),'meus_avisos','documentos'),('Meu cadastro','meu_cadastro','cooperados')]:add('Minha rotina',title,route,icon,route==name)
 elif profile=='entregador':
  add('Entregas','Minhas rotas','entregas_inicio','entregas',name in ('entregas_inicio','entregas_viagem'));add('Entregas','Meu extrato','entregas_meu_extrato','financeiro',name=='entregas_meu_extrato')
 else:
  add('Pedidos e entregas','Fazer pedido','painel','pedidos',name=='painel');add('Pedidos e entregas','Meus pedidos','historico','documentos',name=='historico');add('Pedidos e entregas','Ocorrências das entregas','entregas_escola','documentos',name=='entregas_escola');add('Pedidos e entregas','Extrato e documentos','entregas_escola_documentos','financeiro',name=='entregas_escola_documentos')
 mobile=[items[0],*items[1:3],{'titulo':'Menu','href':'#menu','icone':'menu'}]
 return {'grupos':[{'titulo':title,'itens':rows} for title,rows in groups.items()],'mobile':mobile}


@register.filter
def grupos_estilo_b(grupos):
 """Apresenta os mesmos destinos autorizados na ordem visual aprovada."""
 ordem = ['Rotina', 'Pedidos', 'Recibos', 'Financeiro e fiscal', 'Campo', 'Cooperados', 'Gestão']
 resultado = {}
 for grupo in grupos:
  for item in grupo['itens']:
   icone = item.get('icone')
   if icone == 'inicio':titulo = 'Rotina'
   elif icone in ('trator', 'caderno'):titulo = 'Campo'
   elif icone in ('cooperados', 'assembleias', 'atendimento'):titulo = 'Cooperados'
   elif icone in ('gestao', 'cadastro', 'auditoria', 'conta'):titulo = 'Gestão'
   elif icone == 'recibos':titulo = 'Recibos'
   elif icone == 'financeiro' or 'fiscal' in item['href']:titulo = 'Financeiro e fiscal'
   else:titulo = 'Pedidos'
   resultado.setdefault(titulo, []).append(item)
 return [{'titulo': titulo, 'itens': resultado[titulo]} for titulo in ordem if titulo in resultado]


@register.simple_tag
def resumo_recibos(esperado):
 """Contagens visuais a partir dos estados já apurados pelo serviço."""
 itens = esperado.get('itens', [])
 return {'total': len(itens), 'emitido': sum(bool(i['recibo']) for i in itens),
         'pendente': sum(not i['recibo'] and bool(i['pendencias']) for i in itens),
         'pronto': sum(not i['recibo'] and not i['pendencias'] for i in itens)}


@register.simple_tag
def apresentacao_recibo(item):
 from pedidos.api_interface import linha
 estado = 'emitido' if item['recibo'] else 'pendente' if item['pendencias'] else 'pronto'
 return linha(item, estado)


@register.simple_tag(takes_context=True)
def atalhos_estilo_b(context, anteriores):
 """Atalhos visuais definidos pelas capacidades que a sessão já possui."""
 permissoes = context.get('permissoes', set())
 perfil = context.get('perfil_usuario')
 menu = {'titulo': 'Menu', 'href': '#menu', 'icone': 'menu'}
 if perfil == 'cooperado':
  return [{'titulo': 'Início', 'href': reverse('portal'), 'icone': 'inicio'},
          {'titulo': 'Caderno', 'href': reverse('meu_caderno'), 'icone': 'caderno'}, menu]
 if perfil == 'entregador':
  return [{'titulo': 'Rotas', 'href': reverse('entregas_inicio'), 'icone': 'entregas'},
          {'titulo': 'Extrato', 'href': reverse('entregas_meu_extrato'), 'icone': 'financeiro'}, menu]
 if perfil == 'operador':
  itens = [{'titulo': 'Agenda', 'href': reverse('trator'), 'icone': 'trator'}] if 'trator.ver' in permissoes else []
  if 'trator.operar' in permissoes:itens.append({'titulo': 'Vistoria', 'href': reverse('vistoria'), 'icone': 'trator'})
  return itens + [menu]
 if 'gerencial.ver' in permissoes:
  itens = [{'titulo': 'Pendências', 'href': reverse('visao_geral'), 'icone': 'gestao'}]
  if 'gerencial.financeiro' in permissoes:itens.append({'titulo': 'Números', 'href': reverse('gestao_numeros'), 'icone': 'financeiro'})
  return itens + [menu]
 return anteriores
