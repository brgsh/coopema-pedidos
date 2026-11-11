"""Local file inspection, configurable tabular reading and the validated Cresol PDF layout."""
import csv
import hashlib
import io
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal
from zipfile import BadZipFile, ZipFile

from django.core.exceptions import ValidationError

from . import extrato

MAX_BYTES = 10 * 1024 * 1024
MAX_LINHAS = 10000
CAMPOS = ('data', 'descricao', 'valor', 'credito', 'debito', 'identificador', 'saldo')


def texto(v):
    return '' if v is None else str(v).strip()


def normal(v):
    return ''.join(c for c in unicodedata.normalize('NFKD', texto(v).lower()) if not unicodedata.combining(c))


def upload(arquivo, pdf=False):
    if not arquivo or arquivo.size > MAX_BYTES:
        raise ValidationError('Escolha um arquivo de até 10 MB.')
    nome = arquivo.name.rsplit('/', 1)[-1][:255]
    conteudo = arquivo.read(MAX_BYTES + 1)
    if not conteudo or len(conteudo) > MAX_BYTES:
        raise ValidationError('Escolha um arquivo preenchido de até 10 MB.')
    inicio = conteudo.lstrip(b'\xef\xbb\xbf \t\r\n')
    if inicio.startswith(b'%PDF-'):
        return nome, 'pdf', conteudo
    if pdf:
        raise ValidationError('O conteúdo do arquivo não corresponde a um PDF.')
    if inicio.startswith(b'PK'):
        try:
            with ZipFile(io.BytesIO(conteudo)) as z:
                nomes = set(z.namelist())
                if not {'[Content_Types].xml', 'xl/workbook.xml'} <= nomes or 'xl/vbaProject.bin' in nomes:
                    raise ValidationError('Envie uma planilha Excel (.xlsx) com dados de movimentação.')
        except BadZipFile:
            raise ValidationError('O conteúdo compactado está incompleto ou inválido.')
        return nome, 'xlsx', conteudo
    if b'<OFX' in inicio[:4096].upper():
        return nome, 'ofx', conteudo
    if b'\x00' in conteudo or inicio.startswith((b'<', b'\xd0\xcf\x11\xe0')):
        raise ValidationError('Conteúdo sem leitor habilitado. Use OFX, CSV, XLSX ou PDF Cresol com texto.')
    try:
        try:
            texto_csv = conteudo.decode('utf-8-sig')
        except UnicodeDecodeError:
            texto_csv = conteudo.decode('cp1252')
    except UnicodeDecodeError:
        raise ValidationError('O conteúdo do arquivo não corresponde a um formato aceito.')
    if not any(sep in texto_csv for sep in (';', ',', '\t', '|')):
        raise ValidationError('O texto precisa conter uma tabela CSV com colunas separadas.')
    return nome, 'csv', conteudo


