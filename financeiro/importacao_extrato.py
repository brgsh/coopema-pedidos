"""Review and commit bank statements using native identities and reconciliation records."""
import hashlib
import io
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from pedidos.perfis import pode
from . import extrato, leitura_extrato as leitura
from .models import Conta, IdentidadeExtrato, LinhaExtrato, LoteExtrato, ModeloExtrato, RevisaoExtrato


def modelo_excel():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    livro = Workbook()
    ws = livro.active
    ws.title = 'Movimentações'
    ws.append(['Data', 'Descrição', 'Valor (R$)', 'Identificador da transação', 'Saldo após a movimentação'])
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = 'A1:E1'
    for celula in ws[1]:
        celula.font = Font(bold=True, color='FFFFFF')
        celula.fill = PatternFill('solid', fgColor='23553D')
    for col, largura in zip('ABCDE', (16, 60, 20, 30, 30)):
        ws.column_dimensions[col].width = largura
    ws.column_dimensions['A'].number_format = 'DD/MM/YYYY'
    ws.column_dimensions['C'].number_format = '#,##0.00'
    ws.column_dimensions['D'].number_format = '@'
    ws.column_dimensions['E'].number_format = '#,##0.00'
    validacao = DataValidation(type='date', operator='between', formula1='DATE(1900,1,1)', formula2='DATE(2100,12,31)')
    validacao.errorTitle = 'Confira a data'
    validacao.error = 'Preencha uma data válida em DD/MM/AAAA.'
    validacao.showErrorMessage = True
    ws.add_data_validation(validacao)
    validacao.add('A2:A1048576')
    instrucoes = livro.create_sheet('Instruções')
    for row in [
        ['Modelo COOPEMA — preenchimento manual'],
        ['Preencha somente a aba Movimentações, uma linha por movimento.'],
        ['Data, descrição e valor são obrigatórios. Use datas DD/MM/AAAA.'],
        ['Crédito tem valor positivo. Débito tem valor negativo.'],
        ['Identificador é texto. Preserve zeros à esquerda. O saldo é opcional.'],
        ['Selecione a conta e informe saldos de conferência no assistente.'],
        ['Anexe o PDF de origem no assistente quando disponível.'],
        ['Os exemplos abaixo são inteiramente fictícios e ficam fora da importação.'],
        ['Data', 'Descrição', 'Valor (R$)', 'Identificador da transação'],
        [date(2026, 11, 1), 'CRÉDITO FICTÍCIO', 1500, '000001'],
        [date(2026, 11, 2), 'DÉBITO FICTÍCIO', -125.50, '000002'],
    ]:
        instrucoes.append(row)
    instrucoes.column_dimensions['A'].width = 95
    instrucoes.column_dimensions['B'].width = 35
    for row in (10, 11):
        instrucoes.cell(row, 1).number_format = 'DD/MM/YYYY'
        instrucoes.cell(row, 4).number_format = '@'
    livro.active = 0
    saida = io.BytesIO()
    livro.save(saida)
    return saida.getvalue()


def hash_estado(conta):
    linhas = list(LinhaExtrato.objects.filter(conta=conta).order_by('pk').values_list(
        'pk', 'data', 'descricao', 'valor', 'id_externo', 'movimento_id', 'ignorada', 'excluida_em', 'importacao_id'))
    aliases = list(IdentidadeExtrato.objects.filter(conta=conta).order_by('pk').values_list('identificador', 'linha_id', 'confiavel'))
    return hashlib.sha256(json.dumps([linhas, aliases, [conta.banco, conta.agencia, conta.numero, conta.digito, conta.ativa]], default=str).encode()).hexdigest()


