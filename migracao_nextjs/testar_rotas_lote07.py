"""Independent route return using the current database; no backup restore or file mutations."""
from pathlib import Path
import json,csv,re,sqlite3,hashlib,urllib.request,urllib.error,http.cookiejar
B=Path(__file__).resolve().parents[2];R=B/'runtime';O='http://127.0.0.1:19800';F=json.loads((R/'fixture-lote07.json').read_text());S=json.loads((R/'ensaio-lote07.json').read_text());X=json.loads((R/'ensaio-complementar-lote07.json').read_text());E=json.loads((R/'fixture-complemento-lote07.json').read_text());cfg=R/'rotas.json';jar=http.cookiejar.CookieJar();op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar));rows=json.loads((B/'evidencias/INVENTARIO_LOTE07.json').read_text())['rotas']
def get(path):
 try:return op.open(O+path,timeout=30)
 except urllib.error.HTTPError as e:return e
def login(u):
 jar.clear();get('/api/v1/contexto/').read();csrf=next(x.value for x in jar if x.name=='csrftoken');r=op.open(urllib.request.Request(O+'/api/v1/auth/login/',data=json.dumps({'username':u,'password':'Ensaio-ficticio-2026!'}).encode(),headers={'Content-Type':'application/json','X-CSRFToken':csrf}));assert r.status==200;r.read()
def sql(q,p=()):
 with sqlite3.connect('file:'+str(R/'temp/staging.sqlite3')+'?mode=ro',uri=True) as d:return d.execute(q,p).fetchall()
def db():
 with sqlite3.connect('file:'+str(R/'temp/staging.sqlite3')+'?mode=ro',uri=True) as d:
  ts=[r[0] for r in d.execute("select name from sqlite_master where type='table' order by name") if not r[0].startswith(('sqlite_','django_')) and r[0] not in ('auth_user','pedidos_historicaluser')];data={t:d.execute('select * from "'+t+'" order by rowid').fetchall() for t in ts};data['sequencias']=[x for x in d.execute('select name,seq from sqlite_sequence order by name') if x[0] in ts]
 return hashlib.sha256(json.dumps(data,default=str,sort_keys=True).encode()).hexdigest(),len(ts)
def midia():return {str(p.relative_to(R/'midia')):hashlib.sha256(p.read_bytes()).hexdigest() for p in (R/'midia').rglob('*') if p.is_file()}
def flag(m,v):
 a=json.loads(cfg.read_text());a[m]=v;t=cfg.with_suffix('.novo');t.write_text(json.dumps(a));t.replace(cfg)
vals={'ciclo_id':S['ciclo'],'cooperado_id':F['jornada']['a']['cooperado'],'reuniao_id':S['reuniao'],'cultura_id':F['cultura'],'responsavel_id':F['responsavel'],'fornecimento_id':E['fornecimentos']['a'],'tipo':'nota','objeto_id':S['nota'],'servico_id':F['jornada']['a']['servico'],'ordem_id':F['jornada']['a']['ordem'],'equipamento_id':S['equipamento'],'pergunta_id':X['pergunta'],'tipo_id':F['tipo_servico'],'qual':'horimetro','registro_id':sql('select id from trator_registro where ordem_id=? order by id desc',(F['jornada']['a']['ordem'],))[0][0],'vistoria_id':sql('select id from trator_vistoria where equipamento_id=?',(S['equipamento_vistoria'],))[0][0]}
files={'caderno_imprimir','caderno_arquivo','meu_caderno_imprimir','vistoria_foto','servico_trator_foto','servico_trator_comprovante','ordem_imprimir','registro_foto'};post={'caderno_enviar','executar_enviar','vistoria_enviar'};portal={'meu_caderno','meu_ciclo','meu_caderno_imprimir','meus_lotes','caderno_campo','meus_servicos','meu_servico'}
def path(r):return re.sub(r'<(?:(?:int|slug|str):)?(\w+)>',lambda m:str(vals[m[1]]),r['rota_atual'])
original=cfg.read_bytes();out=[]
try:
 # Prime only native GET effects (OS initialization, if any), before fingerprinting business state.
 for r in rows:
  if r['modulo']=='auxiliar':continue
  flag(r['modulo'],'atual');login('produtor_a_f04' if r['nome'] in portal else 'gestor_demo');get(path(r)).read()
 cfg.write_bytes(original);antes,n=db();media=midia()
 for mod in ('caderno','trator'):
  for modo in ('atual','next','atual'):
   flag(mod,modo)
   for r in rows:
    if r['modulo']!=mod:continue
    login('produtor_a_f04' if r['nome'] in portal else 'gestor_demo');p=path(r);res=get(p);raw=res.read();expected='next' if modo=='next' and r['nome'] not in files|post else 'django';status=405 if r['nome'] in post else 404 if r['nome'] in {'lotes_entrega','servico_trator_foto'} and modo=='atual' or r['nome']=='servico_trator_foto' else 200
    # No optional request-level photo was attached to the synthetic service; record that truthful 404 in both modes.
    if r['nome']=='servico_trator_foto':status=404
    assert res.headers.get('X-Coopema-Staging-Interface')==expected,(p,modo,dict(res.headers));assert res.status==status,(p,modo,res.status,status);out.append({'grupo':mod,'entrada':r['nome'],'rota':p,'modo':modo,'interface':expected,'http':res.status})
    if r['nome'] not in files|post:
     direct=get('/app/'+mod+p);direct.read();assert direct.headers.get('X-Coopema-Staging-Interface')==('next' if modo=='next' else 'django');assert direct.status==(404 if r['nome']=='lotes_entrega' and modo=='atual' else 200)
     if modo=='next':api=get('/api/v1/'+mod+p);api.read();assert api.status==200,(p,api.status)
   assert db()[0]==antes,(mod,modo,'banco alterado');assert midia()==media;assert all(json.loads(cfg.read_text())[k]==json.loads(original)[k] for k in json.loads(original) if k!=mod)
  flag(mod,json.loads(original)[mod])
 for r in rows:
  if r['modulo']=='auxiliar':res=get(path(r));res.read();assert res.status==200;out.append({'entrada':r['nome'],'rota':path(r),'interface':'django','http':200})
 result={'origem':O,'entradas':52,'verificacoes':out,'tabelas_negocio':n,'hash_banco_historico_snapshots_sequencias':antes,'arquivos_hash_iguais':len(media),'retorno_independente':True,'mesmo_banco_corrente':True,'restauracao_db':False,'excecoes':'GET de lotes_entrega é nativamente POST-only/404; o candidato adiciona tarefa GET protegida. Foto opcional da solicitação ausente retorna404. Arquivos/fotos das execuções e impressões existentes foram autenticados. Infra Django/auth_user/histórico de last_login não compõem o fingerprint.'};(B/'evidencias/retorno-rotas-lote07.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print({k:v for k,v in result.items() if k!='verificacoes'})
finally:cfg.write_bytes(original)
