"""Recibo de pedido em PDF (reportlab)."""

import io
from pathlib import Path

from django.utils import timezone
from django.utils.html import escape
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import HRFlowable, Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .formatos import numero, reais
from .models import Contrato

LOGO = Path(__file__).parent / 'static' / 'pedidos' / 'logo-completa.jpg'

MARROM = colors.HexColor('#5C3A1E')
VERDE = colors.HexColor('#2E7D32')
VERMELHO = colors.HexColor('#B71C1C')
CINZA_CLARO = colors.HexColor('#F5F5F5')
CINZA_BORDA = colors.HexColor('#DDDDDD')
CINZA_TEXTO = colors.HexColor('#666666')

TITULO = ParagraphStyle('titulo', fontName='Helvetica-Bold', fontSize=14, leading=18, textColor=MARROM)
SUB = ParagraphStyle('sub', fontName='Helvetica', fontSize=9, leading=13, textColor=CINZA_TEXTO)
RECIBO = ParagraphStyle('recibo', fontName='Helvetica-Bold', fontSize=16, textColor=MARROM, alignment=TA_CENTER)
SECAO = ParagraphStyle('secao', fontName='Helvetica-Bold', fontSize=11, textColor=MARROM)
CELULA = ParagraphStyle('celula', fontName='Helvetica', fontSize=9, leading=11)
AVISO = ParagraphStyle(
    'aviso', fontName='Helvetica', fontSize=9, leading=12, textColor=VERMELHO,
    backColor=colors.HexColor('#FFEBEE'), borderPadding=6,
)
RODAPE = ParagraphStyle('rodape', fontName='Helvetica', fontSize=8, textColor=colors.HexColor('#888888'), alignment=TA_CENTER)


def _cabecalho():
    if LOGO.exists():
        logo = Image(str(LOGO), width=3.6 * cm, height=3.6 * cm, kind='proportional')
    else:
        logo = Spacer(1, 3.6 * cm)
    texto = [
        Paragraph('COOPEMA', TITULO),
        Paragraph('Cooperativa dos Pequenos Produtores de Morungava', SUB),
        Paragraph('O Pequeno Produtor Unido, É Mais Forte!', SUB),
        Spacer(1, 4),
        Paragraph('coopemars@gmail.com', SUB),
    ]
    tabela = Table([[logo, texto]], colWidths=[4 * cm, 13 * cm])
    tabela.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
    ]))
    return tabela


def gerar_recibo_pdf(pedido):
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4, title=f'Recibo do pedido {pedido.pk:04d}',
        leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.5 * cm, bottomMargin=2 * cm,
    )
    emitido = timezone.localtime().strftime('%d/%m/%Y às %H:%M')
    story = [
        _cabecalho(),
        Spacer(1, 0.3 * cm),
        HRFlowable(width='100%', thickness=2, color=MARROM),
        Spacer(1, 0.4 * cm),
        Paragraph(f'RECIBO DE PEDIDO Nº {pedido.pk:04d}', RECIBO),
        Spacer(1, 0.5 * cm),
    ]

    # ── Dados do pedido ──
    cliente = pedido.cliente
    info = [['Cliente:', Paragraph(escape(str(cliente)), CELULA)]]
    for rotulo, valor in (('CPF/CNPJ:', cliente.documento), ('Telefone:', cliente.telefone),
                          ('Endereço de entrega:', cliente.endereco)):
        if valor:
            info.append([rotulo, Paragraph(escape(valor).replace('\n', '<br/>'), CELULA)])
    contrato = Contrato.do_cliente(cliente, pedido.data_entrega)
    if contrato and contrato.numero:
        info.append(['Contrato:', f'Nº {contrato.numero}'])
    if pedido.af_numero:
        info.append(['AF:', f'Nº {pedido.af_numero}'])
    linha_situacao = len(info) + 2
    info += [
        ['Data do pedido:', timezone.localtime(pedido.data).strftime('%d/%m/%Y às %H:%M')],
        ['Data de entrega:', pedido.data_entrega.strftime('%d/%m/%Y') + ' (segunda-feira)'],
        ['Situação:', pedido.get_status_display().upper()],
        ['Emissão do recibo:', emitido],
    ]
    tabela_info = Table(info, colWidths=[5 * cm, 12 * cm])
    tabela_info.setStyle(TableStyle([
        ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
        ('FONTNAME', (1, 0), (1, -1), 'Helvetica'),
        ('FONTSIZE', (0, 0), (-1, -1), 10),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('TEXTCOLOR', (1, linha_situacao), (1, linha_situacao), VERDE if pedido.ativo else VERMELHO),
        ('FONTNAME', (1, linha_situacao), (1, linha_situacao), 'Helvetica-Bold'),
        ('ROWBACKGROUNDS', (0, 0), (-1, -1), [colors.white, CINZA_CLARO]),
        ('GRID', (0, 0), (-1, -1), 0.5, CINZA_BORDA),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
    ]))
    story += [tabela_info, Spacer(1, 0.6 * cm), Paragraph('ITENS DO PEDIDO', SECAO), Spacer(1, 0.2 * cm)]

    # ── Itens ──
    linhas = [['Produto', 'Qtd.', 'Preço unit.', 'Subtotal']]
    for item in pedido.itens.select_related('produto'):
        linhas.append([
            Paragraph(escape(item.produto.nome), CELULA),
            f'{numero(item.quantidade)} {item.produto.unidade}',
            reais(item.preco),
            reais(item.subtotal()),
        ])
    linhas.append(['', '', 'TOTAL', reais(pedido.total())])

    tabela_itens = Table(linhas, colWidths=[8 * cm, 2.5 * cm, 3.5 * cm, 3 * cm], repeatRows=1)
    tabela_itens.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), MARROM),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
        ('FONTSIZE', (0, 0), (-1, -1), 9),
        ('ROWBACKGROUNDS', (0, 1), (-1, -2), [colors.white, CINZA_CLARO]),
        ('ALIGN', (1, 1), (-1, -1), 'RIGHT'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#EFEBE9')),
        ('FONTNAME', (2, -1), (-1, -1), 'Helvetica-Bold'),
        ('TEXTCOLOR', (2, -1), (-1, -1), MARROM),
        ('GRID', (0, 0), (-1, -1), 0.5, CINZA_BORDA),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
    ]))
    story.append(tabela_itens)

    if not pedido.ativo:
        quando = timezone.localtime(pedido.cancelado_em).strftime('%d/%m/%Y às %H:%M') if pedido.cancelado_em else ''
        story += [
            Spacer(1, 0.5 * cm),
            Paragraph(
                f'<b>Pedido cancelado {quando}.</b> Motivo: {escape(pedido.motivo_cancelamento)}',
                AVISO,
            ),
        ]

    story += [
        Spacer(1, 1 * cm),
        HRFlowable(width='100%', thickness=0.5, color=CINZA_BORDA),
        Spacer(1, 0.3 * cm),
        Paragraph(f'Recibo gerado automaticamente pelo sistema COOPEMA em {emitido}.', RODAPE),
    ]
    doc.build(story)
    return buffer.getvalue()