def tabela(formato, conteudo, config):
    abas = []
    if formato == 'csv':
        try:
            fonte = conteudo.decode('utf-8-sig')
        except UnicodeDecodeError:
            fonte = conteudo.decode('cp1252')
        separador = config.get('separador')
        if separador not in (';', ',', '\t', '|', None, ''):
            raise ValidationError('Separador de colunas inválido.')
        if not separador:
            try:
                separador = csv.Sniffer().sniff(fonte[:10000], delimiters=';,\t|').delimiter
            except csv.Error:
                separador = ';'
        linhas = list(csv.reader(io.StringIO(fonte), delimiter=separador))
    else:
        from openpyxl import load_workbook
        try:
            with ZipFile(io.BytesIO(conteudo)) as z:
                if sum(f.file_size for f in z.infolist()) > 60 * 1024 * 1024:
                    raise ValidationError('A planilha expandida ultrapassa 60 MB.')
            livro = load_workbook(io.BytesIO(conteudo), read_only=True, data_only=False)
        except (BadZipFile, KeyError, OSError, ValueError):
            raise ValidationError('A planilha Excel está inválida ou incompleta.')
        try:
            abas = livro.sheetnames
            aba = config.get('aba') or ('Movimentações' if 'Movimentações' in abas and 'Instruções' in abas else abas[0])
            if aba not in abas:
                raise ValidationError('Escolha uma aba existente.')
            folha = livro[aba]
            if folha.max_row > MAX_LINHAS + 100 or folha.max_column > 100:
                raise ValidationError('A planilha ultrapassa 10.000 movimentos ou 100 colunas.')
            linhas = [list(row) for row in folha.iter_rows(values_only=True)]
            config = {**config, 'aba': aba}
        finally:
            livro.close()
        separador = ''
    if len(linhas) > MAX_LINHAS + 100 or any(len(l) > 100 for l in linhas):
        raise ValidationError('O arquivo ultrapassa 10.000 movimentos ou 100 colunas.')
    if not linhas:
        raise ValidationError('O arquivo está vazio.')
    cab = config.get('cabecalho')
    if cab is None:
        cab = next((i + 1 for i, row in enumerate(linhas) if extrato._mapear(row)['data'] is not None and any(extrato._mapear(row)[k] is not None for k in ('valor', 'credito', 'debito'))), 1)
    try:
        cab = int(cab)
    except (TypeError, ValueError):
        raise ValidationError('Informe a linha do cabeçalho.')
    if not 1 <= cab <= len(linhas):
        raise ValidationError('Linha de cabeçalho fora do arquivo.')
    cabecalho = linhas[cab - 1]
    mapa = config.get('colunas')
    if mapa is None:
        mapa = extrato._mapear(cabecalho)
        mapa['identificador'] = next((i for i, x in enumerate(cabecalho) if 'identificador' in normal(x) or normal(x) in ('fitid', 'id transacao')), None)
        mapa['saldo'] = next((i for i, x in enumerate(cabecalho) if 'saldo' in normal(x)), None)
    mapa = {k: mapa.get(k) for k in CAMPOS}
    for valor in mapa.values():
        if valor is not None and (type(valor) is not int or not 0 <= valor < len(cabecalho)):
            raise ValidationError('Selecione colunas válidas do cabeçalho.')
    efetiva = {**config, 'cabecalho': cab, 'colunas': mapa, 'separador': separador,
               'data_formato': config.get('data_formato', 'auto'), 'decimal': config.get('decimal', 'auto')}
    assinatura = hashlib.sha256('|'.join(normal(x) for x in cabecalho).encode()).hexdigest()
    return linhas, efetiva, {'abas': abas, 'cabecalho': [texto(x) for x in cabecalho], 'estrutura': assinatura,
                            'manual': abas[:2] == ['Movimentações', 'Instruções']}


def dinheiro(v, modo):
    if isinstance(v, (int, float, Decimal)):
        return extrato._decimal(str(v))
    s = texto(v)
    if s.startswith('='):
        raise ValidationError('Substitua a fórmula pelo valor da movimentação.')
    if modo == 'ponto':
        s = s.replace(',', '')
    elif modo == 'virgula':
        s = s.replace('.', '')
    return extrato._decimal(s)


def data(v, formato):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if formato == 'auto':
        return extrato._data(v)
    try:
        return datetime.strptime(texto(v), {'dmy': '%d/%m/%Y', 'mdy': '%m/%d/%Y', 'ymd': '%Y-%m-%d'}[formato]).date()
    except (KeyError, ValueError):
        raise ValidationError('Data incompatível com o formato escolhido.')


