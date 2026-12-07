"""Approved navigation built from Django capabilities; presentation preferences never grant an action."""
from django.contrib import admin
from django.http import HttpRequest
from .perfis import pode,perfil

def item(titulo,href,icone='lista'):return {'titulo':titulo,'href':href,'interface':'next','icone':icone}
def administrativo(user,request=None):
 if not user.is_staff or not user.is_active:return False
 if request is None:request=HttpRequest();request.method='GET';request.path='/admin/';request.user=user
 return any(a.has_module_permission(request) and (a.has_view_or_change_permission(request) or a.has_add_permission(request)) for a in admin.site._registry.values())

def cadastros(user,request=None):
 entries=[
 ('Escolas e unidades','/app/pedidos/cadastros/clientes/','pedidos','Pedidos e entregas'),('Contratos e cotas','/app/pedidos/cadastros/contratos/','pedidos','Pedidos e entregas'),('Produtos','/app/pedidos/cadastros/produtos/','pedidos','Pedidos e entregas'),('Chamadas públicas','/app/pedidos/cadastros/chamadas/','pedidos','Pedidos e entregas'),
 ('Compradores e empenhos','/app/fornecimentos/cadastros/compradores/','fornecimentos.ver','Pedidos e entregas'),('Tabelas de preços','/app/fornecimentos/cadastros/tabelas/','configuracao','Pedidos e entregas'),('Grupos de cooperados','/app/fornecimentos/cadastros/grupos/','configuracao','Cooperativa'),('Programas e limites','/app/fornecimentos/cadastros/limites/','configuracao','Pedidos e entregas'),('Configuração de Recibos','/app/recibos/configuracao/','recibos.ver','Pedidos e entregas'),
 ('Contas e categorias','/app/financeiro/contas/','financeiro.ver','Fiscal e financeiro'),('Produtos fiscais','/app/fiscal/notas/produtos/','fiscal.ver','Fiscal e financeiro'),('Regras fiscais','/app/fiscal/notas/regras/','fiscal.ver','Fiscal e financeiro'),('Configuração fiscal','/app/fiscal/notas/configuracao/','fiscal.configurar','Fiscal e financeiro'),
 ('Unidades produtivas','/app/cooperados/unidades/','cooperados.ver','Cooperativa'),('Setores','/app/cooperados/setores/','cooperados.ver','Cooperativa'),('Conselhos e parentesco','/conselhos/','assembleias.ver','Cooperativa'),('Dados da cooperativa','/app/assembleias/assembleias/cooperativa/','assembleias.configurar','Cooperativa'),
 ('Culturas e operações','/app/caderno/caderno/culturas/','caderno.ver','Campo e máquinas'),('Responsáveis técnicos','/app/caderno/caderno/responsaveis/','caderno.ver','Campo e máquinas'),('Equipamentos','/app/trator/trator/equipamentos/','trator.ver','Campo e máquinas'),('Checklist de máquinas','/app/trator/trator/checklist/','trator.gerir','Campo e máquinas'),('Preços de trator','/app/trator/trator/precos/','configuracao','Campo e máquinas'),
 ]
 result=[{**item(t,h,'cadastro'),'grupo':g,'permissao':p} for t,h,p,g in entries if pode(user,p)]
 if administrativo(user,request):result.append({**item('Operações administrativas por modelo','/app/administracao/','cadastro'),'grupo':'Administração','permissao':'permissões Django de modelo e objeto'})
 return result