def _comparar_conta(conta, meta, config):
    pendencias = []
    completo = bool(meta.get('agencia') and meta.get('conta') and conta.agencia and conta.numero)
    limpar = lambda s: ''.join(c for c in str(s) if c.isalnum()).lower()
    for origem, cadastro in ((meta.get('agencia'), conta.agencia), (meta.get('conta'), conta.numero + ('-' + conta.digito if conta.digito else ''))):
        if origem and cadastro and not any(c in str(origem) for c in '*•xX'):
            if limpar(origem) != limpar(cadastro):
                pendencias.append('Identificação da conta no arquivo diverge do cadastro. Corrija a conta ou escolha o arquivo correspondente.')
        elif origem:
            completo = False
    banco_arquivo = leitura.normal(meta.get('banco', ''))
    banco_cadastro = leitura.normal(conta.banco)
    banco_conferido = bool(banco_arquivo and banco_cadastro and banco_arquivo == banco_cadastro)
    if banco_arquivo == 'cresol' and 'cresol' in banco_cadastro:
        banco_conferido = True
    if banco_arquivo and banco_cadastro and not banco_conferido:
        if banco_arquivo.isdigit() == banco_cadastro.isdigit():
            pendencias.append('A identificação do banco no arquivo diverge do cadastro.')
    completo = completo and banco_conferido
    if not completo and not str(config.get('conferencia_conta', '')).strip():
        pendencias.append('Registre os elementos conferidos para confirmar manualmente a conta ausente ou mascarada.')
    return pendencias, 'automatica' if completo and not pendencias else 'manual'


def _identificador_confiavel(lote):
    return lote.formato == 'ofx' or (lote.origem != 'manual' and lote.configuracao.get('identificador_confiavel') is True)


def _revisar_linhas(lote, registros, config, usuario):
    decisoes = config.get('decisoes', {})
    candidatos_usados = set()
    ocorrencias = defaultdict(int)
    vistos_id = {}
    for r in registros:
        decisao = decisoes.get(str(r['numero']), {})
        if decisao:
            motivo = str(decisao.get('motivo', '')).strip()
            if not motivo:
                raise ValidationError('Informe o motivo de cada correção, exclusão ou decisão de duplicidade.')
            r['decisao'] = {**decisao, 'operador': usuario.pk}
            if decisao.get('excluir'):
                r.update(classe='excluida', motivo=motivo)
                continue
            if any(k in decisao for k in ('data', 'descricao', 'valor')):
                try:
                    r.update(data=str(leitura.data(decisao.get('data', r.get('data', '')), 'auto')),
                             descricao=str(decisao.get('descricao', r.get('descricao', ''))).strip(),
                             valor=str(extrato._decimal(decisao.get('valor', r.get('valor', '')))))
                    if not r['descricao'] or len(r['descricao']) > 300:
                        raise ValidationError('Use uma descrição com até 300 caracteres.')
                    r.update(classe='movimento', motivo='')
                except ValidationError as e:
                    r.update(classe='invalida', motivo=' '.join(e.messages))
        if r['classe'] != 'movimento':
            continue
        if abs(Decimal(r['valor'])) >= Decimal('1000000000000'):
            r.update(classe='invalida', motivo='Valor excede a capacidade do lançamento financeiro.')
            continue
        d, desc, valor = date.fromisoformat(r['data']), r['descricao'], Decimal(r['valor'])
        base = f'{d:%Y%m%d}|{valor}|{desc}'
        ocorrencias[base] += 1
        nativo = hashlib.sha1(f'{base}|{ocorrencias[base]}'.encode()).hexdigest()[:40]
        ident = r.get('identificador', '')
        if len(ident) > 200:
            r.update(classe='invalida', motivo='Identificador bancário excede 200 caracteres.')
            continue
        r['id_legado'] = ident if lote.formato == 'ofx' else nativo
        r['situacao'] = 'nova'
        r['candidatos'] = []
        confiavel = lote.formato == 'ofx' or (lote.origem != 'manual' and config.get('identificador_confiavel') is True)
        if ident and confiavel:
            conteudo = (r['data'], desc, valor)
            if ident in vistos_id:
                r.update(situacao='conflito', motivo='Identificador bancário repetido dentro deste arquivo. Confira cada ocorrência.')
                continue
            vistos_id[ident] = conteudo
            alias = IdentidadeExtrato.objects.filter(conta=lote.conta, identificador=ident).select_related('linha').first()
            banco = LinhaExtrato.objects.filter(conta=lote.conta, id_externo=ident).order_by('excluida_em', '-pk').first() if lote.formato == 'ofx' else None
            existente = alias.linha if alias else banco
            if existente and not extrato.corresponde_origem(existente, d, desc, valor):
                r.update(situacao='conflito', motivo='Identificador já utilizado com dados diferentes. Confira a origem antes de prosseguir.')
                continue
            if existente and not existente.excluida_em and (banco or alias.confiavel) and lote.origem != 'manual':
                r.update(situacao='repetida', linha_id=existente.pk, motivo='Identificador bancário já importado')
                continue
        criterio = Q(data=d, valor=valor, descricao=desc) | Q(origem_preservada__data=d, origem_preservada__valor=valor, origem_preservada__descricao=desc)
        candidatos = list(LinhaExtrato.objects.filter(criterio, conta=lote.conta).order_by('pk'))
        r['candidatos'] = [{'id': c.pk, 'descricao': c.descricao, 'data': str(c.data), 'valor': str(c.valor),
                            'conciliada': c.movimento_id is not None, 'ignorada': c.ignorada, 'excluida': c.excluida_em is not None} for c in candidatos]
        escolha = decisao.get('duplicidade')
        if escolha == 'existente':
            candidato = next((c for c in candidatos if str(c.pk) == str(decisao.get('linha_id'))), None)
            if candidato is None or candidato.pk in candidatos_usados:
                r.update(situacao='ambigua', motivo='Escolha uma linha correspondente que ainda não foi usada neste lote.')
            else:
                candidatos_usados.add(candidato.pk)
                r.update(situacao='reativar' if candidato.excluida_em else 'repetida', linha_id=candidato.pk,
                         motivo='Reimportação da linha retirada conferida pelo operador' if candidato.excluida_em else 'Correspondência conferida pelo operador')
        elif candidatos and escolha != 'nova':
            r.update(situacao='ambigua', motivo='Há movimento semelhante importado. Confira se é a mesma movimentação ou outra ocorrência legítima.')
        elif candidatos and escolha == 'nova' and not pode(usuario, 'financeiro.autorizar'):
            r.update(situacao='ambigua', motivo='A autorização de nova ocorrência semelhante exige o perfil de gestão financeira.')
    return registros


