"""Regras do fornecimento. As views só chamam estas funções."""

from collections import defaultdict
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Sum

from pedidos.models import ItemPedido, Pedido
from pedidos.servicos import MOTIVO_MAX, MOTIVO_MIN, validar_motivo

from .models import Fornecimento, Lancamento, PrecoProduto, RegraLimite

ZERO = Decimal('0')


# ─── Preço ───────────────────────────────────────────────────────────────────

def preco_para(cooperado, produto, dia):
    """(PrecoProduto) da tabela do grupo do cooperado vigente em `dia`, senão da tabela geral."""
    vigentes = PrecoProduto.objects.select_related('tabela').filter(
        produto=produto, tabela__inicio__lte=dia, tabela__fim__gte=dia)
    if cooperado.grupo_id:
        preco = vigentes.filter(tabela__grupo_id=cooperado.grupo_id).first()
        if preco is not None:
            return preco
    preco = vigentes.filter(tabela__grupo__isnull=True).first()
    if preco is None:
        raise ValidationError(f'"{produto}" não tem preço em nenhuma tabela vigente em {dia:%d/%m/%Y}. '
                              'Cadastre o preço em Fornecimentos → Tabelas de preços.')
    return preco


# ─── Limites PNAE/PAA ────────────────────────────────────────────────────────

def regra_para(programa, ano, modalidade=''):
    """A regra do programa no exercício, para a modalidade (ou a regra geral do programa)."""
    regras = RegraLimite.objects.filter(programa=programa, exercicio=ano)
    return regras.filter(modalidade=modalidade).first() or regras.filter(modalidade='').first()


def _da_regra(regra):
    filtro = Q(programa_id=regra.programa_id, data_entrega__year=regra.exercicio)
    if regra.modalidade:
        filtro &= Q(modalidade=regra.modalidade)
    return filtro


def apurar(unidade, regra, ignorar=None):
    """
    Consumo do limite da unidade (CAF): realizado (conferido) e comprometido (pedido e ainda não
    conferido). Cada fornecimento entra em um dos dois, nunca nos dois.
    """
    fornecimentos = Fornecimento.objects.filter(_da_regra(regra), unidade=unidade)
    if ignorar is not None and ignorar.pk:
        fornecimentos = fornecimentos.exclude(pk=ignorar.pk)
    realizado = comprometido = ZERO
    for f in fornecimentos.filter(status__in=(Fornecimento.CONFERIDO,) + Fornecimento.EM_ANDAMENTO):
        if f.status == Fornecimento.CONFERIDO:
            realizado += f.valor_bruto()
        else:
            comprometido += f.valor_bruto()
    usado = realizado + comprometido
    percentual = int(usado * 100 / regra.limite) if regra.limite else 0
    if usado > regra.limite:
        nivel = 'excedido'
    elif percentual >= regra.alerta_2:
        nivel = 'alerta_2'
    elif percentual >= regra.alerta_1:
        nivel = 'alerta_1'
    else:
        nivel = 'ok'
    return {
        'regra': regra, 'limite': regra.limite, 'realizado': realizado, 'comprometido': comprometido,
        'saldo': regra.limite - usado, 'percentual': percentual, 'nivel': nivel,
        'pct_realizado': min(100, int(realizado * 100 / regra.limite)) if regra.limite else 0,
        'pct_comprometido': min(100, int(usado * 100 / regra.limite)) if regra.limite else 0,
    }


def cotas_da_unidade(unidade, ano):
    """Apuração de todas as regras do exercício para a unidade."""
    if unidade is None:
        return []
    return [apurar(unidade, r) for r in RegraLimite.objects.filter(exercicio=ano).select_related('programa')]


