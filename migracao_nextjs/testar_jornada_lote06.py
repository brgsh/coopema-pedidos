"""Real Next browser tasks with native writes, fake people, values and PDF files."""
from pathlib import Path
import json,re,hashlib,sqlite3,sys
sys.path.append('/opt/coopema-pedidos/.venv/lib/python3.14/site-packages')
from playwright.sync_api import sync_playwright,expect
B=Path(__file__).resolve().parents[2];R=B/'runtime';F=json.loads((R/'fixture-lote06.json').read_text());F5=json.loads((R/'fixture-lote05.json').read_text());O='http://127.0.0.1:19700';journal=R/'ensaio-lote06.json';S=json.loads(journal.read_text()) if journal.exists() else {'etapas':[]}
def salvar():journal.write_text(json.dumps(S,ensure_ascii=False,indent=2))
def etapa(n,fn):
 if n not in S['etapas']:fn();S['etapas'].append(n);salvar();print('PASSOU: '+n,flush=True)
def sql(q,args=()):
 with sqlite3.connect('file:'+str(R/'temp/staging.sqlite3')+'?mode=ro',uri=True) as d:return d.execute(q,args).fetchall()
with sync_playwright() as pw:
 b=pw.chromium.launch();c=b.new_context(locale='pt-BR',timezone_id='America/Sao_Paulo',viewport={'width':1440,'height':1000});c.set_default_timeout(30000);p=c.new_page();errors=[];p.on('pageerror',lambda e:errors.append(str(e)));c.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort())
 c.add_init_script("""(()=>{const f=fetch;window.fetch=async(...a)=>{const r=await f(...a);if(String(a[0]).includes('/api/v1/')&&a[1]?.method==='POST')sessionStorage.setItem('F06-resposta',JSON.stringify({status:r.status,json:await r.clone().json()}));return r;};})()""")
 def login(user,password='Ensaio-ficticio-2026!',provisoria=False):
  p.goto(O+'/app/');p.wait_for_function("document.querySelector('.account')||document.querySelector('[name=username]')")
  if p.locator('.account').count():p.get_by_role('button',name='Sair',exact=True).click();p.get_by_label('Usuário',exact=True).wait_for()
  p.get_by_label('Usuário',exact=True).fill(user);p.get_by_label('Senha',exact=True).fill(password);p.get_by_role('button',name='Entrar',exact=True).click()
  if provisoria:expect(p.get_by_label('Senha atual',exact=True)).to_be_visible()
  else:expect(p.locator('.account')).to_be_visible()
 def abrir(m,path):
  p.goto(O+'/app/'+m+'/'+path);p.wait_for_function("document.querySelector('main .task-section')||document.querySelector('main .task-operation')||document.querySelector('main [role=alert]')");assert not p.locator('main [role=alert]').count(),p.locator('main').text_content()[:1000]
 def dados(m,path):
  r=c.request.get(O+'/api/v1/'+m+'/'+path);assert r.status==200,(r.status,r.text()[:1000]);return r.json()
 def enviar(titulo,values=None,status=200):
  d=p.locator('details.task-operation').filter(has=p.locator('summary').filter(has_text=re.compile('^'+re.escape(titulo)+'$')));expect(d).to_have_count(1)
  if d.get_attribute('open') is None:d.locator('summary').click()
  for name,value in (values or {}).items():
   el=d.locator('[name="'+name+'"]')
   if el.get_attribute('type')=='file':el.set_input_files(str(value))
   elif el.evaluate('(e)=>e.tagName')=='SELECT':el.select_option([str(x) for x in value] if isinstance(value,list) else str(value))
   elif el.get_attribute('type')=='checkbox':el.set_checked(bool(value))
   else:el.fill(str(value))
  if status!=200:d.locator('form').evaluate('(e)=>e.noValidate=true')
  p.evaluate("sessionStorage.removeItem('F06-resposta')")
  d.get_by_role('button',name='Conferir e continuar',exact=True).click();dialog=p.get_by_role('dialog');expect(dialog).to_be_visible()
  with p.expect_response(lambda r:'/api/v1/' in r.url and r.request.method=='POST') as completed:dialog.get_by_role('button',name='Confirmar ação',exact=True).click()
  response=completed.value;r=None
  for _ in range(60):
   try:
    r=p.evaluate("JSON.parse(sessionStorage.getItem('F06-resposta'))")
    if r:break
   except Exception:pass
   p.wait_for_timeout(100)
  assert r and r['status']==status,(titulo,r)
  if status!=200:expect(p.locator('main [role=alert]').last).to_be_focused()
  return r['json']
 def contar_fin():return sql('select count(*) from financeiro_movimento')[0][0]
 def novo_cadastro():
  login('secretaria_f06');existing=sql("select id from cooperados_cooperado where matricula='F06-BROWSER'")
  if existing:S['novo_cooperado']=existing[0][0]
  else:
   abrir('cooperados','cooperados/novo/');enviar('Salvar cadastro',{'nome':'NOVO ASSOCIADO F06 FICTICIO','matricula':'F06-BROWSER','situacao':'ativo'});p.wait_for_url(re.compile('/app/cooperados/cooperados/[0-9]+/'));S['novo_cooperado']=int(p.url.rstrip('/').split('/')[-1])
  salvar();abrir('cooperados',f'cooperados/{S["novo_cooperado"]}/');enviar('Salvar cadastro',{'cpf':'1'},422);enviar('Salvar cadastro',{'cpf':'','email':'ensaio-f06@example.invalid','observacoes':'CADASTRO FICTICIO - DOCUMENTACAO A COMPROVAR'});assert sql('select count(*) from cooperados_historicalcooperado where id=?',(S['novo_cooperado'],))[0][0]>=2
 etapa('cooperado_cadastro_edicao_erro_foco_historico',novo_cadastro)
 def unidade():
  login('secretaria_f06');abrir('cooperados',f'cooperados/{S["novo_cooperado"]}/');enviar('Vincular unidade',{'nome_nova':'UNIDADE BROWSER F06 FICTICIA','papel':'titular'});p.wait_for_url(re.compile('/app/cooperados/unidades/[0-9]+/'));S['unidade']=int(p.url.rstrip('/').split('/')[-1]);salvar();abrir('cooperados',f'unidades/{S["unidade"]}/');enviar('Salvar cadastro',{'caf_numero':'CAF-BROWSER-F06','caf_validade':'2027-12-31','municipio':'Gravataí'});abrir('cooperados',f'unidades/{S["unidade"]}/');enviar('Cadastrar propriedade',{'nome':'PROPRIEDADE BROWSER F06','municipio':'Gravataí','area_ha':'2,50','condicao':'propria'});p.wait_for_url(re.compile('/app/cooperados/propriedades/[0-9]+/'));S['propriedade']=int(p.url.rstrip('/').split('/')[-1]);salvar();abrir('cooperados',f'propriedades/{S["propriedade"]}/');enviar('Cadastrar talhão',{'nome':'TALHAO F06','area_ha':'1,25'});S['talhao']=sql('select id from cooperados_talhao where propriedade_id=?',(S['propriedade'],))[0][0];abrir('cooperados',f'propriedades/{S["propriedade"]}/');enviar('Desativar talhão '+str(S['talhao']));abrir('cooperados',f'propriedades/{S["propriedade"]}/');enviar('Reativar talhão '+str(S['talhao']))
 etapa('unidade_caf_propriedade_talhao_vinculos',unidade)
 def documentos():
  login('secretaria_f06');abrir('cooperados',f'cooperados/{F["cooperado_a"]}/');old=c.request.get(O+f'/api/v1/cooperados/cooperados/documentos/{F["documentos"]["a"]}/arquivo/').body();S['documento_original_sha256']=hashlib.sha256(old).hexdigest();enviar('Cadastrar representante',{'nome':'REPRESENTANTE F06 FICTICIO','relacao':'procurador'});rid=sql('select id from cooperados_representante where cooperado_id=?',(F['cooperado_a'],))[0][0];abrir('cooperados',f'cooperados/{F["cooperado_a"]}/');enviar('Retirar representante '+str(rid));abrir('cooperados',f'cooperados/{F["cooperado_a"]}/');enviar('Guardar documento',{'tipo':'identidade','descricao':'SUBSTITUTO F06 FICTICIO','arquivo':R/'fontes-lote06/invalido.exe'},422);enviar('Guardar documento',{'tipo':'identidade','arquivo':R/'fontes-lote06/documento-A.pdf'});assert c.request.get(O+f'/api/v1/cooperados/cooperados/documentos/{F["documentos"]["a"]}/arquivo/').body()==old;assert sql('select substituido_em from cooperados_documentocooperado where id=?',(F['documentos']['a'],))[0][0]
 etapa('representante_documento_invalido_substituicao_preserva_original',documentos)
 def acesso():
  login('secretaria_f06');abrir('cooperados',f'cooperados/{S["novo_cooperado"]}/');enviar('Criar acesso provisório');p.wait_for_url('**/app/cooperados/acesso-gerado/');p.locator('details.task-operation').wait_for();r=enviar('Consultar acesso uma vez');creds=r['dados']['acesso'];S['novo_usuario']=creds['usuario'];S['senha_provisoria']=creds['senha'];salvar();login(creds['usuario'],creds['senha'],True);assert c.request.get(O+'/api/v1/cooperados/meu-cadastro/').status==403;p.get_by_label('Senha atual',exact=True).fill(creds['senha']);p.get_by_label('Nova senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_label('Repita a nova senha',exact=True).fill('Ensaio-ficticio-2026!');p.get_by_role('button',name='Salvar senha',exact=True).click();expect(p.locator('.account')).to_be_visible();abrir('cooperados','meu-cadastro/');assert not p.locator('details.task-operation').count();S.pop('senha_provisoria',None)
 etapa('secretaria_acesso_unico_troca_senha_obrigatoria_portal',acesso)
 def bloqueio():
  login('secretaria_f06');abrir('cooperados',f'cooperados/{S["novo_cooperado"]}/');enviar('Bloquear acesso');assert not sql('select is_active from auth_user where username=?',(S['novo_usuario'],))[0][0];abrir('cooperados',f'cooperados/{S["novo_cooperado"]}/');enviar('Liberar acesso');assert sql('select is_active from auth_user where username=?',(S['novo_usuario'],))[0][0]
 etapa('bloqueio_liberacao_acesso_sem_alterar_documentos',bloqueio)
 def importar():
  login('secretaria_f06');abrir('cooperados','cooperados/importar/');before=sql('select count(*) from cooperados_cooperado')[0][0];r=enviar('Diagnosticar planilha',{'planilha':R/'fontes-lote06/importar-valido.csv'});assert r['dados']['resultado']['gravacoes']==0;assert sql('select count(*) from cooperados_cooperado')[0][0]==before
  abrir('cooperados','cooperados/importar/');enviar('Conferir e aplicar planilha',{'planilha':R/'fontes-lote06/importar-erro-parcial.csv'},422);assert sql('select count(*) from cooperados_cooperado')[0][0]==before
  enviar('Conferir e aplicar planilha',{'planilha':R/'fontes-lote06/importar-valido.csv'});assert sql('select count(*) from cooperados_cooperado')[0][0]==before+1;abrir('cooperados','cooperados/importar/');enviar('Conferir e aplicar planilha',{'planilha':R/'fontes-lote06/importar-valido.csv'});assert sql('select count(*) from cooperados_cooperado')[0][0]==before+1;abrir('cooperados','cooperados/importar/');r=enviar('Diagnosticar planilha',{'planilha':R/'fontes-lote06/importar-divergente.csv'});assert r['dados']['resultado']['diagnostico'][0]['divergencias'];assert sql("select matricula from cooperados_cooperado where nome='IMPORTADO F06 FICTICIO'")[0][0]=='F06-importado';assert c.request.get(O+'/api/v1/cooperados/cooperados/importar/modelo.xlsx').status==200
 etapa('importacao_diagnostico_divergencia_reenvio_rollback_modelo',importar)
 def encontro():
  login('secretaria_f06')
  if 'encontro' not in S:
   abrir('assembleias','assembleias/novo/');enviar('Criar encontro',{'tipo':'ago','data':'2026-11-08','hora':'09:00','local':'LOCAL F06 FICTICIO','titulo':'AGO BROWSER F06 SEM VALOR OFICIAL'});p.wait_for_url(re.compile('/app/assembleias/assembleias/[0-9]+/'));S['encontro']=int(p.url.rstrip('/').split('/')[-1]);salvar()
  abrir('assembleias',f'assembleias/{S["encontro"]}/');enviar('Salvar dados do encontro',{'hora_segunda':'10:00','hora_terceira':'11:00','edital_em':'2026-10-20','ca_deliberou_em':'2026-10-19','presidente_mesa':'PRESIDENTE FICTICIO','secretario_mesa':'SECRETARIO FICTICIO'});abrir('assembleias',f'assembleias/{S["encontro"]}/');enviar('Incluir assunto na pauta',{'titulo':'DELIBERACAO F06 FICTICIA'});item=sql('select id from assembleias_itempauta where encontro_id=? order by id desc',(S['encontro'],))[0][0];abrir('assembleias',f'assembleias/{S["encontro"]}/');enviar('Salvar pauta '+str(item),{'i'+str(item)+'-titulo':'DELIBERACAO F06 FICTICIA','i'+str(item)+'-deliberacao':'APROVADO SOMENTE NESTE ENSAIO','i'+str(item)+'-favor':'1','i'+str(item)+'-contra':'0','i'+str(item)+'-abstencoes':'0'})
 etapa('assembleia_criacao_dados_pauta_prefixada_historico',encontro)
 def convocar():
  login('secretaria_f06');abrir('assembleias',f'assembleias/{S["encontro"]}/');enviar('Publicar convocação no portal');S['aviso_convocacao']=sql('select aviso_id from assembleias_encontro where id=?',(S['encontro'],))[0][0];abrir('assembleias',f'assembleias/{S["encontro"]}/');token=c.request.get(O+'/api/v1/contexto/').json()['csrf'];assert c.request.post(O+f'/api/v1/assembleias/assembleias/{S["encontro"]}/',data={'acao':'convocar'},headers={'X-CSRFToken':token}).status==422;abrir('assembleias',f'assembleias/{S["encontro"]}/');enviar('Registrar reunião preparatória',{'setor':F['setor'],'data':'2026-11-07','hora':'09:00','local':'SETOR FICTICIO'});pre=sql('select id from assembleias_reuniaopreparatoria where encontro_id=?',(S['encontro'],))[0][0];abrir('assembleias',f'assembleias/{S["encontro"]}/');enviar('Marcar preparatória realizada '+str(pre));abrir('assembleias',f'assembleias/{S["encontro"]}/');enviar('Encerrar encontro',status=422)
  ids=[r[0] for r in sql('select id from assembleias_presenca where encontro_id=?',(S['encontro'],))];abrir('assembleias',f'assembleias/{S["encontro"]}/');enviar('Registrar presenças',{'presente':ids});abrir('assembleias',f'assembleias/{S["encontro"]}/');enviar('Gerar texto da ata');abrir('assembleias',f'assembleias/{S["encontro"]}/');enviar('Encerrar encontro');assert sql('select status from assembleias_encontro where id=?',(S['encontro'],))[0][0]=='realizada'
 etapa('convocacao_interna_repeticao_preparatoria_quorum_presenca_encerramento',convocar)
 def atas():
  login('secretaria_f06');abrir('assembleias',f'assembleias/{S["encontro"]}/')
  for suffix in ('edital/','ata/','presenca/'):
   raw=c.request.get(O+f'/api/v1/assembleias/assembleias/{S["encontro"]}/'+suffix);native=c.request.get(O+f'/legado/assembleias/{S["encontro"]}/'+suffix);assert raw.status==native.status==200;assert raw.body().split(b'<main>')[1].split(b'</main>')[0]==native.body().split(b'<main>')[1].split(b'</main>')[0];(B/'evidencias'/('ASSEMBLEIA_F06_'+suffix.rstrip('/')+'.html')).write_bytes(b'<!doctype html><meta charset="utf-8"><main>'+raw.body().split(b'<main>')[1].split(b'</main>')[0]+b'</main>')
  if sql('select status from assembleias_encontro where id=?',(S['encontro'],))[0][0]!='assinada':enviar('Arquivar ata assinada',{'arquivo':R/'fontes-lote06/ata-assinada-ficticia.pdf'})
  raw=c.request.get(O+f'/api/v1/assembleias/assembleias/{S["encontro"]}/ata-assinada/').body();S['ata_assinada_sha256']=hashlib.sha256(raw).hexdigest();abrir('assembleias',f'assembleias/{S["encontro"]}/');assert p.locator('details.task-operation').count()==1;enviar('Reabrir ata assinada',{'motivo':''},422);enviar('Reabrir ata assinada',{'motivo':'REABERTURA FICTICIA PARA CONFERENCIA'});assert c.request.get(O+f'/api/v1/assembleias/assembleias/{S["encontro"]}/ata-assinada/').body()==raw
 etapa('documentos_paridade_assinatura_hash_trava_reabertura_motivada',atas)
 def admissao():
  login('secretaria_f06');abrir('cooperados','admissoes/nova/');enviar('Registrar proposta',{'nome':'ADMITIDO F06 FICTICIO','cpf':'11144477735','nascimento':'1990-01-01','municipio':'Gravataí','caf_numero':'CAF-ADMITIDO-F06','caf_validade':'2027-12-31','setor':F['setor'],'proposta_em':'2026-10-01'});S['admissao']=sql("select id from cooperados_admissao where cpf='11144477735'")[0][0];salvar();abrir('cooperados','admissoes/');enviar('Referendar proposta '+str(S['admissao']),{'coordenador_1':F['cooperado_a'],'coordenador_2':F['cooperado_b'],'data':'2026-10-02'});abrir('cooperados','admissoes/');enviar('Aprovar admissão '+str(S['admissao']),{'encontro':S['encontro']});S['admitido']=sql("select id from cooperados_cooperado where cpf='11144477735'")[0][0];assert sql('select count(*) from cooperados_parcelacapital where cooperado_id=?',(S['admitido'],))[0][0]==10
 etapa('admissao_proposta_referendo_assembleia_matricula_caf_capital',admissao)
 def desligar():
  login('secretaria_f06');existing=sql('select id from cooperados_desligamento where cooperado_id=?',(S['admitido'],))
  if not existing:
   abrir('cooperados','desligamentos/novo/');enviar('Registrar pedido de desligamento',{'cooperado':S['admitido'],'tipo':'demissao','motivo':'PEDIDO INTEIRAMENTE FICTICIO','pedido_em':'2026-11-08'})
  S['desligamento']=sql('select id from cooperados_desligamento where cooperado_id=?',(S['admitido'],))[0][0];before=contar_fin();abrir('cooperados','desligamentos/');token=c.request.get(O+'/api/v1/contexto/').json()['csrf'];assert c.request.post(O+f'/api/v1/cooperados/desligamentos/{S["desligamento"]}/concluir/',data={'data':'2026-11-09'},headers={'X-CSRFToken':token}).status==422;enviar('Registrar análise do conselho '+str(S['desligamento']),{'data':'2026-11-08'});abrir('cooperados','desligamentos/');enviar('Concluir desligamento '+str(S['desligamento']),{'data':'2026-11-09'});assert sql('select situacao from cooperados_cooperado where id=?',(S['admitido'],))[0][0]=='desligado';assert contar_fin()==before
 etapa('desligamento_demissao_nao_restitui_automaticamente',desligar)
 def capital_parcela():
  login('tesouraria_demo');abrir('cooperados',f'capital/{F["capital"]["parcela"]}/');before=contar_fin();enviar('Receber parcela '+str(F['parcela']),{'data':'2026-11-09','conta':F['banco']});assert contar_fin()==before+1
  csrf=dados('cooperados',f'capital/{F["capital"]["parcela"]}/');token=c.request.get(O+'/api/v1/contexto/').json()['csrf'];r=c.request.post(O+f'/api/v1/cooperados/capital/parcelas/{F["parcela"]}/receber/',data={'data':'2026-11-09','conta':F['banco']},headers={'X-CSRFToken':token});assert r.status==422;assert contar_fin()==before+1
 etapa('capital_recebimento_parcela_caixa_patrimonial_reenvio',capital_parcela)
 def transferencia():
  login('secretaria_f06');abrir('cooperados',f'capital/{F["capital"]["cedente"]}/');before=contar_fin();enviar('Transferir quotas',{'para':F['capital']['cessionario'],'quotas':'1','termo':'TERMO F06 FICTICIO, ASSINATURAS NAO OFICIAIS','data':'2026-11-09'});assert contar_fin()==before;abrir('cooperados',f'capital/{F["capital"]["cedente"]}/');enviar('Transferir quotas',{'para':F['capital']['cessionario'],'quotas':'999','termo':'INVALIDO','data':'2026-11-09'},422)
 etapa('capital_transferencia_livro_sem_caixa_limite_bloqueado',transferencia)
 def restit():
  login('tesouraria_demo');co=F['capital']['restituicao'];abrir('cooperados',f'capital/{co}/');before=contar_fin();enviar('Programar restituição',{'encontro':F5['assembleia_2025'],'parcelas':'2','vencimento':'2026-11-09'});assert contar_fin()==before;abrir('cooperados',f'capital/{co}/');enviar('Programar restituição',{'encontro':F5['assembleia_2025'],'parcelas':'2','vencimento':'2026-11-09'},422);enviar('Restituir capital',{'encontro':F5['assembleia_2025'],'conta':F['banco'],'valor':'1.00','data':'2026-11-09'},422);parcela=sql('select id from cooperados_parcelacapital where cooperado_id=? and devolucao=1 order by id',(co,))[0][0];enviar('Pagar restituição '+str(parcela),{'conta':F['banco'],'data':'2026-11-09'});assert contar_fin()==before+1
  co=F['capital']['vista'];abrir('cooperados',f'capital/{co}/');enviar('Restituir capital',{'encontro':F5['assembleia_2025'],'conta':F['banco'],'valor':'0.001','data':'2026-11-09'},422);enviar('Restituir capital',{'encontro':F5['assembleia_2025'],'conta':F['banco'],'valor':'150.00','data':'2026-11-09'});abrir('cooperados',f'capital/{co}/');token=c.request.get(O+'/api/v1/contexto/').json()['csrf'];assert c.request.post(O+f'/api/v1/cooperados/capital/{co}/restituir/',data={'encontro':F5['assembleia_2025'],'conta':F['banco'],'valor':'150.00','data':'2026-11-09'},headers={'X-CSRFToken':token}).status==422
 etapa('capital_restituicao_programacao_reserva_precisao_pagamento_saldo',restit)
 def chamada():
  login('secretaria_f06');abrir('cooperados','capital/');before=contar_fin();enviar('Registrar chamada extraordinária',{'encontro':S['encontro'],'quotas':'1','parcelas':'3','vencimento':'2026-11-09'});assert contar_fin()==before;abrir('cooperados','capital/');enviar('Registrar chamada extraordinária',{'encontro':S['encontro'],'quotas':'1','parcelas':'3','vencimento':'2026-11-09'},422);assert contar_fin()==before;assert c.request.get(O+'/legado/capital/livro-de-matricula/').status==200
 etapa('capital_chamada_assembleia_unica_livro_consulta_sem_caixa',chamada)
 def chamado():
  login('produtor_a_f04')
  if 'chamado_a' not in S:
   abrir('atendimento','minhas-solicitacoes/');enviar('Abrir solicitação',{'categoria':'documentacao','assunto':'CHAMADO A BROWSER F06','texto':'PEDIDO FICTICIO DO ASSOCIADO A','prioridade':'normal','anexo':R/'fontes-lote06/documento-A.pdf'});p.wait_for_url(re.compile('/app/atendimento/minhas-solicitacoes/[0-9]+/'));S['chamado_a']=int(p.url.rstrip('/').split('/')[-1]);salvar()
  login('secretaria_f06');abrir('atendimento',f'atendimento/{S["chamado_a"]}/');enviar('Responder solicitação',{'texto':'SEGREDO INTERNO A F06','interna':True,'status':'aberta','prioridade':'normal'});abrir('atendimento',f'atendimento/{S["chamado_a"]}/');enviar('Responder solicitação',{'texto':'PEDIMOS DETALHES FICTICIOS','interna':False,'status':'aguardando','prioridade':'normal','prazo':'2026-11-15'});login('produtor_a_f04');abrir('atendimento',f'minhas-solicitacoes/{S["chamado_a"]}/');p.locator('details.nested-details').evaluate_all('(els)=>els.forEach(e=>e.open=true)');body=p.locator('main').text_content();assert 'SEGREDO INTERNO A F06' not in body and 'PEDIMOS DETALHES FICTICIOS' in body;enviar('Responder solicitação',{'texto':'RESPOSTA DO TITULAR A F06'});assert sql('select status from atendimento_solicitacao where id=?',(S['chamado_a'],))[0][0]=='analise'
 etapa('atendimento_abertura_anexo_nota_interna_resposta_cronologia',chamado)
 def avisos():
  login('secretaria_f06');abrir('atendimento','atendimento/avisos/novo/');enviar('Publicar aviso no portal',{'tipo':'aviso','titulo':'AVISO BROWSER F06 GRUPO A','texto':'AVISO INTERNO FICTICIO SEM ENVIO EXTERNO','grupo':F['grupo_a'],'pede_ciencia':True,'anexo':R/'fontes-lote06/documento-A.pdf'});S['aviso_novo']=sql("select id from atendimento_aviso where titulo='AVISO BROWSER F06 GRUPO A'")[0][0];salvar();login('produtor_a_f04');abrir('atendimento','avisos/');enviar('Li e estou ciente: AVISO BROWSER F06 GRUPO A');assert sql('select count(*) from atendimento_ciencia where aviso_id=? and cooperado_id=?',(S['aviso_novo'],F['cooperado_a']))[0][0]==1
 etapa('aviso_publicacao_grupo_ciencia_autoria_sem_envio_externo',avisos)
 def isolamento():
  login('produtor_a_f04');a=dados('atendimento','minhas-solicitacoes/');assert 'CHAMADO PRIVADO B F06' not in json.dumps(a);assert c.request.get(O+f'/api/v1/atendimento/minhas-solicitacoes/{F["chamado_b"]}/').status==404;assert c.request.get(O+f'/api/v1/atendimento/atendimento/mensagens/{F["mensagem_b"]}/anexo/').status==404
  login('produtor_b_f04');assert c.request.get(O+f'/api/v1/cooperados/cooperados/documentos/{F["documentos"]["a"]}/arquivo/').status==404;assert c.request.get(O+f'/api/v1/atendimento/avisos/{S["aviso_novo"]}/anexo/').status==404;assert c.request.get(O+f'/api/v1/atendimento/minhas-solicitacoes/{S["chamado_a"]}/').status==404;abrir('atendimento','avisos/');assert 'AVISO BROWSER F06 GRUPO A' not in p.locator('main').text_content();abrir('atendimento',f'minhas-solicitacoes/{F["chamado_b"]}/');assert 'SEGREDO INTERNO B F06' not in p.locator('main').text_content();p.go_back();assert 'AVISO BROWSER F06 GRUPO A' not in p.locator('main').text_content()
 etapa('duas_contas_url_api_anexo_cache_cronologia_sem_leitura_cruzada',isolamento)
 def papeis():
  login('consulta_demo')
  for m,path in [('cooperados','cooperados/'),('cooperados',f'capital/{F["capital"]["cedente"]}/'),('assembleias',f'assembleias/{S["encontro"]}/'),('atendimento',f'atendimento/{S["chamado_a"]}/')]:abrir(m,path);assert not p.locator('details.task-operation').count()
  login('tecnico_f06')
  for m,path in [('cooperados','cooperados/'),('assembleias','assembleias/'),('atendimento','atendimento/')]:assert c.request.get(O+'/api/v1/'+m+'/'+path).status==403
  login('operador_demo');assert c.request.get(O+'/api/v1/cooperados/cooperados/').status==403;c.clear_cookies();p.goto(O+'/app/cooperados/cooperados/');expect(p.get_by_label('Usuário',exact=True)).to_be_visible()
 etapa('papeis_consulta_tecnico_operador_sessao_expirada',papeis)
 def cadastros_governanca():
  login('secretaria_f06');abrir('cooperados','setores/novo/');enviar('Salvar cadastro',{'nome':'SETOR NOVO BROWSER F06','coordenador':F['cooperado_a'],'auxiliares':[F['cooperado_b']],'ativo':True});S['setor_novo']=sql("select id from cooperados_setor where nome='SETOR NOVO BROWSER F06'")[0][0];abrir('cooperados',f'setores/{S["setor_novo"]}/');enviar('Salvar cadastro',{'descricao':'SETOR FICTICIO EDITADO'});abrir('assembleias','assembleias/livros/novo/');enviar('Salvar livro',{'tipo':'atas_ag','numero':'6','formato':'informatizado','aberto_em':'2026-11-09','folhas':'50','observacoes':'LIVRO INTEIRAMENTE FICTICIO'});S['livro']=sql("select id from assembleias_livro where tipo='atas_ag' and numero=6")[0][0];abrir('assembleias',f'assembleias/livros/{S["livro"]}/');enviar('Salvar livro',{'observacoes':'REGISTRO FICTICIO EDITADO'});modelos=dados('assembleias','assembleias/modelos/')['dados']['modelos'];S['modelo']=modelos[0]['id'];abrir('assembleias',f'assembleias/modelos/{S["modelo"]}/');enviar('Salvar configuração');abrir('assembleias','assembleias/cooperativa/');enviar('Salvar configuração')
 etapa('setor_livro_modelo_configuracao_papeis_preservados',cadastros_governanca)
 def ciencia_equipe_retirada():
  login('secretaria_f06');abrir('atendimento',f'atendimento/avisos/{F["aviso_a"]}/');enviar('Registrar ciência pela equipe',{'cooperado':F['cooperado_a']});abrir('atendimento',f'atendimento/avisos/{S["aviso_novo"]}/');enviar('Retirar aviso do portal');login('produtor_a_f04');abrir('atendimento','avisos/');assert 'AVISO BROWSER F06 GRUPO A' not in p.locator('main').text_content();assert sql('select count(*) from atendimento_ciencia where aviso_id=?',(S['aviso_novo'],))[0][0]==1
 etapa('ciencia_equipe_retirada_preserva_confirmacao',ciencia_equipe_retirada)
 assert not errors,errors
 out={'origem':O,'dados':'EXCLUSIVAMENTE FICTICIOS','navegador':b.version,'etapas':S['etapas'],'objetos':{k:v for k,v in S.items() if k!='etapas'},'erros_pagina':errors,'comunicacoes_externas':0,'impressao_fisica':'pendente separada'};(B/'evidencias/jornada-lote06.json').write_text(json.dumps(out,ensure_ascii=False,indent=2));print(json.dumps(out,ensure_ascii=False));b.close()
