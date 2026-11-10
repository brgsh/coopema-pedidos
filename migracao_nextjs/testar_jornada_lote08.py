"""Browser workflows over the actual Next contract, with a resumable synthetic journal."""
import json,re,hashlib,sqlite3,time
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
B=Path(__file__).resolve().parents[2];R=B/'runtime';E=B/'evidencias';F=json.loads((R/'fixture-lote08.json').read_text());O='http://127.0.0.1:19900';J=R/'ensaio-lote08.json';S=json.loads(J.read_text()) if J.exists() else {'etapas':[]}
def save():J.write_text(json.dumps(S,ensure_ascii=False,indent=2));(E/'jornada-lote08.json').write_text(json.dumps(S,ensure_ascii=False,indent=2))
def etapa(n,fn):
 if n not in S['etapas']:fn();S['etapas'].append(n);save();print('PASSOU '+n,flush=True)
def sql(q,args=()):
 with sqlite3.connect('file:'+str(R/'temp/staging.sqlite3')+'?mode=ro',uri=True) as d:return d.execute(q,args).fetchall()
with sync_playwright() as w:
 b=w.chromium.launch();c=b.new_context(locale='pt-BR',timezone_id='America/Sao_Paulo',viewport={'width':1440,'height':1000});p=c.new_page();c.set_default_timeout(30000);errors=[];p.on('pageerror',lambda e:errors.append(str(e)));p.on('dialog',lambda d:d.accept());c.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort())
 c.add_init_script("""(()=>{const f=fetch;window.fetch=async(input,init)=>{const r=await f(input,init);if(String(input).includes('/api/v1/')&&init?.method==='POST')sessionStorage.setItem('F08-resposta',JSON.stringify({status:r.status,json:await r.clone().json()}));return r;};})()""")
 def login(u):
  p.goto(O+'/app/');p.wait_for_function("document.querySelector('.account')||document.querySelector('[name=username]')")
  if p.locator('.account').count():p.get_by_role('button',name='Sair',exact=True).click();p.get_by_label('Usuário',exact=True).wait_for()
  p.get_by_label('Usuário',exact=True).fill(u);p.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_role('button',name='Entrar',exact=True).click();p.locator('.account').wait_for()
 def abrir(path,gestao=False,denied=False):
  p.goto(O+'/app/'+path);p.wait_for_function("document.querySelector('main .task-section')||document.querySelector('main .task-operation')||document.querySelector('main .metric-source')||document.querySelector('main .pendencia')||document.querySelector('main [role=alert]')")
  if denied:expect(p.locator('main [role=alert]')).to_be_focused()
  else:assert not p.locator('main [role=alert]').count(),p.locator('main').inner_text()[:1200]
 def enviar(title,values=None,status=200):
  d=p.locator('details.task-operation').filter(has=p.locator('summary').filter(has_text=re.compile('^'+re.escape(title)+'$')));expect(d).to_have_count(1)
  if d.get_attribute('open') is None:d.locator('summary').click()
  for name,val in (values or {}).items():
   el=d.locator('[name="'+name+'"]');assert el.count()==1,(title,name)
   if el.get_attribute('type')=='file':el.set_input_files(str(val))
   elif el.evaluate('(e)=>e.tagName')=='SELECT':el.select_option([str(x) for x in val] if isinstance(val,list) else str(val))
   elif el.get_attribute('type')=='checkbox':el.set_checked(bool(val))
   else:el.fill(str(val))
  if status!=200:d.locator('form').evaluate('(e)=>e.noValidate=true')
  p.evaluate("sessionStorage.removeItem('F08-resposta')");d.get_by_role('button',name='Conferir e continuar',exact=True).click();dia=p.get_by_role('dialog');expect(dia).to_be_visible();dia.get_by_role('button',name='Confirmar ação',exact=True).click()
  r=None
  for _ in range(100):
   try:
    r=p.evaluate("JSON.parse(sessionStorage.getItem('F08-resposta'))")
    if r:break
   except Exception:pass
   p.wait_for_timeout(100)
  assert r and r['status']==status,(title,r)
  if status!=200:expect(p.locator('main [role=alert]').last).to_be_focused()
  else:p.wait_for_function("!document.querySelector('dialog[open]')")
  return r['json']
 def gestao():
  for u,allowed in [('gestor_demo',True),('consulta_demo',True),('tesouraria_demo',True),('equipe_demo',False),('secretaria_f06',False)]:
   login(u);p.goto(O+'/app/gestao/');p.get_by_role('heading',name='Gestão e pendências',exact=True).wait_for();p.get_by_role('button',name='Consultar contexto',exact=True).wait_for();assert bool(p.locator('a[href="/app/gestao/numeros/"]').count())==allowed
   r=c.request.get(O+'/api/v1/gestao/numeros/?ano=2020&mes=1');assert r.status==(200 if allowed else 403)
  login('gestor_demo');abrir('gestao/numeros/?ano=2020&mes=1',True);p.get_by_label('Ano',exact=True).fill('2026');p.locator('[name=mes]').select_option('11');p.get_by_role('button',name='Consultar contexto',exact=True).click();p.wait_for_url(re.compile('ano=2026&mes=11'));p.locator('.metric-source').first.wait_for();p.screenshot(path=str(E/'gestao-lote08-desktop.png'),full_page=True)
  p.goto(O+'/app/gestao/?q=NAO_EXISTE_F08');p.get_by_text('Sem pendências neste contexto.',exact=True).wait_for();p.goto(O+'/app/gestao/numeros/?ano=inválido');expect(p.locator('main [role=alert]')).to_be_focused()
 etapa('gestao_5_perfis_fontes_periodo_vazio_filtros_erro',gestao)
 def cadastro():
  login('cadastros_f08');rows=sql('select id from recibos_rede where codigo=?',('F08-BROWSER',))
  if not rows:
   abrir('administracao/recibos/rede/novo/');enviar('Criar registro',{'codigo':'F08-BROWSER','nome':'REDE CRIADA BROWSER FICTICIA','ativa':True});p.wait_for_url(re.compile('/app/administracao/recibos/rede/[0-9]+/'));rows=sql('select id from recibos_rede where codigo=?',('F08-BROWSER',))
  S['rede_browser']=rows[0][0];save()
  abrir(f'administracao/recibos/rede/{S["rede_browser"]}/');enviar('Salvar cadastro e relacionados',{'nome':'REDE ALTERADA BROWSER FICTICIA'});p.get_by_role('status').filter(has_text='Cadastro e relacionados registrados.').wait_for();assert sql('select nome from recibos_rede where id=?',(S['rede_browser'],))[0][0]=='REDE ALTERADA BROWSER FICTICIA'
  abrir(f'administracao/recibos/rede/{S["rede_browser"]}/historico/');assert p.get_by_role('heading',name='Histórico do cadastro',exact=True).count()
 etapa('cadastro_criar_alterar_historico_autoria',cadastro)
 def relacionados():
  login('gestor_demo');abrir(f'administracao/fornecimentos/tabelapreco/{F["tabela"]}/');enviar('Salvar cadastro e relacionados',{'precos-0-preco':'12,50','taxa':'2'});p.get_by_role('status').filter(has_text='Cadastro e relacionados registrados.').wait_for();assert sql('select preco from fornecimentos_precoproduto where tabela_id=?',(F['tabela'],))[0][0]==12.5
  p.screenshot(path=str(E/'administracao-relacionados-lote08.png'),full_page=True)
 etapa('formulario_relacionado_grava_pai_e_preco',relacionados)
 def restritos():
  login('administrador_f08');abrir('administracao/recibos/rede/',denied=True)
  login('consulta_admin_f08');abrir(f'administracao/recibos/escola/{F["escola"]}/');assert not p.locator('details.task-operation').count();assert c.request.post(O+f'/api/v1/administracao/recibos/escola/{F["escola"]}/',data={'acao':'salvar'}).status==403
  login('gestor_demo');abrir('administracao/recibos/recibo/');assert not p.locator('details.task-operation').count();assert c.request.get(O+'/api/v1/administracao/recibos/sequenciarecibo/').status==403
 etapa('negocio_sem_permissao_modelo_consulta_e_numeracao_travada',restritos)
 def excluir():
  login('cadastros_f08');abrir(f'administracao/recibos/rede/{F["rede"]}/excluir/');assert not p.locator('details.task-operation').count();assert p.get_by_text('Sim',exact=True).count()
  abrir(f'administracao/recibos/rede/{S["rede_browser"]}/excluir/');enviar('Executar operação conferida',{'motivo':'EXCLUSAO FICTICIA PARA TESTE BROWSER','confirmacao':'CONFIRMAR'});p.wait_for_url(O+'/app/administracao/recibos/rede/');assert not sql('select id from recibos_rede where id=?',(S['rede_browser'],))
 etapa('exclusao_protegida_previa_e_confirmacao_objeto_descartavel',excluir)
 def publicar():
  login('gestor_demo');abrir('administracao/recibos/modelorecibo/');enviar('Conferir ação em lote',{'selecionados':[F['modelo'],F['modelo_invalido']],'operacao':'publicar'});p.get_by_role('heading',name='Conferir impacto da operação',exact=True).wait_for();enviar('Executar operação conferida',{'motivo':'PUBLICACAO FICTICIA FALHA PARCIAL TESTE','confirmacao':'CONFIRMAR'},422);assert sql('select status from recibos_modelorecibo where id=?',(F['modelo'],))[0][0]=='rascunho'
  abrir('administracao/recibos/modelorecibo/');enviar('Conferir ação em lote',{'selecionados':[F['modelo']],'operacao':'publicar'});enviar('Executar operação conferida',{'motivo':'PUBLICACAO FICTICIA MODELO ISOLADO','confirmacao':'CONFIRMAR'});p.wait_for_url(O+'/app/administracao/recibos/modelorecibo/');assert sql('select status from recibos_modelorecibo where id=?',(F['modelo'],))[0][0]=='publicado'
 etapa('acao_nativa_lote_falha_parcial_rollback_e_publicacao',publicar)
 def auditoria():
  login('gestor_demo');abrir(f'auditoria/?modelo=recibos.teste' if False else 'auditoria/?modelo=recibos.rede&q=FICTICIA');p.locator('main .nested-details summary').first.click();a=p.get_by_role('link',name='Abrir evento',exact=True).first;a.click();p.get_by_role('heading',name='Detalhe do evento histórico',exact=True).wait_for();p.get_by_role('link',name='Voltar à consulta',exact=True).click();p.wait_for_url(re.compile('modelo=recibos.rede.*q=FICTICIA'))
  r=c.request.get(O+'/api/v1/auditoria/?modelo=recibos.rede&formato=csv');assert r.status==200;S['csv_hash']=hashlib.sha256(r.body()).hexdigest();p.screenshot(path=str(E/'auditoria-lote08-desktop.png'),full_page=True)
  login('consulta_demo');abrir('auditoria/?modelo=recibos.rede');assert not p.locator('details.task-operation').count();assert c.request.get(O+'/api/v1/auditoria/auth/user/1/').status==403
  login('contador_f08');abrir('auditoria/',denied=True)
 etapa('auditoria_filtros_detalhe_retorno_csv_cf_contador',auditoria)
 def acesso():
  login('gestor_demo');abrir('auditoria/?modelo=recibos.rede');p.add_script_tag(path=str(B/'backend/frontend/node_modules/axe-core/axe.min.js'));v=p.evaluate("axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21aa']}}).then(r=>r.violations.map(v=>({id:v.id,nodes:v.nodes.map(n=>n.target)})))");S['axe']=v;assert not v,v
  p.set_viewport_size({'width':390,'height':844});assert p.evaluate('document.documentElement.scrollWidth<=innerWidth+1');p.screenshot(path=str(E/'auditoria-lote08-celular.png'),full_page=True);p.get_by_label('Texto ou motivo',exact=True).focus();p.keyboard.press('Tab');assert p.evaluate('document.activeElement.tagName') in ['BUTTON','A','INPUT','SELECT']
  c.clear_cookies(name='coopema_layout_session');p.reload();p.get_by_label('Usuário',exact=True).wait_for();assert not p.locator('.task-section').count()
 etapa('celular_teclado_foco_cache_troca_conta_sessao_expirada',acesso)
 assert not errors,errors;S['navegador']=b.version;S['erros_pagina']=errors;save();b.close()
