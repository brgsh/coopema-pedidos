"""Recover exactly the pending photo/UUID from the crashed Chromium renderer, without clearing storage."""
from pathlib import Path
import json,sqlite3
from navegador_campo import aguardar_fila
from playwright.sync_api import sync_playwright
B=Path(__file__).resolve().parents[2];R=B/'runtime';O='http://127.0.0.1:19800';S=json.loads((R/'ensaio-complementar-lote07.json').read_text());(R/'pausar-envios').touch();out={}
with sync_playwright() as w:
 c=w.chromium.launch_persistent_context(str(R/'perfil-jornada-lote07'),headless=True,locale='pt-BR');c.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort());p=c.new_page();c.set_offline(True);p.goto(O+f'/app/trator/trator/servicos/{S["servico_crash"]}/executar/');p.get_by_text('Sem internet. Abra esta conta',exact=False).wait_for();out['reinicio_offline_exige_login_online_sem_apagar']=True
 c.set_offline(False);p.goto(O+'/app/');p.wait_for_function("document.querySelector('[name=username]')||document.querySelector('.account')")
 if p.locator('.account').count():p.get_by_role('button',name='Sair',exact=True).click();p.get_by_label('Usuário',exact=True).wait_for()
 p.get_by_label('Usuário',exact=True).fill('campo_a_demo');p.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_role('button',name='Entrar',exact=True).click();p.locator('.account').wait_for();p.wait_for_function('window.CoopemaFila!==undefined');p.evaluate('CoopemaFila.enviarTudo()');items=p.evaluate('CoopemaFila.itens()');assert len(items)==1 and items[0]['chave']==S['chave_crash'];assert p.evaluate("CoopemaFila.itens().then(x=>x[0].campos.some(c=>c.blob&&c.blob.size>0))");out['mesma_chave_foto_apos_crash_login']=True
 p.evaluate("""()=>{const f=fetch;window.fetch=(i,o)=>{if(o?.method==='POST'&&String(i).includes('/enviar/'))o.headers={...o.headers,'X-Coopema-Ensaio':'F07-ENVIO-CONTROLADO'};return f(i,o)}}""");r=p.evaluate('CoopemaFila.enviarTudo()');assert not r['problema'],r;assert len(p.evaluate('CoopemaFila.itens()'))==0
 with sqlite3.connect(R/'temp/staging.sqlite3') as d:rows=d.execute('select r.usuario_id,r.foto_trator,r.checklist from trator_registro r where chave=?',(S['chave_crash'],)).fetchall()
 assert len(rows)==1 and rows[0][1] and 'CHECKLIST F07' in rows[0][2];out.update(registro_unico=True,usuario=rows[0][0],snapshot_checklist_preservado=True,foto_arquivo_preservado=(R/'midia'/rows[0][1]).is_file(),navegador=c.browser.version,limite='Crash do renderizador Chromium; sem prova de encerramento pelo sistema operacional de um telefone.');assert out['foto_arquivo_preservado'];(B/'evidencias/recuperacao-crash-lote07.json').write_text(json.dumps(out,ensure_ascii=False,indent=2));print(json.dumps(out));c.close()
