"""Importar o extrato do banco (OFX, CSV ou Excel) e conciliar com os lançamentos."""

import csv
import hashlib
import io
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.functions import Coalesce

from . import servicos
from .models import LinhaExtrato, Movimento

JANELA_DIAS = 5  # diferença de datas aceita ao sugerir a conciliação


def _decimal(texto):
    """'1.234,56', '-1234.56', 'R$ 12,30', '(45,00)' → Decimal."""
    t = str(texto).strip().replace('R$', '').replace(' ', '')
    negativo = t.startswith('(') and t.endswith(')') or t.endswith('-') or t.startswith('-')
    t = t.strip('()-+')
    if ',' in t:
        t = t.replace('.', '').replace(',', '.')
    try:
        valor = Decimal(t)
    except InvalidOperation:
        raise ValidationError(f'Valor inválido no extrato: "{texto}".')
    if not valor.is_finite() or valor!=valor.quantize(Decimal('0.01')):
        raise ValidationError('Valor inválido no extrato: use número finito com até duas casas decimais.')
    return -abs(valor) if negativo else valor


def _data(texto):
    t = str(texto).strip()[:10]
    for formato in ('%d/%m/%Y', '%Y-%m-%d', '%d/%m/%y', '%d-%m-%Y'):
        try:
            return datetime.strptime(t, formato).date()
        except ValueError:
            continue
    raise ValidationError(f'Data inválida no extrato: "{texto}".')


def _texto_ofx(conteudo):
    cabecalho = conteudo[:400].decode('latin-1', errors='ignore').upper()
    for codificacao in (['utf-8'] if 'UTF-8' in cabecalho or 'UNICODE' in cabecalho else []) + ['cp1252', 'latin-1']:
        try:
            return conteudo.decode(codificacao)
        except UnicodeDecodeError:
            continue
    return conteudo.decode('latin-1', errors='replace')


def ler_ofx(conteudo):
    """Linhas (data, descrição, valor, id) de um OFX 1.x (SGML) ou 2.x (XML)."""
    texto = _texto_ofx(conteudo)
    blocos = re.findall(r'<STMTTRN>(.*?)(?=<STMTTRN>|</BANKTRANLIST>|</STMTTRN>|$)', texto, flags=re.S | re.I)
    campo = lambda bloco, tag: (re.search(rf'<{tag}>\s*([^<\r\n]*)', bloco, flags=re.I) or [None, ''])[1].strip()
    linhas = []
    for bloco in blocos:
        bruta = campo(bloco, 'DTPOSTED')
        if not bruta or not campo(bloco, 'TRNAMT'):
            continue
        data = datetime.strptime(bruta[:8], '%Y%m%d').date()
        descricao = ' '.join(filter(None, (campo(bloco, 'NAME'), campo(bloco, 'MEMO')))) or 'Sem descrição'
        linhas.append((data, descricao, _decimal(campo(bloco, 'TRNAMT')), campo(bloco, 'FITID')))
    if not linhas:
        raise ValidationError('Não encontrei lançamentos neste arquivo OFX.')
    return linhas


def _mapear(cabecalho):
    """Posição das colunas data, descrição, valor (ou crédito e débito) pelo nome."""
    achar = lambda *nomes: next((i for i, c in enumerate(cabecalho)
                                 if any(n in str(c).strip().lower() for n in nomes)), None)
    return {'data': achar('data'), 'descricao': achar('descri', 'histórico', 'historico', 'lançamento', 'lancamento'),
            'valor': achar('valor'), 'credito': achar('crédito', 'credito', 'entrada'),
            'debito': achar('débito', 'debito', 'saída', 'saida')}


