"""Read-only business snapshots, session and attachment hashes across route rollback."""
from pathlib import Path
import json,urllib.request,urllib.error,http.cookiejar,hashlib,sqlite3
B=Path(__file__).resolve().parents[2];R=B/'runtime';F=json.loads((R/'fixture-lote03.json').read_text());S=json.loads((R/'ensaio-lote03.json').read_text());O='http://127.0.0.1:19700';cfg=R/'rotas.json'
jar=http.cookiejar.CookieJar();op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
def get(path):
 try:return op.open(O+path,timeout=30)
 except urllib.error.HTTPError as e:return e
def login(user):
 get('/api/v1/contexto/');csrf=next(c.value for c in jar if c.name=='csrftoken')
 r=op.open(urllib.request.Request(O+'/api/v1/auth/login/',data=json.dumps({'username':user,'password':'Ensaio-ficticio-2026!'}).encode(),headers={'Content-Type':'application/json','X-CSRFToken':csrf}));assert r.status==200;r.read()
def estado():
 with sqlite3.connect('file:'+str(R/'temp/staging.sqlite3')+'?mode=ro',uri=True) as db:
  tables=['pedidos_pedido','pedidos_itempedido','pedidos_contrato','pedidos_clienteproduto','pedidos_historicalpedido','pedidos_historicalitempedido','recibos_recibo','recibos_numeracaosemana','recibos_sequenciarecibo']
  dados={t:db.execute('select * from '+t+' order by id').fetchall() for t in tables}
 return hashlib.sha256(json.dumps(dados,default=str,sort_keys=True).encode()).hexdigest()
def mudar(mode):
 d=json.loads(cfg.read_text()) if cfg.exists() else {'recibos':'atual'};d['pedidos']=mode;p=cfg.with_suffix('.novo');p.write_text(json.dumps(d));p.replace(cfg)
original=cfg.read_bytes() if cfg.exists() else None;antes=estado();checks=[]
try:
 login('escola_a_demo');anexo='/api/v1/pedidos/pedidos/'+str(S['novo_a'])+'/af/arquivo/'
 # The original A order has an AF, the replacement intentionally does not.
 anexo='/api/v1/pedidos/pedidos/'+str(S['pedido_a'])+'/af/arquivo/'
 data=get(anexo).read();contrato='/api/v1/pedidos/contratos/'+str(F['escolas']['a']['contrato'])+'/arquivo/';file_contrato=get(contrato).read()
 for mode in ('atual','next','atual'):
  mudar(mode)
  for path in ('/painel/','/historico/','/cancelar/'+str(S['novo_a'])+'/'):
   r=get(path);assert r.headers['X-Coopema-Staging-Interface']==('next' if mode=='next' else 'django');r.read()
  assert get(anexo).read()==data and get(contrato).read()==file_contrato
  d=json.loads(get('/api/v1/pedidos/escola/').read());assert d['cliente']['id']==F['escolas']['a']['cliente'] and d['pedido']['id']==S['novo_a']
  legacy=get('/legado/painel/');assert legacy.headers['X-Coopema-Staging-Interface']=='django';legacy.read();checks.append(mode)
 login('equipe_demo')
 paths=['/admin-painel/','/admin-clientes/1/pedidos/','/admin-clientes/1/novo-pedido/','/admin-cancelar/'+str(S['novo_a'])+'/', '/cadastros/clientes/','/cadastros/clientes/1/','/cadastros/clientes/novo/','/cadastros/produtos/','/cadastros/produtos/novo/','/cadastros/contratos/','/cadastros/contratos/1/','/cadastros/contratos/1/editar/']
 for mode in ('next','atual'):
  mudar(mode)
  for path in paths:
   r=get(path);assert r.headers['X-Coopema-Staging-Interface']==('next' if mode=='next' else 'django'),path;r.read()
  for path in ('/recibo/'+str(S['novo_a'])+'/pdf/','/relatorio/geral/','/guias/?entrega=2026-11-16'):
   r=get(path);assert r.headers['X-Coopema-Staging-Interface']=='django';r.read()
 assert estado()==antes
 result={'origem':O,'sequencia_escola':checks,'rotas_equipe_testadas':paths,'banco_pedidos_itens_contratos_historico_e_recibos_inalterados':True,'sessao_escola_preservada':True,'anexos_af_e_contrato_mesmos_bytes':True,'af_sha256':hashlib.sha256(data).hexdigest(),'legado_acessivel':True,'PDF_XLSX_guias_permanecem_Django':True,'nenhuma_restauracao_banco':True}
finally:
 if original is None:cfg.write_text(json.dumps({'recibos':'atual','pedidos':'atual'}))
 else:cfg.write_bytes(original)
(B/'evidencias/retorno-rotas-lote03.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False))
