"""Extrato da escola (colégio estadual): pedidos, entregas, AF, notas fiscais, recibos assinados, ocorrências e saldo."""
import io
from decimal import Decimal

from django.utils import timezone
from django.utils.html import escape

from fiscal.models import Nota
from pedidos.models import Contrato, Pedido

from .models import PaginaRecibo

ZERO = Decimal('0')
NOTAS_VISIVEIS = (Nota.AUTORIZADA, Nota.CANCELADA)


def extrato(cliente, inicio, fim):
    pedidos = (Pedido.objects.filter(cliente=cliente, status=Pedido.ATIVO, data_entrega__range=(inicio, fim))
               .prefetch_related('itens__produto', 'notas_emitidas', 'notas_agrupadas', 'recibos_assinados',
                                 'ocorrencias__produto')
               .order_by('data_entrega'))
    linhas, total_pedido, total_entregue = [], ZERO, ZERO
    for p in pedidos:
        registro = getattr(p, 'entrega_registrada', None)
        entregues = ({int(i['produto_id']): Decimal(i['entregue']) for i in registro.itens}
                     if registro and registro.status != registro.PENDENTE else {})
        itens = []
        for i in p.itens.all():
            q = entregues.get(i.produto_id)
            itens.append({'produto': i.produto.nome, 'unidade': i.produto.unidade, 'pedido': i.quantidade,
                          'entregue': q, 'preco': i.preco, 'valor': i.subtotal()})
        valor = sum((i['valor'] for i in itens), ZERO)
        valor_entregue = sum(((i['entregue'] if i['entregue'] is not None else i['pedido']) * i['preco']
                              for i in itens), ZERO) if entregues else None
        total_pedido += valor
        total_entregue += valor_entregue if valor_entregue is not None else ZERO
        linhas.append({
            'pedido': p, 'itens': itens, 'valor': valor, 'valor_entregue': valor_entregue,
            'entrega': registro if registro and registro.status != registro.PENDENTE else None,
            'notas': sorted({n for n in list(p.notas_emitidas.all()) + list(p.notas_agrupadas.all())
                             if n.status in NOTAS_VISIVEIS}, key=lambda n: n.pk),
            'recibos': [r for r in p.recibos_assinados.all() if r.status == PaginaRecibo.ANEXADA],
            'ocorrencias': list(p.ocorrencias.all())})
    contrato = Contrato.do_cliente(cliente, fim) or Contrato.do_cliente(cliente, inicio)
    saldo = []
    if contrato:
        for cota in contrato.cotas.filter(cliente=cliente).select_related('produto'):
            usado = cota.consumido()
            saldo.append({'produto': cota.produto.nome, 'unidade': cota.produto.unidade,
                          'contratado': cota.quantidade_total, 'pedido': usado, 'saldo': cota.quantidade_total - usado})
    return {'cliente': cliente, 'inicio': inicio, 'fim': fim, 'linhas': linhas, 'total_pedido': total_pedido,
            'total_entregue': total_entregue, 'contrato': contrato, 'saldo': saldo,
            'ocorrencias': sum(len(l['ocorrencias']) for l in linhas),
            'sem_ciencia': sum(1 for l in linhas for o in l['ocorrencias'] if not o.ciencia_em)}


def _q(valor):
    if valor is None:
        return '—'
    return f'{valor.normalize():f}'.replace('.', ',')