def conferir_limite(fornecimento):
    """Avisos (lista de textos) se o fornecimento passar do limite; ValidationError se a regra bloqueia."""
    if not fornecimento.programa.tem_limite:
        return []
    if fornecimento.unidade is None:
        return [f'{fornecimento.cooperado} não tem unidade produtiva (CAF): o limite do '
                f'{fornecimento.programa} não pôde ser conferido.']
    regra = regra_para(fornecimento.programa, fornecimento.data_entrega.year, fornecimento.modalidade)
    if regra is None:
        return [f'Não há limite cadastrado para {fornecimento.programa} {fornecimento.data_entrega.year}.']
    apuracao = apurar(fornecimento.unidade, regra, ignorar=fornecimento)
    saldo_depois = apuracao['saldo'] - fornecimento.valor_bruto()
    if saldo_depois < 0:
        texto = (f'{fornecimento.unidade}: este pedido passa do limite do {regra} em R$ {-saldo_depois:.2f} '
                 f'(saldo antes dele: R$ {apuracao["saldo"]:.2f}).')
        if regra.bloquear:
            raise ValidationError(texto)
        return [texto]
    usado = regra.limite - saldo_depois
    if regra.limite and usado * 100 / regra.limite >= regra.alerta_1:
        return [f'{fornecimento.unidade}: com este pedido, {int(usado * 100 / regra.limite)}% do limite do {regra} '
                'fica comprometido.']
    return []


# ─── Ciclo do fornecimento ───────────────────────────────────────────────────

def _salvar(fornecimento, motivo=''):
    """Salva com o motivo no histórico (aparece na auditoria e na tela do fornecimento)."""
    fornecimento._change_reason = motivo[:100] if motivo else None
    fornecimento.save()
    return fornecimento


def atribuir(*, cooperado, produto, programa, data_entrega, quantidade, usuario, origem=Fornecimento.COLEGIOS,
             modalidade='', destino='', observacoes=''):
    """Pede ao cooperado. Retorna (fornecimento, avisos)."""
    if quantidade <= 0:
        raise ValidationError('Informe uma quantidade maior que zero.')
    if cooperado.situacao != cooperado.ATIVO:
        raise ValidationError(f'{cooperado} está {cooperado.get_situacao_display().lower()}.')
    preco = preco_para(cooperado, produto, data_entrega)
    fornecimento = Fornecimento(
        cooperado=cooperado, unidade=cooperado.unidade_principal(), produto=produto, programa=programa,
        modalidade=modalidade, origem=origem, data_entrega=data_entrega, destino=destino,
        quantidade_solicitada=quantidade, preco=preco.preco, taxa=preco.tabela.taxa, tabela=preco.tabela,
        observacoes=observacoes, criado_por=usuario,
    )
    with transaction.atomic():
        avisos = conferir_limite(fornecimento)
        _salvar(fornecimento, 'Pedido ao cooperado')
    return fornecimento, avisos


def _exigir(fornecimento, *status):
    if fornecimento.status not in status:
        raise ValidationError(f'Este fornecimento está "{fornecimento.get_status_display()}" e não aceita esta ação.')


def _justificativa(texto):
    texto = (texto or '').strip()
    if len(texto) < MOTIVO_MIN:
        raise ValidationError(f'Explique o motivo em ao menos {MOTIVO_MIN} caracteres.')
    return texto[:MOTIVO_MAX]


def responder(fornecimento, acao, *, quantidade=None, justificativa=''):
    """O cooperado confirma, pede ajuste (outra quantidade) ou recusa. Só antes de confirmado."""
    _exigir(fornecimento, Fornecimento.ATRIBUIDO)
    if acao == 'confirmar':
        fornecimento.quantidade_confirmada = fornecimento.quantidade_solicitada
        fornecimento.status = Fornecimento.CONFIRMADO
        return _salvar(fornecimento, 'Cooperado confirmou')
    if acao == 'ajuste':
        if quantidade is None or quantidade <= 0 or quantidade == fornecimento.quantidade_solicitada:
            raise ValidationError('Informe a quantidade que você consegue entregar.')
        fornecimento.quantidade_proposta = quantidade
        fornecimento.resposta = _justificativa(justificativa)
        fornecimento.status = Fornecimento.AJUSTE
        return _salvar(fornecimento, 'Cooperado pediu ajuste')
    if acao == 'recusar':
        fornecimento.resposta = _justificativa(justificativa)
        fornecimento.status = Fornecimento.RECUSADO
        return _salvar(fornecimento, 'Cooperado recusou')
    raise ValidationError('Ação desconhecida.')


