"""
Leitura das planilhas ORIGINAIS da SMED de Gravataí (uma por grupo × produto), como chegam por e-mail.

Formato observado (outubro/2026), localizado por CABEÇALHOS e não por posição fixa:
- título "Planilha de Entrega de Gêneros <GRUPO>";
- bloco com o rótulo do grupo (EMEIS, EJA, ABEMGRA...) ao lado de "PRODUTO" e, abaixo, o nome do produto;
- linha de multiplicadores ("0,5 X", "1 X", "1,5 X", "2 X"...): cada coluna traz quantidades PRÓPRIAS por escola
  (a coluna 2 X não é 2 × a coluna 1 X: lê-se a célula, nunca se recalcula);
- cabeçalho "N° | ESCOLAS | QUANTIDADE (KG|UNIDADE|MOLHO...)" e as escolas até "Total:";
- "CRONOGRAMA DE ENTREGA": datas com o texto "ENTREGA DE <total> <unidade>".

A coluna de cada data é escolhida comparando o total anunciado com a soma de cada coluna. Só é automática quando
exatamente uma coluna soma exatamente o total; qualquer outra situação (nenhuma, duas, só por arredondamento, valores
fracionários num produto contado em unidades) fica PENDENTE DE CONFERÊNCIA, com os candidatos, para uma pessoa decidir.
Nada aqui grava no banco.
"""

import io
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

TOLERANCIA_EXATA = Decimal('0.005')       # soma e total "iguais" (diferença de representação de ponto flutuante)
TOLERANCIA_ARREDONDAMENTO = Decimal('1')  # até 1 unidade: compatível só por arredondamento -> pendente
UNIDADES_CONTADAS = {'UNIDADE', 'UNIDADES', 'UN', 'MOLHO', 'MOLHOS', 'MACO', 'MACOS', 'PE', 'PES', 'CABECA', 'CABECAS'}
LIMITE_LINHAS = 2000
MULTIPLICADOR = re.compile(r'^\s*(\d+(?:[.,]\d+)?)\s*[xX×]\s*$')
ENTREGA = re.compile(r'ENTREGA\s+DE\s+([\d.,]+)\s*([A-ZÇÃÕÉÍÓÚÂÊÔ ]*)', re.I)


class PlanilhaInvalida(ValueError):
    pass


def _texto(valor):
    return ' '.join(str(valor).split()) if valor is not None else ''


def _chave(valor):
    t = unicodedata.normalize('NFKD', _texto(valor)).encode('ascii', 'ignore').decode().upper()
    return ' '.join(t.split())


def _decimal(valor):
    """Valor como está armazenado (float do Excel -> repr decimal), sem arredondar."""
    if valor is None or valor == '':
        return None
    if isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        return Decimal(repr(valor)) if isinstance(valor, float) else Decimal(valor)
    try:
        return Decimal(_texto(valor).replace('.', '').replace(',', '.'))
    except InvalidOperation:
        return None


def _numero_br(texto):
    """'1.234' -> 1234; '0,5' -> 0.5; '915' -> 915."""
    t = texto.strip()
    if ',' in t:
        t = t.replace('.', '').replace(',', '.')
    elif t.count('.') >= 1 and len(t.split('.')[-1]) == 3:
        t = t.replace('.', '')
    return Decimal(t)


def _exibido(valor, formato):
    """Como o Excel mostra a célula (formatos inteiros arredondam meio-para-cima)."""
    if valor is None:
        return None
    casas = 0
    m = re.search(r'0[.,](0+)', formato or '')
    if m:
        casas = len(m.group(1))
    elif formato in (None, '', 'General'):
        return valor
    q = Decimal(1).scaleb(-casas)
    from decimal import ROUND_HALF_UP
    return valor.quantize(q, ROUND_HALF_UP)


def _unidade(texto):
    m = re.search(r'\(([^)]+)\)', texto or '')
    return _chave(m.group(1)) if m else ''