def pdf(x):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from pedidos.formatos import reais
    from pedidos.recibo import CELULA, CINZA_BORDA, CINZA_CLARO, MARROM, RODAPE, _cabecalho
    titulo = ParagraphStyle('t', fontName='Helvetica-Bold', fontSize=13, spaceAfter=4)
    sub = ParagraphStyle('s', fontName='Helvetica-Bold', fontSize=10, spaceBefore=8, spaceAfter=3)
    saida = io.BytesIO()
    doc = SimpleDocTemplate(saida, pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm, topMargin=1.4 * cm,
                            bottomMargin=1.4 * cm, title=f'Extrato {x["cliente"].nome}')
    estilo = TableStyle([('BACKGROUND', (0, 0), (-1, 0), MARROM), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                         ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'), ('FONTSIZE', (0, 0), (-1, -1), 8),
                         ('GRID', (0, 0), (-1, -1), .4, CINZA_BORDA), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                         ('ALIGN', (2, 1), (-1, -1), 'RIGHT')])
    contrato = x['contrato']
    partes = [_cabecalho(), Spacer(1, .3 * cm), Paragraph('EXTRATO DE ENTREGAS — PNAE ESTADUAL', titulo),
              Paragraph(f'<b>{escape(x["cliente"].nome)}</b> · {escape(x["cliente"].documento or "")} · período '
                        f'{x["inicio"]:%d/%m/%Y} a {x["fim"]:%d/%m/%Y}'
                        + (f' · contrato {escape(contrato.numero or "")}' if contrato else ''), CELULA),
              Spacer(1, .3 * cm)]
    resumo = Table([['Pedidos', 'Valor pedido', 'Valor entregue (confirmado)', 'Ocorrências', 'Sem ciência'],
                    [str(len(x['linhas'])), reais(x['total_pedido']), reais(x['total_entregue']),
                     str(x['ocorrencias']), str(x['sem_ciencia'])]], colWidths=[2.6 * cm, 3.4 * cm, 4.6 * cm, 3 * cm, 3 * cm])
    resumo.setStyle(estilo)
    partes.append(resumo)
    for l in x['linhas']:
        p = l['pedido']
        cab = (f'Entrega {p.data_entrega:%d/%m/%Y} · pedido nº {p.pk:04d}'
               + (f' · AF {escape(p.af_numero)}' if p.af_numero else ' · sem AF')
               + (' · NF-e ' + ', '.join(f'{n.numero}{" (cancelada)" if n.status == Nota.CANCELADA else ""}'
                                         for n in l['notas']) if l['notas'] else ' · sem nota fiscal')
               + (f' · recibo assinado arquivado ({len(l["recibos"])} pág.)' if l['recibos'] else ''))
        bloco = [Paragraph(cab, sub)]
        if l['entrega']:
            e = l['entrega']
            bloco.append(Paragraph(f'{e.get_status_display()} em {timezone.localtime(e.confirmada_em):%d/%m/%Y %H:%M}'
                                   + (f', recebido por {escape(e.recebedor)}' if e.recebedor else ''), CELULA))
        t = [['Produto', 'Unid.', 'Pedido', 'Entregue', 'Preço', 'Valor']]
        for i in l['itens']:
            t.append([Paragraph(escape(i['produto']), CELULA), i['unidade'], _q(i['pedido']), _q(i['entregue']),
                      reais(i['preco']), reais(i['valor'])])
        t.append(['', '', '', '', 'Total', reais(l['valor'])])
        tab = Table(t, colWidths=[6 * cm, 1.6 * cm, 2 * cm, 2 * cm, 2.4 * cm, 2.6 * cm])
        tab.setStyle(estilo)
        bloco.append(tab)
        for o in l['ocorrencias']:
            ciencia = (f'ciência em {timezone.localtime(o.ciencia_em):%d/%m/%Y}'
                       + (' (NÃO CONCORDA)' if o.contestada else '')
                       + (f' — "{escape(o.resposta)}"' if o.resposta else '')
                       + (f' · resposta da COOPEMA: "{escape(o.resposta_equipe)}"' if o.respondida_em else '')
                       if o.ciencia_em else 'SEM CIÊNCIA')
            bloco.append(Paragraph(f'Ocorrência: {escape(str(o))}' + (f' ({escape(o.descricao)})' if o.descricao else '')
                                   + f' · {ciencia}', CELULA))
        partes.append(KeepTogether(bloco))
    if x['saldo']:
        partes.append(Paragraph('Saldo do contrato', sub))
        t = [['Produto', 'Unid.', 'Contratado', 'Pedido', 'Saldo']]
        t += [[Paragraph(escape(s['produto']), CELULA), s['unidade'], _q(s['contratado']), _q(s['pedido']), _q(s['saldo'])]
              for s in x['saldo']]
        tab = Table(t, colWidths=[7 * cm, 1.8 * cm, 3 * cm, 3 * cm, 3 * cm])
        tab.setStyle(estilo)
        tab.setStyle(TableStyle([('BACKGROUND', (0, 1), (-1, -1), CINZA_CLARO)]))
        partes.append(tab)
    partes += [Spacer(1, .4 * cm), Paragraph(f'Gerado pelo sistema COOPEMA em {timezone.localtime():%d/%m/%Y %H:%M}. '
                                             '"Entregue" é o confirmado pelo entregador na escola.', RODAPE)]
    doc.build(partes)
    return saida.getvalue()
