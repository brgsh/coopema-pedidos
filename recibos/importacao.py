"""
Importação das planilhas da COOPEMA (`Recibos - dd-mm.xlsx`): aba PEDIDOS (pedidos da semana por escola e grupo,
empenhos e NFs) e aba CADASTROS (escolas, endereço, rota, modalidade, ordem do roteiro).

Nada é adivinhado:
- escola: nome exato (sem acento/maiúsculas/espaços) ou nome alternativo JÁ confirmado; o resto vira pendência;
- grupo/modalidade: pelos "rótulos nas planilhas" cadastrados na modalidade;
- produto: nome exato do cadastro de produtos.
O arquivo é guardado como veio, com SHA-256: reenviar o mesmo arquivo não importa de novo. Uma versão corrigida mostra
a diferença e só é aplicada com motivo; entrega com recibo emitido não muda (anule o recibo antes).

As planilhas individuais da SMED (uma por produto e programa, com multiplicadores e cronograma) ainda não foram
recebidas: o leitor delas fica para quando os arquivos chegarem (docs/RECIBOS.md).
"""

import hashlib
import io
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction

from pedidos.models import Produto

from .models import (DocumentosSemana, Entrega, Escola, Importacao, ItemEntrega, Modalidade, NomeAlternativo, Recibo,
                     Rota, VinculoModalidade, normalizar)


def _livro(conteudo):
    from openpyxl import load_workbook
    try:
        return load_workbook(io.BytesIO(conteudo), data_only=True, read_only=False)
    except Exception as erro:
        raise ValidationError(f'Não consegui abrir a planilha: {erro}')


def _numero(valor, onde):
    if valor in (None, ''):
        return None
    try:
        return Decimal(str(valor).replace(',', '.'))
    except InvalidOperation:
        raise ValidationError(f'{onde}: "{valor}" não é número.')


def _texto_doc(valor):
    if valor in (None, ''):
        return ''
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    return str(valor).strip().rstrip(';').strip()


# ─── Leitura (não grava nada) ────────────────────────────────────────────────

def ler_semana(conteudo):
    """Aba PEDIDOS: grupos (linha 1), escolas (linha 3), produtos (coluna A), quantidades, semana (DE4), empenhos/NFs."""
    livro = _livro(conteudo)
    if 'PEDIDOS' not in livro.sheetnames:
        raise ValidationError('A planilha não tem a aba PEDIDOS.')
    aba = livro['PEDIDOS']
    # Colunas de escola: as numeradas na linha 2 (1, 2, 3...); o que vem depois (totais, semana, empenhos) não é escola.
    escolas = {}
    for celula in aba[3][1:]:
        numero = aba.cell(2, celula.column).value
        if isinstance(numero, (int, float)) and celula.value and str(celula.value).strip():
            escolas[celula.column] = ' '.join(str(celula.value).split())
    if not escolas:
        raise ValidationError('Aba PEDIDOS sem escolas na linha 3.')
    ultima = max(escolas)
    inicios = sorted((c.column, str(c.value).strip()) for c in aba[1] if c.value and c.column <= ultima)
    grupos = {}
    for i, (coluna, rotulo) in enumerate(inicios):
        fim = inicios[i + 1][0] - 1 if i + 1 < len(inicios) else ultima
        for col in range(coluna, fim + 1):
            if col in escolas:
                grupos[col] = rotulo
    sem_grupo = [escolas[c] for c in escolas if c not in grupos]
    produtos, quantidades = [], {}
    linha = 4
    while aba.cell(linha, 1).value not in (None, ''):
        nome = str(aba.cell(linha, 1).value).strip()
        produtos.append((linha, nome))
        for col in escolas:
            valor = _numero(aba.cell(linha, col).value, f'{aba.cell(linha, col).coordinate}')
            if valor is not None and valor != 0:
                if valor < 0:
                    raise ValidationError(f'{aba.cell(linha, col).coordinate}: quantidade negativa.')
                quantidades[(linha, col)] = valor
        linha += 1
    # Semana e documentos: colunas "SEMANA", "Nº EMPENHOS", "NOTAS FISCAIS" (achadas pelo título da linha 3).
    titulos = {str(c.value).split()[0].upper(): c.column for c in aba[3] if c.value and c.column > ultima}
    col_semana, col_emp, col_nf = titulos.get('SEMANA'), titulos.get('Nº'), titulos.get('NOTAS')
    semana = aba.cell(4, col_semana).value if col_semana else None
    if isinstance(semana, datetime):
        semana = semana.date()
    if not isinstance(semana, date):
        raise ValidationError('Não achei a data da semana (coluna SEMANA, linha 4).')
    documentos = []
    if col_emp:
        r = 4
        while r < 60:
            rotulo = aba.cell(r, col_emp).value
            if rotulo and not any(ch.isdigit() for ch in str(rotulo)):
                documentos.append({'rotulo': str(rotulo).strip(), 'empenhos': _texto_doc(aba.cell(r + 1, col_emp).value),
                                   'notas': _texto_doc(aba.cell(r + 1, col_nf).value) if col_nf else ''})
                r += 2
            else:
                r += 1
    return {'semana': semana, 'escolas': escolas, 'grupos': grupos, 'sem_grupo': sem_grupo, 'produtos': produtos,
            'quantidades': quantidades, 'documentos': documentos}


