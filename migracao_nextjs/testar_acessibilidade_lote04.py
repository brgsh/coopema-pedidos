"""14+ contexts, native forms by keyboard, mobile and account switch/back."""
from pathlib import Path
import json
from playwright.sync_api import sync_playwright,expect
B=Path(__file__).resolve().parents[2];R=B/'runtime';O='http://127.0.0.1:19900';F=json.loads((R/'fixture-lote04.json').read_text());S=json.loads((R/'ensaio-lote04.json').read_text());Q='?entrega='+F['data']+'&programa='+str(F['programa'])
with sync_playwright() as pw:
 b=pw.chromium.launch();c=b.new_context(locale='pt-BR',timezone_id='America/Sao_Paulo',viewport={'width':1440,'height':1000});p=c.new_page();errors=[];p.on('pageerror',lambda e:errors.append(str(e)));out=[]
 def login(user):
  p.goto(O+'/app/');p.wait_for_function("document.querySelector('.account')||document.querySelector('[name=username]')")
  if p.locator('.account').count():p.get_by_role('button',name='Sair',exact=True).click();p.get_by_label('Usuário',exact=True).wait_for()
  p.get_by_label('Usuário',exact=True).fill(user);p.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_role('button',name='Entrar',exact=True).click();expect(p.locator('.account')).to_be_visible()
 def abrir(path):
  p.goto(O+'/app/fornecimentos/'+path);p.wait_for_function("document.querySelector('main .task-section')||document.querySelector('main .alert[role=alert]')")
 def validar(path):
  abrir(path);assert not p.locator('main .alert[role=alert]').count(),(path,p.locator('main').inner_text()[:600]);d=p.locator('details.task-operation').first
  if d.count():
   s=d.locator('summary').first;s.focus();p.keyboard.press('Enter');expect(d).to_have_attribute('open','');p.keyboard.press('Tab');assert p.evaluate('document.activeElement.matches("input,select,textarea,button")')
  p.add_script_tag(path=str(B/'backend/frontend/node_modules/axe-core/axe.min.js'));a=p.evaluate("axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21aa']}})")
  assert not a['violations'],(path,[(v['id'],[n['target'] for n in v['nodes']]) for v in a['violations']])
  for width in (360,390,768,1440):p.set_viewport_size({'width':width,'height':900});assert p.evaluate('document.documentElement.scrollWidth<=innerWidth'),(path,width)
  out.append({'path':path,'axe':0,'larguras':[360,390,768,1440],'teclado':True})
 login('produtor_a_f04')
 for path in ('portal/','meus/','detalhe/'+str(S['a'])+'/','minhas-notas/','notas/'+str(S['nota_a'])+'/','meu-extrato/'):validar(path)
 abrir('meu-extrato/');p.set_viewport_size({'width':390,'height':844});p.screenshot(path=str(B/'evidencias/cooperado-extrato-celular.png'),full_page=True)
 abrir('notas/'+str(S['nota_a'])+'/');login('produtor_b_f04');p.go_back();expect(p.locator('.account strong')).to_have_text('Produtor B FICTICIO');assert 'NF-A-F04-FICTICIA' not in p.locator('body').inner_text()
 cache=p.evaluate("async()=>{let out='';for(const n of await caches.keys())for(const r of await (await caches.open(n)).matchAll())if((r.headers.get('content-type')||'').includes('text'))out+=await r.text();return out;}");assert 'NF-A-F04-FICTICIA' not in cache
 login('gestor_demo');p.set_viewport_size({'width':1440,'height':1000})
 paths=['distribuir/'+Q,'lista/'+Q,'detalhe/'+str(S['a'])+'/','notas/?situacao=','notas/'+str(S['nota_a'])+'/','extrato/'+str(F['cooperados']['a']['cooperado'])+'/','cadastros/compradores/','cadastros/empenhos/'+str(F['empenho'])+'/','cadastros/tabelas/'+str(F['tabela'])+'/','cadastros/grupos/','cadastros/programas/','cadastros/limites/','cooperados/','compromissos/'+str(F['cooperados']['a']['cooperado'])+'/','cotas/']
 for path in paths:validar(path)
 abrir('distribuir/'+Q);p.screenshot(path=str(B/'evidencias/equipe-demanda-desktop.png'),full_page=True)
 p.get_by_role('navigation',name='Tarefas de Fornecimentos').get_by_role('link',name='Respostas e entregas',exact=True).click();expect(p.get_by_label('Data da entrega',exact=True)).to_have_value(F['data']);p.go_back();expect(p.get_by_label('Programa',exact=True).first).to_have_value(str(F['programa']))
 assert not errors,errors
 (B/'evidencias/acessibilidade-lote04.json').write_text(json.dumps({'navegador':b.version,'paginas':out,'troca_conta_volta_sem_conteudo_A':True,'navegacao_volta_preserva_programa_data':True,'erros_pagina':errors,'limite':'axe e teclado automatizados; leitura humana e aparelhos físicos pendentes'},ensure_ascii=False,indent=2));b.close()
