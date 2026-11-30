"""
Frete da SMED: a transportadora terceirizada faz as rotas da rede municipal e cobra por kg entregue.

- kg de cada entrega = soma dos itens das entregas com recibo EMITIDO: produto em KG conta a quantidade; nas outras
  unidades (UN, MC, DZ...), quantidade × kg por unidade do termo de referência da SMED (PesoProduto).
- Romaneio por data e rota: escolas na ordem do roteiro, kg de cada uma e o total por produto (para carregar).
- Pacote para a transportadora: por rota, o PDF dos recibos (para eles imprimirem) e o romaneio.
- Apuração do período: kg por rota × R$/kg vigente, mais os ajustes (ocorrências acertadas entre a cooperativa e
  a empresa). Fechar gera a conta a pagar no financeiro (categoria "Transporte e fretes", origem frete_smed).
"""
import io
import zipfile
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import AjusteFrete, ApuracaoFrete, PesoProduto, PrecoFrete

ZERO = Decimal('0')
UNIDADES_KG = {'KG', 'KGS', 'QUILO', 'QUILOS'}
ORIGEM = 'frete_smed'


def _q3(v):
    return v.quantize(Decimal('0.001'), ROUND_HALF_UP)


def preco_vigente(transportadora, dia):
    return (PrecoFrete.objects.filter(transportadora=transportadora, inicio__lte=dia)
            .filter(Q(fim__isnull=True) | Q(fim__gte=dia)).order_by('-inicio').first())


class Pesos:
    """Calcula kg das entregas, guardando o que não tem peso cadastrado."""

    def __init__(self, rede):
        self.rede = rede
        self.tabela = {(p.produto_id, p.unidade.upper()): p.kg_por_unidade
                       for p in PesoProduto.objects.filter(rede=rede)}
        self.sem_peso = set()
        self._unidades = {}

    def unidade(self, entrega, produto):
        from recibos.servicos import preco_vigente as preco_rede
        chave = (produto.pk, entrega.data, entrega.modalidade_id)
        if chave not in self._unidades:
            preco = preco_rede(entrega.rede, produto, entrega.data, entrega.modalidade)
            self._unidades[chave] = (preco.unidade if preco else (produto.unidade or '')).upper().strip()
        return self._unidades[chave]

    def kg(self, entrega, item):
        unidade = self.unidade(entrega, item.produto)
        if unidade in UNIDADES_KG:
            return item.quantidade
        fator = self.tabela.get((item.produto_id, unidade))
        if fator is None:
            self.sem_peso.add(f'{item.produto.nome} ({unidade or "sem unidade"})')
            return ZERO
        return item.quantidade * fator


def entregas_com_recibo(rede, inicio, fim, rota=None):
    from recibos.models import Entrega, Recibo
    qs = (Entrega.objects.filter(rede=rede, data__range=(inicio, fim), status=Entrega.PROGRAMADA,
                                 recibos__status=Recibo.EMITIDO)
          .select_related('escola', 'modalidade', 'rota', 'rede').prefetch_related('itens__produto', 'recibos')
          .distinct())
    if rota is not None:
        qs = qs.filter(rota__numero=rota)
    return qs


def romaneio(rede, dia):
    """[{rota, escolas: [{escola, modalidade, recibo, kg, itens}], kg, produtos: {nome: (qtd, unidade, kg)}}], sem_peso."""
    from recibos import servicos as recibos
    pesos = Pesos(rede)
    por_rota = defaultdict(list)
    for e in entregas_com_recibo(rede, dia, dia):
        por_rota[e.rota.numero if e.rota_id else 0].append(e)
    rotas = []
    for numero in sorted(por_rota):
        escolas, produtos, total = [], {}, ZERO
        for e in recibos._ordenar(por_rota[numero]):
            kg_escola, itens = ZERO, []
            for i in e.itens.all():
                if i.quantidade <= 0:
                    continue
                kg = pesos.kg(e, i)
                kg_escola += kg
                unidade = pesos.unidade(e, i.produto)
                itens.append((i.produto.nome, i.quantidade, unidade, kg))
                q, _, k = produtos.get(i.produto.nome, (ZERO, unidade, ZERO))
                produtos[i.produto.nome] = (q + i.quantidade, unidade, k + kg)
            recibo = next((r for r in e.recibos.all() if r.status == 'emitido'), None)
            escolas.append({'entrega': e, 'escola': e.escola.nome, 'modalidade': e.modalidade.nome,
                            'recibo': recibo.numero if recibo else None, 'kg': _q3(kg_escola), 'itens': itens})
            total += kg_escola
        rotas.append({'rota': numero, 'escolas': escolas, 'kg': _q3(total),
                      'produtos': dict(sorted(produtos.items()))})
    return rotas, sorted(pesos.sem_peso)


