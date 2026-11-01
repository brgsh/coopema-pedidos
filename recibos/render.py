"""
Desenho dos recibos em PDF. Cada renderizador é código revisado e testado; o modelo (ModeloRecibo) só escolhe qual e
passa uma configuração com chaves conhecidas. Nada aqui consulta o banco: tudo vem da cópia congelada do recibo
(`dados`), então reimprimir dá sempre o mesmo documento.

`municipal_gravatai_v1`: reprodução do recibo da SMED de Gravataí (PDF de referência da semana 05/10/2026): A4 retrato,
três vias (ESCOLA, SMED, EMPRESA) EMPILHADAS NA MESMA FOLHA. Medidas em pontos tiradas do PDF original.
"""

import io
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from reportlab.lib.colors import Color, black
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase.pdfmetrics import registerFont, stringWidth
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

LOGO = Path(settings.BASE_DIR) / 'pedidos' / 'static' / 'pedidos' / 'logo-completa.jpg'
CINZA = Color(0.749, 0.749, 0.749)
LARGURA, ALTURA = A4

# Geometria de UMA via, em pontos, medida a partir do topo da via (topo da 1ª via = 23,5 pt do topo da folha).
TOPO_PRIMEIRA = 23.5
ALTURA_VIA = 266.2          # distância entre os topos das vias no original
LINHAS_PADRAO = 7           # linhas de produto por via no original
ALTURA_LINHA = 14.5
X_ESQ, X_DIR = 19.0, 576.0
COLUNAS = [118.9, 159.45, 196.2, 240.8, 280.4, 344.5, 402.7, 441.1, 509.85]   # divisórias verticais da tabela
ORDEM_PROGRAMAS = ['EMEF', 'EJA', 'QUILOMBOLA', 'EMEI', 'FILANTROPICAS']
CENTRO_PROGRAMA = {c: (COLUNAS[i] + COLUNAS[i + 1]) / 2 for i, c in enumerate(ORDEM_PROGRAMAS)}
Y_CABECALHO_TABELA = 85.2   # linha que fecha "PERECÍVEIS HORTIFRUTIGRANJEIROS"
Y_PRIMEIRA_LINHA = 99.4     # fim da linha de títulos das colunas
VIAS_PADRAO = ['VIA ESCOLA', 'VIA SMED', 'VIA EMPRESA']
ESCALA_HELVETICA = 94   # % de largura para a Helvetica ocupar o espaço da Trebuchet MS do original


def _fonte(config):
    """Helvetica-Bold (a mais próxima disponível). Uma TTF licenciada (ex.: Trebuchet MS Bold) pode ser configurada."""
    caminho = (config or {}).get('fonte_ttf') or getattr(settings, 'RECIBOS_FONTE_TTF', '')
    if caminho and Path(caminho).exists():
        registerFont(TTFont('ReciboFonte', caminho))
        return 'ReciboFonte'
    return 'Helvetica-Bold'


def reais(valor):
    valor = Decimal(valor).quantize(Decimal('0.01'))
    inteiro, centavos = f'{valor:.2f}'.split('.')
    inteiro = f'{int(inteiro):,}'.replace(',', '.')
    return f'{inteiro},{centavos}'


def quantidade(valor):
    """Uma casa como no original (18,0); mais casas só quando o valor tem (2,25 não vira 2,3)."""
    valor = Decimal(valor)
    if valor == valor.quantize(Decimal('0.1')):
        texto = f'{valor:.1f}'
    else:
        texto = format(valor.normalize(), 'f')
    return texto.replace('.', ',')


def _data(iso, ano_curto=False):
    ano, mes, dia = iso.split('-')
    return f'{dia}/{mes}/{ano[2:] if ano_curto else ano}'


