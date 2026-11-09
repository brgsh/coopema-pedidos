"""Resolve routes without a database, credentials or execution of business actions."""
import ast
import csv
import inspect
import json
import os
import textwrap
from pathlib import Path
import sys
from collections import Counter

code = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2]).resolve()
sys.dont_write_bytecode = True
sys.path.insert(0, str(code))
from django.conf import settings
settings.configure(SECRET_KEY='inventario-sem-dados', DEBUG=False, BASE_DIR=code, ROOT_URLCONF='config.urls',
                   INSTALLED_APPS=['django.contrib.admin','django.contrib.auth','django.contrib.contenttypes',
                     'django.contrib.sessions','django.contrib.messages','django.contrib.staticfiles','simple_history',
                     'pedidos','cooperados','fornecimentos','atendimento','trator','caderno','gerencial','assembleias',
                     'financeiro','fiscal','recibos'],
                   MIDDLEWARE=[], DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':':memory:'}},
                   TEMPLATES=[{'BACKEND':'django.template.backends.django.DjangoTemplates','APP_DIRS':True}],
                   TIME_ZONE='America/Sao_Paulo',USE_TZ=True,STATIC_URL='/static/',DEFAULT_AUTO_FIELD='django.db.models.BigAutoField')
def bloquear(event,args):
    if event in ('sqlite3.connect','socket.connect','socket.connect_ex','subprocess.Popen'):
        raise PermissionError('Inventário estático: banco/rede/subprocesso bloqueado.')
sys.addaudithook(bloquear)
import django
django.setup()
from django.urls import get_resolver, URLResolver
from django.contrib import admin

