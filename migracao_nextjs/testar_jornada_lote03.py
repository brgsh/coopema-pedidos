"""Real Chromium, native requests/forms, fake-only accounts and sources."""
from pathlib import Path
import json,re,sqlite3,hashlib,time,sys,io,zlib,base64
from playwright.sync_api import sync_playwright,expect
sys.path.append('/opt/coopema-pedidos/.venv/lib/python3.14/site-packages')
from openpyxl import load_workbook
B=Path(__file__).resolve().parents[2];R=B/'runtime';O='http://127.0.0.1:19900';F=json.loads((R/'fixture-lote03.json').read_text())
ledger=R/'ensaio-lote03.json';S=json.loads(ledger.read_text()) if ledger.exists() else {'etapas':[]}
def salvar():ledger.write_text(json.dumps(S,ensure_ascii=False,indent=2))
def etapa(n,fn):
 if n not in S['etapas']:fn();S['etapas'].append(n);salvar();print('PASSOU: '+n,flush=True)
def pdf_conteudo(data):
 streams=[]
 for m in re.finditer(rb'\bstream\r?\n(.*?)endstream',data,re.S):
  d=m.group(1).strip();head=data[max(0,m.start()-500):m.start()];head=head[head.rfind(b'obj'):] if b'obj' in head else head
  if b'ASCII85Decode' in head:d=base64.a85decode(d,adobe=True)
  if b'FlateDecode' in head:d=zlib.decompress(d)
  streams.append(d)
 return (len(re.findall(rb'/Type\s*/Page\b',data)),streams)
def xlsx_celulas(data):
 w=load_workbook(io.BytesIO(data));return {s.title:[tuple(c.value for c in row) for row in s] for s in w}
