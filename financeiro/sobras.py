"""
Sobras, perdas e fundos (Estatuto, art. 49 a 52).

O resultado é apurado por natureza da operação (comercialização, trator, outras): receitas menos despesas diretas. As despesas
administrativas são rateadas entre as operações na proporção da margem de cada uma (§ 1º do art. 50; o estatuto não diz qual
medida de "proporção das operações", e esta é uma escolha a confirmar com o contador). Das sobras vão no mínimo 10% ao Fundo de
Reserva e 5% ao FATES; o restante fica à disposição da Assembleia Geral, e a distribuição entre os associados é proporcional ao
movimento de cada um. As perdas saem do Fundo de Reserva e, se não bastar, são rateadas também pelo movimento.
"""

from collections import defaultdict
from decimal import Decimal as D, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum

from assembleias import servicos as assembleias
from assembleias.models import Encontro
from fornecimentos.models import Fornecimento, Lancamento
from trator.models import Servico

from .models import Apuracao, Categoria, Movimento, RateioSobra

ZERO = D('0.00')
CENTAVO = D('0.01')
OPERACOES = [(Categoria.COMERCIALIZACAO, 'Comercialização da produção'), (Categoria.TRATOR, 'Serviços de trator'),
             (Categoria.OUTRAS, 'Outras operações'), (Categoria.NAO_ASSOCIADOS, 'Operações com não associados')]


def _q(valor):
    return D(valor).quantize(CENTAVO, ROUND_HALF_UP)


def _gravar(objeto, motivo):
    objeto._change_reason = motivo[:100]
    objeto.save()
    return objeto


# ─── Movimento de cada associado ─────────────────────────────────────────────

def movimentos_dos_associados(ano):
    """{operação: {id do cooperado: valor}}: o que cada um movimentou com a cooperativa no exercício."""
    comercializacao, trator = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
    for f in Fornecimento.objects.filter(status=Fornecimento.CONFERIDO, data_entrega__year=ano).select_related('produto'):
        comercializacao[f.cooperado_id] += f.valor_bruto()
    for s in Servico.objects.filter(status=Servico.CONFERIDO, conferido_em__year=ano).select_related('tipo'):
        if s.cobranca != Servico.ISENTO and s.valor_total() is not None:
            trator[s.cooperado_id] += s.valor_total()
    total = defaultdict(lambda: ZERO)
    for fonte in (comercializacao, trator):
        for c, v in fonte.items():
            total[c] += v
    return {Categoria.COMERCIALIZACAO: dict(comercializacao), Categoria.TRATOR: dict(trator),
            Categoria.OUTRAS: dict(total)}


def _partes(valor, movimentos):
    """Divide `valor` pelos associados na proporção do movimento; a sobra de centavos vai para o maior."""
    base = sum(movimentos.values(), ZERO)
    if valor == ZERO or base <= ZERO:
        return {}
    partes = {c: _q(valor * m / base) for c, m in movimentos.items() if m > ZERO}
    diferenca = valor - sum(partes.values(), ZERO)
    if diferenca and partes:
        maior = max(partes, key=lambda c: movimentos[c])
        partes[maior] += diferenca
    return partes


# ─── Apuração ────────────────────────────────────────────────────────────────

def saldo_da_reserva(antes_de=None):
    """Fundo de Reserva acumulado das apurações aprovadas (antes do exercício `antes_de`), menos perdas cobertas."""
    apuradas = Apuracao.objects.filter(status=Apuracao.APROVADA)
    if antes_de:
        apuradas = apuradas.filter(ano__lt=antes_de)
    return sum((a.reserva + a.a_reserva - a.perda_coberta for a in apuradas), ZERO)


def saldo_do_fates(antes_de=None):
    """FATES acumulado menos o que já foi gasto (categoria própria do plano de contas)."""
    apuradas = Apuracao.objects.filter(status=Apuracao.APROVADA)
    if antes_de:
        apuradas = apuradas.filter(ano__lt=antes_de)
    from .padroes import CHAVES_FATES
    gasto = Movimento.objects.filter(cancelado=False, categoria__chave__in=CHAVES_FATES, tipo=Movimento.DESPESA)
    if antes_de:
        gasto = gasto.filter(data__year__lt=antes_de)
    return sum((a.fates for a in apuradas), ZERO) - (gasto.aggregate(t=Sum('valor'))['t'] or ZERO)


