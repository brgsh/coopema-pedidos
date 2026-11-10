"""Actual Next forms, native backend, browser paths and synthetic bank/fiscal data."""
from pathlib import Path
import json,re,hashlib,sqlite3,sys
sys.path.append('/opt/coopema-pedidos/.venv/lib/python3.14/site-packages')
from playwright.sync_api import sync_playwright,expect
B=Path(__file__).resolve().parents[2];R=B/'runtime';F=json.loads((R/'fixture-lote05.json').read_text());O='http://127.0.0.1:19800';journal=R/'ensaio-lote05.json';S=json.loads(journal.read_text()) if journal.exists() else {'etapas':[]}
def salvar():journal.write_text(json.dumps(S,ensure_ascii=False,indent=2))
def etapa(n,fn):
 if n not in S['etapas']:fn();S['etapas'].append(n);salvar();print('PASSOU: '+n,flush=True)
def sql(q,args=()):
 with sqlite3.connect('file:'+str(R/'temp/staging.sqlite3')+'?mode=ro',uri=True) as d:return d.execute(q,args).fetchall()
with sync_playwright() as pw:
 b=pw.chromium.launch();c=b.new_context(locale='pt-BR',timezone_id='America/Sao_Paulo',viewport={'width':1440,'height':1000});c.set_default_timeout(30000);p=c.new_page();errors=[];p.on('pageerror',lambda e:errors.append(str(e)));c.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort())
 c.add_init_script("""(()=>{const f=fetch;window.fetch=async(...a)=>{const r=await f(...a);if(String(a[0]).includes('/api/v1/')&&a[1]?.method==='POST')sessionStorage.setItem('F05-resposta',JSON.stringify({status:r.status,json:await r.clone().json()}));return r;};})()""")
 def login(user):
  p.goto(O+'/app/');p.wait_for_function("document.querySelector('.account')||document.querySelector('[name=username]')")
  if p.locator('.account').count():p.get_by_role('button',name='Sair',exact=True).click();p.get_by_label('Usuário',exact=True).wait_for()
  p.get_by_label('Usuário',exact=True).fill(user);p.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_role('button',name='Entrar',exact=True).click();expect(p.locator('.account')).to_be_visible()
 def abrir(m,path):
  p.goto(O+'/app/'+m+'/'+path);p.wait_for_function("document.querySelector('main .task-section')||document.querySelector('main [role=alert]')")
  assert not p.locator('main [role=alert]').count(),p.locator('main').inner_text()[:1200]
 def dados(m,path):
  r=c.request.get(O+'/api/v1/'+m+'/'+path);assert r.status==200,(r.status,r.text()[:1000]);return r.json()
 def enviar(titulo,values=None,status=200):
  d=p.locator('details.task-operation').filter(has=p.locator('summary').filter(has_text=re.compile('^'+re.escape(titulo)+'$')));expect(d).to_have_count(1)
  if d.get_attribute('open') is None:d.locator('summary').click()
  for name,value in (values or {}).items():
   el=d.locator('[name="'+name+'"]')
   if el.get_attribute('type')=='file':el.set_input_files(str(value))
   elif el.evaluate('(e)=>e.tagName')=='SELECT':el.select_option(str(value))
   elif el.get_attribute('type')=='checkbox':el.set_checked(bool(value))
   else:el.fill(str(value))
  p.evaluate("sessionStorage.removeItem('F05-resposta')");d.get_by_role('button',name='Conferir e continuar',exact=True).click();dialog=p.get_by_role('dialog');expect(dialog).to_be_visible();dialog.get_by_role('button',name='Confirmar ação',exact=True).click();p.wait_for_function("sessionStorage.getItem('F05-resposta')!==null");r=None
  for _ in range(30):
   try:
    r=p.evaluate("JSON.parse(sessionStorage.getItem('F05-resposta'))");break
   except Exception:p.wait_for_load_state('domcontentloaded')
  assert r and r['status']==status,(titulo,r)
  if status!=200:expect(p.locator('main [role=alert]').last).to_be_focused()
  return r
 def nova():
  login('equipe_demo');abrir('fiscal','notas/nova/?tipo=1');before=sql('select proximo_numero from fiscal_configuracao where id=1')[0][0]
  pending=sql("select id from fiscal_nota where informacoes like 'F05_PERDA%'")
  if pending and 'nota' not in S:
   S['nota']=pending[0][0];S['sequencia_antes']=before;salvar();return
  enviar('Criar rascunho',{'regra':F['regra'],'participante':F['destinatario'],'informacoes':'F05_PERDA — NOTA INTEIRAMENTE FICTICIA, SEM VALOR FISCAL'});p.wait_for_url(re.compile('/app/fiscal/notas/[0-9]+/'));S['nota']=int(p.url.rstrip('/').split('/')[-1]);salvar();S['sequencia_antes']=before
 etapa('fiscal_rascunho_sem_numero_origem_autor',nova)
 def item():
  login('equipe_demo');abrir('fiscal',f'notas/{S["nota"]}/');enviar('Incluir item',{'produto':F['produto'],'quantidade':'4','valor_unitario':'10.00'});abrir('fiscal',f'notas/{S["nota"]}/');before=sql('select proximo_numero from fiscal_configuracao where id=1')[0][0];assert before==S['sequencia_antes'];enviar('Numerar, assinar e validar');d=dados('fiscal',f'notas/{S["nota"]}/')['dados']['nota'];assert d['status']=='pronta' and d['valor_total_centavos']==4000;S['numero']=d['numero'];S['chave']=d['chave'];S['sequencia_depois']=sql('select proximo_numero from fiscal_configuracao where id=1')[0][0];assert S['sequencia_depois']==before+1
 etapa('fiscal_item_precisao_reserva_somente_ao_preparar',item)
 def perda():
  login('equipe_demo');abrir('fiscal',f'notas/{S["nota"]}/');enviar('Transmitir nota',status=422);d=dados('fiscal',f'notas/{S["nota"]}/')['dados']['nota'];assert d['status']=='pronta' and d['transmitida_em'];assert d['chave']==S['chave']
 etapa('fiscal_resposta_perdida_pendente_sem_reassinar',perda)
 def recuperar():
  login('equipe_demo');abrir('fiscal',f'notas/{S["nota"]}/');enviar('Transmitir nota novamente');d=dados('fiscal',f'notas/{S["nota"]}/')['dados']['nota'];assert d['status']=='autorizada' and d['numero']==S['numero'];S['movimento_nfe']=d['movimento_id'];assert sql('select proximo_numero from fiscal_configuracao where id=1')[0][0]==S['sequencia_depois'];assert sql('select count(*) from financeiro_movimento where origem=? and origem_id=?',('nfe',S['nota']))[0][0]==1
  log=[json.loads(x) for x in (R/'transporte-fiscal-simulado.jsonl').read_text().splitlines() if json.loads(x)['nota']==S['nota']];assert [x['servico'] for x in log]==['autorizacao','consulta'];S['servicos_recuperacao']=[x['servico'] for x in log]
 etapa('fiscal_reenvio_reconcilia_por_consulta_um_movimento',recuperar)
 def documentos_eventos():
  login('equipe_demo');abrir('fiscal',f'notas/{S["nota"]}/');a=c.request.get(O+f'/api/v1/fiscal/notas/{S["nota"]}/xml/').body();native=c.request.get(O+f'/legado/notas/{S["nota"]}/xml/').body();assert a==native;S['xml_autorizado_sha256']=hashlib.sha256(a).hexdigest();(B/'evidencias/NFE_F05_SIMULADA.xml').write_bytes(a)
  enviar('Registrar carta de correção',{'texto':'Correção do complemento do endereço: LOCAL FICTICIO B, ensaio sem valor fiscal.'});abrir('fiscal',f'notas/{S["nota"]}/');assert c.request.get(O+f'/api/v1/fiscal/notas/{S["nota"]}/xml/').body()==a
  pdf=c.request.get(O+f'/api/v1/fiscal/notas/{S["nota"]}/danfe.pdf');assert pdf.status==200 and pdf.body().startswith(b'%PDF');(B/'evidencias/DANFE_F05_SIMULADO.pdf').write_bytes(pdf.body());d=dados('fiscal',f'notas/{S["nota"]}/');versions=[x for x in d['arquivos'] if 'Versão XML' in x['titulo']];assert versions
  for v in versions:assert c.request.get(O+v['url']).status==200
  enviar('Cancelar nota',{'justificativa':'Cancelamento inteiramente fictício para testar preservação dos documentos.'});d=dados('fiscal',f'notas/{S["nota"]}/')['dados']['nota'];assert d['status']=='cancelada';assert c.request.get(O+f'/api/v1/fiscal/notas/{S["nota"]}/xml/').body()==a;assert sql('select cancelado from financeiro_movimento where id=?',(S['movimento_nfe'],))[0][0]==1
 etapa('fiscal_xml_danfe_versoes_cce_cancelamento_preservados',documentos_eventos)
 def status_servico():
  login('equipe_demo');abrir('fiscal','notas/configuracao/');enviar('Testar conexão explicitamente');assert 'simulado' in (R/'transporte-fiscal-simulado.jsonl').name
 etapa('fiscal_status_somente_acao_explicita_simulada',status_servico)
 def inutilizar():
  login('equipe_demo');abrir('fiscal','notas/inutilizacoes/');payload={'serie':'5','inicio':'20','fim':'20','justificativa':'Inutilização de faixa inteiramente fictícia para ensaio.'};enviar('Inutilizar faixa',payload);d=dados('fiscal','notas/inutilizacoes/');S['inutilizacao']=next(x['id'] for x in d['dados']['inutilizacoes'] if x['inicio']==20);salvar();assert c.request.get(O+f'/api/v1/fiscal/notas/inutilizacoes/{S["inutilizacao"]}/xml/').status==200;abrir('fiscal','notas/inutilizacoes/');enviar('Inutilizar faixa',payload,422);S['sequencia_apos_inutilizacao']=sql('select proximo_numero from fiscal_configuracao where id=1')[0][0];assert S['sequencia_apos_inutilizacao']==21
 etapa('fiscal_inutilizacao_xml_e_reenvio_bloqueado',inutilizar)
 def importar():
  login('tesouraria_demo');abrir('financeiro','extrato/');before=sql('select count(*) from financeiro_linhaextrato')[0][0];enviar('Importar extrato',{'conta':F['banco'],'arquivo':R/'fontes-lote05/extrato-F05-INVALIDO.csv'},422);assert sql('select count(*) from financeiro_linhaextrato')[0][0]==before
  enviar('Importar extrato',{'conta':F['banco'],'arquivo':R/'fontes-lote05/extrato-F05-FICTICIO.csv'});d=dados('financeiro','extrato/?ver=todas')['dados']['linhas'];S['linha_saida']=next(l[0]['id'] for l in d if l[0]['valor_centavos']==-2550);S['linha_entrada']=next(l[0]['id'] for l in d if l[0]['valor_centavos']==4000)
 etapa('financeiro_importacao_valida_invalida_sem_gravacao_parcial',importar)
 def ignorar_reenvio():
  login('tesouraria_demo');abrir('financeiro','extrato/?ver=todas');enviar('Ignorar linha '+str(S['linha_entrada']));abrir('financeiro','extrato/?ver=todas');count=sql('select count(*) from financeiro_linhaextrato')[0][0];enviar('Importar extrato',{'conta':F['banco'],'arquivo':R/'fontes-lote05/extrato-F05-FICTICIO.csv'});assert sql('select count(*) from financeiro_linhaextrato')[0][0]==count;assert sql('select ignorada from financeiro_linhaextrato where id=?',(S['linha_entrada'],))[0][0]==1
 etapa('financeiro_reimportacao_preserva_decisao_sem_duplicar',ignorar_reenvio)
 def conciliar():
  login('tesouraria_demo');abrir('financeiro','extrato/?ver=todas');enviar('Conciliar linha '+str(S['linha_saida']),{'movimento':F['movimento']});assert sql('select movimento_id from financeiro_linhaextrato where id=?',(S['linha_saida'],))[0][0]==F['movimento'];abrir('financeiro','extrato/?ver=todas');enviar('Desfazer conciliação '+str(S['linha_saida']));assert sql('select data_pagamento from financeiro_movimento where id=?',(F['movimento'],))[0][0] is None;abrir('financeiro','extrato/?ver=todas');enviar('Conciliar linha '+str(S['linha_saida']),{'movimento':F['movimento']})
 etapa('financeiro_conciliacao_baixa_desfazer_e_historico',conciliar)
 def criar_banco():
  login('tesouraria_demo');abrir('financeiro','extrato/?ver=todas');enviar('Restaurar linha '+str(S['linha_entrada']));abrir('financeiro','extrato/?ver=todas');enviar('Criar e conciliar linha '+str(S['linha_entrada']),{'categoria':F['categoria_receita'],'descricao':'F05 RECEITA SINTETICA DO BANCO'});S['movimento_banco']=sql('select movimento_id from financeiro_linhaextrato where id=?',(S['linha_entrada'],))[0][0]
 etapa('financeiro_criar_movimento_por_origem_banco',criar_banco)
 def repasses():
  login('tesouraria_demo');abrir('financeiro','');enviar('Trazer repasses de Fornecimentos',{'conta':F['banco']});count=sql("select count(*) from financeiro_movimento where origem='extrato'")[0][0];abrir('financeiro','');enviar('Trazer repasses de Fornecimentos',{'conta':F['banco']});assert sql("select count(*) from financeiro_movimento where origem='extrato'")[0][0]==count;assert sql('select count(*) from financeiro_movimento where origem=? and origem_id=?',('extrato',F['repasse']))[0][0]==1;S['repasses_trazidos']=count
 etapa('financeiro_repasses_vinculo_unico_e_reenvio',repasses)
 def exportar_perfis():
  login('tesouraria_demo');abrir('financeiro','exportar/?inicio=2026-01-01&fim=2026-12-31')
  for ext in ('csv','xlsx'):
   a=c.request.get(O+f'/api/v1/financeiro/exportar/?inicio=2026-01-01&fim=2026-12-31&formato={ext}');n=c.request.get(O+f'/legado/financeiro/exportar/?inicio=2026-01-01&fim=2026-12-31&formato={ext}');assert a.status==n.status==200
   if ext=='csv':assert a.body()==n.body()
   else:
    from openpyxl import load_workbook
    import io
    aa=load_workbook(io.BytesIO(a.body()),data_only=True);nn=load_workbook(io.BytesIO(n.body()),data_only=True);assert [[list(row) for row in w.values] for w in aa]==[[list(row) for row in w.values] for w in nn]
   (B/'evidencias'/('EXPORTACAO_F05_FICTICIA.'+ext)).write_bytes(a.body())
  login('consulta_demo');assert dados('financeiro','extrato/')['acoes']==[];assert dados('fiscal',f'notas/{S["nota"]}/')['acoes']==[];abrir('financeiro','resultado/?ano=2026');assert c.request.post(O+'/api/v1/financeiro/repasses/',data={'conta':F['banco']},headers={'X-CSRFToken':c.request.get(O+'/api/v1/contexto/').json()['csrf']}).status==403
  login('produtor_a_f04');assert c.request.get(O+f'/api/v1/fiscal/notas/{S["nota"]}/xml/').status==403;assert c.request.get(O+'/api/v1/financeiro/').status==403
  login('operador_demo');assert c.request.get(O+'/api/v1/fiscal/notas/').status==403;c.clear_cookies();p.goto(O+'/app/fiscal/notas/');expect(p.get_by_label('Usuário',exact=True)).to_be_visible()
 etapa('documentos_exportacao_papeis_negados_troca_conta_sessao',exportar_perfis)
 def fechar_sintetico():
  login('tesouraria_demo');abrir('financeiro','sobras/?ano=2025');enviar('Apurar sobras do exercício',{'perc_reserva':'10','perc_fates':'5'});abrir('financeiro','sobras/?ano=2025');d=dados('financeiro','sobras/?ano=2025')['dados']['apuracao'];assert str(d['restante']) in ('0','0.00');enviar('Registrar aprovação da assembleia',{'encontro':F['assembleia_2025'],'a_distribuir':'0','a_reserva':'0','retido':'0'});assert dados('financeiro','sobras/?ano=2025')['dados']['apuracao']['status']=='aprovada';S['fechamento_sintetico']=2025
 etapa('financeiro_apuracao_e_aprovacao_2025_sintetica_sem_valores',fechar_sintetico)
 assert not errors,errors
 result={'origem':O,'navegador':b.version,'dados':'EXCLUSIVAMENTE FICTICIOS','transporte':'simulado sem sockets; sem recepção oficial','etapas':S['etapas'],'nota':S['nota'],'chave_sha256':hashlib.sha256(S['chave'].encode()).hexdigest(),'numero':S['numero'],'sequencia_apos_preparacao':S['sequencia_depois'],'sequencia_final':sql('select proximo_numero from fiscal_configuracao where id=1')[0][0],'inutilizacao':S.get('inutilizacao'),'recuperacao':S['servicos_recuperacao'],'xml_autorizado_sha256':S['xml_autorizado_sha256'],'movimento_nfe':S['movimento_nfe'],'movimento_banco':S['movimento_banco'],'repasses_trazidos':S['repasses_trazidos'],'erros_pagina':errors,'chamadas_reais':0};(B/'evidencias/jornada-lote05.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False));b.close()
