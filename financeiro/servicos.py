"""Regras do financeiro: lançar, baixar, cancelar, parcelar, saldos, resultado, orçamento e fluxo de caixa."""

import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from fornecimentos.models import Fornecimento
from fornecimentos.models import Lancamento as LancamentoDoExtrato

from .models import Categoria, Conta, ItemOrcamento, Movimento

ZERO = Decimal('0')
CENT = Decimal('0.01')


def _gravar(movimento, motivo):
    movimento._change_reason = motivo[:100]
    movimento.save()
    return movimento


def _mais_meses(data, n):
    """A mesma data n meses depois (dia 31 vira o último dia do mês)."""
    mes = data.month - 1 + n
    ano, mes = data.year + mes // 12, mes % 12 + 1
    dia = data.day
    while True:
        try:
            return date(ano, mes, dia)
        except ValueError:
            dia -= 1


def _exigir_autorizacao(movimento):
    """Financiamento, imóvel e auditoria só com a assembleia que autorizou (art. 36, § 1º, g e i; art. 31, VI)."""
    exigencia = movimento.categoria.autorizacao
    if not exigencia or movimento.pk:
        return
    encontro = movimento.autorizacao
    if encontro is None:
        raise ValidationError(f'"{movimento.categoria}" exige autorização da assembleia geral: informe a assembleia que '
                              'autorizou (art. 36 do Estatuto).')
    from assembleias.models import Encontro
    if not encontro.assembleia() or encontro.status not in (Encontro.REALIZADA, Encontro.ASSINADA):
        raise ValidationError('A autorização precisa de uma assembleia geral já realizada.')
    if exigencia == Categoria.AGE and encontro.tipo != Encontro.AGE:
        raise ValidationError('Alienar ou onerar imóveis é matéria da assembleia geral extraordinária (art. 31, VI), '
                              'com 2/3 dos presentes.')
    if encontro.data > movimento.data:
        raise ValidationError(f'A assembleia de {encontro.data:%d/%m/%Y} é posterior ao lançamento: a autorização vem antes.')


def _validar(movimento):
    if movimento.tipo == Movimento.TRANSFERENCIA:
        if movimento.conta_id is None or movimento.conta_destino_id is None:
            raise ValidationError('Transferência: informe a conta de origem e a de destino.')
        if movimento.conta_id == movimento.conta_destino_id:
            raise ValidationError('A conta de origem e a de destino são a mesma.')
        movimento.categoria = None
    else:
        movimento.conta_destino = None
        if movimento.categoria_id is None:
            raise ValidationError('Escolha a categoria.')
        esperado = Categoria.RECEITA if movimento.tipo == Movimento.RECEITA else Categoria.DESPESA
        if movimento.categoria.tipo != esperado:
            raise ValidationError(f'A categoria "{movimento.categoria}" é de {movimento.categoria.get_tipo_display().lower()}, '
                                  f'não de {"receita" if esperado == Categoria.RECEITA else "despesa"}.')
        _exigir_autorizacao(movimento)
    if movimento.data_pagamento and movimento.conta_id is None:
        raise ValidationError('Para marcar como pago ou recebido, escolha a conta.')
    if movimento.data_pagamento and movimento.data_pagamento > timezone.localdate():
        raise ValidationError('A data do pagamento não pode ser no futuro.')


def lancar(movimento, usuario, *, parcelas=1, a_cada_meses=1):
    """
    Grava o lançamento. `parcelas` > 1 cria uma parcela por mês (a primeira no vencimento informado; só a primeira
    pode vir já paga). Devolve a lista de lançamentos criados.
    """
    if parcelas < 1 or parcelas > 120:
        raise ValidationError('O número de parcelas vai de 1 a 120.')
    movimento.criado_por = usuario
    _validar(movimento)
    if parcelas == 1:
        return [_gravar(movimento, 'lançado')]
    grupo, base = uuid.uuid4().hex[:12], movimento
    total, parte = base.valor, (base.valor / parcelas).quantize(CENT)
    criados = []
    with transaction.atomic():
        for n in range(parcelas):
            valor = parte if n < parcelas - 1 else total - parte * (parcelas - 1)
            m = Movimento(tipo=base.tipo, descricao=f'{base.descricao} ({n + 1}/{parcelas})', categoria=base.categoria,
                          valor=valor, data=_mais_meses(base.data, n * a_cada_meses), conta=base.conta,
                          contraparte=base.contraparte, documento=base.documento, observacoes=base.observacoes,
                          autorizacao=base.autorizacao, grupo_parcelas=grupo, criado_por=usuario,
                          data_pagamento=base.data_pagamento if n == 0 else None)
            criados.append(_gravar(m, 'lançado em parcelas'))
    return criados


