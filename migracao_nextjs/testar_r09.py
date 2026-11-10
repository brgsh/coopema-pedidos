from pathlib import Path
import json,uuid,sqlite3,sys
from playwright.sync_api import sync_playwright
B=Path(__file__).resolve().parents[2];S=B/'runtime';F=json.loads((S/('fixture-r09-final-lote07.json' if '--lote07-final' in sys.argv else 'fixture.json')).read_text());O='https://localhost:20443'
F.update(url_caderno='/portal/caderno/campo/',url_caderno_enviar='/portal/caderno/campo/enviar/',url_trator='/trator/servicos/'+str(F['servico'])+'/executar/',url_trator_enviar='/trator/servicos/'+str(F['servico'])+'/executar/enviar/',usuario_A=F['usuario_a'])
def login(page,who):
 page.goto(O+'/app/')
 page.wait_for_function("document.querySelector('[name=username]') || document.querySelector('.account')")
 if page.locator('.account').count():
  page.get_by_role('button',name='Sair',exact=True).click()
  page.get_by_label('Usuário',exact=True).wait_for()
 page.get_by_label('Usuário',exact=True).fill('campo_'+who.lower()+'_demo')
 page.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!')
 page.get_by_role('button',name='Entrar',exact=True).click()
 page.locator('.account').wait_for()
 page.goto(O+F['url_caderno']);page.wait_for_function('window.CoopemaFila !== undefined');page.evaluate('CoopemaNucleo.contexto()')