def romaneio_pdf(rede, dia, rotas, transportadora=None):
    from django.utils.html import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from pedidos.recibo import CELULA, CINZA_BORDA, MARROM, RODAPE, _cabecalho
    titulo = ParagraphStyle('t', fontName='Helvetica-Bold', fontSize=13, spaceAfter=4)
    sub = ParagraphStyle('s', fontName='Helvetica-Bold', fontSize=10, spaceBefore=8, spaceAfter=3)
    estilo = TableStyle([('BACKGROUND', (0, 0), (-1, 0), MARROM), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                         ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'), ('FONTSIZE', (0, 0), (-1, -1), 8),
                         ('GRID', (0, 0), (-1, -1), .4, CINZA_BORDA), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                         ('ALIGN', (2, 1), (-1, -1), 'RIGHT')])
    n = lambda v: f'{v.normalize():f}'.replace('.', ',') if isinstance(v, Decimal) else str(v)
    saida = io.BytesIO()
    doc = SimpleDocTemplate(saida, pagesize=A4, leftMargin=1.5 * cm, rightMargin=1.5 * cm, topMargin=1.3 * cm,
                            bottomMargin=1.3 * cm, title=f'Romaneio {dia:%d/%m/%Y}')
    partes = []
    for k, r in enumerate(rotas):
        if k:
            partes.append(PageBreak())
        partes += [_cabecalho(), Spacer(1, .3 * cm),
                   Paragraph(f'ROMANEIO — ROTA {r["rota"]} — {dia:%d/%m/%Y}', titulo),
                   Paragraph(f'{escape(rede.nome)}' + (f' · {escape(transportadora.nome)}' if transportadora else '')
                             + f' · {len(r["escolas"])} escola(s) · <b>{n(r["kg"])} kg</b>', CELULA)]
        t = [['#', 'Escola', 'Modalidade', 'Recibo', 'kg']]
        t += [[str(i), Paragraph(escape(e['escola']), CELULA), Paragraph(escape(e['modalidade']), CELULA),
               str(e['recibo'] or '—'), n(e['kg'])] for i, e in enumerate(r['escolas'], 1)]
        t.append(['', '', '', 'Total', n(r['kg'])])
        tab = Table(t, colWidths=[1 * cm, 8.4 * cm, 4 * cm, 2 * cm, 2.6 * cm], repeatRows=1)
        tab.setStyle(estilo)
        partes += [Spacer(1, .2 * cm), tab, Paragraph('Total por produto (para carregar)', sub)]
        t = [['Produto', 'Unid.', 'Quantidade', 'kg']]
        t += [[Paragraph(escape(nome), CELULA), u, n(q), n(_q3(kg))] for nome, (q, u, kg) in r['produtos'].items()]
        tab = Table(t, colWidths=[9 * cm, 2 * cm, 3.5 * cm, 3.5 * cm], repeatRows=1)
        tab.setStyle(estilo)
        partes += [tab, Spacer(1, .3 * cm),
                   Paragraph(f'kg pelo termo de referência da SMED. Gerado em {timezone.localtime():%d/%m/%Y %H:%M}.',
                             RODAPE)]
    if not partes:
        partes = [Paragraph(f'Nenhuma entrega com recibo emitido em {dia:%d/%m/%Y}.', CELULA)]
    doc.build(partes)
    return saida.getvalue()


