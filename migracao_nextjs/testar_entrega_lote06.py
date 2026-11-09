"""Read-only final browser inspection, protected downloads and predecessor document hashes."""
from pathlib import Path
import json,hashlib,re,sqlite3
from playwright.sync_api import sync_playwright,expect
B=Path(__file__).resolve().parents[2];R=B/'runtime';O='http://127.0.0.1:19600';F=json.loads((R/'fixture-lote06.json').read_text());S=json.loads((R/'ensaio-lote06.json').read_text());N=json.loads((R/'ensaio-lote05.json').read_text());proof={}
with sync_playwright() as w:
 b=w.chromium.launch();c=b.new_context(locale='pt-BR',timezone_id='America/Sao_Paulo');c.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort());p=c.new_page()
 def login(u):
  c.clear_cookies();p.goto(O+'/app/login/');p.get_by_label('Usuário',exact=True).fill(u);p.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_role('button',name='Entrar',exact=True).click();p.locator('.account').wait_for()
 def api(m,path):
  r=c.request.get(O+'/api/v1/'+m+'/'+path);assert r.status==200;(r.json());return r.json()
 def file(path):
  r=c.request.get(O+path);assert r.status==200 and 'no-store' in r.headers['cache-control'];return hashlib.sha256(r.body()).hexdigest()
 login('secretaria_f06');p.goto(O+f'/app/cooperados/capital/{F["capital"]["restituicao"]}/');expect(p.get_by_role('heading',name='Capital a restituir',exact=True)).to_be_visible();sec=p.locator('section.task-section').filter(has=p.get_by_role('heading',name='Capital a restituir',exact=True));expect(sec).to_contain_text(re.compile(r'R\$\s*75,00'));assert '7500' not in p.locator('main').text_content();proof['capital_formato_moeda_sem_centavos_crus']=True
 p.goto(O+'/app/cooperados/setores/');expect(p.locator('main')).to_contain_text('SETOR F06 FICTICIO');proof['lista_setores_visivel']=True
 en=api('assembleias',f'assembleias/{S["encontro"]}/');version=next(x['url'] for x in en['links'] if '/versoes/' in x['url']);p.goto(O+version);expect(p.get_by_role('heading',name='Versão registrada da ata',exact=True)).to_be_visible();assert not p.locator('details.task-operation').count();proof['versao_ata_consulta_autenticada']=True
 doc=file(f'/api/v1/assembleias/assembleias/{S["encontro"]}/ata-assinada/');assert doc==S['ata_assinada_sha256'];proof['ata_hash_preservado']=doc
 for v in en['arquivos']:
  if 'Versão arquivada' in v['titulo']:assert file(v['url'])==doc
 proof['versoes_arquivo_por_encontro_conferidas']=True
 login('produtor_a_f04');assert file(f'/api/v1/cooperados/cooperados/documentos/{F["documentos"]["a"]}/arquivo/')==S['documento_original_sha256'];proof['documento_substituido_titular_preservado']=True
 avisos=api('atendimento','avisos/');private=next(x for x in avisos['arquivos'] if 'PRIVADO A' in x['titulo']);proof['anexo_aviso_titular_sha256']=file(private['url'])
 login('produtor_b_f04');m=api('atendimento',f'minhas-solicitacoes/{F["chamado_b"]}/');proof['anexo_mensagem_titular_sha256']=file(m['arquivos'][0]['url']);assert c.request.get(O+private['url']).status==404
 login('gestor_demo');assert file(f'/api/v1/fiscal/notas/{N["nota"]}/xml/')==N['xml_autorizado_sha256'];proof['xml_lote05_pos_composicao_preservado']=True
 proof.update({'origem':O,'navegador':b.version,'mutacoes_negocio':0,'limite':'GET nativo do Atendimento pode marcar indicador de novidade; downloads e capital não geram movimentos.'});(B/'evidencias/inspecao-entrega-final.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2));print(json.dumps(proof,ensure_ascii=False));b.close()
