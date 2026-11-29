"""
Importação em lote das planilhas ORIGINAIS da SMED (uma por grupo × produto) para a programação (Entrega/ItemEntrega).

Fluxo: receber (arquivo guardado como veio + SHA-256) → ler (recibos.smed) → decidir datas pendentes (pessoa) →
planejar (prévia: linhas, pendências, diferenças por data e escola) → aplicar (aprovação explícita, auditada).
Nada é gravado na programação antes de aplicar. Recibo já emitido nunca muda.
"""

import hashlib
import io
import zipfile
from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import PurePosixPath

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import F as models_F
from django.utils import timezone

from . import importacao as imp
from . import smed
from .models import (DecisaoColuna, Entrega, Escola, Importacao, ItemEntrega, LoteSmed, Modalidade, NomeProduto, Recibo,
                     VinculoModalidade, normalizar)

MAX_ARQUIVOS, MAX_ARQUIVO, MAX_TOTAL, MAX_RAZAO = 80, 8 * 1024 * 1024, 60 * 1024 * 1024, 60
UNIDADES = {'KG': 'KG', 'QUILO': 'KG', 'QUILOS': 'KG', 'UNIDADE': 'UN', 'UNIDADES': 'UN', 'UN': 'UN',
            'MOLHO': 'MOLHO', 'MOLHOS': 'MOLHO', 'MACO': 'MACO', 'MACOS': 'MACO'}


# ─── Recebimento ─────────────────────────────────────────────────────────────

def _expandir(arquivos):
    """[(nome, bytes)] com ZIPs abertos com segurança: só .xlsx no nível que vier, sem caminhos, sem zip dentro de zip,
    com limites de quantidade, tamanho e taxa de compressão. Devolve (planilhas, avisos)."""
    saida, avisos, total = [], [], 0
    for nome, conteudo in arquivos:
        base = PurePosixPath(nome.replace('\\', '/')).name
        if base.lower().endswith('.zip'):
            try:
                pacote = zipfile.ZipFile(io.BytesIO(conteudo))
            except zipfile.BadZipFile:
                raise ValidationError(f'{base}: ZIP inválido.')
            for info in pacote.infolist():
                if info.is_dir():
                    continue
                interno = PurePosixPath(info.filename.replace('\\', '/'))
                if not interno.name.lower().endswith('.xlsx') or interno.name.startswith(('~$', '.')):
                    avisos.append(f'{base}: "{info.filename}" ignorado (só planilhas .xlsx).')
                    continue
                if info.file_size > MAX_ARQUIVO or (info.compress_size and info.file_size / info.compress_size > MAX_RAZAO):
                    raise ValidationError(f'{base}: "{info.filename}" grande demais ou compressão suspeita.')
                total += info.file_size
                if total > MAX_TOTAL:
                    raise ValidationError(f'{base}: conteúdo total passa de {MAX_TOTAL // 1024 // 1024} MB.')
                saida.append((f'{interno.parent.name + "/" if interno.parent.name else ""}{interno.name}',
                              pacote.read(info)))
        elif base.lower().endswith('.xlsx'):
            if len(conteudo) > MAX_ARQUIVO:
                raise ValidationError(f'{base}: arquivo grande demais.')
            total += len(conteudo)
            saida.append((base, conteudo))
        else:
            avisos.append(f'"{base}" ignorado (envie .xlsx ou .zip).')
    if len(saida) > MAX_ARQUIVOS:
        raise ValidationError(f'São {len(saida)} planilhas: o limite por lote é {MAX_ARQUIVOS}.')
    if not saida:
        raise ValidationError('Nenhuma planilha .xlsx recebida.')
    return saida, avisos


def _competencia(dia):
    return date(dia.year, dia.month, 1)


def receber_lote(rede, competencia, arquivos, usuario, descricao=''):
    """
    Guarda cada planilha (original intocado) e a leitura dela. Arquivo idêntico a um já recebido não é duplicado
    (reaproveita a importação anterior). Planilha do mesmo grupo × produto × competência de outra já recebida vira
    revisão dela. Devolve (lote, avisos).
    """
    planilhas, avisos = _expandir(arquivos)
    competencia = _competencia(competencia)
    with transaction.atomic():
        lote = LoteSmed.objects.create(rede=rede, competencia=competencia, descricao=descricao[:250], criado_por=usuario)
        vistos = {}
        for nome, conteudo in planilhas:
            sha = hashlib.sha256(conteudo).hexdigest()
            if sha in vistos:
                avisos.append(f'"{nome}" é idêntico a "{vistos[sha]}" neste lote: ignorado.')
                continue
            vistos[sha] = nome
            existente = Importacao.objects.filter(rede=rede, sha256=sha).first()
            if existente:
                avisos.append(f'"{nome}" já tinha sido recebido ({existente.nome_original}, lote '
                              f'{existente.lote_id or "—"}): nada foi importado de novo.')
                continue
            i = Importacao(rede=rede, tipo=Importacao.SMED, lote=lote, nome_original=nome[:255], sha256=sha,
                           criada_por=usuario)
            i.arquivo.save(f'{sha[:16]}.xlsx', ContentFile(conteudo), save=False)
            try:
                leitura = smed.ler(conteudo, nome)
                i.grupo, i.produto = leitura['grupo'][:80], leitura['produto'][:120]
                i.resumo = {'leitura': leitura}
            except smed.PlanilhaInvalida as erro:
                i.resumo = {'erro': str(erro)}
            i.save()
            if i.grupo:
                anterior = (Importacao.objects.filter(rede=rede, tipo=Importacao.SMED, lote__competencia=competencia)
                            .exclude(pk=i.pk).exclude(lote=lote)
                            .filter(grupo__iexact=i.grupo, produto__iexact=i.produto).order_by('-revisao', '-pk').first())
                if anterior:
                    i.substitui, i.revisao = anterior, anterior.revisao + 1
                    i.save(update_fields=['substitui', 'revisao'])
                    avisos.append(f'"{nome}" é a versão {i.revisao} de {anterior.grupo} {anterior.produto} '
                                  f'(substitui "{anterior.nome_original}"). Confira a diferença antes de aplicar.')
        lote.resumo = {'avisos': avisos}
        lote.save()
    return lote, avisos


