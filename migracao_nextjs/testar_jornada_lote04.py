"""Live Chromium full journeys, all mutations through the actual Next forms."""
from pathlib import Path
import json,re,sqlite3,hashlib
from decimal import Decimal as D
from playwright.sync_api import sync_playwright,expect
B=Path(__file__).resolve().parents[2];R=B/'runtime';O='http://127.0.0.1:19800';F=json.loads((R/'fixture-lote04.json').read_text());Q='?entrega='+F['data']+'&programa='+str(F['programa'])
def saldo_anterior_f05():
 f=R/'fixture-lote05.json'
 if not f.exists():return D(0)
 extra=json.loads(f.read_text())
 with sqlite3.connect('file:'+str(R/'temp/staging.sqlite3')+'?mode=ro',uri=True) as db:row=db.execute('select cooperado_id,tipo,valor from fornecimentos_lancamento where id=?',(extra['repasse'],)).fetchone()
 if row and row[0]==F['cooperados']['a']['cooperado']:
  assert row[1]=='repasse';return -D(str(row[2]))
 return D(0)
ANTERIOR=saldo_anterior_f05()
f07=R/'ensaio-lote07.json'
if f07.exists():
 extra=json.loads(f07.read_text())
 if extra.get('lancamento'):
  with sqlite3.connect('file:'+str(R/'temp/staging.sqlite3')+'?mode=ro',uri=True) as db:row=db.execute('select tipo,valor from fornecimentos_lancamento where id=?',(extra['lancamento'],)).fetchone()
  assert row[0]=='desconto';ANTERIOR-=D(str(row[1]))
file=R/'ensaio-lote04.json';S=json.loads(file.read_text()) if file.exists() else {'etapas':[]}
def salvar():file.write_text(json.dumps(S,ensure_ascii=False,indent=2))
def etapa(n,fn):
 if n not in S['etapas']:fn();S['etapas'].append(n);salvar();print('PASSOU: '+n,flush=True)
def quantidade_snapshot():
 with sqlite3.connect('file:'+str(R/'temp/staging.sqlite3')+'?mode=ro',uri=True) as d:return d.execute('SELECT count(*) FROM fornecimentos_fornecimento').fetchone()[0]
