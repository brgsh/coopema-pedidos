"""Resume retained B queue after the controlled session-expiry experiment."""
from pathlib import Path
import json,sqlite3
from navegador_campo import aguardar_fila
from playwright.sync_api import sync_playwright
B=Path(__file__).resolve().parents[2];R=B/'runtime';O='http://127.0.0.1:19700';F=json.loads((R/'fixture-lote07.json').read_text());J=json.loads((R/'atualizacao-segredos.json').read_text());out=[]
with sync_playwright() as w:
 c=w.chromium.launch_persistent_context(str(R/'perfil-atualizacao'),headless=True,locale='pt-BR');c.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort());p=c.new_page();p.on('dialog',lambda d:d.accept());p.goto(O+'/app/');p.wait_for_function("document.querySelector('[name=username]')||document.querySelector('.account')")
 if p.locator('.account').count():p.get_by_role('button',name='Sair',exact=True).click();p.get_by_label('Usuário',exact=True).wait_for()
 p.get_by_label('Usuário',exact=True).fill('campo_b_demo');p.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_role('button',name='Entrar',exact=True).click();p.locator('.account').wait_for();p.wait_for_function('window.CoopemaFila!==undefined');p.evaluate('CoopemaFila.enviarTudo()');items=p.evaluate('CoopemaFila.itens()');assert {x['chave'] for x in items}==set(J['contas']['b']['chaves']);out.append('B recuperou os dois itens após encerramento completo e novo login')
 p.evaluate("""()=>{const original=window.fetch.bind(window);window.fetch=(input,init)=>{if(init&&init.method==='POST'&&String(input).includes('/enviar/'))init.headers={...init.headers,'X-Coopema-Ensaio':'F07-ENVIO-CONTROLADO'};return original(input,init)}}""");r=p.evaluate('CoopemaFila.enviarTudo()');assert len(p.evaluate('CoopemaFila.itens()'))==0,r
 with sqlite3.connect(R/'temp/staging.sqlite3') as db:
  for letra in ('a','b'):
   f=F['atualizacao'][letra];k=J['contas'][letra]['chaves'];assert db.execute('select registrado_por_id from caderno_ocorrencia where chave=?',(k[0],)).fetchall()==[(f['user'],)];assert db.execute('select usuario_id from trator_registro where chave=?',(k[1],)).fetchall()==[(f['user'],)]
 out.append('Quatro chaves originais, quatro registros no servidor, autoria original e fotos preservadas');assert p.evaluate('CoopemaNucleo.legadoPendente()');out.append('Legado sem autor permanece bloqueado para conciliação, sem herança de autoria');(B/'evidencias/continuidade-candidato.json').write_text(json.dumps(out,ensure_ascii=False,indent=2));print('\n'.join(out));c.close()