def descartar_arquivo(importacao, usuario, motivo):
    """Tira uma planilha do lote antes de aplicar (ex.: data errada que a SMED vai corrigir). O arquivo fica guardado."""
    if importacao.status != Importacao.PENDENTE:
        raise ValidationError('Só uma planilha ainda não aplicada pode ser descartada.')
    if len((motivo or '').strip()) < 10:
        raise ValidationError('Explique por que a planilha é descartada.')
    importacao.status, importacao.motivo = Importacao.DESCARTADA, motivo.strip()[:250]
    importacao._change_reason, importacao._history_user = f'descartada: {motivo}'[:100], usuario
    importacao.save()
    return importacao


def comparar_versoes(importacao):
    """
    Original × corrigida da mesma planilha, data a data: 'nova', 'removida' (só na anterior), 'alterada' (outra coluna
    ou outros valores) ou 'igual'. Mostra o ESCOPO da correção antes de qualquer substituição.
    """
    if not importacao.substitui_id:
        return []
    antes = importacao.substitui.resumo.get('leitura') or {}
    depois = importacao.resumo.get('leitura') or {}

    def por_data(leitura):
        saida = {}
        for c in leitura.get('cronograma', []):
            coluna = c['coluna_escolhida']
            valores = {e['nome']: e['valores'].get(coluna, {}).get('valor') for e in leitura['escolas']} if coluna else {}
            saida[c['data']] = {'total': c['total'], 'coluna': coluna, 'valores': valores}
        return saida
    a, d = por_data(antes), por_data(depois)
    linhas = []
    for dia in sorted(set(a) | set(d)):
        if dia not in a:
            situacao = 'nova'
        elif dia not in d:
            situacao = 'removida'
        else:
            situacao = 'igual' if a[dia] == d[dia] else 'alterada'
        mudancas = [n for n in set(a.get(dia, {}).get('valores', {})) | set(d.get(dia, {}).get('valores', {}))
                    if a.get(dia, {}).get('valores', {}).get(n) != d.get(dia, {}).get('valores', {}).get(n)]
        linhas.append({'data': dia, 'situacao': situacao, 'antes': a.get(dia), 'depois': d.get(dia),
                       'escolas_diferentes': len(mudancas) if situacao == 'alterada' else None})
    return linhas


def decidir_coluna(importacao, dia, multiplicador, arredondamento, motivo, usuario):
    leitura = importacao.resumo.get('leitura') or {}
    item = next((c for c in leitura.get('cronograma', []) if c['data'] == dia.isoformat()), None)
    if item is None:
        raise ValidationError('Esta data não está no cronograma da planilha.')
    if multiplicador not in leitura['colunas']:
        raise ValidationError(f'A planilha não tem a coluna {multiplicador} X.')
    if arredondamento not in dict(DecisaoColuna.ARREDONDAMENTOS):
        raise ValidationError('Arredondamento inválido.')
    if arredondamento == DecisaoColuna.INTEIRO and UNIDADES.get(leitura.get('unidade')) != 'UN':
        raise ValidationError(f'Arredondar por escola só vale para produto contado em unidades (UN); esta planilha está '
                              f'em {leitura.get("unidade") or "unidade não informada"}.')
    if len((motivo or '').strip()) < 10:
        raise ValidationError('Explique a decisão (ao menos 10 caracteres).')
    if importacao.status != Importacao.PENDENTE:
        raise ValidationError('A planilha já foi aplicada: a decisão não muda mais.')
    decisao, _ = DecisaoColuna.objects.update_or_create(
        importacao=importacao, data=dia,
        defaults={'multiplicador': multiplicador, 'arredondamento': arredondamento, 'motivo': motivo.strip()[:250],
                  'decidido_por': usuario})
    return decisao


REGRA_ALFACE_EMEFS = ('Regra aprovada pelo gestor em 01/11/2026: ALFACE EMEFS, coluna 1 X, inteiro mais próximo por '
                      'escola (meio para cima, ROUND_HALF_UP); sem redistribuir diferença.')


def aplicar_regra_alface_emefs(importacao, usuario):
    """
    Aplica a regra aprovada só a planilha de ALFACE do grupo EMEFS, ainda pendente de aplicação: grava a decisão
    (1 X, inteiro por escola) nas datas com coluna pendente e nas automáticas que já caíram na 1 X com valor fracionado.
    Data automática em outra coluna (ex.: 2 X numa semana dobrada) não é tocada. Devolve [(data, situação, feito)].
    """
    leitura = importacao.resumo.get('leitura') or {}
    if normalizar(leitura.get('grupo')) != 'emefs' or normalizar(leitura.get('produto')) != 'alface':
        raise ValidationError('A regra aprovada vale só para a planilha de ALFACE das EMEFS.')
    if '1' not in leitura.get('colunas', {}):
        raise ValidationError('A planilha não tem a coluna 1 X.')
    feitas = {d.data.isoformat() for d in importacao.decisoes.all()}
    resultado = []
    for item in leitura.get('cronograma', []):
        fracionado = any(Decimal(e['valores']['1']['valor']) % 1 for e in leitura['escolas'] if e['valores'].get('1'))
        if item['data'] in feitas:
            resultado.append((item['data'], 'já decidida', False))
        elif item['situacao'] == 'pendente' or (item.get('coluna_escolhida') == '1' and fracionado):
            decidir_coluna(importacao, date.fromisoformat(item['data']), '1', DecisaoColuna.INTEIRO, REGRA_ALFACE_EMEFS,
                           usuario)
            resultado.append((item['data'], item['situacao'], True))
        else:
            resultado.append((item['data'], f'{item["situacao"]} na coluna {item.get("coluna_escolhida")} X: mantida',
                              False))
    return resultado


