"""Gerar a nota a partir do que já está no sistema: pedido de um colégio (saída) ou entregas de um cooperado (entrada)."""

from django.core.exceptions import ValidationError
from django.db import transaction

from fornecimentos.models import Fornecimento

from .models import ENTRADA, SAIDA, Configuracao, ItemNota, Nota

ATIVAS = (Nota.RASCUNHO, Nota.PRONTA, Nota.AUTORIZADA, Nota.REJEITADA)


def _participante(dono, rotulo):
    participante = getattr(dono, 'fiscal', None)
    if participante is None:
        raise ValidationError(f'Cadastre o endereço fiscal de {dono} ({rotulo}) em Notas fiscais → Destinatários.')
    return participante


@transaction.atomic
def nota_do_pedido(pedido, regra, usuario):
    if regra.tipo != SAIDA:
        raise ValidationError('Escolha uma regra de saída (venda).')
    if pedido.status == 'cancelado':
        raise ValidationError('O pedido está cancelado.')
    if pedido.notas_emitidas.filter(status__in=ATIVAS).exists():
        raise ValidationError('Este pedido já tem nota emitida ou em preparação.')
    itens = list(pedido.itens.select_related('produto'))
    if not itens:
        raise ValidationError('O pedido não tem itens.')
    nota = Nota.objects.create(
        tipo=SAIDA, regra=regra, participante=_participante(pedido.cliente, 'comprador'), pedido=pedido,
        ambiente=Configuracao.atual().ambiente, criado_por=usuario,
        informacoes=f'Pedido {pedido.pk}' + (f', AF {pedido.af_numero}' if pedido.af_numero else '') +
                    f', entrega em {pedido.data_entrega:%d/%m/%Y}.')
    for item in itens:
        ItemNota.objects.create(nota=nota, produto=item.produto, quantidade=item.quantidade, valor_unitario=item.preco)
    return nota


@transaction.atomic
def nota_de_entrada(cooperado, fornecimentos, regra, usuario):
    """Uma nota com as entregas conferidas do cooperado; referencia as notas de produtor que ele anexou."""
    if regra.tipo != ENTRADA:
        raise ValidationError('Escolha uma regra de entrada.')
    fornecimentos = list(fornecimentos)
    if not fornecimentos:
        raise ValidationError('Escolha ao menos uma entrega.')
    for f in fornecimentos:
        if f.cooperado_id != cooperado.pk:
            raise ValidationError('Todas as entregas precisam ser do mesmo cooperado.')
        if f.status != Fornecimento.CONFERIDO:
            raise ValidationError(f'A entrega de {f.produto} em {f.data_entrega:%d/%m/%Y} ainda não foi conferida.')
        if f.itens_de_nota.filter(nota__status__in=ATIVAS).exists():
            raise ValidationError(f'A entrega de {f.produto} em {f.data_entrega:%d/%m/%Y} já está em outra nota.')
    chaves = sorted({n.chave for f in fornecimentos for n in f.notas.all() if len(n.chave or '') == 44})
    nota = Nota.objects.create(tipo=ENTRADA, regra=regra, participante=_participante(cooperado, 'cooperado'),
                               ambiente=Configuracao.atual().ambiente, criado_por=usuario, referencias='\n'.join(chaves))
    for f in sorted(fornecimentos, key=lambda f: (f.data_entrega, f.pk)):
        ItemNota.objects.create(nota=nota, produto=f.produto, quantidade=f.quantidade_aceita, valor_unitario=f.preco,
                                fornecimento=f)
    return nota


def entregas_sem_nota(cooperado):
    return (Fornecimento.objects.filter(cooperado=cooperado, status=Fornecimento.CONFERIDO)
            .exclude(itens_de_nota__nota__status__in=ATIVAS).select_related('produto', 'programa')
            .order_by('data_entrega'))
