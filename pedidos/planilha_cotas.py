"""
Cotas em lote por planilha Excel, por chamada pública: uma linha por contrato (colégio),
uma coluna por produto.

Aba "Cotas" (editável):
    linha 1  título
    linha 2  código do produto (oculta — é por ela que o sistema reconhece a coluna)
    linha 3  nome do produto (unidade)
    linha 4  preço de cada produto para todos os colégios (em branco = mantém o atual)
    linha 5+ um colégio por linha: nome, usuário (é por ele que o sistema reconhece a linha),
             nº do contrato e as quantidades contratadas
Abas "Já pedido" e "Saldo": só para consulta.
"""

import io
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import servicos
from .models import ClienteProduto, Produto

ABA = 'Cotas'
LINHA_CODIGO, LINHA_NOME, LINHA_PRECO, PRIMEIRA_LINHA = 2, 3, 4, 5
COLUNA_USUARIO, COLUNA_NUMERO, PRIMEIRA_COLUNA = 2, 3, 4
MARROM, CREME, VERDE_CLARO = 'FF5C3A1E', 'FFF3E9DF', 'FFE8F3E8'


def _dados(chamada):
    contratos = list(chamada.contratos.select_related('cliente__user').order_by('cliente__nome'))
    cotas = {(cp.contrato_id, cp.produto_id): cp for cp in
             ClienteProduto.objects.filter(contrato__chamada=chamada).select_related('contrato')}
    produtos = list(Produto.objects.filter(Q(ativo=True) | Q(cotas__contrato__chamada=chamada))
                    .distinct().order_by('nome'))
    return contratos, produtos, cotas


def _titulo(celula):
    celula.font = Font(bold=True, color='FFFFFFFF')
    celula.fill = PatternFill('solid', fgColor=MARROM)
    celula.alignment = Alignment(wrap_text=True, horizontal='center', vertical='center')


def _aba(wb, titulo, chamada, contratos, produtos, valor, editavel):
    ws = wb.create_sheet(titulo)
    ws['A1'] = f'{chamada} — {chamada.inicio:%d/%m/%Y} a {chamada.fim:%d/%m/%Y}'
    ws['A1'].font = Font(bold=True, size=12, color=MARROM)
    ws.cell(LINHA_CODIGO, 1, 'código')
    for col, texto in ((1, 'Colégio'), (COLUNA_USUARIO, 'Usuário (não altere)'), (COLUNA_NUMERO, 'Nº do contrato')):
        _titulo(ws.cell(LINHA_NOME, col, texto))
    for i, produto in enumerate(produtos):
        col = PRIMEIRA_COLUNA + i
        ws.cell(LINHA_CODIGO, col, produto.pk)
        _titulo(ws.cell(LINHA_NOME, col, f'{produto.nome} ({produto.unidade})'))
        ws.column_dimensions[get_column_letter(col)].width = 13
    ws.row_dimensions[LINHA_CODIGO].hidden = True
    ws.row_dimensions[LINHA_NOME].height = 45
    ws.column_dimensions['A'].width = 44
    ws.column_dimensions['B'].width = 30
    ws.column_dimensions['C'].width = 16

    for n, contrato in enumerate(contratos):
        linha = PRIMEIRA_LINHA + n
        ws.cell(linha, 1, contrato.cliente.nome)
        ws.cell(linha, COLUNA_USUARIO, contrato.cliente.user.username).font = Font(color='FF888888')
        ws.cell(linha, COLUNA_NUMERO, contrato.numero or None)
        for i, produto in enumerate(produtos):
            v = valor(contrato, produto)
            c = ws.cell(linha, PRIMEIRA_COLUNA + i, float(v) if v is not None else None)
            c.number_format = '#,##0.00'
            if editavel:
                c.fill = PatternFill('solid', fgColor=VERDE_CLARO if v else 'FFFFFFFF')
    ws.freeze_panes = ws.cell(PRIMEIRA_LINHA, PRIMEIRA_COLUNA)
    return ws