def _linhas_de_tabela(linhas):
    """`linhas`: lista de listas (CSV ou Excel). Acha o cabeçalho e devolve (data, descrição, valor, id)."""
    for n, cabecalho in enumerate(linhas):
        colunas = _mapear(cabecalho)
        if colunas['data'] is not None and (colunas['valor'] is not None or colunas['credito'] is not None
                                            or colunas['debito'] is not None):
            break
    else:
        raise ValidationError('Não achei o cabeçalho. A planilha precisa ter as colunas "Data", "Descrição" e "Valor" '
                              '(ou "Crédito" e "Débito").')
    resultado = []
    for linha in linhas[n + 1:]:
        if any(str(c).strip() for c in linha) and colunas['data']>=len(linha):raise ValidationError('Linha incompleta no extrato; confira as colunas do arquivo.')
        if not any(str(c).strip() for c in linha) or colunas['data'] is None or not str(linha[colunas['data']]).strip():
            continue
        celula = lambda chave: linha[colunas[chave]] if colunas[chave] is not None and colunas[chave] < len(linha) else ''
        if colunas['valor'] is not None and str(celula('valor')).strip():
            valor = celula('valor') if isinstance(celula('valor'), (int, float, Decimal)) else _decimal(celula('valor'))
            valor = _decimal(str(valor))
        else:
            credito = _decimal(celula('credito')) if str(celula('credito')).strip() else Decimal('0')
            debito = _decimal(celula('debito')) if str(celula('debito')).strip() else Decimal('0')
            valor = abs(credito) - abs(debito)
        data = celula('data')
        data = data.date() if isinstance(data, datetime) else data if isinstance(data, date) else _data(data)
        resultado.append((data, str(celula('descricao')).strip() or 'Sem descrição', valor, ''))
    if not resultado:
        raise ValidationError('A planilha não tem lançamentos abaixo do cabeçalho.')
    return resultado


def ler_csv(conteudo):
    try:
        texto = conteudo.decode('utf-8-sig')
    except UnicodeDecodeError:
        texto = conteudo.decode('cp1252', errors='replace')
    amostra = texto[:2000]
    delimitador = ';' if amostra.count(';') >= amostra.count(',') else ','
    return _linhas_de_tabela(list(csv.reader(io.StringIO(texto), delimiter=delimitador)))


def ler_excel(arquivo):
    from openpyxl import load_workbook
    planilha = load_workbook(arquivo, read_only=True, data_only=True).worksheets[0]
    return _linhas_de_tabela([list(l) for l in planilha.iter_rows(values_only=True)])


def ler(nome, conteudo):
    """Lê o arquivo pelo tipo (extensão): .ofx, .csv, .xlsx."""
    nome = nome.lower()
    if nome.endswith('.ofx'):
        return ler_ofx(conteudo)
    if nome.endswith('.csv'):
        return ler_csv(conteudo)
    if nome.endswith('.xlsx'):
        return ler_excel(io.BytesIO(conteudo))
    raise ValidationError('Envie o extrato em OFX, CSV ou Excel (.xlsx).')


def importar(conta, nome_arquivo, conteudo):
    """Importa as linhas na conta. Linha já importada (mesmo identificador) é ignorada. Devolve (novas, repetidas)."""
    linhas = ler(nome_arquivo, conteudo)
    novas = repetidas = 0
    contagem = {}
    with transaction.atomic():
        for data, descricao, valor, fitid in linhas:
            if fitid:
                identificador = fitid
            else:
                # Sem identificador do banco: data + valor + descrição, e um número para as linhas idênticas do dia.
                base = f'{data:%Y%m%d}|{valor}|{descricao}'
                contagem[base] = contagem.get(base, 0) + 1
                identificador = hashlib.sha1(f'{base}|{contagem[base]}'.encode()).hexdigest()[:40]
            existente, criada = LinhaExtrato.objects.get_or_create(
                conta=conta, id_externo=identificador,
                defaults={'data': data, 'descricao': descricao[:300], 'valor': valor})
            if not criada and (existente.data!=data or existente.valor!=valor or existente.descricao!=descricao[:300]):
                raise ValidationError('O identificador do banco já existe com data, valor ou descrição diferente. Confira a fonte; decisões anteriores foram preservadas e nada deste arquivo foi aplicado.')
            novas, repetidas = novas + criada, repetidas + (not criada)
    return novas, repetidas


