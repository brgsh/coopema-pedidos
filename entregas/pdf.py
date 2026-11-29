"""Extrato do entregador em PDF (viagens concluídas e pagamentos)."""
import io

from django.utils import timezone
from django.utils.html import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from pedidos.formatos import reais
from pedidos.recibo import CELULA, CINZA_BORDA, MARROM, RODAPE, _cabecalho


def extrato_pdf(x):
    from reportlab.lib.styles import ParagraphStyle
    titulo = ParagraphStyle('t', fontName='Helvetica-Bold', fontSize=13, spaceAfter=6)
    saida = io.BytesIO()
    doc = SimpleDocTemplate(saida, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.5 * cm,
                            bottomMargin=1.5 * cm, title='Extrato do entregador')
    e = x['entregador']
    partes = [_cabecalho(), Spacer(1, .4 * cm), Paragraph('EXTRATO DE FRETE — ENTREGAS ÀS ESCOLAS', titulo),
              Paragraph(f'<b>{escape(e.nome)}</b> {escape(e.documento)} · período {x["inicio"]:%d/%m/%Y} a '
                        f'{x["fim"]:%d/%m/%Y}', CELULA), Spacer(1, .4 * cm)]
    linhas = [['Data', 'Descrição', 'Crédito', 'Pago', 'Saldo'],
              ['', 'Saldo anterior', '', '', reais(x['anterior'])]]
    for l in x['linhas']:
        linhas.append([f'{l["data"]:%d/%m/%Y}', Paragraph(escape(l['descricao']), CELULA),
                       reais(l['credito']) if l['credito'] is not None else '',
                       reais(l['debito']) if l['debito'] is not None else '', reais(l['saldo'])])
    linhas.append(['', 'Saldo a receber', '', '', reais(x['saldo'])])
    t = Table(linhas, colWidths=[2.3 * cm, 7.2 * cm, 2.5 * cm, 2.5 * cm, 2.5 * cm], repeatRows=1)
    t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), MARROM), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                           ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'), ('FONTSIZE', (0, 0), (-1, -1), 9),
                           ('ALIGN', (2, 0), (-1, -1), 'RIGHT'), ('GRID', (0, 0), (-1, -1), .5, CINZA_BORDA),
                           ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold')]))
    partes += [t, Spacer(1, .5 * cm),
               Paragraph(f'{x["viagens"]} viagem(ns) concluída(s) no período. Gerado em '
                         f'{timezone.localtime():%d/%m/%Y %H:%M}.', RODAPE)]
    doc.build(partes)
    return saida.getvalue()