def ler_cadastros(conteudo):
    """Aba CADASTROS: linhas com MODALIDADE e ESCOLA (as demais são roteiro sem modalidade e ficam de fora)."""
    livro = _livro(conteudo)
    if 'CADASTROS' not in livro.sheetnames:
        raise ValidationError('A planilha não tem a aba CADASTROS.')
    aba = livro['CADASTROS']
    linhas, sem_modalidade = [], 0
    for r in range(3, aba.max_row + 1):
        modalidade, escola = aba.cell(r, 1).value, aba.cell(r, 2).value
        if not escola or str(escola).strip().upper() == 'ESCOLA':
            continue
        if not modalidade:
            sem_modalidade += 1
            continue
        rota = aba.cell(r, 4).value
        linhas.append({'linha': r, 'modalidade': str(modalidade).strip(), 'escola': str(escola).strip(),
                       'endereco': ' '.join(str(aba.cell(r, 3).value or '').split()),
                       'rota': int(rota) if isinstance(rota, (int, float)) else None})
    return {'linhas': linhas, 'sem_modalidade': sem_modalidade}


# ─── Correspondências ────────────────────────────────────────────────────────

def achar_escola(rede, nome):
    alvo = normalizar(nome)
    for escola in Escola.objects.filter(rede=rede):
        if normalizar(escola.nome) == alvo:
            return escola
    alternativo = NomeAlternativo.objects.filter(rede=rede, nome_normalizado=alvo).select_related('escola').first()
    return alternativo.escola if alternativo else None


_ABREVIACOES = (('e.m.e.f.', 'emef'), ('e.m.e.i.', 'emei'), ('e.m.e.f', 'emef'), ('e.m.e.i', 'emei'), ('c.e.i.', 'cei'),
                ('prof.', 'professor'), ('pe.', 'padre'), ('dr.', 'doutor'))


def _para_sugestao(nome):
    n = normalizar(nome)
    for de, para in _ABREVIACOES:
        n = n.replace(de, para)
    return ' '.join(n.replace('.', ' ').split())


GENERICAS = {'emef', 'emei', 'cei', 'eja', 'escola', 'municipal', 'ensino', 'fundamental', 'infantil', 'de', 'da', 'do',
             'dos', 'das', 'e', 'professor', 'professora', 'profa', 'presidente', 'pres', 'padre', 'santo', 'santa', 'sao',
             'nossa', 'senhora', 's', 'n', 'ii', 'i'}


def _tokens(nome):
    return [t for t in _para_sugestao(nome).replace('-', ' ').replace('–', ' ').split() if t]


