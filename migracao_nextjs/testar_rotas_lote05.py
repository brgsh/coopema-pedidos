"""Independent module rollback: all 47 original entrypoints, no DB restoration."""
from pathlib import Path
import json,csv,re,sqlite3,hashlib,urllib.request,urllib.error,http.cookiejar
B=Path(__file__).resolve().parents[2];R=B/'runtime';F=json.loads((R/'fixture-lote05.json').read_text());S=json.loads((R/'ensaio-lote05.json').read_text());O='http://127.0.0.1:19700';cfg=R/'rotas.json';jar=http.cookiejar.CookieJar();op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
def get(path):
 try:return op.open(O+path,timeout=30)
 except urllib.error.HTTPError as e:return e
def login():
 get('/api/v1/contexto/').read();csrf=next(c.value for c in jar if c.name=='csrftoken');r=op.open(urllib.request.Request(O+'/api/v1/auth/login/',data=json.dumps({'username':'gestor_demo','password':'Ensaio-ficticio-2026!'}).encode(),headers={'Content-Type':'application/json','X-CSRFToken':csrf}));assert r.status==200;r.read()
def banco():
 with sqlite3.connect('file:'+str(R/'temp/staging.sqlite3')+'?mode=ro',uri=True) as d:
  tables=[r[0] for r in d.execute("select name from sqlite_master where type='table' order by name") if not r[0].startswith(('sqlite_','django_')) and r[0] not in ('auth_user','pedidos_historicaluser')]
  data={t:d.execute('select * from "'+t+'" order by rowid').fetchall() for t in tables}
 return hashlib.sha256(json.dumps(data,default=str,sort_keys=True).encode()).hexdigest(),len(tables)
def midia():return {str(p.relative_to(R/'midia')):hashlib.sha256(p.read_bytes()).hexdigest() for p in (R/'midia').rglob('*') if p.is_file()}
def mudar(k,v):
 a=json.loads(cfg.read_text());a[k]=v;t=cfg.with_suffix('.novo');t.write_text(json.dumps(a));t.replace(cfg)
rows=list(csv.DictReader((B/'evidencias/INVENTARIO_47_ENTRADAS_LOTE05.csv').open()));assert len(rows)==47
post={'fiscal_gerar','fiscal_testar_conexao','lancamento_acao','extrato_acao','trazer_repasses','sobras_acao'}
files={'fiscal_xml','fiscal_xml_de','fiscal_xml_cce','fiscal_danfe','fiscal_xml_inutilizacao'}
vals={'nota_id':S['nota'],'sequencia':1,'inutilizacao_id':S['inutilizacao'],'participante_id':F['destinatario'],'regra_id':F['regra'],'cooperado_id':3,'origem':'pedido','movimento_id':F['movimento'],'linha_id':S['linha_saida'],'conta_id':F['banco'],'categoria_id':F['categoria_despesa'],'projeto_id':F['projeto'],'ano':2026,'qual':'cancelamento'}
original=cfg.read_bytes() if cfg.exists() else json.dumps({k:'next' for k in ('recibos','pedidos','fornecimentos','fiscal','financeiro')}).encode();cfg.write_bytes(original)
login();identity=json.loads(get('/api/v1/contexto/').read())['usuario'];antes,n=banco();media=midia();docpaths=[f'/api/v1/fiscal/notas/{S["nota"]}/xml/',f'/api/v1/fiscal/notas/{S["nota"]}/xml/cancelamento/',f'/api/v1/fiscal/notas/{S["nota"]}/cce/1/xml/',f'/api/v1/fiscal/notas/inutilizacoes/{S["inutilizacao"]}/xml/'];docs={p:get(p).read() for p in docpaths};checks=[]
try:
 for module in ('fiscal','financeiro'):
  for mode in ('atual','next','atual'):
   mudar(module,mode)
   for r in rows:
    if r['modulo']!=module:continue
    extra=dict(vals);extra['acao']='baixar' if r['nome']=='lancamento_acao' else 'ignorar' if r['nome']=='extrato_acao' else 'apurar'
    path=re.sub(r'<(?:int|slug):(\w+)>',lambda m:str(extra[m[1]]),r['rota_atual']);res=get(path);expected='next' if mode=='next' and r['nome'] not in post|files else 'django';assert res.headers.get('X-Coopema-Staging-Interface')==expected,(r['nome'],mode,res.status);res.read();assert res.status in ((404,405) if r['nome'] in post else (200,)),(r['nome'],mode,res.status)
    checks.append({'modulo':module,'entrada':r['nome'],'modo':mode,'interface':expected,'http':res.status})
   assert json.loads(get('/api/v1/contexto/').read())['usuario']==identity
   assert all(get(p).read()==raw for p,raw in docs.items())
   current=json.loads(cfg.read_text());old=json.loads(original);assert all(current.get(k)==old.get(k) for k in old if k!=module)
  # Restore this module too before proving the other independently.
  cfg.write_bytes(original)
 assert banco()[0]==antes and midia()==media
 result={'origem':O,'entradas':len({(x['modulo'],x['entrada']) for x in checks}),'verificacoes':checks,'troca_independente_por_modulo':True,'sessao_e_usuario_preservados':True,'tabelas_negocio':n,'hash_banco_negocio_antes_depois':antes,'arquivos_midia_mesmos_hashes':len(media),'xmls_mesmos_bytes':{p:hashlib.sha256(x).hexdigest() for p,x in docs.items()},'nenhuma_restauracao_banco':True,'excecao_hash':'infraestrutura Django e auth_user e pedidos_historicaluser excluídos: entrar altera last_login e histórico nativo de autenticação; históricos de negócio incluídos'}
finally:cfg.write_bytes(original)
(B/'evidencias/retorno-rotas-lote05.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps({k:v for k,v in result.items() if k!='verificacoes'},ensure_ascii=False))
