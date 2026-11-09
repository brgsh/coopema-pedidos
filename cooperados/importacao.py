"""
Importação de cooperados por planilha (Excel .xlsx ou CSV).

Só a coluna NOME é obrigatória. Tudo ou nada: com qualquer erro, nada é gravado.
Pode rodar mais de uma vez: quem já existe (mesmo CPF ou, sem CPF, mesmo nome) é mantido como está.
"""

import csv
import io
from datetime import date, datetime

from django.core.exceptions import ValidationError
from django.db import transaction
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill

from pedidos.servicos import sem_acento

from .models import Cooperado, UnidadeProdutiva, VinculoUnidade, cpf_valido, so_digitos

# Coluna → (campo, descrição para a aba de instruções). A ordem é a da planilha modelo.
COLUNAS = {
    'NOME': ('nome', 'Nome completo (obrigatório).'),
    'CPF': ('cpf', 'Com ou sem pontuação.'),
    'MATRICULA': ('matricula', 'Nº de matrícula na COOPEMA.'),
    'CODIGO_MS2': ('codigo_ms2', 'Código do cooperado no MS2, se houver.'),
    'TELEFONE': ('telefone', 'Com DDD, para o WhatsApp.'),
    'EMAIL': ('email', ''),
    'NASCIMENTO': ('nascimento', 'Data (dd/mm/aaaa).'),
    'ADMISSAO': ('admissao', 'Data de admissão na cooperativa (dd/mm/aaaa).'),
    'ENDERECO': ('endereco', ''),
    'UNIDADE': ('unidade', 'Nome da unidade familiar (ex.: Família Silva). Quem tiver o mesmo nome ou a mesma '
                           'CAF fica na mesma unidade.'),
    'CAF': ('caf', 'Nº da CAF da unidade familiar.'),
    'CAF_VALIDADE': ('caf_validade', 'Data (dd/mm/aaaa).'),
    'OBSERVACOES': ('observacoes', ''),
}
# Outros títulos aceitos, já sem acento e com _ no lugar de espaço.
SINONIMOS = {'NOME_COMPLETO': 'NOME', 'CELULAR': 'TELEFONE', 'WHATSAPP': 'TELEFONE', 'E_MAIL': 'EMAIL',
             'DATA_DE_NASCIMENTO': 'NASCIMENTO', 'DATA_DE_ADMISSAO': 'ADMISSAO', 'UNIDADE_PRODUTIVA': 'UNIDADE',
             'FAMILIA': 'UNIDADE', 'VALIDADE_CAF': 'CAF_VALIDADE', 'VALIDADE_DA_CAF': 'CAF_VALIDADE',
             'MS2': 'CODIGO_MS2'}
CAMPOS_DATA = {'nascimento', 'admissao', 'caf_validade'}


def _chave_coluna(titulo):
    """'Data de nascimento' → 'NASCIMENTO'; 'Matrícula' → 'MATRICULA'."""
    titulo = sem_acento(' '.join(str(titulo or '').split()).upper()).replace(' ', '_').replace('-', '_')
    return SINONIMOS.get(titulo, titulo)


def _linhas_xlsx(arquivo):
    planilha = load_workbook(arquivo, read_only=True, data_only=True).worksheets[0]
    yield from planilha.iter_rows(values_only=True)


def _linhas_csv(arquivo):
    bruto = arquivo.read()
    try:
        texto = bruto.decode('utf-8-sig')
    except UnicodeDecodeError:
        texto = bruto.decode('latin-1')  # CSV salvo pelo Excel em português
    try:
        dialeto = csv.Sniffer().sniff(texto[:4096], delimiters=';,\t')
    except csv.Error:
        dialeto = csv.excel
    yield from csv.reader(io.StringIO(texto), dialeto)


def _data(valor):
    if valor in (None, ''):
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    texto = str(valor).strip()
    for formato in ('%d/%m/%Y', '%d/%m/%y', '%Y-%m-%d'):
        try:
            return datetime.strptime(texto, formato).date()
        except ValueError:
            pass
    raise ValueError(texto)


def _texto(valor):
    if valor is None:
        return ''
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)  # CPF ou telefone digitado como número no Excel
    return ' '.join(str(valor).split())


def ler_planilha(arquivo):
    """Lista de dicts {campo: valor} (uma por linha com nome), já validada. Erros → ValidationError."""
    nome = arquivo.name.lower()
    if nome.endswith('.xlsx'):
        try:
            linhas = list(_linhas_xlsx(arquivo))
        except Exception:
            raise ValidationError('Não foi possível ler a planilha. Envie um arquivo .xlsx do Excel.')
    elif nome.endswith(('.csv', '.txt', '.tsv')):
        linhas = list(_linhas_csv(arquivo))
    else:
        raise ValidationError('Envie a planilha em Excel (.xlsx) ou CSV.')

    linhas = [l for l in linhas if any(_texto(v) for v in l)]
    if not linhas:
        raise ValidationError('A planilha está vazia.')
    titulos = [_chave_coluna(t) for t in linhas[0]]
    if 'NOME' not in titulos:
        raise ValidationError('Não achei a coluna NOME na primeira linha da planilha.')

    erros, registros, cpfs = [], [], {}
    for numero, linha in enumerate(linhas[1:], start=2):
        bruto = {COLUNAS[t][0]: v for t, v in zip(titulos, linha) if t in COLUNAS}
        registro = {campo: _texto(bruto.get(campo)) for campo, _ in COLUNAS.values() if campo not in CAMPOS_DATA}
        if not registro['nome']:
            erros.append(f'Linha {numero}: falta o nome.')
            continue
        for campo in CAMPOS_DATA:
            try:
                registro[campo] = _data(bruto.get(campo))
            except ValueError as erro:
                erros.append(f'Linha {numero} ({registro["nome"]}): data inválida "{erro}". Use dd/mm/aaaa.')
        cpf = so_digitos(registro['cpf'])
        if cpf and len(cpf) < 11:
            cpf = cpf.zfill(11)  # o Excel come os zeros do início quando o CPF vira número
        if cpf and not cpf_valido(cpf):
            erros.append(f'Linha {numero} ({registro["nome"]}): CPF inválido "{registro["cpf"]}".')
        elif cpf in cpfs:
            erros.append(f'Linha {numero} ({registro["nome"]}): CPF repetido na linha {cpfs[cpf]}.')
        elif cpf:
            cpfs[cpf] = numero
        registro['cpf'] = cpf
        registro['email'] = registro['email'].lower()
        registro['caf'] = registro['caf'].upper()
        registro['linha'] = numero
        registros.append(registro)

    if erros:
        raise ValidationError(erros)
    return registros


