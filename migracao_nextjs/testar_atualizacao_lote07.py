"""Same persistent profile/origin from baseline. Never clears queues, cookies, or caches."""
from pathlib import Path
import json,hashlib
from navegador_campo import aguardar_fila
from playwright.sync_api import sync_playwright,expect
B=Path(__file__).resolve().parents[2];R=B/'runtime';O='http://127.0.0.1:19700';F=json.loads((R/'fixture-lote07.json').read_text());J=json.loads((R/'atualizacao-segredos.json').read_text());out=[]
def save(n,d=True):out.append({'cenario':n,'resultado':d});(B/'evidencias/atualizacao-candidato.json').write_text(json.dumps(out,ensure_ascii=False,indent=2));print(n,flush=True)
with sync_playwright() as w:
 c=w.chromium.launch_persistent_context(str(R/'perfil-atualizacao'),headless=True,locale='pt-BR',timezone_id='America/Sao_Paulo',geolocation={'latitude':-29.9,'longitude':-50.9,'accuracy':7},permissions=['geolocation']);c.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort());p=c.new_page();p.on('dialog',lambda d:d.accept())
 def raw():return p.evaluate("async()=>{const d=await CoopemaNucleo.abrir();const r=await new Promise(ok=>{const q=d.transaction('fila').objectStore('fila').getAll();q.onsuccess=()=>ok(q.result)});d.close();return r;}")
 def login(user):
  c.set_offline(False);p.goto(O+'/app/');p.wait_for_function("document.querySelector('[name=username]')||document.querySelector('.account')")
  if p.locator('.account').count():p.get_by_role('button',name='Sair',exact=True).click();p.get_by_label('Usuário',exact=True).wait_for()
  p.get_by_label('Usuário',exact=True).fill(user);p.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_role('button',name='Entrar',exact=True).click();p.locator('.account').wait_for();p.wait_for_function('window.CoopemaFila!==undefined')
 # Cold offline restart has no sessionStorage key: records remain encrypted and the operator must reauthenticate online.
 c.set_offline(True);p.goto(O+f'/trator/servicos/{F["atualizacao"]["b"]["servico"]}/executar/');p.get_by_text('Sem internet. Abra esta conta',exact=False).wait_for();assert p.evaluate("sessionStorage.getItem('coopema-contexto-v2')") is None;assert len(raw())==4;save('reinicio_offline_sem_chave_bloqueia_leitura_preserva_4_itens')
 login('campo_b_demo');before=raw();assert hashlib.sha256(json.dumps(before,sort_keys=True).encode()).hexdigest()==J['contas']['b']['cifra_sha256'];save('troca_real_codigo_sem_alterar_4_cifras_do_predecessor')
 p.evaluate("navigator.serviceWorker.getRegistration().then(async r=>{await r.update();})");p.wait_for_function("caches.keys().then(x=>x.includes('coopema-estaticos-v6'))");p.reload();p.wait_for_function('window.CoopemaFila!==undefined');regs=p.evaluate('navigator.serviceWorker.getRegistrations().then(r=>r.map(x=>({scope:x.scope,url:x.active.scriptURL})))');assert len(regs)==1;save('worker_unico_atualizado_mesma_origem',regs)
 items=p.evaluate('CoopemaFila.itens()');assert {x['chave'] for x in items}==set(J['contas']['b']['chaves']);assert all('PENDENTE A' not in str(x) for x in items);save('B_le_somente_proprios_2_itens')
 ras=p.evaluate("CoopemaNucleo.todos('rascunhos').then(x=>x.map(r=>({id:r.id,texto:JSON.stringify(r.valor),foto:!!(r.valor&&r.valor.blob)})))");assert not any('RASCUNHO PRIVADO A' in x['texto'] for x in ras);assert any('RASCUNHO PRIVADO B' in x['texto'] for x in ras);assert any(x['foto'] for x in ras);save('B_nao_le_rascunho_foto_de_A_recupera_proprios')
 cross=p.evaluate("async owner=>{const d=await CoopemaNucleo.abrir();const all=await new Promise(ok=>{const q=d.transaction('fila').objectStore('fila').getAll();q.onsuccess=()=>ok(q.result)});d.close();const r=all.find(x=>x.owner===owner);try{await CoopemaNucleo.decifrar(r,await CoopemaNucleo.contexto(),'fila|'+r.pk);return false}catch(e){return true}}",J['contas']['a']['identity']['owner']);assert cross;save('B_nao_decifra_cifra_de_A')
 token=c.request.get(O+'/api/v1/contexto/').json()['csrf'];a=J['contas']['a'];r=c.request.post(O+'/portal/caderno/campo/enviar/',form={'chave':a['chaves'][0],'acao':'ocorrencia','ciclo':str(F['atualizacao']['a']['ciclo'])},headers={'X-CSRFToken':token,'X-Coopema-Offline-Owner':a['identity']['owner'],'X-Coopema-Offline-Prova':a['identity']['prova']});assert r.status==403;assert len(raw())==4;save('envio_forcado_identidade_prova_A_sessao_B_403_sem_consumo')
 assert p.evaluate('CoopemaNucleo.legadoPendente()');save('legado_sem_autor_preservado_bloqueia_nova_captura')
 login('campo_a_demo');assert {x['chave'] for x in p.evaluate('CoopemaFila.itens()')}==set(a['chaves']);save('A_recupera_fila_original_2_itens')
 p.goto(O+f'/app/trator/trator/servicos/{F["atualizacao"]["a"]["servico"]}/executar/');p.locator('.etapa-form[data-etapa=inicio]').wait_for(state='visible');expect(p.locator('.etapa-form[data-etapa=inicio] [name=observacoes]')).to_have_value('RASCUNHO PRIVADO A F07');p.wait_for_function("document.querySelector('.etapa-form[data-etapa=inicio] .foto-texto').textContent.includes('guardada')");save('Next_recupera_rascunho_e_foto_nativos_de_A')
 c.set_offline(True);p.reload();p.locator('.etapa-form[data-etapa=inicio]').wait_for(state='visible');expect(p.locator('.etapa-form[data-etapa=inicio] [name=observacoes]')).to_have_value('RASCUNHO PRIVADO A F07');assert len(p.evaluate('CoopemaFila.itens()'))==2;save('Next_reabre_tela_e_rascunho_offline_mesma_aba')
 c.set_offline(False);r=p.evaluate('CoopemaFila.enviarTudo()');assert len(p.evaluate('CoopemaFila.itens()'))==2;assert not any(x.get('erro') for x in p.evaluate('CoopemaFila.itens()'));save('retry_503_texto_preserva_fila_sem_erro_permanente',r)
 c.close()
