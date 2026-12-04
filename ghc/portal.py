"""
Leitura do portal do fornecedor do GHC (https://web-app.ghc.com.br/fornecedor/).

O portal não tem API: são páginas PHP. Aqui só há LEITURA. Ficam de fora, de propósito, o formulário que abre uma
AFM nova pela primeira vez (marca como "visualizada" no GHC), o envio da AFM por e-mail e a criação do usuário do
Workflow. Login com CNPJ e senha do servidor (GHC_CNPJ e GHC_SENHA em /etc/coopema-pedidos/env); cada sincronização
entra, lê e sai.

Leitura das páginas adaptada do cliente que a COOPEMA levantou do portal (2026-12). Se o GHC mudar o site, a leitura
falha com PortalMudou em vez de importar errado.
"""
from __future__ import annotations

import html as _html
import re
import time
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser

import requests

BASE_URL = 'https://web-app.ghc.com.br/fornecedor/'
ORIGEM = 'https://web-app.ghc.com.br'
UNIDADES = {1: 'Hospital Nossa Senhora da Conceição', 2: 'Hospital Cristo Redentor', 3: 'Hospital Fêmina',
            6: 'Hospital Federal de Bonsucesso'}
PAGAS, A_PAGAR = 1, 2
JANELA_DIAS = 180  # o portal ignora, sem erro, pesquisas de mais de ~6 meses
HEADERS = {
    'User-Agent': 'COOPEMA-sistema/1.0 (leitura do portal do fornecedor; contato: coopemars@gmail.com)',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'pt-BR,pt;q=0.9',
}


class ErroPortal(Exception):
    """Falha de acesso: sem senha, senha errada, portal fora do ar."""


class PortalMudou(ErroPortal):
    """A página não tem o formato esperado: o GHC mudou o site."""


# ─── Ajudantes de HTML (só biblioteca padrão) ────────────────────────────────

def _limpar(texto):
    return re.sub(r'\s+', ' ', _html.unescape(texto or '')).replace('\xa0', ' ').strip()


def _sem_tags(trecho):
    trecho = re.sub(r'<br\s*/?>', '\n', trecho or '', flags=re.I)
    return _limpar(re.sub(r'<[^>]+>', ' ', trecho))


def dinheiro(texto):
    """'1.634,00' → Decimal('1634.00'); vazio → None."""
    v = (texto or '').strip().replace('R$', '').strip()
    if not v:
        return None
    try:
        return Decimal(v.replace('.', '').replace(',', '.'))
    except InvalidOperation:
        return None


def dia(texto):
    """'03/12/2026', '03/12/26', '3.12.2026' → date; o que não for data → None."""
    m = re.search(r'(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})(?!\d)', texto or '')
    if not m:
        return None
    d, mes, ano = (int(x) for x in m.groups())
    if ano < 100:
        ano += 2000
    try:
        return datetime(ano, mes, d).date()
    except ValueError:
        return None


def data_da_afm(texto):
    """Data da AFM no texto do documento: 'DATA:' (com ou sem complemento) ou, na falta, 'EMITIDA EM'."""
    for padrao in (r'DATA[^:|\n\d]{0,20}:\s*([\d/.-]{6,10})', r'EMITIDA EM\s*:?\s*([\d/.-]{6,10})',
                   r'(?<![\d/])(\d{2}/\d{2}/\d{2,4})(?![\d/])'):
        m = re.search(padrao, texto or '', re.I)
        if m and dia(m.group(1)):
            return dia(m.group(1))
    return None