def _nota(alvo, candidato):
    """0 a 1: semelhança do texto (metade) + palavras DISTINTIVAS do nome da planilha achadas no cadastro (metade).
    Abreviação casa pelo começo da palavra ("A." de "Aires"); palavras genéricas (EMEF, Santo, Professora...) não contam."""
    import difflib
    texto = difflib.SequenceMatcher(None, ' '.join(alvo), ' '.join(candidato)).ratio()
    distintivas = [w for w in alvo if w not in GENERICAS]
    if not distintivas:
        return texto
    achadas = sum(1 for w in distintivas if any(b == w or (b.startswith(w) and (len(w) == 1 or len(w) >= 3)) for b in candidato))
    return 0.5 * texto + 0.5 * achadas / len(distintivas)


def detalhar_sugestoes(rede, nome, modalidade=None, quantas=3):
    """
    SUGESTÕES para a pessoa conferir (nunca aplicadas sozinhas), com o que ajuda a decidir: nota, modalidades, endereço e
    id. Escolas com vínculo na modalidade da planilha vêm primeiro. `risco` = as duas melhores estão próximas (homônimo).
    """
    alvo = _tokens(nome)
    linhas = []
    for e in Escola.objects.filter(rede=rede).prefetch_related('vinculos__modalidade'):
        modalidades = [v.modalidade for v in e.vinculos.all()]
        nota = _nota(alvo, _tokens(e.nome))
        da_modalidade = modalidade is not None and modalidade in modalidades
        linhas.append({'escola': e, 'id': e.pk, 'nota': round(nota, 3), 'da_modalidade': da_modalidade,
                       'modalidades': [m.nome for m in modalidades], 'endereco': e.endereco})
    linhas.sort(key=lambda l: (not l['da_modalidade'], -l['nota']))
    melhores = [l for l in linhas if l['nota'] > 0.45][:quantas]
    risco = len(melhores) > 1 and melhores[0]['da_modalidade'] == melhores[1]['da_modalidade'] \
        and melhores[0]['nota'] - melhores[1]['nota'] < 0.1
    return melhores, risco


def sugerir_escolas(rede, nome, quantas=3, modalidade=None):
    return [l['escola'] for l in detalhar_sugestoes(rede, nome, modalidade, quantas)[0]]


def confirmar_nome(rede, nome, escola, usuario):
    """A pessoa confirma que `nome` (da planilha) é a `escola`. Fica registrado quem confirmou."""
    if escola.rede_id != rede.pk:
        raise ValidationError('A escola é de outra rede.')
    if achar_escola(rede, nome) not in (None, escola):
        raise ValidationError(f'"{nome}" já corresponde a outra escola.')
    alternativo, _ = NomeAlternativo.objects.get_or_create(rede=rede, nome_normalizado=normalizar(nome),
                                                           defaults={'escola': escola, 'nome': nome, 'confirmado_por': usuario})
    return alternativo


def achar_modalidade(rede, rotulo):
    alvo = normalizar(rotulo)
    achadas = [m for m in Modalidade.objects.filter(rede=rede, ativa=True)
               if alvo in {normalizar(r) for r in (m.rotulos_planilha or [])} or normalizar(m.nome) == alvo]
    return achadas


def achar_produto(nome):
    alvo = normalizar(nome)
    achados = [p for p in Produto.objects.all() if normalizar(p.nome) == alvo]
    return achados[0] if len(achados) == 1 else None


# ─── Plano da semana ─────────────────────────────────────────────────────────