def resultado_por_operacao(ano):
    """[{operacao, nome, receitas, diretas, margem, rateio, resultado}] e o total das despesas administrativas."""
    movimentos = (Movimento.objects.filter(cancelado=False, data__year=ano).exclude(tipo=Movimento.TRANSFERENCIA)
                  .exclude(categoria__patrimonial=True).select_related('categoria'))
    receitas, diretas, indiretas = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO), ZERO
    for m in movimentos:
        operacao = m.categoria.operacao if m.categoria else ''
        if m.tipo == Movimento.RECEITA:
            receitas[operacao or Categoria.OUTRAS] += m.valor
        elif operacao:
            diretas[operacao] += m.valor
        else:
            indiretas += m.valor
    linhas = [{'operacao': o, 'nome': n, 'receitas': receitas[o], 'diretas': diretas[o],
               'margem': receitas[o] - diretas[o]} for o, n in OPERACOES]
    base = [max(ZERO, l['margem']) for l in linhas]
    if sum(base) == ZERO:
        base = [l['receitas'] for l in linhas]
    if sum(base) == ZERO:
        base = [D('1') if o == Categoria.OUTRAS else ZERO for o, _ in OPERACOES]  # nada a proporcionar: tudo em "outras"
    total_base = sum(base)
    rateios = [_q(indiretas * b / total_base) for b in base]
    rateios[base.index(max(base))] += indiretas - sum(rateios)
    for l, r in zip(linhas, rateios):
        l['rateio'], l['resultado'] = r, l['margem'] - r
    return linhas, indiretas


@transaction.atomic
def apurar(ano, *, perc_reserva=None, perc_fates=None):
    """Calcula (ou recalcula) a apuração do exercício e o rateio entre os associados. Aprovada não se recalcula."""
    apuracao, _ = Apuracao.objects.get_or_create(ano=ano)
    if apuracao.status == Apuracao.APROVADA:
        raise ValidationError('Este exercício já foi aprovado pela assembleia.')
    pr = D(perc_reserva) if perc_reserva is not None else apuracao.perc_reserva
    pf = D(perc_fates) if perc_fates is not None else apuracao.perc_fates
    if pr < Apuracao.MINIMO_RESERVA or pf < Apuracao.MINIMO_FATES:
        raise ValidationError('O estatuto manda destinar no mínimo 10% ao Fundo de Reserva e 5% ao FATES (art. 50, § 2º).')
    if pr + pf > 100:
        raise ValidationError('Os percentuais passam de 100%.')
    linhas, indiretas = resultado_por_operacao(ano)
    movimentos = movimentos_dos_associados(ano)
    sobras = perdas = reserva = fates = restante = ZERO
    sobra_de, perda_de = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
    for l in linhas:
        mov = movimentos.get(l['operacao']) or movimentos[Categoria.OUTRAS]
        if l['resultado'] > ZERO and l['operacao'] == Categoria.NAO_ASSOCIADOS:
            # Resultado de operações com não associados vai todo ao FATES (Lei 5.764/71, art. 87): não se distribui.
            l.update(sobra=l['resultado'], reserva=ZERO, fates=l['resultado'], restante=ZERO, perda=ZERO)
            sobras, fates = sobras + l['sobra'], fates + l['fates']
        elif l['resultado'] > ZERO:
            r, f = _q(l['resultado'] * pr / 100), _q(l['resultado'] * pf / 100)
            l.update(sobra=l['resultado'], reserva=r, fates=f, restante=l['resultado'] - r - f, perda=ZERO)
            sobras, reserva, fates, restante = sobras + l['sobra'], reserva + r, fates + f, restante + l['restante']
            for c, v in _partes(l['restante'], mov).items():
                sobra_de[c] += v
        else:
            l.update(sobra=ZERO, reserva=ZERO, fates=ZERO, restante=ZERO, perda=-l['resultado'])
            perdas += l['perda']
    coberta = min(perdas, max(ZERO, saldo_da_reserva(antes_de=ano)))
    rateada = perdas - coberta
    for l in linhas:
        if l['perda'] and rateada:
            mov = movimentos.get(l['operacao']) or movimentos[Categoria.OUTRAS]
            for c, v in _partes(_q(rateada * l['perda'] / perdas), mov).items():
                perda_de[c] += v
    apuracao.perc_reserva, apuracao.perc_fates = pr, pf
    apuracao.detalhe = [{k: (str(v) if isinstance(v, D) else v) for k, v in l.items()} for l in linhas]
    apuracao.sobras, apuracao.perdas, apuracao.reserva, apuracao.fates = sobras, perdas, reserva, fates
    apuracao.restante, apuracao.perda_coberta, apuracao.perda_rateada = restante, coberta, rateada
    apuracao.a_distribuir = apuracao.a_reserva = apuracao.retido = ZERO
    _gravar(apuracao, f'apuração do exercício {ano}')
    apuracao.rateios.all().delete()
    total = movimentos[Categoria.OUTRAS]
    for c in set(sobra_de) | set(perda_de):
        _gravar(RateioSobra(apuracao=apuracao, cooperado_id=c, movimento=total.get(c, ZERO), sobra=sobra_de.get(c, ZERO),
                            perda=perda_de.get(c, ZERO)), 'rateio')
    apuracao.indiretas = indiretas
    return apuracao


