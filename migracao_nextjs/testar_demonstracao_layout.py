"""Five requested user journeys, plus canonical links and the own-device pending inspection."""
import json,re,sqlite3,hashlib
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from navegador_campo import aguardar_fila
B=Path(__file__).resolve().parents[2];R=B/'runtime';E=B/'evidencias';O='http://127.0.0.1:19900';F=json.loads((R/'fixture-layout.json').read_text());L3=json.loads((E/'jornada-lote03.json').read_text());L4=json.loads((R/'ensaio-lote04.json').read_text());J=R/'ensaio-demonstracao-layout.json';S=json.loads(J.read_text()) if J.exists() else {'etapas':[]}
def save():J.write_text(json.dumps(S,ensure_ascii=False,indent=2));(E/'demonstracao-layout.json').write_text(json.dumps(S,ensure_ascii=False,indent=2))
def etapa(n,fn):
 if n not in S['etapas']:fn();S['etapas'].append(n);save();print('PASSOU '+n,flush=True)
def sql(q,args=()):
 with sqlite3.connect('file:'+str(R/'temp/staging.sqlite3')+'?mode=ro',uri=True) as d:return d.execute(q,args).fetchall()
with sync_playwright() as w:
 c=w.chromium.launch_persistent_context(str(R/'perfil-demonstracao-layout'),headless=True,locale='pt-BR',timezone_id='America/Sao_Paulo',viewport={'width':1440,'height':1000},geolocation={'latitude':-29.9,'longitude':-50.9,'accuracy':7},permissions=['geolocation']);p=c.new_page();c.set_default_timeout(30000);errors=[];p.on('pageerror',lambda e:errors.append(str(e)));p.on('dialog',lambda d:d.accept());c.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort())
 c.add_init_script("""(()=>{const f=fetch;window.fetch=async(input,init)=>{const r=await f(input,init);if(init?.method==='POST'&&String(input).includes('/api/v1/'))sessionStorage.setItem('layout-resposta',JSON.stringify({http:r.status,json:await r.clone().json()}));return r;};})()""")
 def login(user):
  c.set_offline(False);p.goto(O+'/app/');p.wait_for_function("document.querySelector('.account')||document.querySelector('[name=username]')")
  if p.locator('.account').count():p.get_by_role('button',name='Sair',exact=True).click();p.get_by_label('Usuário',exact=True).wait_for()
  p.get_by_label('Usuário',exact=True).fill(user);p.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_role('button',name='Entrar',exact=True).click();p.locator('.account').wait_for();p.locator('.priority-card').wait_for();p.wait_for_function('window.CoopemaFila!==undefined');p.evaluate('CoopemaFila.enviarTudo()')
 def pronto():
  p.wait_for_function("document.querySelector('main .task-section')||document.querySelector('main .task-operation')||document.querySelector('main .metric-source')||document.querySelector('.captura')||document.querySelector('main [role=alert]')");assert not p.locator('main [role=alert]').count(),p.locator('main').inner_text()[:800];assert p.locator('[data-interface=layout-aprovado-v1]').count()
 def escola():
  login('escola_a_demo');p.goto(O+f'/app/pedidos/pedidos/{L3["pedido_escola_a_novo"]}/');pronto();a=p.get_by_role('link',name='Comprovante do pedido (PDF)',exact=True);r=c.request.get(O+a.get_attribute('href'));assert r.status==200 and r.body().startswith(b'%PDF');S['comprovante_pedido_sha256']=hashlib.sha256(r.body()).hexdigest();p.screenshot(path=str(E/'jornada-escola-pedido-comprovante.png'),full_page=True)
  assert c.request.get(O+f'/api/v1/pedidos/pedidos/{L3["pedido_escola_b_cancelado_equipe"]}/').status==404
 etapa('escola_abre_pedido_comprovante_af_contrato_escopo_proprio',escola)
 def cooperado():
  login('produtor_a_f04');expect(p.locator('.priority-card h2')).to_have_text('Uma atribuição espera sua resposta');a=p.locator('.priority-card a');assert '/detalhe/'+str(F['atribuicao'])+'/' in a.get_attribute('href');a.click();pronto();assert '/detalhe/'+str(F['atribuicao'])+'/' in p.url
  p.get_by_role('link',name='Minhas notas',exact=True).click();pronto();p.locator(f'a[href*="/notas/{L4["nota_a"]}/"]').first.click();pronto();r=c.request.get(O+f'/api/v1/fornecimentos/notas/{L4["nota_a"]}/');file=r.json()['arquivos'][0]['url'];r=c.request.get(O+file);assert r.status==200;assert hashlib.sha256(r.body()).hexdigest()==L4['nota_a_sha256'];p.screenshot(path=str(E/'jornada-cooperado-nota-propria.png'),full_page=True)
 etapa('cooperado_localiza_atribuicao_e_nota_arquivo_mesmos_bytes',cooperado)
 def administrativo():
  login('equipe_demo');q=f'?situacao=entregue&entrega={F["data"]}&programa={F["programa"]}';p.goto(O+'/app/fornecimentos/lista/'+q);pronto();p.locator(f'a[href*="/detalhe/{F["entrega"]}/"]').first.click();pronto();assert all(v in p.url for v in ['situacao=entregue','entrega='+F['data'],'programa='+str(F['programa'])])
  if sql('select status from fornecimentos_fornecimento where id=?',(F['entrega'],))[0][0]!='conferido':
   d=p.locator('details.task-operation').filter(has=p.locator('summary').filter(has_text=re.compile('^Conferir entrega$')));d.locator('summary').click();d.get_by_label('Quantidade aceita',exact=True).fill('1');p.evaluate("sessionStorage.removeItem('layout-resposta')");d.get_by_role('button',name='Registrar ação',exact=True).click();p.get_by_role('dialog').get_by_role('button',name='Confirmar ação',exact=True).click();p.wait_for_function("sessionStorage.getItem('layout-resposta')!==null");assert p.evaluate("JSON.parse(sessionStorage.getItem('layout-resposta')).http")==200;p.get_by_role('status').filter(has_text='Ação registrada.').wait_for()
  p.get_by_role('link',name='Voltar ao resultado',exact=True).click();pronto();assert p.url.endswith(q);assert not p.locator(f'a[href*="/detalhe/{F["entrega"]}/"]').count();assert sql('select status from fornecimentos_fornecimento where id=?',(F['entrega'],))[0][0]=='conferido';S['conferencia_autor']=sql('select u.username from fornecimentos_historicalfornecimento h join auth_user u on u.id=h.history_user_id where h.id=? and h.status=? order by history_id desc limit 1',(F['entrega'],'conferido'))[0][0];assert S['conferencia_autor']=='equipe_demo';S['filtro_retorno']=q;p.screenshot(path=str(E/'jornada-administrativo-contexto-preservado.png'),full_page=True)
 etapa('administrativo_resolve_conferencia_e_volta_ao_resultado_filtrado',administrativo)
 def operador():
  login('campo_a_demo');p.goto(O+'/app/fila/');p.get_by_role('heading',name='Fila deste aparelho',exact=True).wait_for();p.goto(O+'/app/trator/trator/vistoria/');pronto();form=p.locator(f'.vistoria-form[data-equipamento="{F["equipamento_vistoria"]}"]');form.wait_for(state='visible');p.wait_for_function(f'document.querySelector(\'.vistoria-form[data-equipamento="{F["equipamento_vistoria"]}"] [name=latitude]\').value!==""');c.set_offline(True)
  for field in form.locator('input[data-foto]').all():field.set_input_files(str(R/'fontes-lote07/foto-FICTICIA.jpg'))
  p.wait_for_function(f'Array.from(document.querySelectorAll(\'.vistoria-form[data-equipamento="{F["equipamento_vistoria"]}"] .foto-texto\')).every(e=>e.textContent.includes("guardada"))');form.get_by_role('button',name='Registrar vistoria',exact=True).click();aguardar_fila(p,1);c.set_offline(False);p.goto(O+'/app/');expect(p.locator('.priority-card h2')).to_have_text('Vistoria aguardando envio');p.set_viewport_size({'width':390,'height':844});p.screenshot(path=str(E/'jornada-operador-vistoria-pendente-mobile.png'),full_page=False);p.locator('.priority-card').get_by_role('link',name='Conferir minha fila',exact=True).click();p.get_by_role('heading',name='Fila deste aparelho',exact=True).wait_for();expect(p.get_by_role('heading',name='Aguardando envio',exact=True)).to_be_visible();S['fila_demo']=p.evaluate('CoopemaFila.itens().then(x=>x.map(i=>({chave:i.chave,rotulo:i.rotulo,erro:i.erro||null})))');assert len(S['fila_demo'])==1;p.screenshot(path=str(E/'jornada-operador-fila-mobile.png'),full_page=False);assert not sql('select id from trator_vistoria where equipamento_id=?',(F['equipamento_vistoria'],))
  login('campo_b_demo');assert p.evaluate('CoopemaFila.itens()')==[];assert not p.locator('.priority-card h2').filter(has_text='Vistoria aguardando envio').count();login('campo_a_demo');assert len(p.evaluate('CoopemaFila.itens()'))==1;S['fila_pendente_demo_titular_preservada']=True
 etapa('operador_encontra_vistoria_pendente_sem_inventar_sincronizacao',operador)
 def conselho():
  login('consulta_demo');hid=sql('select history_id from fornecimentos_historicalfornecimento where id=? order by history_id desc limit 1',(F['entrega'],))[0][0];p.goto(O+f'/app/auditoria/fornecimentos/fornecimento/{hid}/');pronto();p.get_by_role('link',name='Abrir origem com permissão',exact=True).click();pronto();assert '/detalhe/'+str(F['entrega'])+'/' in p.url;assert not p.locator('details.task-operation').count();token=c.request.get(O+'/api/v1/contexto/').json()['csrf'];r=c.request.post(O+f'/api/v1/fornecimentos/detalhe/{F["entrega"]}/',form={'acao':'conferir','quantidade':'999'},headers={'X-CSRFToken':token});assert r.status==403;S['cf_post_forjado_http']=r.status;p.set_viewport_size({'width':1440,'height':1000});p.screenshot(path=str(E/'jornada-conselho-origem-somente-consulta.png'),full_page=True)
 etapa('conselho_fiscal_abre_origem_sem_acao_e_post_forjado_403',conselho)
 def aliases():
  login('gestor_demo');rows=[]
  for path,esperado in [('/','/app/'),('/admin-painel/','/app/pedidos/equipe/'),('/fornecimentos/?situacao=entregue','/app/fornecimentos/lista/'),('/gestao/','/app/gestao/'),('/admin-auditoria/?modelo=recibos.rede','/app/auditoria/')]:
   p.goto(O+path);p.wait_for_url(re.compile(re.escape(O+esperado)));p.locator('[data-interface=layout-aprovado-v1]').wait_for();assert p.locator('.account').count();rows.append({'antiga':path,'canonica':p.url.removeprefix(O)})
  S['links_diretos']=rows
 etapa('links_diretos_canonicos_mantem_filtros_sessao_shell',aliases)
 assert not errors,errors;S['erros_pagina']=errors;S['navegador']=c.browser.version;S['gps_camera']='Simulados em Chromium. Aceite físico distinto.';save();c.close()
