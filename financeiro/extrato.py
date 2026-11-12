"""Importar o extrato do banco (OFX, CSV ou Excel) e conciliar com os lançamentos."""

import csv
import hashlib
import io
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Max, Q
from django.db.models.functions import Coalesce

from . import servicos
from .models import LinhaExtrato, Movimento, OrigemLinhaExtrato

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



def versao_linha(linha):
    return str(linha.history.order_by('-history_id').values_list('history_id', flat=True).first() or '')


def versoes_linhas(linhas):
    valores = LinhaExtrato.history.filter(id__in=[l.pk for l in linhas]).values('id').annotate(versao=Max('history_id'))
    return {str(v['id']): str(v['versao']) for v in valores}


def dados_originais(linha):
    preservada = OrigemLinhaExtrato.objects.filter(linha=linha).first()
    inicial = preservada or linha.history.order_by('history_id').first() or linha
    return {'data': inicial.data, 'descricao': inicial.descricao, 'valor': inicial.valor, 'id_externo': inicial.id_externo}


def preservar_origem(linha, usuario):
    return OrigemLinhaExtrato.objects.get_or_create(linha=linha, defaults={**dados_originais(linha), 'capturada_por': usuario})[0]


def corresponde_origem(linha, data, descricao, valor):
    original = dados_originais(linha)
    return (original['data'], original['descricao'], original['valor']) == (data, descricao, valor)


def _conferir_versao(linha, versao):
    if linha.excluida_em:
        raise ValidationError('Esta linha foi retirada da importação. Use a prévia de reimportação para conferi-la.')
    if versao is not None and versao_linha(linha) != str(versao):
        raise ValidationError('A linha bancária mudou durante a conferência. Atualize e confira novamente.')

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
            if not LinhaExtrato.objects.filter(conta=conta, id_externo=identificador, excluida_em__isnull=True).exists() and LinhaExtrato.objects.filter(conta=conta, id_externo=identificador, excluida_em__isnull=False).exists():
                raise ValidationError('Há uma linha retirada. Envie pelo assistente e confira a reimportação antes de confirmar.')
            existente, criada = LinhaExtrato.objects.get_or_create(
                conta=conta, id_externo=identificador, excluida_em__isnull=True,
                defaults={'data': data, 'descricao': descricao[:300], 'valor': valor})
            if not criada and not corresponde_origem(existente, data, descricao[:300], valor):
                raise ValidationError('O identificador do banco já existe com data, valor ou descrição diferente. Confira a fonte; decisões anteriores foram preservadas e nada deste arquivo foi aplicado.')
            novas, repetidas = novas + criada, repetidas + (not criada)
    return novas, repetidas


# ─── Conciliação ─────────────────────────────────────────────────────────────

def sugestoes(linha):
    """Lançamentos em aberto do mesmo tipo, valor e data próxima que podem ser esta linha."""
    tipo = Movimento.RECEITA if linha.valor > 0 else Movimento.DESPESA
    return list(Movimento.objects.annotate(vence=Coalesce('vencimento', 'data')).filter(
        Q(conta__isnull=True) | Q(conta_id=linha.conta_id),
        tipo=tipo, cancelado=False, data_pagamento__isnull=True, valor=abs(linha.valor), linha_extrato__isnull=True,
        vence__range=(linha.data - timedelta(days=JANELA_DIAS * 6), linha.data + timedelta(days=JANELA_DIAS * 6)))
        .select_related('categoria').order_by('vence')[:20])



def conciliar(linha, movimento, usuario, *, versao=None, versao_movimento=None):
    """Link the current bank row explicitly, recording the operator and movement."""
    with transaction.atomic():
        atual = LinhaExtrato.objects.select_for_update().get(pk=linha.pk)
        _conferir_versao(atual, versao)
        if not atual.pendente():
            raise ValidationError('Esta linha já foi conciliada ou ignorada.')
        m = servicos.travar(movimento)
        if versao_movimento is not None and servicos.versao(m) != str(versao_movimento):
            raise ValidationError('O lançamento mudou. Confira novamente a correspondência.')
        if m.conta_id and m.conta_id != atual.conta_id:
            raise ValidationError('Escolha um lançamento desta conta ou sem conta definida.')
        if m.pago() or m.cancelado:
            raise ValidationError('Este lançamento já está pago ou foi cancelado.')
        if abs(atual.valor) != m.valor:
            raise ValidationError(f'O valor do banco ({abs(atual.valor):.2f}) é diferente do lançamento ({m.valor:.2f}).')
        if (atual.valor > 0) != (m.tipo == Movimento.RECEITA):
            raise ValidationError('A linha do banco e o lançamento são de sentidos diferentes (entrada × saída).')
        servicos.baixar(m, usuario, data=atual.data, conta=atual.conta)
        atual.movimento = m
        atual._history_user = usuario
        atual._change_reason = 'vinculada ao movimento ' + str(m.pk)
        try:
            with transaction.atomic():
                atual.save()
        except IntegrityError:
            raise ValidationError('Este lançamento já está conciliado com outra linha do extrato.')
    linha.refresh_from_db()


def criar_lancamento(linha, usuario, categoria, descricao='', contraparte='', *, versao=None, autorizacao=None):
    with transaction.atomic():
        atual = LinhaExtrato.objects.select_for_update().get(pk=linha.pk)
        _conferir_versao(atual, versao)
        if not atual.pendente():
            raise ValidationError('Esta linha já foi conciliada ou ignorada.')
        tipo = Movimento.RECEITA if atual.valor > 0 else Movimento.DESPESA
        movimento = Movimento(tipo=tipo, descricao=(descricao or atual.descricao)[:250], categoria=categoria,
                              valor=abs(atual.valor), data=atual.data, data_pagamento=atual.data, conta=atual.conta,
                              contraparte=contraparte, origem='banco', origem_id=atual.pk, autorizacao=autorizacao)
        servicos.lancar(movimento, usuario)
        atual.movimento = movimento
        atual._history_user = usuario
        atual._change_reason = 'criado e vinculado ao movimento ' + str(movimento.pk)
        atual.save()
    linha.refresh_from_db()
    return movimento


def desfazer(linha, usuario, *, versao=None):
    """Reopen through the existing reversal and bank-origin cancellation services."""
    with transaction.atomic():
        atual = LinhaExtrato.objects.select_for_update().select_related('movimento').get(pk=linha.pk)
        _conferir_versao(atual, versao)
        if atual.movimento_id is None:
            raise ValidationError('Esta linha não está conciliada.')
        movimento = servicos.travar(atual.movimento)
        atual.movimento = None
        atual._history_user = usuario
        atual._change_reason = 'desvinculada do movimento ' + str(movimento.pk)
        atual.save()
        motivo = 'conciliação com o extrato desfeita'
        if movimento.origem == 'banco':
            servicos.estornar(movimento, usuario, motivo, por_origem='banco')
            servicos.cancelar(movimento, usuario, motivo, por_origem='banco')
        else:
            servicos.estornar(movimento, usuario, motivo)
    linha.refresh_from_db()


def ignorar(linha, ignorar=True, usuario=None, *, versao=None):
    with transaction.atomic():
        atual = LinhaExtrato.objects.select_for_update().get(pk=linha.pk)
        _conferir_versao(atual, versao)
        if atual.movimento_id:
            raise ValidationError('Desfaça a conciliação antes de ignorar.')
        atual.ignorada = ignorar
        atual._history_user = usuario
        atual._change_reason = 'ignorada' if ignorar else 'volta a conciliar'
        atual.save()
    linha.refresh_from_db()