def _saldos(registros, meta, config):
    movimentos = [r for r in registros if r['classe'] == 'movimento']
    inicial = meta.get('saldo_inicial')
    fonte = 'documento' if inicial is not None else 'informado pelo operador'
    if inicial is None:
        inicial = config.get('saldo_inicial') or None
    final = config.get('saldo_final') or None
    diarios = meta.get('saldos_diarios', {})
    pendencias = []
    resultado = {'situacao': 'inconclusiva', 'fonte': fonte, 'tipo': config.get('saldo_tipo', 'contabil')}
    if not diarios and meta.get('saldo_inicial') is None and config.get('saldo_tipo', 'contabil') != 'contabil':
        resultado['motivo'] = 'O saldo disponível pode incluir limite ou bloqueios. Informe saldos contábeis comparáveis.'
        return resultado, pendencias
    if inicial is None or not (final is not None or diarios):
        resultado['motivo'] = 'Informe saldos inicial e final da mesma conta, moeda e período para conferir.'
        return resultado, pendencias
    saldo = extrato._decimal(inicial)
    por_data = defaultdict(lambda: Decimal('0'))
    for r in movimentos:
        por_data[r['data']] += Decimal(r['valor'])
    falhas = []
    for dia in sorted(set(por_data) | set(diarios)):
        saldo += por_data[dia]
        if dia in diarios and saldo != Decimal(diarios[dia]):
            falhas.append(dia)
    if final is not None and saldo != extrato._decimal(final):
        falhas.append('final')
    resultado.update(inicial=str(extrato._decimal(inicial)), calculado=str(saldo), final=final or (diarios[max(diarios)] if diarios else None),
                     datas_divergentes=falhas, situacao='divergente' if falhas else 'conferida')
    if falhas:
        pendencias.append('Saldos incompatíveis com as movimentações. Confira as linhas e os saldos de origem.')
    # Running balances use source order, independently from the displayed sort.
    anteriores = [r for r in movimentos if r.get('saldo')]
    if anteriores:
        acumulado = extrato._decimal(inicial)
        for r in movimentos:
            acumulado += Decimal(r['valor'])
            if r.get('saldo') and acumulado != Decimal(r['saldo']):
                pendencias.append('O saldo após uma movimentação diverge da ordem original das linhas.')
                break
    return resultado, pendencias


