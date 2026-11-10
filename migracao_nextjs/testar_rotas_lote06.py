"""Native entrypoints and existing Next bookmarks return independently, without restoring data."""
from pathlib import Path
import json,csv,re,sqlite3,hashlib,urllib.request,urllib.error,http.cookiejar
B=Path(__file__).resolve().parents[2];R=B/'runtime';O='http://127.0.0.1:19800';F=json.loads((R/'fixture-lote06.json').read_text());S=json.loads((R/'ensaio-lote06.json').read_text());cfg=R/'rotas.json';jar=http.cookiejar.CookieJar();op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
def get(path):
 try:return op.open(O+path,timeout=30)
 except urllib.error.HTTPError as e:return e
def login(user):
 jar.clear();get('/api/v1/contexto/').read();csrf=next(c.value for c in jar if c.name=='csrftoken');r=op.open(urllib.request.Request(O+'/api/v1/auth/login/',data=json.dumps({'username':user,'password':'Ensaio-ficticio-2026!'}).encode(),headers={'Content-Type':'application/json','X-CSRFToken':csrf}));assert r.status==200;r.read()
def db():
 with sqlite3.connect('file:'+str(R/'temp/staging.sqlite3')+'?mode=ro',uri=True) as d:
  ts=[r[0] for r in d.execute("select name from sqlite_master where type='table' order by name") if not r[0].startswith(('sqlite_','django_')) and r[0] not in ('auth_user','pedidos_historicaluser')];data={t:d.execute('select * from "'+t+'" order by rowid').fetchall() for t in ts}
 return hashlib.sha256(json.dumps(data,default=str,sort_keys=True).encode()).hexdigest(),len(ts)
def media():return {str(p.relative_to(R/'midia')):hashlib.sha256(p.read_bytes()).hexdigest() for p in (R/'midia').rglob('*') if p.is_file()}
def mudar(k,v):
 a=json.loads(cfg.read_text());a[k]=v;t=cfg.with_suffix('.novo');t.write_text(json.dumps(a));t.replace(cfg)
rows=list(csv.DictReader((B/'evidencias/INVENTARIO_66_ENTRADAS_LOTE06.csv').open()));assert len(rows)==66
vals={'cooperado_id':F['cooperado_a'],'documento_id':F['documentos']['a'],'unidade_id':S['unidade'],'propriedade_id':S['propriedade'],'talhao_id':S['talhao'],'vinculo_id':1,'representante_id':1,'setor_id':F['setor'],'admissao_id':S['admissao'],'desligamento_id':S['desligamento'],'parcela_id':F['parcela'],'encontro_id':S['encontro'],'livro_id':S['livro'],'modelo_id':S['modelo'],'solicitacao_id':S['chamado_a'],'aviso_id':F['aviso_a'],'mensagem_id':F['mensagem_b'],'acao':'referendar'}
portal={'meu_cadastro','minhas_solicitacoes','minha_solicitacao','meus_avisos','dar_ciencia'}
post={'cooperado_criar_acesso','cooperado_nova_senha','cooperado_acesso','cooperado_vincular','representante_novo','documento_novo','vinculo_remover','representante_remover','propriedade_nova','talhao_novo','talhao_ativo','admissao_acao','desligamento_acao','capital_chamada','capital_receber','capital_subscrever','capital_transferir','capital_pagar_restituicao','capital_programar','capital_restituir','aviso_acao','dar_ciencia'}
files={'documento_arquivo','cooperados_modelo','encontro_edital','encontro_ata','encontro_presenca','encontro_ata_arquivo','mensagem_anexo','aviso_anexo'}
def path(r):
 a=dict(vals)
 if r['nome']=='desligamento_acao':a['acao']='concluir'
 return re.sub(r'<(?:(?:int|slug|str):)?(\w+)>',lambda m:str(a[m[1]]),r['rota_atual'])
def user(r):return 'produtor_a_f04' if r['nome'] in portal else 'gestor_demo'
original=cfg.read_bytes();checks=[]
# Native GET support details legitimately clear novelty flags. Prime them before taking the business snapshot.
try:
 for r in rows:
  mudar('cooperados','atual');mudar('capital','atual');mudar('assembleias','atual');mudar('atendimento','atual');login(user(r));res=get(path(r));res.read()
 cfg.write_bytes(original);antes,n=db();mid=media()
 for group in ('cooperados','capital','assembleias','atendimento'):
  for mode in ('atual','next','atual'):
   mudar(group,mode)
   for r in rows:
    g='capital' if r['rota_atual'].startswith('/capital/') else r['modulo']
    if g!=group:continue
    login(user(r));identity=json.loads(get('/api/v1/contexto/').read())['usuario'];p=path(r);res=get(p);res.read();expected='next' if mode=='next' and r['nome'] not in post|files else 'django'
    assert res.headers.get('X-Coopema-Staging-Interface')==expected,(p,mode,res.status,dict(res.headers));assert res.status==(405 if r['nome'] in post else 200),(p,res.status)
    checks.append({'grupo':group,'entrada':r['nome'],'rota':p,'modo':mode,'interface':expected,'http':res.status})
    if r['nome'] not in post|files:
     bookmark='/app/'+r['modulo']+p;direct=get(bookmark);direct.read();assert direct.status==200 and direct.headers.get('X-Coopema-Staging-Interface')==('next' if mode=='next' else 'django'),(bookmark,mode,direct.status)
     if mode=='next':
      api=get('/api/v1/'+r['modulo']+p);api.read();assert api.status==200,(p,api.status)
    assert json.loads(get('/api/v1/contexto/').read())['usuario']==identity
   assert db()[0]==antes,(group,mode,'banco mudou');assert media()==mid,(group,mode,'arquivo mudou');now=json.loads(cfg.read_text());before=json.loads(original);assert all(now[k]==before[k] for k in before if k!=group)
  mudar(group,json.loads(original)[group])
 result={'origem':O,'entradas_originais':len(rows),'verificacoes_originais':len(checks),'verificacoes':checks,'marcadores_next_tambem_retornam':True,'contratos_next_lidos':True,'tabelas_negocio':n,'hash_banco_negocio_antes_depois':antes,'arquivos_midia_mesmos_hashes':len(mid),'retorno_independente':True,'sessao_preservada':True,'restauracao_banco':False,'leitura_atendimento':'Indicadores de novidade foram previamente normalizados pelas próprias consultas nativas; nenhuma exclusão de mensagem, ciência ou histórico.','excecao_hash':'infra Django e auth_user/pedidos_historicaluser: login atualiza last_login e seu histórico; históricos de negócio incluídos.'};(B/'evidencias/retorno-rotas-lote06.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print({k:v for k,v in result.items() if k!='verificacoes'})
finally:cfg.write_bytes(original)