def baixar(movimento, usuario, *, data, conta=None):
    """Marca como pago/recebido."""
    if movimento.cancelado:
        raise ValidationError('Lançamento cancelado.')
    if movimento.pago():
        raise ValidationError('Este lançamento já está pago.')
    movimento.data_pagamento, movimento.conta = data, conta or movimento.conta
    _validar(movimento)
    return _gravar(movimento, f'pago em {data:%d/%m/%Y}')


def estornar(movimento, usuario, motivo):
    """Desfaz a baixa (voltou a ficar em aberto)."""
    if not movimento.pago():
        raise ValidationError('Este lançamento não está pago.')
    if hasattr(movimento, 'linha_extrato'):
        raise ValidationError('Este lançamento está conciliado com o extrato do banco. Desfaça a conciliação antes.')
    if not (motivo or '').strip():
        raise ValidationError('Informe o motivo.')
    movimento.data_pagamento = None
    return _gravar(movimento, f'baixa desfeita: {motivo.strip()}')


def cancelar(movimento, usuario, motivo):
    motivo = (motivo or '').strip()
    if not motivo:
        raise ValidationError('Informe o motivo do cancelamento.')
    if movimento.cancelado:
        raise ValidationError('Lançamento já cancelado.')
    if hasattr(movimento, 'linha_extrato'):
        raise ValidationError('Este lançamento está conciliado com o extrato do banco. Desfaça a conciliação antes.')
    movimento.cancelado, movimento.motivo_cancelamento = True, motivo
    return _gravar(movimento, f'cancelado: {motivo}')


# ─── Saldos ──────────────────────────────────────────────────────────────────

def saldo_da_conta(conta, ate=None):
    """Saldo inicial + o que entrou − o que saiu (só lançamentos pagos, não cancelados) até a data."""
    ate = ate or timezone.localdate()
    pagos = Movimento.objects.filter(cancelado=False, data_pagamento__isnull=False, data_pagamento__gt=conta.data_saldo,
                                     data_pagamento__lte=ate)
    entradas = pagos.filter(Q(tipo=Movimento.RECEITA, conta=conta) | Q(tipo=Movimento.TRANSFERENCIA, conta_destino=conta))
    saidas = pagos.filter(Q(tipo=Movimento.DESPESA, conta=conta) | Q(tipo=Movimento.TRANSFERENCIA, conta=conta))
    soma = lambda qs: qs.aggregate(t=Sum('valor'))['t'] or ZERO
    return conta.saldo_inicial + soma(entradas) - soma(saidas)


def saldos():
    """[(conta, saldo)] das contas ativas e o total."""
    lista = [(c, saldo_da_conta(c)) for c in Conta.objects.filter(ativa=True)]
    return lista, sum((s for _, s in lista), ZERO)


def em_aberto(tipo, hoje=None, dias=None):
    """Lançamentos de receita ou despesa ainda não pagos (vencidos e a vencer), dentro de `dias` se informado."""
    hoje = hoje or timezone.localdate()
    abertos = Movimento.objects.filter(tipo=tipo, cancelado=False, data_pagamento__isnull=True).select_related('categoria')
    if dias is not None:
        abertos = abertos.filter(data__lte=hoje + timedelta(days=dias))
    return abertos.order_by('data')