rows=[]
def percorrer(patterns,prefix='',namespace=''):
    for p in patterns:
        path=prefix+str(p.pattern)
        if isinstance(p,URLResolver):
            percorrer(p.url_patterns,path,namespace+((p.namespace+':') if p.namespace else ''))
            continue
        cb=p.callback
        view=getattr(cb,'view_class',inspect.unwrap(cb))
        module=getattr(view,'__module__','')
        try:source=inspect.getsource(view)
        except (OSError,TypeError):source=''
        perms=[]
        try:
            tree=ast.parse(textwrap.dedent(source))
            for n in ast.walk(tree):
                if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id in ('requer','contrato'):
                    for v in n.args+[k.value for k in n.keywords if k.arg=='permissao']:
                        if isinstance(v,ast.Constant) and isinstance(v.value,str):perms.append(v.value)
        except (SyntaxError,IndentationError):
            import re
            perms=re.findall(r"@requer\(['\"]([^'\"]+)",source)
        import re
        from pedidos.perfis import PERMISSOES
        perfis=sorted(set().union(*(PERMISSOES.get(k,set()) for k in perms))) if perms else []
        services=sorted(set(re.findall(r'((?:servicos|imp|smed_servicos|consultas)\.[a-zA-Z_][a-zA-Z_0-9]*)\(',source)))
        templates=sorted(set(re.findall(r"['\"]([a-z_]+/[a-z_./-]+\.html)['\"]",source)))
        name=namespace+(p.name or '')
        isadmin=path.startswith('admin/')
        modulo='django_admin' if isadmin else module.split('.')[0]
        lower=(path+' '+name).lower()
        if isadmin:
            kind='admin_operacao' if any(x in lower for x in ('/add/','/change/','/delete/','/history/')) else 'admin_pagina_ou_auxiliar'
            perm='is_active/is_staff + ModelAdmin.has_*_permission; revisar por modelo/objeto'
        elif path.startswith(('api/','_offline/')):
            kind='api';perm='; '.join(perms) or 'sessão/CSRF; ver contrato e middleware'
        elif any(x in lower for x in ('.pdf','/pdf/','.xlsx','/arquivo/','_arquivo','relatorio_','_csv','/exportar/')):
            kind='download';perm='; '.join(perms) or 'checagem interna/CBV a revisar'
        elif path in ('sw.js','manifest.webmanifest') or '/enviar/' in path:
            kind='auxiliar_offline';perm='; '.join(perms) or 'sessão/autoria conforme implementação'
        elif any(x in lower for x in ('/anular/','/emitir/','/cancelar/','/acesso/','/nova-senha/','/logout/')):
            kind='acao';perm='; '.join(perms) or 'checagem interna/CBV a revisar'
        else:
            kind='pagina_ou_jornada';perm='; '.join(perms) or 'checagem interna/CBV a revisar'
        rota='/'+path.lstrip('^').replace('\\Z','')
        new='/app/'+('administracao/'+path.removeprefix('admin/') if isadmin else path)
        status='pendente'
        if name in ('login','logout','trocar_senha'):
            new={'login':'/app/login/','logout':'POST /api/v1/auth/logout/','trocar_senha':'/app/senha/'}[name]
            status='implementado; verificar evidencias de aceite'
        equivalentes={
            'recibos':'/app/recibos/','recibos_importar':'/app/recibos/importacoes/',
            'recibos_importacao':'/app/recibos/importacoes/<id>/', 'recibos_lotes':'/app/recibos/smed/',
            'recibos_lote':'/app/recibos/smed/<id>/','recibos_alteracoes':'/app/recibos/alteracoes/',
            'recibos_alteracao':'/app/recibos/alteracoes/<id>/','recibos_configuracao':'/app/recibos/configuracao/',
            'recibos_documentos':'/app/recibos/documentos/','recibos_modelos':'/app/recibos/modelos/',
            'recibos_trilha':'/app/recibos/trilha/','recibos_controle_fiscal':'/app/recibos/controle-fiscal/',
            'recibos_entrega':'/app/recibos/entregas/<id>/', 'recibos_anular':'/app/recibos/documentos-emitidos/<id>/',
            'recibos_emitir':'POST /api/v1/recibos/emitir/', 'recibos_previa':'GET /api/v1/recibos/previa.pdf',
            'recibos_imprimir':'GET /api/v1/recibos/imprimir/',
            'recibos_regularizacao_pdf':'GET /api/v1/recibos/controle-fiscal/<id>/demonstrativo.pdf',
        }
        pedidos_lote03={'painel': 'escola/', 'historico': 'escola/historico/', 'cancelar_pedido': 'pedidos/<id>/', 'recibo_pdf': 'pedidos/<id>/ → comprovante PDF nativo', 'pedido_af': 'pedidos/<id>/ → salvar AF', 'af_arquivo': 'pedidos/<id>/ → anexo AF autenticado', 'contrato_arquivo': 'escola/ → contrato autenticado', 'admin_painel': 'equipe/', 'admin_pedidos_cliente': 'equipe/clientes/<id>/', 'admin_novo_pedido': 'equipe/clientes/<id>/pedido/', 'relatorio_cliente_xlsx': 'equipe/clientes/<id>/ → Excel', 'admin_cancelar_pedido': 'pedidos/<id>/ → cancelar', 'auditoria': 'auditoria/', 'relatorio_geral_xlsx': 'equipe/ → Excel', 'guias_entrega': 'equipe/ → guias', 'guia_pedido': 'pedidos/<id>/ → guia', 'clientes_lista': 'cadastros/clientes/', 'cliente_novo': 'cadastros/clientes/?novo=1', 'cliente_editar': 'cadastros/clientes/<id>/', 'cliente_nova_senha': 'cadastros/clientes/<id>/ → senha', 'cliente_acesso': 'cadastros/clientes/<id>/ → acesso', 'produtos_lista': 'cadastros/produtos/', 'produto_novo': 'cadastros/produtos/?novo=1', 'produto_editar': 'cadastros/produtos/<id>/', 'equipe_lista': 'cadastros/equipe/', 'equipe_novo': 'cadastros/equipe/?novo=1', 'equipe_editar': 'cadastros/equipe/<id>/', 'equipe_nova_senha': 'cadastros/equipe/<id>/ → senha', 'equipe_acesso': 'cadastros/equipe/<id>/ → acesso', 'credenciais': 'credenciais/', 'contratos_lista': 'cadastros/contratos/', 'contrato_novo': 'cadastros/contratos/?novo=1', 'contrato_detalhe': 'cadastros/contratos/<id>/', 'contrato_editar': 'cadastros/contratos/<id>/', 'chamada_nova': 'cadastros/chamadas/?novo=1', 'chamada_detalhe': 'cadastros/chamadas/<id>/', 'chamada_editar': 'cadastros/chamadas/<id>/', 'chamada_adicionar': 'cadastros/chamadas/<id>/ → adicionar', 'chamada_precos': 'cadastros/chamadas/<id>/ → preços', 'chamada_planilha': 'cadastros/chamadas/<id>/ → XLSX', 'chamada_importar': 'cadastros/chamadas/<id>/ → importar'}
        if name in pedidos_lote03:
            new='/app/pedidos/'+pedidos_lote03[name];status='lote 03 staging; ver matriz por acao, API/navegador e limites de escopo'
        if name in equivalentes:
            new=equivalentes[name];status='equivalente lote 02 em staging; ver matriz por tarefa e pendencias Admin/humanas'
        fornecimentos_lote04={'fornecimentos_lista': 'lista/', 'distribuir': 'distribuir/', 'rateio': 'distribuir/ → proposta e aplicação', 'compradores': 'cadastros/compradores/', 'comprador_novo': 'cadastros/compradores/ → criar', 'comprador_editar': 'cadastros/compradores/<id>/', 'empenho_novo': 'cadastros/empenhos/ → criar', 'empenho_detalhe': 'cadastros/empenhos/<id>/', 'empenho_editar': 'cadastros/empenhos/<id>/', 'empenho_arquivo': 'cadastros/empenhos/<id>/ → arquivo Django', 'compromissos': 'compromissos/<id>/', 'fornecimento_detalhe': 'detalhe/<id>/', 'fornecimento_acao': 'detalhe/<id>/ → ação POST', 'notas_lista': 'notas/', 'nota_detalhe': 'notas/<id>/', 'nota_arquivo': 'notas/<id>/ → arquivo Django', 'cotas': 'cotas/', 'extrato_cooperado': 'extrato/<id>/', 'lancamento_novo': 'extrato/<id>/ → lançamento POST', 'comprovante_arquivo': 'meu-extrato/ ou extrato/<id>/ → comprovante Django', 'tabelas_lista': 'cadastros/tabelas/', 'tabela_nova': 'cadastros/tabelas/ → criar', 'tabela_precos': 'cadastros/tabelas/<id>/ → preços', 'tabela_editar': 'cadastros/tabelas/<id>/', 'grupo_novo': 'cadastros/grupos/ → criar', 'grupo_editar': 'cadastros/grupos/<id>/', 'limites': 'cadastros/limites/', 'programa_novo': 'cadastros/programas/', 'regra_nova': 'cadastros/limites/ → criar', 'regra_editar': 'cadastros/limites/<id>/', 'portal': 'portal/ → continuidade explícita de outros módulos', 'meus_fornecimentos': 'meus/', 'responder': 'detalhe/<id>/ → resposta POST', 'minhas_notas': 'minhas-notas/', 'meu_extrato': 'meu-extrato/'}
        if modulo=='fornecimentos' and name in fornecimentos_lote04:
            new="/app/fornecimentos/"+fornecimentos_lote04[name];status="lote 04 staging; recorte operacional; ver matriz por tarefa/acao e pendencias Admin/humanas"
        if modulo in ('fiscal','financeiro') and not rota.startswith('/api/'):
            new=('/app/fiscal' if modulo=='fiscal' else '/app')+rota
            if kind=='download':new+=' → documento pelo Django autenticado'
            if name in ('fiscal_gerar','fiscal_testar_conexao','lancamento_acao','extrato_acao','trazer_repasses','sobras_acao'):new='ação explícita na tarefa '+('/app/fiscal/notas/' if modulo=='fiscal' else '/app/financeiro/')+'; ver matriz lote 05'
            status='lote 05 staging simulado; ver matriz por tarefa/acao, composicao final e continuidade Admin'
        if kind=='api':new=rota;status='contrato auxiliar; nao contar como tela migrada'
        rows.append({'modulo':modulo,'rota_atual':rota,'nome':name,'tipo':kind,'perfil_permissao':perm,
            'perfis':'; '.join(perfis) or 'revisar contexto interno; Admin tem permissoes por modelo',
            'tarefa':(p.name or str(view)).replace('_',' '),'acoes': '; '.join(services) or ('CRUD/model actions; ver admin_negocios no JSON' if isadmin else 'CBV/checagem interna a revisar'),
            'dependencias':module+'; '+ '; '.join(templates),'evidencia':str(Path(inspect.getfile(view)).relative_to(code)) if hasattr(view,'__code__') and str(inspect.getfile(view)).startswith(str(code)) else module,
            'rota_nova_proposta':new,'estado_validacao':status,'cobertura_a_verificar':'links/filtros/exportacao/impressao/anexos/upload/paginacao/erro/vazio/teclado/celular',
            'uso_real':'nao comprovado por telemetria/entrevista; nao remover por inferencia'})