def pacote(rede, dia, transportadora=None):
    """ZIP para a transportadora: por rota, os recibos (para imprimir) e o romaneio. Devolve (bytes, rotas, sem_peso)."""
    from recibos import servicos as recibos
    from recibos.models import Recibo
    rotas, sem_peso = romaneio(rede, dia)
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr(f'{dia:%Y-%m-%d} romaneio de todas as rotas.pdf', romaneio_pdf(rede, dia, rotas, transportadora))
        for r in rotas:
            numeros = [e['recibo'] for e in r['escolas'] if e['recibo']]
            emitidos = sorted(Recibo.objects.filter(rede=rede, numero__in=numeros, status=Recibo.EMITIDO),
                              key=lambda x: x.numero)
            if emitidos:
                try:
                    z.writestr(f'rota {r["rota"]}/recibos rota {r["rota"]} {dia:%Y-%m-%d}.pdf',
                               recibos.pdf_emitidos(emitidos))
                except ValidationError as erro:  # recibo com problema de integridade: não imprime, avisa
                    z.writestr(f'rota {r["rota"]}/AVISO recibos não incluídos.txt',
                               'Os recibos desta rota não foram incluídos: ' + ' '.join(erro.messages)
                               + '\r\nAvise a COOPEMA.')
            z.writestr(f'rota {r["rota"]}/romaneio rota {r["rota"]} {dia:%Y-%m-%d}.pdf',
                       romaneio_pdf(rede, dia, [r], transportadora))
    return saida.getvalue(), rotas, sem_peso


def enviar_pacote(transportadora, dia, usuario):
    """Manda o pacote do dia por e-mail para a transportadora (precisa do e-mail do servidor configurado)."""
    from django.conf import settings
    from django.core.mail import EmailMessage
    from fiscal.envio import configurado
    if not transportadora.email:
        raise ValidationError('A transportadora não tem e-mail no cadastro.')
    if not configurado():
        raise ValidationError('Envio de e-mail não configurado no servidor (EMAIL_HOST etc. em /etc/coopema-pedidos/env).')
    conteudo, rotas, sem_peso = pacote(transportadora.rede, dia, transportadora)
    if not rotas:
        raise ValidationError(f'Nenhum recibo emitido em {dia:%d/%m/%Y}.')
    resumo = '\n'.join(f'Rota {r["rota"]}: {len(r["escolas"])} escola(s), {r["kg"]} kg' for r in rotas)
    msg = EmailMessage(f'COOPEMA — recibos e romaneio da entrega de {dia:%d/%m/%Y}',
                       f'Prezados,\n\nSeguem os recibos para imprimir e o romaneio de cada rota da entrega de '
                       f'{dia:%d/%m/%Y}.\n\n{resumo}\n\nCOOPEMA', settings.DEFAULT_FROM_EMAIL, [transportadora.email],
                       reply_to=[getattr(settings, 'EMAIL_RESPOSTA', '') or settings.DEFAULT_FROM_EMAIL])
    msg.attach(f'coopema_entrega_{dia:%Y%m%d}.zip', conteudo, 'application/zip')
    msg.send(fail_silently=False)
    return rotas


# ─── Apuração ────────────────────────────────────────────────────────────────

def ajustes_abertos(transportadora, inicio, fim):
    return AjusteFrete.objects.filter(transportadora=transportadora, data__range=(inicio, fim), apuracao__isnull=True)


def apurar(transportadora, inicio, fim):
    """Prévia: {por_rota: {rota: {kg, datas}}, kg, preco, valor_kg, ajustes, valor, sem_peso, avisos, fechada}."""
    rede = transportadora.rede
    pesos = Pesos(rede)
    por_rota = defaultdict(lambda: {'kg': ZERO, 'entregas': 0, 'datas': set()})
    for e in entregas_com_recibo(rede, inicio, fim):
        r = por_rota[e.rota.numero if e.rota_id else 0]
        r['kg'] += sum((pesos.kg(e, i) for i in e.itens.all() if i.quantidade > 0), ZERO)
        r['entregas'] += 1
        r['datas'].add(e.data)
    ajustes = list(ajustes_abertos(transportadora, inicio, fim))
    for a in ajustes:
        if a.kg:
            por_rota[a.rota or 0]['kg'] += a.kg
    kg = _q3(sum((r['kg'] for r in por_rota.values()), ZERO))
    preco = preco_vigente(transportadora, fim)
    avisos = []
    if preco is None:
        avisos.append(f'Sem preço por kg vigente em {fim:%d/%m/%Y} para {transportadora}.')
    elif preco_vigente(transportadora, inicio) != preco:
        avisos.append('O preço por kg mudou dentro do período: a apuração usa o vigente no fim. Feche um período por preço.')
    valor_kg = (kg * preco.preco_kg).quantize(Decimal('0.01'), ROUND_HALF_UP) if preco else ZERO
    ajuste_valor = sum((a.valor for a in ajustes if a.valor), ZERO)
    sobrepostas = ApuracaoFrete.objects.filter(transportadora=transportadora, cancelada_em__isnull=True,
                                               inicio__lte=fim, fim__gte=inicio)
    if sobrepostas.exists():
        avisos.append('Já há apuração fechada que cobre parte deste período: ' +
                      ', '.join(f'{a.inicio:%d/%m}–{a.fim:%d/%m/%Y}' for a in sobrepostas) + '.')
    return {'transportadora': transportadora, 'inicio': inicio, 'fim': fim,
            'por_rota': {k: {**v, 'kg': _q3(v['kg']), 'datas': sorted(v['datas'])} for k, v in sorted(por_rota.items())},
            'kg': kg, 'preco': preco, 'valor_kg': valor_kg, 'ajustes': ajustes, 'ajuste_valor': ajuste_valor,
            'valor': valor_kg + ajuste_valor, 'sem_peso': sorted(pesos.sem_peso), 'avisos': avisos,
            'pode_fechar': preco is not None and not pesos.sem_peso and not sobrepostas.exists() and kg > 0}


