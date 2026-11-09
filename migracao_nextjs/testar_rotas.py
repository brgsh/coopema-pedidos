"""Actual loopback cutover/rollback without stopping Django or modifying data."""
from pathlib import Path
import hashlib
import json
import urllib.request
import http.cookiejar

B=Path(__file__).resolve().parents[2]
cfg=B/'runtime/rotas.json'
O='http://127.0.0.1:19400'
jar=http.cookiejar.CookieJar()
opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
def get(path):
    return opener.open(O+path,timeout=30)
try:get('/api/v1/contexto/')
except urllib.error.HTTPError as e:assert e.code==401
token=next(c.value for c in jar if c.name=='csrftoken')
login=urllib.request.Request(O+'/api/v1/auth/login/',data=json.dumps({'username':'equipe_demo','password':'Ensaio-ficticio-2026!'}).encode(),
                             headers={'Content-Type':'application/json','X-CSRFToken':token})
assert opener.open(login).status==200
q='?rede=MUNICIPAL_GRAVATAI&data=2026-10-26'
original=cfg.read_bytes() if cfg.exists() else None
result={}
def mudar(value):
    temp=cfg.with_suffix('.novo');temp.write_text(json.dumps({'recibos':value}));temp.replace(cfg)
try:
    antes=json.loads(get('/api/v1/recibos/'+q).read())
    r=next(i['recibo'] for i in antes['itens'] if i['recibo'])
    pdf=get('/api/v1/recibos/'+str(r['id'])+'/pdf/'+q).read()
    for mode in ['atual','next','atual']:
        mudar(mode)
        response=get('/recibos/'+q)
        interface=response.headers.get('X-Coopema-Staging-Interface')
        assert interface==('next' if mode=='next' else 'django'),(mode,interface)
        response.read()
        paths=['/recibos/importar/','/recibos/importacao/1/','/recibos/smed/','/recibos/smed/1/','/recibos/alteracoes/','/recibos/alteracoes/1/','/recibos/configuracao/','/recibos/documentos/','/recibos/modelos/','/recibos/trilha/','/recibos/controle-fiscal/','/recibos/entrega/'+str(antes['itens'][0]['id'])+'/']
        for path in paths:
            try:res=get(path+q)
            except urllib.error.HTTPError as e:res=e
            assert res.headers.get('X-Coopema-Staging-Interface')==('next' if mode=='next' else 'django'),(path,mode)
            res.read()
        export=get('/recibos/trilha/'+q+'&formato=csv')
        assert export.headers['X-Coopema-Staging-Interface']=='django' and 'text/csv' in export.headers['Content-Type']
        export.read()
        legado=get('/legado/recibos/'+q)
        assert legado.status==200 and legado.headers['X-Coopema-Staging-Interface']=='django'
        legado.read()
        assert json.loads(get('/api/v1/contexto/').read())['usuario']['nome']=='equipe_demo'
        assert get('/api/v1/recibos/'+str(r['id'])+'/pdf/'+q).read()==pdf
    depois=json.loads(get('/api/v1/recibos/'+q).read())
    assert [(i['id'],i['recibo']) for i in antes['itens']]==[(i['id'],i['recibo']) for i in depois['itens']]
    result={'origem':O,'sequencia':['Django','Next','Django'],'retorno_por_rota_sem_reinicio':True,'paginas_adicionais_verificadas':paths,'CSV_permanece_Django':True,
            'sessao_preservada':True,'via_legada_disponivel':True,'recibos_hashes_numeros_preservados':True,
            'PDF_sha256_inalterado':hashlib.sha256(pdf).hexdigest(),'config_final':'atual'}
finally:
    if original is None:
        mudar('atual')
    else:cfg.write_bytes(original)
(B/'evidencias/troca-e-retorno-rotas.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result))