def _unidade(registro, criadas):
    """A unidade do cooperado (procura pela CAF, depois pelo nome; cria se não houver), ou None."""
    caf, nome = registro['caf'], registro['unidade']
    if not caf and not nome:
        return None, False
    unidade = None
    if caf:
        unidade = UnidadeProdutiva.objects.filter(caf_numero=caf).first()
    if unidade is None and nome:
        unidade = UnidadeProdutiva.objects.filter(nome__iexact=nome).first()
        if unidade is not None and caf and unidade.caf_numero and unidade.caf_numero != caf:
            raise ValidationError(f'Linha {registro["linha"]}: a unidade "{nome}" já tem outra CAF '
                                  f'({unidade.caf_numero}).')
    if unidade is None:
        unidade = UnidadeProdutiva.objects.create(nome=nome or f'Família {registro["nome"].split()[-1]}',
                                                  caf_numero=caf, caf_validade=registro['caf_validade'])
        criadas.append(unidade)
        return unidade, True
    # Unidade que já existia: só completa o que estiver em branco.
    alterada = False
    if caf and not unidade.caf_numero:
        unidade.caf_numero, alterada = caf, True
    if registro['caf_validade'] and not unidade.caf_validade:
        unidade.caf_validade, alterada = registro['caf_validade'], True
    if alterada:
        unidade.save()
    return unidade, False


def importar(arquivo):
    """Grava os cooperados da planilha. Retorna (criados, ignorados, unidades_criadas)."""
    registros = ler_planilha(arquivo)
    criados, ignorados, unidades = [], [], []
    with transaction.atomic():
        for registro in registros:
            if registro['cpf']:
                existe = Cooperado.objects.filter(cpf=registro['cpf']).exists()
            else:
                existe = Cooperado.objects.filter(nome__iexact=registro['nome']).exists()
            if existe:
                ignorados.append(registro['nome'])
                continue
            cooperado = Cooperado.objects.create(**{
                campo: registro[campo] for campo in ('nome', 'cpf', 'matricula', 'codigo_ms2', 'telefone', 'email',
                                                     'nascimento', 'admissao', 'endereco', 'observacoes')
            })
            unidade, nova = _unidade(registro, unidades)
            if unidade is not None:
                VinculoUnidade.objects.create(cooperado=cooperado, unidade=unidade,
                                              papel=VinculoUnidade.TITULAR if nova else VinculoUnidade.MEMBRO)
            criados.append(cooperado)
    return criados, ignorados, unidades


def planilha_modelo():
    """Planilha .xlsx em branco com as colunas e uma aba de instruções."""
    livro = Workbook()
    aba = livro.active
    aba.title = 'Cooperados'
    aba.append(list(COLUNAS))
    for celula in aba[1]:
        celula.font = Font(bold=True, color='FFFFFF')
        celula.fill = PatternFill('solid', fgColor='5C3A1E')
        aba.column_dimensions[celula.column_letter].width = 28 if celula.value in ('NOME', 'UNIDADE', 'ENDERECO') else 16
    aba.freeze_panes = 'A2'

    ajuda = livro.create_sheet('Instruções')
    ajuda.append(['Coluna', 'O que preencher'])
    for celula in ajuda[1]:
        celula.font = Font(bold=True)
    for coluna, (_, descricao) in COLUNAS.items():
        ajuda.append([coluna, descricao])
    ajuda.append([])
    ajuda.append(['', 'Só NOME é obrigatório. As outras colunas podem ficar em branco ou ser apagadas.'])
    ajuda.append(['', 'Quem já está cadastrado (mesmo CPF ou, sem CPF, mesmo nome) não é alterado.'])
    ajuda.column_dimensions['A'].width = 16
    ajuda.column_dimensions['B'].width = 100

    saida = io.BytesIO()
    livro.save(saida)
    return saida.getvalue()


def diagnosticar(arquivo):
    """Read-only preview using the exact native parser; existing data never overwritten."""
    registros=ler_planilha(arquivo);resultado=[]
    for r in registros:
        qs=Cooperado.objects.filter(cpf=r['cpf']) if r['cpf'] else Cooperado.objects.filter(nome__iexact=r['nome'])
        antigo=qs.first();diff=[]
        if antigo:
            for campo in ('nome','cpf','matricula','codigo_ms2','telefone','email','nascimento','admissao','endereco','observacoes'):
                atual=getattr(antigo,campo);novo=r[campo]
                if novo not in ('',None) and novo!=atual:diff.append({'campo':campo,'cadastrado':str(atual or ''),'planilha':str(novo)})
        resultado.append({'linha':r['linha'],'nome':r['nome'],'efeito':'manter existente' if antigo else 'criar cooperado','divergencias':diff})
    return resultado