def gerar_planilha(chamada):
    contratos, produtos, cotas = _dados(chamada)
    wb = Workbook()
    wb.remove(wb.active)

    def quantidade(contrato, produto):
        cp = cotas.get((contrato.pk, produto.pk))
        return cp.quantidade_total if cp else None

    ws = _aba(wb, ABA, chamada, contratos, produtos, quantidade, editavel=True)
    ws.cell(LINHA_PRECO, 1, 'PREÇO (R$) — vale para todos os colégios').font = Font(bold=True, color=MARROM)
    for i, produto in enumerate(produtos):
        precos = {cp.preco for (_, pid), cp in cotas.items() if pid == produto.pk}
        preco = precos.pop() if len(precos) == 1 else (produto.preco_padrao if not precos else None)
        c = ws.cell(LINHA_PRECO, PRIMEIRA_COLUNA + i, float(preco) if preco is not None else None)
        c.number_format = '"R$" #,##0.00'
        c.fill = PatternFill('solid', fgColor=CREME)
        c.font = Font(bold=True)
        if preco is None:
            c.comment = Comment('Os colégios têm preços diferentes. Deixe em branco para manter cada um.', 'COOPEMA')
    ws.cell(1, PRIMEIRA_COLUNA + 1,
            'Preencha a quantidade contratada. Em branco ou zero = o colégio não pede esse produto.').font = Font(
        italic=True, color='FF76695B')

    consumos = {chave: cp.consumido() for chave, cp in cotas.items()}
    _aba(wb, 'Já pedido', chamada, contratos, produtos, lambda c, p: consumos.get((c.pk, p.pk)), editavel=False)
    _aba(wb, 'Saldo', chamada, contratos, produtos,
         lambda c, p: (cotas[(c.pk, p.pk)].quantidade_total - consumos[(c.pk, p.pk)])
         if (c.pk, p.pk) in cotas else None, editavel=False)

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _texto(valor):
    """Valor de célula como texto que servicos.ler_quantidade entende."""
    if valor is None:
        return ''
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    if isinstance(valor, (int, float, Decimal)):
        return f'{Decimal(str(valor)):f}'
    return str(valor).strip()


def _celula(linha, idx):
    return linha[idx] if idx < len(linha) else None


def importar_planilha(chamada, arquivo):
    """Aplica a planilha à chamada. Ou aplica tudo, ou nada. Retorna (criadas, alteradas, removidas)."""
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
            raise ValidationError(f'Coluna {get_column_letter(idx + 1)}: produto não reconhecido. '
                                  'Não altere a linha oculta 2.')
        preco = _texto(_celula(linhas[LINHA_PRECO - 1], idx))
        if preco:
            try:
                servicos.ler_quantidade(preco)
            except ValidationError:
                raise ValidationError(f'Preço inválido para "{produto.nome}": {preco}')
        colunas.append((idx, produto, preco))

    contratos = {c.cliente.user.username.lower(): c for c in chamada.contratos.select_related('cliente__user')}
    erros, total = [], [0, 0, 0]
    with transaction.atomic():
        for numero, linha in enumerate(linhas[PRIMEIRA_LINHA - 1:], start=PRIMEIRA_LINHA):
            usuario = _texto(_celula(linha, COLUNA_USUARIO - 1)).lower()
            if not usuario:
                continue
            contrato = contratos.get(usuario)
            if contrato is None:
                erros.append(f'Linha {numero}: "{usuario}" não tem contrato nesta chamada. '
                             'Adicione o colégio à chamada antes.')
                continue
            numero_contrato = _texto(_celula(linha, COLUNA_NUMERO - 1))
            if numero_contrato != contrato.numero:
                contrato.numero = numero_contrato[:50]
                contrato.save()
            dados = []
            for idx, produto, preco in colunas:
                quantidade = _texto(_celula(linha, idx))
                try:
                    ativo = bool(quantidade) and servicos.ler_quantidade(quantidade) > 0
                except ValidationError:
                    erros.append(f'{contrato.cliente}: quantidade inválida para "{produto.nome}" ({quantidade}).')
                    continue
                dados.append({'produto': produto, 'ativo': ativo, 'quantidade': quantidade, 'preco': preco})
            try:
                resultado = servicos.atualizar_cotas(contrato, dados)
            except ValidationError as erro:
                erros.extend(f'{contrato.cliente}: {m}' for m in erro.messages)
                continue
            total = [a + b for a, b in zip(total, resultado)]

        if erros:
            transaction.set_rollback(True)
            raise ValidationError(erros)
        # O preço da linha 4 vale para todos os contratos da chamada.
        precos = {p.pk: servicos.ler_quantidade(preco) for _, p, preco in colunas if preco}
        total[1] += servicos.aplicar_precos(chamada.contratos.all(), precos)
    return tuple(total)
