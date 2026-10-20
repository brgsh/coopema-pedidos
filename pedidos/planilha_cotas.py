"""
Cotas em lote por planilha Excel: uma linha por cliente, uma coluna por produto.

Aba "Cotas" (editável):
    linha 1  título
    linha 2  código do produto (oculta — é por ela que o sistema reconhece a coluna)
    linha 3  nome do produto (unidade)
    linha 4  preço de cada produto para todos os clientes (em branco = mantém o atual)
    linha 5+ um cliente por linha; coluna B é o usuário (é por ela que o sistema reconhece o cliente)
Abas "Já pedido" e "Saldo": só para consulta.
"""

import io
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import servicos
from .models import Cliente, ClienteProduto, Produto

ABA = 'Cotas'
LINHA_CODIGO, LINHA_NOME, LINHA_PRECO, PRIMEIRA_LINHA = 2, 3, 4, 5
PRIMEIRA_COLUNA = 3
MARROM, CREME, VERDE_CLARO = 'FF5C3A1E', 'FFF3E9DF', 'FFE8F3E8'


def _produtos_e_clientes(contrato):
    cotas = ClienteProduto.objects.filter(contrato=contrato)
    produtos = list(Produto.objects.filter(Q(ativo=True) | Q(cotas__contrato=contrato)).distinct().order_by('nome'))
    clientes = list(
        Cliente.objects.filter(Q(user__is_active=True) | Q(cotas__contrato=contrato))
        .select_related('user').distinct().order_by('nome')
    )
    return produtos, clientes, {(cp.cliente_id, cp.produto_id): cp for cp in cotas.select_related('contrato')}


def _preco_unico(produto, cotas):
    precos = {cp.preco for (_, pid), cp in cotas.items() if pid == produto.pk}
    if not precos:
        return produto.preco_padrao, False
    if len(precos) == 1:
        return precos.pop(), False
    return None, True


def _aba(wb, titulo, contrato, produtos, clientes, valor, editavel):
    ws = wb.create_sheet(titulo)
    ws['A1'] = f'{contrato} — {contrato.inicio:%d/%m/%Y} a {contrato.fim:%d/%m/%Y}'
    ws['A1'].font = Font(bold=True, size=12, color=MARROM)
    ws.cell(LINHA_CODIGO, 1, 'código')
    ws.cell(LINHA_NOME, 1, 'Cliente')
    ws.cell(LINHA_NOME, 2, 'Usuário (não altere)')
    for col in (1, 2):
        ws.cell(LINHA_NOME, col).font = Font(bold=True, color='FFFFFFFF')
        ws.cell(LINHA_NOME, col).fill = PatternFill('solid', fgColor=MARROM)
    for i, produto in enumerate(produtos):
        col = PRIMEIRA_COLUNA + i
        ws.cell(LINHA_CODIGO, col, produto.pk)
        c = ws.cell(LINHA_NOME, col, f'{produto.nome} ({produto.unidade})')
        c.font = Font(bold=True, color='FFFFFFFF')
        c.fill = PatternFill('solid', fgColor=MARROM)
        c.alignment = Alignment(wrap_text=True, horizontal='center', vertical='center')
        ws.column_dimensions[get_column_letter(col)].width = 13
    ws.row_dimensions[LINHA_CODIGO].hidden = True
    ws.row_dimensions[LINHA_NOME].height = 45
    ws.column_dimensions['A'].width = 44
    ws.column_dimensions['B'].width = 30

    for n, cliente in enumerate(clientes):
        linha = PRIMEIRA_LINHA + n
        ws.cell(linha, 1, cliente.nome)
        ws.cell(linha, 2, cliente.user.username).font = Font(color='FF888888')
        for i, produto in enumerate(produtos):
            v = valor(cliente, produto)
            c = ws.cell(linha, PRIMEIRA_COLUNA + i, float(v) if v is not None else None)
            c.number_format = '#,##0.00'
            if editavel:
                c.fill = PatternFill('solid', fgColor=VERDE_CLARO if v else 'FFFFFFFF')
    ws.freeze_panes = ws.cell(PRIMEIRA_LINHA, PRIMEIRA_COLUNA)
    return ws