def ler_tabela(formato, conteudo, config):
    tabela_bruta, config, meta = tabela(formato, conteudo, config)
    mapa = config['colunas']
    registros = []
    for n, row in enumerate(tabela_bruta, 1):
        registro = {'numero': n, 'pagina': None, 'original': [texto(x) for x in row], 'classe': 'excluida', 'motivo': ''}
        if n <= config['cabecalho']:
            registro['motivo'] = 'Cabeçalho ou identificação do documento'
        elif not any(texto(x) for x in row):
            registro['motivo'] = 'Linha vazia'
        else:
            get = lambda k: row[mapa[k]] if mapa[k] is not None and mapa[k] < len(row) else None
            texto_linha = normal(' '.join(texto(x) for x in row))
            if not texto(get('data')) and re.match(r'^(saldo|total|pagina|periodo)\b', texto_linha):
                registro['motivo'] = 'Saldo, total ou rodapé'
            else:
                try:
                    if mapa['data'] is None or not (mapa['valor'] is not None or mapa['credito'] is not None or mapa['debito'] is not None):
                        raise ValidationError('Mapeie data e valor, ou crédito e débito.')
                    if not texto(get('descricao')):
                        raise ValidationError('Informe a descrição da movimentação.')
                    if texto(get('valor')):
                        valor = dinheiro(get('valor'), config['decimal'])
                    else:
                        if not texto(get('credito')) and not texto(get('debito')):
                            raise ValidationError('Informe o valor da movimentação.')
                        credito = dinheiro(get('credito'), config['decimal']) if texto(get('credito')) else Decimal('0')
                        debito = dinheiro(get('debito'), config['decimal']) if texto(get('debito')) else Decimal('0')
                        if credito and debito:
                            raise ValidationError('Há crédito e débito na mesma linha. Confira os valores.')
                        valor = abs(credito) - abs(debito)
                    if len(texto(get('descricao'))) > 300:
                        raise ValidationError('A descrição ultrapassa 300 caracteres. Corrija a prévia preservando a origem.')
                    registro.update(classe='movimento', data=str(data(get('data'), config['data_formato'])),
                                    descricao=texto(get('descricao')), valor=str(valor), identificador=texto(get('identificador')),
                                    saldo=str(dinheiro(get('saldo'), config['decimal'])) if texto(get('saldo')) else '')
                except ValidationError as e:
                    registro.update(classe='invalida', motivo=' '.join(e.messages))
        registros.append(registro)
    return registros, config, meta


