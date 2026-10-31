"""Lançamento da nota fiscal no financeiro: autorizada vira conta a receber (ou a pagar); cancelada, o lançamento cai."""

import logging

from django.core.exceptions import ValidationError

from . import nfe

logger = logging.getLogger(__name__)


def lancar(nota, usuario=None):
    """Cria o lançamento em aberto da nota autorizada, na categoria da operação. Devolve o motivo se não lançou."""
    from financeiro import servicos as financeiro
    from financeiro.models import Movimento
    regra = nota.regra
    if nota.importada or nota.movimento_id or regra.categoria_financeira_id is None:
        return ''
    usuario = usuario or nota.criado_por
    if usuario is None:
        return 'sem usuário para o lançamento'
    categoria = regra.categoria_financeira
    emissao = nfe.dia_da_emissao(nota)       # o dia de Brasília, como no XML (e não o dia em UTC)
    movimento = Movimento(
        tipo=Movimento.RECEITA if categoria.tipo == 'receita' else Movimento.DESPESA, categoria=categoria,
        descricao=f'NF-e {nota.numero} — {regra.nome}'[:250], valor=nota.valor_total, data=emissao, emissao=emissao,
        vencimento=nfe.vencimento_da_fatura(nota) or emissao,
        contraparte=nota.participante.nome[:200], documento=f'NF-e {nota.numero}', origem='nfe', origem_id=nota.pk,
        criado_por=usuario)
    try:
        financeiro.lancar(movimento, usuario)
    except ValidationError as erro:  # a nota está autorizada de qualquer jeito; o financeiro se acerta à mão
        logger.warning('NF-e %s não lançada no financeiro: %s', nota.numero, erro.messages)
        return ' '.join(erro.messages)
    nota.movimento = movimento
    nota.save(update_fields=['movimento'])
    return ''


def cancelar(nota, usuario):
    from financeiro import servicos as financeiro
    movimento = nota.movimento
    if movimento is None or movimento.cancelado:
        return
    if movimento.pago():  # já recebido: devolver o dinheiro é decisão da gestão, fica para acertar à mão
        logger.warning('NF-e %s cancelada com o lançamento já pago (%s).', nota.numero, movimento.pk)
        return
    try:
        financeiro.cancelar(movimento, usuario, f'NF-e {nota.numero} cancelada', por_origem='nfe')
    except ValidationError as erro:
        logger.warning('Lançamento da NF-e %s não cancelado: %s', nota.numero, erro.messages)
