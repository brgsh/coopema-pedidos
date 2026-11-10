"""Shared entry rollback with current data/files and all other route flags untouched."""
from pathlib import Path
import json,sqlite3,hashlib,urllib.request,urllib.error,http.cookiejar
B=Path(__file__).resolve().parents[2];R=B/'runtime';cfg=R/'rotas.json';O='http://127.0.0.1:19900';original=cfg.read_bytes();checks=[]
def snapshot():
 with sqlite3.connect('file:'+str(R/'temp/staging.sqlite3')+'?mode=ro',uri=True) as db:
  tables=[x[0] for x in db.execute("select name from sqlite_master where type='table' order by name") if not x[0].startswith(('sqlite_','django_')) and x[0] not in ['auth_user','pedidos_historicaluser']];data={t:db.execute('select * from "'+t+'" order by rowid').fetchall() for t in tables};data['sequencias']=[x for x in db.execute('select name,seq from sqlite_sequence order by name') if x[0] in tables]
 return {'negocio_historico_snapshot_sequencia':hashlib.sha256(json.dumps(data,default=str,sort_keys=True).encode()).hexdigest(),'tabelas':len(tables),'arquivos':{str(p.relative_to(R/'midia')):hashlib.sha256(p.read_bytes()).hexdigest() for p in (R/'midia').rglob('*') if p.is_file()}}
class SemRedirecionamento(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*args,**kwargs):return None
jar=http.cookiejar.CookieJar();op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
direto=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar),SemRedirecionamento())
def get(path,primeira=False):
 try:return (direto if primeira else op).open(O+path,timeout=30)
 except urllib.error.HTTPError as e:return e
get('/api/v1/contexto/').read();csrf=next(x.value for x in jar if x.name=='csrftoken');op.open(urllib.request.Request(O+'/api/v1/auth/login/',data=json.dumps({'username':'gestor_demo','password':'Ensaio-ficticio-2026!'}).encode(),headers={'Content-Type':'application/json','X-CSRFToken':csrf})).read();identity=json.loads(get('/api/v1/contexto/').read())['usuario'];session=next(x.value for x in jar if x.name=='coopema_layout_session');before=snapshot()
try:
 for mode in ['atual','next','atual']:
  flags=json.loads(original);flags['layout']=mode;cfg.write_text(json.dumps(flags))
  for path in ['/','/login/','/minha-senha/']:
   r=get(path,True);raw=r.read();assert r.status in ([200] if mode=='next' else [200,302]);assert r.headers.get('X-Coopema-Staging-Interface')==('next' if mode=='next' else 'django');checks.append({'rota':path,'modo':mode,'http':r.status,'interface':r.headers['X-Coopema-Staging-Interface']})
  assert snapshot()==before;assert json.loads(get('/api/v1/contexto/').read())['usuario']==identity;assert next(x.value for x in jar if x.name=='coopema_layout_session')==session;assert all(json.loads(cfg.read_text())[k]==json.loads(original)[k] for k in json.loads(original) if k!='layout')
 proof={'verificacoes':checks,'mesmo_banco_corrente':True,'restauracao_db':False,'sessao_outras_flags_preservadas':True,'tabelas':before['tabelas'],'arquivos':len(before['arquivos']),'hash_banco_historico_snapshot_sequencia':before['negocio_historico_snapshot_sequencia']};(B/'evidencias/retorno-layout.json').write_text(json.dumps(proof,indent=2));print(proof)
finally:cfg.write_bytes(original)
