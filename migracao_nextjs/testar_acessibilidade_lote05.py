"""Final composition, role-aware tasks, keyboard/mobile/axe and account switch."""
from pathlib import Path
import json,re
from playwright.sync_api import sync_playwright,expect
B=Path(__file__).resolve().parents[2];R=B/'runtime';O='http://127.0.0.1:19600';F=json.loads((R/'fixture-lote05.json').read_text());S=json.loads((R/'ensaio-lote05.json').read_text())
with sync_playwright() as pw:
 b=pw.chromium.launch();c=b.new_context(locale='pt-BR',timezone_id='America/Sao_Paulo',viewport={'width':1440,'height':1000});p=c.new_page();errors=[];p.on('pageerror',lambda e:errors.append(str(e)));out=[]
 def login(user):
  p.goto(O+'/app/');p.wait_for_function("document.querySelector('.account')||document.querySelector('[name=username]')")
  if p.locator('.account').count():p.get_by_role('button',name='Sair',exact=True).click();p.get_by_label('Usuário',exact=True).wait_for()
  p.get_by_label('Usuário',exact=True).fill(user);p.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_role('button',name='Entrar',exact=True).click();expect(p.locator('.account')).to_be_visible()
 def abrir(path):
  p.goto(O+'/app/'+path);p.wait_for_function("document.querySelector('main .task-section')||document.querySelector('main [role=alert]')");assert not p.locator('main [role=alert]').count(),(path,p.locator('main').inner_text()[:600])
 def validar(path):
  abrir(path);details=p.locator('details.task-operation').first
  if details.count():
   details.locator('summary').focus();p.keyboard.press('Enter');expect(details).to_have_attribute('open','');p.keyboard.press('Tab');assert p.evaluate('document.activeElement.matches("input,select,textarea,button")')
  p.add_script_tag(path=str(B/'backend/frontend/node_modules/axe-core/axe.min.js'));a=p.evaluate("axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21aa']}})");assert not a['violations'],(path,[(v['id'],[n['target'] for n in v['nodes']]) for v in a['violations']])
  for w in (360,390,768,1440):p.set_viewport_size({'width':w,'height':900});assert p.evaluate('document.documentElement.scrollWidth<=innerWidth'),(path,w)
  out.append({'conta':p.locator('.account strong').inner_text(),'caminho':path,'axe_violacoes':0,'larguras':[360,390,768,1440],'teclado':True})
 login('gestor_demo')
 fiscal=['notas/','notas/nova/?tipo=0','notas/nova/?tipo=1',f'notas/{S["nota"]}/','notas/configuracao/','notas/regras/',f'notas/regras/{F["regra"]}/','notas/regras/nova/','notas/produtos/','notas/destinatarios/',f'notas/destinatarios/{F["destinatario"]}/consulta/','notas/programas/','notas/empenho/','notas/inutilizacoes/']
 for path in fiscal:validar('fiscal/'+path)
 financeiro=['','lancamentos/?situacao=todos','lancamentos/novo/',f'consulta/{F["movimento"]}/','contas/','contas/nova/','categorias/nova/','extrato/?ver=todas','resultado/?ano=2026','fluxo/?ano=2026','orcamento/?ano=2026',f'orcamento/?ano=2026&categoria={F["categoria_despesa"]}','projecao/','viabilidade/',f'viabilidade/{F["projeto"]}/','sobras/?ano=2026','exportar/?inicio=2026-01-01&fim=2026-12-31']
 for path in financeiro:validar('financeiro/'+path)
 abrir('fiscal/'+f'notas/{S["nota"]}/');p.set_viewport_size({'width':1440,'height':1000});p.screenshot(path=str(B/'evidencias/fiscal-nota-desktop.png'),full_page=True)
 abrir('financeiro/'+f'consulta/{F["movimento"]}/');p.set_viewport_size({'width':390,'height':844});p.screenshot(path=str(B/'evidencias/financeiro-movimento-celular.png'),full_page=True)
 abrir('financeiro/resultado/?ano=2026&mes=11&base=caixa');p.get_by_label('Mês (vazio: ano)',exact=True).fill('10');p.get_by_role('button',name='Consultar contexto',exact=True).click();expect(p.get_by_label('Mês (vazio: ano)',exact=True)).to_have_value('10');p.go_back();expect(p.get_by_label('Mês (vazio: ano)',exact=True)).to_have_value('11');expect(p.get_by_label('Base',exact=True)).to_have_value('caixa')
 login('consulta_demo');validar('financeiro/extrato/?ver=todas');validar('fiscal/'+f'notas/{S["nota"]}/');assert not p.locator('details.task-operation').count()
 login('contador_f05');validar('fiscal/notas/configuracao/');validar('financeiro/contas/')
 login('produtor_b_f04');p.go_back();expect(p.locator('.account strong')).to_have_text('Produtor B FICTICIO');assert 'DESTINATARIO F05 FICTICIO' not in p.locator('main').inner_text()
 assert not errors,errors
 (B/'evidencias/acessibilidade-lote05.json').write_text(json.dumps({'navegador':b.version,'contextos':out,'voltar_preserva_filtros':True,'troca_conta_sem_contexto_privilegiado':True,'erros_pagina':errors,'limite':'axe/teclado automáticos; impressão e aparelho/leitor de tela físico separados'},ensure_ascii=False,indent=2));b.close()