def planejar_semana(rede, lido):
    """Plano + diferença com o que já está no sistema. Pendências impedem aplicar."""
    pendencias = [f'Escola sem grupo na linha 1: {n}' for n in lido['sem_grupo']]
    escolas, modalidades, produtos = {}, {}, {}
    nao_identificadas = []
    for col, nome in lido['escolas'].items():
        escola = achar_escola(rede, nome)
        if escola is None:
            pendencias.append(f'Escola não identificada: "{nome}" (cadastre ou confirme o nome alternativo).')
            nao_identificadas.append({'nome': nome, 'sugestoes': sugerir_escolas(rede, nome)})
        escolas[col] = escola
    for rotulo in set(lido['grupos'].values()):
        achadas = achar_modalidade(rede, rotulo)
        if len(achadas) != 1:
            pendencias.append(f'Grupo "{rotulo}": ' + ('nenhuma modalidade com esse rótulo.' if not achadas else
                                                       f'mais de uma modalidade ({", ".join(map(str, achadas))}).'))
        modalidades[rotulo] = achadas[0] if len(achadas) == 1 else None
    for linha, nome in lido['produtos']:
        produto = achar_produto(nome)
        if produto is None:
            pendencias.append(f'Produto não identificado no cadastro: "{nome}".')
        produtos[linha] = produto
    novo = {}
    for (linha, col), qtd in lido['quantidades'].items():
        escola, modalidade, produto = escolas.get(col), modalidades.get(lido['grupos'].get(col)), produtos.get(linha)
        if not (escola and modalidade and produto):
            continue
        novo.setdefault((escola.pk, modalidade.pk), {})[produto.pk] = (qtd, linha)
    for (escola_id, modalidade_id) in novo:
        if not VinculoModalidade.objects.filter(escola_id=escola_id, modalidade_id=modalidade_id).exists():
            pendencias.append(f'{Escola.objects.get(pk=escola_id)} não tem vínculo com '
                              f'{Modalidade.objects.get(pk=modalidade_id)} (confira o cadastro).')
    documentos = []
    for d in lido['documentos']:
        for m in achar_modalidade(rede, d['rotulo']):
            documentos.append((m, d['empenhos'], d['notas']))
    # Diferença com o que já existe na semana.
    atuais = {(e.escola_id, e.modalidade_id): e for e in
              Entrega.objects.filter(rede=rede, data=lido['semana']).prefetch_related('itens')}
    mudancas, conflitos = [], []
    for chave in set(novo) | set(atuais):
        entrega, itens = atuais.get(chave), novo.get(chave, {})
        antes = {i.produto_id: i.quantidade_original for i in entrega.itens.all()} if entrega else {}
        depois = {p: q for p, (q, _) in itens.items()}
        if entrega and entrega.status == Entrega.CANCELADA and not depois:
            continue
        # Even an unchanged original quantity would reset a manual adjustment
        # in aplicar_semana(). Surface that conflict before any write.
        ajustados = [i for i in entrega.itens.all() if i.quantidade != i.quantidade_original] if entrega else []
        if antes != depois or ajustados or (entrega and entrega.status == Entrega.CANCELADA):
            descricao = {'escola': chave[0], 'modalidade': chave[1], 'antes': {str(k): str(v) for k, v in antes.items()},
                         'depois': {str(k): str(v) for k, v in depois.items()}}
            mudancas.append(descricao)
            if entrega and entrega.recibos.filter(status=Recibo.EMITIDO).exists():
                conflitos.append(f'{entrega}: já tem recibo emitido e a planilha muda as quantidades.')
            if ajustados:
                conflitos.append(f'{entrega}: tem ajuste manual ({", ".join(str(i.produto) for i in ajustados)}) '
                                 'que a nova planilha substitui.')
    return {'semana': lido['semana'], 'pendencias': pendencias, 'conflitos': conflitos, 'mudancas': mudancas,
            'novo': novo, 'documentos': documentos, 'primeira_vez': not atuais, 'nao_identificadas': nao_identificadas}


def receber_arquivo(rede, tipo, nome, conteudo, usuario):
    """Guarda o arquivo (ou devolve a importação já existente do MESMO arquivo, sem importar de novo)."""
    sha = hashlib.sha256(conteudo).hexdigest()
    existente = Importacao.objects.filter(rede=rede, sha256=sha).first()
    if existente:
        return existente, False
    imp = Importacao(rede=rede, tipo=tipo, nome_original=nome[:255], sha256=sha, criada_por=usuario)
    imp.arquivo.save(f'{sha[:16]}_{nome[-80:]}', ContentFile(conteudo), save=False)
    imp.save()
    return imp, True