def confirmar_produto(rede, nome, produto, usuario, trocar=False):
    """Confirma "como a SMED escreve" → produto. `trocar` permite corrigir uma correspondência já confirmada."""
    atual = NomeProduto.objects.filter(rede=rede, nome_normalizado=normalizar(nome)).first()
    if atual:
        if atual.produto_id == produto.pk:
            return atual
        if not trocar:
            raise ValidationError(f'"{nome}" já corresponde a outro produto ({atual.produto}).')
        atual.produto, atual.confirmado_por = produto, usuario
        atual._history_user = usuario
        atual.save()
        return atual
    if not trocar and achar_produto(rede, nome) not in (None, produto):
        raise ValidationError(f'"{nome}" já corresponde a outro produto.')
    item = NomeProduto(rede=rede, nome=' '.join(str(nome).split())[:120], produto=produto, confirmado_por=usuario)
    item._history_user = usuario
    item.save()
    return item


def confirmados(rede):
    """{nome normalizado (regra de pedidos.nomes_produto): produto} confirmados para a rede."""
    from pedidos import nomes_produto as np
    return {np.normalizar(n.nome): n.produto for n in NomeProduto.objects.filter(rede=rede).select_related('produto')}


def identificar_produto(rede, nome):
    """Resultado completo (produto, como, aviso, sugestões) pela regra única de pedidos.nomes_produto."""
    from pedidos import nomes_produto as np
    from pedidos.models import Produto
    return np.identificar(nome, confirmados=confirmados(rede), produtos=list(Produto.objects.all()))


def achar_produto(rede, nome):
    """Só o seguro para planilha: nome confirmado, igual ao cadastro ou plural. Qualificadores pedem confirmação."""
    r = identificar_produto(rede, nome)
    return r.produto if r.como in ('confirmado', 'igual', 'plural') else None


# ─── Plano (prévia) ──────────────────────────────────────────────────────────

def _quantidade(linha, arredondamento):
    q = Decimal(linha['quantidade'])
    if arredondamento == DecisaoColuna.INTEIRO:
        return q.quantize(Decimal('1'), ROUND_HALF_UP)
    return q.quantize(Decimal('0.001'), ROUND_HALF_UP)


def _vinculo(escola, modalidade):
    return VinculoModalidade.objects.filter(escola=escola, modalidade=modalidade).first()


