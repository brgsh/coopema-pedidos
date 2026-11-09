"""
Capital social (Estatuto, cap. IV, art. 16 e 13): quotas-partes de R$ 150, uma subscrita na admissão, R$ 15 no ato e o resto
em 9 parcelas consecutivas; transferência entre associados limitada a 1/3 do total de quotas; restituição ao desligado só
depois que a assembleia aprovar o balanço do exercício em que ele saiu. Tudo vai para o Livro de Matrícula.

O capital entra e sai do caixa pelas categorias patrimoniais do financeiro, sem virar receita nem despesa.
"""

from calendar import monthrange
from functools import wraps
from inspect import signature
from datetime import date
from decimal import Decimal as D

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from assembleias import servicos as assembleias
from assembleias.models import Encontro

from .models import Cooperado, LancamentoCapital as L, ParcelaCapital

VALOR_DA_QUOTA = D('150.00')
ENTRADA = D('15.00')
PARCELAS_APOS_A_ENTRADA = 9
CAPITAL_MINIMO = D('3000.00')  # art. 16, caput (a redação do estatuto é ambígua: confirmar com a assessoria)
LIMITE_POR_SOCIO = D(1) / D(3)  # art. 16, § 3º
ZERO = D('0.00')
ORIGEM_CHAMADA = 'Aumento de capital (chamada extraordinária)'


def _serializar(*nomes):
    def decorar(fn):
        sig=signature(fn)
        @wraps(fn)
        def executar(*args,**kwargs):
            with transaction.atomic():
                bound=sig.bind(*args,**kwargs)
                for nome in nomes:
                    obj=bound.arguments.get(nome)
                    if obj is not None:
                        type(obj).objects.select_for_update().get(pk=obj.pk)
                        obj.refresh_from_db()
                return fn(*args,**kwargs)
        return executar
    return decorar

def _dinheiro(valor):
    valor=D(valor)
    if not valor.is_finite() or valor!=valor.quantize(D('0.01')):
        raise ValidationError('Informe um valor finito com no máximo duas casas decimais.')
    return valor

def _gravar(objeto, motivo):
    objeto._change_reason = motivo[:100]
    objeto.save()
    return objeto


def _mais_meses(data, n):
    mes = data.month - 1 + n
    ano, mes = data.year + mes // 12, mes % 12 + 1
    return date(ano, mes, min(data.day, monthrange(ano, mes)[1]))


def _soma(cooperado, campo, *tipos):
    return cooperado.capital.filter(tipo__in=tipos).aggregate(t=Sum(campo))['t'] or (0 if campo == 'quotas' else ZERO)


# ─── Saldos ──────────────────────────────────────────────────────────────────

def quotas_do_associado(cooperado):
    return _soma(cooperado, 'quotas', L.SUBSCRICAO, L.ENTRADA) - _soma(cooperado, 'quotas', L.SAIDA)


def integralizado(cooperado):
    """O que o associado pagou e ainda não lhe foi devolvido."""
    return (_soma(cooperado, 'valor', L.INTEGRALIZACAO, L.ENTRADA) - _soma(cooperado, 'valor', L.SAIDA, L.RESTITUICAO))


def a_integralizar(cooperado):
    return max(ZERO, quotas_do_associado(cooperado) * VALOR_DA_QUOTA - integralizado(cooperado))


def total_de_quotas():
    """Quotas subscritas por quem ainda é associado (as dos desligados esperam a restituição)."""
    return sum(quotas_do_associado(c) for c in Cooperado.objects.exclude(situacao=Cooperado.DESLIGADO))


def capital_realizado():
    """Capital integralizado e ainda não restituído, de todos."""
    return sum((integralizado(c) for c in Cooperado.objects.filter(capital__isnull=False).distinct()), ZERO)


# ─── Subscrição e parcelas ───────────────────────────────────────────────────

@_serializar('cooperado')
def subscrever(cooperado, usuario, *, data, quotas=1, parcelas=PARCELAS_APOS_A_ENTRADA, entrada=ENTRADA,
               encontro=None, descricao='Quota-parte'):
    """Subscreve quotas e gera a entrada e as parcelas seguintes (uma por mês, a partir do mês seguinte)."""
    entrada=_dinheiro(entrada)
    if quotas < 1:
        raise ValidationError('Subscreva ao menos uma quota.')
    total = quotas * VALOR_DA_QUOTA
    if parcelas < 1 or entrada < ZERO or entrada > total:
        raise ValidationError('Entrada ou número de parcelas inválido.')
    with transaction.atomic():
        lancamento = _gravar(L(cooperado=cooperado, tipo=L.SUBSCRICAO, data=data, quotas=quotas, valor=total,
                               encontro=encontro, criado_por=usuario), 'subscrição de quotas')
        resto = total - entrada
        if entrada:
            _gravar(ParcelaCapital(cooperado=cooperado, descricao=f'{descricao}: entrada', vencimento=data,
                                   valor=entrada), 'entrada')
        valores = [(resto / parcelas).quantize(D('0.01'))] * parcelas
        valores[-1] += resto - sum(valores)
        for n, valor in enumerate(valores, 1):
            _gravar(ParcelaCapital(cooperado=cooperado, descricao=f'{descricao}: parcela {n}/{parcelas}',
                                   vencimento=_mais_meses(data, n), valor=valor), f'parcela {n}')
    return lancamento