percorrer(get_resolver().url_patterns)
with out.with_suffix('.csv').open('w') as f:
    writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
models=[]
for model,ma in admin.site._registry.items():
    models.append({'modulo':model._meta.app_label,'modelo':model._meta.label,'nome':str(model._meta.verbose_name_plural),
        'operacoes':['listar','adicionar','alterar','excluir','historico'],
        'acoes_customizadas':[str(x) if isinstance(x,str) else x.__name__ for x in (ma.actions or [])],
        'classe_admin':type(ma).__name__,'readonly_fields':list(ma.readonly_fields),
        'list_display':[str(x) for x in ma.list_display],
        'autorizacoes_implementadas':{n:inspect.getsource(getattr(type(ma),n)) for n in
            ('has_view_permission','has_add_permission','has_change_permission','has_delete_permission')},
        'estado':'pendente equivalente funcional Next; uso residual tecnico nao aprovado'})
summary={'codigo':str(code),'total':len(rows),'admin':sum(1 for r in rows if r['modulo']=='django_admin'),
         'por_modulo':dict(Counter(r['modulo'] for r in rows)), 'por_tipo':dict(Counter(r['tipo'] for r in rows)),
         'modelos_admin':len(models),'banco_e_rede':'bloqueados por audit hook; nenhuma view executada'}
out.with_suffix('.json').write_text(json.dumps({'resumo':summary,'admin_negocios':models},ensure_ascii=False,indent=2))
print(json.dumps(summary,ensure_ascii=False))
