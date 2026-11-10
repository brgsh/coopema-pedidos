"""Automated WCAG contexts, keyboard and mobile layout. Physical and human acceptance is separate."""
from pathlib import Path
import json,re
from navegador_campo import aguardar_fila
from playwright.sync_api import sync_playwright,expect
B=Path(__file__).resolve().parents[2];R=B/'runtime';O='http://127.0.0.1:19900';F=json.loads((R/'fixture-lote07.json').read_text());S=json.loads((R/'ensaio-lote07.json').read_text());E=json.loads((R/'fixture-complemento-lote07.json').read_text());out=[]
with sync_playwright() as w:
 b=w.chromium.launch();c=b.new_context(locale='pt-BR',timezone_id='America/Sao_Paulo',viewport={'width':1440,'height':1000},geolocation={'latitude':-29.9,'longitude':-50.9,'accuracy':7},permissions=['geolocation']);p=c.new_page();c.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort());errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
 def login(u):
  p.goto(O+'/app/');p.wait_for_function("document.querySelector('[name=username]')||document.querySelector('.account')")
  if p.locator('.account').count():p.get_by_role('button',name='Sair',exact=True).click();p.get_by_label('Usuário',exact=True).wait_for()
  p.get_by_label('Usuário',exact=True).fill(u);p.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_role('button',name='Entrar',exact=True).click();p.locator('.account').wait_for()
 def validar(path,abrir_campo=None):
  p.goto(O+'/app/'+path);p.wait_for_function("document.querySelector('main .task-section')||document.querySelector('main .task-operation')||document.querySelector('.captura')||document.querySelector('main [role=alert]')");assert not p.locator('main [role=alert]').count(),p.locator('main').inner_text()[:600]
  for det in p.locator('details.task-operation').all():det.locator('summary').click()
  if abrir_campo:
   p.locator('[name=ciclo-escolhido]').first.check();p.locator('[data-abrir='+abrir_campo+']').click()
  p.add_script_tag(path=str(B/'backend/frontend/node_modules/axe-core/axe.min.js'));viol=p.evaluate("axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21aa']}}).then(x=>x.violations.map(v=>({id:v.id,impact:v.impact,descricao:v.description,nos:v.nodes.map(n=>n.target)})))");out.append({'rota':path,'acao_campo':abrir_campo,'violacoes':viol});assert not viol,(path,viol)
  if p.locator('details.task-operation').count():p.locator('details.task-operation summary').first.focus();p.keyboard.press('Tab');assert p.evaluate('document.activeElement.tagName') in ['INPUT','SELECT','TEXTAREA','BUTTON','A']
 login('gestor_demo')
 for path in ['caderno/caderno/','caderno/caderno/reunioes/','caderno/caderno/reunioes/nova/',f'caderno/caderno/reunioes/{S["reuniao"]}/',f'caderno/caderno/reunioes/{S["reuniao"]}/editar/','caderno/caderno/culturas/','caderno/caderno/culturas/nova/',f'caderno/caderno/culturas/{F["cultura"]}/','caderno/caderno/responsaveis/','caderno/caderno/responsaveis/novo/',f'caderno/caderno/responsaveis/{F["responsavel"]}/',f'caderno/caderno/ciclos/novo/?cooperado={F["jornada"]["a"]["cooperado"]}',f'caderno/caderno/ciclos/{S["ciclo"]}/','caderno/caderno/previsao/',f'caderno/caderno/cooperados/{F["jornada"]["a"]["cooperado"]}/',f'caderno/caderno/entregas/{E["fornecimentos"]["a"]}/lotes/','trator/trator/','trator/trator/servicos/','trator/trator/servicos/novo/',f'trator/trator/servicos/{F["jornada"]["a"]["servico"]}/',f'trator/trator/os/{F["jornada"]["a"]["ordem"]}/','trator/trator/equipamentos/','trator/trator/equipamentos/novo/',f'trator/trator/equipamentos/{S["equipamento"]}/',f'trator/trator/equipamentos/{S["equipamento"]}/editar/','trator/trator/precos/',f'trator/trator/precos/{F["tipo_servico"]}/','trator/trator/checklist/']:validar(path)
 login('campo_a_demo');validar('trator/trator/vistoria/');validar(f'trator/trator/servicos/{F["jornada"]["b"]["servico"]}/executar/')
 login('produtor_a_f04')
 for path in ['caderno/portal/caderno/',f'caderno/portal/caderno/ciclos/{S["ciclo"]}/',f'caderno/portal/pedidos/{E["fornecimentos"]["a"]}/lotes/','trator/portal/trator/',f'trator/portal/trator/{F["jornada"]["a"]["servico"]}/']:validar(path)
 validar('caderno/portal/caderno/campo/','ocorrencia');p.set_viewport_size({'width':390,'height':844});assert p.evaluate('document.documentElement.scrollWidth<=innerWidth+1');p.screenshot(path=str(B/'evidencias/caderno-celular-lote07.png'),full_page=True)
 login('consulta_demo');validar('caderno/caderno/');validar('trator/trator/');assert not p.locator('details.task-operation').count()
 assert not errors,errors;(B/'evidencias/acessibilidade-lote07.json').write_text(json.dumps({'contextos':out,'navegador':b.version,'teclado':True,'viewport_celular':'390x844','erros_pagina':errors,'fisico_leitor_tela_impressao':'pendentes'},ensure_ascii=False,indent=2));print('Contextos:',len(out));b.close()