def _categoria(chave):
    from financeiro.models import Categoria
    return Categoria.objects.get(chave=chave)


def _movimento(usuario, *, tipo, chave, descricao, valor, data, conta, cooperado, origem_id):
    from financeiro.models import Movimento
    from financeiro import servicos as financeiro
    movimento = Movimento(tipo=tipo, descricao=descricao, categoria=_categoria(chave), valor=valor, data=data,
                          data_pagamento=data, conta=conta, contraparte=cooperado.nome, criado_por=usuario,
                          origem='capital', origem_id=origem_id)
    return financeiro.lancar_de_origem(movimento, usuario, descricao)


@_serializar('parcela')
def receber_parcela(parcela, usuario, *, data, conta):
    """Registra o pagamento de uma parcela no livro e no caixa (conta onde o dinheiro entrou)."""
    if parcela.devolucao:
        raise ValidationError('Parcela de restituição se paga em "Pagar restituição".')
    if parcela.pago_em:
        raise ValidationError('Esta parcela já foi paga.')
    if data > timezone.localdate():
        raise ValidationError('A data do pagamento não pode ser no futuro.')
    if conta is None:
        raise ValidationError('Escolha a conta onde o valor entrou.')
    with transaction.atomic():
        lancamento = L(cooperado=parcela.cooperado, tipo=L.INTEGRALIZACAO, data=data, valor=parcela.valor,
                       observacoes=parcela.descricao, criado_por=usuario)
        _gravar(lancamento, f'pagamento: {parcela.descricao}')
        lancamento.movimento = _movimento(
            usuario, tipo='receita', chave='capital_social', descricao=f'Capital — {parcela.cooperado}: {parcela.descricao}',
            valor=parcela.valor, data=data, conta=conta, cooperado=parcela.cooperado, origem_id=lancamento.pk)
        _gravar(lancamento, 'ligado ao caixa')
        parcela.pago_em, parcela.lancamento = data, lancamento
        _gravar(parcela, f'paga em {data:%d/%m/%Y}')
    return lancamento


# ─── Transferência entre associados ──────────────────────────────────────────

@_serializar('cedente','cessionario')
def transferir(cedente, cessionario, usuario, *, quotas, data, termo):
    """Termo assinado por cedente, cessionário e Presidente; nenhum sócio passa de 1/3 das quotas (art. 16, § 3º)."""
    if cedente == cessionario:
        raise ValidationError('Cedente e cessionário são a mesma pessoa.')
    for socio in (cedente, cessionario):
        if socio.situacao == Cooperado.DESLIGADO:
            raise ValidationError(f'{socio} não é mais associado: a quota não se transfere a quem saiu nem por ele.')
    if not termo.strip():
        raise ValidationError('Informe a folha ou o número do termo no Livro de Matrícula (assinado pelo cedente, '
                              'pelo cessionário e pelo Presidente).')
    if quotas < 1 or quotas > quotas_do_associado(cedente):
        raise ValidationError(f'{cedente} tem {quotas_do_associado(cedente)} quota(s).')
    valor = quotas * VALOR_DA_QUOTA
    if integralizado(cedente) < valor:
        raise ValidationError('Só se transferem quotas já integralizadas: o cedente pagou R$ '
                              f'{integralizado(cedente):.2f} e a transferência é de R$ {valor:.2f}.')
    associados = Cooperado.objects.exclude(situacao=Cooperado.DESLIGADO).count()
    total = total_de_quotas()
    if associados >= 3 and (quotas_do_associado(cessionario) + quotas) > total * LIMITE_POR_SOCIO:
        raise ValidationError(f'{cessionario} passaria de 1/3 do total de quotas ({total}): o limite do estatuto é '
                              f'{int(total / 3)} quota(s) por sócio.')
    with transaction.atomic():
        _gravar(L(cooperado=cedente, tipo=L.SAIDA, data=data, quotas=quotas, valor=valor, contraparte=cessionario,
                  termo=termo.strip(), criado_por=usuario), f'transferência de {quotas} quota(s)')
        _gravar(L(cooperado=cessionario, tipo=L.ENTRADA, data=data, quotas=quotas, valor=valor, contraparte=cedente,
                  termo=termo.strip(), criado_por=usuario), f'recebeu {quotas} quota(s)')


