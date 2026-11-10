"""Native presence IDs in a live browser, draft versioning and state-specific operations."""
from pathlib import Path
import json,re,hashlib
from playwright.sync_api import sync_playwright,expect
B=Path(__file__).resolve().parents[2];R=B/'runtime';O='http://127.0.0.1:19800';F=json.loads((R/'fixture-lote06.json').read_text());S=json.loads((R/'ensaio-lote06.json').read_text());proof={}
with sync_playwright() as w:
 b=w.chromium.launch();c=b.new_context(locale='pt-BR',timezone_id='America/Sao_Paulo');c.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort());p=c.new_page();p.goto(O+'/app/login/');p.get_by_label('Usuário',exact=True).fill('secretaria_f06');p.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_role('button',name='Entrar',exact=True).click();p.locator('.account').wait_for()
 def data():
  r=c.request.get(O+f'/api/v1/assembleias/assembleias/{S["encontro"]}/');assert r.status==200;return r.json()
 def enviar(title,values={}):
  d=p.locator('details.task-operation').filter(has=p.locator('summary').filter(has_text=re.compile('^'+re.escape(title)+'$')));expect(d).to_have_count(1)
  if d.get_attribute('open') is None:d.locator('summary').click()
  for name,val in values.items():d.locator('[name="'+name+'"]').select_option([str(x) for x in val])
  d.get_by_role('button',name='Conferir e continuar',exact=True).click()
  with p.expect_response(lambda r:'/api/v1/' in r.url and r.request.method=='POST') as rr:p.get_by_role('dialog').get_by_role('button',name='Confirmar ação',exact=True).click()
  assert rr.value.status==200
 old=data();text=old['dados']['encontro']['texto'];fields=next(a for a in old['acoes'] if a['acao']=='presenca')['campos'];ids=[o['id'] for o in next(f for f in fields if f['nome']=='presente')['opcoes']];records=old['dados']['presencas'];assert any(r['id']!=r['cooperado_id'] for r in records)
 p.goto(O+f'/app/assembleias/assembleias/{S["encontro"]}/');p.locator('details.task-operation').first.wait_for();enviar('Registrar presenças',{'presente':ids});new=data();assert new['dados']['presentes']==len(ids);assert new['dados']['encontro']['texto']==text
 p.goto(O+f'/app/assembleias/assembleias/{S["encontro"]}/');p.locator('details.task-operation').first.wait_for();enviar('Gerar texto da ata');after=data();assert after['dados']['encontro']['status']=='realizada';assert any('anterior' in f['titulo'] for f in after['arquivos']);raw=c.request.get(O+f'/api/v1/assembleias/assembleias/{S["encontro"]}/ata-assinada/').body();assert hashlib.sha256(raw).hexdigest()==S['ata_assinada_sha256'];proof.update(presencas_ids_nativos_distintos_do_cooperado=True,presentes=len(ids),texto_nao_alterado_por_salvar_presencas=True,regeneracao_texto_explicita=True,arquivo_assinado_anterior_preservado=True,nao_aprova_assembleia_real=True)
 for label,co in [('desligado',F['capital']['restituicao']),('ativo',F['capital']['cedente'])]:
  r=c.request.get(O+f'/api/v1/cooperados/capital/{co}/').json();titles={a['titulo'] for a in r['acoes']}
  if label=='desligado':assert 'Subscrever quotas' not in titles and 'Transferir quotas' not in titles;assert r['dados']['capital_a_restituir_centavos']==7500;assert 'a_integralizar' not in r['dados']
  else:assert 'Subscrever quotas' in titles and 'Transferir quotas' in titles and 'Restituir capital' not in titles
 r=c.request.get(O+'/api/v1/cooperados/desligamentos/').json();assert not any(str(S['desligamento'])==a['url'].split('/')[-3] for a in r['acoes']);proof['capital_e_desligamento_acoes_conforme_estado']=True
 proof.update(origem=O,navegador=b.version);(B/'evidencias/paridade-estados-navegador.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2));print(proof);b.close()
