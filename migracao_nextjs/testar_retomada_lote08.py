"""Controlled delivery failures in the same predecessor profile. Ownerless data is preserved."""
from pathlib import Path
import json,sqlite3,hashlib
from navegador_campo import aguardar_fila
from playwright.sync_api import sync_playwright,expect
B=Path(__file__).resolve().parents[2];R=B/'runtime';O='http://127.0.0.1:19900';F=json.loads((R/'fixture-lote07.json').read_text());J=json.loads((R/'atualizacao-segredos.json').read_text());out=[]
def save(n,d=True):out.append({'cenario':n,'resultado':d});(B/'evidencias/retomada-candidato.json').write_text(json.dumps(out,ensure_ascii=False,indent=2));print(n,flush=True)
def db(q,args=()):
 with sqlite3.connect(R/'temp/staging.sqlite3') as d:return d.execute(q,args).fetchall()
def flag(m,v):
 p=R/'rotas.json';d=json.loads(p.read_text());d[m]=v;p.write_text(json.dumps(d))
with sync_playwright() as w:
 c=w.chromium.launch_persistent_context(str(R/'perfil-atualizacao'),headless=True,locale='pt-BR',timezone_id='America/Sao_Paulo');c.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort());p=c.new_page();p.on('dialog',lambda d:d.accept())
 def login(u):
  p.goto(O+'/app/');p.wait_for_function("document.querySelector('[name=username]')||document.querySelector('.account')")
  if p.locator('.account').count():p.get_by_role('button',name='Sair',exact=True).click();p.get_by_label('Usuário',exact=True).wait_for()
  p.get_by_label('Usuário',exact=True).fill(u);p.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_role('button',name='Entrar',exact=True).click();p.locator('.account').wait_for();p.wait_for_function('window.CoopemaFila!==undefined');p.evaluate('CoopemaFila.enviarTudo()')
 login('campo_a_demo');a=F['atualizacao']['a'];keys=J['contas']['a']['chaves'];assert len(p.evaluate('CoopemaFila.itens()'))==2
 # Each module returns independently to current Django, same origin/session/key/database.
 for m,path in [('caderno','/app/caderno/portal/caderno/campo/'),('trator',f'/app/trator/trator/servicos/{a["servico"]}/executar/')]:
  flag(m,'atual');r=p.goto(O+path);assert r.headers['x-coopema-staging-interface']=='django';p.wait_for_function('window.CoopemaFila!==undefined');p.evaluate('CoopemaFila.enviarTudo()');assert {x['chave'] for x in p.evaluate('CoopemaFila.itens()')}==set(keys);save('retorno_independente_'+m+'_mantem_fila_pendente');flag(m,'next')
 p.goto(O+f'/app/trator/trator/servicos/{a["servico"]}/executar/');p.locator('.etapa-form[data-etapa=inicio]').wait_for(state='visible')
 # Deterministic faults act in the page; background worker remains paused by the staging middleware.
 p.evaluate("""()=>{const original=window.fetch.bind(window);window.fetch=async(input,init)=>{if(init&&init.method==='POST'&&String(input).includes('/enviar/'))return new Response(JSON.stringify({ok:false,erros:['ENSAIO 503']}),{status:503,headers:{'Content-Type':'application/json'}});return original(input,init)};}""")
 r=p.evaluate('CoopemaFila.enviarTudo()');items=p.evaluate('CoopemaFila.itens()');assert len(items)==2 and not any(x.get('erro') for x in items);save('503_json_transitorio_nao_trava_itens',r)
 p.reload();p.locator('.etapa-form[data-etapa=inicio]').wait_for(state='visible')
 # First item commits but its acknowledgment is lost. No other item may be consumed.
 p.evaluate("""()=>{const original=window.fetch.bind(window);window.fetch=async(input,init)=>{if(init&&init.method==='POST'&&String(input).includes('/enviar/')){init.headers={...init.headers,'X-Coopema-Ensaio':'F07-ENVIO-CONTROLADO'};await original(input,init);throw new TypeError('Confirmação perdida FICTICIA');}return original(input,init)};}""")
 p.evaluate('CoopemaFila.enviarTudo()');assert len(p.evaluate('CoopemaFila.itens()'))==2;assert db('select count(*) from caderno_ocorrencia where chave=?',(keys[0],))[0][0]==1;save('resposta_perdida_grava_uma_vez_mantem_2_pendentes')
 p.reload();p.locator('.etapa-form[data-etapa=inicio]').wait_for(state='visible')
 # Retry deduplicates the committed first item, next item gets a transient 503.
 p.evaluate("""()=>{const original=window.fetch.bind(window);window.fetch=async(input,init)=>{if(init&&init.method==='POST'&&String(input).includes('/enviar/')){if(String(input).includes('/trator/'))return new Response('Lote interrompido FICTICIO',{status:503});init.headers={...init.headers,'X-Coopema-Ensaio':'F07-ENVIO-CONTROLADO'};}return original(input,init)};}""")
 p.evaluate('CoopemaFila.enviarTudo()');items=p.evaluate('CoopemaFila.itens()');assert len(items)==1 and items[0]['chave']==keys[1];assert db('select count(*) from caderno_ocorrencia where chave=?',(keys[0],))[0][0]==1;save('lote_parcial_retry_deduplica_ocorrencia_retem_saida')
 p.reload();p.locator('.etapa-form[data-etapa=inicio]').wait_for(state='visible');p.evaluate("""()=>{const original=window.fetch.bind(window);window.fetch=(input,init)=>{if(init&&init.method==='POST'&&String(input).includes('/enviar/'))init.headers={...init.headers,'X-Coopema-Ensaio':'F07-ENVIO-CONTROLADO'};return original(input,init)}}""");r=p.evaluate('CoopemaFila.enviarTudo()');assert len(p.evaluate('CoopemaFila.itens()'))==0,(r,p.evaluate('CoopemaFila.itens()'));assert db('select count(*) from trator_registro where chave=?',(keys[1],))[0][0]==1;save('A_conclui_sem_duplicar_com_autoria_original')
 # B survives A's sending and reauthenticates after expired Django session.
 login('campo_b_demo');bkeys=J['contas']['b']['chaves'];assert len(p.evaluate('CoopemaFila.itens()'))==2;c.clear_cookies(name='coopema_layout_session');p.reload();p.get_by_label('Usuário',exact=True).wait_for();save('sessao_expirada_bloqueia_sem_consumir_fila_B')
 login('campo_b_demo');p.evaluate('CoopemaFila.enviarTudo()');assert {x['chave'] for x in p.evaluate('CoopemaFila.itens()')}==set(bkeys);p.evaluate("""()=>{const original=window.fetch.bind(window);window.fetch=(input,init)=>{if(init&&init.method==='POST'&&String(input).includes('/enviar/'))init.headers={...init.headers,'X-Coopema-Ensaio':'F07-ENVIO-CONTROLADO'};return original(input,init)}}""");r=p.evaluate('CoopemaFila.enviarTudo()');assert len(p.evaluate('CoopemaFila.itens()'))==0,(r,p.evaluate('CoopemaFila.itens()'));save('B_reautentica_e_conclui_fila_original')
 for letra in ('a','b'):
  f=F['atualizacao'][letra];k=J['contas'][letra]['chaves'];assert db('select registrado_por_id from caderno_ocorrencia where chave=?',(k[0],))==[(f['user'],)];assert db('select usuario_id from trator_registro where chave=?',(k[1],))==[(f['user'],)]
 assert p.evaluate('CoopemaNucleo.legadoPendente()');save('4_registros_4_chaves_4_autorias_corretas_legado_intacto');c.close()
