"""Guias de entrega em PDF: uma página por pedido, com campos para quem recebe assinar."""

import io

from django.utils import timezone
from django.utils.html import escape
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import HRFlowable, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .formatos import numero, reais
from .models import Contrato
from .recibo import CELULA, CINZA_BORDA, CINZA_CLARO, MARROM, RODAPE, _cabecalho

TITULO = ParagraphStyle('guia', fontName='Helvetica-Bold', fontSize=16, textColor=MARROM, alignment=TA_CENTER)
VIA = ParagraphStyle('via', fontName='Helvetica', fontSize=9, textColor=colors.HexColor('#666666'), alignment=TA_CENTER)
ROTULO = ParagraphStyle('rotulo', fontName='Helvetica-Bold', fontSize=9, leading=12)


def _pagina(pedido, via):
    cliente = pedido.cliente
    contrato = Contrato.do_cliente(cliente, pedido.data_entrega)
    partes = [
        _cabecalho(),
        Spacer(1, 0.25 * cm),
        HRFlowable(width='100%', thickness=2, color=MARROM),
        Spacer(1, 0.3 * cm),
        Paragraph('GUIA DE ENTREGA', TITULO),
    ]
    from entregas import qr
    codigo = Table([[qr.desenho(pedido, 2.6 * cm), Paragraph(
        f'<b>{qr.codigo(pedido)}</b><br/>QR único desta entrega: o entregador lê na escola para confirmar.',
        CELULA)]], colWidths=[2.9 * cm, 6 * cm], hAlign='RIGHT')
    codigo.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('FONTSIZE', (0, 0), (-1, -1), 8)]))
    partes.append(codigo)
    if via:
        partes.append(Paragraph(via, VIA))
    partes.append(Spacer(1, 0.4 * cm))

    info = [
        ['Escola / cliente:', Paragraph(f'<b>{escape(cliente.nome)}</b>', CELULA)],
        ['Endereço:', Paragraph(escape(cliente.endereco or '—').replace('\n', '<br/>'), CELULA)],
        ['Telefone:', cliente.telefone or '—'],
        ['Data de entrega:', pedido.data_entrega.strftime('%d/%m/%Y') + ' (segunda-feira)'],
        ['Pedido:', f'Nº {pedido.pk:04d}, feito em {timezone.localtime(pedido.data):%d/%m/%Y às %H:%M}'],
    ]
    if contrato:
        texto = f'Nº {contrato.numero}' if contrato.numero else 'sem número'
        if contrato.chamada_id:
            texto += f' — {contrato.chamada}'
        info.append(['Contrato:', Paragraph(escape(texto), CELULA)])
    if pedido.af_numero:
        info.append(['AF:', f'Nº {pedido.af_numero}'])
    tabela_info = Table(info, colWidths=[3.8 * cm, 13.2 * cm])
    tabela_info.setStyle(TableStyle([
        ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 9),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('GRID', (0, 0), (-1, -1), 0.5, CINZA_BORDA),
        ('BACKGROUND', (0, 0), (0, -1), CINZA_CLARO),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    partes += [tabela_info, Spacer(1, 0.5 * cm)]

    linhas = [['Produto', 'Unid.', 'Qtd. pedida', 'Qtd. entregue', 'Valor']]
    for item in pedido.itens.select_related('produto'):
        linhas.append([
            Paragraph(escape(item.produto.nome), CELULA), item.produto.unidade,
            numero(item.quantidade), '', reais(item.subtotal()),
        ])
    linhas.append(['', '', '', 'TOTAL', reais(pedido.total())])
    itens = Table(linhas, colWidths=[6.5 * cm, 1.8 * cm, 2.6 * cm, 3 * cm, 3.1 * cm], repeatRows=1)
    itens.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), MARROM),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 9),
        ('ALIGN', (2, 0), (-1, -1), 'RIGHT'),
        ('ALIGN', (1, 0), (1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('GRID', (0, 0), (-1, -1), 0.5, CINZA_BORDA),
        ('BACKGROUND', (3, 1), (3, -2), colors.HexColor('#FFFDF5')),
        ('FONTNAME', (3, -1), (-1, -1), 'Helvetica-Bold'),
        ('TOPPADDING', (0, 0), (-1, -1), 7),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 7),
    ]))
    partes += [itens, Spacer(1, 0.5 * cm)]

    linha = '_' * 60
    assinatura = Table([
        [Paragraph('Observações (faltas, trocas, avarias):', ROTULO)],
        [linha], [linha],
        [Spacer(1, 0.3 * cm)],
        [Paragraph('Recebido por (nome legível): ' + '_' * 44, ROTULO)],
        [Spacer(1, 0.4 * cm)],
        [Paragraph('Assinatura: ' + '_' * 40 + '&nbsp;&nbsp;&nbsp;Data: ____/____/______', ROTULO)],
        [Spacer(1, 0.4 * cm)],
        [Paragraph('Entregue por (COOPEMA): ' + '_' * 46, ROTULO)],
    ], colWidths=[17 * cm])
    assinatura.setStyle(TableStyle([
        ('BOX', (0, 0), (-1, -1), 0.8, CINZA_BORDA),
        ('LEFTPADDING', (0, 0), (-1, -1), 10),
        ('FONTSIZE', (0, 0), (-1, -1), 9),
        ('TEXTCOLOR', (0, 1), (-1, 2), CINZA_BORDA),
    ]))
    partes += [
        KeepTogether([assinatura]),
        Spacer(1, 0.4 * cm),
        Paragraph(f'Guia gerada pelo sistema COOPEMA em {timezone.localtime():%d/%m/%Y às %H:%M}.', RODAPE),
    ]
    return partes


def gerar_guias_pdf(pedidos, vias=1):
    """PDF com uma página por pedido (ou duas, com vias=2: escola e COOPEMA)."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4, title='Guias de entrega',
        leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.2 * cm, bottomMargin=1.2 * cm,
    )
    rotulos = ['1ª via — escola', '2ª via — COOPEMA'] if vias == 2 else [None]
    story = []
    for pedido in pedidos:
        for rotulo in rotulos:
            if story:
                story.append(PageBreak())
            story += _pagina(pedido, rotulo)
    if not story:
        story.append(Paragraph('Nenhum pedido ativo para esta entrega.', TITULO))
    doc.build(story)
    return buffer.getvalue()