def planejar_lote(lote, escopos=None):
    """
    Prévia completa do lote, sem gravar. `escopos` = {importacao_id: 'datas'|'tudo'} para revisões: 'datas' (padrão)
    só substitui as datas presentes na planilha nova; 'tudo' trata como excluídas as datas da versão anterior que
    sumiram. Devolve {'arquivos', 'linhas', 'pendencias', 'conflitos', 'diferencas', 'nao_identificadas', 'produtos'}.
    """
    escopos = escopos or {}
    rede = lote.rede
    arquivos, pendencias, avisos = [], [], []
    linhas, nao_identificadas, produtos_faltando = {}, {}, set()
    escopo_chaves = set()     # (data, modalidade, produto) cobertos por alguma planilha
    excluir_datas = set()     # (data, modalidade, produto) de revisões com escopo 'tudo'
    grupos_produtos = defaultdict(list)
    for i in lote.arquivos.exclude(status=Importacao.DESCARTADA).order_by('nome_original'):
        info = {'importacao': i, 'erro': i.resumo.get('erro'), 'leitura': i.resumo.get('leitura'), 'datas': []}
        arquivos.append(info)
        if info['erro']:
            pendencias.append(f'{i.nome_original}: {info["erro"]}')
            continue
        leitura = info['leitura']
        grupos_produtos[(normalizar(leitura['grupo']), normalizar(leitura['produto']))].append(i.nome_original)
        modalidades = imp.achar_modalidade(rede, leitura['grupo'])
        modalidade = modalidades[0] if len(modalidades) == 1 else None
        if modalidade is None:
            pendencias.append(f'{i.nome_original}: grupo "{leitura["grupo"]}" sem modalidade ' +
                              ('única.' if modalidades else '(cadastre o rótulo na modalidade).'))
        produto = achar_produto(rede, leitura['produto'])
        if produto is None:
            produtos_faltando.add(leitura['produto'])
            pendencias.append(f'{i.nome_original}: produto "{leitura["produto"]}" não está no cadastro (confirme o nome).')
        unidade = UNIDADES.get(leitura['unidade'])
        if unidade is None:
            do_cronograma = {UNIDADES.get(c['unidade_texto']) for c in leitura['cronograma']} - {None}
            if not leitura['unidade'] and len(do_cronograma) == 1:
                unidade = do_cronograma.pop()
                avisos.append(f'{i.nome_original}: unidade tirada do cronograma ({unidade}); o cabeçalho não informa.')
            else:
                pendencias.append(f'{i.nome_original}: unidade "{leitura["unidade"] or "—"}" não reconhecida.')
        decisoes = {d.data.isoformat(): d for d in i.decisoes.all()}
        anterior = i.substitui.resumo.get('leitura') if i.substitui_id else None
        for item in leitura['cronograma']:
            dia = date.fromisoformat(item['data'])
            decisao = decisoes.get(item['data'])
            situacao = 'decidida' if decisao else item['situacao']
            info['datas'].append(dict(item, situacao=situacao, decisao=decisao))
            if _competencia(dia) != lote.competencia:
                pendencias.append(f'{i.nome_original}: data {dia:%d/%m/%Y} fora da competência '
                                  f'{lote.competencia:%m/%Y} (descarte a planilha ou envie a correção).')
                continue
            if situacao == 'pendente':
                pendencias.append(f'{i.nome_original} {dia:%d/%m}: {item["motivo"]} Escolha a coluna.')
                continue
            if modalidade and produto:
                escopo_chaves.add((dia, modalidade.pk, produto.pk))
        if anterior and escopos.get(i.pk) == 'tudo' and modalidade and produto:
            novas = {c['data'] for c in leitura['cronograma']}
            for c in anterior['cronograma']:
                if c['data'] not in novas:
                    excluir_datas.add((date.fromisoformat(c['data']), modalidade.pk, produto.pk))
        if not (modalidade and produto and unidade):
            continue
        escolhas = {k: d.multiplicador for k, d in decisoes.items()}
        for linha in smed.linhas(leitura, escolhas):
            dia = date.fromisoformat(linha['data'])
            if _competencia(dia) != lote.competencia:
                continue
            escola = imp.achar_escola(rede, linha['escola'])
            if escola is None:
                nao_identificadas.setdefault(linha['escola'], {'nome': linha['escola'], 'arquivos': set(),
                                                               'modalidade': modalidade})['arquivos'].add(i.nome_original)
                continue
            if _vinculo(escola, modalidade) is None:
                pendencias.append(f'{escola} não tem vínculo com {modalidade} ({i.nome_original}).')
                continue
            decisao = decisoes.get(linha['data'])
            chave = (dia, escola.pk, modalidade.pk, produto.pk)
            if chave in linhas:
                pendencias.append(f'{escola} / {produto} / {dia:%d/%m}: aparece em "{linhas[chave]["arquivo"]}" e em '
                                  f'"{i.nome_original}". Uma planilha por grupo × produto.')
                continue
            linhas[chave] = {
                'data': dia, 'escola': escola, 'modalidade': modalidade, 'produto': produto,
                'quantidade': _quantidade(linha, decisao.arredondamento if decisao else DecisaoColuna.ARMAZENADO),
                'quantidade_fonte': linha['quantidade'], 'unidade': unidade, 'multiplicador': linha['multiplicador'],
                'celula': linha['celula'], 'arquivo': i.nome_original, 'importacao': i}
    for chave, nomes in grupos_produtos.items():
        if len(nomes) > 1:
            pendencias.append(f'Duas planilhas do mesmo grupo e produto no lote ({", ".join(nomes)}): envie a correção '
                              'em outro lote ou descarte uma.')
    for n in nao_identificadas.values():
        n['detalhes'], n['risco'] = imp.detalhar_sugestoes(rede, n['nome'], n.get('modalidade'))
        n['sugestoes'] = [d['escola'] for d in n['detalhes']]
        pendencias.append(f'Escola não identificada: "{n["nome"]}" ({", ".join(sorted(n["arquivos"]))}).')

    # Diferenças com a programação atual, só dentro do escopo das planilhas.
    diferencas, conflitos = [], []
    existentes = {}
    for item in (ItemEntrega.objects.filter(entrega__rede=rede, entrega__data__gte=lote.competencia,
                                            entrega__data__lt=_proximo_mes(lote.competencia))
                 .select_related('entrega__escola', 'entrega__modalidade', 'produto')):
        e = item.entrega
        existentes[(e.data, e.escola_id, e.modalidade_id, item.produto_id)] = item
    for chave in sorted(set(linhas) | set(existentes), key=lambda c: (c[0], c[1], c[2], c[3])):
        dia, _, modalidade_id, produto_id = chave
        novo, atual = linhas.get(chave), existentes.get(chave)
        no_escopo = (dia, modalidade_id, produto_id) in escopo_chaves or (dia, modalidade_id, produto_id) in excluir_datas
        if novo is None and not no_escopo:
            continue
        if novo is None:
            if atual.quantidade == 0:
                continue
            situacao, depois = 'excluido', Decimal('0')
        elif atual is None:
            situacao, depois = 'novo', novo['quantidade']
        elif atual.quantidade_original == novo['quantidade'] and atual.quantidade == novo['quantidade']:
            situacao, depois = 'inalterado', novo['quantidade']
        else:
            situacao, depois = 'alterado', novo['quantidade']
        referencia = novo or {'data': dia, 'escola': atual.entrega.escola, 'modalidade': atual.entrega.modalidade,
                              'produto': atual.produto}
        diferencas.append({**referencia, 'situacao': situacao, 'antes': atual.quantidade if atual else None,
                           'depois': depois})
        if atual and situacao in ('alterado', 'excluido'):
            if atual.entrega.recibos.filter(status=Recibo.EMITIDO).exists():
                conflitos.append(f'{atual.entrega}: tem recibo emitido; a planilha mudaria {atual.produto}.')
            elif atual.quantidade != atual.quantidade_original:
                conflitos.append(f'{atual.entrega} / {atual.produto}: tem ajuste manual ({atual.motivo}); a planilha '
                                 'o substituiria. Desfaça o ajuste ou confirme por outra alteração depois.')
    return {'arquivos': arquivos, 'linhas': list(linhas.values()), 'pendencias': pendencias, 'avisos': avisos,
            'conflitos': conflitos, 'diferencas': diferencas, 'nao_identificadas': list(nao_identificadas.values()),
            'produtos_faltando': sorted(produtos_faltando),
            'contagem': {s: sum(1 for d in diferencas if d['situacao'] == s)
                         for s in ('novo', 'alterado', 'inalterado', 'excluido')}}