@transaction.atomic
def aprovar(apuracao, usuario, encontro, *, a_distribuir, a_reserva, retido):
    """A assembleia ordinária que examina as contas decide o destino do restante das sobras (art. 50, § 2º, c)."""
    if apuracao.status == Apuracao.APROVADA:
        raise ValidationError('Este exercício já foi aprovado.')
    if encontro is None or encontro.tipo != Encontro.AGO or encontro.status not in (Encontro.REALIZADA, Encontro.ASSINADA):
        raise ValidationError('Escolha a assembleia geral ordinária (já realizada) que aprovou as contas.')
    if assembleias.exercicio_da(encontro.data) != apuracao.ano:
        raise ValidationError(f'Esta assembleia examinou as contas de {assembleias.exercicio_da(encontro.data)}, '
                              f'não de {apuracao.ano}.')
    a_distribuir, a_reserva, retido = _q(a_distribuir), _q(a_reserva), _q(retido)
    if min(a_distribuir, a_reserva, retido) < ZERO:
        raise ValidationError('Os valores não podem ser negativos.')
    if a_distribuir + a_reserva + retido != apuracao.restante:
        raise ValidationError(f'A decisão da assembleia deve fechar com o restante das sobras, R$ {apuracao.restante:.2f}: '
                              f'distribuir + reserva + retido somam R$ {a_distribuir + a_reserva + retido:.2f}.')
    fracao = a_distribuir / apuracao.restante if apuracao.restante else ZERO
    data = encontro.data
    for r in apuracao.rateios.select_related('cooperado'):
        credito, debito = _q(r.sobra * fracao), r.perda
        if credito >= CENTAVO:
            _gravar(Lancamento(cooperado=r.cooperado, data=data, tipo=Lancamento.AJUSTE, valor=credito,
                               descricao=f'Sobras do exercício {apuracao.ano} (assembleia de {data:%d/%m/%Y})',
                               criado_por=usuario), 'sobras distribuídas')
        if debito >= CENTAVO:
            _gravar(Lancamento(cooperado=r.cooperado, data=data, tipo=Lancamento.DESCONTO, valor=debito,
                               descricao=f'Perdas do exercício {apuracao.ano} rateadas (assembleia de {data:%d/%m/%Y})',
                               criado_por=usuario), 'perdas rateadas')
    apuracao.a_distribuir, apuracao.a_reserva, apuracao.retido = a_distribuir, a_reserva, retido
    apuracao.encontro, apuracao.status = encontro, Apuracao.APROVADA
    return _gravar(apuracao, f'aprovada na assembleia de {data:%d/%m/%Y}')
