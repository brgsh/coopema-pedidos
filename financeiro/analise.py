"""Viabilidade de projetos e projeção do fluxo de caixa com cenários."""

import io
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.db.models.functions import Coalesce
from django.utils import timezone

from . import servicos
from .models import Categoria, ItemOrcamento, Movimento

ZERO = Decimal('0')
CENT = Decimal('0.01')


def _d(valor):
    return Decimal(str(valor)).quantize(CENT)


# ─── Viabilidade ─────────────────────────────────────────────────────────────

def _vpl(taxa, fluxos):
    return sum(f / (1 + taxa) ** t for t, f in enumerate(fluxos))


def _tir(fluxos):
    """Taxa que zera o VPL, por bisseção. None se o fluxo não troca de sinal (não há taxa)."""
    if not (any(f < 0 for f in fluxos) and any(f > 0 for f in fluxos)):
        return None
    baixo, alto = -0.99, 10.0
    if _vpl(baixo, fluxos) * _vpl(alto, fluxos) > 0:
        return None
    for _ in range(200):
        meio = (baixo + alto) / 2
        if _vpl(baixo, fluxos) * _vpl(meio, fluxos) <= 0:
            alto = meio
        else:
            baixo = meio
    return (baixo + alto) / 2


def _retorno(fluxos):
    """Anos até recuperar o investimento (com fração do último ano), ou None se não recupera no horizonte."""
    acumulado = 0.0
    for t, f in enumerate(fluxos):
        anterior, acumulado = acumulado, acumulado + f
        if t > 0 and acumulado >= 0 > anterior:
            return t - 1 + (-anterior / f)
    return None


def analisar(projeto):
    """Fluxo ano a ano, VPL, TIR e prazos de retorno (simples e descontado) de um projeto."""
    r = float(projeto.taxa_desconto) / 100
    cresc, infl = float(projeto.crescimento) / 100, float(projeto.inflacao_custos) / 100
    fluxos, linhas = [-float(projeto.investimento)], []
    acumulado = fluxos[0]
    linhas.append({'ano': 0, 'receita': 0.0, 'custo': 0.0, 'residual': 0.0, 'fluxo': fluxos[0], 'acumulado': acumulado,
                   'presente': fluxos[0]})
    for t in range(1, projeto.anos + 1):
        receita = float(projeto.receita_anual) * (1 + cresc) ** (t - 1)
        custo = float(projeto.custo_anual) * (1 + infl) ** (t - 1)
        residual = float(projeto.valor_residual) if t == projeto.anos else 0.0
        fluxo = receita - custo + residual
        acumulado += fluxo
        fluxos.append(fluxo)
        linhas.append({'ano': t, 'receita': receita, 'custo': custo, 'residual': residual, 'fluxo': fluxo,
                       'acumulado': acumulado, 'presente': fluxo / (1 + r) ** t})
    descontados = [l['presente'] for l in linhas]
    tir, retorno, retorno_desc = _tir(fluxos), _retorno(fluxos), _retorno(descontados)
    vpl = _vpl(r, fluxos)
    for l in linhas:
        for chave in ('receita', 'custo', 'residual', 'fluxo', 'acumulado', 'presente'):
            l[chave] = _d(l[chave])
    return {'linhas': linhas, 'vpl': _d(vpl), 'tir': round(tir * 100, 2) if tir is not None else None,
            'retorno': round(retorno, 1) if retorno is not None else None,
            'retorno_descontado': round(retorno_desc, 1) if retorno_desc is not None else None,
            'viavel': vpl > 0, 'taxa': projeto.taxa_desconto,
            'total_fluxo': _d(sum(fluxos)), 'ganho_operacional': projeto.receita_anual - projeto.custo_anual}


# ─── Projeção do fluxo de caixa ──────────────────────────────────────────────

CENARIOS = [('Pessimista', Decimal('-15'), Decimal('10')), ('Base', ZERO, ZERO), ('Otimista', Decimal('10'), Decimal('-5'))]


def _meses(inicio, n):
    atual = date(inicio.year, inicio.month, 1)
    for _ in range(n):
        yield atual
        atual = servicos._mais_meses(atual, 1)


