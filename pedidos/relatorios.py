"""Relatórios em Excel (openpyxl)."""

import io
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from django.utils import timezone
from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

LOGO = Path(__file__).parent / 'static' / 'pedidos' / 'logo-completa.jpg'

MARROM = 'FF5C3A1E'
VERDE = 'FF2E7D32'
VERMELHO = 'FFB71C1C'
BRANCO = 'FFFFFFFF'
FUNDO_PAR = PatternFill('solid', fgColor='FFF5F5F5')
FUNDO_CANCELADO = PatternFill('solid', fgColor='FFFFEBEE')
FUNDO_TOTAL = PatternFill('solid', fgColor='FFEFEBE9')
FMT_REAIS = '"R$" #,##0.00'
FMT_QTD = '#,##0.00'


def _borda(estilo='thin'):
    lado = Side(style=estilo)
    return Border(left=lado, right=lado, top=lado, bottom=lado)


def _cabecalho_documento(ws, titulo, ultima_coluna):
    if LOGO.exists():
        img = XLImage(str(LOGO))
        img.width, img.height = 95, 80  # mesma proporção da imagem (711×600)
        ws.add_image(img, 'A1')
        ws.row_dimensions[1].height = 60
    textos = [
        ('COOPEMA — Cooperativa dos Pequenos Produtores de Morungava', Font(bold=True, name='Arial', size=13, color=MARROM)),
        (titulo, Font(bold=True, name='Arial', size=11, color=VERDE)),
        (f'Gerado em: {timezone.localtime():%d/%m/%Y às %H:%M}', Font(name='Arial', size=9, color='FF888888')),
    ]
    for linha, (texto, fonte) in enumerate(textos, 1):
        ws.merge_cells(f'B{linha}:{ultima_coluna}{linha}')
        celula = ws[f'B{linha}']
        celula.value = texto
        celula.font = fonte
        celula.alignment = Alignment(vertical='center')


def _linha_titulos(ws, linha, titulos, larguras):
    for col, (titulo, largura) in enumerate(zip(titulos, larguras), 1):
        c = ws.cell(row=linha, column=col, value=titulo)
        c.font = Font(bold=True, color=BRANCO, name='Arial', size=10)
        c.fill = PatternFill('solid', fgColor=MARROM)
        c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        c.border = _borda()
        ws.column_dimensions[get_column_letter(col)].width = largura
    ws.row_dimensions[linha].height = 30


def _celula(ws, linha, col, valor, alinhamento='left', formato=None):
    c = ws.cell(row=linha, column=col, value=valor)
    c.font = Font(name='Arial', size=9)
    c.alignment = Alignment(horizontal=alinhamento, vertical='center')
    c.border = _borda('hair')
    if formato:
        c.number_format = formato
    return c


def _linha_total(ws, linha, rotulo, ate_coluna, coluna_valor, valor):
    ws.merge_cells(f'A{linha}:{get_column_letter(ate_coluna)}{linha}')
    for col, conteudo in ((1, rotulo), (coluna_valor, valor)):
        c = ws.cell(row=linha, column=col, value=conteudo)
        c.font = Font(bold=True, name='Arial', size=10, color=MARROM)
        c.fill = FUNDO_TOTAL
        c.alignment = Alignment(horizontal='right', vertical='center')
        c.border = _borda()
    ws.cell(row=linha, column=coluna_valor).number_format = FMT_REAIS


def _aba_pedidos(ws, pedidos, titulo):
    titulos = ['Nº pedido', 'Cliente', 'Feito em', 'Entrega', 'Produto', 'Quantidade', 'Unidade',
               'Preço unit.', 'Subtotal', 'Situação', 'AF', 'Motivo do cancelamento']
    larguras = [10, 24, 17, 12, 28, 11, 9, 13, 14, 11, 12, 40]
    _cabecalho_documento(ws, titulo, 'L')
    linha = 5
    _linha_titulos(ws, linha, titulos, larguras)
    ws.freeze_panes = f'A{linha + 1}'

    total = Decimal('0')
    for n, pedido in enumerate(pedidos):
        feito_em = timezone.localtime(pedido.data).strftime('%d/%m/%Y %H:%M')
        for item in pedido.itens.all():
            linha += 1
            subtotal = item.subtotal()
            if pedido.ativo:
                total += subtotal
            valores = [
                (f'#{pedido.pk:04d}', 'center', None),
                (str(pedido.cliente), 'left', None),
                (feito_em, 'center', None),
                (pedido.data_entrega.strftime('%d/%m/%Y'), 'center', None),
                (item.produto.nome, 'left', None),
                (float(item.quantidade), 'right', FMT_QTD),
                (item.produto.unidade, 'left', None),
                (float(item.preco), 'right', FMT_REAIS),
                (float(subtotal), 'right', FMT_REAIS),
                (pedido.get_status_display(), 'center', None),
                (pedido.af_numero, 'center', None),
                (pedido.motivo_cancelamento, 'left', None),
            ]
            for col, (valor, alinhamento, formato) in enumerate(valores, 1):
                c = _celula(ws, linha, col, valor, alinhamento, formato)
                if not pedido.ativo:
                    c.fill = FUNDO_CANCELADO
                    c.font = Font(name='Arial', size=9, color=VERMELHO)
                elif n % 2 == 0:
                    c.fill = FUNDO_PAR

    _linha_total(ws, linha + 1, 'TOTAL (pedidos ativos)', 8, 9, float(total))


def _aba_resumo(ws, pedidos, titulo):
    """Quanto de cada produto separar — só pedidos ativos."""
    somas = defaultdict(lambda: [Decimal('0'), Decimal('0')])
    for pedido in pedidos:
        if not pedido.ativo:
            continue
        for item in pedido.itens.all():
            chave = (item.produto.nome, item.produto.unidade)
            somas[chave][0] += item.quantidade
            somas[chave][1] += item.subtotal()

    _cabecalho_documento(ws, f'{titulo} — resumo por produto', 'D')
    linha = 5
    _linha_titulos(ws, linha, ['Produto', 'Quantidade total', 'Unidade', 'Valor total'], [32, 16, 10, 16])
    total = Decimal('0')
    for nome, unidade in sorted(somas):
        quantidade, valor = somas[(nome, unidade)]
        total += valor
        linha += 1
        _celula(ws, linha, 1, nome)
        _celula(ws, linha, 2, float(quantidade), 'right', FMT_QTD)
        _celula(ws, linha, 3, unidade)
        _celula(ws, linha, 4, float(valor), 'right', FMT_REAIS)
    _linha_total(ws, linha + 1, 'TOTAL', 3, 4, float(total))


def gerar_relatorio_xlsx(pedidos_qs, titulo='Relatório de pedidos'):
    pedidos = list(
        pedidos_qs.select_related('cliente__user')
        .prefetch_related('itens__produto')
        .order_by('data_entrega', 'data')
    )
    wb = Workbook()
    _aba_pedidos(wb.active, pedidos, titulo)
    wb.active.title = 'Pedidos'
    _aba_resumo(wb.create_sheet('Resumo por produto'), pedidos, titulo)

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