def _proximo_mes(dia):
    return date(dia.year + (dia.month == 12), dia.month % 12 + 1, 1)


def aplicar_lote(lote, usuario, *, escopos=None, motivo=''):
    """Aprova o lote: grava a programação (original + ajustada) com a origem de cada número. Tudo ou nada."""
    with transaction.atomic():
        lote = LoteSmed.objects.select_for_update().get(pk=lote.pk)
        if lote.status != LoteSmed.PENDENTE:
            raise ValidationError(f'Este lote já está {lote.get_status_display().lower()}.')
        plano = planejar_lote(lote, escopos)
        if plano['pendencias']:
            raise ValidationError(['Resolva antes de aplicar:'] + plano['pendencias'][:30])
        if plano['conflitos']:
            raise ValidationError(['A programação já tem algo que esta planilha mudaria:'] + plano['conflitos'][:30])
        revisoes = any(a['importacao'].substitui_id for a in plano['arquivos'])
        if revisoes and len((motivo or '').strip()) < 10:
            raise ValidationError('O lote tem planilha corrigida: informe o motivo (ex.: correção da SMED de 30/09).')
        razao = f'SMED {lote}'[:100]
        for d in plano['diferencas']:
            if d['situacao'] == 'inalterado':
                continue
            vinculo = _vinculo(d['escola'], d['modalidade'])
            entrega, _ = Entrega.objects.get_or_create(
                rede=lote.rede, data=d['data'], escola=d['escola'], modalidade=d['modalidade'],
                defaults={'rota': vinculo.rota if vinculo and vinculo.rota_id else d['escola'].rota_padrao})
            if entrega.status == Entrega.CANCELADA and d['situacao'] != 'excluido':
                entrega.status, entrega.motivo = Entrega.PROGRAMADA, f'reaberta pela planilha {d.get("arquivo", "")}'[:250]
                entrega._change_reason, entrega._history_user = razao, usuario
                entrega.save()
            item = ItemEntrega.objects.filter(entrega=entrega, produto=d['produto']).first() or ItemEntrega(
                entrega=entrega, produto=d['produto'])
            item.quantidade_original = item.quantidade = d['depois']
            if d['situacao'] == 'excluido':
                item.motivo = f'retirado na nova versão da planilha ({motivo.strip()})'[:250]
            else:
                item.importacao, item.multiplicador = d['importacao'], d['multiplicador']
                item.unidade_fonte, item.quantidade_fonte = d['unidade'], d['quantidade_fonte']
                item.fonte = f'{d["arquivo"]} / {d["celula"]} / {d["multiplicador"]} X'[:200]
                item.ordem, item.motivo = item.ordem or 0, (motivo.strip() if revisoes else '')[:250]
            item._change_reason, item._history_user = razao, usuario
            item.save()
        for a in plano['arquivos']:
            i = a['importacao']
            i.status, i.motivo = Importacao.APLICADA, (motivo or '')[:250]
            i.save(update_fields=['status', 'motivo'])
        lote.status, lote.aplicado_por, lote.aplicado_em = LoteSmed.APLICADO, usuario, timezone.now()
        lote.resumo = {**lote.resumo, 'contagem': plano['contagem'], 'linhas': len(plano['linhas'])}
        lote._change_reason = (motivo or 'aplicado')[:100]
        lote.save()
    return plano


# ─── Apoio à decisão do operador (nada é aplicado sem confirmação) ───────────

def simular_arredondamento(importacao, dia, multiplicador):
    """Lado a lado, por escola: valor bruto da célula e inteiro mais próximo (meio para cima, só PROPOSTA); totais bruto,
    arredondado e anunciado pela SMED. Não distribui diferença entre escolas."""
    leitura = importacao.resumo.get('leitura') or {}
    item = next((c for c in leitura.get('cronograma', []) if c['data'] == dia.isoformat()), None)
    if item is None or multiplicador not in leitura.get('colunas', {}):
        raise ValidationError('Data ou coluna inexistente na planilha.')
    linhas, bruto, arredondado = [], Decimal('0'), Decimal('0')
    referencia = referencia_consolidada(importacao.rede, dia, leitura['grupo'], leitura['produto'])
    for e in leitura['escolas']:
        v = e['valores'].get(multiplicador)
        if not v:
            continue
        b = Decimal(v['valor'])
        a = b.quantize(Decimal('1'), ROUND_HALF_UP)
        escola = imp.achar_escola(importacao.rede, e['nome'])
        historico = referencia['quantidades'].get(escola.pk) if referencia and escola else None
        linhas.append({'escola': e['nome'], 'celula': v['celula'], 'bruto': b, 'arredondado': a, 'diferenca': a - b,
                       'consolidado': historico, 'igual_consolidado': historico == a if historico is not None else None})
        bruto, arredondado = bruto + b, arredondado + a
    anunciado = Decimal(item['total']) if item['total'] else None
    return {'linhas': linhas, 'total_bruto': bruto, 'total_arredondado': arredondado, 'total_anunciado': anunciado,
            'diferenca_arredondado': (arredondado - anunciado) if anunciado is not None else None,
            'unidade': leitura.get('unidade'), 'pode_arredondar': UNIDADES.get(leitura.get('unidade')) == 'UN',
            'consolidado': referencia['importacao'].nome_original if referencia else None,
            'total_consolidado': sum((l['consolidado'] for l in linhas if l['consolidado'] is not None), Decimal('0'))
            if referencia else None}


SUGESTOES_DE_GRUPO = {'ABEMGRA': 'filantropica-i', 'FILANTROPICAS II': 'filantropica-ii'}