@transaction.atomic
def revisar(lote, config, usuario):
    if lote.confirmado_em:
        raise ValidationError('Este lote já foi confirmado. Consulte o resultado registrado.')
    rows, efetiva, meta = leitura.ler(lote.formato, bytes(lote.conteudo), config)
    efetiva.update({k: config[k] for k in ('decisoes', 'conferencia_conta', 'saldo_inicial', 'saldo_final', 'saldo_tipo', 'referencia_origem') if k in config})
    if lote.modelo_id:
        efetiva['modelo_versao'] = lote.modelo.versao
    chaves_parser = ('aba', 'cabecalho', 'colunas', 'separador', 'data_formato', 'decimal', 'leitor')
    if lote.revisao and any(efetiva.get(k) != lote.configuracao.get(k) for k in chaves_parser):
        efetiva.pop('decisoes', None)
    lote.origem = 'manual' if meta.get('manual') else 'banco'
    rows = _revisar_linhas(lote, rows, efetiva, usuario)
    pendencias, conferencia = _comparar_conta(lote.conta, meta, efetiva)
    saldo, falhas = _saldos(rows, meta, efetiva)
    pendencias += falhas
    if efetiva.get('modelos_ambiguos'):
        pendencias.append('Há mais de um modelo ativo compatível. Escolha e confira explicitamente o modelo.')
    movimentos = [r for r in rows if r['classe'] == 'movimento']
    contagem = defaultdict(int)
    for r in rows:
        contagem[r.get('situacao', r['classe'])] += 1
    if contagem['invalida'] or contagem['ambigua'] or contagem['conflito']:
        pendencias.append('Resolva todas as linhas inválidas, ambíguas e conflitantes antes de confirmar o lote integral.')
    if not movimentos:
        pendencias.append('O arquivo está sem movimentações válidas para conferir.')
    resumo = {
        'contagens': dict(contagem), 'entradas': str(sum((Decimal(r['valor']) for r in movimentos if Decimal(r['valor']) > 0), Decimal('0'))),
        'saidas': str(sum((-Decimal(r['valor']) for r in movimentos if Decimal(r['valor']) < 0), Decimal('0'))),
        'inicio': min((r['data'] for r in movimentos), default=None), 'fim': max((r['data'] for r in movimentos), default=None),
        'saldo': saldo, 'pendencias': pendencias, 'conferencia_conta': conferencia, 'estado_conta': hash_estado(lote.conta),
        'meta': meta, 'pode_confirmar': not pendencias,
    }
    lote.revisao += 1
    lote.configuracao, lote.linhas, lote.resumo = efetiva, rows, resumo
    lote._history_user = usuario
    lote.save()
    RevisaoExtrato.objects.create(lote=lote, numero=lote.revisao, operador=usuario,
                                 configuracao=efetiva, linhas=rows, resumo=resumo)
    return lote


def _tem_retiradas(lote):
    ids = [r['linha_id'] for r in lote.linhas if r.get('linha_id')]
    return LinhaExtrato.objects.filter(pk__in=ids, excluida_em__isnull=False).exists()


