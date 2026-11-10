"""Actual pages/form keyboard, empty navigation, mobile and session cache."""
from pathlib import Path
import json
from playwright.sync_api import sync_playwright,expect
B=Path(__file__).resolve().parents[2];R=B/'runtime';O='http://127.0.0.1:19900';F=json.loads((R/'fixture-lote03.json').read_text());S=json.loads((R/'ensaio-lote03.json').read_text())
with sync_playwright() as pw:
 b=pw.chromium.launch();c=b.new_context(locale='pt-BR',timezone_id='America/Sao_Paulo',viewport={'width':1440,'height':1000});p=c.new_page();errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
 def login(user,pw='Ensaio-ficticio-2026!'):
  p.goto(O+'/app/');p.wait_for_function("document.querySelector('.account')||document.querySelector('[name=username]')")
  if p.locator('.account').count():p.get_by_role('button',name='Sair',exact=True).click();p.get_by_label('Usuário',exact=True).wait_for()
  p.get_by_label('Usuário',exact=True).fill(user);p.get_by_label('Senha',exact=True).fill(pw);p.get_by_role('button',name='Entrar',exact=True).click();expect(p.locator('.account')).to_be_visible()
 def abrir(path):
  p.goto(O+'/app/pedidos/'+path);p.wait_for_function("document.querySelector('.pedidos-form') || document.querySelector('.task-section') || document.querySelector('main h2')?.textContent.includes('Consultar acesso')")
 out=[]
 def validar(path):
  abrir(path);d=p.locator('details.task-operation').first
  if d.count():
   summary=d.locator('summary').first
   if d.get_attribute('open') is None:summary.focus();p.keyboard.press('Enter');expect(d).to_have_attribute('open','')
   summary.focus();p.keyboard.press('Tab');assert p.evaluate('document.activeElement.matches("input,select,textarea,button")')
  p.add_script_tag(path=str(B/'backend/frontend/node_modules/axe-core/axe.min.js'))
  axe=p.evaluate("axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21aa']}})")
  assert not axe['violations'],(path,[(v['id'],[n['target'] for n in v['nodes']]) for v in axe['violations']])
  for width in (360,390,768,1440):
   p.set_viewport_size({'width':width,'height':900});assert p.evaluate('document.documentElement.scrollWidth<=innerWidth'),(path,width)
  out.append({'tarefa':path,'axe_violacoes':0,'larguras':[360,390,768,1440],'teclado':True})
 login('escola_a_demo')
 for path in ('escola/','escola/historico/','pedidos/'+str(S['novo_a'])+'/'):validar(path)
 abrir('escola/');p.set_viewport_size({'width':390,'height':844});p.screenshot(path=str(B/'evidencias/escola-A-celular.png'),full_page=True)
 # Browser back revalidates the session and does not restore A's private markup under B.
 abrir('escola/historico/');login('escola_b_demo',S['senha_b']);p.go_back();p.wait_for_load_state();expect(p.locator('.account strong')).to_have_text('Escola B FICTÍCIA')
 assert 'Escola A FICTÍCIA' not in p.locator('body').inner_text()
 cache=p.evaluate("async()=>{let out='';for(const n of await caches.keys())for(const r of await (await caches.open(n)).matchAll())if((r.headers.get('content-type')||'').includes('text'))out+=await r.text();return out;}")
 assert 'Escola A FICTÍCIA' not in cache
 login('gestor_demo');p.set_viewport_size({'width':1440,'height':1000})
 for path in ('equipe/','equipe/?entrega=2027-01-04','equipe/clientes/'+str(F['escolas']['a']['cliente'])+'/','equipe/clientes/'+str(F['escolas']['a']['cliente'])+'/pedido/', 'cadastros/clientes/','cadastros/clientes/'+str(F['escolas']['a']['cliente'])+'/','cadastros/produtos/','cadastros/contratos/'+str(F['escolas']['a']['contrato'])+'/','cadastros/chamadas/'+str(F['chamada'])+'/','cadastros/equipe/','auditoria/'):
  validar(path)
 abrir('equipe/');p.screenshot(path=str(B/'evidencias/equipe-conferencia-desktop.png'),full_page=True)
 abrir('equipe/?entrega=2027-01-04');p.get_by_role('navigation',name='Tarefas de Pedidos').get_by_role('link',name='Escolas e unidades',exact=True).click();p.go_back();expect(p.get_by_label('Entrega',exact=True)).to_have_value('2027-01-04')
 assert not errors,errors
 (B/'evidencias/acessibilidade-lote03.json').write_text(json.dumps({'navegador':b.version,'paginas':out,'volta_preserva_filtro':True,'cache_e_volta_apos_troca_escola_sem_marca_privada_A':True,'erros_pagina':errors,'limite':'axe e teclado automatizados; leitor de tela e aparelho físico humanos pendentes'},ensure_ascii=False,indent=2));b.close()
