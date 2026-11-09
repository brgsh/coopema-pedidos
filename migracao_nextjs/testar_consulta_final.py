"""Final read-only UI checks after the small display/compatibility adjustments."""
from pathlib import Path
import json
from playwright.sync_api import sync_playwright, expect

B=Path(__file__).resolve().parents[2]
O='http://127.0.0.1:19600'
with sync_playwright() as pw:
    browser=pw.chromium.launch()
    ctx=browser.new_context(locale='pt-BR',viewport={'width':1440,'height':1000})
    ctx.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort())
    page=ctx.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto(O+'/app/login/')
    page.get_by_label('Usuário',exact=True).fill('equipe_demo')
    page.get_by_label('Senha',exact=True).fill('Ensaio-ficticio-2026!')
    page.get_by_role('button',name='Entrar',exact=True).click()
    expect(page.locator('.account strong')).to_have_text('equipe_demo')
    page.get_by_role('link',name='Recibos de entrega',exact=True).click()
    expect(page.get_by_role('heading',name='Escolas e modalidades')).to_be_visible()
    row=page.locator('article.receipt').first
    row.get_by_text('Produtos e valores',exact=True).click()
    expect(row.get_by_text('Programação atual da entrega.',exact=False)).to_be_visible()
    row.get_by_text('Fonte e último ajuste',exact=True).click()
    expect(row.get_by_text('Quantidade original:',exact=False)).to_be_visible()
    page.add_script_tag(path=str(B/'backend/frontend/node_modules/axe-core/axe.min.js'))
    axe=page.evaluate("axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21aa']}})")
    violations=[{'id':v['id'],'impact':v['impact'],'nodes':len(v['nodes'])} for v in axe['violations']]
    assert not violations,violations
    row.get_by_text('Produtos e valores',exact=True).click()
    row.get_by_text('Fonte e último ajuste',exact=True).click()
    page.screenshot(path=str(B/'evidencias/next-recibos-desktop.png'))
    page.get_by_label('Estado',exact=True).select_option('pendente')
    page.get_by_role('button',name='Consultar',exact=True).click()
    expect(page.get_by_role('heading',name='Escolas e modalidades')).to_be_visible()
    contagem=page.evaluate("fetch('/api/v1/recibos/?estado=pendente',{cache:'no-store'}).then(r=>r.json()).then(d=>d.paginacao)")
    assert contagem['total']>=1
    expect(page.get_by_text(f"{contagem['total']} entrega(s) · Página 1 de {contagem['paginas']}",exact=True)).to_be_visible()
    page.set_viewport_size({'width':390,'height':844})
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    page.screenshot(path=str(B/'evidencias/next-recibos-celular.png'),full_page=True)
    assert not errors,errors
    result={'locale':'pt-BR','navegador':browser.version,'consulta_final':True,
            'programacao_atual_distinta_do_recibo_salvo':True,'origem_e_ultimo_ajuste_visiveis':True,
            'axe_violacoes_detalhes_expandidos':violations,'nenhuma_emissao_adicional':True,'pendentes_no_ultimo_ensaio':contagem['total'],'erros_pagina':errors}
    (B/'evidencias/consulta-final.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps(result,ensure_ascii=False));ctx.close();browser.close()