def ler_pdf(conteudo):
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(conteudo))
        if reader.is_encrypted or not 1 <= len(reader.pages) <= 100:
            raise ValidationError('Use um PDF legível, sem senha, com até 100 páginas.')
        paginas = [p.extract_text(extraction_mode='layout') for p in reader.pages]
    except ValidationError:
        raise
    except Exception:
        raise ValidationError('Não foi possível ler o PDF. Use a planilha de preenchimento manual.')
    if any(not t.strip() for t in paginas):
        raise ValidationError('Há página sem texto legível. O OCR permanece pendente. Use a planilha Excel e anexe o PDF de origem.')
    completo = '\n'.join(paginas)
    if not all(x in completo for x in ('Lançamentos', 'Saldo do Dia:', 'Saldo Anterior:', 'Consulta Posição consolidada')):
        raise ValidationError('Este PDF tem um layout ainda não comprovado. Use a planilha Excel.')
    registros = []
    saldos = {}
    saldo_anterior = None
    conta = re.search(r'Agência\s+(\S+)\s+Conta\s+(\S+)', completo)
    saldo_re = re.compile(r'^\s*(\d{2}/\d{2}/\d{4})\s+Saldo do Dia:\s*([+-])\s*R\$\s*([\d.,]+)\s*$')
    movimento_re = re.compile(r'^\s*(\d{2}/\d{2}/\d{4})\s+(.+?)\s+([+-])\s*R\$\s*([\d.,]+)\s*$')
    for pn, page in enumerate(paginas, 1):
        numeracao = re.search(r'Página\s+(\d+)\s+de\s+(\d+)', page)
        if not numeracao or int(numeracao[1]) != pn or int(numeracao[2]) != len(paginas):
            raise ValidationError('Numeração das páginas inconsistente. Confira a integridade do PDF.')
        anterior = None
        em_tabela = False
        for no, linha in enumerate(page.splitlines(), 1):
            if not linha.strip():
                continue
            r = {'numero': len(registros) + 1, 'pagina': pn, 'linha_pagina': no, 'original': [linha.strip()], 'classe': 'excluida', 'motivo': 'Identificação, saldo ou rodapé'}
            m = saldo_re.match(linha)
            if m:
                d = str(extrato._data(m[1])); s = extrato._decimal(m[3]) * (1 if m[2] == '+' else -1)
                if d in saldos and saldos[d] != str(s):
                    raise ValidationError('O PDF contém saldos diferentes para o mesmo dia. Confira o documento.')
                saldos[d] = str(s)
                anterior = None
            elif 'Saldo Anterior:' in linha:
                m = re.search(r'([+-])\s*R\$\s*([\d.,]+)', linha)
                if not m:
                    raise ValidationError('Saldo anterior ilegível no PDF.')
                saldo_anterior = str(extrato._decimal(m[2]) * (1 if m[1] == '+' else -1))
                anterior = None
            elif movimento_re.match(linha):
                m = movimento_re.match(linha)
                r.update(classe='movimento', motivo='', data=str(extrato._data(m[1])), descricao=m[2].strip(),
                         valor=str(extrato._decimal(m[4]) * (1 if m[3] == '+' else -1)), identificador='', saldo='')
                anterior = r
            elif re.match(r'^\s*\d{2}/\d{2}/\d{4}', linha):
                r.update(classe='invalida', motivo='Linha datada sem valor legível. Confira a página.')
                anterior = None
            elif anterior and re.match(r'^\s{10,}\S', linha) and not any(x in linha for x in ('Saldo', 'Consulta', 'Página', 'Periodo')):
                anterior['descricao'] += ' ' + linha.strip()
                anterior['original'].append(linha.strip())
                continue
            else:
                if linha.strip() == 'Lançamentos':
                    em_tabela = True
                elif 'Consulta Posição consolidada' in linha:
                    em_tabela = False
                elif em_tabela:
                    r.update(classe='invalida', motivo='Linha do quadro sem classificação confiável. Confira a página e a origem.')
                anterior = None
            registros.append(r)
    paginas_com_movimento = {r['pagina'] for r in registros if r['classe'] == 'movimento'}
    if paginas_com_movimento != set(range(1, len(paginas) + 1)):
        raise ValidationError('Há página sem movimentações extraíveis neste layout. Confira o PDF e use a planilha Excel para a leitura inconclusiva.')
    return registros, {'leitor': 'cresol_pdf_v1'}, {'paginas': len(paginas), 'estrutura': 'cresol_pdf_v1',
           'manual': False, 'banco': 'Cresol', 'agencia': conta[1] if conta else '', 'conta': conta[2] if conta else '',
           'saldo_inicial': saldo_anterior, 'saldos_diarios': saldos}


def ler(formato, conteudo, config):
    if formato in ('csv', 'xlsx'):
        return ler_tabela(formato, conteudo, config)
    if formato == 'pdf':
        return ler_pdf(conteudo)
    linhas = extrato.ler_ofx(conteudo)
    fonte = extrato._texto_ofx(conteudo)
    campo = lambda tag: (re.search(r'<'+tag+r'>\s*([^<\r\n]+)', fonte, re.I) or [None, ''])[1].strip()
    rows = [dict(numero=i, pagina=None, original=[str(d), desc, str(v), ident], classe='movimento', motivo='',
                 data=str(d), descricao=desc, valor=str(v), identificador=ident, saldo='') for i, (d, desc, v, ident) in enumerate(linhas, 1)]
    return rows, {'leitor': 'ofx'}, {'estrutura': 'ofx', 'manual': False, 'banco': campo('BANKID'),
            'agencia': campo('BRANCHID'), 'conta': campo('ACCTID')}