class Folha:
    """Canvas com coordenadas medidas do topo (como no PDF de referência)."""

    def __init__(self, canvas, fonte, escala=100):
        self.c, self.fonte, self.escala = canvas, fonte, escala

    def texto(self, x, topo, tamanho, texto, alinhar='esq', cor=black):
        """`topo` como o pdfplumber mede no original. A Helvetica é ~5% mais larga que a Trebuchet MS do original:
        o texto é comprimido na horizontal (`escala`) para ocupar o mesmo espaço."""
        base = ALTURA - (topo + 0.80 * tamanho)
        largura = stringWidth(texto, self.fonte, tamanho) * self.escala / 100
        if alinhar == 'centro':
            x -= largura / 2
        elif alinhar == 'dir':
            x -= largura
        objeto = self.c.beginText(x, base)
        objeto.setFont(self.fonte, tamanho)
        objeto.setHorizScale(self.escala)
        objeto.setFillColor(cor)
        objeto.textOut(texto)
        self.c.drawText(objeto)

    def caber(self, texto, tamanho, largura):
        """Reduz o corpo só o necessário para não invadir a célula (nunca abaixo de 5 pt)."""
        while tamanho > 5 and stringWidth(texto, self.fonte, tamanho) * self.escala / 100 > largura:
            tamanho -= 0.2
        return tamanho

    def linha(self, x0, y0, x1, y1, espessura=0.5):
        self.c.setLineWidth(espessura)
        self.c.setStrokeColor(black)
        self.c.line(x0, ALTURA - y0, x1, ALTURA - y1)

    def retangulo(self, x0, y0, x1, y1, cor):
        self.c.setFillColor(cor)
        self.c.rect(x0, ALTURA - y1, x1 - x0, y1 - y0, stroke=0, fill=1)


def altura_via(n_linhas):
    return ALTURA_VIA + max(0, n_linhas - LINHAS_PADRAO) * ALTURA_LINHA


