"""Allowlisted, data-free presentation schema. No HTML, CSS, executable code or arbitrary URLs."""
import copy,re
from django.core.exceptions import ValidationError
from pedidos.perfis import NOMES,PERMISSOES

TIPOS={'saudacao':'Boas-vindas','prioridade':'Cartão de prioridade','rotina':'Tarefas disponíveis','atalho':'Cartão de acesso','texto':'Texto','forma':'Forma','icone':'Ícone'}
ICONES=('inicio','pedidos','documentos','entregas','financeiro','cooperados','assembleias','caderno','trator','fila','cadastro','auditoria','gestao','atendimento','lista')
CORES=('texto','floresta','suave')
# The editor stores only these stable keys. URLs and permission checks remain server-owned.
ATALHOS={
 'gestao':('Gestão e pendências','/app/gestao/','gestao','gerencial.ver',()),
 'pedidos':('Pedidos das escolas','/app/pedidos/equipe/','pedidos','pedidos',()),
 'fornecimentos':('Fornecimentos','/app/fornecimentos/distribuir/','entregas','fornecimentos.ver',()),
 'recibos':('Recibos de entrega','/app/recibos/','documentos','recibos.ver',()),
 'fiscal':('NF-e','/app/fiscal/notas/','documentos','fiscal.ver',()),
 'financeiro':('Financeiro','/app/financeiro/','financeiro','financeiro.ver',()),
 'cooperados':('Cooperados','/app/cooperados/cooperados/','cooperados','cooperados.ver',()),
 'capital':('Capital','/app/cooperados/capital/','financeiro','cooperados.ver',()),
 'assembleias':('Assembleias','/app/assembleias/assembleias/','assembleias','assembleias.ver',()),
 'atendimento':('Atendimento','/app/atendimento/atendimento/','atendimento','atendimento.ver',()),
 'caderno':('Caderno de campo','/app/caderno/caderno/','caderno','caderno.ver',()),
 'trator':('Trator','/app/trator/trator/','trator','trator.ver',()),
 'pedido_escola':('Fazer pedido','/app/pedidos/escola/','pedidos',None,('cliente',)),
 'pedidos_escola':('Meus pedidos','/app/pedidos/escola/historico/','documentos',None,('cliente',)),
 'fornecimentos_portal':('Meus fornecimentos','/app/fornecimentos/portal/','entregas',None,('cooperado',)),
 'extrato_portal':('Meu extrato','/app/fornecimentos/meu-extrato/','financeiro',None,('cooperado',)),
 'cadastro_portal':('Meu cadastro','/app/cooperados/meu-cadastro/','cooperados',None,('cooperado',)),
 'solicitacoes_portal':('Minhas solicitações','/app/atendimento/minhas-solicitacoes/','atendimento',None,('cooperado',)),
 'avisos_portal':('Meus avisos','/app/atendimento/avisos/','documentos',None,('cooperado',)),
 'caderno_portal':('Meu caderno','/app/caderno/portal/caderno/','caderno',None,('cooperado',)),
 'trator_portal':('Meus serviços','/app/trator/portal/trator/','trator',None,('cooperado',)),
}
def catalogo(perfil):
 return [{'id':key,'titulo':t,'href':u,'icone':i}for key,(t,u,i,p,roles)in ATALHOS.items()if perfil in (PERMISSOES[p] if p else roles)]
def falha(texto):raise ValidationError(texto)
def inteiro(v,lo,hi,nome):
 if type(v)is not int or not lo<=v<=hi:falha(nome+' fora do intervalo permitido.')
 return v
def chaves(v,permitidas,nome):
 if not isinstance(v,dict) or set(v)!=set(permitidas):falha('Estrutura inválida em '+nome+'.')
def texto(v,limite,nome):
 if not isinstance(v,str)or not v.strip()or len(v)>limite or any(ord(c)<32 and c not in '\n\t'for c in v):falha(nome+' inválido.')
 return v

