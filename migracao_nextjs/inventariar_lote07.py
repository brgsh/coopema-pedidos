"""Read-only route and Admin inventory against this staging settings/database."""
import ast,json
from pathlib import Path
from migracao_nextjs.ambiente import CODE
from django.contrib import admin
from django.contrib.auth.models import User
from django.test import RequestFactory
from django.urls import get_resolver
from django.apps import apps
from importlib import import_module
entries=[]
for modulo in ('caderno','trator'):
 arv=ast.parse((CODE/modulo/'views.py').read_text());perms={}
 for fn in arv.body:
  if isinstance(fn,(ast.FunctionDef,ast.AsyncFunctionDef)):
   perms[fn.name]=[ast.unparse(d) for d in fn.decorator_list]
 for p in import_module(modulo+'.urls').urlpatterns:
  view=p.callback
  entries.append({'modulo':modulo,'nome':p.name,'rota_atual':'/'+str(p.pattern),'funcao':view.__name__,'decoradores':perms.get(view.__name__,[]),'api':'/api/v1/'+modulo+'/'+str(p.pattern),'pagina_next':'/app/'+modulo+'/'+str(p.pattern),'fonte':modulo+'/views.py:'+str(next((x.lineno for x in arv.body if isinstance(x,ast.FunctionDef) and x.name==view.__name__),1))})
for p in get_resolver().url_patterns:
 if getattr(p,'name',None) in ('service_worker','manifesto','offline'):entries.append({'modulo':'auxiliar','nome':p.name,'rota_atual':'/'+str(p.pattern),'funcao':p.callback.__name__,'decoradores':[],'api':'raiz; sem dados pessoais','pagina_next':'compartilhada','fonte':'trator/views.py'})
req=RequestFactory().get('/admin/');req.user=User.objects.get(username='gestor_demo');ops=[]
for model in apps.get_models():
 if model._meta.app_label not in ('caderno','trator') or model.__name__.startswith('Historical'):continue
 a=admin.site._registry.get(model);inline=[]
 for parent,ma in admin.site._registry.items():
  for ic in ma.inlines:
   if ic.model==model:inline.append({'classe':ic.__name__,'pai':parent._meta.label,'somente_leitura':list(getattr(ic,'readonly_fields',[]))})
 ops.append({'modulo':model._meta.app_label,'modelo':model.__name__,'admin':a.__class__.__module__+'.'+a.__class__.__name__ if a else None,'consultar':a.has_view_permission(req) if a else False,'adicionar':a.has_add_permission(req) if a else False,'alterar':a.has_change_permission(req) if a else False,'excluir':a.has_delete_permission(req) if a else False,'historico':hasattr(model,'history'),'acoes':list(a.get_actions(req)) if a else [],'inline':inline,'limite':'Somente inventário de capacidades com gestor fictício; não se executou CRUD Admin nem se concederam permissões.'})
print(json.dumps({'rotas':entries,'admin':ops,'totais':{m:sum(x['modulo']==m for x in entries) for m in ('caderno','trator','auxiliar')}},ensure_ascii=False,indent=2))
