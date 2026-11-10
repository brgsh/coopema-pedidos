"""Fixed, relative links with a separate target-permission check."""
import re
from urllib.parse import urlsplit
from .perfis import pode

def permitido(user,url):
 p=urlsplit(url).path
 if p.startswith('/cadastros/equipe/'):return pode(user,'equipe')
 if p.startswith('/trator/vistoria/'):return pode(user,'trator.operar')
 rules=[(('/gestao/numeros/',),'gerencial.financeiro'),(('/gestao/',),'gerencial.ver'),(('/admin-auditoria/',),'auditoria'),(('/fornecimentos/','/cotas/'),'fornecimentos.ver'),(('/financeiro/',),'financeiro.ver'),(('/notas/',),'fiscal.ver'),(('/recibos/',),'recibos.ver'),(('/cooperados/','/capital/','/unidades/','/propriedades/','/talhoes/','/setores/','/admissoes/','/desligamentos/'),'cooperados.ver'),(('/caderno/',),'caderno.ver'),(('/trator/',),'trator.ver'),(('/assembleias/',),'assembleias.ver'),(('/atendimento/',),'atendimento.ver'),(('/cadastros/','/admin-painel/','/admin-clientes/'),'pedidos')]
 return any(p.startswith(prefixes) and pode(user,perm) for prefixes,perm in rules)

def proxima(url):
 u=urlsplit(url)
 if u.scheme or u.netloc or not u.path.startswith('/') or u.path.startswith('//'):return None
 p=u.path;fixed={'/gestao/':'/app/gestao/','/gestao/numeros/':'/app/gestao/numeros/','/admin-auditoria/':'/app/auditoria/','/admin-painel/':'/app/pedidos/equipe/','/cadastros/equipe/':'/app/pedidos/cadastros/equipe/','/fornecimentos/':'/app/fornecimentos/lista/','/fornecimentos/distribuir/':'/app/fornecimentos/distribuir/','/fornecimentos/notas/':'/app/fornecimentos/notas/','/fornecimentos/cotas/':'/app/fornecimentos/cotas/'}
 n=fixed.get(p)
 if not n:
  m=re.fullmatch(r'/fornecimentos/extrato/(\d+)/',p)
  if m:n='/app/fornecimentos/extrato/'+m[1]+'/'
  elif p.startswith('/financeiro/'):n='/app'+p
  elif p.startswith('/notas/'):n='/app/fiscal'+p
  elif p.startswith('/caderno/'):n='/app/caderno'+p
  elif p.startswith('/trator/'):n='/app/trator'+p
  elif p.startswith('/assembleias/'):n='/app/assembleias'+p
  elif p.startswith('/atendimento/'):n='/app/atendimento'+p
  elif p.startswith(('/cooperados/','/capital/','/unidades/','/propriedades/','/talhoes/','/setores/','/admissoes/','/desligamentos/')):n='/app/cooperados'+p
  elif p.startswith('/recibos/'):n='/app/recibos/' if p=='/recibos/' else p
  else:n=p
 return n+('?'+u.query if u.query else '')

def link(user,url):return proxima(url) if permitido(user,url) else None