def totais_em_aberto(hoje=None):
    hoje = hoje or timezone.localdate()
    resumo = {}
    for tipo, nome in ((Movimento.DESPESA, 'pagar'), (Movimento.RECEITA, 'receber')):
        abertos = list(em_aberto(tipo, hoje))
        vencidos = [m for m in abertos if m.data < hoje]
        proximos = [m for m in abertos if hoje <= m.data <= hoje + timedelta(days=7)]
        resumo[nome] = {'total': sum((m.valor for m in abertos), ZERO), 'n': len(abertos),
                        'vencido': sum((m.valor for m in vencidos), ZERO), 'n_vencidos': len(vencidos),
                        'semana': sum((m.valor for m in proximos), ZERO), 'n_semana': len(proximos)}
    return resumo


# ─── Resultado (DRE gerencial) ───────────────────────────────────────────────

def resultado(inicio, fim, so_pagos=False):
    """
    Receitas e despesas do período por categoria (regime de competência: pela data de vencimento/competência;
    `so_pagos` mostra só o que já foi pago ou recebido). Transferências e categorias patrimoniais (capital social) não entram.
    """
    movimentos = (Movimento.objects.filter(cancelado=False, data__range=(inicio, fim))
                  .exclude(tipo=Movimento.TRANSFERENCIA).exclude(categoria__patrimonial=True))
    if so_pagos:
        movimentos = movimentos.filter(data_pagamento__isnull=False)
    por_categoria = defaultdict(lambda: ZERO)
    for m in movimentos.select_related('categoria'):
        por_categoria[m.categoria] += m.valor
    grupos = {Categoria.RECEITA: defaultdict(list), Categoria.DESPESA: defaultdict(list)}
    for categoria, valor in sorted(por_categoria.items(), key=lambda i: (i[0].grupo, -i[1])):
        grupos[categoria.tipo][categoria.grupo or 'Sem grupo'].append({'categoria': categoria, 'valor': valor})
    montar = lambda tipo: [{'grupo': g, 'itens': itens, 'total': sum((i['valor'] for i in itens), ZERO)}
                           for g, itens in grupos[tipo].items()]
    receitas, despesas = montar(Categoria.RECEITA), montar(Categoria.DESPESA)
    total_r = sum((g['total'] for g in receitas), ZERO)
    total_d = sum((g['total'] for g in despesas), ZERO)
    return {'receitas': receitas, 'despesas': despesas, 'total_receitas': total_r, 'total_despesas': total_d,
            'resultado': total_r - total_d}


def resultado_por_mes(ano):
    """Receitas, despesas e resultado de cada mês do ano (competência)."""
    meses = []
    for mes in range(1, 13):
        inicio = date(ano, mes, 1)
        fim = _mais_meses(inicio, 1) - timedelta(days=1)
        r = resultado(inicio, fim)
        meses.append({'mes': mes, 'receitas': r['total_receitas'], 'despesas': r['total_despesas'],
                      'resultado': r['resultado']})
    return meses


def fluxo_de_caixa(ano):
    """Entradas e saídas efetivamente pagas em cada mês do ano (regime de caixa) e o saldo acumulado."""
    pagos = Movimento.objects.filter(cancelado=False, data_pagamento__year=ano).exclude(tipo=Movimento.TRANSFERENCIA)
    entradas, saidas = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
    for m in pagos:
        (entradas if m.tipo == Movimento.RECEITA else saidas)[m.data_pagamento.month] += m.valor
    saldo_inicial_ano = sum((saldo_da_conta(c, date(ano - 1, 12, 31)) for c in Conta.objects.filter(ativa=True)), ZERO)
    acumulado, linhas = saldo_inicial_ano, []
    for mes in range(1, 13):
        acumulado += entradas[mes] - saidas[mes]
        linhas.append({'mes': mes, 'entradas': entradas[mes], 'saidas': saidas[mes],
                       'liquido': entradas[mes] - saidas[mes], 'saldo': acumulado})
    return saldo_inicial_ano, linhas


# ─── Orçamento ───────────────────────────────────────────────────────────────

