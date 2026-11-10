"""Native Next tasks and real form submissions; GPS/camera are Chromium simulations."""
from pathlib import Path
import json,re,sqlite3,hashlib
from navegador_campo import aguardar_fila
from playwright.sync_api import sync_playwright,expect
B=Path(__file__).resolve().parents[2];R=B/'runtime';F=json.loads((R/'fixture-lote07.json').read_text());O='http://127.0.0.1:19900';journal=R/'ensaio-lote07.json';S=json.loads(journal.read_text()) if journal.exists() else {'etapas':[]};A=F['jornada']['a'];today=__import__('datetime').datetime.now(__import__('zoneinfo').ZoneInfo('America/Sao_Paulo')).date().isoformat();photo=R/'fontes-lote07/foto-FICTICIA.jpg';pdf=R/'fontes-lote06/ata-assinada-ficticia.pdf'
def salvar():journal.write_text(json.dumps(S,ensure_ascii=False,indent=2))
def etapa(n,fn):
 if n not in S['etapas']:fn();S['etapas'].append(n);salvar();print('PASSOU '+n,flush=True)
def sql(q,args=()):
 with sqlite3.connect('file:'+str(R/'temp/staging.sqlite3')+'?mode=ro',uri=True) as d:return d.execute(q,args).fetchall()