def projetar(meses=6, var_receitas=ZERO, var_despesas=ZERO, hoje=None, usar_taxa_do_sistema=True):
    """
    Saldo mês a mês nos próximos `meses`. Em cada categoria e mês vale o MAIOR entre o orçado e o já lançado (a
    pagar/receber, mais o pago), e do mês corrente tira-se o que já foi pago. Lançamentos vencidos em meses
    anteriores caem no mês corrente. Na categoria "Taxa administrativa", o piso também considera a taxa dos
    pedidos em andamento no sistema. `var_*` são variações em % sobre receitas e despesas (cenários).
    """
    hoje = hoje or timezone.localdate()
    primeiro = date(hoje.year, hoje.month, 1)
    saldo = servicos.saldos()[1]
    categorias = {c.pk: c for c in Categoria.objects.all()}
    taxa_sistema = {}
    if usar_taxa_do_sistema:
        for ano in {m.year for m in _meses(primeiro, meses)}:
            taxa_sistema.update({(ano, mes): v for mes, v in servicos.taxa_prevista_por_mes(ano).items()})
    orcado = defaultdict(lambda: ZERO)
    for i in ItemOrcamento.objects.filter(ano__in={m.year for m in _meses(primeiro, meses)}):
        orcado[(i.categoria_id, i.ano, i.mes)] += i.valor
    linhas = []
    for mes in _meses(primeiro, meses):
        proximo = servicos._mais_meses(mes, 1)
        lancado, pago = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
        movimentos = (Movimento.objects.filter(cancelado=False).exclude(tipo=Movimento.TRANSFERENCIA)
                      .exclude(categoria__patrimonial=True).annotate(vence=Coalesce('vencimento', 'data')))
        for m in movimentos.filter(vence__gte=mes, vence__lt=proximo):  # projeção de caixa: pelo vencimento
            lancado[m.categoria_id] += m.valor
            if m.pago() and m.data_pagamento >= mes:
                pago[m.categoria_id] += m.valor
        if mes == primeiro:
            for m in movimentos.filter(vence__lt=mes, data_pagamento__isnull=True):  # vencidos de meses anteriores
                lancado[m.categoria_id] += m.valor
        entradas = saidas = ZERO
        for pk, categoria in categorias.items():
            previsto = max(orcado[(pk, mes.year, mes.month)], lancado[pk])
            if categoria.chave == 'taxa_vendas':
                previsto = max(previsto, taxa_sistema.get((mes.year, mes.month), ZERO))
            restante = max(previsto - (pago[pk] if mes == primeiro else ZERO), ZERO)
            if categoria.tipo == Categoria.RECEITA:
                entradas += restante
            else:
                saidas += restante
        entradas = (entradas * (100 + var_receitas) / 100).quantize(CENT)
        saidas = (saidas * (100 + var_despesas) / 100).quantize(CENT)
        saldo += entradas - saidas
        linhas.append({'mes': mes, 'entradas': entradas, 'saidas': saidas, 'liquido': entradas - saidas, 'saldo': saldo})
    menor = min(linhas, key=lambda l: l['saldo']) if linhas else None
    return {'linhas': linhas, 'menor': menor, 'negativo': any(l['saldo'] < 0 for l in linhas)}


# ─── Exportação para o contador ──────────────────────────────────────────────

CABECALHO = ['Data (vencimento/competência)', 'Data do pagamento', 'Tipo', 'Categoria', 'Grupo', 'Descrição',
             'De/para quem', 'Documento', 'Conta', 'Conta destino', 'Valor', 'Situação', 'Código da categoria']


def linhas_para_o_contador(inicio, fim, *, limite=None):
    movimentos = (Movimento.objects.filter(data__range=(inicio, fim)).select_related('categoria', 'conta', 'conta_destino')
                  .order_by('data', 'pk'))
    for m in movimentos[:limite]:
        yield [m.data, m.data_pagamento, m.get_tipo_display().split(' (')[0],
               m.categoria.nome if m.categoria else '', m.categoria.grupo if m.categoria else '', m.descricao,
               m.contraparte, m.documento, m.conta.nome if m.conta else '', m.conta_destino.nome if m.conta_destino else '',
               m.valor, m.situacao(), m.categoria.codigo if m.categoria else '']


def exportar_xlsx(inicio, fim):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    livro = Workbook()
    planilha = livro.active
    planilha.title = 'Lançamentos'
    planilha.append(CABECALHO)
    for celula in planilha[1]:
        celula.font = Font(bold=True)
    for linha in linhas_para_o_contador(inicio, fim):
        planilha.append(linha)
    for coluna, largura in zip('ABCDEFGHIJKLM', (14, 14, 13, 38, 18, 50, 28, 16, 24, 24, 14, 12, 12)):
        planilha.column_dimensions[coluna].width = largura
    for linha in planilha.iter_rows(min_row=2):
        linha[0].number_format = linha[1].number_format = 'DD/MM/YYYY'
        linha[10].number_format = '#,##0.00'
    saida = io.BytesIO()
    livro.save(saida)
    return saida.getvalue()


def exportar_csv(inicio, fim):
    import csv
    saida = io.StringIO()
    escritor = csv.writer(saida, delimiter=';')
    escritor.writerow(CABECALHO)
    for linha in linhas_para_o_contador(inicio, fim):
        escritor.writerow([f'{c:%d/%m/%Y}' if isinstance(c, date) else (str(c).replace('.', ',') if isinstance(c, Decimal) else c)
                           for c in linha])
    return ('﻿' + saida.getvalue()).encode('utf-8')