def aprovar_ajuste(fornecimento):
    _exigir(fornecimento, Fornecimento.AJUSTE)
    fornecimento.quantidade_confirmada = fornecimento.quantidade_proposta
    fornecimento.status = Fornecimento.CONFIRMADO
    with transaction.atomic():
        conferir_limite(fornecimento)
        return _salvar(fornecimento, 'COOPEMA aceitou o ajuste')


def alterar_quantidade(fornecimento, quantidade, motivo):
    """Só a equipe, com motivo. Depois de confirmado, o cooperado não altera mais."""
    _exigir(fornecimento, Fornecimento.ATRIBUIDO, Fornecimento.AJUSTE, Fornecimento.CONFIRMADO)
    motivo = validar_motivo(motivo)
    if quantidade <= 0:
        raise ValidationError('Para zerar, cancele o fornecimento.')
    if fornecimento.status == Fornecimento.CONFIRMADO:
        fornecimento.quantidade_confirmada = quantidade
    else:
        fornecimento.quantidade_solicitada = quantidade
        if fornecimento.status == Fornecimento.AJUSTE:
            fornecimento.status = Fornecimento.ATRIBUIDO  # nova quantidade: o cooperado responde de novo
            fornecimento.quantidade_proposta = None
    fornecimento.observacoes = _anotar(fornecimento.observacoes, f'Quantidade alterada para {quantidade:g}: {motivo}')
    with transaction.atomic():
        avisos = conferir_limite(fornecimento)
        _salvar(fornecimento, motivo)
    return avisos


def registrar_entrega(fornecimento, quantidade, observacao=''):
    _exigir(fornecimento, Fornecimento.CONFIRMADO, Fornecimento.ENTREGUE)
    if quantidade <= 0:
        raise ValidationError('Informe a quantidade entregue. Se não houve entrega, cancele com o motivo.')
    fornecimento.quantidade_entregue = quantidade
    fornecimento.status = Fornecimento.ENTREGUE
    motivo = 'Entrega registrada'
    if quantidade < fornecimento.quantidade_confirmada:
        motivo = f'Entrega parcial: {quantidade:g} de {fornecimento.quantidade_confirmada:g}'
    if observacao.strip():
        fornecimento.observacoes = _anotar(fornecimento.observacoes, f'Entrega: {observacao.strip()}')
    return _salvar(fornecimento, motivo)


def conferir(fornecimento, quantidade, motivo=''):
    """Quantidade aceita na conferência. Se for menor que a entregue, exige o motivo (divergência)."""
    _exigir(fornecimento, Fornecimento.ENTREGUE)
    if quantidade < 0 or quantidade > fornecimento.quantidade_entregue:
        raise ValidationError('A quantidade aceita vai de zero até a entregue.')
    texto = 'Conferido'
    if quantidade < fornecimento.quantidade_entregue:
        motivo = validar_motivo(motivo)
        texto = motivo
        fornecimento.observacoes = _anotar(fornecimento.observacoes,
                                           f'Divergência: aceitos {quantidade:g} de {fornecimento.quantidade_entregue:g}: {motivo}')
    fornecimento.quantidade_aceita = quantidade
    fornecimento.status = Fornecimento.CONFERIDO
    return _salvar(fornecimento, texto)


def cancelar(fornecimento, motivo):
    _exigir(fornecimento, *Fornecimento.EM_ANDAMENTO)
    motivo = validar_motivo(motivo)
    fornecimento.status = Fornecimento.CANCELADO
    fornecimento.observacoes = _anotar(fornecimento.observacoes, f'Cancelado: {motivo}')
    return _salvar(fornecimento, motivo)


