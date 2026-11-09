"""All 35 entrypoints, own DB snapshots and private bytes across route rollback."""
from pathlib import Path
import csv,json,re,sqlite3,hashlib,urllib.request,urllib.error,http.cookiejar
B=Path(__file__).resolve().parents[2];R=B/'runtime';O='http://127.0.0.1:19400';F=json.loads((R/'fixture-lote04.json').read_text());S=json.loads((R/'ensaio-lote04.json').read_text());cfg=R/'rotas.json'
jar=http.cookiejar.CookieJar();op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
def get(path,html=False):
 try:return op.open(urllib.request.Request(O+path,headers={'Accept':'text/html' if html else '*/*'}),timeout=30)
 except urllib.error.HTTPError as e:return e
def login(user):
 get('/api/v1/contexto/').read();csrf=next(c.value for c in jar if c.name=='csrftoken');r=op.open(urllib.request.Request(O+'/api/v1/auth/login/',data=json.dumps({'username':user,'password':'Ensaio-ficticio-2026!'}).encode(),headers={'Content-Type':'application/json','X-CSRFToken':csrf}));assert r.status==200;r.read()
def db():return sqlite3.connect('file:'+str(R/'temp/staging.sqlite3')+'?mode=ro',uri=True)
def estado(bruto=False):
 with db() as d:
  tables=[r[0] for r in d.execute("select name from sqlite_master where type='table' order by name") if r[0].startswith(('fornecimentos_','pedidos_','recibos_','cooperados_','fiscal_','financeiro_')) and r[0] not in ('pedidos_user','pedidos_historicaluser')]
  rows={t:d.execute('select * from '+t+' order by rowid').fetchall() for t in tables}
 if bruto:return rows
 return hashlib.sha256(json.dumps(rows,sort_keys=True,default=str).encode()).hexdigest(),len(tables)
def arquivos():return {str(p.relative_to(R/'midia')):hashlib.sha256(p.read_bytes()).hexdigest() for p in (R/'midia').rglob('*') if p.is_file()}
def mudar(mode):
 v=json.loads(cfg.read_text());v['fornecimentos']=mode;t=cfg.with_suffix('.novo');t.write_text(json.dumps(v));t.replace(cfg)
original=cfg.read_bytes();checks=[]
with db() as d:
 group=d.execute('select grupo_id from fornecimentos_tabelapreco where id=?',(F['tabela'],)).fetchone()[0]
 rule=d.execute('select id from fornecimentos_regralimite where programa_id=?',(F['programa'],)).fetchone()[0]
if group is None:
 with db() as d:
  existing=d.execute('select id from cooperados_grupocooperado where nome=?',('GRUPO RETORNO FICTICIO',)).fetchone()
  if existing:group=existing[0]
if group is None:
 login('gestor_demo');csrf=next(c.value for c in jar if c.name=='csrftoken')
 r=op.open(urllib.request.Request(O+'/api/v1/fornecimentos/cadastros/grupos/',data=json.dumps({'acao':'salvar','nome':'GRUPO RETORNO FICTICIO','descricao':'Cadastro sintético de apoio ao ensaio de rotas.'}).encode(),headers={'Content-Type':'application/json','X-CSRFToken':csrf}));assert r.status==200;group=json.loads(r.read())['objeto']['id']
antes,n=estado();detalhe_antes=estado(True);files=arquivos()
vals={'comprador_id':F['comprador'],'empenho_id':F['empenho'],'cooperado_id':F['cooperados']['a']['cooperado'],'fornecimento_id':S['a'],'nota_id':S['nota_a'],'lancamento_id':S['lancamento_a'],'tabela_id':F['tabela'],'grupo_id':group,'regra_id':rule,'acao':'cancelar'}
entries=list(csv.DictReader((B/'referencias/INVENTARIO_PROXIMO_LOTE_FORNECIMENTOS.csv').open()));assert len(entries)==35
native={'empenho_arquivo','nota_arquivo','comprovante_arquivo','fornecimento_acao','lancamento_novo','responder'}
try:
 for usuario,portal in [('gestor_demo',False),('produtor_a_f04',True)]:
  login(usuario);identidade=json.loads(get('/api/v1/contexto/').read())['usuario']
  anexo='/api/v1/fornecimentos/notas/'+str(S['nota_a'])+'/arquivo/';comp=S['comprovante_a_url'];data=get(anexo).read();proof=get(comp).read()
  for mode in ('atual','next','atual'):
   mudar(mode)
   for r in entries:
    if r['rota_atual'].startswith('/portal/')!=portal:continue
    path=re.sub(r'<(?:int|slug):(\w+)>',lambda m:str(vals[m[1]]),r['rota_atual']);path+='?entrega='+F['data']+'&programa='+str(F['programa'])
    response=get(path);expected='next' if mode=='next' and r['nome'] not in native else 'django';assert response.headers.get('X-Coopema-Staging-Interface')==expected,(r['nome'],mode,response.status);response.read();assert response.status in (200,405),(r['nome'],mode,response.status)
    checks.append({'entrada':r['nome'],'modo':mode,'interface':expected,'http':response.status})
   assert get(anexo).read()==data and get(comp).read()==proof
   ident=json.loads(get('/api/v1/contexto/').read());assert ident['usuario']==identidade,ident
   if portal:
    own=json.loads(get('/api/v1/fornecimentos/meus/').read());assert all(x['cooperado_id']==F['cooperados']['a']['cooperado'] for x in own['tabelas'][0]['linhas'])
    bad=get('/api/v1/fornecimentos/comprovantes/'+str(F['lancamento_b'])+'/',html=True);assert bad.status==404 and b'<!doctype html>' in bad.read()
   current=json.loads(cfg.read_text());old=json.loads(original);assert all(current.get(k)==old.get(k) for k in ('recibos','pedidos'))
  assert get('/legado/portal/' if portal else '/legado/fornecimentos/').headers['X-Coopema-Staging-Interface']=='django'
 if estado()[0]!=antes:
  depois=estado(True);print(json.dumps({'diferencas':{t:{'antes':detalhe_antes[t],'depois':depois[t]} for t in depois if detalhe_antes[t]!=depois[t]}},default=str),flush=True)
 assert estado()[0]==antes and arquivos()==files
 result={'origem':O,'entradas_distintas':len({x['entrada'] for x in checks}),'verificacoes':checks,'sequencia':'Django → Next → Django por conta','tabelas_negocio':n,'hash_banco_antes_depois':antes,'arquivos_midia_mesmos_hashes':len(files),'nota_arquivo_sha256':hashlib.sha256(data).hexdigest(),'sessao_e_titular_preservados':True,'recibos_pedidos_rotas_preservadas':True,'nenhuma_restauracao_banco':True,'excecao_snapshot':'pedidos_user e pedidos_historicaluser excluídos: login atualiza last_login e dispara histórico nativo de autenticação; negócio/históricos de negócio incluídos','erro_documento_entre_contas_HTML_404':True}
finally:cfg.write_bytes(original)
(B/'evidencias/retorno-rotas-lote04.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps({k:v for k,v in result.items() if k!='verificacoes'},ensure_ascii=False))
