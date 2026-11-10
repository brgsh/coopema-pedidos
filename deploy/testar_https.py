"""Private HTTPS validation against fictional fixtures; never run against the public production DB."""
from pathlib import Path
import json,ssl,urllib.request,urllib.error,time
from playwright.sync_api import sync_playwright,expect
B=Path(__file__).resolve().parents[2];E=B/'evidencias';O='https://localhost:20443';out=[]
for attempt in range(50):
 try:
  try:r=urllib.request.urlopen(O+'/api/v1/contexto/',context=ssl._create_unverified_context(),timeout=2)
  except urllib.error.HTTPError as e:r=e
  if r.status==401:break
 except OSError:pass
 time.sleep(.2)
else:raise RuntimeError('Backend HTTPS não ficou pronto')
with sync_playwright() as w:
 b=w.chromium.launch(args=['--ignore-certificate-errors']);c=b.new_context(ignore_https_errors=True,locale='pt-BR');p=c.new_page();c.set_default_timeout(30000);c.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort());errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
 p.goto(O+'/app/');p.get_by_label('Usuário',exact=True).wait_for();assert 'dados fictícios' not in p.locator('body').inner_text();p.screenshot(path=str(E/'login-candidato-producao.png'))
 def login(user):
  p.goto(O+'/app/');p.wait_for_function("document.querySelector('.account')||document.querySelector('[name=username]')")
  if p.locator('.account').count():p.get_by_role('button',name='Sair',exact=True).click();p.get_by_label('Usuário',exact=True).wait_for()
  p.get_by_label('Usuário',exact=True).fill(user);p.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_role('button',name='Entrar',exact=True).click();p.locator('.priority-card').wait_for()
 login('gestor_demo');cookies=c.cookies();assert next(x for x in cookies if x['name']=='sessionid')['secure'];assert next(x for x in cookies if x['name']=='sessionid')['httpOnly'];assert next(x for x in cookies if x['name']=='csrftoken')['secure'];out.append({'cenario':'sessao_csrf_https','httpOnly_sessao':True,'cookies_secure':True})
 for path,api in [('pedidos/equipe/','pedidos/equipe/'),('fornecimentos/lista/','fornecimentos/lista/'),('recibos/','recibos/'),('fiscal/notas/','fiscal/notas/'),('financeiro/','financeiro/'),('cooperados/cooperados/','cooperados/cooperados/'),('cooperados/capital/','cooperados/capital/'),('assembleias/assembleias/','assembleias/assembleias/'),('atendimento/atendimento/','atendimento/atendimento/'),('caderno/caderno/','caderno/caderno/'),('trator/trator/','trator/trator/'),('gestao/','gestao/'),('auditoria/','auditoria/'),('administracao/','administracao/')]:
  with p.expect_response(lambda r:r.url.startswith(O+'/api/v1/'+api)) as response:p.goto(O+'/app/'+path)
  assert response.value.status==200,(path,response.value.status);p.wait_for_function("document.querySelector('main h1')&&!document.querySelector('main h1').textContent.includes('Consultando')");assert not p.locator('main [role=alert]').count(),(path,p.locator('main').inner_text()[:500]);out.append({'rota':'/app/'+path,'http_api':200,'shell':p.locator('[data-interface=layout-aprovado-v1]').count()==1})
 p.goto(O+'/app/cadastros/');p.get_by_role('heading',name='Cadastros gerais',exact=True).wait_for();p.goto(O+'/app/conta/');p.get_by_role('heading',name='Minha conta',exact=True).wait_for()
 for user in ['escola_a_demo','produtor_a_f04','campo_a_demo','consulta_demo']:
  login(user);p.set_viewport_size({'width':390,'height':844});assert p.locator('.priority-card').is_visible();assert p.evaluate('document.documentElement.scrollWidth<=innerWidth+1');assert p.locator('.mobile-nav>a,.mobile-nav>button').count()<=4;out.append({'perfil_ficticio':user,'https_mobile':True})
 assert not errors,errors;regs=p.evaluate('navigator.serviceWorker.getRegistrations().then(r=>r.map(x=>({scope:x.scope,script:x.active?.scriptURL})))');assert len(regs)==1 and regs[0]['scope']==O+'/'
 (E/'ensaio-https.json').write_text(json.dumps({'cenarios':out,'worker':regs,'erros_pagina':errors,'ambiente':'HTTPS local com dados e certificado fictícios; nenhuma conta criada em produção','navegador':b.version},ensure_ascii=False,indent=2));b.close();print('HTTPS, sessão, CSRF, módulos, perfis e worker único passaram.')