def _anotar(texto, linha):
    return f'{texto}\n{linha}'.strip()


# ─── Distribuição dos pedidos dos colégios ───────────────────────────────────

def demanda_da_entrega(entrega):
    """
    Uma linha por produto pedido pelos colégios para a entrega: total pedido, já distribuído
    entre os cooperados (sem contar recusados e cancelados) e o que falta.
    """
    pedidos = (ItemPedido.objects.filter(pedido__data_entrega=entrega, pedido__status=Pedido.ATIVO)
               .values('produto', 'produto__nome', 'produto__unidade').annotate(total=Sum('quantidade')))
    distribuido = defaultdict(lambda: ZERO)
    fornecimentos = (Fornecimento.objects.filter(data_entrega=entrega, origem=Fornecimento.COLEGIOS)
                     .exclude(status__in=(Fornecimento.RECUSADO, Fornecimento.CANCELADO)))
    for f in fornecimentos:
        distribuido[f.produto_id] += f.quantidade_proposta if f.status == Fornecimento.AJUSTE else f.quantidade()
    linhas = []
    for p in pedidos.order_by('produto__nome'):
        feito = distribuido.get(p['produto'], ZERO)
        linhas.append({'produto_id': p['produto'], 'nome': p['produto__nome'], 'unidade': p['produto__unidade'],
                       'pedido': p['total'], 'distribuido': feito, 'falta': p['total'] - feito})
    return linhas


# ─── Extrato ─────────────────────────────────────────────────────────────────

def extrato(cooperado, inicio=None, fim=None):
    """
    Movimentos do cooperado em ordem de data: vendas conferidas (valor líquido) e lançamentos.
    Retorna (linhas, resumo). O saldo de cada linha é acumulado desde o começo, mesmo com filtro de datas.
    """
    vendas = cooperado.fornecimentos.filter(status=Fornecimento.CONFERIDO).select_related('produto', 'programa')
    movimentos = [{
        'data': f.data_entrega, 'tipo': 'venda', 'fornecimento': f,
        'descricao': f'{f.produto} — {f.quantidade_aceita:g} {f.produto.unidade} ({f.programa})',
        'bruto': f.valor_bruto(), 'taxa': f.valor_taxa(), 'valor': f.valor_liquido(),
    } for f in vendas]
    for l in cooperado.lancamentos.all():
        movimentos.append({'data': l.data, 'tipo': l.tipo, 'lancamento': l, 'descricao': l.descricao,
                           'bruto': None, 'taxa': None, 'valor': l.valor * l.sinal()})
    movimentos.sort(key=lambda m: (m['data'], m['tipo'] != 'venda'))

    saldo = ZERO
    for m in movimentos:
        saldo += m['valor']
        m['saldo'] = saldo
    no_periodo = [m for m in movimentos if (inicio is None or m['data'] >= inicio) and (fim is None or m['data'] <= fim)]
    resumo = {
        'bruto': sum((m['bruto'] for m in no_periodo if m['bruto'] is not None), ZERO),
        'taxa': sum((m['taxa'] for m in no_periodo if m['taxa'] is not None), ZERO),
        'liquido': sum((m['valor'] for m in no_periodo if m['tipo'] == 'venda'), ZERO),
        'pago': -sum((m['valor'] for m in no_periodo if m['tipo'] in (Lancamento.REPASSE, Lancamento.ADIANTAMENTO)), ZERO),
        'descontos': -sum((m['valor'] for m in no_periodo if m['tipo'] == Lancamento.DESCONTO), ZERO),
        'a_receber': saldo,
        'previsto': sum((f.valor_liquido() for f in cooperado.fornecimentos.filter(
            status__in=(Fornecimento.CONFIRMADO, Fornecimento.ENTREGUE))), ZERO),
    }
    return list(reversed(no_periodo)), resumo