def menu(user,request=None):
 p=perfil(user);co=getattr(user,'cooperado',None);escola=getattr(user,'cliente',None) if co is None else None
 groups=[]
 def grupo(t,items):
  if items:groups.append({'titulo':t,'itens':items})
 def permitidos(entries):return [item(t,h,i) for t,h,perm,i in entries if pode(user,perm)]
 inicio=[item('Minha rotina','/app/','inicio')]
 if pode(user,'gerencial.ver'):inicio.append(item('Gestão e pendências','/app/gestao/','gestao'))
 grupo('Início',inicio)
 pedidos=permitidos([('Pedidos das escolas','/app/pedidos/equipe/','pedidos','pedidos'),('Entregas do Estado','/entregas/equipe/','entregas.ver','entregas'),('Frete da SMED','/frete-smed/','recibos.ver','entregas'),('Fornecimentos','/app/fornecimentos/distribuir/','fornecimentos.ver','entregas'),('GHC','/ghc/','ghc.ver','documentos'),('Recibos de entrega','/app/recibos/','recibos.ver','documentos')])
 if escola is not None and not user.is_staff:pedidos=[item('Fazer pedido','/app/pedidos/escola/','pedidos'),item('Meus pedidos','/app/pedidos/escola/historico/','documentos'),item('Ocorrências das entregas','/entregas/escola/','documentos'),item('Extrato e documentos','/entregas/escola/documentos/','financeiro')]
 if p=='entregador':pedidos=[item('Minhas rotas','/entregas/','entregas'),item('Meu extrato','/entregas/meu-extrato/','financeiro')]
 if co is not None and not pode(user,'fornecimentos.ver'):pedidos.append(item('Fornecimentos','/app/fornecimentos/portal/','entregas'))
 grupo('Pedidos e entregas',pedidos)
 fiscal=permitidos([('NF-e','/app/fiscal/notas/','fiscal.ver','documentos'),('Protocolos na prefeitura','/protocolos/','protocolos.ver','documentos'),('Financeiro','/app/financeiro/','financeiro.ver','financeiro')])
 if co is not None and not pode(user,'financeiro.ver'):fiscal.append(item('Meu extrato','/app/fornecimentos/meu-extrato/','financeiro'))
 grupo('Fiscal e financeiro',fiscal)
 cooperativa=permitidos([('Cooperados','/app/cooperados/cooperados/','cooperados.ver','cooperados'),('Capital','/app/cooperados/capital/','cooperados.ver','financeiro'),('Assembleias','/app/assembleias/assembleias/','assembleias.ver','assembleias'),('Atendimento e avisos','/app/atendimento/atendimento/','atendimento.ver','atendimento')])
 if co is not None and not pode(user,'cooperados.ver'):cooperativa.append(item('Meu cadastro','/app/cooperados/meu-cadastro/','cooperados'))
 if co is not None and not pode(user,'atendimento.ver'):cooperativa.extend([item('Minhas solicitações','/app/atendimento/minhas-solicitacoes/','atendimento'),item('Meus avisos','/app/atendimento/avisos/','documentos')])
 grupo('Cooperativa',cooperativa)
 campo=permitidos([('Caderno de campo','/app/caderno/caderno/','caderno.ver','caderno'),('Trator','/app/trator/trator/','trator.ver','trator')])
 if co is not None:
  if not pode(user,'caderno.ver'):campo.append(item('Meu caderno de campo','/app/caderno/portal/caderno/','caderno'))
  if not pode(user,'trator.ver'):campo.append(item('Meus serviços de trator','/app/trator/portal/trator/','trator'))
 if co is not None or pode(user,'trator.operar'):campo.append(item('Fila deste aparelho','/app/fila/','fila'))
 grupo('Campo e máquinas',campo)
 adm=[]
 if cadastros(user,request):adm.append(item('Cadastros gerais','/app/cadastros/','cadastro'))
 adm+=permitidos([('Equipe e acessos','/app/pedidos/cadastros/equipe/','equipe','conta'),('Auditoria','/app/auditoria/','auditoria','auditoria'),('Uso do assistente (IA)','/assistente/uso/','gerencial.financeiro','gestao')])
 grupo('Administração',adm)
 return groups

def mobile(user,request=None):
 p=perfil(user);m=[item('Início','/app/','inicio')];last={'titulo':'Menu','href':'#menu','interface':'next','icone':'menu'}
 if p=='cliente' and getattr(user,'cliente',None) is not None and getattr(user,'cooperado',None) is None:
  return m+[item('Fazer pedido','/app/pedidos/escola/','pedidos'),item('Meus pedidos','/app/pedidos/escola/historico/','documentos'),item('Conta','/app/conta/','conta')]
 if p=='entregador':
  return [item('Rotas','/entregas/','entregas'),item('Extrato','/entregas/meu-extrato/','financeiro'),item('Conta','/app/conta/','conta')]
 if p=='cooperado' and getattr(user,'cooperado',None) is not None:
  return m+[item('Fornecimentos','/app/fornecimentos/meus/','entregas'),item('Documentos','/app/fornecimentos/minhas-notas/','documentos'),{**last,'titulo':'Mais'}]
 targets=[]
 if p=='tecnico':targets=[('Ciclos','/app/caderno/caderno/','caderno.ver','caderno'),('Registros','/app/caderno/caderno/?tarefa=registros','caderno.editar','documentos')]
 elif p=='operador':targets=[('Agenda','/app/trator/trator/','trator.ver','trator'),('Fila','/app/fila/','trator.operar','fila')]
 elif p=='administrativo':targets=[('Conferência','/app/pedidos/equipe/','pedidos','pedidos'),('Documentos','/app/recibos/','recibos.ver','documentos')]
 elif p=='secretario':targets=[('Assembleias','/app/assembleias/assembleias/','assembleias.ver','assembleias'),('Atendimento','/app/atendimento/atendimento/','atendimento.ver','atendimento')]
 elif p=='contador':targets=[('NF-e','/app/fiscal/notas/','fiscal.ver','documentos'),('Financeiro','/app/financeiro/','financeiro.ver','financeiro')]
 elif p=='tesoureiro':targets=[('Financeiro','/app/financeiro/','financeiro.ver','financeiro'),('Capital','/app/cooperados/capital/','cooperados.ver','cooperados')]
 elif p=='conselho_fiscal':targets=[('Fontes','/app/gestao/numeros/','gerencial.financeiro','gestao'),('Auditoria','/app/auditoria/','auditoria','auditoria')]
 elif pode(user,'equipe'):targets=[('Equipe','/app/pedidos/cadastros/equipe/','equipe','conta'),('Cadastros','/app/cadastros/','equipe','cadastro')]
 else:targets=[('Gestão','/app/gestao/','gerencial.ver','gestao'),('Financeiro','/app/financeiro/','financeiro.ver','financeiro')]
 return m+[item(t,h,i) for t,h,perm,i in targets if pode(user,perm)][:2]+[last]