# ─── Conciliação ─────────────────────────────────────────────────────────────

def sugestoes(linha):
    """Lançamentos em aberto do mesmo tipo, valor e data próxima que podem ser esta linha."""
    tipo = Movimento.RECEITA if linha.valor > 0 else Movimento.DESPESA
    return list(Movimento.objects.annotate(vence=Coalesce('vencimento', 'data')).filter(
        tipo=tipo, cancelado=False, data_pagamento__isnull=True, valor=abs(linha.valor),
        vence__range=(linha.data - timedelta(days=JANELA_DIAS * 6), linha.data + timedelta(days=JANELA_DIAS * 6)))
        .select_related('categoria').order_by('vence')[:5])


def conciliar(linha, movimento, usuario):
    """A linha do banco é o pagamento deste lançamento em aberto. Trava o lançamento e a linha e confere de novo no banco."""
    if not linha.pendente():
        raise ValidationError('Esta linha já foi conciliada ou ignorada.')
    with transaction.atomic():
        m = servicos.travar(movimento)
        atual = LinhaExtrato.objects.select_for_update().get(pk=linha.pk)
        if atual.movimento_id is not None or atual.ignorada:
            raise ValidationError('Esta linha já foi conciliada ou ignorada.')
        if m.pago() or m.cancelado:
            raise ValidationError('Este lançamento já está pago ou foi cancelado.')
        if abs(linha.valor) != m.valor:
            raise ValidationError(f'O valor do banco ({abs(linha.valor):.2f}) é diferente do lançamento ({m.valor:.2f}).')
        if (linha.valor > 0) != (m.tipo == Movimento.RECEITA):
            raise ValidationError('A linha do banco e o lançamento são de sentidos diferentes (entrada × saída).')
        servicos.baixar(movimento, usuario, data=linha.data, conta=linha.conta)
        linha.movimento = movimento
        linha._change_reason = 'conciliada'
        try:
            with transaction.atomic():
                linha.save()
        except IntegrityError:
            raise ValidationError('Este lançamento já foi conciliado com outra linha do extrato.')


def criar_lancamento(linha, usuario, categoria, descricao='', contraparte=''):
    """A linha do banco vira um lançamento novo, já pago e conciliado."""
    if not linha.pendente():
        raise ValidationError('Esta linha já foi conciliada ou ignorada.')
    tipo = Movimento.RECEITA if linha.valor > 0 else Movimento.DESPESA
    movimento = Movimento(tipo=tipo, descricao=(descricao or linha.descricao)[:250], categoria=categoria,
                          valor=abs(linha.valor), data=linha.data, data_pagamento=linha.data, conta=linha.conta,
                          contraparte=contraparte, origem='banco', origem_id=linha.pk)
    with transaction.atomic():
        servicos.lancar(movimento, usuario)
        linha.movimento = movimento
        linha._change_reason = 'virou lançamento'
        linha.save()
    return movimento


def desfazer(linha, usuario):
    """Desfaz a conciliação: o lançamento volta a ficar em aberto (se veio de outro lugar) ou é estornado e cancelado,
    nessa ordem e com um registro de histórico para cada passo (se foi criado a partir da linha)."""
    if linha.movimento_id is None:
        raise ValidationError('Esta linha não está conciliada.')
    movimento = linha.movimento
    motivo = 'conciliação com o extrato desfeita'
    with transaction.atomic():
        linha.movimento = None
        linha._change_reason = 'conciliação desfeita'
        linha.save()
        if movimento.origem == 'banco':
            servicos.estornar(movimento, usuario, motivo, por_origem='banco')
            servicos.cancelar(movimento, usuario, motivo, por_origem='banco')
        else:
            servicos.estornar(movimento, usuario, motivo)


def ignorar(linha, ignorar=True):
    if linha.movimento_id:
        raise ValidationError('Desfaça a conciliação antes de ignorar.')
    linha.ignorada = ignorar
    linha._change_reason = 'ignorada' if ignorar else 'volta a conciliar'
    linha.save()