def _via_municipal(f, dados, rotulo, t, linhas, config):
    """Desenha uma via com topo em `t` (pt a partir do topo da folha)."""
    fim_tabela = Y_PRIMEIRA_LINHA + linhas * ALTURA_LINHA
    extra = fim_tabela - (Y_PRIMEIRA_LINHA + LINHAS_PADRAO * ALTURA_LINHA)

    # Fundos cinza das colunas de programa e de total (como no original).
    f.retangulo(COLUNAS[0], t + Y_PRIMEIRA_LINHA, COLUNAS[5], t + fim_tabela, CINZA)
    f.retangulo(COLUNAS[8], t + Y_PRIMEIRA_LINHA, X_DIR, t + fim_tabela, CINZA)

    # Moldura e divisões.
    f.linha(X_ESQ, t, X_DIR, t)
    f.linha(X_ESQ, t, X_ESQ, t + Y_CABECALHO_TABELA)
    f.linha(X_DIR, t, X_DIR, t + 261.4 + extra)
    f.linha(X_ESQ, t + 73.1, X_DIR, t + 73.1)
    f.linha(X_ESQ, t + Y_CABECALHO_TABELA, 57.8, t + Y_CABECALHO_TABELA)
    f.linha(COLUNAS[0], t + Y_CABECALHO_TABELA, X_DIR, t + Y_CABECALHO_TABELA)
    f.linha(X_ESQ, t + 99.4, X_ESQ, t + 261.4 + extra)
    for x in COLUNAS:
        f.linha(x, t + Y_CABECALHO_TABELA, x, t + fim_tabela)
    for i in range(linhas + 1):
        f.linha(X_ESQ, t + Y_PRIMEIRA_LINHA + i * ALTURA_LINHA, X_DIR, t + Y_PRIMEIRA_LINHA + i * ALTURA_LINHA)
    rodape = t + fim_tabela
    f.linha(240.8, rodape + 1.2, 240.8, rodape + 47.4)
    f.linha(240.8, rodape + 1.2, X_DIR, rodape + 1.2)
    f.linha(240.8, rodape + 47.2, X_DIR, rodape + 47.2)
    f.linha(57.7, rodape + 27.9, 196.3, rodape + 27.9)
    f.linha(X_ESQ, rodape + 60.4, X_DIR, rodape + 60.4)

    # Logo.
    if LOGO.exists():
        f.c.drawImage(str(LOGO), 57.2, ALTURA - (t + 16.8), width=23.7, height=17.1, preserveAspectRatio=True,
                      anchor='c', mask='auto')

    # Cabeçalho.
    f.texto(312.9, t + 4.9, 10.1, dados['cabecalho'], 'centro')
    f.texto(20.6, t + 19.2, 7.2, 'Número empenho e ano:')
    f.texto(120.5, t + 19.2, 7.2, dados.get('empenhos') or '')
    f.texto(508.3, t + 18.9, 8.2, rotulo, 'dir')
    f.texto(20.6, t + 27.7, 7.2, 'NF:')
    f.texto(59.3, t + 27.7, 7.2, dados.get('notas') or '')
    f.texto(20.6, t + 36.1, 7.2, 'Semana:')
    f.texto(59.3, t + 36.1, 7.2, _data(dados['semana']))
    f.texto(508.3, t + 36.0, 7.2, 'Nº RECIBO', 'dir')
    f.texto(543.4, t + 36.0, 7.2, str(dados['numero']) if dados.get('numero') else 'PRÉVIA', 'centro')
    f.texto(261.0, t + 44.1, 8.2, 'IDENTIFICAÇÃO DA ESCOLA', 'centro')
    f.texto(20.6, t + 52.9, 7.2, 'Escola:')
    f.texto(59.6, t + 52.1, f.caber(dados['escola'], 9.1, 400), dados['escola'])
    f.texto(508.3, t + 52.9, 7.2, 'N° Rota:', 'dir')
    f.texto(543.4, t + 52.9, 7.2, str(dados['rota']) if dados.get('rota') is not None else '', 'centro')
    f.texto(20.6, t + 61.3, 7.2, 'Endereço:')
    f.texto(59.2, t + 61.7, f.caber(dados.get('endereco') or '', 6.2, 510), dados.get('endereco') or '')

    # Tabela.
    f.texto(117.1, t + 76.0, 7.2, 'PERECÍVEIS HORTIFRUTIGRANJEIROS')
    f.texto(20.6, t + 89.1, 7.2, 'Descrição dos produtos')
    f.texto(120.4, t + 89.5, 6.2, 'EMEF')
    for coluna, titulo in (('EJA', 'EJA'), ('QUILOMBOLA', 'QUILOMBOLA'), ('EMEI', 'EMEI'),
                           ('FILANTROPICAS', 'FILANTRÓPICAS I E II')):
        f.texto(CENTRO_PROGRAMA[coluna], t + 89.5, 6.2, titulo, 'centro')
    f.texto(373.6, t + 89.5, 6.2, 'QUANTIDADES', 'centro')
    f.texto(421.9, t + 89.5, 6.2, config.get('titulo_unidade', '(KG)'), 'centro')
    f.texto(475.5, t + 89.5, 6.2, 'VALOR UNITÁRIO (R$)', 'centro')
    f.texto(542.9, t + 89.5, 6.2, 'TOTAL (R$)', 'centro')
    for i, item in enumerate(dados['itens']):
        topo = t + 103.2 + i * ALTURA_LINHA
        f.texto(20.8, topo, f.caber(item['produto'], 8.2, 96), item['produto'])
        if item.get('quantidade') is not None:
            f.texto(CENTRO_PROGRAMA[dados['coluna']], topo + 0.8, 6.2, 'X', 'centro')
            f.texto(373.6, topo, 8.2, quantidade(item['quantidade']), 'centro')
        f.texto(421.9, topo + 0.8, 6.2, item.get('unidade') or '', 'centro')
        if item.get('preco') is not None:
            f.texto(445.3, topo + 0.8, 6.2, 'R$')
            f.texto(506.2, topo + 0.8, 6.2, reais(item['preco']), 'dir')
        elif item.get('quantidade') is not None:   # só aparece em prévia: recibo sem preço não é emitido
            f.retangulo(COLUNAS[7] + 0.6, topo - 3.0, COLUNAS[8] - 0.6, topo + 10.9, Color(1, 0.86, 0.86))
            f.texto(475.5, topo + 0.8, 6.2, 'SEM PREÇO', 'centro', cor=Color(0.72, 0.05, 0.05))
        if item.get('total') is not None:
            f.texto(514.0, topo + 0.8, 6.2, 'R$')
            f.texto(572.4, topo + 0.8, 6.2, reais(item['total']), 'dir')

    # Fecho.
    f.texto(20.6, rodape + 4.0, 7.2, 'Data:')
    f.texto(59.3, rodape + 4.0, 7.2, _data(dados['data'], ano_curto=True))
    f.texto(242.3, rodape + 2.8, 6.2, 'Carimbos:')
    f.texto(20.6, rodape + 17.3, 7.2, 'Ass:')
    f.texto(20.6, rodape + 34.2, 7.2, 'OBS:')
    if dados.get('observacoes'):
        f.texto(59.3, rodape + 34.2, f.caber(dados['observacoes'], 7.2, 180), dados['observacoes'])


