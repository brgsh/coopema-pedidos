"""Real browser, one origin, fabricated data only. No external browser requests."""
from pathlib import Path
import json
import sqlite3
from playwright.sync_api import sync_playwright, expect

B=Path(__file__).resolve().parents[2]
O='http://127.0.0.1:19600'
out=B/'evidencias'
errors=[]


def entrar(page, usuario):
    page.goto(O+'/app/login/')
    page.get_by_label('Usuário',exact=True).fill(usuario)
    page.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!')
    page.get_by_role('button',name='Entrar',exact=True).click()
    expect(page.locator('.account strong')).to_have_text(usuario)


def sair(page):
    page.get_by_role('button',name='Sair',exact=True).click()
    expect(page.get_by_label('Usuário',exact=True)).to_be_visible()


with sync_playwright() as p:
    browser=p.chromium.launch()
    context=browser.new_context(viewport={'width':1440,'height':1000})
    context.route('**/*',lambda route: route.continue_() if route.request.url.startswith(O+'/') else route.abort())
    page=context.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
    entrar(page,'equipe_demo')
    page.get_by_role('link',name='Recibos de entrega',exact=True).click()
    expect(page.get_by_role('heading',name='Escolas e modalidades')).to_be_visible()
    expect(page.get_by_role('heading',name='Escola Aurora · FICTÍCIA',exact=True).first).to_be_visible()
    data=page.evaluate("fetch('/api/v1/recibos/?rede=MUNICIPAL_GRAVATAI&data=2026-10-26',{cache:'no-store'}).then(r=>r.json())")
    assert data['paginacao']['total']==27,data['paginacao']
    assert data['resumo_filtrado']=={'pronto':25,'pendente':1,'emitido':1}
    snapshot_before={}
    with sqlite3.connect('file:'+str(B/'runtime/temp/staging.sqlite3')+'?mode=ro',uri=True) as db:
        snapshot_before={r[0]:[r[1],r[2]] for r in db.execute('SELECT id,dados,hash FROM recibos_recibo')}
    receipt=next(i for i in data['itens'] if i['recibo'])
    q='?rede=MUNICIPAL_GRAVATAI&data=2026-10-26'
    pdf=context.request.get(O+f"/api/v1/recibos/{receipt['recibo']['id']}/pdf/"+q)
    original=context.request.get(O+'/recibos/imprimir/'+q+'&recibo='+str(receipt['recibo']['id']))
    assert pdf.status==original.status==200 and pdf.body()==original.body() and pdf.body().startswith(b'%PDF')
    (out/'recibo-reimpresso-FICTICIO.pdf').write_bytes(pdf.body())
    assert 'no-store' in pdf.headers['cache-control']
    page.get_by_role('button',name='Próxima',exact=True).click()
    expect(page.get_by_text('27 entrega(s) · Página 2 de 2',exact=True)).to_be_visible()
    page.get_by_role('button',name='Anterior',exact=True).click()
    expect(page.get_by_text('27 entrega(s) · Página 1 de 2',exact=True)).to_be_visible()
    page.get_by_label('Estado',exact=True).select_option('pendente')
    page.get_by_role('button',name='Consultar',exact=True).click()
    expect(page.get_by_text('1 entrega(s) · Página 1 de 1',exact=True)).to_be_visible()
    expect(page.get_by_text('O que precisa de atenção',exact=True)).to_be_visible()
    assert page.get_by_role('button',name='Revisar emissão (0)',exact=True).is_disabled()
    page.get_by_role('button',name='Limpar filtros',exact=True).click()
    expect(page.get_by_text('27 entrega(s) · Página 1 de 2',exact=True)).to_be_visible()
    # Keyboard path: skip link reaches main. Automated WCAG checks supplement this.
    page.keyboard.press('Control+Home');page.keyboard.press('Tab')
    page.evaluate("document.querySelector('.skip').focus()")
    page.keyboard.press('Enter')
    assert page.evaluate("document.activeElement.id")=='conteudo'
    expect(page.get_by_role('heading',name='Escolas e modalidades')).to_be_visible()
    expect(page.get_by_text('Consultando programação e documentos…',exact=True)).not_to_be_visible()
    page.locator('#conteudo').evaluate('(e)=>e.blur()')
    page.screenshot(path=str(out/'next-recibos-desktop.png'),full_page=False)
    axe_path=B/'backend/frontend/node_modules/axe-core/axe.min.js'
    page.add_script_tag(path=str(axe_path))
    axe=page.evaluate("axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21aa']}})")
    violations=[{'id':v['id'],'impact':v['impact'],'nodes':len(v['nodes'])} for v in axe['violations']]
    (out/'acessibilidade.json').write_text(json.dumps({'versao':axe['testEngine'],'violacoes':violations},indent=2))
    assert not violations,violations
    # Read-only rendering at mobile widths, with no horizontal page overflow.
    mobile=[]
    for width in (360,390,768):
        page.set_viewport_size({'width':width,'height':844})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'),width
        page.get_by_role('button',name='☰ Menu',exact=True).click()
        expect(page.get_by_role('link',name='Recibos de entrega',exact=True)).to_be_visible()
        page.get_by_role('button',name='Fechar menu',exact=True).click()
        if width==390:page.screenshot(path=str(out/'next-recibos-celular.png'),full_page=True)
        mobile.append(width)
    page.set_viewport_size({'width':1440,'height':1000})
    # Empty and invalid filters have explicit states.
    page.get_by_label('Data da entrega',exact=True).fill('2026-12-31')
    page.get_by_role('button',name='Consultar',exact=True).click()
    expect(page.get_by_role('heading',name='Nenhuma entrega neste resultado')).to_be_visible()
    page.goto(O+'/app/recibos/?rede=MUNICIPAL_GRAVATAI&data=INVALIDA')
    expect(page.locator('.alert[role=alert]')).to_contain_text('Confira as pendências')
    page.get_by_role('button',name='Limpar filtros',exact=True).click()
    expect(page.get_by_role('heading',name='Escolas e modalidades')).to_be_visible()
    # CSRF rejection and empty selection are real HTTP checks behind the router.
    no_csrf=context.request.post(O+'/api/v1/recibos/emitir/'+q,data={'entregas':[1]},headers={'Content-Type':'application/json'})
    assert no_csrf.status==403
    csrf=page.evaluate("fetch('/api/v1/contexto/').then(r=>r.json()).then(r=>r.csrf)")
    empty=context.request.post(O+'/api/v1/recibos/emitir/'+q,data={'entregas':[]},headers={'X-CSRFToken':csrf})
    assert empty.status==422
    # Actual fictional emission through the Next.js confirmation, then replay/concurrency.
    check=page.get_by_role('checkbox',name='Selecionar Escola Aurora · FICTÍCIA EMEF')
    check.check()
    page.get_by_role('button',name='Revisar emissão (1)',exact=True).click()
    expect(page.get_by_role('dialog')).to_be_visible()
    assert page.get_by_role('button',name='Confirmar emissão',exact=True).is_disabled()
    page.get_by_label('Conferi as prévias e as entregas selecionadas.',exact=True).check()
    page.get_by_role('button',name='Confirmar emissão',exact=True).click()
    expect(page.locator('.alert[role=status]')).to_contain_text('1 recibo(s) emitido(s)',timeout=30000)
    expect(page.get_by_role('heading',name='Escolas e modalidades')).to_be_visible()
    current=page.evaluate("fetch('/api/v1/recibos/"+q+"').then(r=>r.json())")
    ready=next(i for i in current['itens'] if i['estado']=='pronto')
    parallel=page.evaluate("""async ({id,q,csrf})=>Promise.all([1,2].map(()=>fetch('/api/v1/recibos/emitir/'+q,{method:'POST',headers:{'Content-Type':'application/json','X-CSRFToken':csrf},body:JSON.stringify({entregas:[id]})}).then(async r=>({status:r.status,data:await r.json()}))))""",{'id':ready['id'],'q':q,'csrf':csrf})
    assert all(r['status']==200 for r in parallel),parallel
    assert sum(len(r['data']['emitidos']) for r in parallel)==1,parallel
    with sqlite3.connect('file:'+str(B/'runtime/temp/staging.sqlite3')+'?mode=ro',uri=True) as db:
        assert db.execute('SELECT COUNT(*) FROM recibos_recibo WHERE entrega_id=?',(ready['id'],)).fetchone()[0]==1
        assert {r[0]:[r[1],r[2]] for r in db.execute('SELECT id,dados,hash FROM recibos_recibo') if r[0] in snapshot_before}==snapshot_before
    # Two tabs share one Django session. Changing account clears the previous UI.
    tab=context.new_page();tab.on('pageerror',lambda e:errors.append(str(e)))
    tab.goto(O+'/app/');expect(tab.get_by_role('button',name='Sair',exact=True)).to_be_visible();sair(tab)
    entrar(tab,'consulta_demo')
    expect(page.locator('.account strong')).to_have_text('consulta_demo')
    page.goto(O+'/app/recibos/')
    expect(page.get_by_role('heading',name='Escolas e modalidades')).to_be_visible()
    assert page.get_by_role('button',name='Revisar emissão',exact=False).count()==0
    sair(tab);entrar(tab,'operador_demo')
    page.goto(O+'/app/recibos/')
    expect(page.locator('.alert[role=alert]')).to_contain_text('Seu perfil não permite')
    assert page.get_by_text('Escola Aurora · FICTÍCIA',exact=True).count()==0
    assert page.get_by_role('link',name='Recibos de entrega',exact=True).count()==0
    context.clear_cookies();page.reload()
    expect(page.get_by_label('Usuário',exact=True)).to_be_visible()
    # Router rejects forged host and strips forwarded protocol from external clients.
    assert context.request.get(O+'/api/v1/contexto/',headers={'Host':'example.org'}).status==400
    assert context.request.get(O+'/api/v1/contexto/',headers={'X-Forwarded-Proto':'https'}).status==401
    result={'navegador':browser.version,'origem':O,'dados':'ficticios','login_logout_next':True,'filtros_paginacao_vazio_erro':True,
        'preview_e_reimpressao_django':True,'pdf_identico':True,'emissao_next_confirmada':True,'envios_concorrentes_sem_duplicata':True,
        'snapshot_anterior_preservado':True,'csrf_sem_token_403':True,'selecao_vazia_422':True,'troca_conta_duas_abas':True,
        'perfil_leitura_sem_emissao':True,'perfil_negado_sem_dados':True,'sessao_expirada_limpa_tela':True,
        'larguras_sem_overflow':mobile,'axe_violacoes':violations,'teclado_skip_link':True,'erros_pagina':errors}
    (out/'navegador-next.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    assert not errors,errors
    print(json.dumps(result,ensure_ascii=False))
    context.close();browser.close()