# ─── Restituição ao desligado ────────────────────────────────────────────────

def fim_do_exercicio(data):
    return date(data.year, 12, 31)


def restituicao_liberada(cooperado, encontro):
    """Só depois de a assembleia aprovar o balanço do exercício em que o associado foi desligado (art. 13, § 1º)."""
    if cooperado.situacao != Cooperado.DESLIGADO or cooperado.desligamento is None:
        raise ValidationError('Só se restitui capital de associado desligado.')
    if encontro is None or encontro.tipo != Encontro.AGO or encontro.status not in (Encontro.REALIZADA, Encontro.ASSINADA):
        raise ValidationError('Informe a assembleia geral ordinária que aprovou as contas do exercício do desligamento.')
    if assembleias.exercicio_da(encontro.data) < cooperado.desligamento.year:
        raise ValidationError(f'A assembleia de {encontro.data:%d/%m/%Y} examinou as contas de '
                              f'{assembleias.exercicio_da(encontro.data)}; {cooperado} saiu em {cooperado.desligamento:%d/%m/%Y} '
                              'e a restituição espera a assembleia das contas desse exercício (art. 13, § 1º).')


@_serializar('cooperado')
def restituir(cooperado, usuario, *, valor, data, encontro, conta, _parcela=None):
    valor=_dinheiro(valor)
    restituicao_liberada(cooperado, encontro)
    reservadas=cooperado.parcelas_capital.filter(devolucao=True,pago_em__isnull=True)
    if _parcela is not None:reservadas=reservadas.exclude(pk=_parcela.pk)
    reservado=reservadas.aggregate(t=Sum('valor'))['t'] or ZERO
    if reservado and valor > integralizado(cooperado)-reservado:
        raise ValidationError('Há saldo reservado em parcelas de restituição. Pague a parcela programada.')
    if valor <= ZERO or valor > integralizado(cooperado):
        raise ValidationError(f'O valor deve ficar entre R$ 0,01 e o capital a restituir (R$ {integralizado(cooperado):.2f}).')
    if conta is None:
        raise ValidationError('Escolha a conta de onde sai o pagamento.')
    if data < encontro.data:
        raise ValidationError('A restituição não pode ser anterior à assembleia que liberou.')
    with transaction.atomic():
        lancamento = L(cooperado=cooperado, tipo=L.RESTITUICAO, data=data, valor=valor, encontro=encontro,
                       criado_por=usuario)
        _gravar(lancamento, 'restituição de capital')
        lancamento.movimento = _movimento(
            usuario, tipo='despesa', chave='restituicao_capital', descricao=f'Restituição de capital — {cooperado}',
            valor=valor, data=data, conta=conta, cooperado=cooperado, origem_id=lancamento.pk)
        _gravar(lancamento, 'ligado ao caixa')
    return lancamento


@_serializar('cooperado')
def programar_restituicao(cooperado, usuario, *, encontro, parcelas, primeiro_vencimento):
    """
    Restituição em parcelas iguais e mensais, a partir do exercício financeiro seguinte ao do desligamento (art. 13, § 2º).
    Cada parcela é paga depois com `pagar_restituicao`.
    """
    restituicao_liberada(cooperado, encontro)
    if parcelas < 1 or parcelas > 120:
        raise ValidationError('O número de parcelas vai de 1 a 120.')
    if cooperado.parcelas_capital.filter(devolucao=True, pago_em__isnull=True).exists():
        raise ValidationError('Já há restituição parcelada em andamento para este associado.')
    total = integralizado(cooperado)
    if total <= ZERO:
        raise ValidationError('Não há capital a restituir.')
    inicio = date(cooperado.desligamento.year + 1, 1, 1)
    if primeiro_vencimento < inicio:
        raise ValidationError(f'A restituição parcelada começa no exercício seguinte ao do desligamento, a partir de '
                              f'{inicio:%d/%m/%Y} (art. 13, § 2º).')
    valores = [(total / parcelas).quantize(D('0.01'))] * parcelas
    valores[-1] += total - sum(valores)
    with transaction.atomic():
        for n, valor in enumerate(valores, 1):
            _gravar(ParcelaCapital(cooperado=cooperado, descricao=f'Restituição de capital: {n}/{parcelas}',
                                   vencimento=_mais_meses(primeiro_vencimento, n - 1), valor=valor, devolucao=True,
                                   encontro=encontro), f'restituição {n}/{parcelas}')
    return parcelas