with sync_playwright() as pw:
 b=pw.chromium.launch();c=b.new_context(locale='pt-BR',timezone_id='America/Sao_Paulo',viewport={'width':1440,'height':1000});c.set_default_timeout(30000)
 c.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort())
 c.add_init_script("""(()=>{const original=fetch;window.fetch=async(...args)=>{const r=await original(...args);if(String(args[0]).includes('/api/v1/pedidos/')&&args[1]?.method==='POST')sessionStorage.setItem('ensaio-resposta',JSON.stringify({status:r.status,json:await r.clone().json()}));return r;};})()""")
 p=c.new_page();errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
 def abrir(path):
  p.goto(O+'/app/pedidos/'+path);p.wait_for_function("document.querySelector('.pedidos-form') || document.querySelector('.task-section') || document.querySelector('.alert[role=alert]') || Array.from(document.querySelectorAll('main h2')).some(e=>e.textContent.includes('Consultar acesso'))")
 def login(user,senha='Ensaio-ficticio-2026!'):
  p.goto(O+'/app/');p.wait_for_function("document.querySelector('.account') || document.querySelector('[name=username]')")
  if p.locator('.account').count():
   if p.locator('.account strong').inner_text()==user:return
   p.get_by_role('button',name='Sair',exact=True).click();p.get_by_label('Usuário',exact=True).wait_for()
  p.get_by_label('Usuário',exact=True).fill(user);p.get_by_label('Senha',exact=True).fill(senha);p.get_by_role('button',name='Entrar',exact=True).click()
  if user=='escola_b_demo' and 'senha_b' not in S:
   p.wait_for_url('**/app/senha/');p.get_by_label('Senha atual',exact=True).fill(senha);p.get_by_label('Nova senha',exact=True).fill('Ensaio-ficticio-2026-Novo!');p.get_by_label('Repita a nova senha',exact=True).fill('Ensaio-ficticio-2026-Novo!');p.get_by_role('button',name='Salvar senha',exact=True).click();S['senha_b']='Ensaio-ficticio-2026-Novo!';salvar()
  expect(p.locator('.account')).to_be_visible()
 def ler(path):
  r=c.request.get(O+'/api/v1/pedidos/'+path);assert r.status==200,(path,r.status,r.text()[:500]);return r.json()
 def resposta_post():
  for _ in range(50):
   try:
    r=p.evaluate("JSON.parse(sessionStorage.getItem('ensaio-resposta'))")
    if r:return r
   except Exception:pass
   p.wait_for_timeout(100)
  raise AssertionError('Resposta do POST não capturada.')
 def agir(titulo,values=None,files=None,esperado=200):
  sec=p.locator('section.pedidos-form').filter(has=p.locator('h2',has_text=re.compile('^'+re.escape(titulo)+'$'))).first;expect(sec).to_be_attached()
  details=sec.locator('xpath=ancestor::details[1]')
  if details.count() and details.get_attribute('open') is None:details.locator('summary').first.click()
  for label,v in (values or {}).items():
   el=sec.get_by_label(label,exact=True)
   if el.evaluate('e=>e.type')=='checkbox':el.set_checked(bool(v))
   elif el.evaluate('e=>e.tagName')=='SELECT':el.select_option(str(v))
   else:el.fill(str(v))
  for label,name in (files or {}).items():sec.get_by_label(label,exact=True).set_input_files(str(R/'fontes-lote03'/name))
  p.evaluate("sessionStorage.removeItem('ensaio-resposta')")
  with p.expect_response(lambda r:'/api/v1/pedidos/' in r.url and r.request.method=='POST'):
   sec.locator('form button').click();dialog=p.get_by_role('dialog')
   if dialog.is_visible():dialog.get_by_role('button',name='Confirmar ação',exact=True).click()
  r=resposta_post();assert r['status']==esperado,(titulo,r)
  if esperado>=400:expect(sec.get_by_role('alert')).to_be_focused()
  return r['json']
 def paridade_pdf(api,old,nome):
  a=c.request.get(O+api);d=c.request.get(O+old);assert a.status==d.status==200
  assert a.body().startswith(b'%PDF');assert pdf_conteudo(a.body())==pdf_conteudo(d.body()),nome
  (B/'evidencias'/nome).write_bytes(a.body())
  return {'comparacao':'páginas e todos os streams do renderizador iguais; metadados variáveis excluídos','paginas':pdf_conteudo(a.body())[0],'sha256':hashlib.sha256(a.body()).hexdigest()}
 login('escola_a_demo')
 def a_pedir():
  abrir('escola/');d=ler('escola/');assert d['linhas'][0]['disponivel']=='9.00';assert d['linhas'][0]['preco_centavos']==366
  agir('Enviar pedido da semana',{'Quantidade: ALFACE':'2,5'},{'Arquivo da AF':'invalido.exe'},422)
  assert ler('escola/')['pedido'] is None
  r=agir('Enviar pedido da semana',{'Quantidade: ALFACE':'2,5','Nº da AF':'AF-A-FICTICIA'},{'Arquivo da AF':'AF-FICTICIA.pdf'})
  S['pedido_a']=r['pedido']['id'];salvar();p.wait_for_url('**/app/pedidos/pedidos/**');expect(p.get_by_role('heading',name=re.compile('Pedido #'))).to_be_visible();assert ler('pedidos/'+str(S['pedido_a'])+'/')['pedido']['total_centavos']==915
 etapa('escola_A_pedido_com_af_upload_invalido_nao_grava',a_pedir)
 def docs_a():
  pk=S['pedido_a'];S['pdf_a']=paridade_pdf('/api/v1/pedidos/pedidos/'+str(pk)+'/comprovante.pdf','/recibo/'+str(pk)+'/pdf/','comprovante-pedido-A-FICTICIO.pdf')
  for new,old in [('/api/v1/pedidos/pedidos/'+str(pk)+'/af/arquivo/','/pedido/'+str(pk)+'/af/arquivo/'),('/api/v1/pedidos/contratos/'+str(F['escolas']['a']['contrato'])+'/arquivo/','/contrato/'+str(F['escolas']['a']['contrato'])+'/arquivo/')]:
   a=c.request.get(O+new);d=c.request.get(O+old);assert a.status==d.status==200 and a.body()==d.body()
  for path in ('pedidos/999999/','contratos/'+str(F['escolas']['b']['contrato'])+'/arquivo/'):
   assert c.request.get(O+'/api/v1/pedidos/'+path).status==404
 etapa('comprovante_af_contrato_comparados_e_anexo_outra_escola_negado',docs_a)
 def reenvio_a():
  abrir('escola/');expect(p.get_by_label('Quantidade: ALFACE',exact=True)).to_have_value('2.50')
  r=agir('Enviar pedido da semana',{'Quantidade: ALFACE':'3'});assert r['pedido']['id']==S['pedido_a'] and not r['criado']
  assert r['pedido']['total_centavos']==1098
 etapa('reabertura_do_ativo_e_reenvio_mesmo_id_preco_total',reenvio_a)
 def cancelar_a():
  abrir('pedidos/'+str(S['pedido_a'])+'/');agir('Cancelar pedido',{'Motivo do cancelamento':'curto'},esperado=422)
  agir('Cancelar pedido',{'Motivo do cancelamento':'Cancelamento fictício solicitado pela escola A'})
  d=ler('escola/');assert d['pedido'] is None and d['linhas'][0]['disponivel']=='9.00'
  abrir('escola/');r=agir('Enviar pedido da semana',{'Quantidade: ALFACE':'2'});S['novo_a']=r['pedido']['id'];salvar();assert r['criado'] and S['novo_a']!=S['pedido_a']
 etapa('cancelamento_escola_devolve_saldo_novo_envio_novo_id',cancelar_a)
 def escola_b():
  login('escola_b_demo',S.get('senha_b','Ensaio-ficticio-2026!'));abrir('escola/')
  assert 'Escola A FICTÍCIA' not in p.locator('body').inner_text()
  agir('Enviar pedido da semana',{'Quantidade: ALFACE':'5'},esperado=422)
  r=agir('Enviar pedido da semana',{'Quantidade: ALFACE':'3'});S['pedido_b']=r['pedido']['id'];salvar()
  for suffix in ('/','/comprovante.pdf','/af/arquivo/'):
   assert c.request.get(O+'/api/v1/pedidos/pedidos/'+str(S['novo_a'])+suffix).status==404
  csrf=ler_contexto()['csrf']
  tamper=c.request.post(O+'/api/v1/pedidos/pedidos/'+str(S['novo_a'])+'/',form={'acao':'cancelar','motivo':'Objeto de outra escola fictícia'},headers={'X-CSRFToken':csrf});assert tamper.status==404
  abrir('escola/historico/');expect(p.get_by_role('heading',name='Pedidos encontrados')).to_be_visible();assert 'Escola A FICTÍCIA' not in p.locator('body').inner_text()
  p.screenshot(path=str(B/'evidencias/escola-B-desktop.png'),full_page=True)
  abrir('equipe/');expect(p.locator('.alert[role=alert]')).to_contain_text('Seu perfil não permite')
 def ler_contexto():
  r=c.request.get(O+'/api/v1/contexto/');assert r.status==200;return r.json()
 etapa('escola_B_troca_senha_limite_isolamento_url_post_download_cache',escola_b)
 def equipe():
  login('equipe_demo');abrir('equipe/');expect(p.get_by_role('heading',name='Produtos para separar')).to_be_visible()
  abrir('equipe/clientes/'+str(F['escolas']['b']['cliente'])+'/pedido/')
  r=agir('Enviar pedido da semana',{'Quantidade: ALFACE':'2'});assert r['pedido']['id']==S['pedido_b']
  abrir('pedidos/'+str(S['pedido_b'])+'/');agir('Salvar AF do pedido',{'Nº da AF':'AF-EQUIPE-FICTICIA'},{'Arquivo da AF':'AF-FICTICIA.pdf'})
  abrir('pedidos/'+str(S['pedido_b'])+'/');agir('Cancelar pedido',{'Motivo do cancelamento':'Cancelamento administrativo fictício para validação'})
  d=ler('pedidos/'+str(S['pedido_b'])+'/');assert d['pedido']['status']=='cancelado' and d['pedido']['cancelado_por']=='equipe_demo'
  assert d['pedido']['historico'][0]['autor']=='equipe_demo'
 etapa('equipe_em_nome_da_escola_af_cancelamento_autoria',equipe)
 def exportar():
  login('equipe_demo')
  for scope in ('equipe/relatorio.xlsx?entrega=2026-11-16','equipe/clientes/'+str(F['escolas']['a']['cliente'])+'/relatorio.xlsx'):
   old='/relatorio/geral/?entrega=2026-11-16' if 'clientes' not in scope else '/admin-clientes/'+str(F['escolas']['a']['cliente'])+'/relatorio/'
   a=c.request.get(O+'/api/v1/pedidos/'+scope);d=c.request.get(O+old);assert a.status==d.status==200;assert xlsx_celulas(a.body())==xlsx_celulas(d.body())
   (B/'evidencias'/('relatorio-escola-A-FICTICIO.xlsx' if 'clientes' in scope else 'relatorio-equipe-FICTICIO.xlsx')).write_bytes(a.body())
  S['guias']=[]
  for vias in (1,2):S['guias'].append(paridade_pdf('/api/v1/pedidos/equipe/guias.pdf?entrega=2026-11-16&vias='+str(vias),'/guias/?entrega=2026-11-16&vias='+str(vias),'guias-FICTICIAS-'+str(vias)+'-via.pdf'))
  abrir('equipe/?entrega=2027-01-04&estado=ativo');expect(p.get_by_text('Sem registros neste contexto.',exact=True).first).to_be_visible()
  vazio=c.request.get(O+'/api/v1/pedidos/equipe/guias.pdf?entrega=2027-01-04',headers={'Accept':'text/html'});assert vazio.status==422 and 'text/html' in vazio.headers['content-type'] and 'Voltar' in vazio.text()
 etapa('equipe_exportacoes_xlsx_semantica_guias_1_2_vias_filtro_vazio',exportar)
 def cadastros():
  login('equipe_demo');abrir('cadastros/clientes/'+str(F['escolas']['a']['cliente'])+'/');agir('Editar Escolas e unidades',{'Telefone/WhatsApp':'(00) 00000-0000'})
  if 'produto_novo' not in S:
   abrir('cadastros/produtos/');r=agir('Criar Produtos',{'Nome':'LEGUME LOTE03 FICTICIO','Unidade':'un','Preço padrão':'2,50','Ativo':True});S['produto_novo']=r['objeto']['id'];salvar()
  login('gestor_demo')
  if 'equipe_nova' not in S:
   abrir('cadastros/equipe/');r=agir('Criar Equipe e acesso',{'Nome':'Equipe Lote03 FICTICIA','Usuário (login)':'equipe-lote03','Senha':'Ensaio-ficticio-2026!','Perfil ou cargo':'administrativo'});S['equipe_nova']=r['objeto']['id'];salvar()
  else:
   abrir('cadastros/equipe/'+str(S['equipe_nova'])+'/');agir('Gerar nova senha')
  abrir('credenciais/');p.get_by_role('button',name='Abrir acesso gerado',exact=True).click();expect(p.get_by_text('equipe-lote03',exact=True).first).to_be_visible()
  p.get_by_role('button',name='Abrir acesso gerado',exact=True).click();expect(p.get_by_text('Nenhum acesso pendente nesta sessão.',exact=True)).to_be_visible()
  abrir('auditoria/');expect(p.get_by_role('heading',name='Alterações, responsáveis e motivos')).to_be_visible()
 etapa('cadastros_nativos_cliente_produto_equipe_credenciais_uma_vez_auditoria',cadastros)
 def negados():
  login('operador_demo');abrir('equipe/');expect(p.locator('.alert[role=alert]')).to_contain_text('Seu perfil não permite')
  login('consulta_demo');abrir('auditoria/');expect(p.get_by_role('heading',name='Alterações, responsáveis e motivos')).to_be_visible()
  abrir('equipe/');expect(p.locator('.alert[role=alert]')).to_contain_text('Seu perfil não permite')
  c.clear_cookies();p.reload();expect(p.get_by_label('Usuário',exact=True)).to_be_visible()
 etapa('operador_negado_conselho_auditoria_sem_pedidos_sessao_expirada',negados)
 assert not errors,errors
 out={'dados':'EXCLUSIVAMENTE FICTÍCIOS','navegador':b.version,'origem':O,'calendario_ensaio':F['calendario'],'etapas':S['etapas'],'pedido_escola_a_cancelado':S['pedido_a'],'pedido_escola_a_novo':S['novo_a'],'pedido_escola_b_cancelado_equipe':S['pedido_b'],'pdf':S['pdf_a'],'guias':S['guias'],'erros_pagina':errors,'SEFAZ_real':0}
 (B/'evidencias/jornada-lote03.json').write_text(json.dumps(out,ensure_ascii=False,indent=2));print(json.dumps(out,ensure_ascii=False));c.close();b.close()