with sync_playwright() as w:
 c=w.chromium.launch_persistent_context(str(R/'perfil-jornada-lote07'),headless=True,locale='pt-BR',timezone_id='America/Sao_Paulo',viewport={'width':1440,'height':1000},geolocation={'latitude':-29.9,'longitude':-50.9,'accuracy':7},permissions=['geolocation']);p=c.new_page();c.set_default_timeout(30000);errors=[];p.on('pageerror',lambda e:errors.append(str(e)));p.on('dialog',lambda d:d.accept());c.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort())
 c.add_init_script("""(()=>{const f=fetch;window.fetch=async(input,init)=>{if(init?.method==='POST'&&String(input).includes('/enviar/'))init.headers={...init.headers,'X-Coopema-Ensaio':'F07-ENVIO-CONTROLADO'};const r=await f(input,init);if(String(input).includes('/api/v1/')&&init?.method==='POST')sessionStorage.setItem('F07-resposta',JSON.stringify({status:r.status,json:await r.clone().json()}));return r;};})()""")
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
 def reuniao():
  login('tecnico_f06');abrir('caderno','caderno/');assert c.request.get(O+'/api/v1/trator/trator/').status==403
  if 'reuniao' not in S:
   abrir('caderno','caderno/reunioes/nova/');enviar('Salvar reunião de planejamento',{'data':today,'titulo':'REUNIAO BROWSER F07 FICTICIA','ata':pdf});p.wait_for_url(re.compile('/app/caderno/caderno/reunioes/[0-9]+/'));S['reuniao']=int(p.url.rstrip('/').split('/')[-1]);salvar()
  r=c.request.get(O+f'/api/v1/caderno/caderno/arquivos/ata/{S["reuniao"]}/');assert r.status==200;S['ata_hash']=hashlib.sha256(r.body()).hexdigest()
 etapa('tecnico_planejamento_reuniao_anexo_permissoes',reuniao)
 def modelo():
  login('tecnico_f06');abrir('caderno',f'caderno/culturas/{F["cultura"]}/');enviar('Incluir operação no modelo',{'servico':F['tipo_servico'],'dias_antes':'1','folga':'2'});assert sql('select count(*) from caderno_operacaomodelo where cultura_id=?',(F['cultura'],))[0][0]==1
 etapa('cultura_modelo_operacao_trator',modelo)
 def compromisso():
  login('tecnico_f06');abrir('caderno',f'caderno/ciclos/novo/?cooperado={A["cooperado"]}&reuniao={S["reuniao"]}');enviar('Registrar compromissos',{'form-0-cultura':F['cultura'],'form-0-local':'t:'+str(A['talhao']),'form-0-area':'0,5','form-0-plantio_previsto':today,'form-0-variedade':'COMPROMISSO BROWSER F07'});p.wait_for_url(re.compile('/app/caderno/caderno/cooperados/[0-9]+/'));S['ciclo']=sql('select id from caderno_ciclo where variedade=?',('COMPROMISSO BROWSER F07',))[0][0];assert sql('select count(*) from trator_servico where ciclo_id=?',(S['ciclo'],))[0][0]==1
 etapa('compromisso_formset_uma_linha_gera_solicitacao_nativa',compromisso)
 def campo_equipe():
  login('tecnico_f06');ci=S['ciclo'];abrir('caderno',f'caderno/ciclos/{ci}/');enviar('Registrar plantio',{'plantio-data':'2027-01-01','plantio-forma':'muda','plantio-origem_material':'ORIGEM FICTICIA','plantio-area':'0,5'},422);enviar('Registrar plantio',{'plantio-data':today});abrir('caderno',f'caderno/ciclos/{ci}/');enviar('Registrar aplicação de insumo',{'aplicacao-data':today,'aplicacao-tipo':'fertilizante','aplicacao-produto':'INSUMO FICTICIO','aplicacao-dose':'1 L/ha FICTICIO','aplicacao-area':'0,5','aplicacao-aplicador':'APLICADOR FICTICIO'});abrir('caderno',f'caderno/ciclos/{ci}/');enviar('Registrar trato cultural',{'operacao-data':today,'operacao-tipo':'capina','operacao-descricao':'CAPINA FICTICIA','operacao-horas':'1,5'});abrir('caderno',f'caderno/ciclos/{ci}/');enviar('Registrar ocorrência',{'ocorrencia-data':today,'ocorrencia-tipo':'outro','ocorrencia-descricao':'OCORRENCIA BROWSER F07','ocorrencia-foto':photo});abrir('caderno',f'caderno/ciclos/{ci}/');enviar('Registrar colheita e lote',{'colheita-data':today,'colheita-quantidade':'10','colheita-destino':'COOPEMA FICTICIA'});S['colheita']=sql('select id from caderno_colheita where ciclo_id=?',(ci,))[0][0];assert sql('select u.username from caderno_colheita c join auth_user u on u.id=c.registrado_por_id where c.id=?',(S['colheita'],))[0][0]=='tecnico_f06'
 etapa('equipe_plantio_validacao_insumo_trato_ocorrencia_colheita',campo_equipe)
 def caderno_portal():
  login('produtor_a_f04');abrir('caderno','portal/caderno/');enviar('Guardar nota de insumo',{'data':today,'fornecedor':'FORNECEDOR FICTICIO','numero':'F07-SV','descricao':'INSUMO SEM VALOR OFICIAL','arquivo':pdf});S['nota']=sql('select id from caderno_notainsumo where cooperado_id=? order by id desc',(A['cooperado'],))[0][0];r=c.request.get(O+f'/api/v1/caderno/caderno/arquivos/nota/{S["nota"]}/');assert r.status==200;S['nota_hash']=hashlib.sha256(r.body()).hexdigest();assert c.request.get(O+'/api/v1/caderno/portal/caderno/imprimir/').status==200;login('produtor_b_f04');assert c.request.get(O+f'/api/v1/caderno/caderno/arquivos/nota/{S["nota"]}/').status==404;assert c.request.get(O+f'/api/v1/caderno/portal/caderno/ciclos/{S["ciclo"]}/').status==404
 etapa('portal_nota_impressao_e_outro_titular_negado',caderno_portal)
 def solicitar():
  login('produtor_a_f04');abrir('trator','portal/trator/');enviar('Solicitar serviço de trator',{'tipo':F['tipo_servico'],'propriedade':A['propriedade'],'talhao':A['talhao'],'data_desejada':today,'hora_desejada':'09:00','area_estimada':'0,5','prioridade':'normal','observacoes':'SOLICITACAO BROWSER F07'});p.wait_for_url(re.compile('/app/trator/portal/trator/[0-9]+/'));S['solicitacao']=int(p.url.rstrip('/').split('/')[-1]);assert c.request.get(O+f'/api/v1/trator/portal/trator/{S["solicitacao"]}/').json()['dados']['estimativa']['valor_hora_centavos']==10000
 etapa('solicitacao_associado_orcamento_sem_cobranca',solicitar)
 def equipamentos():
  login('gestor_demo');rows=sql('select id from trator_equipamento where identificacao=?',('F07-BROWSER',))
  if not rows:
   abrir('trator','trator/equipamentos/novo/');enviar('Salvar equipamento',{'nome':'TRATOR BROWSER F07 FICTICIO','tipo':'trator','horimetro':'100','identificacao':'F07-BROWSER','ativo':True});p.wait_for_url(re.compile('/app/trator/trator/equipamentos/[0-9]+/'));S['equipamento']=int(p.url.rstrip('/').split('/')[-1])
  else:S['equipamento']=rows[0][0]
  rows=sql('select id,fim from trator_manutencao where equipamento_id=?',(S['equipamento'],))
  if not rows:
   abrir('trator',f'trator/equipamentos/{S["equipamento"]}/');enviar('Registrar manutenção',{'tipo':'corretiva','inicio':today,'descricao':'MANUTENCAO FICTICIA','horimetro':'100','custo':'10'});rows=sql('select id,fim from trator_manutencao where equipamento_id=?',(S['equipamento'],))
  S['manutencao']=rows[0][0];salvar();abrir('trator',f'trator/servicos/{S["solicitacao"]}/');enviar('Aprovar e agendar serviço',{'agenda-data':today,'agenda-hora':'09:00','agenda-trator':S['equipamento'],'agenda-operador':F['atualizacao']['a']['user']},422)
  if rows[0][1] is None:
   abrir('trator',f'trator/equipamentos/{S["equipamento"]}/');enviar('Liberar equipamento da manutenção '+str(S['manutencao']))
  # Native maintenance intervals include the end date. Availability resumes the following day.
  from datetime import date,timedelta
  amanha=str(date.fromisoformat(today)+timedelta(days=1));abrir('trator',f'trator/servicos/{S["solicitacao"]}/');enviar('Aprovar e agendar serviço',{'agenda-data':amanha,'agenda-hora':'09:00','agenda-trator':S['equipamento'],'agenda-operador':F['atualizacao']['a']['user']});S['manutencao_regra']='Data final inclusive: liberação hoje permite agenda a partir de amanhã.'
  abrir('trator','trator/equipamentos/novo/');enviar('Salvar equipamento',{'nome':'EQUIP VISTORIA F07 FICTICIO','tipo':'trator','horimetro':'100','identificacao':'F07-VISTORIA','ativo':True});p.wait_for_url(re.compile('/app/trator/trator/equipamentos/[0-9]+/'));S['equipamento_vistoria']=int(p.url.rstrip('/').split('/')[-1])
 etapa('equipamento_manutencao_bloqueio_liberacao_agendamento',equipamentos)
 def vistoria():
  login('campo_a_demo');abrir('trator','trator/vistoria/');form=p.locator(f'.vistoria-form[data-equipamento="{S["equipamento_vistoria"]}"]');form.wait_for(state='visible');p.wait_for_function(f'document.querySelector(\'.vistoria-form[data-equipamento="{S["equipamento_vistoria"]}"] [name=latitude]\').value!==""');c.set_offline(True)
  for el in form.locator('input[data-foto]').all():el.set_input_files(str(photo))
  p.wait_for_function(f'Array.from(document.querySelectorAll(\'.vistoria-form[data-equipamento="{S["equipamento_vistoria"]}"] .foto-texto\')).every(e=>e.textContent.includes("guardada"))');form.get_by_role('button',name='Registrar vistoria',exact=True).click();form.wait_for(state='hidden');assert len(p.evaluate('CoopemaFila.itens()'))==1;c.set_offline(False);p.evaluate('CoopemaFila.enviarTudo()');aguardar_fila(p,0);assert sql('select count(*) from trator_vistoria where equipamento_id=?',(S['equipamento_vistoria'],))[0][0]==1
 etapa('vistoria_gps_fotos_offline_retomada',vistoria)
 def execucao():
  login('campo_a_demo');serv=A['servico'];abrir('trator',f'trator/servicos/{serv}/executar/');p.locator('.etapa-form[data-etapa=saida]').wait_for(state='visible');c.set_offline(True)
  for etapa_,h in [('saida','100,0'),('inicio','100,0'),('fim','102,0')]:
   form=p.locator('.etapa-form[data-etapa='+etapa_+']');form.wait_for(state='visible');p.wait_for_function(f'document.querySelector(\'.etapa-form[data-etapa={etapa_}] [name=latitude]\').value!==""');form.locator('[name=horimetro]').fill(h)
   for el in form.locator('input[data-foto]').all():el.set_input_files(str(R/'fontes-lote07/foto-grande-FICTICIA.jpg' if etapa_=='saida' else photo))
   p.wait_for_function(f'Array.from(document.querySelectorAll(".etapa-form[data-etapa={etapa_}] .foto-texto")).every(e=>e.textContent.includes("guardada"))')
   if etapa_=='fim':form.locator('[name=continua][value=nao]').check();form.locator('[name=area_atendida]').fill('0,5')
   form.locator('[type=submit]').click();aguardar_fila(p,1 if etapa_=='saida' else 2 if etapa_=='inicio' else 3)
  S['foto_grande']=p.evaluate("CoopemaFila.itens().then(x=>({original:0,armazenada:x[0].campos.find(c=>c.blob).blob.size,tipo:x[0].campos.find(c=>c.blob).blob.type}))");S['foto_grande']['original']=(R/'fontes-lote07/foto-grande-FICTICIA.jpg').stat().st_size;assert S['foto_grande']['armazenada']<S['foto_grande']['original'];c.set_offline(False);p.evaluate('CoopemaFila.enviarTudo()');aguardar_fila(p,0);assert sql('select status from trator_servico where id=?',(serv,))[0][0]=='executado';assert sql('select count(*) from trator_registro where ordem_id=?',(A['ordem'],))[0][0]==3
 etapa('operador_tres_etapas_gps_fotos_grande_fila_offline',execucao)
 def conferencia():
  login('produtor_a_f04');abrir('trator',f'portal/trator/{A["servico"]}/');enviar('Apontar divergência',{'texto':'DIVERGENCIA FICTICIA SOBRE HORAS'});login('gestor_demo');abrir('trator',f'trator/servicos/{A["servico"]}/');enviar('Conferir serviço e cobrança',{'conferir-horas_cobradas':'-1','conferir-taxa_deslocamento':'40','conferir-cobranca':'extrato','conferir-motivo':'AJUSTE FICTICIO'},422);enviar('Conferir serviço e cobrança',{'conferir-horas_cobradas':'2','conferir-taxa_deslocamento':'40','conferir-cobranca':'extrato','conferir-motivo':'RESOLUCAO FICTICIA'});S['lancamento']=sql('select lancamento_id from trator_servico where id=?',(A['servico'],))[0][0];assert sql('select valor,tipo from fornecimentos_lancamento where id=?',(S['lancamento'],))[0]==(240,'desconto');assert c.request.get(O+f'/api/v1/trator/trator/servicos/{A["servico"]}/comprovante/').status==200;assert c.request.get(O+f'/api/v1/trator/trator/os/{A["ordem"]}/imprimir/').status==200
 etapa('divergencia_conferencia_calculo_desconto_documentos',conferencia)
 assert not errors,errors
 (B/'evidencias/jornada-lote07.json').write_text(json.dumps({**S,'navegador':c.browser.version,'erros_pagina':errors,'gps_camera':'simulados em Chromium; sem aparelho físico'},ensure_ascii=False,indent=2));p.screenshot(path=str(B/'evidencias/trator-conferido-lote07.png'),full_page=True);c.close()