@transaction.atomic
def criar(conta, arquivo, usuario, pdf_origem=None, *, referencia_origem=''):
    nome, formato, conteudo = leitura.upload(arquivo)
    sha = hashlib.sha256(conteudo).hexdigest()
    anterior = LoteExtrato.objects.filter(conta=conta, sha256=sha, confirmado_em__isnull=False).order_by('-confirmado_em').first()
    if anterior and not _tem_retiradas(anterior):
        return anterior
    pdf_nome, pdf = '', None
    if pdf_origem:
        pdf_nome, _, pdf = leitura.upload(pdf_origem, pdf=True)
    rows, config, meta = leitura.ler(formato, conteudo, {})
    modelos = list(ModeloExtrato.objects.filter(ativo=True, formato=formato, estrutura=meta['estrutura']))
    banco = conta.banco or meta.get('banco', '')
    modelos = [m for m in modelos if not m.banco or leitura.normal(m.banco) == leitura.normal(banco)]
    lote = LoteExtrato.objects.create(conta=conta, operador=usuario, nome_arquivo=nome, conteudo=conteudo,
              sha256=sha, pdf_origem=pdf, nome_pdf=pdf_nome, formato=formato,
              modelo=modelos[0] if len(modelos) == 1 else None)
    lote._history_user = usuario
    if len(modelos) == 1:
        config = {**modelos[0].configuracao}
    if len(modelos) > 1:
        config['modelos_ambiguos'] = True
    referencia_origem = str(referencia_origem).strip()
    if len(referencia_origem) > 2000:
        raise ValidationError('Use uma referência de origem com até 2.000 caracteres.')
    if referencia_origem:
        config['referencia_origem'] = referencia_origem
    lote = revisar(lote, config, usuario)
    return lote


@transaction.atomic
def confirmar(lote, revisao, usuario):
    lote = LoteExtrato.objects.select_for_update().select_related('conta').get(pk=lote.pk)
    if lote.confirmado_em:
        return lote, False
    existente = LoteExtrato.objects.filter(conta=lote.conta, sha256=lote.sha256, confirmado_em__isnull=False).order_by('-confirmado_em').first()
    if existente and not _tem_retiradas(existente):
        return existente, False
    if lote.revisao != revisao:
        raise ValidationError('A prévia foi atualizada. Confira a revisão atual antes de confirmar.')
    if not lote.conta.ativa or lote.conta.tipo != Conta.BANCO:
        raise ValidationError('Selecione uma conta bancária ativa.')
    if lote.resumo['estado_conta'] != hash_estado(lote.conta):
        revisar(lote, lote.configuracao, usuario)
        return lote, True
    if any(r.get('candidatos') and r.get('decisao', {}).get('duplicidade') == 'nova' for r in lote.linhas) and not pode(usuario, 'financeiro.autorizar'):
        raise PermissionDenied
    if not lote.resumo['pode_confirmar']:
        raise ValidationError('Resolva as pendências da prévia antes de confirmar.')
    novas = repetidas = 0
    for r in lote.linhas:
        if r['classe'] != 'movimento':
            continue
        if r['situacao'] == 'repetida':
            linha = LinhaExtrato.objects.get(pk=r['linha_id'], conta=lote.conta)
            repetidas += 1
        else:
            ident = r['id_legado']
            if LinhaExtrato.objects.filter(conta=lote.conta, id_externo=ident, excluida_em__isnull=True).exists():
                ident = 'assistente:' + str(lote.pk) + ':' + str(r['numero'])
            anterior_id = r.get('linha_id') if r['situacao'] == 'reativar' else None
            linha = LinhaExtrato(conta=lote.conta, data=r['data'], descricao=r['descricao'], valor=Decimal(r['valor']),
                                  id_externo=ident, importacao=lote, reimportada_de_id=anterior_id)
            linha._history_user = usuario
            linha.save()
            r['linha_id'] = linha.pk
            novas += 1
        if r.get('identificador') and _identificador_confiavel(lote):
            alias, created = IdentidadeExtrato.objects.get_or_create(conta=lote.conta, identificador=r['identificador'],
                           defaults={'linha': linha, 'confiavel': lote.origem != 'manual'})
            if not created and alias.linha_id != linha.pk and linha.reimportada_de_id == alias.linha_id:
                alias.linha = linha
                alias.save(update_fields=['linha'])
            if not created and alias.linha_id != linha.pk:
                raise ValidationError('O identificador passou a pertencer a outra movimentação. Confira a prévia.')
            if not alias.confiavel and lote.origem != 'manual':
                alias.confiavel = True
                alias.save(update_fields=['confiavel'])
    lote.confirmado_em, lote.confirmado_por = timezone.now(), usuario
    lote.resumo = {**lote.resumo, 'resultado': {'novas': novas, 'repetidas': repetidas}}
    lote._history_user = usuario
    lote.save()
    return lote, False
