"""Password UI roundtrip on an explicitly fictitious account, restores its fixture password."""
from pathlib import Path
import json
from playwright.sync_api import sync_playwright, expect

B=Path(__file__).resolve().parents[2]
O='http://127.0.0.1:19200'
original='Ensaio-ficticio-2026!'
nova='Outra-ficticia-789-A!'
with sync_playwright() as pw:
    browser=pw.chromium.launch()
    ctx=browser.new_context(locale='pt-BR',viewport={'width':390,'height':844})
    ctx.route('**/*',lambda r:r.continue_() if r.request.url.startswith(O+'/') else r.abort())
    page=ctx.new_page()
    def entrar(senha):
        page.goto(O+'/app/login/')
        page.get_by_label('Usuário',exact=True).fill('operador_demo')
        page.get_by_label('Senha',exact=True).fill(senha)
        page.get_by_role('button',name='Entrar',exact=True).click()
        expect(page.locator('.account strong')).to_have_text('operador_demo')
    def trocar(atual,proxima):
        page.goto(O+'/app/senha/')
        page.get_by_label('Senha atual',exact=True).fill(atual)
        page.get_by_label('Nova senha',exact=True).fill(proxima)
        page.get_by_label('Repita a nova senha',exact=True).fill(proxima)
        page.get_by_role('button',name='Salvar senha',exact=True).click()
    entrar(original)
    trocar('senha-errada',nova)
    expect(page.locator('.alert[role=alert]')).to_contain_text('Confira os campos de senha')
    trocar(original,nova)
    expect(page.locator('.account strong')).to_have_text('operador_demo')
    page.get_by_role('button',name='Sair',exact=True).click()
    expect(page.get_by_label('Usuário',exact=True)).to_be_visible()
    entrar(nova)
    trocar(nova,original)
    expect(page.locator('.account strong')).to_have_text('operador_demo')
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    result={'conta':'operador_demo FICTÍCIA','locale':'pt-BR','largura':390,'senha_atual_incorreta_rejeitada':True,
            'nova_senha_autentica':True,'sessao_preservada':True,'senha_fixture_restabelecida':True}
    (B/'evidencias/senha-navegador.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps(result,ensure_ascii=False));ctx.close();browser.close()