@transaction.atomic
def fechar(transportadora, inicio, fim, usuario):
    """Grava a apuração, prende os ajustes nela e lança a conta a pagar no financeiro."""
    from financeiro import servicos as financeiro
    from financeiro.models import Categoria, Movimento
    a = apurar(transportadora, inicio, fim)
    if not a['pode_fechar']:
        raise ValidationError(a['avisos'] + ([f'Produtos sem peso no termo de referência: {", ".join(a["sem_peso"])}.']
                                             if a['sem_peso'] else []) or ['Nada a apurar no período.'])
    detalhe = {'rotas': {str(k): {'kg': str(v['kg']), 'entregas': v['entregas'],
                                  'datas': [d.isoformat() for d in v['datas']]} for k, v in a['por_rota'].items()}}
    ap = ApuracaoFrete.objects.create(transportadora=transportadora, inicio=inicio, fim=fim, kg=a['kg'],
                                      preco_kg=a['preco'].preco_kg, valor_kg=a['valor_kg'], ajustes=a['ajuste_valor'],
                                      valor=a['valor'], detalhe=detalhe, fechada_por=usuario)
    AjusteFrete.objects.filter(pk__in=[x.pk for x in a['ajustes']]).update(apuracao=ap)
    categoria = Categoria.objects.filter(chave='fretes', ativa=True).first()
    if categoria is None:
        raise ValidationError('Falta a categoria "Transporte e fretes" no financeiro.')
    if ap.valor > 0:
        m = Movimento(tipo=Movimento.DESPESA, categoria=categoria, valor=ap.valor, data=fim, emissao=fim, vencimento=fim,
                      contraparte=transportadora.nome[:200], documento=f'Apuração do frete {ap.pk}',
                      descricao=f'Frete SMED {inicio:%d/%m} a {fim:%d/%m/%Y} — {ap.kg} kg'[:250],
                      origem=ORIGEM, origem_id=ap.pk)
        financeiro.lancar_de_origem(m, usuario, 'apuração do frete da SMED')
    return ap


def movimento(apuracao):
    from financeiro.models import Movimento
    return Movimento.objects.filter(origem=ORIGEM, origem_id=apuracao.pk).first()


@transaction.atomic
def cancelar(apuracao, usuario, motivo):
    """Desfaz o fechamento (se a conta ainda não foi paga): ajustes voltam a ficar abertos."""
    from financeiro import servicos as financeiro
    motivo = (motivo or '').strip()
    if len(motivo) < 5:
        raise ValidationError('Informe o motivo.')
    ap = ApuracaoFrete.objects.select_for_update().get(pk=apuracao.pk)
    if ap.cancelada_em:
        raise ValidationError('Apuração já cancelada.')
    m = movimento(ap)
    if m is not None:
        if m.data_pagamento:
            raise ValidationError('O frete desta apuração já foi pago: desfaça a baixa no financeiro antes.')
        financeiro.cancelar(m, usuario, f'apuração do frete cancelada: {motivo}', por_origem=ORIGEM)
    ap.ajustes_incluidos.update(apuracao=None)
    ap.cancelada_em = timezone.now()
    ap._change_reason, ap._history_user = f'cancelada: {motivo}'[:100], usuario
    ap.save()
    return ap