class _Tabelas(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tabelas, self._pilha = [], []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == 'table':
            t = {'attrs': dict(attrs), 'linhas': [], '_celula': None}
            if self._pilha and self._pilha[-1]['_celula'] is not None:
                self._pilha[-1]['_celula']['tabelas'].append(t)
            self.tabelas.append(t)
            self._pilha.append(t)
        elif not self._pilha:
            return
        elif tag == 'tr':
            self._pilha[-1]['linhas'].append([])
            self._pilha[-1]['_celula'] = None
        elif tag in ('td', 'th'):
            t = self._pilha[-1]
            if not t['linhas']:
                t['linhas'].append([])
            celula = {'texto': '', 'tabelas': []}
            t['linhas'][-1].append(celula)
            t['_celula'] = celula
        elif tag == 'br' and self._pilha[-1]['_celula'] is not None:
            self._pilha[-1]['_celula']['texto'] += '\n'

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == 'table' and self._pilha:
            self._pilha.pop()
        elif tag in ('td', 'th') and self._pilha:
            self._pilha[-1]['_celula'] = None

    def handle_data(self, data):
        if self._pilha and self._pilha[-1]['_celula'] is not None:
            self._pilha[-1]['_celula']['texto'] += data


def tabelas(texto_html):
    p = _Tabelas()
    p.feed(texto_html)
    for t in p.tabelas:
        t.pop('_celula', None)
        for linha in t['linhas']:
            for c in linha:
                c['texto'] = '\n'.join(_limpar(x) for x in c['texto'].split('\n')).strip()
    return p.tabelas


def _textos(linha):
    return [c['texto'] for c in linha]


# ─── Leitura das páginas (funções puras, testáveis sem rede) ─────────────────

def ler_nfs(h, data1, data2):
    """Página nf.php depois da pesquisa → {'titulo', 'mensagem', 'notas': [...]}."""
    saida = {'titulo': None, 'mensagem': None, 'notas': []}
    m = re.search(r'<div class="alert alert-warning[^"]*">(.*?)</div>', h, re.S)
    if m:
        saida['mensagem'] = _sem_tags(m.group(1))
    m = re.search(r'<BR>(Notas Fiscais[^<]+)<BR>', h, re.I)
    if m:
        saida['titulo'] = _limpar(m.group(1))
        if f'de {data1:%d/%m/%Y} a {data2:%d/%m/%Y}' not in saida['titulo']:
            raise PortalMudou(f'O portal devolveu outra pesquisa ({saida["titulo"]}) em vez de '
                              f'{data1:%d/%m/%Y} a {data2:%d/%m/%Y}.')
    tabela = next((t for t in tabelas(h) if t['attrs'].get('id') == 'tbl1'), None)
    if tabela is None:
        if saida['titulo'] is None and saida['mensagem'] is None:
            raise PortalMudou('A página de notas fiscais não tem a tabela nem a mensagem esperadas.')
        return saida
    chaves = ['processo', 'nota_fiscal', 'vencimento', 'pagamento', 'valor_emitido', 'valor_pago', 'valor_retido',
              'ob', 'data_ob']
    ultima = None
    for linha in tabela['linhas']:
        textos = _textos(linha)
        if not textos or 'Processo' in textos:
            continue
        internas = [t for c in linha for t in c['tabelas']]
        if internas:  # retenções da nota de cima
            linhas = internas[0]['linhas']
            if len(linhas) >= 2 and ultima is not None:
                nomes, valores = _textos(linhas[0]), _textos(linhas[1])
                ultima['retencoes'] = {n: (str(dinheiro(v)) if dinheiro(v) is not None else None) if n != '%RET' else v
                                       for n, v in zip(nomes, valores) if n}
            continue
        if re.match(r'^\d+/\d+$', textos[0]):
            r = dict(zip(chaves, textos))
            for k in ('valor_emitido', 'valor_pago', 'valor_retido'):
                r[k] = dinheiro(r.get(k))
            for k in ('vencimento', 'pagamento', 'data_ob'):
                r[k] = dia(r.get(k))
            r.setdefault('ob', '')
            r['retencoes'] = {}
            saida['notas'].append(r)
            ultima = r
        else:
            ultima = None
    return saida


def ler_afms_pendentes(h):
    """afm.php → AFMs listadas por unidade. As que têm link ainda não foram abertas no portal."""
    m = re.search(r'<div id="afms-content">(.*?)</div>\s*<hr', h, re.S)
    if m is None:
        if 'afms-content' not in h:
            raise PortalMudou('A página de AFMs não tem a lista esperada.')
        return []
    saida = []
    for bloco in re.split(r'<hr[^>]*>', m.group(1)):
        um = re.search(r'<h4[^>]*>(.*?)</h4>', bloco, re.S)
        unidade = _sem_tags(um.group(1)) if um else ''
        grupo = ''
        for parte in re.split(r'(<b>.*?</b>)', bloco, flags=re.S | re.I):
            if parte.lower().startswith('<b>'):
                grupo = _sem_tags(parte)
                continue
            for linha in re.split(r'<br\s*/?>', parte, flags=re.I):
                texto = _sem_tags(linha)
                n = re.match(r'^(\d+/\d+)', texto)
                if not n:
                    continue
                saida.append({'unidade': unidade, 'grupo': grupo, 'numero': n.group(1), 'texto': texto,
                              'nova': bool(re.search(r"href=['\"]", linha))})
    return saida


def ler_arquivo_afms(h):
    """afm_dir.php → AFMs já abertas: [{'id', 'numero', 'texto'}]."""
    saida = []
    for m in re.finditer(r'<a href="afm_dir\.php\?abrir=(\d+)"[^>]*data-numero="(\d+)"[^>]*>'
                         r'<span[^>]*>([^<]+)</span>\s*(.*?)</a>', h, re.S):
        saida.append({'id': int(m.group(1)), 'numero': m.group(3).strip(), 'texto': _sem_tags(m.group(4))})
    if not saida and 'afm_dir.php' not in h and 'Nenhum' not in h:
        raise PortalMudou('A página do arquivo de AFMs não tem a lista esperada.')
    return saida


def ler_afm(h):
    """Documento da AFM → cabeçalho, itens e o texto linha a linha (para conferir na tela)."""
    linhas = []
    for t in tabelas(h):
        for linha in t['linhas']:
            textos = _textos(linha)
            if any(textos):
                linhas.append(textos)
    texto = '\n'.join(' | '.join(x) for x in linhas)

    def rx(padrao):
        m = re.search(padrao, texto)
        return _limpar(m.group(1)) if m else ''

    afm = {
        'emitente': linhas[0][0] if linhas and linhas[0] else '',
        'numero': rx(r'Numero:\s*([\d/]+)'), 'data': data_da_afm(texto),
        'processo': rx(r'Processo\s+([\d/]+)'), 'cnpj_emitente': rx(r'CNPJ - ([\d./-]+) \| AUTORIZA'),
        'grupo': rx(r'Grupo:\s*([^|\n]+)'), 'contrato': rx(r'Contrato:\s*([\d/]+)'),
        'vigencia': rx(r'Vig\S*ncia:\s*([\d/]+ a [\d/]+)'), 'empenho': rx(r'Empenho:\s*(\S+)'),
        'local_entrega': rx(r'LOCAL DE ENTREGA\s*([^|\n]+)'), 'recebimento': rx(r'RECEBIMENTO DE MERCADORIAS:\s*([^|\n]+)'),
        'condicoes_pagamento': '', 'prazo_entrega': '', 'total': None, 'itens': [],
        'texto': '\n'.join(' | '.join(c for c in x if c) for x in linhas),
    }
    item = None
    for i, celulas in enumerate(linhas):
        if celulas and celulas[0] == 'N.ITENS' and i + 1 < len(linhas):
            prox = linhas[i + 1]
            afm['condicoes_pagamento'] = prox[1] if len(prox) > 1 else ''
            afm['prazo_entrega'] = prox[3] if len(prox) > 3 else ''
            afm['total'] = dinheiro(prox[-1])
            item = None
            continue
        if len(celulas) >= 7 and re.match(r'^\d+$', celulas[0]):
            item = {'item': int(celulas[0]), 'especificacao': celulas[1], 'codigo': celulas[2], 'unidade': celulas[3],
                    'quantidade': dinheiro(celulas[4]), 'valor_unitario': dinheiro(celulas[5]),
                    'valor_total': dinheiro(celulas[6]), 'marca': '', 'obs': ''}
            afm['itens'].append(item)
        elif item is not None and len(celulas) >= 2 and celulas[0] == '' and celulas[1] \
                and not celulas[1].startswith('UNITARIO'):
            item['especificacao'] += celulas[1]
        elif item is not None and len(celulas) == 1 and celulas[0].startswith('-'):
            for chave, rotulo in (('marca', 'MARCA:'), ('obs', 'OBS.:')):
                if rotulo in celulas[0]:
                    item[chave] = celulas[0].split(rotulo, 1)[1].strip()
    if not afm['numero'] or not afm['itens']:
        raise PortalMudou('O documento da AFM não tem número ou itens no formato esperado.')
    return afm


def ler_retencoes(h):
    """retencao.php → [{'emp', 'ano', 'titulo'}]."""
    return [{'emp': int(m.group(1)), 'ano': int(m.group(2)), 'titulo': _sem_tags(m.group(3))}
            for m in re.finditer(r"href='retencao_doc\.php\?emp=(\d+)&(?:amp;)?ano=(\d+)'[^>]*>(.*?)</A>", h, re.S | re.I)]


def ler_comprovante(h):
    """Comprovante anual de retenção → códigos (IR/CSLL/COFINS/PIS) com os meses e os totais."""
    saida = {'fonte_pagadora': '', 'codigos': []}
    tabs = tabelas(h)
    for t in tabs:
        linhas = [_textos(x) for x in t['linhas'] if any(_textos(x))]
        for i, r in enumerate(linhas):
            if r and r[0].startswith('1. Fonte') and i + 2 < len(linhas) and len(linhas[i + 2]) > 1:
                saida['fonte_pagadora'] = f'{linhas[i + 2][1]} ({linhas[i + 2][0]})'
    atual = None
    for t in tabs:
        for r in (_textos(x) for x in t['linhas']):
            if len(r) == 1 and re.match(r'^\d{4} - ', r[0]):
                atual = {'codigo': r[0], 'meses': [], 'pago': None, 'retido': None}
                saida['codigos'].append(atual)
            elif atual is not None and len(r) == 4 and r[1]:
                pago, retido = dinheiro(r[2]), dinheiro(r[3])
                if r[1].upper() == 'TOTAIS':
                    atual['pago'], atual['retido'] = str(pago or 0), str(retido or 0)
                else:
                    atual['meses'].append({'mes': r[1], 'pago': str(pago or 0), 'retido': str(retido or 0)})
    return saida


def ler_tarefas(h):
    saida = []
    for t in tabelas(h):
        for r in t['linhas']:
            tx = _textos(r)
            if len(tx) >= 3 and tx[0] and tx[0] != 'Solicitação':
                saida.append({'solicitacao': tx[0], 'tarefa': tx[1], 'vencimento': tx[2]})
    return saida


# ─── Sessão ──────────────────────────────────────────────────────────────────

def _pagina_de_login(texto):
    return 'name="senha"' in texto and ('type="password"' in texto or 'Faça o seu login' in texto)


class Portal:
    """Uma sessão no portal. Use com `with Portal(cnpj, senha) as p:` (entra e sai)."""

    def __init__(self, cnpj, senha, *, timeout=60, pausa=1.0):
        if not cnpj or not senha:
            raise ErroPortal('O acesso ao portal do GHC não está configurado: falta GHC_CNPJ ou GHC_SENHA em '
                             '/etc/coopema-pedidos/env.')
        self.cnpj, self.senha, self.timeout, self.pausa = cnpj, senha, timeout, pausa
        self.sessao = requests.Session()
        self.sessao.headers.update(HEADERS)

    def __enter__(self):
        self.entrar()
        return self

    def __exit__(self, *exc):
        try:
            self.sessao.get(BASE_URL + '?sair=1', timeout=self.timeout)
        except requests.RequestException:
            pass
        self.sessao.close()

    def entrar(self):
        try:
            self.sessao.get(BASE_URL, timeout=self.timeout)
            r = self.sessao.post(BASE_URL, data={'cnpj': self.cnpj, 'senha': self.senha},
                                 headers={'Referer': BASE_URL, 'Origin': ORIGEM}, timeout=self.timeout)
        except requests.RequestException as e:
            raise ErroPortal(f'Portal do GHC fora do ar ou sem rede: {e}') from e
        if _pagina_de_login(r.content.decode('utf-8', errors='replace')):
            raise ErroPortal('O portal do GHC recusou o CNPJ/senha configurados no servidor.')

    def _pedir(self, metodo, caminho, *, renovar=True, **kw):
        kw.setdefault('timeout', self.timeout)
        cab = kw.pop('headers', {})
        cab.setdefault('Referer', BASE_URL + 'inicio.php')
        time.sleep(self.pausa)  # sem pressa: o portal é pequeno
        r = None
        for tentativa in range(4):  # o portal dá erro 500 de vez em quando
            try:
                r = self.sessao.request(metodo, BASE_URL + caminho, headers=cab, **kw)
            except requests.RequestException as e:
                if tentativa == 3:
                    raise ErroPortal(f'Portal do GHC não respondeu ({caminho}): {e}') from e
                time.sleep(2 * (tentativa + 1))
                continue
            if r.status_code < 500 or tentativa == 3:
                break
            time.sleep(2 * (tentativa + 1))
        if r.status_code >= 400:
            raise ErroPortal(f'Portal do GHC respondeu {r.status_code} em {caminho}.')
        texto = r.content.decode('utf-8', errors='replace')
        if 'html' in r.headers.get('content-type', '') and _pagina_de_login(texto):
            if not renovar:
                raise ErroPortal('A sessão no portal do GHC caiu e não voltou.')
            self.entrar()
            return self._pedir(metodo, caminho, renovar=False, headers=cab, **kw)
        return r, texto

    def html(self, caminho, **kw):
        return self._pedir('GET', caminho, **kw)[1]

    # Leituras
    def nfs(self, emp, tipo, inicio, fim):
        """Notas do período em janelas de 180 dias, sem repetir."""
        vistas, notas, atual = set(), [], inicio
        while atual <= fim:
            ate = min(atual + timedelta(days=JANELA_DIAS - 1), fim)
            _, h = self._pedir('POST', 'nf.php', data={'pesquisar': '1', 'emp': str(emp), 'tipo': str(tipo),
                                                        'data1': f'{atual:%d/%m/%Y}', 'data2': f'{ate:%d/%m/%Y}'},
                               headers={'Referer': BASE_URL + 'nf.php', 'Origin': ORIGEM})
            for n in ler_nfs(h, atual, ate)['notas']:
                chave = (n['processo'], n['nota_fiscal'], n['ob'], n['vencimento'], n['valor_emitido'])
                if chave not in vistas:
                    vistas.add(chave)
                    notas.append(n)
            atual = ate + timedelta(days=1)
        return notas

    def afms_pendentes(self):
        return ler_afms_pendentes(self.html('afm.php'))

    def arquivo_afms(self):
        return ler_arquivo_afms(self.html('afm_dir.php'))

    def afm(self, id_portal):
        h = self.html('afm_dir.php', params={'abrir': id_portal},
                      headers={'X-Requested-With': 'XMLHttpRequest', 'Referer': BASE_URL + 'afm_dir.php'})
        return ler_afm(h)

    def retencoes(self):
        return ler_retencoes(self.html('retencao.php'))

    def comprovante(self, emp, ano):
        return ler_comprovante(self.html('retencao_doc.php', params={'emp': emp, 'ano': ano},
                                         headers={'X-Requested-With': 'XMLHttpRequest',
                                                  'Referer': BASE_URL + 'retencao.php'}))

    def tarefas(self):
        return ler_tarefas(self.html('workflow.php', params={'wftarefas': 1},
                                     headers={'X-Requested-With': 'XMLHttpRequest', 'Referer': BASE_URL + 'workflow.php'}))
