"""Gerar a nota a partir do que já está no sistema: pedido de um colégio (saída) ou entregas de um cooperado (entrada)."""

from django.core.exceptions import ValidationError
from django.db import transaction

from fornecimentos.models import Fornecimento

from .models import ENTRADA, SAIDA, Configuracao, ItemNota, Nota, RegraFiscal

ATIVAS = (Nota.RASCUNHO, Nota.PRONTA, Nota.AUTORIZADA, Nota.REJEITADA)


def pendente():
    """A nota em rascunho, assinada sem transmitir ou rejeitada (só pode haver uma de cada vez)."""
    return Nota.objects.filter(status__in=Nota.PENDENTES).order_by('criado_em').first()


def exigir_nenhuma_pendente():
    nota = pendente()
    if nota:
        raise ValidationError(f'Termine ou exclua a nota pendente antes de começar outra: {nota} '
                              f'({nota.get_status_display().lower()}).')


def nova(*, regra, participante, usuario, **extra):
    exigir_nenhuma_pendente()
    return Nota.objects.create(tipo=regra.tipo, regra=regra, participante=participante,
                               ambiente=Configuracao.atual().ambiente, criado_por=usuario, **extra)


@transaction.atomic
def excluir(nota):
    """Apaga nota que nunca chegou à SEFAZ. Se era a última numerada, o número volta; senão, fica para inutilizar."""
    if not nota.excluivel():
        raise ValidationError('Esta nota já foi à SEFAZ e não pode ser excluída (consulte, cancele ou inutilize).')
    aviso = ''
    if nota.numero:
        cfg = Configuracao.objects.select_for_update().get(pk=1)
        if cfg.serie == nota.serie and cfg.proximo_numero == nota.numero + 1 and nota.ambiente == cfg.ambiente:
            cfg.proximo_numero = nota.numero
            cfg.save()
        else:
            aviso = f'O número {nota.numero} ficou sem nota: inutilize-o na SEFAZ (Cadastros → Inutilização).'
    nota.delete()
    return aviso


def regra_de_devolucao(original):
    """A operação de devolução do tipo contrário, de preferência a que cita a operação original."""
    candidatas = list(RegraFiscal.objects.filter(ativa=True, finalidade=4, tipo=1 - original.tipo))
    palavras = {p for p in original.regra.natureza.upper().replace('(', ' ').replace(')', ' ').split() if len(p) > 3}
    candidatas.sort(key=lambda r: -len(palavras & set(r.natureza.upper().replace('(', ' ').replace(')', ' ').split())))
    return candidatas[0] if candidatas else None


@transaction.atomic
def devolucao(original, usuario, regra=None):
    """Nota de devolução de uma nota autorizada: tipo contrário, mesmo destinatário, mesmos itens, referência à original."""
    if original.status != Nota.AUTORIZADA:
        raise ValidationError('Só se devolve nota autorizada (e não cancelada).')
    regra = regra or regra_de_devolucao(original)
    if regra is None:
        raise ValidationError('Não há operação de devolução cadastrada para este tipo de nota (Cadastros → Regras fiscais, '
                              'finalidade "Devolução de mercadoria").')
    nota = nova(regra=regra, participante=original.participante, usuario=usuario, referencias=original.chave,
                informacoes=f'Devolução da NF-e {original.numero} de {original.emissao:%d/%m/%Y}.')
    for item in original.itens.all():
        ItemNota.objects.create(nota=nota, produto=item.produto, codigo=item.codigo, ncm=item.ncm, unidade=item.unidade,
                                descricao=item.descricao, quantidade=item.quantidade, valor_unitario=item.valor_unitario)
    return nota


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
    nota = nova(
        regra=regra, participante=_participante(pedido.cliente, 'comprador'), pedido=pedido, usuario=usuario,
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
    nota = nova(regra=regra, participante=_participante(cooperado, 'cooperado'), usuario=usuario,
                referencias='\n'.join(chaves))
    for f in sorted(fornecimentos, key=lambda f: (f.data_entrega, f.pk)):
        ItemNota.objects.create(nota=nota, produto=f.produto, quantidade=f.quantidade_aceita, valor_unitario=f.preco,
                                fornecimento=f)
    return nota


def entregas_sem_nota(cooperado):
    return (Fornecimento.objects.filter(cooperado=cooperado, status=Fornecimento.CONFERIDO)
            .exclude(itens_de_nota__nota__status__in=ATIVAS).select_related('produto', 'programa')
            .order_by('data_entrega'))


def entregas_do_empenho(empenho, inicio, fim):
    """Entregas dos cooperados no programa do comprador, no período, recebidas e ainda sem nota de venda."""
    return (Fornecimento.objects.filter(programa=empenho.comprador.programa, data_entrega__range=(inicio, fim),
                                        status__in=(Fornecimento.ENTREGUE, Fornecimento.CONFERIDO))
            .exclude(notas_de_venda__status__in=ATIVAS).select_related('produto', 'cooperado', 'unidade')
            .order_by('data_entrega', 'produto__nome', 'cooperado__nome'))


@transaction.atomic
def nota_do_empenho(empenho, regra, usuario, entregas, *, entrega_em=None, programa=None, recibos=''):
    """Nota de venda do empenho: soma as entregas por produto e preço e guarda quais foram (para listar os produtores)."""
    if regra.tipo != SAIDA:
        raise ValidationError('Escolha uma operação de saída (venda).')
    entregas = list(entregas)
    if not entregas:
        raise ValidationError('Escolha ao menos uma entrega.')
    nota = nova(regra=regra, participante=_participante(empenho.comprador, 'comprador'), usuario=usuario,
                empenho=empenho, empenho_numero=empenho.numero, programa_entrega=programa, recibos=recibos,
                entrega_em=entrega_em or max(f.data_entrega for f in entregas))
    somas = {}
    for f in entregas:
        quantidade = f.quantidade_aceita if f.quantidade_aceita is not None else (f.quantidade_entregue or 0)
        chave = (f.produto_id, f.preco)
        somas.setdefault(chave, [f.produto, 0])[1] += quantidade
    for (_, preco), (produto, quantidade) in sorted(somas.items(), key=lambda kv: kv[1][0].nome):
        if quantidade:
            ItemNota.objects.create(nota=nota, produto=produto, quantidade=quantidade, valor_unitario=preco)
    nota.fornecimentos.set(entregas)
    return nota