with sync_playwright() as pw:
 browser=pw.chromium.launch();c=browser.new_context(locale='pt-BR',timezone_id='America/Sao_Paulo',viewport={'width':1440,'height':1000});c.set_default_timeout(30000)
 c.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort())
 c.add_init_script("""(()=>{const original=fetch;window.fetch=async(...args)=>{const r=await original(...args);if(String(args[0]).includes('/api/v1/fornecimentos/')&&args[1]?.method==='POST')sessionStorage.setItem('ensaio-resposta',JSON.stringify({status:r.status,json:await r.clone().json()}));return r;};})()""")
 p=c.new_page();erros=[];p.on('pageerror',lambda e:erros.append(str(e)))
 def login(user):
  p.goto(O+'/app/');p.wait_for_function("document.querySelector('.account')||document.querySelector('[name=username]')")
  if p.locator('.account').count():p.get_by_role('button',name='Sair',exact=True).click();p.get_by_label('Usuário',exact=True).wait_for()
  p.get_by_label('Usuário',exact=True).fill(user);p.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_role('button',name='Entrar',exact=True).click();expect(p.locator('.account')).to_be_visible()
 def abrir(path,query=''):
  p.goto(O+'/app/fornecimentos/'+path+query);p.wait_for_function("document.querySelector('main .task-section')||document.querySelector('main .alert[role=alert]')")
 def ler(path):
  r=c.request.get(O+'/api/v1/fornecimentos/'+path);assert r.status==200,(path,r.status,r.text()[:500]);return r.json()
 def resposta():
  for _ in range(50):
   try:
    d=p.evaluate("JSON.parse(sessionStorage.getItem('ensaio-resposta'))")
    if d:return d
   except Exception:pass
   p.wait_for_timeout(100)
  raise AssertionError('Resposta original não capturada.')
 def agir(titulo,valores=None,files=None,status=200):
  sec=p.locator('section.pedidos-form').filter(has=p.locator('h2',has_text=re.compile('^'+re.escape(titulo)+'$'))).first;expect(sec).to_be_attached();det=sec.locator('xpath=ancestor::details[1]')
  if det.count() and det.get_attribute('open') is None:det.locator('summary').first.click()
  for label,value in (valores or {}).items():
   el=sec.get_by_label(label,exact=True)
   if el.evaluate('e=>e.tagName')=='SELECT':el.select_option([str(x) for x in value] if isinstance(value,list) else str(value))
   elif el.evaluate('e=>e.type')=='checkbox':el.set_checked(bool(value))
   else:el.fill(str(value))
  for label,name in (files or {}).items():sec.get_by_label(label,exact=True).set_input_files(str(R/'fontes-lote04'/name))
  p.evaluate("sessionStorage.removeItem('ensaio-resposta')")
  with p.expect_response(lambda r:'/api/v1/fornecimentos/' in r.url and r.request.method=='POST'):
   sec.locator('form button').click();dlg=p.get_by_role('dialog')
   if dlg.is_visible():dlg.get_by_role('button',name='Confirmar ação',exact=True).click()
  r=resposta();assert r['status']==status,(titulo,r)
  if status>=400:expect(sec.locator('.alert[role=alert]')).to_be_focused()
  return r['json']
 def row_fornecedor(co,origem='pedidos'):
  d=ler('distribuir/'+Q)
  return next(x for x in d['tabelas'][1]['linhas'] if x['cooperado_id']==co and x['origem']==origem)
 def csrf():return c.request.get(O+'/api/v1/contexto/').json()['csrf']
 def equipe_previa_rateio():
  login('equipe_demo');before=quantidade_snapshot();abrir('distribuir/',Q);d=ler('distribuir/'+Q);linha=d['tabelas'][0]['linhas'][0]
  assert linha['pedido']=='12.00' and linha['unidade']=='kg' and linha['fontes_escolas'][0]['pedido_id']==F['pedido'] and linha['fontes_empenhos'][0]['empenho__numero']=='EMP-F04-FICTICIO'
  old=c.request.get(O+'/legado/fornecimentos/distribuir/'+Q);assert old.status==200 and b'LEGUME F04 FICTICIO' in old.body();assert quantidade_snapshot()==before
  t=d['acoes'][0]['campos'][0]['valor'];agir('Aplicar rateio revisado')
  S['a']=row_fornecedor(F['cooperados']['a']['cooperado'])['id'];S['b']=row_fornecedor(F['cooperados']['b']['cooperado'])['id'];salvar()
  again=c.request.post(O+'/api/v1/fornecimentos/distribuir/'+Q,form={'acao':'aplicar','preparacao':t,f'q_{F["produto"]}_{F["cooperados"]["a"]["cooperado"]}':'6',f'q_{F["produto"]}_{F["cooperados"]["b"]["cooperado"]}':'6'},headers={'X-CSRFToken':csrf()});assert again.status==422
  assert quantidade_snapshot()==before+2
 etapa('equipe_demanda_origens_previa_sem_escrita_rateio_reenvio_bloqueado',equipe_previa_rateio)
 def b_ajuste():
  login('produtor_b_f04');abrir('meus/');assert 'Produtor A F04 FICTICIO' not in p.locator('body').inner_text()
  abrir('detalhe/'+str(S['b'])+'/');agir('Propor ajuste',{'Quantidade proposta':'5','Justificativa do ajuste':'Disponibilidade fictícia de cinco quilos para esta entrega'})
  login('equipe_demo');abrir('detalhe/'+str(S['b'])+'/');agir('Aprovar ajuste proposto')
  d=ler('detalhe/'+str(S['b'])+'/');assert d['blocos'][0]['dados']['quantidade_confirmada']=='5.00'
 etapa('cooperado_B_ajusta_equipe_aprova_quantidade_e_autoria',b_ajuste)
 def avulsa_recusa():
  login('equipe_demo');abrir('distribuir/',Q)
  r=agir('Atribuir fornecimento',{'Cooperado':F['cooperados']['b']['cooperado'],'Produto':F['produto'],'Quantidade':'1','Programa':F['programa'],'Demanda':'avulsa','Entrega':F['data']})
  S['avulsa']=row_fornecedor(F['cooperados']['b']['cooperado'],'avulsa')['id'];salvar()
  login('produtor_b_f04');abrir('detalhe/'+str(S['avulsa'])+'/');agir('Recusar fornecimento',{'Justificativa da recusa':'Recusa inteiramente fictícia para demonstrar indisponibilidade'})
  assert ler('detalhe/'+str(S['avulsa'])+'/')['blocos'][0]['dados']['status']=='recusado'
 etapa('atribuicao_avulsa_explicita_recusa_pelo_titular',avulsa_recusa)
 def confirmar_entregar():
  login('produtor_a_f04');abrir('detalhe/'+str(S['a'])+'/');agir('Confirmar fornecimento')
  login('equipe_demo');abrir('detalhe/'+str(S['a'])+'/');agir('Registrar entrega',{'Quantidade entregue':'4','Observação da entrega':'Entrega parcial inteiramente fictícia: quatro de seis quilos'})
  abrir('detalhe/'+str(S['a'])+'/');agir('Conferir entrega',{'Quantidade aceita':'4'})
  f=ler('detalhe/'+str(S['a'])+'/')['blocos'][0]['dados'];assert f['status']=='conferido' and f['parcial'] and f['bruto_centavos']==4000 and f['liquido_centavos']==3600
  S['bruto']=4000;S['liquido']=3600;salvar()
 etapa('cooperado_A_confirma_equipe_entrega_parcial_conferencia_valores',confirmar_entregar)
 def nota_a():
  login('produtor_a_f04');abrir('minhas-notas/')
  agir('Enviar nota do produtor',{'Número':'NF-A-F04-FICTICIA','Data de emissão':F['data'],'Valor total':'40','Fornecimentos':[S['a']]},{'Arquivo da nota':'invalido.exe'},422)
  r=agir('Enviar nota do produtor',{'Número':'NF-A-F04-FICTICIA','Data de emissão':F['data'],'Valor total':'40','Fornecimentos':[S['a']]},{'Arquivo da nota':'nota-A-FICTICIA.pdf'})
  S['nota_a']=r['nota']['id'];salvar();p.wait_for_url('**/app/fornecimentos/notas/**')
  a=c.request.get(O+'/api/v1/fornecimentos/notas/'+str(S['nota_a'])+'/arquivo/');old=c.request.get(O+'/fornecimentos/notas/'+str(S['nota_a'])+'/arquivo/');assert a.status==old.status==200 and a.body()==old.body();(B/'evidencias/nota-A-FICTICIA.pdf').write_bytes(a.body())
  S['nota_a_sha256']=hashlib.sha256(a.body()).hexdigest();salvar()
  for path in ('notas/'+str(F['nota_b'])+'/','notas/'+str(F['nota_b'])+'/arquivo/','comprovantes/'+str(F['lancamento_b'])+'/','detalhe/'+str(S['b'])+'/'):
   assert c.request.get(O+'/api/v1/fornecimentos/'+path).status==404
 etapa('nota_produtor_arquivo_valido_invalido_e_vinculos_protegidos',nota_a)
 def conferir_lancar():
  login('equipe_demo');abrir('notas/'+str(S['nota_a'])+'/');agir('Registrar conferência da nota',{'Resultado':'aprovada','Parecer e fonte':'Conferência documental inteiramente fictícia, sem validação fiscal real'})
  abrir('extrato/'+str(F['cooperados']['a']['cooperado'])+'/');antes=ler('extrato/'+str(F['cooperados']['a']['cooperado'])+'/')['blocos'][0]['dados'];assert D(antes['liquido'])==D('36') and D(antes['a_receber'])==D('36')+ANTERIOR
  agir('Registrar lançamento no extrato',{'Tipo':'repasse','Data':F['data'],'Valor':'10','Descrição':'Repasse PIX inteiramente fictício, sem transferência real'},{'Comprovante':'comprovante-A-FICTICIO.pdf'})
  d=ler('extrato/'+str(F['cooperados']['a']['cooperado'])+'/');S['comprovante_a_url']=d['arquivos'][0]['url'];S['lancamento_a']=int(S['comprovante_a_url'].strip('/').split('/')[-1]);salvar();assert D(d['blocos'][0]['dados']['a_receber'])==D('26')+ANTERIOR
  a=c.request.get(O+S['comprovante_a_url']);old=c.request.get(O+'/fornecimentos/comprovantes/'+str(S['lancamento_a'])+'/');assert a.status==old.status==200 and a.body()==old.body();(B/'evidencias/comprovante-A-FICTICIO.pdf').write_bytes(a.body())
 etapa('equipe_conferencia_nota_extrato_repasse_simulado_autoria_documento',conferir_lancar)
 def documentos_isolamento():
  login('produtor_a_f04');abrir('meu-extrato/');esperado=f'{D(26)+ANTERIOR:.2f}';assert esperado in p.locator('body').inner_text() or esperado.replace('.',',') in p.locator('body').inner_text()
  login('produtor_b_f04');abrir('minhas-notas/?situacao=');assert 'NF-A-F04-FICTICIA' not in p.locator('body').inner_text()
  for path in ('notas/'+str(S['nota_a'])+'/arquivo/',S['comprovante_a_url'].replace('/api/v1/fornecimentos/','')):assert c.request.get(O+'/api/v1/fornecimentos/'+path).status==404
  r=c.request.post(O+'/api/v1/fornecimentos/detalhe/'+str(S['a'])+'/',form={'acao':'confirmar'},headers={'X-CSRFToken':csrf()});assert r.status==404
  abrir('meu-extrato/');assert 'Repasse PIX inteiramente fictício' not in p.locator('body').inner_text()
 etapa('troca_conta_mesma_origem_sem_leitura_envio_anexo_cruzado',documentos_isolamento)
 def consulta_negados():
  login('consulta_demo');abrir('distribuir/',Q);assert not p.locator('section.pedidos-form').count()
  abrir('extrato/'+str(F['cooperados']['a']['cooperado'])+'/');assert not p.locator('section.pedidos-form').count()
  login('operador_demo');abrir('distribuir/',Q);expect(p.locator('.alert[role=alert]')).to_contain_text('Seu perfil não permite')
  c.clear_cookies();p.reload();expect(p.get_by_label('Usuário',exact=True)).to_be_visible()
 etapa('conselho_consulta_sem_lancamento_operador_negado_sessao_expirada',consulta_negados)
 assert not erros,erros
 out={'dados':'EXCLUSIVAMENTE FICTÍCIOS','navegador':browser.version,'origem':O,'etapas':S['etapas'],'fornecimento_a':S['a'],'fornecimento_b':S['b'],'fornecimento_recusado':S['avulsa'],'entrega_parcial':True,'bruto_centavos':S['bruto'],'liquido_centavos':S['liquido'],'repasse_ficticio_centavos':1000,'saldo_centavos':2600+int(ANTERIOR*100),'saldo_preexistente_composicao_lote07_centavos':int(ANTERIOR*100),'nota_a_sha256':S['nota_a_sha256'],'arquivos_mesmos_bytes_Django':True,'isolamento_duas_contas':True,'erros_pagina':erros,'chamadas_fiscais_reais':0}
 (B/'evidencias/jornada-lote04.json').write_text(json.dumps(out,ensure_ascii=False,indent=2));print(json.dumps(out,ensure_ascii=False));c.close();browser.close()