def sugerir_modalidade(rede, grupo):
    """Sugestão (não gravada) para um grupo de planilha sem modalidade: plural → singular (EMEFS → EMEF) ou a
    correspondência informada pela COOPEMA para ABEMGRA/Filantrópicas, que ainda depende de conferência do contrato."""
    chave = normalizar(grupo).upper()
    codigo = SUGESTOES_DE_GRUPO.get(chave)
    candidatas = list(Modalidade.objects.filter(rede=rede, ativa=True))
    if codigo:
        return next((m for m in candidatas if m.codigo == codigo), None), 'informada pela COOPEMA; confira o contrato'
    singular = chave[:-1] if chave.endswith('S') else chave
    for m in candidatas:
        if normalizar(m.nome).upper() in (chave, singular):
            return m, 'mesmo nome, no singular'
    return None, ''


def grupos_sem_modalidade(rede):
    """Grupos lidos em planilhas ainda não aplicadas que não correspondem a nenhuma modalidade."""
    vistos = {}
    for i in Importacao.objects.filter(rede=rede, tipo=Importacao.SMED, status=Importacao.PENDENTE).exclude(grupo=''):
        if len(imp.achar_modalidade(rede, i.grupo)) != 1:
            vistos.setdefault(i.grupo, []).append(i.nome_original)
    return [{'grupo': g, 'arquivos': a, 'sugestao': sugerir_modalidade(rede, g)} for g, a in sorted(vistos.items())]


def _motivo(motivo):
    if len((motivo or '').strip()) < 10:
        raise ValidationError('Explique a decisão (ao menos 10 caracteres).')
    return motivo.strip()[:200]


def confirmar_rotulo(modalidade, rotulo, usuario, motivo):
    """Liga o grupo da planilha à modalidade (fica no histórico da modalidade, com quem e por quê)."""
    motivo = _motivo(motivo)
    outras = [m for m in imp.achar_modalidade(modalidade.rede, rotulo) if m != modalidade]
    if outras:
        raise ValidationError(f'"{rotulo}" já corresponde a {outras[0]}.')
    if normalizar(rotulo) not in {normalizar(r) for r in modalidade.rotulos_planilha or []}:
        modalidade.rotulos_planilha = list(modalidade.rotulos_planilha or []) + [rotulo]
        modalidade._change_reason, modalidade._history_user = f'rótulo "{rotulo}": {motivo}'[:100], usuario
        modalidade.save()
    return modalidade


def definir_programa_nfe(modalidade, programa, usuario, motivo):
    motivo = _motivo(motivo)
    modalidade.programa_entrega = programa
    modalidade._change_reason, modalidade._history_user = f'programa NF-e {programa}: {motivo}'[:100], usuario
    modalidade.save()
    return modalidade


# Equivalências de unidade aprovadas pelo gestor (01/11/2026), escopadas por rede e produto. Nenhuma outra existe:
# qualquer par fora daqui é recusado. A equivalência não cria nem supre preço; só vale no preço já cadastrado.
EQUIVALENCIAS_APROVADAS = {
    ('MUNICIPAL_GRAVATAI', 'MOLHO', 'UN'): ('ESPINAFRE', 'TEMPERO VERDE'),
}


def equivalencia_aprovada(rede, produto, unidade_planilha, unidade_preco):
    unidade_planilha = UNIDADES.get(normalizar(unidade_planilha).upper(), normalizar(unidade_planilha).upper())
    unidade_preco = UNIDADES.get(normalizar(unidade_preco).upper(), normalizar(unidade_preco).upper())
    produtos = EQUIVALENCIAS_APROVADAS.get((rede.codigo, unidade_planilha, unidade_preco), ())
    return normalizar(produto.nome) in {normalizar(p) for p in produtos}


def aceitar_unidade(preco, unidade, usuario, motivo):
    """Equivalência EXPLÍCITA daquele preço (produto × modalidade × vigência) com uma unidade da planilha."""
    motivo = _motivo(motivo)
    unidade = UNIDADES.get(normalizar(unidade).upper(), normalizar(unidade).upper())
    if unidade == preco.unidade.upper():
        return preco
    if {unidade, preco.unidade.upper()} & {'KG'}:
        raise ValidationError('Quilo não é convertido em unidade (nem o contrário).')
    if not equivalencia_aprovada(preco.rede, preco.produto, unidade, preco.unidade):
        raise ValidationError(f'Equivalência {unidade} = {preco.unidade.upper()} não aprovada para {preco.produto} '
                              f'({preco.rede}). Aprovadas: 1 MOLHO = 1 UN só para ESPINAFRE e TEMPERO VERDE da SMED '
                              'Gravataí (decisão do gestor de 01/11/2026).')
    if unidade not in [u.upper() for u in preco.unidades_aceitas or []]:
        preco.unidades_aceitas = list(preco.unidades_aceitas or []) + [unidade]
        preco._change_reason, preco._history_user = f'aceita {unidade}: {motivo}'[:100], usuario
        preco.save()
    return preco


def definir_rota_do_vinculo(vinculo, rota, usuario, motivo):
    """
    Rota-padrão da escola NAQUELA modalidade (o vínculo), com histórico. As entregas desse vínculo que seguiam a rota
    antiga e não têm recibo emitido passam para a nova; entrega com recibo emitido ou com troca manual de rota fica como
    está (e é listada). A rota-padrão da escola e os outros vínculos não mudam.
    """
    motivo = _motivo(motivo)
    if rota.rede_id != vinculo.escola.rede_id:
        raise ValidationError('A rota é de outra rede.')
    with transaction.atomic():
        v = VinculoModalidade.objects.select_for_update().select_related('escola').get(pk=vinculo.pk)
        antiga = v.rota if v.rota_id else v.escola.rota_padrao
        if v.rota_id != rota.pk:
            v.rota = rota
            v._change_reason, v._history_user = f'rota {rota.numero}: {motivo}'[:100], usuario
            v.save()
        movidas, mantidas = [], []
        for e in Entrega.objects.filter(escola=v.escola, modalidade=v.modalidade).exclude(rota=rota).order_by('data'):
            if e.recibos.filter(status=Recibo.EMITIDO).exists():
                mantidas.append((e, 'recibo emitido'))
            elif antiga is None or e.rota_id != antiga.pk:
                mantidas.append((e, f'rota {e.rota.numero if e.rota_id else "—"} trocada à mão'))
            else:
                e.rota = rota
                e._change_reason, e._history_user = f'rota {rota.numero} (vínculo): {motivo}'[:100], usuario
                e.save()
                movidas.append(e)
    return {'vinculo': v, 'antes': antiga, 'depois': rota, 'movidas': movidas, 'mantidas': mantidas}