def orcamento(ano):
    """Grade por categoria e mês: orçado × realizado (competência)."""
    orcado = {(i.categoria_id, i.mes): i.valor for i in ItemOrcamento.objects.filter(ano=ano)}
    realizado = defaultdict(lambda: ZERO)
    for m in (Movimento.objects.filter(cancelado=False, data__year=ano).exclude(tipo=Movimento.TRANSFERENCIA)
              .exclude(categoria__patrimonial=True)):
        realizado[(m.categoria_id, m.data.month)] += m.valor
    linhas = []
    for categoria in Categoria.objects.filter(ativa=True):
        meses = [{'mes': mes, 'orcado': orcado.get((categoria.pk, mes), ZERO),
                  'realizado': realizado.get((categoria.pk, mes), ZERO)} for mes in range(1, 13)]
        total_o, total_r = sum((m['orcado'] for m in meses), ZERO), sum((m['realizado'] for m in meses), ZERO)
        if total_o or total_r:
            linhas.append({'categoria': categoria, 'meses': meses, 'orcado': total_o, 'realizado': total_r,
                           'diferenca': total_r - total_o})
    return linhas


def salvar_orcamento(ano, valores):
    """`valores` = {(id da categoria, mês): Decimal}. Zero apaga o item; nada de outro ano é mexido."""
    with transaction.atomic():
        for (categoria_id, mes), valor in valores.items():
            if not 1 <= mes <= 12:
                raise ValidationError('Mês inválido.')
            if valor < 0:
                raise ValidationError('O orçamento não pode ser negativo.')
            if valor == 0:
                ItemOrcamento.objects.filter(ano=ano, categoria_id=categoria_id, mes=mes).delete()
            else:
                ItemOrcamento.objects.update_or_create(ano=ano, categoria_id=categoria_id, mes=mes,
                                                       defaults={'valor': valor})


def copiar_orcamento(de_ano, para_ano):
    """Leva o orçamento de um ano para o seguinte (não sobrescreve o que já existe no destino)."""
    if ItemOrcamento.objects.filter(ano=para_ano).exists():
        raise ValidationError(f'{para_ano} já tem orçamento.')
    itens = list(ItemOrcamento.objects.filter(ano=de_ano))
    if not itens:
        raise ValidationError(f'{de_ano} não tem orçamento para copiar.')
    ItemOrcamento.objects.bulk_create([ItemOrcamento(ano=para_ano, categoria_id=i.categoria_id, mes=i.mes,
                                                     valor=i.valor) for i in itens])
    return len(itens)


# ─── Ligação com o resto do sistema ──────────────────────────────────────────

def repasses_nao_trazidos():
    """Repasses e adiantamentos do extrato dos cooperados que ainda não viraram lançamento no financeiro."""
    trazidos = Movimento.objects.filter(origem='extrato').values_list('origem_id', flat=True)
    return (LancamentoDoExtrato.objects.filter(tipo__in=(LancamentoDoExtrato.REPASSE, LancamentoDoExtrato.ADIANTAMENTO))
            .exclude(pk__in=trazidos).select_related('cooperado').order_by('data'))


def trazer_repasses(conta, usuario):
    """Cria uma despesa paga (categoria "Repasses aos cooperados") para cada repasse/adiantamento do extrato."""
    categoria = Categoria.objects.filter(chave='repasses').first()
    if categoria is None:
        raise ValidationError('A categoria "Repasses aos cooperados" não existe mais. Recrie-a (chave "repasses").')
    n = 0
    with transaction.atomic():
        for l in repasses_nao_trazidos():
            _gravar(Movimento(tipo=Movimento.DESPESA, descricao=f'{l.get_tipo_display()}: {l.cooperado} — {l.descricao}'[:250],
                              categoria=categoria, valor=l.valor, data=l.data, data_pagamento=l.data, conta=conta,
                              contraparte=l.cooperado.nome, origem='extrato', origem_id=l.pk, criado_por=usuario),
                    'trazido do extrato do cooperado')
            n += 1
    return n


def taxa_prevista_por_mes(ano):
    """Taxa da COOPEMA dos pedidos aos cooperados ainda em andamento (confirmados, entregues): entra no caixa
    quando a venda é conferida e paga; aqui, por mês da entrega."""
    previsto = defaultdict(lambda: ZERO)
    for f in Fornecimento.objects.filter(status__in=(Fornecimento.CONFIRMADO, Fornecimento.ENTREGUE),
                                         data_entrega__year=ano):
        previsto[f.data_entrega.month] += f.valor_taxa()
    return previsto