def campos(d):return [{'nome':k,'valor':v} for k,v in d.items()]
pausa_anterior=(S/'pausar-envios').exists()
try:
 with sync_playwright() as pw:
  browser=pw.chromium.launch(args=['--ignore-certificate-errors']);ctx=browser.new_context(ignore_https_errors=True);page=ctx.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
  login(page,'A');a=page.evaluate('CoopemaNucleo.contexto()')
  page.goto(O+F['url_trator']);page.evaluate('navigator.serviceWorker.ready');page.reload();page.wait_for_function('navigator.serviceWorker.controller !== null');page.wait_for_function('window.CoopemaFila !== undefined');page.evaluate('CoopemaNucleo.contexto()')
  page.goto(O+F['url_caderno']);page.wait_for_function('window.CoopemaFila !== undefined');page.locator('.captura').wait_for();page.evaluate('CoopemaNucleo.contexto()');ctx.set_offline(True)
  stamp=uuid.uuid4().hex[:14];k1='r09-c-'+stamp;k2='r09-t-'+stamp;marker='PRIVADO_A_'+stamp
  caderno={'chave':k1,'servico':'caderno-'+str(F['ciclo_A']),'url':F['url_caderno_enviar'],'rotulo':marker,'campos':campos({'acao':'aplicacao','ciclo':str(F['ciclo_A']),'chave':k1,'aplicacao-data':F['hoje'],'aplicacao-tipo':'biologico','aplicacao-produto':marker,'aplicacao-dose':'1 L/ha','aplicacao-area':'0.5'})}
  trator={'chave':k2,'servico':F['servico'],'url':F['url_trator_enviar'],'rotulo':marker+'_TRATOR','campos':campos({'chave':k2,'etapa':'saida','dia':'1','horimetro':'1200.0','latitude':'-29.88','longitude':'-50.99','precisao':'8','observacoes':marker})}
  photo=page.evaluate('''async()=>{const c=document.createElement('canvas');c.width=2;c.height=2;return c.toDataURL('image/jpeg').split(',')[1];}''')
  for nome in ['foto_trator','foto_horimetro']:trator['campos'].append({'nome':nome,'foto_base64':photo})
  add='''async i=>{for(const f of i.campos){if(f.foto_base64){f.blob=new Blob([Uint8Array.from(atob(f.foto_base64),c=>c.charCodeAt(0))],{type:'image/jpeg'});f.arquivo='FICTICIO.jpg';delete f.foto_base64;}}await CoopemaFila.guardar(i);}'''
  page.evaluate(add,caderno);page.evaluate(add,trator);page.evaluate('(m)=>CoopemaFila.rascunho.gravar("r09-segredo",{texto:m,blob:new Blob([m],{type:"text/plain"})})',marker)
  assert len(page.evaluate('CoopemaFila.itens()'))==2
  page.reload();page.wait_for_function('window.CoopemaFila !== undefined');assert len(page.evaluate('CoopemaFila.itens()'))==2
  recarrega_A=True
  (S/'pausar-envios').touch();ctx.set_offline(False);login(page,'B')
  itens_B=page.evaluate('CoopemaFila.itens()');ras_B=page.evaluate('CoopemaFila.rascunho.ler("r09-segredo")');segredo_A_retido=page.evaluate('(s)=>Object.values(sessionStorage).some(x=>x.includes(s))',a['segredo'])
  bruto=page.evaluate('''async()=>{const db=await CoopemaNucleo.abrir();const out={};for(const loja of ['fila','rascunhos'])out[loja]=await new Promise(ok=>{const r=db.transaction(loja).objectStore(loja).getAll();r.onsuccess=()=>ok(r.result);});db.close();return JSON.stringify(out);}''')
  assert marker not in bruto
  (S/'pausar-envios').unlink();envio_B=page.evaluate('CoopemaFila.enviarTudo()')
  # Tentativa forçada com a prova A capturada pelo ensaio, mas cookie da conta B.
  forcado=page.evaluate('''async d=>{let csrf=document.querySelector('meta[name="csrf-token"]').content;let f=new FormData();f.append('chave',d.chave);let r=await fetch(d.url,{method:'POST',body:f,headers:{'X-CSRFToken':csrf,'X-Coopema-Offline-Owner':d.owner,'X-Coopema-Offline-Prova':d.prova}});return {HTTP:r.status,body:await r.json()};}''',{'chave':k1,'url':F['url_caderno_enviar'],'owner':a['owner'],'prova':a['prova']})
  assert forcado['HTTP']==403 and forcado['body']['erro']=='offline_identidade'
  ctx.set_offline(True);page.goto(O+F['url_trator']);page.wait_for_load_state();cache_cruzado='Família Ana' in page.locator('body').inner_text() or 'Sítio Ana' in page.locator('body').inner_text();assert not cache_cruzado
  (S/'pausar-envios').touch();ctx.set_offline(False);login(page,'A')
  orig=page.evaluate('CoopemaFila.itens()');ras_A=page.evaluate('CoopemaFila.rascunho.ler("r09-segredo")');assert len(orig)==2 and not any(x.get('erro') for x in orig) and ras_A['valor']['texto']==marker
  # Complete the automatic paused send before releasing the fake server. This
  # deliberately exercises a 503 followed by retry on the same original queue.
  pausado=page.evaluate('CoopemaFila.enviarTudo()');assert pausado['problema']
  assert len(page.evaluate('CoopemaFila.itens()'))==2
  (S/'pausar-envios').unlink();resultado_A=page.evaluate('CoopemaFila.enviarTudo()');assert not resultado_A['problema'],resultado_A
  assert not page.evaluate('CoopemaFila.itens()')
  # Reenvio das mesmas chaves: servidor deve responder sem duplicar registros.
  page.evaluate(add,caderno);page.evaluate(add,trator);page.evaluate('CoopemaFila.enviarTudo()');assert not page.evaluate('CoopemaFila.itens()')
  with sqlite3.connect('file:'+str(S/'temp/staging.sqlite3')+'?mode=ro',uri=True) as db:
   r1=db.execute('SELECT registrado_por_id FROM caderno_aplicacao WHERE chave=?',(k1,)).fetchall();r2=db.execute('SELECT usuario_id FROM trator_registro WHERE chave=?',(k2,)).fetchall()
  assert r1==r2==[(F['usuario_A'],)]
  # Dados v1 sem dono são preservados e bloqueiam nova gravação; não são atribuídos a B.
  page.evaluate('''()=>new Promise(ok=>{let r=indexedDB.open('coopema',1);r.onupgradeneeded=()=>{r.result.createObjectStore('fila',{keyPath:'chave'});r.result.createObjectStore('rascunhos',{keyPath:'id'});};r.onsuccess=()=>{let db=r.result,t=db.transaction('fila','readwrite');t.objectStore('fila').put({chave:'legado-ficticio-sem-dono',rotulo:'LEGADO_FICTICIO'});t.oncomplete=()=>{db.close();ok();};};})''')
  legado=page.evaluate('CoopemaNucleo.legadoPendente()');assert legado
  bloqueou=page.evaluate('''async i=>{try{await CoopemaFila.guardar(i);return false;}catch(e){return true;}}''',caderno);assert bloqueou
  result={'navegador':browser.version,'mesma_origem':O,'dados_ficticios':True,'caminhos':['caderno de campo','execucao trator'],'leitura_cruzada_fila':bool(itens_B),'leitura_cruzada_rascunho':ras_B is not None,'leitura_cruzada_cache':cache_cruzado,'chave_A_retida_no_sessionStorage_de_B':segredo_A_retido,'IndexedDB_sem_conteudo_A_em_claro':marker not in bruto,'envio_forcado_A_sob_B_HTTP':forcado['HTTP'],'recuperacao_fila_e_rascunho_originais_A':True,'recarregamento_offline_A_funcionou':recarrega_A,'autoria_correta_A_ambos_fluxos':True,'ausencia_perda_duplicacao':True,'registros_caderno':len(r1),'registros_trator':len(r2),'legado_sem_dono_preservado_e_bloqueado':True,'migracao_automatica_legado':False,'retry_apos_503_sem_perda':True,'erros_pagina':errors}
  assert not any([result['leitura_cruzada_fila'],result['leitura_cruzada_rascunho'],result['leitura_cruzada_cache'],segredo_A_retido])
  (B/'evidencias/r09-convivencia-next.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));page.screenshot(path=str(B/'evidencias/r09-convivencia-next.png'),full_page=True);print(json.dumps(result,ensure_ascii=False));ctx.close();browser.close()
finally:
 if pausa_anterior:(S/'pausar-envios').touch()
 else:(S/'pausar-envios').unlink(missing_ok=True)