def cadastrar_preco(rede, produto, modalidade, unidade, preco, inicio, usuario, motivo):
    """Preço informado pelo operador (com a fonte no motivo). Nada é copiado de outra modalidade ou contrato."""
    from .models import PrecoRede
    motivo = _motivo(motivo)
    preco = Decimal(str(preco).replace(',', '.'))
    if preco <= 0 or preco != preco.quantize(Decimal('0.01')):
        raise ValidationError('Preço inválido (maior que zero, até duas casas).')
    novo = PrecoRede(rede=rede, produto=produto, modalidade=modalidade, unidade=unidade.upper()[:10], preco=preco,
                     inicio=inicio)
    novo._change_reason, novo._history_user = motivo[:100], usuario
    novo.save()
    return novo


# ─── Empenhos e NFs da semana (registrados com fonte e conferidos; nunca inventados) ───

def registrar_documentos(rede, dia, modalidade, empenhos, notas, fonte, usuario):
    import re
    from .models import DocumentosSemana
    if modalidade.rede_id != rede.pk:
        raise ValidationError('A modalidade é de outra rede.')
    if len((fonte or '').strip()) < 5:
        raise ValidationError('Informe a fonte (ex.: NF-e emitida em 26/10, e-mail do empenho).')
    for e in [x for x in re.split(r'[;,\s]+', empenhos or '') if x]:
        if not re.fullmatch(r'\d{1,7}/\d{4}', e):
            raise ValidationError(f'Empenho "{e}" fora do formato número/ano (ex.: 27028/2026).')
    for n in [x for x in re.split(r'[;,\s]+', notas or '') if x]:
        if not n.isdigit():
            raise ValidationError(f'NF "{n}" deve ter só números.')
    doc, _ = DocumentosSemana.objects.get_or_create(rede=rede, data=dia, modalidade=modalidade)
    doc.empenhos, doc.notas = '; '.join(x for x in re.split(r'[;,\s]+', empenhos or '') if x), \
        '; '.join(x for x in re.split(r'[;,\s]+', notas or '') if x)
    doc.fonte, doc.registrado_por = fonte.strip()[:250], usuario
    doc._change_reason, doc._history_user = f'empenhos/NFs: {fonte}'[:100], usuario
    doc.save()
    return doc


def _comparar_cnpjs_cadastrados(comprador, participante):
    """CNPJ suficiente é obrigatório para a política documental de novas emissões."""
    from fiscal.nfe import digitos
    problemas, avisos, identificadores = [], [], []
    for rotulo, valor in (('comprador', comprador.documento), ('destinatário', participante.documento)):
        texto = str(valor or '').strip()
        normalizado = digitos(texto)
        if not texto:
            problemas.append(f'CNPJ do {rotulo} não informado; comparação cadastral indisponível. '
                          'Encaminhe ao responsável fiscal.')
            identificadores.append(None)
        elif (len(normalizado) != 14 or not normalizado.isascii()
              or any(not (c.isdigit() or c in './-' or c.isspace()) for c in texto)):
            problemas.append(f'CNPJ do {rotulo} em formato inválido; encaminhe ao responsável fiscal.')
            identificadores.append(None)
        else:
            identificadores.append(normalizado)
    comparados = all(identificadores)
    if comparados and identificadores[0] != identificadores[1]:
        problemas.append('CNPJs do comprador e do destinatário divergem apesar do vínculo cadastral; '
                          'encaminhe ao responsável fiscal antes de emitir.')
    return problemas, avisos, comparados


