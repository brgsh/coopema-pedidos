"""Regras do fornecimento. As views só chamam estas funções."""

from collections import defaultdict
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Sum

from pedidos.models import ItemPedido, Pedido
from pedidos.servicos import MOTIVO_MAX, MOTIVO_MIN, validar_motivo

from .models import Compromisso, Fornecimento, ItemProgramado, Lancamento, PrecoProduto, RegraLimite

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


def atribuir(*, cooperado, produto, programa, data_entrega, quantidade, usuario, origem=Fornecimento.PEDIDOS,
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


@transaction.atomic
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
    conferir_limite(fornecimento)
    return _salvar(fornecimento, motivo)


@transaction.atomic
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
    conferir_limite(fornecimento)
    return _salvar(fornecimento, texto)


def cancelar(fornecimento, motivo):
    _exigir(fornecimento, *Fornecimento.EM_ANDAMENTO)
    motivo = validar_motivo(motivo)
    fornecimento.status = Fornecimento.CANCELADO
    fornecimento.observacoes = _anotar(fornecimento.observacoes, f'Cancelado: {motivo}')
    return _salvar(fornecimento, motivo)


def _anotar(texto, linha):
    return f'{texto}\n{linha}'.strip()


# ─── Demanda: pedidos dos colégios e cronogramas dos empenhos ───────────────

def _distribuido(f):
    """Quanto um fornecimento já cobre da demanda (no ajuste, o que o cooperado propôs)."""
    return f.quantidade_proposta if f.status == Fornecimento.AJUSTE else f.quantidade()


def demanda_da_entrega(entrega, programa):
    """
    Uma linha por produto pedido no programa para a entrega: pedidos dos colégios (clientes do programa)
    mais os cronogramas dos empenhos (SMED, GHC, CONAB), o já distribuído entre os cooperados
    (sem recusados e cancelados) e o que falta.
    """
    pedido = defaultdict(lambda: ZERO)
    produtos = {}
    colegios = (ItemPedido.objects.filter(pedido__data_entrega=entrega, pedido__status=Pedido.ATIVO,
                                          pedido__cliente__programa=programa).select_related('produto'))
    programados = (ItemProgramado.objects.filter(data_entrega=entrega, empenho__comprador__programa=programa,
                                                 quantidade__gt=0).select_related('produto'))
    for item in list(colegios) + list(programados):
        pedido[item.produto_id] += item.quantidade
        produtos[item.produto_id] = item.produto

    distribuido = defaultdict(lambda: ZERO)
    fornecimentos = (Fornecimento.objects.filter(data_entrega=entrega, programa=programa, origem=Fornecimento.PEDIDOS)
                     .exclude(status__in=(Fornecimento.RECUSADO, Fornecimento.CANCELADO)).select_related('produto'))
    for f in fornecimentos:
        distribuido[f.produto_id] += _distribuido(f)
        produtos.setdefault(f.produto_id, f.produto)  # distribuído de um produto que saiu do pedido

    return [{'produto_id': pk, 'produto': produtos[pk], 'nome': produtos[pk].nome, 'unidade': produtos[pk].unidade,
             'pedido': pedido[pk], 'distribuido': distribuido[pk], 'falta': pedido[pk] - distribuido[pk]}
            for pk in sorted(produtos, key=lambda pk: produtos[pk].nome)]


# ─── Rateio entre os produtores comprometidos ───────────────────────────────

def _recebido_no_ano(cooperado, produto, programa, ano):
    fornecimentos = (cooperado.fornecimentos.filter(produto=produto, programa=programa, data_entrega__year=ano)
                     .exclude(status__in=(Fornecimento.RECUSADO, Fornecimento.CANCELADO)))
    return sum((f.quantidade() for f in fornecimentos), ZERO)


def _partes_iguais(quantidade, n):
    """Divide em `n` partes inteiras o mais iguais possível; a fração (ex.: 0,5 kg) vai na primeira."""
    inteiro = int(quantidade)
    base, resto = divmod(inteiro, n)
    partes = [Decimal(base + (1 if i < resto else 0)) for i in range(n)]
    partes[0] += quantidade - inteiro
    return partes


def _distribuir(quantidade, candidatos):
    """
    {cooperado_id: parte} e avisos. Com previsão de colheita no caderno: partes iguais, mas ninguém passa do que tem
    previsto; o que um não comporta vai para os outros (de novo em partes iguais). O que passa da previsão de todos
    vai para quem não registra esse produto no caderno; sem ninguém assim, fica sem produtor, com aviso. Se nenhum
    comprometido tem o produto no caderno, é a regra de antes: partes iguais entre todos.
    A ordem dos candidatos (quem recebeu menos no ano primeiro) decide quem fica com a sobra da divisão.
    """
    partes = {c['cooperado'].pk: ZERO for c in candidatos}
    com_caderno = [c for c in candidatos if c['previsto'] is not None]
    sem_caderno = [c for c in candidatos if c['previsto'] is None]
    if not com_caderno:
        for c, parte in zip(candidatos, _partes_iguais(quantidade, len(candidatos))):
            partes[c['cooperado'].pk] = parte
        return partes, []
    avisos, restante = [], quantidade
    ativos = [c for c in com_caderno if c['previsto'] > 0]
    while restante > 0 and ativos:
        usado, seguem = ZERO, []
        for c, parte in zip(ativos, _partes_iguais(restante, len(ativos))):
            pk = c['cooperado'].pk
            dar = min(parte, c['previsto'] - partes[pk])
            partes[pk] += dar
            usado += dar
            if partes[pk] < c['previsto']:
                seguem.append(c)
        if usado <= 0:
            break
        restante -= usado
        ativos = seguem
    if restante > 0 and sem_caderno:
        for c, parte in zip(sem_caderno, _partes_iguais(restante, len(sem_caderno))):
            partes[c['cooperado'].pk] += parte
        avisos.append(f'{restante.normalize():f} acima da previsão de colheita: dividido entre quem não registra o produto no '
                      'caderno.')
    elif restante > 0:
        avisos.append(f'{restante.normalize():f} acima da previsão de colheita dos comprometidos: fica sem produtor '
                      '(distribua à mão, confirmando com quem tiver).')
    sem_colheita = [str(c['cooperado']) for c in com_caderno if c['previsto'] <= 0]
    if sem_colheita:
        avisos.append('Sem colheita prevista para esta entrega no caderno: ' + ', '.join(sem_colheita) + '.')
    return partes, avisos


def propor_rateio(entrega, programa, produto, quantidade):
    """
    Divide `quantidade` entre os cooperados ativos que se comprometeram com o produto no programa: partes iguais,
    limitadas pela previsão de colheita de cada um no caderno de campo (ver _distribuir). A sobra da divisão vai
    para quem recebeu menos deste produto no ano. Quem não tem preço de tabela ou estouraria um limite que bloqueia
    fica de fora. Retorna (linhas [{cooperado, quantidade, previsto, avisos}], avisos gerais).
    """
    from caderno.servicos import previsto_por_cooperado
    avisos = []
    candidatos = []
    compromissos = (Compromisso.objects.filter(programa=programa, produto=produto, cooperado__situacao='ativo')
                    .select_related('cooperado'))
    for c in compromissos:
        try:
            preco = preco_para(c.cooperado, produto, entrega)
        except ValidationError:
            avisos.append(f'{c.cooperado} ficou de fora: sem preço de {produto} na tabela.')
            continue
        candidatos.append({'cooperado': c.cooperado, 'preco': preco, 'unidade': c.cooperado.unidade_principal(),
                           'recebido': _recebido_no_ano(c.cooperado, produto, programa, entrega.year)})
    if not candidatos:
        return [], avisos + [f'Nenhum cooperado ativo se comprometeu a entregar {produto} no {programa}.']
    candidatos.sort(key=lambda c: (c['recebido'], c['cooperado'].nome))
    previstos = previsto_por_cooperado(produto, entrega, [c['cooperado'] for c in candidatos])
    for c in candidatos:
        c['previsto'] = previstos.get(c['cooperado'].pk)

    while candidatos:
        linhas = []
        bloqueado = None
        partes, avisos_divisao = _distribuir(quantidade, candidatos)
        for candidato in candidatos:
            parte = partes[candidato['cooperado'].pk]
            linha = {'cooperado': candidato['cooperado'], 'quantidade': parte, 'avisos': [],
                     'recebido': candidato['recebido'], 'previsto': candidato['previsto']}
            if parte > 0:
                simulado = Fornecimento(cooperado=candidato['cooperado'], unidade=candidato['unidade'], produto=produto,
                                        programa=programa, data_entrega=entrega, quantidade_solicitada=parte,
                                        preco=candidato['preco'].preco, taxa=candidato['preco'].tabela.taxa)
                try:
                    linha['avisos'] = conferir_limite(simulado)
                except ValidationError as erro:
                    bloqueado = candidato
                    avisos.append(f'{candidato["cooperado"]} ficou de fora: {erro.messages[0]}')
                    break
            linhas.append(linha)
        if bloqueado is None:
            return linhas, avisos + avisos_divisao
        candidatos.remove(bloqueado)
    return [], avisos + ['Todos os comprometidos passariam do limite.']


def proposta_da_entrega(entrega, programa):
    """Rateio proposto para tudo o que falta distribuir na entrega do programa."""
    proposta = []
    for linha in demanda_da_entrega(entrega, programa):
        if linha['falta'] <= 0:
            continue
        rateio, avisos = propor_rateio(entrega, programa, linha['produto'], linha['falta'])
        proposta.append({**linha, 'rateio': rateio, 'avisos': avisos})
    return proposta


def aplicar_rateio(entrega, programa, quantidades, usuario):
    """
    Cria os pedidos aos cooperados: `quantidades` é {(produto, cooperado): Decimal}. Tudo ou nada.
    Retorna (criados, avisos).
    """
    criados, avisos, erros = [], [], []
    with transaction.atomic():
        faltas={r['produto_id']:r['falta'] for r in demanda_da_entrega(entrega,programa)}
        somas=defaultdict(lambda:ZERO)
        for (produto,cooperado),q in quantidades.items():
            if q>0:somas[produto.pk]+=q
        for produto,q in somas.items():
            if q>max(ZERO,faltas.get(produto,ZERO)):
                raise ValidationError('O rateio ultrapassa a demanda atual. Reabra a prévia; nada foi aplicado.')
        for (produto, cooperado), quantidade in quantidades.items():
            if quantidade <= 0:
                continue
            try:
                fornecimento, aviso = atribuir(cooperado=cooperado, produto=produto, programa=programa,
                                               data_entrega=entrega, quantidade=quantidade, usuario=usuario)
            except ValidationError as erro:
                erros.extend(f'{cooperado}, {produto}: {texto}' for texto in erro.messages)
                continue
            criados.append(fornecimento)
            avisos.extend(aviso)
        if erros:
            transaction.set_rollback(True)
            raise ValidationError(erros)
    return criados, avisos


# ─── Compromissos e cronogramas ─────────────────────────────────────────────

def salvar_compromissos(cooperado, marcados):
    """`marcados` é um conjunto de (programa_id, produto_id). Retorna (incluídos, retirados)."""
    atuais = {(c.programa_id, c.produto_id): c for c in cooperado.compromissos.all()}
    with transaction.atomic():
        retirados = [c for chave, c in atuais.items() if chave not in marcados]
        for c in retirados:  # um a um, para ficar na auditoria
            c.delete()
        novos = [Compromisso.objects.create(cooperado=cooperado, programa_id=programa, produto_id=produto)
                 for programa, produto in marcados - atuais.keys()]
    return len(novos), len(retirados)


def salvar_cronograma(empenho, quantidades, motivo=''):
    """
    Grava o cronograma: `quantidades` é {(data, produto_id): Decimal}. Zero cancela o item.
    Mudar ou cancelar o que já estava programado exige motivo (ajustes da quarta-feira).
    Retorna (incluídos, ajustados).
    """
    atuais = {(i.data_entrega, i.produto_id): i for i in empenho.itens.all()}
    incluir, ajustar = [], []
    for (dia, produto), quantidade in quantidades.items():
        if not empenho.inicio <= dia <= empenho.fim:
            raise ValidationError(f'{dia:%d/%m/%Y} está fora do período do empenho.')
        item = atuais.get((dia, produto))
        if item is None:
            if quantidade > 0:
                incluir.append(ItemProgramado(empenho=empenho, data_entrega=dia, produto_id=produto, quantidade=quantidade))
        elif item.quantidade != quantidade:
            item.quantidade = quantidade
            ajustar.append(item)
    if ajustar:
        motivo = validar_motivo(motivo)
    with transaction.atomic():
        for item in incluir:
            item._change_reason = 'Cronograma do empenho'
            item.save()
        for item in ajustar:
            item._change_reason = motivo[:100] if item.quantidade else f'Cancelado: {motivo}'[:100]
            item.save()
    return len(incluir), len(ajustar)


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