@_serializar('parcela')
def pagar_restituicao(parcela, usuario, *, data, conta):
    if not parcela.devolucao:
        raise ValidationError('Esta não é parcela de restituição.')
    if parcela.pago_em:
        raise ValidationError('Esta parcela já foi paga.')
    lancamento = restituir(parcela.cooperado, usuario, valor=parcela.valor, data=data, encontro=parcela.encontro,
                           conta=conta,_parcela=parcela)
    parcela.pago_em, parcela.lancamento = data, lancamento
    return _gravar(parcela, f'paga em {data:%d/%m/%Y}')


# ─── Aumento de capital por chamada extraordinária ───────────────────────────

@_serializar('encontro')
def chamada_extraordinaria(encontro, usuario, *, quotas, parcelas, primeiro_vencimento):
    """Deliberada pela assembleia, vale para todos os associados ativos (art. 16, § 7º)."""
    if not encontro.assembleia() or encontro.status not in (Encontro.REALIZADA, Encontro.ASSINADA):
        raise ValidationError('A chamada extraordinária é deliberada em assembleia geral já realizada.')
    if quotas < 1 or parcelas < 1:
        raise ValidationError('Informe a quantidade de quotas e de parcelas.')
    if primeiro_vencimento < encontro.data:
        raise ValidationError('O primeiro vencimento não pode ser anterior à assembleia.')
    if L.objects.filter(encontro=encontro, tipo=L.SUBSCRICAO,observacoes=ORIGEM_CHAMADA).exists():
        raise ValidationError('Já há uma chamada de capital registrada para esta assembleia.')
    ativos = list(Cooperado.objects.exclude(situacao=Cooperado.DESLIGADO))
    with transaction.atomic():
        for socio in ativos:
            _gravar(L(cooperado=socio, tipo=L.SUBSCRICAO, data=encontro.data, quotas=quotas,
                      valor=quotas * VALOR_DA_QUOTA, encontro=encontro, criado_por=usuario,
                      observacoes=ORIGEM_CHAMADA), 'chamada extraordinária')
            total = quotas * VALOR_DA_QUOTA
            valores = [(total / parcelas).quantize(D('0.01'))] * parcelas
            valores[-1] += total - sum(valores)
            for n, valor in enumerate(valores, 1):
                _gravar(ParcelaCapital(cooperado=socio, descricao=f'Aumento de capital {encontro.data:%d/%m/%Y}: {n}/{parcelas}',
                                       vencimento=_mais_meses(primeiro_vencimento, n - 1), valor=valor), f'parcela {n}')
    return len(ativos)


# ─── Painel e livro ──────────────────────────────────────────────────────────

def linhas(hoje=None):
    """Uma linha por associado ativo e por desligado com capital a devolver: quotas, pago, a pagar e atraso."""
    hoje = hoje or timezone.localdate()
    resultado = []
    for c in Cooperado.objects.prefetch_related('capital', 'parcelas_capital'):
        quotas, pago = quotas_do_associado(c), integralizado(c)
        if c.situacao == Cooperado.DESLIGADO and pago <= ZERO:
            continue
        atrasadas = [p for p in c.parcelas_capital.all() if not p.devolucao and p.atrasada(hoje)]
        resultado.append({'cooperado': c, 'quotas': quotas, 'subscrito': quotas * VALOR_DA_QUOTA, 'integralizado': pago,
                          'a_integralizar': max(ZERO, quotas * VALOR_DA_QUOTA - pago),
                          'atrasadas': len(atrasadas), 'atrasado': sum((p.valor for p in atrasadas), ZERO)})
    return resultado


def resumo(hoje=None):
    todas = linhas(hoje)
    ativos = [l for l in todas if l['cooperado'].situacao != Cooperado.DESLIGADO]
    return {
        'linhas': todas, 'quotas': sum(l['quotas'] for l in ativos),
        'subscrito': sum((l['subscrito'] for l in ativos), ZERO),
        'integralizado': sum((l['integralizado'] for l in todas), ZERO),
        'a_integralizar': sum((l['a_integralizar'] for l in ativos), ZERO),
        'em_atraso': sum((l['atrasado'] for l in todas), ZERO), 'n_atrasados': sum(1 for l in todas if l['atrasadas']),
        'a_restituir': sum((l['integralizado'] for l in todas if l['cooperado'].situacao == Cooperado.DESLIGADO), ZERO),
        # só avisa depois que o livro de quotas começou a ser usado
        'abaixo_do_minimo': L.objects.exists() and sum((l['integralizado'] for l in ativos), ZERO) < CAPITAL_MINIMO,
        'limite_por_socio': int(sum(l['quotas'] for l in ativos) / 3),
    }
