"""Operações que mudam pedidos. As views só chamam estas funções."""

import secrets
import unicodedata
from decimal import Decimal, InvalidOperation

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import prazo
from .models import Cliente, ClienteProduto, Contrato, ItemPedido, Pedido

MOTIVO_MIN, MOTIVO_MAX = 15, 250

PALAVRAS_SENHA = [
    'Alface', 'Tomate', 'Cenoura', 'Milho', 'Feijao', 'Abobora', 'Couve', 'Batata',
    'Pepino', 'Laranja', 'Banana', 'Morango', 'Rucula', 'Repolho', 'Mandioca', 'Beterraba',
]


def gerar_senha():
    """Senha fácil de ditar por telefone: palavra + 4 dígitos (ex.: Tomate4821)."""
    return secrets.choice(PALAVRAS_SENHA) + f'{secrets.randbelow(9000) + 1000}'


PALAVRAS_LIGACAO = {'de', 'da', 'do', 'das', 'dos', 'e'}


def sem_acento(texto):
    return ''.join(c for c in unicodedata.normalize('NFKD', texto) if not unicodedata.combining(c))


def usuario_livre(base):
    """`base`, ou `base2`, `base3`... o primeiro que ainda não existe."""
    usuario, n = base, 2
    while User.objects.filter(username__iexact=usuario).exists():
        usuario, n = f'{base}{n}', n + 1
    return usuario


def ler_quantidade(texto):
    """Converte o que foi digitado ("2,5", "3") em Decimal. Vazio vira zero."""
    texto = (texto or '').strip().replace(',', '.')
    if not texto:
        return Decimal('0')
    try:
        valor = Decimal(texto)
    except InvalidOperation:
        raise ValidationError(f'"{texto}" não é uma quantidade válida.')
    if not valor.is_finite() or valor < 0:
        raise ValidationError(f'"{texto}" não é uma quantidade válida.')
    return valor.quantize(Decimal('0.01'))


def pedido_da_semana(cliente, entrega=None):
    entrega = entrega or prazo.entrega_atual()
    return Pedido.objects.filter(cliente=cliente, data_entrega=entrega, status=Pedido.ATIVO).first()


def cotas_da_entrega(cliente, entrega):
    """(contrato, cotas) do cliente para uma data de entrega. Sem contrato vigente: (None, vazio)."""
    contrato = Contrato.do_cliente(cliente, entrega)
    if contrato is None:
        return None, ClienteProduto.objects.none()
    cotas = (ClienteProduto.objects.filter(contrato=contrato, cliente=cliente, produto__ativo=True)
             .select_related('produto', 'contrato'))
    return contrato, cotas


def cliente_pode_mexer(pedido):
    """O cliente só altera/cancela o pedido da entrega atual, e só dentro do prazo."""
    return pedido.ativo and prazo.pedidos_abertos() and pedido.data_entrega == prazo.entrega_atual()


def salvar_pedido(cliente, quantidades, *, ignorar_prazo=False):
    """
    Cria o pedido da entrega atual, ou substitui os itens se ele já existir.

    `quantidades` é {produto_id: Decimal}. Produto com zero sai do pedido.
    Retorna (pedido, criado).
    """
    with transaction.atomic():
        # Trava o cliente: dois envios ao mesmo tempo não furam o saldo.
        cliente = Cliente.objects.select_for_update().get(pk=cliente.pk)

        if not ignorar_prazo and not prazo.pedidos_abertos():
            raise ValidationError('O prazo para pedidos desta semana está encerrado.')
        if not ignorar_prazo:
            from entregas.servicos import exigir_ciencia
            exigir_ciencia(cliente)

        entrega = prazo.entrega_atual()
        pedido = pedido_da_semana(cliente, entrega)
        contrato, cotas = cotas_da_entrega(cliente, entrega)
        if contrato is None:
            raise ValidationError(
                f'Não há contrato vigente para a entrega de {entrega:%d/%m/%Y}. Fale com a COOPEMA.'
            )
        contratos = {cp.produto_id: cp for cp in cotas}

        erros = []
        itens = []
        for produto_id, quantidade in quantidades.items():
            if quantidade <= 0:
                continue
            cp = contratos.get(produto_id)
            if cp is None:
                erros.append('Produto não disponível para este cliente.')
                continue
            saldo = cp.saldo(ignorar_pedido=pedido)
            if quantidade > saldo:
                erros.append(f'"{cp.produto.nome}": pedido de {quantidade:g} supera o saldo de {saldo:g}.')
                continue
            itens.append((cp, quantidade))

        if erros:
            raise ValidationError(erros)
        if not itens:
            if pedido:
                raise ValidationError('Informe ao menos um item. Para desistir do pedido, use "Cancelar".')
            raise ValidationError('Informe a quantidade de ao menos um produto.')

        criado = pedido is None
        if criado:
            pedido = Pedido.objects.create(cliente=cliente, data_entrega=entrega)
        else:
            # Apagar item a item (e não em lote) deixa a remoção na auditoria.
            for item in pedido.itens.all():
                item.delete()

        for cp, quantidade in itens:
            ItemPedido.objects.create(pedido=pedido, produto=cp.produto, quantidade=quantidade, preco=cp.preco)

        if not criado:
            pedido.save()  # registra na auditoria que o pedido foi alterado
        return pedido, criado