def aplicar_semana(importacao, usuario, motivo=''):
    """Aplica a planilha da semana. Primeira vez: sem motivo. Versão corrigida: exige motivo e não pode ter conflito."""
    if importacao.status != Importacao.PENDENTE:
        raise ValidationError(f'Esta importação já está {importacao.get_status_display().lower()}.')
    rede = importacao.rede
    lido = ler_semana(importacao.arquivo.open('rb').read())
    plano = planejar_semana(rede, lido)
    if plano['pendencias']:
        raise ValidationError(['Resolva antes de aplicar:'] + plano['pendencias'])
    if plano['conflitos']:
        raise ValidationError(['A planilha conflita com o que já foi feito:'] + plano['conflitos'])
    if not plano['primeira_vez'] and plano['mudancas'] and len((motivo or '').strip()) < 10:
        raise ValidationError('Esta semana já foi importada: informe o motivo da nova versão (ex.: correção da SMED).')
    semana = plano['semana']
    with transaction.atomic():
        for (escola_id, modalidade_id), itens in plano['novo'].items():
            escola = Escola.objects.get(pk=escola_id)
            vinculo = VinculoModalidade.objects.filter(escola=escola, modalidade_id=modalidade_id).first()
            entrega, criada = Entrega.objects.get_or_create(
                rede=rede, data=semana, escola=escola, modalidade_id=modalidade_id,
                defaults={'rota': (vinculo.rota if vinculo and vinculo.rota_id else escola.rota_padrao),
                          'importacao': importacao})
            if not criada:
                entrega.status, entrega.importacao, entrega.motivo = Entrega.PROGRAMADA, importacao, motivo[:250]
                entrega._change_reason = f'planilha {importacao.nome_original}'[:100]
                entrega.save()
            atuais = {i.produto_id: i for i in entrega.itens.all()}
            for produto_id, (qtd, linha) in itens.items():
                item = atuais.pop(produto_id, None) or ItemEntrega(entrega=entrega, produto_id=produto_id)
                item.quantidade_original = item.quantidade = qtd
                item.ordem, item.fonte, item.motivo = linha, f'{importacao.nome_original} / PEDIDOS linha {linha}', ''
                item._change_reason = f'planilha {importacao.nome_original}'[:100]
                item.save()
            for item in atuais.values():      # saiu da planilha: fica zerado (histórico preservado)
                item.quantidade_original = item.quantidade = Decimal('0')
                item.motivo = f'retirado na planilha {importacao.nome_original}'[:250]
                item.save()
        for entrega in Entrega.objects.filter(rede=rede, data=semana).exclude(
                pk__in=[e.pk for e in Entrega.objects.filter(rede=rede, data=semana)
                        if (e.escola_id, e.modalidade_id) in plano['novo']]):
            if entrega.itens.filter(quantidade__gt=0).exists():
                entrega.itens.update(quantidade=Decimal('0'), quantidade_original=Decimal('0'))
                entrega.motivo = f'fora da planilha {importacao.nome_original}'[:250]
                entrega.save()
        for modalidade, empenhos, notas in plano['documentos']:
            DocumentosSemana.objects.update_or_create(rede=rede, data=semana, modalidade=modalidade,
                                                      defaults={'empenhos': empenhos, 'notas': notas})
        importacao.status, importacao.semana, importacao.motivo = Importacao.APLICADA, semana, (motivo or '')[:250]
        importacao.resumo = {'entregas': len(plano['novo']), 'mudancas': len(plano['mudancas'])}
        importacao.save()
    return plano


# ─── Plano do cadastro ───────────────────────────────────────────────────────

def _base(nome):
    """Nome sem o sufixo de programa (" - EJA"): só para APONTAR possível mesma escola, nunca para juntar."""
    n = normalizar(nome)
    for sufixo in (' - eja', ' eja'):
        if n.endswith(sufixo):
            return n[: -len(sufixo)].strip()
    return n


