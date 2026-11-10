"""All approved first screens, 320/360/390 mobile, keyboard, focus, zoom and automatic contrast checks."""
from pathlib import Path
import json,re
from playwright.sync_api import sync_playwright,expect
B=Path(__file__).resolve().parents[2];R=B/'runtime';E=B/'evidencias';O='http://127.0.0.1:19900';out=[]
contas=[('escola','escola_a_demo'),('cooperado','produtor_a_f04'),('administrativo','equipe_demo'),('tecnico','tecnico_f06'),('operador','campo_a_demo'),('tesouraria','tesouraria_demo'),('contador','contador_f08'),('secretaria','secretaria_f06'),('gestao','direcao_demo'),('conselho-fiscal','consulta_demo'),('administrador','gestor_demo'),('administrador-sem-permissao-modelo','administrador_f08')]
with sync_playwright() as w:
 b=w.chromium.launch();c=b.new_context(locale='pt-BR',timezone_id='America/Sao_Paulo');p=c.new_page();c.set_default_timeout(30000);erros=[];p.on('pageerror',lambda e:erros.append(str(e)));c.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort())
 def login(user):
  p.goto(O+'/app/');p.wait_for_function("document.querySelector('.account')||document.querySelector('[name=username]')")
  if p.locator('.account').count():p.get_by_role('button',name='Sair',exact=True).click();p.get_by_label('Usuário',exact=True).wait_for()
  p.get_by_label('Usuário',exact=True).fill(user);p.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_role('button',name='Entrar',exact=True).click();p.locator('.account').wait_for();p.locator('.priority-card').wait_for();assert not p.locator('main [role=alert]').count(),p.locator('main').inner_text()[:800]
 def axe():
  p.add_script_tag(path=str(B/'backend/frontend/node_modules/axe-core/axe.min.js'));return p.evaluate("axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21aa']}}).then(x=>x.violations.map(v=>({id:v.id,impacto:v.impact,nos:v.nodes.map(n=>n.target)})))")
 for perfil,user in contas:
  p.set_viewport_size({'width':1440,'height':1000});login(user);v=axe();assert not v,(perfil,v);p.screenshot(path=str(E/f'layout-{perfil}-desktop.png'),full_page=True);desktop={'largura':1440,'axe':v,'prioridade':p.locator('.priority-card h2').inner_text(),'menu':p.locator('#navegacao').inner_text()};mobil=[]
  for width in [320,360,390]:
   p.set_viewport_size({'width':width,'height':844});assert p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),(perfil,width,p.evaluate('[document.documentElement.scrollWidth,innerWidth]'))
   nav=p.locator('.mobile-nav');expect(nav).to_be_visible();assert nav.locator(':scope>a,:scope>button').count()<=4
   controls=nav.locator(':scope>a,:scope>button').evaluate_all('(es)=>es.map(e=>({texto:e.textContent,w:e.getBoundingClientRect().width,h:e.getBoundingClientRect().height}))');assert all(x['h']>=44 and x['w']>=44 for x in controls),(perfil,width,controls)
   if width==390:v=axe();assert not v,(perfil,width,v);p.screenshot(path=str(E/f'layout-{perfil}-mobile.png'),full_page=False)
   mobil.append({'largura':width,'sem_transbordamento':True,'atalhos':controls})
  opener=p.locator('.menu-button');opener.click();d=p.get_by_role('dialog',name='Menu principal');expect(d).to_be_visible();expect(d.get_by_role('button',name='Fechar menu',exact=False)).to_be_focused();p.keyboard.press('Shift+Tab');assert p.evaluate('document.activeElement.closest("#menu-principal")!==null');p.keyboard.press('Escape');expect(d).not_to_be_visible();expect(opener).to_be_focused()
  # 200% page-zoom equivalent (two physical pixels per CSS pixel) and narrow reflow retain visible controls and the priority action.
  p.set_viewport_size({'width':640,'height':450});cdp=c.new_cdp_session(p);cdp.send('Emulation.setDeviceMetricsOverride',{'width':640,'height':450,'deviceScaleFactor':2,'mobile':False});assert p.locator('.priority-card .primary').is_visible();assert p.evaluate('document.documentElement.scrollWidth<=innerWidth+1');cdp.send('Emulation.clearDeviceMetricsOverride');cdp.detach()
  out.append({'perfil':perfil,'conta':user,'desktop':desktop,'mobile':mobil,'teclado_menu_escape_foco':True,'zoom_200_simulado_1280_fisicos_640_css':True});(E/'layout-perfis.json').write_text(json.dumps({'perfis':out,'erros_pagina':erros,'navegador':b.version,'fisico_leitor_tela':'Aceites distintos, pendentes.'},ensure_ascii=False,indent=2));print('PASSOU '+perfil,flush=True)
 assert not erros,erros;b.close()