def gerar_planilha(contrato):
    produtos, clientes, cotas = _produtos_e_clientes(contrato)
    wb = Workbook()
    wb.remove(wb.active)

    def quantidade(cliente, produto):
        cp = cotas.get((cliente.pk, produto.pk))
        return cp.quantidade_total if cp else None

    ws = _aba(wb, ABA, contrato, produtos, clientes, quantidade, editavel=True)
    ws.cell(LINHA_PRECO, 1, 'PREÇO (R$) — vale para todos os clientes').font = Font(bold=True, color=MARROM)
    for i, produto in enumerate(produtos):
        preco, variado = _preco_unico(produto, cotas)
        c = ws.cell(LINHA_PRECO, PRIMEIRA_COLUNA + i, float(preco) if preco is not None else None)
        c.number_format = '"R$" #,##0.00'
        c.fill = PatternFill('solid', fgColor=CREME)
        c.font = Font(bold=True)
        if variado:
            c.comment = Comment('Os clientes têm preços diferentes. Deixe em branco para manter cada um.', 'COOPEMA')
    ws.cell(1, PRIMEIRA_COLUNA + 1,
            'Preencha a quantidade contratada. Em branco ou zero = o cliente não pede esse produto.').font = Font(
        italic=True, color='FF76695B')

    consumos = {chave: cp.consumido() for chave, cp in cotas.items()}
    _aba(wb, 'Já pedido', contrato, produtos, clientes,
         lambda c, p: consumos.get((c.pk, p.pk)), editavel=False)
    _aba(wb, 'Saldo', contrato, produtos, clientes,
         lambda c, p: (cotas[(c.pk, p.pk)].quantidade_total - consumos[(c.pk, p.pk)])
         if (c.pk, p.pk) in cotas else None, editavel=False)

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _texto(valor):
    """Valor de célula como texto que servicos.ler_quantidade entende."""
    if valor is None:
        return ''
    if isinstance(valor, (int, float, Decimal)):
        return f'{Decimal(str(valor)):f}'
    return str(valor).strip()


def importar_planilha(contrato, arquivo):
    """Aplica a planilha ao contrato. Ou aplica tudo, ou nada. Retorna (criadas, alteradas, removidas)."""
    try:
        wb = load_workbook(arquivo, data_only=True, read_only=True)
    except Exception:
        raise ValidationError('Não consegui abrir o arquivo. Envie a planilha .xlsx baixada do sistema.')
    if ABA not in wb.sheetnames:
        raise ValidationError(f'A planilha não tem a aba "{ABA}". Use a planilha baixada do sistema.')
    linhas = list(wb[ABA].iter_rows(values_only=True))
    if len(linhas) < LINHA_PRECO:
        raise ValidationError('A planilha está incompleta.')

    produtos = {p.pk: p for p in Produto.objects.all()}
    colunas = []  # (índice da coluna, produto, preço em texto)
    for idx, codigo in enumerate(linhas[LINHA_CODIGO - 1][PRIMEIRA_COLUNA - 1:], start=PRIMEIRA_COLUNA - 1):
        if codigo in (None, ''):
            continue
        try:
            produto = produtos[int(codigo)]
        except (KeyError, ValueError, TypeError):
            raise ValidationError(f'Coluna {get_column_letter(idx + 1)}: produto não reconhecido. Não altere a linha oculta 2.')
        preco = _texto(linhas[LINHA_PRECO - 1][idx] if idx < len(linhas[LINHA_PRECO - 1]) else None)
        if preco:
            try:
                servicos.ler_quantidade(preco)
            except ValidationError:
                raise ValidationError(f'Preço inválido para "{produto.nome}": {preco}')
        colunas.append((idx, produto, preco))

    clientes = {c.user.username.lower(): c for c in Cliente.objects.select_related('user')}
    erros, total = [], [0, 0, 0]
    with transaction.atomic():
        for numero, linha in enumerate(linhas[PRIMEIRA_LINHA - 1:], start=PRIMEIRA_LINHA):
            usuario = _texto(linha[1] if len(linha) > 1 else None).lower()
            if not usuario:
                continue
            cliente = clientes.get(usuario)
            if cliente is None:
                erros.append(f'Linha {numero}: usuário "{usuario}" não encontrado.')
                continue
            dados = []
            for idx, produto, preco in colunas:
                quantidade = _texto(linha[idx] if idx < len(linha) else None)
                try:
                    ativo = bool(quantidade) and servicos.ler_quantidade(quantidade) > 0
                except ValidationError:
                    erros.append(f'{cliente}: quantidade inválida para "{produto.nome}" ({quantidade}).')
                    continue
                dados.append({'produto': produto, 'ativo': ativo, 'quantidade': quantidade, 'preco': preco})
            try:
                resultado = servicos.atualizar_cotas(contrato, cliente, dados)
            except ValidationError as erro:
                erros.extend(f'{cliente}: {m}' for m in erro.messages)
                continue
            total = [a + b for a, b in zip(total, resultado)]

        # Preço da linha 4 vale para todos, inclusive quem não estava na planilha.
        precos = {p.pk: servicos.ler_quantidade(preco) for _, p, preco in colunas if preco}
        if erros:
            transaction.set_rollback(True)
            raise ValidationError(erros)
        total[1] += servicos.aplicar_precos(contrato, precos)
    return tuple(total)