def validar_motivo(motivo):
    motivo = (motivo or '').strip()
    if len(motivo) < MOTIVO_MIN:
        raise ValidationError(f'O motivo deve ter ao menos {MOTIVO_MIN} caracteres.')
    if len(motivo) > MOTIVO_MAX:
        raise ValidationError(f'O motivo deve ter no máximo {MOTIVO_MAX} caracteres.')
    return motivo


def cancelar_pedido(pedido, motivo, usuario):
    motivo = validar_motivo(motivo)
    with transaction.atomic():
        pedido = Pedido.objects.select_for_update().get(pk=pedido.pk)
        if not pedido.ativo:
            raise ValidationError('Este pedido já está cancelado.')
        pedido.status = Pedido.CANCELADO
        pedido.motivo_cancelamento = motivo
        pedido.cancelado_em = timezone.now()
        pedido.cancelado_por = usuario
        pedido.save()
    return pedido


def atualizar_cotas(contrato, linhas):
    """
    Grava as cotas de um contrato (de um colégio).

    `linhas` é uma lista de dicts {produto, ativo, quantidade, preco} (texto cru do formulário
    ou da planilha). Valida tudo antes de gravar: ou salva tudo, ou nada.
    Retorna (criadas, alteradas, removidas).
    """
    erros = []
    criar, alterar, remover = [], [], []
    existentes = {cp.produto_id: cp for cp in ClienteProduto.objects.filter(contrato=contrato)
                  .select_related('contrato')}

    for linha in linhas:
        produto = linha['produto']
        cp = existentes.get(produto.pk)
        if not linha['ativo']:
            if cp is None:
                continue
            if cp.consumido() > 0:
                erros.append(
                    f'"{produto.nome}" já tem pedidos neste contrato e não pode ser retirado. '
                    'Cancele os pedidos ou ajuste a quantidade contratada.'
                )
            else:
                remover.append(cp)
            continue
        try:
            quantidade = ler_quantidade(linha['quantidade'])
            preco_texto = str(linha['preco']).strip()
            preco = ler_quantidade(preco_texto) if preco_texto else (cp.preco if cp else produto.preco_padrao)
        except ValidationError:
            erros.append(f'"{produto.nome}": valores inválidos.')
            continue
        if quantidade <= 0:
            erros.append(f'"{produto.nome}": a quantidade contratada deve ser maior que zero.')
            continue
        if cp is not None and quantidade < cp.consumido():
            erros.append(
                f'"{produto.nome}": a quantidade contratada ({quantidade:g}) é menor que o já pedido '
                f'({cp.consumido():g}).'
            )
            continue
        if cp is None:
            criar.append(ClienteProduto(contrato=contrato, cliente_id=contrato.cliente_id, produto=produto,
                                        quantidade_total=quantidade, preco=preco))
        elif cp.quantidade_total != quantidade or cp.preco != preco:
            cp.quantidade_total, cp.preco = quantidade, preco
            alterar.append(cp)

    if erros:
        raise ValidationError(erros)

    with transaction.atomic():
        for cp in remover:
            cp.delete()
        for cp in criar + alterar:
            cp.save()
    return len(criar), len(alterar), len(remover)


def aplicar_precos(contratos, precos):
    """Define o preço de cada produto ({produto_id: Decimal}) em todos os contratos indicados."""
    alteradas = 0
    with transaction.atomic():
        for cp in ClienteProduto.objects.filter(contrato__in=contratos, produto_id__in=precos.keys()):
            if cp.preco != precos[cp.produto_id]:
                cp.preco = precos[cp.produto_id]
                cp.save()  # um a um, para ficar na auditoria
                alteradas += 1
    return alteradas


def _conflito(cliente, inicio, fim):
    return Contrato.objects.filter(cliente=cliente, inicio__lte=fim, fim__gte=inicio).first()


def criar_contratos(chamada, clientes):
    """Cria, com as datas da chamada, um contrato para cada colégio que ainda não tem um nela."""
    erros, criados = [], []
    with transaction.atomic():
        ja_tem = set(chamada.contratos.values_list('cliente_id', flat=True))
        for cliente in clientes:
            if cliente.pk in ja_tem:
                continue
            conflito = _conflito(cliente, chamada.inicio, chamada.fim)
            if conflito:
                erros.append(f'{cliente}: já tem o {conflito} ({conflito.inicio:%d/%m/%Y} a {conflito.fim:%d/%m/%Y}).')
                continue
            criados.append(Contrato.objects.create(cliente=cliente, chamada=chamada,
                                                   inicio=chamada.inicio, fim=chamada.fim))
        if erros:
            transaction.set_rollback(True)
            raise ValidationError(erros)
    return criados


def renovar_chamada(origem, nova):
    """Novo contrato na chamada `nova` para cada colégio de `origem`, com as mesmas cotas."""
    with transaction.atomic():
        anteriores = list(origem.contratos.select_related('cliente').prefetch_related('cotas'))
        novos = {c.cliente_id: c for c in criar_contratos(nova, [c.cliente for c in anteriores])}
        for anterior in anteriores:
            novo = novos.get(anterior.cliente_id)
            if novo is None:
                continue
            for cp in anterior.cotas.all():
                ClienteProduto.objects.create(contrato=novo, cliente_id=novo.cliente_id, produto_id=cp.produto_id,
                                              quantidade_total=cp.quantidade_total, preco=cp.preco)
    return len(novos)
