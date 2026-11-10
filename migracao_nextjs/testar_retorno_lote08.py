"""Native/Next/native return, current database, GET only, per operation. No database restoration."""
from pathlib import Path
import ast,json,sqlite3,hashlib,urllib.request,urllib.error,http.cookiejar
B=Path(__file__).resolve().parents[2];R=B/'runtime';O='http://127.0.0.1:19900';F=json.loads((R/'fixture-lote08.json').read_text());cfg=R/'rotas.json';inventory=json.loads((B/'evidencias/INVENTARIO_OPERACOES_LOTE08.json').read_text());jar=http.cookiejar.CookieJar();op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
def get(path):
 try:return op.open(O+path,timeout=30)
 except urllib.error.HTTPError as e:return e
def login():
 get('/api/v1/contexto/').read();token=next(c.value for c in jar if c.name=='csrftoken');r=op.open(urllib.request.Request(O+'/api/v1/auth/login/',data=json.dumps({'username':'gestor_demo','password':'Ensaio-ficticio-2026!'}).encode(),headers={'Content-Type':'application/json','X-CSRFToken':token}));assert r.status==200;r.read()
def fingerprint():
 with sqlite3.connect('file:'+str(R/'temp/staging.sqlite3')+'?mode=ro',uri=True) as d:
  ts=[x[0] for x in d.execute("select name from sqlite_master where type='table' order by name") if not x[0].startswith(('sqlite_','django_')) and x[0] not in ['auth_user','pedidos_historicaluser']];values={t:d.execute('select * from "'+t+'" order by rowid').fetchall() for t in ts};values['sequencias']=list(d.execute('select name,seq from sqlite_sequence order by name'))
 files={str(p.relative_to(R/'midia')):hashlib.sha256(p.read_bytes()).hexdigest() for p in (R/'midia').rglob('*') if p.is_file()}
 return {'banco_historicos_snapshots':hashlib.sha256(json.dumps(values,sort_keys=True,default=str).encode()).hexdigest(),'arquivos':files,'tabelas':len(ts)}
def flag(mod,mode):
 value=json.loads(cfg.read_text());value[mod]=mode;t=cfg.with_suffix('.novo');t.write_text(json.dumps(value));t.replace(cfg)
forms=next(ast.literal_eval(n.value) for n in ast.parse((B/'backend/pedidos/administracao.py').read_text()).body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='FORMULARIOS' for t in n.targets))

rows=[('gestao','/gestao/','/api/v1/gestao/',200),('gestao','/gestao/numeros/?ano=2026&mes=11','/api/v1/gestao/numeros/?ano=2026&mes=11',200),('auditoria','/admin-auditoria/?modelo=recibos.rede','/api/v1/auditoria/?modelo=recibos.rede',200)]
for m in inventory['modelos']:
 if not m['equivalente']:continue
 path=m['origem'];api='/api/v1/administracao/'+m['modelo'].replace('.','/')+'/'
 rows.append(('administracao',path,api,200))
 caps={o['operacao']:o.get('permitido_nativo_super_ficticio') for o in m['operacoes']}
 if m['modelo'] in {'financeiro.movimento'} or any(o['situacao'].startswith('Equivalente disponível') and o['operacao']=='adicionar' for o in m['operacoes']):rows.append(('administracao',path+'add/',api+'novo/',200 if caps['adicionar'] else 403))
 if m['amostra_ficticia'] is not None:
  pk=str(m['amostra_ficticia']);rows.extend([('administracao',path+pk+'/change/',api+pk+'/',200),('administracao',path+pk+'/history/',api+pk+'/historico/',200)])
  if any(o['situacao'].startswith('Equivalente disponível') and o['operacao']=='excluir' for o in m['operacoes']):rows.append(('administracao',path+pk+'/delete/',api+pk+'/excluir/',200))
original=cfg.read_bytes();out=[]
try:
 login();before=fingerprint()
 for mod in ['gestao','auditoria','administracao']:
  for mode in ['atual','next','atual']:
   flag(mod,mode)
   for group,path,api,expected in rows:
    if group!=mod:continue
    response=get(path);response.read();interface=response.headers.get('X-Coopema-Staging-Interface');cutover=mod!='administracao' or '.'.join(path.split('/')[2:4]) in forms
    assert interface==('next' if mode=='next' and cutover else 'django'),(path,mode,interface)
    assert response.status==(200 if mode=='next' and cutover else expected),(path,mode,response.status,expected)
    r=get(api);r.read();assert r.status==expected,(api,r.status,expected);out.append({'modulo':mod,'rota':path,'modo':mode,'http_html':response.status,'interface':interface,'api':api,'http_api':r.status})
   assert fingerprint()==before,(mod,mode,'houve alteração de dados')
   assert all(json.loads(cfg.read_text())[k]==json.loads(original)[k] for k in json.loads(original) if k!=mod)
  flag(mod,json.loads(original)[mod])
 # Unmigrated technical operations, popups and historical reverts remain on Django explicitly.
 for path in ['/admin/auth/user/','/admin/auth/group/','/admin/recibos/sequenciarecibo/','/admin/recibos/rede/?_popup=1','/admin/autocomplete/']:
  r=get(path);r.read();assert r.headers.get('X-Coopema-Staging-Interface')=='django';out.append({'tecnica':path,'interface':'django','http':r.status})
 assert fingerprint()==before
 proof={'rotas_operacoes':len(rows),'verificacoes':out,'tabelas':before['tabelas'],'arquivos_preservados':len(before['arquivos']),'hash_banco_historicos_snapshots':before['banco_historicos_snapshots'],'mesmo_banco_corrente':True,'restauracao_db':False,'retorno_independente':True,'exclusoes':'Infra Django/auth/last_login excluídos; sem restauração. Mutações e ramos sem amostra não são certificados por estes GETs.'};(B/'evidencias/retorno-lote08.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2));print({k:v for k,v in proof.items() if k!='verificacoes'})
finally:cfg.write_bytes(original)