def ler(conteudo, nome_arquivo=''):
    """Lê UMA planilha da SMED. Devolve o dicionário descrito em `docs/RECIBOS_SMED.md`. Erros: PlanilhaInvalida."""
    from openpyxl import load_workbook
    try:
        valores = load_workbook(io.BytesIO(conteudo), data_only=True)
        formulas = load_workbook(io.BytesIO(conteudo), data_only=False)
    except Exception as erro:
        raise PlanilhaInvalida(f'{nome_arquivo}: não é uma planilha .xlsx legível ({type(erro).__name__}).')
    abas = [a for a in valores.worksheets if a.max_row > 1]
    if len(abas) != 1:
        raise PlanilhaInvalida(f'{nome_arquivo}: esperava uma aba com dados, achei {len(abas)}.')
    aba, abaf = abas[0], formulas[abas[0].title]
    if aba.max_row > LIMITE_LINHAS:
        raise PlanilhaInvalida(f'{nome_arquivo}: {aba.max_row} linhas — grande demais para uma planilha de entrega.')
    celulas = {(c.row, c.column): c for linha in aba.iter_rows() for c in linha if c.value is not None}
    achar = lambda chave: sorted(p for p, c in celulas.items() if _chave(c.value) == chave)
    avisos = []

    # Cabeçalho da tabela: "ESCOLAS".
    escolas_pos = achar('ESCOLAS')
    if len(escolas_pos) != 1:
        raise PlanilhaInvalida(f'{nome_arquivo}: cabeçalho "ESCOLAS" não encontrado (ou repetido).')
    linha_cab, col_escola = escolas_pos[0]
    quantidade = next((c for (r, k), c in celulas.items() if r == linha_cab and _chave(c.value).startswith('QUANTIDADE')), None)
    unidade = _unidade(quantidade.value) if quantidade else ''
    if not unidade:
        avisos.append('Unidade não informada no cabeçalho "QUANTIDADE (...)".')
    col_numero = next((k for (r, k), c in celulas.items() if r == linha_cab and _chave(c.value) in ('N°', 'NO', 'N', 'Nº')), None)

    # Multiplicadores: a linha logo acima do cabeçalho que tenha "<n> X".
    multiplicadores, linha_mult = {}, None
    for r in range(linha_cab - 1, max(linha_cab - 4, 0), -1):
        achados = {k: _numero_br(MULTIPLICADOR.match(_texto(c.value)).group(1))
                   for (rr, k), c in celulas.items() if rr == r and MULTIPLICADOR.match(_texto(c.value))}
        if achados:
            multiplicadores, linha_mult = achados, r
            break
    if not multiplicadores:
        raise PlanilhaInvalida(f'{nome_arquivo}: linha de multiplicadores ("1 X"...) não encontrada.')

    # Produto e grupo: o bloco "PRODUTO".
    produto_pos = [p for p in achar('PRODUTO') if p[0] < linha_mult]
    if not produto_pos:
        raise PlanilhaInvalida(f'{nome_arquivo}: célula "PRODUTO" não encontrada.')
    r_prod, c_prod = produto_pos[-1]
    produto = next((_texto(c.value) for (r, k), c in sorted(celulas.items())
                    if r_prod < r < linha_mult + 1 and k >= c_prod and _texto(c.value) and not MULTIPLICADOR.match(_texto(c.value))), '')
    if not produto:
        raise PlanilhaInvalida(f'{nome_arquivo}: nome do produto não encontrado abaixo de "PRODUTO".')
    grupo = next((_texto(c.value) for (r, k), c in celulas.items()
                  if k == col_escola and r_prod - 1 <= r < linha_cab and _chave(c.value) not in ('', 'ESCOLAS')), '')
    titulo = next((_texto(c.value) for c in celulas.values() if _chave(c.value).startswith('PLANILHA DE ENTREGA')), '')
    grupo_titulo = re.sub(r'(?i)^planilha de entrega de g[eê]neros\s*', '', titulo).strip()
    if not grupo:
        raise PlanilhaInvalida(f'{nome_arquivo}: rótulo do grupo (ao lado de "PRODUTO") não encontrado.')
    if grupo_titulo and _chave(grupo_titulo) != _chave(grupo):
        avisos.append(f'O título diz "{grupo_titulo}", mas o grupo da tabela é "{grupo}": vale o da tabela.')

    # Escolas até "Total:".
    escolas, linha_total = [], None
    r = linha_cab + 1
    while r <= aba.max_row:
        nome = _texto(aba.cell(r, col_escola).value)
        if _chave(nome).startswith('TOTAL'):
            linha_total = r
            break
        if nome:
            valores_linha = {}
            for col, mult in multiplicadores.items():
                celula = aba.cell(r, col)
                v = _decimal(celula.value)
                if celula.value not in (None, '') and v is None:
                    raise PlanilhaInvalida(f'{nome_arquivo}: {celula.coordinate} = "{celula.value}" não é número.')
                if v is not None and v < 0:
                    raise PlanilhaInvalida(f'{nome_arquivo}: {celula.coordinate} negativa.')
                if v is not None:
                    valores_linha[str(mult)] = {'valor': str(v), 'exibido': str(_exibido(v, celula.number_format)),
                                                'celula': celula.coordinate}
            numero = aba.cell(r, col_numero).value if col_numero else None
            escolas.append({'linha': r, 'numero': numero, 'nome': nome, 'valores': valores_linha})
        r += 1
    if linha_total is None:
        avisos.append('Linha "Total:" não encontrada: totais da tabela não conferidos.')
    if not escolas:
        raise PlanilhaInvalida(f'{nome_arquivo}: nenhuma escola na tabela.')

    colunas = {}
    for col, mult in multiplicadores.items():
        chave = str(mult)
        soma = sum((Decimal(e['valores'][chave]['valor']) for e in escolas if chave in e['valores']), Decimal('0'))
        soma_exibida = sum((Decimal(e['valores'][chave]['exibido']) for e in escolas if chave in e['valores']), Decimal('0'))
        fracionadas = [e['nome'] for e in escolas if chave in e['valores']
                       and Decimal(e['valores'][chave]['valor']) != Decimal(e['valores'][chave]['valor']).to_integral_value()]
        total_planilha = None
        if linha_total:
            total_planilha = _decimal(aba.cell(linha_total, col).value)
            formula = abaf.cell(linha_total, col).value
            if total_planilha is None and isinstance(formula, str) and formula.startswith('='):
                avisos.append(f'Total da coluna {chave} X é fórmula sem valor calculado (planilha não recalculada): '
                              'usada a soma das escolas.')
        colunas[chave] = {'multiplicador': chave, 'rotulo': _texto(aba.cell(linha_mult, col).value),
                          'coluna': aba.cell(linha_mult, col).column_letter, 'soma': str(soma),
                          'soma_exibida': str(soma_exibida), 'total_planilha': str(total_planilha) if total_planilha is not None else None,
                          'fracionadas': len(fracionadas)}
        if total_planilha is not None and abs(total_planilha - soma) > TOLERANCIA_EXATA:
            avisos.append(f'Coluna {chave} X: "Total:" da planilha ({total_planilha}) difere da soma das escolas ({soma}).')

    # Cronograma.
    cronograma = []
    cron_pos = achar('CRONOGRAMA DE ENTREGA')
    if not cron_pos:
        raise PlanilhaInvalida(f'{nome_arquivo}: "CRONOGRAMA DE ENTREGA" não encontrado.')
    for (r, k), c in sorted(celulas.items()):
        if r <= cron_pos[0][0] or not isinstance(c.value, (datetime, date)):
            continue
        dia = c.value.date() if isinstance(c.value, datetime) else c.value
        texto = next((_texto(o.value) for (rr, kk), o in sorted(celulas.items()) if rr == r and kk > k and ENTREGA.search(_texto(o.value))), '')
        m = ENTREGA.search(texto)
        if not m:
            avisos.append(f'Data {dia:%d/%m/%Y} sem o texto "ENTREGA DE <total>".')
            cronograma.append({'data': dia.isoformat(), 'texto': texto, 'total': None, 'unidade_texto': ''})
            continue
        cronograma.append({'data': dia.isoformat(), 'texto': texto, 'total': str(_numero_br(m.group(1))),
                           'unidade_texto': _chave(m.group(2))})
    if not cronograma:
        raise PlanilhaInvalida(f'{nome_arquivo}: cronograma sem datas.')
    datas = [c['data'] for c in cronograma]
    if len(set(datas)) != len(datas):
        avisos.append('Data repetida no cronograma.')

    for item in cronograma:
        item.update(escolher_coluna(item, colunas, unidade))

    return {'arquivo': nome_arquivo, 'aba': aba.title, 'grupo': grupo, 'grupo_titulo': grupo_titulo, 'produto': produto,
            'unidade': unidade, 'colunas': colunas, 'escolas': escolas, 'cronograma': cronograma, 'avisos': avisos}