def conferir_documentos(doc):
    """Ponto comum: cadastro E prova documental offline para toda nova emissão.

    `conferida` é o alias legado desse AND; `cadastro_consistente` distingue o
    cadastro. Não representa consulta de situação externa ou homologação fiscal.
    """
    import re
    from fiscal.models import Nota, PRODUCAO, SAIDA
    resultado = []
    empenhos = {e for e in re.split(r'[;,\s]+', doc.empenhos or '') if e}
    for numero in [n for n in re.split(r'[;,\s]+', doc.notas or '') if n]:
        if not numero.isascii() or not numero.isdigit() or len(numero) > 10 or not 0 < int(numero) <= 2**31 - 1:
            resultado.append({'numero': numero, 'nota': None, 'conferida': False,
                              'problemas': ['número de NF inválido (só algarismos)']})
            continue
        # DocumentosSemana informa só o número. Sem série/ambiente/chave na
        # referência não é seguro escolher arbitrariamente entre candidatos.
        referencias = list(doc.referencias_fiscais.filter(nota__numero=int(numero)).select_related('nota'))
        selecionada = referencias[0] if len(referencias) == 1 else None
        if selecionada:
            from .regularizacao import fonte_integra as verificar_fonte
            fonte_integra = verificar_fonte(selecionada.fonte,selecionada.fonte_hash)
            if not fonte_integra:
                resultado.append({'numero': numero, 'nota': None, 'conferida': False,
                                  'problemas': ['fonte do vínculo alterada; responsável fiscal deve recuperar o original']})
                continue
        if selecionada and selecionada.chave != selecionada.nota.chave:
            resultado.append({'numero': numero, 'nota': None, 'conferida': False,
                              'problemas': ['referência explícita mudou de chave; fiscal deve conferir a fonte']})
            continue
        candidatas = list(Nota.objects.filter(**({'pk': selecionada.nota_id} if selecionada else {'numero': int(numero)}))
                          .select_related('participante', 'programa_entrega', 'empenho').order_by('pk')[:2])
        if not candidatas:
            resultado.append({'numero': numero, 'nota': None, 'conferida': False,
                              'problemas': ['não localizada no sistema (pendente: importe/emita a NF ou corrija o número)']})
            continue
        if len(candidatas) != 1:
            resultado.append({'numero': numero, 'nota': None, 'conferida': False,
                              'problemas': ['identidade ambígua: mais de uma NF com este número; '
                                            'confira série, ambiente e documento de origem']})
            continue
        nota = candidatas[0]
        problemas, avisos, cnpj_comparado = [], [], False
        if nota.ambiente != PRODUCAO:
            problemas.append('NF fora do ambiente de produção (sem valor fiscal para esta entrega)')
        if nota.tipo != SAIDA:
            problemas.append('a NF não é de saída (venda à rede)')
        if nota.serie is None:
            problemas.append('NF sem série: identidade documental incompleta')
        if nota.status != Nota.AUTORIZADA:
            problemas.append(f'situação {nota.get_status_display().lower()}')
        comprador_id = doc.rede.comprador_id
        if not comprador_id:
            problemas.append('rede sem comprador vinculado: destinatário não comprovado')
        elif nota.participante.comprador_id != comprador_id:
            problemas.append('destinatário da NF sem vínculo com o comprador da rede')
        else:
            erros_cnpj, avisos, cnpj_comparado = _comparar_cnpjs_cadastrados(doc.rede.comprador, nota.participante)
            problemas.extend(erros_cnpj)
        empenho_nota = (nota.empenho.numero if nota.empenho_id else nota.empenho_numero or '').strip()
        if not empenhos:
            problemas.append('sem empenho informado no documento da semana')
        if not empenho_nota:
            problemas.append('NF sem empenho: vínculo documental não comprovado')
        elif empenhos and empenho_nota not in empenhos:
            problemas.append(f'empenho da nota ({empenho_nota}) não está entre os informados')
        if nota.empenho_id:
            if nota.empenho.comprador_id != comprador_id:
                problemas.append('empenho da NF pertence a outro comprador')
            if nota.empenho_numero.strip() and nota.empenho_numero.strip() != empenho_nota:
                problemas.append('número digitado do empenho diverge do empenho vinculado à NF')
        programa = doc.modalidade.programa_entrega
        if not programa:
            problemas.append('modalidade sem programa da NF-e: o agrupamento fiscal não pôde ser conferido')
        if not nota.programa_entrega_id:
            problemas.append('NF sem programa: vínculo documental não comprovado')
        elif programa and nota.programa_entrega_id != programa.pk:
            problemas.append(f'programa da nota ({nota.programa_entrega}) ≠ programa da modalidade ({programa})')
        cadastro_consistente = not problemas
        from .documentos import conferir
        documental = conferir(nota, doc.rede)
        problemas.extend(documental['problemas'])
        resultado.append({'numero': numero, 'nota': nota, 'conferida': not problemas, 'problemas': problemas,
                          'avisos': avisos, 'cnpj_comparado': cnpj_comparado,
                          'cadastro_consistente': cadastro_consistente, 'documental': documental,
                          'documentacao_verificada': documental['aprovada']})
    for item in resultado:
        item.setdefault('avisos', [])
        item.setdefault('cnpj_comparado', False)
        item.setdefault('cadastro_consistente', False)
        item.setdefault('documentacao_verificada', False)
        item['escopo'] = 'cadastral_documental_e_consulta_previa'
    return resultado


def referencia_consolidada(rede, dia, grupo, produto_nome):
    """Quantidades do consolidado da COOPEMA (planilha da semana já recebida, aplicada ou não) para comparar. Só lê."""
    vistos = {}
    modalidades = imp.achar_modalidade(rede, grupo)
    if len(modalidades) != 1:
        return None
    for i in Importacao.objects.filter(rede=rede, tipo=Importacao.SEMANA).exclude(status=Importacao.DESCARTADA).order_by('-pk'):
        try:
            lido = imp.ler_semana(i.arquivo.open('rb').read())
        except ValidationError:
            continue
        if lido['semana'] != dia:
            continue
        linha = next((l for l, nome in lido['produtos'] if normalizar(nome) == normalizar(produto_nome)), None)
        if linha is None:
            return {}
        for (l, col), q in lido['quantidades'].items():
            if l != linha or imp.achar_modalidade(rede, lido['grupos'].get(col, '')) != modalidades:
                continue
            escola = imp.achar_escola(rede, lido['escolas'][col])
            if escola:
                vistos[escola.pk] = q
        return {'importacao': i, 'quantidades': vistos}
    return None


def rotas_a_conferir(rede):
    """Vínculos cuja rota (escola + modalidade) difere da rota-padrão da escola: podem estar certos (ex.: EJA à noite);
    ficam listados para a COOPEMA confirmar. Regra do sistema: rota do vínculo; a entrega pode trocar só naquela data."""
    return list(VinculoModalidade.objects.filter(escola__rede=rede, rota__isnull=False, escola__rota_padrao__isnull=False)
                .exclude(rota=models_F('escola__rota_padrao')).select_related('escola', 'modalidade', 'rota', 'escola__rota_padrao'))