def _marca_previa(c):
    c.saveState()
    c.setFillColor(Color(0.85, 0.1, 0.1, alpha=0.18))
    c.setFont('Helvetica-Bold', 54)
    c.translate(LARGURA / 2, ALTURA / 2)
    c.rotate(55)
    c.drawCentredString(0, 0, 'PRÉVIA — NÃO VÁLIDO')
    c.restoreState()


def municipal_gravatai_v1(recibos, config, previa=False):
    """Uma folha por recibo com as três vias empilhadas. Tabela com mais linhas que o original: variante longa
    (vias com a altura que precisarem, cada via inteira numa folha; o operador é avisado na prévia)."""
    buffer = io.BytesIO()
    c = Canvas(buffer, pagesize=A4, pageCompression=1, invariant=1)   # sem data/ID variáveis: reimpressão idêntica
    c.setTitle('Recibos de entrega')
    fonte = _fonte(config)
    vias = config.get('vias') or VIAS_PADRAO
    linhas_minimas = int(config.get('linhas_por_via', LINHAS_PADRAO))
    for dados in recibos:
        f = Folha(c, fonte, float(config.get('escala_horizontal', 100 if fonte != 'Helvetica-Bold' else ESCALA_HELVETICA)))
        linhas = max(linhas_minimas, len(dados['itens']))
        altura = altura_via(linhas)
        if altura > ALTURA - 2 * TOPO_PRIMEIRA:
            raise ValueError(f'{dados["escola"]}: {len(dados["itens"])} produtos não cabem numa via, nem na variante longa.')
        topo = TOPO_PRIMEIRA
        if previa:
            _marca_previa(c)
        for rotulo in vias:
            if topo + altura > ALTURA - 15:      # a via inteira vai para a folha seguinte (nunca partida)
                c.showPage()
                topo = TOPO_PRIMEIRA
                if previa:
                    _marca_previa(c)
            _via_municipal(f, dados, rotulo, topo, linhas, config)
            topo += altura
        c.showPage()
    c.save()
    return buffer.getvalue()


RENDERIZADORES = {'municipal_gravatai_v1': municipal_gravatai_v1}


def cabe_numa_folha(n_itens, config):
    linhas = max(int(config.get('linhas_por_via', LINHAS_PADRAO)), n_itens)
    return TOPO_PRIMEIRA + len(config.get('vias') or VIAS_PADRAO) * altura_via(linhas) <= ALTURA - 15


def gerar_pdf(renderizador, recibos, config, previa=False):
    if renderizador not in RENDERIZADORES:
        raise ValueError(f'Renderizador "{renderizador}" não existe.')
    return RENDERIZADORES[renderizador](recibos, config or {}, previa=previa)
