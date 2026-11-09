"""Native Next tasks and real form submissions; GPS/camera are Chromium simulations."""
from pathlib import Path
import json,re,sqlite3,hashlib
from navegador_campo import aguardar_fila
from playwright.sync_api import sync_playwright,expect
B=Path(__file__).resolve().parents[2];R=B/'runtime';F=json.loads((R/'fixture-lote07.json').read_text());O='http://127.0.0.1:19700';journal=R/'ensaio-complementar-lote07.json';S=json.loads(journal.read_text()) if journal.exists() else {**json.loads((R/'ensaio-lote07.json').read_text()),'etapas':[]};A=F['jornada']['a'];today=F['hoje'];photo=R/'fontes-lote07/foto-FICTICIA.jpg';pdf=R/'fontes-lote06/ata-assinada-ficticia.pdf'
def salvar():journal.write_text(json.dumps(S,ensure_ascii=False,indent=2))
def etapa(n,fn):
 if n not in S['etapas']:fn();S['etapas'].append(n);salvar();print('PASSOU '+n,flush=True)
def sql(q,args=()):
 with sqlite3.connect('file:'+str(R/'temp/staging.sqlite3')+'?mode=ro',uri=True) as d:return d.execute(q,args).fetchall()
with sync_playwright() as w:
 c=w.chromium.launch_persistent_context(str(R/'perfil-jornada-lote07'),headless=True,locale='pt-BR',timezone_id='America/Sao_Paulo',viewport={'width':1440,'height':1000},geolocation={'latitude':-29.9,'longitude':-50.9,'accuracy':7},permissions=['geolocation']);p=c.new_page();c.set_default_timeout(30000);errors=[];dialogs=[];p.on('pageerror',lambda e:errors.append(str(e)));p.on('dialog',lambda d:(dialogs.append(d.message),d.accept()));c.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort())
 c.add_init_script("""(()=>{const f=fetch;window.fetch=async(input,init)=>{if(window.F07permitir&&init?.method==='POST'&&String(input).includes('/enviar/'))init.headers={...init.headers,'X-Coopema-Ensaio':'F07-ENVIO-CONTROLADO'};const r=await f(input,init);if(String(input).includes('/api/v1/')&&init?.method==='POST')sessionStorage.setItem('F07-resposta',JSON.stringify({status:r.status,json:await r.clone().json()}));return r;};})()""")
 def login(user):
  c.set_offline(False);p.goto(O+'/app/');p.wait_for_function("document.querySelector('.account')||document.querySelector('[name=username]')")
  if p.locator('.account').count():p.get_by_role('button',name='Sair',exact=True).click();p.get_by_label('Usuário',exact=True).wait_for()
  p.get_by_label('Usuário',exact=True).fill(user);p.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_role('button',name='Entrar',exact=True).click();expect(p.locator('.account')).to_be_visible()
 def abrir(m,path):
  p.goto(O+'/app/'+m+'/'+path);p.wait_for_function("document.querySelector('main .task-section')||document.querySelector('main .task-operation')||document.querySelector('.captura')||document.querySelector('main [role=alert]')");assert not p.locator('main [role=alert]').count(),p.locator('main').text_content()[:1200]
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
  p.evaluate("sessionStorage.removeItem('F07-resposta')");d.get_by_role('button',name='Conferir e continuar',exact=True).click();dialog=p.get_by_role('dialog');expect(dialog).to_be_visible();dialog.get_by_role('button',name='Confirmar ação',exact=True).click();r=None
  for _ in range(80):
   try:
    r=p.evaluate("JSON.parse(sessionStorage.getItem('F07-resposta'))")
    if r:break
   except Exception:pass
   p.wait_for_timeout(100)
  assert r and r['status']==status,(title,r)
  if status!=200:expect(p.locator('main [role=alert]').last).to_be_focused()
  else:p.wait_for_function("!document.querySelector('dialog[open]')")
  return r['json']
 F2=json.loads((R/'fixture-complemento-lote07.json').read_text())
 def lotes():
  fid=F2['fornecimentos']['a'];login('tecnico_f06');assert c.request.get(O+f'/api/v1/caderno/caderno/entregas/{fid}/lotes/').status==403;login('equipe_demo');abrir('caderno',f'caderno/entregas/{fid}/lotes/');enviar('Vincular lotes à entrega',{'lotes':[S['colheita']]});assert sql('select count(*) from caderno_loteentregue where fornecimento_id=?',(fid,))[0][0]==1
  token=c.request.get(O+'/api/v1/contexto/').json()['csrf']
  for ids in (['invalido'],[F2['lote_incompativel']],[999999]):
   r=c.request.post(O+f'/api/v1/caderno/caderno/entregas/{fid}/lotes/',data={'lotes':ids},headers={'X-CSRFToken':token});assert r.status==422,(ids,r.status,r.text());assert sql('select colheita_id from caderno_loteentregue where fornecimento_id=?',(fid,))[0][0]==S['colheita']
  login('produtor_a_f04');abrir('caderno',f'portal/pedidos/{fid}/lotes/');enviar('Vincular lotes à entrega',{'lotes':[S['colheita']]});assert c.request.get(O+f'/api/v1/caderno/caderno/arquivos/nota/{F2["nota_b"]}/').status==404;login('produtor_b_f04');assert c.request.get(O+f'/api/v1/caderno/portal/pedidos/{fid}/lotes/').status==404;assert c.request.get(O+f'/api/v1/caderno/caderno/arquivos/nota/{F2["nota_b"]}/').status==200
 etapa('lotes_equipe_portal_validos_incompativeis_malformados_sem_limpar',lotes)
 def configuracoes():
  login('tecnico_f06');abrir('caderno',f'caderno/responsaveis/{F["responsavel"]}/');enviar('Salvar responsável técnico',{'telefone':'FICTICIO 00000000'});abrir('caderno',f'caderno/culturas/{F["cultura"]}/');enviar('Salvar cultura',{'observacoes':'MODELO REVISADO FICTICIO'});abrir('caderno','caderno/previsao/');assert 'Previsão de colheita' in p.locator('main h1').inner_text()
  login('gestor_demo');old=sql('select valor_hora from trator_servico where id=?',(A['servico'],))[0][0];abrir('trator',f'trator/precos/{F["tipo_servico"]}/');enviar('Salvar tipo e valor do serviço',{'valor_hora':'110'});assert sql('select valor_hora from trator_servico where id=?',(A['servico'],))[0][0]==old;assert sql('select valor_hora from trator_tiposervico where id=?',(F['tipo_servico'],))[0][0]==110
 etapa('responsavel_modelo_previsao_precos_preservam_snapshot_agendado',configuracoes)
 def checklist():
  login('gestor_demo');abrir('trator','trator/checklist/');enviar('Salvar pergunta de checklist',{'texto':'CHECKLIST F07 FICTICIO OLEO OK?','tipo':'sim_nao','na_vistoria':False,'na_saida':True,'no_inicio':False,'no_fim':False,'servicos':[F['tipo_servico']],'obrigatoria':True,'esperada':'sim','bloqueia':True,'ordem':'1','ativa':True});S['pergunta']=sql('select id from trator_perguntachecklist where texto=?',('CHECKLIST F07 FICTICIO OLEO OK?',))[0][0]
 etapa('checklist_configurado_na_interface',checklist)
 def interrupcao():
  login('campo_a_demo');c.clear_permissions();serv=F['jornada']['b']['servico'];abrir('trator',f'trator/servicos/{serv}/executar/');form=p.locator('.etapa-form[data-etapa=saida]');form.wait_for(state='visible');form.locator('[name=horimetro]').fill('100');form.locator('[type=submit]').click();assert any('localização' in x for x in dialogs),dialogs;assert len(p.evaluate('CoopemaFila.itens()'))==0
  c.grant_permissions(['geolocation']);form.locator('.gps-status').click();p.wait_for_function("document.querySelector('.etapa-form[data-etapa=saida] [name=latitude]').value!==''");form.locator('[name="p_'+str(S['pergunta'])+'"][value=sim]').check();form.locator('[type=submit]').click();p.wait_for_timeout(700);assert any('foto' in x.lower() for x in dialogs),dialogs
  for el in form.locator('input[data-foto]').all():el.set_input_files(str(photo))
  p.wait_for_function('Array.from(document.querySelectorAll(".etapa-form[data-etapa=saida] .foto-texto")).every(e=>e.textContent.includes("guardada"))');form.locator('[name="p_'+str(S['pergunta'])+'"][value=nao]').check();form.locator('[type=submit]').click();assert len(p.evaluate('CoopemaFila.itens()'))==0
  c.set_offline(True);form.locator('[name="p_'+str(S['pergunta'])+'"][value=sim]').check();form.locator('[type=submit]').click();aguardar_fila(p,1);items=p.evaluate('CoopemaFila.itens()');S['chave_crash']=items[0]['chave'];S['servico_crash']=serv;salvar();S['crash']='Page.crash do renderizador Chromium com item/foto cifrados pendentes; sem limpeza de perfil.';salvar()
  import signal,threading,os
  limite=threading.Timer(2,lambda:os.kill(os.getpid(),signal.SIGINT));limite.start()
  try:c.new_cdp_session(p).send('Page.crash')
  except BaseException:pass
  finally:limite.cancel()
 etapa('gps_negado_foto_ausente_checklist_reprovado_e_crash_pendente',interrupcao)
 (B/'evidencias/complementar-lote07.json').write_text(json.dumps({**S,'erros_pagina':errors,'limite':'GPS e arquivos simulados no Chromium; aparelho físico pendente.'},ensure_ascii=False,indent=2));c.close()