def escolher_coluna(item, colunas, unidade):
    """{'coluna_escolhida', 'situacao', 'candidatos', 'motivo'}: 'automatica' ou 'pendente' (nunca adivinha)."""
    if item['total'] is None:
        return {'coluna_escolhida': None, 'situacao': 'pendente', 'candidatos': [],
                'motivo': 'O cronograma não informa o total desta data.'}
    total = Decimal(item['total'])
    exatas = [k for k, c in colunas.items() if abs(Decimal(c['soma']) - total) <= TOLERANCIA_EXATA]
    aproximadas = [k for k, c in colunas.items() if k not in exatas
                   and abs(Decimal(c['soma']) - total) <= TOLERANCIA_ARREDONDAMENTO]
    if len(exatas) == 1 and not aproximadas:
        escolhida = exatas[0]
        if colunas[escolhida]['fracionadas'] and unidade in UNIDADES_CONTADAS:
            return {'coluna_escolhida': None, 'situacao': 'pendente', 'candidatos': exatas,
                    'motivo': f'A coluna {escolhida} X soma o total, mas tem {colunas[escolhida]["fracionadas"]} quantidade(s) '
                              f'fracionada(s) para um produto contado em {unidade.lower()}: confirme o arredondamento.'}
        return {'coluna_escolhida': escolhida, 'situacao': 'automatica', 'candidatos': exatas,
                'motivo': f'Só a coluna {escolhida} X soma exatamente {total}.'}
    if len(exatas) > 1:
        motivo = f'Mais de uma coluna soma {total} ({", ".join(c + " X" for c in exatas)}).'
    elif exatas and aproximadas:
        motivo = f'A coluna {exatas[0]} X soma {total}, mas {", ".join(c + " X" for c in aproximadas)} também chega perto.'
    elif aproximadas:
        somas = ', '.join(f'{c} X = {colunas[c]["soma"]}' for c in aproximadas)
        motivo = f'Nenhuma coluna soma exatamente {total}; compatível só por arredondamento: {somas}.'
    else:
        somas = ', '.join(f'{k} X = {c["soma"]}' for k, c in colunas.items())
        motivo = f'Nenhuma coluna soma {total} ({somas}).'
    return {'coluna_escolhida': None, 'situacao': 'pendente', 'candidatos': exatas + aproximadas, 'motivo': motivo}


def linhas(lido, escolhas=None):
    """
    Plano normalizado: uma linha por (data, escola) com quantidade > 0 na coluna escolhida. `escolhas` = {data iso:
    multiplicador} decidido por uma pessoa para as datas pendentes. Datas ainda pendentes não geram linhas.
    """
    escolhas = escolhas or {}
    saida = []
    for item in lido['cronograma']:
        coluna = escolhas.get(item['data']) or item['coluna_escolhida']
        if coluna is None:
            continue
        for e in lido['escolas']:
            v = e['valores'].get(coluna)
            if v and Decimal(v['valor']) > 0:
                saida.append({'data': item['data'], 'escola': e['nome'], 'grupo': lido['grupo'], 'produto': lido['produto'],
                              'quantidade': v['valor'], 'exibido': v['exibido'], 'unidade': lido['unidade'],
                              'multiplicador': coluna, 'celula': v['celula'], 'arquivo': lido['arquivo'],
                              'escolha': 'pessoa' if item['data'] in escolhas else 'automatica'})
    return saida
