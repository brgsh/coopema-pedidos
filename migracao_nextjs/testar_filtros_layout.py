"""Visible source filters, old/new history pagination, and current-database route return."""
from pathlib import Path
import json,re
from playwright.sync_api import sync_playwright,expect
B=Path(__file__).resolve().parents[2];R=B/'runtime';E=B/'evidencias';O='http://127.0.0.1:19900';cfg=R/'rotas.json';F=json.loads((R/'fixture-historico-layout.json').read_text());out=[]
with sync_playwright() as w:
 b=w.chromium.launch();c=b.new_context(locale='pt-BR');p=c.new_page();c.set_default_timeout(30000);c.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort())
 p.goto(O+'/app/');p.get_by_label('Usuário',exact=True).fill('gestor_demo');p.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_role('button',name='Entrar',exact=True).click();p.locator('.priority-card').wait_for()
 def pronto():
  p.wait_for_function("document.querySelector('main .task-section')||document.querySelector('main [role=alert]')");assert not p.locator('main [role=alert]').count(),p.locator('main').inner_text()[:700]
 def axe():
  p.add_script_tag(path=str(B/'backend/frontend/node_modules/axe-core/axe.min.js'));v=p.evaluate("axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21aa']}}).then(x=>x.violations.map(v=>v.id))");assert not v,v
 p.goto(O+'/app/fornecimentos/lista/?inicio=2026-11-01&fim=2026-11-30&estados=confirmado,entregue');pronto();expect(p.get_by_label('Entrega a partir de',exact=True)).to_have_value('2026-11-01');assert p.get_by_label('Situações selecionadas',exact=True).evaluate('(e)=>[...e.selectedOptions].map(o=>o.value)')==['confirmado','entregue'];p.get_by_role('button',name='Consultar contexto',exact=True).click();pronto();assert 'inicio=2026-11-01' in p.url and p.url.count('estados=')==2;p.get_by_label('Situação',exact=True).select_option('todos');p.get_by_role('button',name='Consultar contexto',exact=True).click();pronto();assert 'situacao=todos' in p.url and 'estados=' not in p.url;axe();out.append('Fornecimentos: seleção múltipla, período e Todas preservados ao consultar')
 p.goto(O+'/app/trator/trator/servicos/?conferido_inicio=2026-11-01&conferido_fim=2026-11-30&situacao=extrato');pronto();expect(p.get_by_label('Conferido a partir de',exact=True)).to_have_value('2026-11-01');p.get_by_role('button',name='Consultar contexto',exact=True).click();pronto();assert all(x in p.url for x in ['conferido_inicio=2026-11-01','conferido_fim=2026-11-30','situacao=extrato']);axe();out.append('Trator: conferido_em e cobrança conservados ao consultar')
 p.goto(O+f'/app/administracao/recibos/rede/{F["rede"]}/historico/?pagina=2');pronto();expect(p.get_by_role('navigation',name='Páginas do servidor')).to_contain_text('Página 2 de 2');assert p.locator('main').get_by_text('ENSAIO DE PAGINACAO FICTICIO',exact=False).count();axe();out.append('Histórico: página 2 acessível com identificação e motivo')
 original=cfg.read_bytes()
 try:
  flags=json.loads(original);flags['administracao']='atual';cfg.write_text(json.dumps(flags));p.reload();p.locator('#content').wait_for();expect(p.locator('.paginator .this-page')).to_have_text('2');assert p.locator('#change-history tbody tr').count()==3;out.append('Retorno Admin: pagina=2 convertido para p=2 no histórico nativo')
 finally:cfg.write_bytes(original)
 for width in [320,360,390]:
  p.set_viewport_size({'width':width,'height':844});p.goto(O+'/app/fornecimentos/lista/?situacao=todos');pronto();assert p.evaluate('document.documentElement.scrollWidth<=innerWidth+1');axe()
 out.append('Filtros móveis: 320/360/390 sem transbordamento e axe sem violações');b.close()
(E/'filtros-historico-layout.json').write_text(json.dumps({'passos':out,'dados':'Todos fictícios; seed histórico em runtime/fixture-historico-layout.json','restauracao_db':False},ensure_ascii=False,indent=2));print('\n'.join(out))
