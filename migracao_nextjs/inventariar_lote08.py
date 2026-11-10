"""Read-only operation-level Admin inventory, including actual dynamic restrictions and related forms."""
import json,inspect
from migracao_nextjs.ambiente import CODE
from django.contrib import admin
from django.contrib.auth.models import User
from django.test import RequestFactory
from django.db import models
from pedidos.administracao import FORMULARIOS,CONSULTAS,escrita_papel
from pedidos.seguranca_dados import sensivel
from pedidos.perfis import perfil
from simple_history.admin import SimpleHistoryAdmin
req=RequestFactory().get('/admin/');req.user=User.objects.get(username='gestor_demo');out=[]
for m,a in admin.site._registry.items():
 key=m._meta.label_lower;obj=a.get_queryset(req).first();base={'modelo':key,'classe':a.__class__.__module__+'.'+a.__class__.__name__,'amostra_ficticia':obj.pk if obj else None,'papel':'staff ativo + permissão de modelo/objeto; papel de negócio não concede permissão Admin','origem':'/admin/'+m._meta.app_label+'/'+m._meta.model_name+'/','campos_protegidos':list(a.get_readonly_fields(req,obj)),'campos_consulta':list(a.get_fields(req,obj)),'historico':'simple_history e log Admin' if hasattr(m,'history') else 'log Admin','equivalente':('/app/administracao/'+m._meta.app_label+'/'+m._meta.model_name+'/') if key in FORMULARIOS|CONSULTAS else None,'uso_residual':'Usuário real e frequência não comprovados; validar com responsável do módulo antes de retirar qualquer operação.'}
 caps={'consultar':a.has_view_or_change_permission(req,obj),'adicionar':a.has_add_permission(req),'alterar':a.has_change_permission(req,obj),'excluir':a.has_delete_permission(req,obj),'historico':a.has_view_permission(req,obj)}
 operations=[]
 for op,cap in caps.items():
  readonly=op in ('consultar','historico');implemented=readonly and key in FORMULARIOS|CONSULTAS or not readonly and key in FORMULARIOS
  operations.append({'operacao':op,'permitido_nativo_super_ficticio':cap,'efeito':'nenhuma gravação' if readonly else 'formulário/serviço e hooks nativos; transação conjunta e histórico' if implemented else 'operação nativa; analisar efeito antes do uso','situacao':'Vedada nativamente; preservar bloqueio' if not cap else 'Equivalente disponível; ver evidência positiva por tarefa e pré-condições' if implemented else 'Continuidade Django; decisão explícita por operação pendente','evidencia':'test_lote08.py; jornada-lote08.json; contrato do cadastro' if implemented else 'classe ModelAdmin e inventário; não certifica CRUD'})
 for name,(_,_,title) in a.get_actions(req).items():operations.append({'operacao':'acao_lote:'+name,'titulo':str(title),'situacao':'Prévia assinada, seleção/versão/autor; confirmação e rollback conjunto' if key in FORMULARIOS and name in {'delete_selected','publicar'} else 'Continuidade Django; não migrada por inferência','evidencia':'test_lote08.py; jornada-lote08.json' if key in FORMULARIOS else 'ModelAdmin.get_actions'})
 if isinstance(a,SimpleHistoryAdmin):operations.append({'operacao':'restaurar_versao_historica','permitido_nativo_super_ficticio':a.has_change_history_permission(req,obj),'situacao':'Técnica; não exposta pela nova consulta. Aprovação específica e reconciliação de referências/efeitos pendentes.','evidencia':'SimpleHistoryAdmin.history_form_view; histórico Next somente leitura'})
 inlines=[]
 for inline,FormSet in [(i,f) for f,i in a.get_formsets_with_inlines(req,obj)]:
  info={'modelo':inline.model._meta.label_lower,'prefixo':FormSet.get_default_prefix(),'campos_formulario':list(FormSet.form.base_fields),'protegidos':list(inline.get_readonly_fields(req,obj)),'adicionar':inline.has_add_permission(req,obj),'alterar':inline.has_change_permission(req,obj),'excluir':inline.has_delete_permission(req,obj)};inlines.append(info)
  for op in ['adicionar','alterar','excluir']:operations.append({'operacao':'relacionado:'+info['modelo']+':'+op,'permitido_nativo_super_ficticio':info[op],'situacao':'Transação conjunta com pai; escopo, formulário e permissão nativos; ramo positivo específico depende da evidência' if key in FORMULARIOS else 'Continuidade Django; relacionado não implica CRUD global','evidencia':'test_lote08.py; jornada-lote08.json; inline '+inline.__class__.__name__})
 files=[f.name for f in m._meta.fields if isinstance(f,models.FileField)]
 for f in files:operations.append({'operacao':'arquivo:'+f,'situacao':'Download autenticado por modelo/objeto; campo e caminho em MEDIA_ROOT, sem URL pública' if key in FORMULARIOS|CONSULTAS and not sensivel(f) else 'Gerador/arquivo nativo protegido; ver módulo de origem','evidencia':'api_administracao.arquivo; testes de arquivos dos módulos; positivo depende de amostra'})
 form_fields=list(a.get_form(req,obj,change=bool(obj)).base_fields) if a.has_change_permission(req,obj) or a.has_add_permission(req) else []
 roles=[]
 for u in User.objects.filter(username__in=['gestor_demo','administrador_f08','cadastros_f08','consulta_admin_f08','sem_perfil_f08','contador_f08','tecnico_f06','campo_a_demo']):
  rr=RequestFactory().get('/admin/');rr.user=u
  roles.append({'conta_ficticia':u.username,'staff':u.is_staff,'superusuario':u.is_superuser,'perfil':perfil(u),'consultar':a.has_view_or_change_permission(rr,obj),'adicionar':a.has_add_permission(rr),'alterar':a.has_change_permission(rr,obj),'excluir':a.has_delete_permission(rr,obj),'escrita_perfil_next':escrita_papel(rr)})
 out.append({**base,'perfis_exemplo':roles,'operacoes':operations,'inline':inlines,'campos_formulario_nativo':form_fields,'arquivos':files,'actions_customizadas':[x for x in a.get_actions(req) if x!='delete_selected']})
print(json.dumps({'modelos':out,'referencia_5_operacoes':len(out)*5,'operacoes_com_ramos':sum(len(x['operacoes']) for x in out),'contagens':{'registrados':len(out),'formularios':len(FORMULARIOS),'consultas':len(CONSULTAS),'restantes_em_continuidade':len(out)-len(FORMULARIOS)-len(CONSULTAS)},'limite':'Inventário de capacidade não equivale a evidência positiva ou aceite de todas as ações.'},ensure_ascii=False,indent=2))