def validar(documento,perfil):
 if perfil not in NOMES:falha('Perfil inválido.')
 chaves(documento,('schema','tela','grade','elementos'),'layout')
 if type(documento['schema'])is not int or documento['schema']!=1 or documento['tela']!='inicio':falha('Este editor atende somente à página inicial no formato 1.')
 chaves(documento['grade'],('desktop','mobile'),'grade')
 for mode in ('desktop','mobile'):
  chaves(documento['grade'][mode],('linhas',),'grade '+mode);inteiro(documento['grade'][mode]['linhas'],8,160,'Altura')
 nodes=documento['elementos']
 if not isinstance(nodes,list)or not 1<=len(nodes)<=40:falha('Use entre 1 e 40 elementos.')
 ids=set();unicos=set();allowed={a['id']for a in catalogo(perfil)}
 for node in nodes:
  chaves(node,('id','tipo','nome','props','desktop','mobile'),'elemento')
  if not isinstance(node['id'],str)or not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',node['id'])or node['id']in ids:falha('Identificador de elemento inválido ou repetido.')
  ids.add(node['id']);kind=node['tipo']
  if not isinstance(kind,str)or kind not in TIPOS:falha('Componente não permitido.')
  texto(node['nome'],80,'Nome da camada')
  if kind in ('saudacao','prioridade','rotina'):
   if kind in unicos:falha('Use somente um bloco de '+TIPOS[kind]+'.')
   unicos.add(kind)
  prop=node['props'];keys={'texto':('texto','tamanho','cor','alinhamento'),'forma':('forma','cor'),'icone':('icone','cor'),'atalho':('destino',)}.get(kind,())
  chaves(prop,keys,'propriedades')
  if kind=='texto':
   texto(prop['texto'],500,'Texto');inteiro(prop['tamanho'],14,42,'Tamanho do texto')
   if prop['alinhamento']not in ('left','center','right'):falha('Alinhamento inválido.')
  if kind in ('texto','icone')and prop['cor']not in CORES:falha('Cor de texto não permitida.')
  if kind=='icone'and prop['icone']not in ICONES:falha('Ícone não permitido.')
  if kind=='forma'and(prop['forma']not in ('retangulo','circulo','linha')or not isinstance(prop['cor'],str)or not re.fullmatch(r'#[0-9a-fA-F]{6}',prop['cor'])):falha('Forma ou cor inválida.')
  if kind=='atalho'and(not isinstance(prop['destino'],str)or prop['destino']not in allowed):falha('Destino não permitido para este perfil.')
  for mode,cols in [('desktop',12),('mobile',4)]:
   pos=node[mode];chaves(pos,('x','y','w','h'),'posição '+mode)
   for k,lo,hi in [('x',0,cols-1),('y',0,159),('w',1,cols),('h',1,160)]:inteiro(pos[k],lo,hi,k)
   if pos['x']+pos['w']>cols or pos['y']+pos['h']>documento['grade'][mode]['linhas']:falha('Elemento fora da área de '+mode+'.')
   minimum={'saudacao':(4,6),'prioridade':(4,8),'rotina':(4,12),'atalho':(2,4),'texto':(1,3),'icone':(1,2),'forma':(1,1)}[kind]
   if pos['w']<minimum[0]or pos['h']<minimum[1]:falha('Área pequena demais para '+TIPOS[kind]+'.')
 # Decoration is always behind content, non-interactive and hidden from accessibility APIs.
 # Content rectangles may never overlap, in either viewport.
 for mode in ('desktop','mobile'):
  content=[n for n in nodes if n['tipo']!='forma']
  for i,a in enumerate(content):
   a=a[mode]
   for b in content[i+1:]:
    b=b[mode]
    if a['x']<b['x']+b['w']and b['x']<a['x']+a['w']and a['y']<b['y']+b['h']and b['y']<a['y']+a['h']:falha('Blocos de conteúdo não podem se sobrepor em '+mode+'.')
 if not any(n['tipo']=='saudacao'for n in nodes):falha('Mantenha o bloco de boas-vindas, que identifica a página.')
 return copy.deepcopy(documento)

def padrao():
 def n(id,tipo,d,m):return {'id':id,'tipo':tipo,'nome':TIPOS[tipo],'props':{},'desktop':dict(zip(('x','y','w','h'),d)),'mobile':dict(zip(('x','y','w','h'),m))}
 return {'schema':1,'tela':'inicio','grade':{'desktop':{'linhas':48},'mobile':{'linhas':90}},'elementos':[n('saudacao','saudacao',(0,0,12,6),(0,0,4,8)),n('prioridade','prioridade',(0,6,8,10),(0,8,4,12)),n('rotina','rotina',(0,16,12,24),(0,20,4,44))]}
