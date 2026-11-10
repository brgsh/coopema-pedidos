"""Resumable real-browser demonstration; all mutations use the Next.js forms."""
from pathlib import Path
import json,re,sqlite3,hashlib,time
from playwright.sync_api import sync_playwright,expect

B=Path(__file__).resolve().parents[2];R=B/'runtime';O='http://127.0.0.1:19800'
F=json.loads((R/'fixture-lote02.json').read_text());Q='?rede='+F['rede']+'&data='+F['data']
ledger=R/'ensaio-lote02.json';S=json.loads(ledger.read_text()) if ledger.exists() else {'etapas':[]}
def salvar():ledger.write_text(json.dumps(S,ensure_ascii=False,indent=2))
def etapa(nome,fn):
    if nome not in S['etapas']:
        fn();S['etapas'].append(nome);salvar();print('PASSOU: '+nome,flush=True)

with sync_playwright() as pw:
    browser=pw.chromium.launch();ctx=browser.new_context(locale='pt-BR',timezone_id='America/Sao_Paulo',viewport={'width':1440,'height':1000})
    ctx.set_default_timeout(30000)
    ctx.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort())
    # Capture native responses before the UI's full-page navigation. The browser
    # sends each original multipart request directly, without route.fetch replay.
    ctx.add_init_script("""(()=>{const original=window.fetch;window.fetch=async(...args)=>{
      const r=await original(...args);const url=String(args[0]);
      if(url.includes('/api/v1/recibos/')&&args[1]?.method==='POST'){
        const d={status:r.status,json:await r.clone().json()};sessionStorage.setItem('ensaio-resposta',JSON.stringify(d));
      }return r;
    };})()""")
    page=ctx.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    def login(user):
        page.goto(O+'/app/')
        page.wait_for_function("document.querySelector('.account') || document.querySelector('[name=username]')")
        if page.locator('.account').count():
            if page.locator('.account strong').inner_text()==user:return
            page.get_by_role('button',name='Sair',exact=True).click();page.get_by_label('Usuário',exact=True).wait_for()
        page.get_by_label('Usuário',exact=True).fill(user);page.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!')
        page.get_by_role('button',name='Entrar',exact=True).click();expect(page.locator('.account strong')).to_have_text(user)
    def abrir(path):
        page.goto(O+'/app/recibos/'+path+Q)
        expect(page.locator('.context-filter')).to_be_visible()
    def ler(path):return page.evaluate("u=>fetch(u,{cache:'no-store'}).then(async r=>{let d=await r.json();if(!r.ok)throw Error(JSON.stringify(d));return d;})",'/api/v1/recibos/'+path+Q)
    def resposta_post():
        for tentativa in range(50):
            try:
                r=page.evaluate("JSON.parse(sessionStorage.getItem('ensaio-resposta'))")
                if r:return r
            except Exception:
                pass
            page.wait_for_timeout(100)
        raise AssertionError('A resposta original não foi capturada pelo navegador.')
    def agir(titulo,valores=None,files=None):
        bloco=page.locator('details.task-operation').filter(has=page.locator('summary',has_text=re.compile('^'+re.escape(titulo)+'$'))).first
        expect(bloco).to_be_attached()
        if bloco.get_attribute('open') is None:bloco.locator('summary').first.click()
        for label,v in (valores or {}).items():
            el=bloco.get_by_label(label,exact=True)
            if el.evaluate('(e)=>e.tagName')=='SELECT':el.select_option(str(v))
            else:el.fill(str(v))
        for label,name in (files or {}).items():bloco.get_by_label(label,exact=True).set_input_files(str(R/'fontes-ficticias'/name))
        page.evaluate("sessionStorage.removeItem('ensaio-resposta')")
        with page.expect_response(lambda r:'/api/v1/recibos/' in r.url and r.request.method=='POST') as wait:
            bloco.locator('form button').click()
            dialog=page.get_by_role('dialog')
            if dialog.is_visible():dialog.get_by_role('button',name='Confirmar ação',exact=True).click()
        response=resposta_post()
        assert response['status']==200,(titulo,response['status'],str(response['json'])[:900])
        return response['json']
    login('equipe_demo')

    def consolidada():
        abrir('importacoes/')
        r=agir('Receber consolidada ou cadastro',{'Tipo da planilha':'semana'},{'Planilha .xlsx':'consolidada-FICTICIA.xlsx'})
        S['importacao']=r['importacao']['id'];salvar();abrir('importacoes/'+str(S['importacao'])+'/')
        agir('Aplicar planilha conferida')
    etapa('planilha_consolidada_recebida_e_aplicada',consolidada)
    def reenvio():
        abrir('importacoes/');r=agir('Receber consolidada ou cadastro',{'Tipo da planilha':'semana'},{'Planilha .xlsx':'consolidada-FICTICIA.xlsx'})
        assert not r['nova'] and r['importacao']['id']==S['importacao']
    etapa('reenvio_consolidada_idempotente',reenvio)
    def smed():
        abrir('smed/');r=agir('Receber fontes originais da SMED',{'Competência':'2026-11','Descrição do lote':'Ensaio integral FICTÍCIO lote 02'},{'Planilhas .xlsx ou ZIP':'EMEF-ALFACE-FICTICIA.xlsx'})
        S['lote']=r['lote']['id'];salvar();abrir('smed/'+str(S['lote'])+'/');d=ler('smed/'+str(S['lote'])+'/')
        i=d['plano']['arquivos'][0]['importacao'];assert d['plano']['pendencias']
        agir('Decidir coluna: '+i['nome_original']+' · 16/11/2026',{'Coluna da planilha':'1','Regra do valor':'armazenado','Motivo e fonte da decisão':'Decisão fictícia da coluna armazenada conforme fonte'})
        abrir('smed/'+str(S['lote'])+'/');agir('Aprovar programação do lote',{'Motivo e fonte da decisão':'Aprovação fictícia das fontes e diferenças do lote'})
    etapa('lote_smed_diagnostico_decisao_aplicacao',smed)
    def ajustes():
        d=ler('');e=next(i for i in d['itens'] if i['escola']['id']==F['escola']);S['entrega']=e['id'];salvar()
        abrir('entregas/'+str(e['id'])+'/')
        agir('Ajustar quantidade: ALFACE',{'Quantidade ajustada':'6','Motivo e fonte da decisão':'Ajuste manual fictício para conferir a trilha'})
        d=ler('entregas/'+str(e['id'])+'/');assert d['itens'][0]['item']['quantidade']=='6.000'
    etapa('ajuste_com_origem_motivo_e_autor',ajustes)
    def alteracao():
        abrir('alteracoes/');r=agir('Receber determinação da SMED',{'Data da entrega':F['data'],'Fonte do documento':'Fonte SMED inteiramente fictícia do lote 02'},{'Documento original':'determinacao-FICTICIA.txt'})
        S['alteracao']=r['alteracao']['id'];salvar();abrir('alteracoes/'+str(S['alteracao'])+'/')
        agir('Propor determinação',{'Tipo de determinação':'fixar','Escola':F['escola'],'Modalidade':F['modalidade'],'Produto':str(next(p for p in ler('configuracao/')['opcoes']['produtos'] if p['nome']=='ALFACE')['id']),
            'Quantidade a fixar':'5','Trecho do documento que determina a alteração':'Fixar cinco unidades conforme determinação inteiramente fictícia'})
        d=ler('alteracoes/'+str(S['alteracao'])+'/');item=d['itens'][-1]
        abrir('alteracoes/'+str(S['alteracao'])+'/');agir('Aplicar determinação #'+str(item['id']))
        assert ler('entregas/'+str(S['entrega'])+'/')['itens'][0]['item']['quantidade']=='5.000'
    etapa('determinacao_proposta_e_aplicada_separadamente',alteracao)
    def documentos():
        abrir('documentos/');agir('Registrar empenhos e NFs da semana',{'Modalidade':F['modalidade'],'Empenhos (número/ano separados por ponto e vírgula)':'27028/2026','Números das NFs':str(F['numero_original']),'Fonte dos documentos':'Fontes inteiramente fictícias para teste da jornada'})
        abrir('controle-fiscal/');d=ler('controle-fiscal/');doc=next(x for x in d['documentos'] if x['modalidade_id']==F['modalidade']);S['documentos']=doc['id'];salvar()
        agir('Vincular documento semanal à Nota e chave',{'Documentos da modalidade':doc['id'],'Nota fiscal':F['original'],'Chave de acesso (44 dígitos)':F['chave_original'],'Motivo e fonte da decisão':'Vínculo fictício de identidade e origem semanal'}, {'Fonte oficial do vínculo':'fonte-fiscal-FICTICIA.txt'})
        abrir('controle-fiscal/');agir('Consultar situação da NF selecionada',{'Nota fiscal':F['original']})
        d=ler('documentos/');assert d['linhas'][0]['conferencia'][0]['conferida'],d['linhas']
    etapa('documentos_vinculo_e_conferencia_com_consulta_simulada',documentos)
    def previa_emitir():
        before=ctx.request.get(O+'/api/v1/recibos/previa.pdf'+Q+'&entrega='+str(S['entrega']));assert before.status==200 and before.body().startswith(b'%PDF')
        (B/'evidencias/previa-jornada-FICTICIA.pdf').write_bytes(before.body())
        page.goto(O+'/app/recibos/'+Q);expect(page.get_by_role('heading',name='Escolas e modalidades')).to_be_visible()
        page.get_by_role('checkbox',name='Selecionar Escola Lote 02 FICTÍCIA EMEF',exact=True).check()
        page.get_by_role('button',name='Revisar emissão (1)',exact=True).click();page.get_by_label('Conferi as prévias e as entregas selecionadas.',exact=True).check()
        page.evaluate("sessionStorage.removeItem('ensaio-resposta')")
        with page.expect_response(lambda r:'/api/v1/recibos/emitir/' in r.url and r.request.method=='POST') as wait:
            page.get_by_role('button',name='Confirmar emissão',exact=True).click()
        response=resposta_post();assert response['status']==200 and len(response['json']['emitidos'])==1,response
        S['recibo']=response['json']['emitidos'][0]['id'];salvar()
        pdf=ctx.request.get(O+'/api/v1/recibos/'+str(S['recibo'])+'/pdf/'+Q);old=ctx.request.get(O+'/recibos/imprimir/'+Q+'&recibo='+str(S['recibo']))
        assert pdf.status==old.status==200 and pdf.body()==old.body()
        S['pdf_sha256']=hashlib.sha256(pdf.body()).hexdigest()
        with sqlite3.connect('file:'+str(R/'temp/staging.sqlite3')+'?mode=ro',uri=True) as db:S['snapshot_original']=db.execute('SELECT dados,hash FROM recibos_recibo WHERE id=?',(S['recibo'],)).fetchone()
        (B/'evidencias/recibo-jornada-FICTICIO.pdf').write_bytes(pdf.body())
    etapa('previa_emissao_selecionada_e_pdf_identico',previa_emitir)
    def regularizacao():
        abrir('controle-fiscal/')
        agir('Propor regularização complementar',{'Recibo original':S['recibo'],'NF original':F['original'],'Natureza da regularização':'mercadoria','Motivo e fonte da decisão':'Devolução e cobertura inteiramente fictícias da jornada'},{'Fonte e comprovante':'fonte-fiscal-FICTICIA.txt'})
        d=ler('controle-fiscal/');c=next(r['caso'] for r in d['casos'] if r['caso']['recibo_id']==S['recibo']);S['caso']=c['id'];salvar()
        for nota in (F['original'],F['devolucao'],F['nova']):
            abrir('controle-fiscal/');agir('Consultar situação da NF selecionada',{'Nota fiscal':nota})
        d=ler('controle-fiscal/');itens={n['id']:n['itens'][0]['id'] for n in d['notas']}
        abrir('controle-fiscal/');agir('Alocar itens da regularização #'+str(S['caso']),{'Linha do recibo original':'0','Item da NF original':itens[F['original']],'Item da entrada de devolução':itens[F['devolucao']],'Item da nova saída':itens[F['nova']],'Quantidade coberta':'5'})
        login('tesouraria_demo');abrir('controle-fiscal/');agir('Conferir proposta #'+str(S['caso']),{'Motivo e fonte da decisão':'Conferência fictícia por responsável diferente do proponente'})
        login('gestor_demo');abrir('controle-fiscal/');agir('Aprovar regularização #'+str(S['caso']),{'Motivo e fonte da decisão':'Aprovação fictícia após conferência documental e cadastral'})
        c=next(r['caso'] for r in ler('controle-fiscal/')['casos'] if r['caso']['id']==S['caso']);assert c['estado']=='concluida'
        pdf=ctx.request.get(O+'/api/v1/recibos/controle-fiscal/'+str(S['caso'])+'/demonstrativo.pdf'+Q);assert pdf.status==200 and pdf.body().startswith(b'%PDF')
        (B/'evidencias/demonstrativo-jornada-FICTICIO.pdf').write_bytes(pdf.body())
    etapa('regularizacao_cadeia_conferida_e_aprovada_por_papeis_distintos',regularizacao)
    def evidencias():
        login('equipe_demo');abrir('controle-fiscal/')
        agir('Fornecer XML autorizado ausente',{'Nota fiscal':F['xml_ausente'],'Motivo e fonte da decisão':'Fornecimento de XML fictício original para documento ausente'},{'XML nfeProc original':'nota-a-fornecer-FICTICIA.xml'})
        login('gestor_demo');abrir('controle-fiscal/')
        agir('Regularizar programa e empenho cadastrais',{'Nota fiscal':F['xml_ausente'],'Programa da NF-e':F['programa'],'Empenho oficial do comprador':F['empenho'],'Motivo e fonte da decisão':'Vínculo fictício de programa e empenho com fonte auditável'},{'Fonte oficial dos metadados':'fonte-fiscal-FICTICIA.txt'})
        abrir('controle-fiscal/');agir('Consultar situação da NF selecionada',{'Nota fiscal':F['xml_ausente']})
    etapa('fornecimento_xml_e_metadados_com_fonte',evidencias)
    def modelos():
        login('gestor_demo');abrir('modelos/');d=ler('modelos/');m=d['modelos'][0]['modelo']
        agir('Criar versão de modelo',{'Código':'LOTE02_FICTICIO','Versão':'2','Nome do modelo':'Modelo Lote 02 FICTÍCIO','Modelo gráfico':m['renderizador'],'Configuração do modelo (JSON)':json.dumps(m['configuracao']), 'Observações':'Versão de demonstração inteiramente fictícia'})
        d=ler('modelos/');novo=next(r['modelo'] for r in d['modelos'] if r['modelo']['codigo']=='LOTE02_FICTICIO');S['modelo']=novo['id'];salvar()
        abrir('modelos/');agir('Publicar '+novo['rotulo'])
        pdf=ctx.request.get(O+'/api/v1/recibos/'+str(S['recibo'])+'/pdf/'+Q)
        assert hashlib.sha256(pdf.body()).hexdigest()==S['pdf_sha256']
    etapa('nova_versao_modelo_publicada_pdf_anterior_preservado',modelos)
    def trilha_acesso():
        abrir('trilha/');csv=ctx.request.get(O+'/api/v1/recibos/trilha/'+Q+'&formato=csv');old=ctx.request.get(O+'/recibos/trilha/'+Q+'&formato=csv');assert csv.status==200 and csv.body()==old.body()
        (B/'evidencias/trilha-jornada-FICTICIA.csv').write_bytes(csv.body())
        page.add_script_tag(path=str(B/'backend/frontend/node_modules/axe-core/axe.min.js'))
        axe=page.evaluate("axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21aa']}})");assert not axe['violations'],[(v['id'],v['impact']) for v in axe['violations']]
        tabela=page.get_by_role('region',name='Origem até documento emitido',exact=True)
        tabela.focus();page.keyboard.press('ArrowRight');assert tabela.evaluate('(e)=>e===document.activeElement')
        page.keyboard.press('Shift+Tab');expect(page.get_by_role('link',name='Exportar trilha CSV')).to_be_focused()
        page.screenshot(path=str(B/'evidencias/lote02-trilha-desktop.png'))
        page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth');page.screenshot(path=str(B/'evidencias/lote02-trilha-celular.png'),full_page=True)
        page.set_viewport_size({'width':1440,'height':1000})
        S['axe_versao']=axe['testEngine']['version']
    etapa('trilha_csv_paridade_teclado_celular_acessibilidade',trilha_acesso)
    def anular():
        login('gestor_demo');abrir('documentos-emitidos/'+str(S['recibo'])+'/');d=ler('documentos-emitidos/'+str(S['recibo'])+'/')
        agir('Anular recibo nº '+str(d['recibo']['numero']),{'Motivo e fonte da decisão':'Anulação fictícia ao encerrar a demonstração integral'})
        with sqlite3.connect('file:'+str(R/'temp/staging.sqlite3')+'?mode=ro',uri=True) as db:
            atual=db.execute('SELECT dados,hash,status FROM recibos_recibo WHERE id=?',(S['recibo'],)).fetchone()
        assert list(atual[:2])==list(S['snapshot_original']) and atual[2]=='anulado'
    etapa('anulacao_autorizada_sem_reescrever_snapshot',anular)
    def negados():
        login('consulta_demo');abrir('documentos/')
        assert not page.locator('details.task-operation').count()
        page.goto(O+'/app/recibos/importacoes/'+Q);expect(page.locator('.alert[role=alert]')).to_contain_text('Seu perfil não permite')
        login('operador_demo');page.goto(O+'/app/recibos/controle-fiscal/'+Q);expect(page.locator('.alert[role=alert]')).to_contain_text('Seu perfil não permite')
        ctx.clear_cookies();page.reload();expect(page.get_by_label('Usuário',exact=True)).to_be_visible()
    etapa('consulta_fiscal_sem_escrita_perfil_negado_sessao_expirada',negados)
    assert not errors,errors
    result={'dados':'EXCLUSIVAMENTE FICTÍCIOS','navegador':browser.version,'origem':O,'etapas':S['etapas'],
            'recibo_ficticio_id':S['recibo'],'pdf_sha256':S['pdf_sha256'],'snapshot_preservado':True,
            'regulacao_por_papeis_distintos':True,'axe_violacoes':[],'erros_pagina':errors,'chamadas_reais_sefaz':0}
    (B/'evidencias/jornada-lote02.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False))
    ctx.close();browser.close()