def planejar_cadastros(rede, lido):
    linhas, pendencias = [], []
    por_base = {}
    for l in lido['linhas']:
        por_base.setdefault(_base(l['escola']), []).append(l['escola'])
    for l in lido['linhas']:
        modalidades = achar_modalidade(rede, l['modalidade'])
        escola = achar_escola(rede, l['escola'])
        parecidas = sorted({n for n in por_base[_base(l['escola'])] if normalizar(n) != normalizar(l['escola'])})
        situacao = 'existente' if escola else ('confirmar' if parecidas else 'nova')
        if len(modalidades) != 1:
            pendencias.append(f'Linha {l["linha"]}: modalidade "{l["modalidade"]}" sem correspondência única.')
        linhas.append(dict(l, escola_existente=escola.pk if escola else None, situacao=situacao, parecidas=parecidas,
                           modalidade_id=modalidades[0].pk if len(modalidades) == 1 else None))
    return {'linhas': linhas, 'pendencias': pendencias,
            'confirmar': [l for l in linhas if l['situacao'] == 'confirmar']}


def aplicar_cadastros(importacao, usuario, decisoes=None):
    """
    Cria escolas, rotas que faltam e vínculos. `decisoes` = {nome na planilha: id da escola | 'nova' |
    'igual:<outro nome da planilha>'} para os nomes parecidos com outro (ex.: "EMEF X - EJA" é a "EMEF X" recebendo
    EJA): sem decisão, a linha não é aplicada.
    """
    decisoes = decisoes or {}
    rede = importacao.rede
    plano = planejar_cadastros(rede, ler_cadastros(importacao.arquivo.open('rb').read()))
    if plano['pendencias']:
        raise ValidationError(['Resolva antes de aplicar:'] + plano['pendencias'])
    faltam = [l['escola'] for l in plano['confirmar'] if l['escola'] not in decisoes]
    if faltam:
        raise ValidationError(['Decida se estes nomes são escolas novas ou nomes de uma escola já listada:'] + faltam)
    criadas = vinculos = 0
    escola_da_linha = {}
    adiadas = [l for l in plano['linhas'] if str(decisoes.get(l['escola'], '')).startswith('igual:')]
    with transaction.atomic():
        for l in [l for l in plano['linhas'] if l not in adiadas] + adiadas:
            decisao = str(decisoes.get(l['escola'], ''))
            rota = Rota.objects.get_or_create(rede=rede, numero=l['rota'])[0] if l['rota'] is not None else None
            if decisao.startswith('igual:'):
                outra = escola_da_linha.get(normalizar(decisao[6:])) or achar_escola(rede, decisao[6:])
                if outra is None:
                    raise ValidationError(f'"{l["escola"]}": a escola "{decisao[6:]}" não está na planilha nem no cadastro.')
                confirmar_nome(rede, l['escola'], outra, usuario)
                _, novo = VinculoModalidade.objects.get_or_create(escola=outra, modalidade_id=l['modalidade_id'],
                                                                  defaults={'ordem': l['linha'], 'rota': rota})
                vinculos += novo
                continue
            decisao = decisoes.get(l['escola'])
            if l['escola_existente']:
                escola = Escola.objects.get(pk=l['escola_existente'])
            elif decisao not in (None, 'nova'):
                escola = Escola.objects.get(pk=int(decisao), rede=rede)
                NomeAlternativo.objects.get_or_create(rede=rede, nome_normalizado=normalizar(l['escola']),
                                                      defaults={'escola': escola, 'nome': l['escola'],
                                                                'confirmado_por': usuario})
            else:
                escola, nova = Escola.objects.get_or_create(rede=rede, nome=' '.join(l['escola'].split()),
                                                            defaults={'endereco': l['endereco'], 'rota_padrao': rota})
                criadas += nova
            escola_da_linha[normalizar(l['escola'])] = escola
            _, novo = VinculoModalidade.objects.get_or_create(escola=escola, modalidade_id=l['modalidade_id'],
                                                              defaults={'ordem': l['linha'], 'rota': rota})
            vinculos += novo
        importacao.status = Importacao.APLICADA
        importacao.resumo = {'escolas_criadas': criadas, 'vinculos_criados': vinculos}
        importacao.save()
    return importacao.resumo
