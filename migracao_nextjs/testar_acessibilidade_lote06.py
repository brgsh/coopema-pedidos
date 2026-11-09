"""WCAG automated checks, mobile/keyboard, focus, filters/back and same-origin session switch."""
from pathlib import Path
import json,re
from playwright.sync_api import sync_playwright,expect
B=Path(__file__).resolve().parents[2];R=B/'runtime';O='http://127.0.0.1:19600';F=json.loads((R/'fixture-lote06.json').read_text());S=json.loads((R/'ensaio-lote06.json').read_text())
with sync_playwright() as pw:
 b=pw.chromium.launch();c=b.new_context(locale='pt-BR',timezone_id='America/Sao_Paulo',viewport={'width':1440,'height':1000});c.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort());p=c.new_page();errors=[];p.on('pageerror',lambda e:errors.append(str(e)));out=[]
 def login(user):
  p.goto(O+'/app/');p.wait_for_function("document.querySelector('.account')||document.querySelector('[name=username]')")
  if p.locator('.account').count():p.get_by_role('button',name='Sair',exact=True).click();p.get_by_label('Usuário',exact=True).wait_for()
  p.get_by_label('Usuário',exact=True).fill(user);p.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_role('button',name='Entrar',exact=True).click();expect(p.locator('.account')).to_be_visible()
 def abrir(path):
  p.goto(O+'/app/'+path);p.wait_for_function("document.querySelector('main .task-section')||document.querySelector('main .task-operation')||document.querySelector('main [role=alert]')");assert not p.locator('main [role=alert]').count(),(path,p.locator('main').inner_text()[:700])
 def validar(path):
  abrir(path);det=p.locator('details.task-operation').first
  if det.count():
   det.locator('summary').focus();p.keyboard.press('Enter');expect(det).to_have_attribute('open','');p.keyboard.press('Tab');assert p.evaluate('document.activeElement.matches("input,select,textarea,button")')
  p.add_script_tag(path=str(B/'backend/frontend/node_modules/axe-core/axe.min.js'));a=p.evaluate("axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21aa']}})");assert not a['violations'],(path,[(v['id'],[n['target'] for n in v['nodes']]) for v in a['violations']])
  for w in (360,390,768,1440):p.set_viewport_size({'width':w,'height':900});assert p.evaluate('document.documentElement.scrollWidth<=innerWidth'),(path,w)
  out.append({'conta':p.locator('.account strong').inner_text(),'caminho':path,'axe_violacoes':0,'larguras':[360,390,768,1440],'teclado':True})
 login('secretaria_f06')
 paths=['cooperados/cooperados/','cooperados/cooperados/novo/',f'cooperados/cooperados/{F["cooperado_a"]}/',f'cooperados/cooperados/{S["novo_cooperado"]}/','cooperados/unidades/',f'cooperados/unidades/{S["unidade"]}/',f'cooperados/propriedades/{S["propriedade"]}/','cooperados/setores/',f'cooperados/setores/{F["setor"]}/','cooperados/setores/novo/','cooperados/admissoes/','cooperados/admissoes/nova/','cooperados/desligamentos/','cooperados/desligamentos/novo/','cooperados/capital/',f'cooperados/capital/{F["capital"]["parcela"]}/',f'cooperados/capital/{F["capital"]["restituicao"]}/','cooperados/capital/livro-de-matricula/','cooperados/cooperados/importar/','assembleias/assembleias/','assembleias/assembleias/novo/',f'assembleias/assembleias/{S["encontro"]}/','assembleias/assembleias/livros/','assembleias/assembleias/livros/novo/','assembleias/assembleias/modelos/','assembleias/assembleias/cooperativa/','atendimento/atendimento/','atendimento/atendimento/nova/',f'atendimento/atendimento/{S["chamado_a"]}/','atendimento/atendimento/avisos/','atendimento/atendimento/avisos/novo/',f'atendimento/atendimento/avisos/{S["aviso_novo"]}/']
 for path in paths:validar(path)
 abrir('cooperados/cooperados/?situacao=ativo&q=F06');p.get_by_label('Nome, matrícula, CPF ou CAF',exact=True).fill('SEM-REGISTROS-F06');p.get_by_role('button',name='Consultar contexto',exact=True).click();expect(p.get_by_label('Nome, matrícula, CPF ou CAF',exact=True)).to_have_value('SEM-REGISTROS-F06');expect(p.get_by_text('Sem registros neste contexto.',exact=True)).to_be_visible();p.go_back();expect(p.get_by_label('Nome, matrícula, CPF ou CAF',exact=True)).to_have_value('F06');expect(p.get_by_label('Situação',exact=True)).to_have_value('ativo')
 abrir('cooperados/'+f'capital/{F["capital"]["restituicao"]}/');p.set_viewport_size({'width':390,'height':844});p.screenshot(path=str(B/'evidencias/capital-celular.png'),full_page=True)
 abrir('assembleias/'+f'assembleias/{S["encontro"]}/');p.set_viewport_size({'width':1440,'height':1000});p.screenshot(path=str(B/'evidencias/assembleia-desktop.png'),full_page=True)
 login('consulta_demo')
 for path in ['cooperados/cooperados/','cooperados/capital/','assembleias/assembleias/',f'atendimento/atendimento/{S["chamado_a"]}/']:validar(path);assert not p.locator('details.task-operation').count()
 login('produtor_a_f04')
 for path in ['cooperados/meu-cadastro/','atendimento/minhas-solicitacoes/',f'atendimento/minhas-solicitacoes/{S["chamado_a"]}/','atendimento/avisos/']:validar(path)
 # Same tab, same origin: back after changing user must recheck ownership.
 login('produtor_b_f04');p.go_back();p.wait_for_function("document.querySelector('.account')||document.querySelector('[name=username]')");expect(p.locator('.account strong')).to_have_text('Produtor B FICTICIO');assert 'AVISO BROWSER F06 GRUPO A' not in p.locator('main').inner_text()
 assert not errors,errors
 (B/'evidencias/acessibilidade-lote06.json').write_text(json.dumps({'navegador':b.version,'contextos':out,'vazio_filtro_voltar':True,'troca_conta_sem_contexto_alheio':True,'erros_pagina':errors,'limite':'Impressão física e leitor de tela/aparelho reais não ensaiados.'},ensure_ascii=False,indent=2));b.close()
