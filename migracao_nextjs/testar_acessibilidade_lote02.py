"""Live forms, keyboard, context and mobile widths; no business write."""
from pathlib import Path
import json
from playwright.sync_api import sync_playwright,expect
B=Path(__file__).resolve().parents[2];O='http://127.0.0.1:19500';R=B/'runtime'
F=json.loads((R/'fixture-lote02.json').read_text());S=json.loads((R/'ensaio-lote02.json').read_text());Q='?rede='+F['rede']+'&data='+F['data']
with sync_playwright() as pw:
 b=pw.chromium.launch();c=b.new_context(locale='pt-BR',timezone_id='America/Sao_Paulo');p=c.new_page();p.goto(O+'/app/')
 p.get_by_label('Usuário',exact=True).fill('gestor_demo');p.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_role('button',name='Entrar',exact=True).click();expect(p.locator('.account')).to_be_visible()
 paths=['importacoes/','importacoes/'+str(S['importacao'])+'/','smed/'+str(S['lote'])+'/','alteracoes/'+str(S['alteracao'])+'/','configuracao/','documentos/','controle-fiscal/','modelos/','trilha/','entregas/'+str(S['entrega'])+'/','documentos-emitidos/'+str(S['recibo'])+'/'];out=[]
 for path in paths:
  p.goto(O+'/app/recibos/'+path+Q);expect(p.locator('.context-filter')).to_be_visible()
  d=p.locator('details.task-operation').first
  if d.count():
   summary=d.locator('summary').first;summary.focus();p.keyboard.press('Enter');expect(d).to_have_attribute('open','')
   p.keyboard.press('Tab');assert p.evaluate('document.activeElement.matches("input,select,textarea,button")')
  p.add_script_tag(path=str(B/'backend/frontend/node_modules/axe-core/axe.min.js'))
  axe=p.evaluate("axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21aa']}})")
  assert not axe['violations'],(path,[(v['id'],[n['target'] for n in v['nodes']]) for v in axe['violations']])
  for width in (360,390,768,1440):
   p.set_viewport_size({'width':width,'height':900});assert p.evaluate('document.documentElement.scrollWidth<=innerWidth'),(path,width)
  out.append({'tarefa':path,'axe_violacoes':0,'larguras':[360,390,768,1440],'teclado_formulario':bool(d.count())})
 # Empty fiscal filter must show an empty set and keep context on navigation/back.
 p.goto(O+'/app/recibos/controle-fiscal/'+Q+'&busca_nf=999999999');expect(p.locator('.context-filter')).to_be_visible()
 expect(p.get_by_role('heading',name='Notas e alcance da comprovação')).to_be_visible()
 p.get_by_role('navigation',name='Tarefas de Recibos').get_by_role('link',name='Documentos da semana',exact=True).click();expect(p.locator('.context-filter')).to_be_visible()
 assert 'data='+F['data'] in p.url and 'rede='+F['rede'] in p.url
 p.go_back();expect(p.get_by_label('Buscar NF por número ou chave')).to_have_value('999999999')
 (B/'evidencias/acessibilidade-lote02.json').write_text(json.dumps({'navegador':b.version,'paginas':out,'filtro_vazio_e_volta_contexto':True,'escopo':'axe automatizado e teclado; leitor de tela humano pendente'},ensure_ascii=False,indent=2))
 p.screenshot(path=str(B/'evidencias/lote02-fiscal-desktop.png'),full_page=True)
 b.close()
