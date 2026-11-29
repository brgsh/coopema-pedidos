"""
Leitura das alterações da semana da SMED pelo assistente local (serviço coopema-llm).

O documento chega (.doc, .docx, .pdf, e-mail salvo), o texto é extraído (recibos/leitura.py) e o modelo transforma
cada frase em determinações. Cada determinação vira uma PROPOSTA (AlteracaoItem, origem "assistente") com o trecho
do documento e os pontos a conferir; ninguém aplica nada sem uma pessoa olhar. Escola e produto são casados com o
cadastro pelas mesmas regras das planilhas (nome exato ou nome alternativo confirmado; semelhança só como sugestão,
sempre com aviso). Escola não identificada fica vazia: a proposta não se aplica e deve ser lançada corrigida.

Regras da COOPEMA (gestão, 29/11/2026):
- "entregar X kg": substitui a quantidade programada; sem programação daquele produto, acrescenta. Só soma quando o
  documento diz "aumentar".
- "EMEI Nossa Senhora" é sempre a EMEI Nossa Senhora dos Anjos.
"""
import difflib
import logging
import re
import time
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.exceptions import ValidationError

from assistente import servico
from assistente.models import Sugestao
from pedidos.models import Produto

from . import alteracoes as alt
from . import importacao as imp
from . import leitura
from . import smed_servicos as ss
from .models import AlteracaoItem, Entrega, Escola, Modalidade, VinculoModalidade, normalizar

log = logging.getLogger(__name__)
TAREFA = 'recibos.alteracao'
LIMITE = 1800  # segundos: documento longo leva alguns minutos no processador
GRUPOS = {'EMEI': ['emei'], 'EMEF': ['emef'], 'EJA': ['eja'], 'QUILOMBOLA': ['quilombolas'],
          'FILANTROPICAS_I': ['filantropica-i'], 'FILANTROPICAS_II': ['filantropica-ii'],
          'FILANTROPICAS': ['filantropica-i', 'filantropica-ii'], 'TODOS': None}
ACOES = ['cancelar', 'reduzir', 'diminuir', 'aumentar', 'entregar', 'cancelar_escola', 'observar']
APELIDOS = {'emei nossa senhora': 'EMEI Nossa Senhora dos Anjos', 'nossa senhora': 'EMEI Nossa Senhora dos Anjos'}
SEMELHANCA_MINIMA = 0.72


def esquema():
    produto = {'type': 'object', 'properties': {
        'nome': {'type': 'string'}, 'quantidade': {'type': ['number', 'null']},
        'unidade': {'enum': ['kg', 'unidade', 'molho', None]}}, 'required': ['nome', 'quantidade', 'unidade']}
    data = {'type': ['string', 'null'], 'pattern': '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'}
    det = {'type': 'object', 'properties': {
        'linha': {'type': 'integer'}, 'acao': {'enum': ACOES},
        'escola': {'type': ['string', 'null']}, 'grupo': {'enum': list(GRUPOS) + [None]},
        'produtos': {'type': 'array', 'items': produto}, 'fator': {'type': ['number', 'null']},
        'semana': data, 'ate': data}, 'required': ['linha', 'acao', 'escola', 'grupo', 'produtos', 'fator', 'semana', 'ate']}
    return {'type': 'object', 'properties': {'determinacoes': {'type': 'array', 'items': det}},
            'required': ['determinacoes']}


def instrucoes(semana):
    return f"""Você lê os documentos de alteração da semana que a SMED de Gravataí manda para a cooperativa COOPEMA
(entregas de alimentos às escolas). O documento vem com as linhas numeradas. Semana do documento: {semana.isoformat()}
(segunda-feira). Devolva uma determinação para cada ordem do documento, com o número da linha (linha).

acao:
- cancelar: cancelar um ou mais produtos numa escola ("cancelar a beterraba e o repolho").
- cancelar_escola: cancelar todas as planilhas/entregas da escola.
- reduzir: reduzir proporcionalmente ("reduzir metade", "pela metade" -> fator 0.5). Sem produto ("metade de todas
  as planilhas") -> produtos vazio.
- diminuir: tirar uma quantidade ("reduzir 5 kg de cenoura", "diminuir 3 kg") -> produtos com quantidade.
- aumentar: somar uma quantidade ("aumentar 2 kg de cebola").
- entregar: entregar uma quantidade ("entregar 3 kg de beterraba", "entregar 0,5 kg de brócolis").
- observar: aviso que não muda entrega de escola ("Planilha, em anexo, de 153 kg de CUCA", observações,
  reclamações, planilha nova para um grupo inteiro).
Uma frase com vários produtos é UMA determinação com vários itens em produtos. Uma frase com duas ordens
("cancelar a batata doce. Reduzir 5 kg de cenoura") vira DUAS determinações com a mesma linha.

escola: o nome como está escrito (com EMEI/EMEF/CEI/Escola). Ordem para um grupo inteiro ("todas as EMEIS",
"todas as escolas do Fundamental", "todas as Filantrópicas I e II") -> escola null e grupo.
grupo: o grupo dito na frase ou no título da seção (EMEIS -> EMEI; FUNDAMENTAL/EMEFS -> EMEF; EJA; QUILOMBOLA;
Filantrópicas I -> FILANTROPICAS_I; II -> FILANTROPICAS_II; I e II -> FILANTROPICAS); null se não houver.
semana: a data escrita na frase ("semana do dia 20.07.2026" -> 2026-07-20; "semana de 06 de julho" -> 2026-07-06);
null se a frase não diz. ate: última semana quando a ordem vale por um período ("fevereiro e março", "até 02/03");
senão null.
Ignore cabeçalho (De/Para), títulos de seção vazios e a linha de local e data. Não invente."""


# ─── Formato enxuto (padrão): chaves curtas e só o que foi dito ─────────────
# O modelo escreve uns 5 tokens por segundo no processador; cada determinação no formato antigo tinha ~90 tokens
# (nomes longos e todos os campos vazios como null). No enxuto, ~40: a leitura fica perto de duas vezes mais rápida.

def esquema_enxuto():
    data = {'type': 'string', 'pattern': '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'}
    produto = {'type': 'object', 'properties': {'nome': {'type': 'string'}, 'quantidade': {'type': ['number', 'null']}},
               'required': ['nome', 'quantidade'], 'additionalProperties': False}
    det = {'type': 'object', 'properties': {
        'linha': {'type': 'integer'}, 'acao': {'enum': ACOES}, 'escola': {'type': ['string', 'null']},
        'produtos': {'type': 'array', 'items': produto}, 'grupo': {'enum': list(GRUPOS)},
        'fator': {'type': 'number'}, 'semana': data, 'ate': data},
        'required': ['linha', 'acao', 'escola', 'produtos'], 'additionalProperties': False}
    return {'type': 'object', 'properties': {'determinacoes': {'type': 'array', 'items': det}},
            'required': ['determinacoes'], 'additionalProperties': False}


def instrucoes_enxutas(semana):
    """As mesmas regras do formato completo; grupo, fator, semana e ate só aparecem quando a frase diz."""
    texto = instrucoes(semana)
    texto = texto.replace('null se não houver.', 'omita se não houver.')
    texto = texto.replace("null se a frase não diz. ate: última semana quando a ordem vale por um período "
                          "(\"fevereiro e março\", \"até 02/03\");\nsenão null.",
                          "omita se a frase não diz ou se é a semana do documento. ate: última semana quando a ordem "
                          "vale por um período\n(\"fevereiro e março\", \"até 02/03\"); senão omita.")
    return texto + (f'\nOmita fator, semana, ate e grupo quando a frase não os diz; semana igual a {semana.isoformat()} '
                    'também se omite. escola e produtos sempre aparecem (escola null para ordem de grupo; produtos '
                    '[] quando não há produto). "reduzir 5 kg" é diminuir; "reduzir metade" é reduzir com fator 0.5.')


def expandir(curto):
    """Formato de chaves curtas (versão experimental) -> dicionário do formato completo."""
    return {'linha': curto.get('l'), 'acao': curto.get('a'), 'escola': curto.get('e'), 'grupo': curto.get('g'),
            'produtos': [{'nome': p.get('n'), 'quantidade': p.get('q'), 'unidade': None} for p in curto.get('p') or []],
            'fator': curto.get('f'), 'semana': curto.get('s'), 'ate': curto.get('t')}


def _numerar(texto):
    return '\n'.join(f'{n}: {l}' for n, l in enumerate(texto.split('\n'), 1))


def _data(valor):
    try:
        return date.fromisoformat(valor) if valor else None
    except ValueError:
        return None


def _decimal(valor):
    try:
        d = Decimal(str(valor))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return d if d > 0 else None


ABREVIACOES = {'nsa': 'nossa', 'nsra': 'nossa senhora', 'sra': 'senhora', 'sto': 'santo', 'sta': 'santa',
               'prof': 'professora', 'profa': 'professora', 'pres': 'presidente', 'pe': 'padre'}
SEM_PESO = {'especial', 'civico', 'militar', 'civico-militar'}


def limpar_nome(nome):
    """Como os documentos escrevem x como o cadastro chama: abreviações por extenso, sem "Especial"/"Cívico Militar"."""
    palavras = []
    for p in normalizar(nome).replace('.', ' ').split():
        if p in SEM_PESO:
            continue
        palavras.append(ABREVIACOES.get(p, p))
    return ' '.join(palavras)


def achar_escola(rede, nome, codigos):
    """(escola|None, aviso|None). Exato ou nome confirmado; senão a melhor semelhança, com aviso; nunca em silêncio."""
    nome = (nome or '').strip()
    if not nome:
        return None, None
    nome = APELIDOS.get(normalizar(nome), nome)
    exata = imp.achar_escola(rede, nome)
    if exata:
        return exata, None
    limpo = limpar_nome(nome)
    exata = imp.achar_escola(rede, APELIDOS.get(limpo, limpo))
    if exata:
        return exata, f'Escola "{nome}" identificada como {exata.nome}.'
    nome_original, nome = nome, limpo
    modalidade = Modalidade.objects.filter(rede=rede, codigo__in=codigos).first() if codigos else None
    melhores, risco = imp.detalhar_sugestoes(rede, nome, modalidade, quantas=3)
    nomes = ', '.join(l['escola'].nome for l in melhores) or 'nenhuma parecida'
    if melhores and melhores[0]['nota'] >= SEMELHANCA_MINIMA and not risco:
        return melhores[0]['escola'], (f'Escola "{nome_original}" identificada por semelhança como '
                                       f'{melhores[0]["escola"].nome}.')
    return None, f'Escola "{nome_original}" não identificada no cadastro (parecidas: {nomes}). Lance à mão, corrigida.'


def achar_produto(rede, nome):
    """(produto|None, aviso|None). Nome confirmado/exato; depois o produto cujo nome está contido ou é parecido."""
    nome = ' '.join((nome or '').split())
    if not nome:
        return None, None
    exato = ss.achar_produto(rede, nome)
    if exato:
        return exato, None
    alvo = normalizar(nome)
    produtos = list(Produto.objects.all())
    contidos = [p for p in produtos if normalizar(p.nome) and alvo.startswith(normalizar(p.nome) + ' ')]
    if len(contidos) == 1:
        return contidos[0], f'Produto "{nome}" entendido como {contidos[0].nome}.'
    notas = sorted(((difflib.SequenceMatcher(None, alvo, normalizar(p.nome)).ratio(), p) for p in produtos),
                   key=lambda x: -x[0])
    if notas and notas[0][0] >= 0.92 and (len(notas) == 1 or notas[0][0] - notas[1][0] >= 0.1):
        return notas[0][1], f'Produto "{nome}" entendido como {notas[0][1].nome}.'
    return None, f'Produto "{nome}" não identificado no cadastro.'


def _modalidade_da_escola(escola, codigos):
    mods = [v.modalidade for v in VinculoModalidade.objects.filter(escola=escola).select_related('modalidade')]
    if codigos:
        do_grupo = [m for m in mods if m.codigo in codigos]
        if len(do_grupo) == 1:
            return do_grupo[0], None
        if not do_grupo and mods:
            return (mods[0] if len(mods) == 1 else None), (
                f'O documento põe a escola em {"/".join(codigos).upper()}, mas ela recebe em '
                f'{", ".join(m.nome for m in mods)}. Confira.')
    return (mods[0] if len(mods) == 1 else None), None


def _criar(alteracao, usuario, linha, **campos):
    """Cria a proposta; regra não atendida vira "observar" com o motivo nos avisos (nada se perde)."""
    avisos = campos.pop('avisos', [])
    item = AlteracaoItem(alteracao=alteracao, criado_por=usuario, origem=AlteracaoItem.ASSISTENTE,
                         texto=linha[:300] or '(linha vazia)', **campos)
    try:
        alt.validar(item)
    except ValidationError as e:
        avisos.append(f'Não deu para montar a determinação: {" ".join(e.messages)}')
        item.tipo, item.produto, item.fator, item.quantidade = AlteracaoItem.OBSERVAR, None, None, None
    item.avisos = avisos
    try:
        item.antes, item.depois = alt.previa(item)
    except Exception:  # prévia é só informativa
        item.antes, item.depois = {}, {}
    item.save()
    return item


TIPO = {'cancelar': AlteracaoItem.CANCELAR_PRODUTO, 'reduzir': AlteracaoItem.REDUZIR,
        'diminuir': AlteracaoItem.DIMINUIR, 'aumentar': AlteracaoItem.AUMENTAR, 'entregar': AlteracaoItem.FIXAR,
        'cancelar_escola': AlteracaoItem.CANCELAR_ESCOLA, 'observar': AlteracaoItem.OBSERVAR}


def propor(alteracao, usuario, linhas, det):
    """Uma determinação do modelo -> propostas. Devolve a lista criada."""
    n = det.get('linha') or 0
    linha = linhas[n - 1] if 1 <= n <= len(linhas) else ''
    acao = det.get('acao')
    if acao not in TIPO or not linha:
        return []
    avisos = []
    semana, ate = _data(det.get('semana')), _data(det.get('ate'))
    escrita = semana_escrita(linha)
    if escrita and not semana:  # a data está na frase: vale ela, mesmo que o modelo não a repita
        semana = escrita
    if semana and semana != alteracao.data and not ate and TIPO[acao] != AlteracaoItem.OBSERVAR:
        avisos.append(f'A frase fala da semana de {semana:%d/%m/%Y}, mas o documento é da semana de '
                      f'{alteracao.data:%d/%m/%Y}. Confira (pode ser cópia do documento anterior).')
    comuns = {'semana': semana if semana and semana != alteracao.data else None, 'ate': ate if ate and ate != semana else None}
    grupo = det.get('grupo') or (grupo_do_texto(linha) if not det.get('escola') else None)
    codigos = GRUPOS.get(grupo) if grupo else None
    det = {**det, 'grupo': grupo}
    tipo = TIPO[acao]
    if re.search(r'planilha[s]?,?\s+(em\s+)?anexo|conforme\s+planilha', normalizar(linha)):
        tipo = AlteracaoItem.OBSERVAR  # planilha nova vem pela importação dos lotes, não por determinação
    if tipo == AlteracaoItem.OBSERVAR:
        if 'planilha' in normalizar(linha):
            avisos.append('Planilha nova anexada ao e-mail: entra pela importação dos lotes da SMED, não aqui.')
        return [_criar(alteracao, usuario, linha, tipo=tipo, avisos=avisos, **comuns)]
    fator = _decimal(det.get('fator'))
    if tipo == AlteracaoItem.REDUZIR and fator is None:
        if 'metade' in normalizar(linha):
            fator = Decimal('0.5')
        elif any(_decimal(p.get('quantidade')) for p in det.get('produtos') or []):
            tipo = AlteracaoItem.DIMINUIR  # "reduzir 5 kg" = tirar 5 kg
    produtos = []
    for p in det.get('produtos') or []:
        produto, aviso = achar_produto(alteracao.rede, p.get('nome'))
        if aviso:
            avisos_p = [aviso]
        else:
            avisos_p = []
        produtos.append((produto, _decimal(p.get('quantidade')), p.get('nome'), avisos_p))
    if not det.get('escola') and det.get('grupo'):
        return _propor_grupo(alteracao, usuario, linha, tipo, codigos, produtos, fator, avisos, comuns)
    escola, aviso = achar_escola(alteracao.rede, det.get('escola'), codigos)
    if aviso:
        avisos.append(aviso)
    elif escola is None:
        avisos.append('A frase não diz a escola (ordem geral ou para vários programas): confira e lance à mão.')
    modalidade = None
    if escola:
        modalidade, aviso = _modalidade_da_escola(escola, codigos)
        if aviso:
            avisos.append(aviso)
    base = {'tipo': tipo, 'escola': escola, 'modalidade': modalidade, **comuns}
    if tipo == AlteracaoItem.CANCELAR_ESCOLA or (tipo == AlteracaoItem.REDUZIR and not produtos):
        return [_criar(alteracao, usuario, linha, fator=fator if tipo == AlteracaoItem.REDUZIR else None,
                       avisos=list(avisos), **base)]
    criados = []
    for produto, quantidade, nome, avisos_p in produtos:
        extra = list(avisos) + avisos_p
        if produto is None and tipo in alt.COM_PRODUTO + (AlteracaoItem.REDUZIR,):
            extra.append(f'Sem produto "{nome}" no cadastro: lance à mão.')
        criados.append(_criar(alteracao, usuario, linha, produto=produto,
                              fator=fator if tipo == AlteracaoItem.REDUZIR else None,
                              quantidade=quantidade if tipo in alt.COM_QUANTIDADE else None, avisos=extra, **base))
    return criados


def _propor_grupo(alteracao, usuario, linha, tipo, codigos, produtos, fator, avisos, comuns):
    """Ordem para um grupo inteiro: uma proposta por escola do grupo que tem o produto programado na semana."""
    if tipo not in (AlteracaoItem.CANCELAR_PRODUTO, AlteracaoItem.REDUZIR) or not produtos:
        avisos.append('Ordem para um grupo inteiro: confira e lance à mão o que for preciso (pode ser planilha nova).')
        return [_criar(alteracao, usuario, linha, tipo=AlteracaoItem.OBSERVAR, avisos=avisos, **comuns)]
    inicio = comuns['semana'] or alteracao.data
    fim = (comuns['ate'] or inicio)
    filtro = {'rede': alteracao.rede, 'data__range': (inicio, fim + timedelta(days=6)),
              'status': Entrega.PROGRAMADA}
    if codigos:
        filtro['modalidade__codigo__in'] = codigos
    criados = []
    for produto, _, nome, avisos_p in produtos:
        if produto is None:
            criados.append(_criar(alteracao, usuario, linha, tipo=AlteracaoItem.OBSERVAR,
                                  avisos=avisos + avisos_p + [f'Sem produto "{nome}" no cadastro.'], **comuns))
            continue
        pares = (Entrega.objects.filter(itens__produto=produto, **filtro)
                 .values_list('escola_id', 'modalidade_id').distinct())
        if not pares:
            criados.append(_criar(alteracao, usuario, linha, tipo=AlteracaoItem.OBSERVAR, avisos=avisos + avisos_p + [
                f'Nenhuma escola do grupo tem {produto} programado nessa semana.'], **comuns))
        for escola_id, modalidade_id in sorted(set(pares)):
            criados.append(_criar(alteracao, usuario, linha, tipo=tipo, escola=Escola.objects.get(pk=escola_id),
                                  modalidade=Modalidade.objects.get(pk=modalidade_id), produto=produto, fator=fator,
                                  avisos=avisos + avisos_p + ['Parte de uma ordem para o grupo inteiro.'], **comuns))
    return criados


def ler(alteracao, usuario):
    """Extrai o texto e pede a leitura em segundo plano. Devolve a Sugestao ou None (sem texto para ler)."""
    try:
        alteracao.documento.open('rb')
        conteudo = alteracao.documento.read()
        alteracao.documento.close()
        texto = leitura.texto(alteracao.nome_original, conteudo)
    except leitura.SemTexto as e:
        alteracao.leitura = f'Sem leitura automática: {e} Lance as determinações à mão.'[:300]
        alteracao.save(update_fields=['leitura'])
        return None
    linhas = texto.split('\n')
    frases = estimar_frases(linhas)
    alteracao.leitura = f'Na fila do assistente: ~{frases} frase(s) a ler.' if frases else 'Na fila do assistente.'
    alteracao.save(update_fields=['leitura'])
    AlteracaoSemana = type(alteracao)

    def andamento(parcial, segundos):
        lidas = parcial.count('"linha"') + parcial.count('"l"')
        estimativa = ''
        if lidas and frases > lidas:
            restam = round(segundos / lidas * (frases - lidas))
            estimativa = f'; faltam ~{_tempo(restam)}'
        texto_andamento = f'Lendo com o assistente… {lidas} de ~{frases} frase(s) em {_tempo(segundos)}{estimativa}.'
        AlteracaoSemana.objects.filter(pk=alteracao.pk).update(leitura=texto_andamento[:300])

    def converter(saida):
        criados = []
        dets = saida.get('determinacoes') if 'determinacoes' in saida else [expandir(c) for c in saida.get('d') or []]
        for det in dets or []:
            try:
                criados += propor(alteracao, usuario, linhas, det)
            except Exception:  # uma frase ruim não derruba as outras
                log.exception('Determinação não convertida: %s', det)
        conferir = sum(1 for c in criados if c.avisos or c.escola_id is None)
        alteracao.leitura = (f'O assistente propôs {len(criados)} determinação(ões) em {_tempo(round(time.monotonic() - inicio))}; '
                             f'{conferir} com pontos a conferir. Nada foi aplicado: confira cada uma antes de aplicar.')[:300]
        alteracao.save(update_fields=['leitura'])
        return {'propostas': [c.pk for c in criados]}

    def preparar(sugestao):
        nonlocal inicio
        inicio = time.monotonic()
        opcoes = {'max_tokens': 4000, 'timeout': 1500, 'ao_progresso': andamento}
        if getattr(settings, 'ASSISTENTE_FORMATO_ALTERACOES', 'enxuto') == 'completo':
            return instrucoes(alteracao.data), esquema(), converter, opcoes
        return instrucoes_enxutas(alteracao.data), esquema_enxuto(), converter, opcoes

    inicio = time.monotonic()

    s = servico.pedir(TAREFA, usuario, _numerar(texto), {'alteracao': alteracao.pk}, preparar)
    if s.status == Sugestao.ERRO:
        alteracao.leitura = f'Leitura automática falhou: {s.erro} Lance as determinações à mão.'[:300]
        alteracao.save(update_fields=['leitura'])
    return s


DATA_ESCRITA = re.compile(r'\b(\d{1,2})[./](\d{1,2})[./](\d{4})\b')
GRUPOS_NO_TEXTO = (('FILANTROPICAS', r'filantr\S*\s+i\s+e\s+ii'), ('FILANTROPICAS_II', r'filantr\S*\s+ii\b'),
                   ('FILANTROPICAS_I', r'filantr\S*\s+i\b'), ('FILANTROPICAS', r'filantr'),
                   ('EMEI', r'\bemeis\b|todas as emei'), ('EMEF', r'\bemefs\b|fundamental|todas as emef'),
                   ('EJA', r'\beja\b'), ('QUILOMBOLA', r'quilombol'), ('TODOS', r'todos os programas'))


def semana_escrita(linha):
    """A data de "semana do dia 20.07.2026" escrita na frase (a segunda-feira daquela semana), ou None."""
    m = DATA_ESCRITA.search(linha)
    if not m or not re.search(r'semana', normalizar(linha)):
        return None
    try:
        d = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None
    return d - timedelta(days=d.weekday())


def grupo_do_texto(linha):
    t = normalizar(linha)
    return next((g for g, padrao in GRUPOS_NO_TEXTO if re.search(padrao, t)), None)


CABECALHO = re.compile(r'^(de|para|assunto|data|remetente|fonte)\s*:|^gravata[ií],|^(emeis?|emefs?|fundamental|eja|'
                       r'quilombolas?|filantr[oó]picas?( i+| i e ii)?|observa[cç][oõ]es|reclama[cç][oõ]es)\s*:?\s*$',
                       re.IGNORECASE)


def estimar_frases(linhas):
    """Quantas ordens o documento tem, mais ou menos: frases fora do cabeçalho; frase com duas ordens conta duas."""
    total = 0
    for l in linhas:
        if CABECALHO.search(l.strip()) or len(l.strip()) < 15:
            continue
        total += 1 + len(re.findall(r'\.\s+(reduzir|diminuir|aumentar|cancelar|entregar)\b', l, re.IGNORECASE))
    return total


def _tempo(segundos):
    m, s = divmod(max(0, int(segundos)), 60)
    return f'{m} min {s:02d} s' if m else f'{s} s'


def atualizar(alteracao):
    """Leitura que ficou pendurada (servidor reiniciado no meio) volta a dizer a verdade."""
    if not alteracao.leitura.startswith(('Lendo', 'Na fila')):
        return
    s = Sugestao.objects.filter(tarefa=TAREFA, contexto__alteracao=alteracao.pk).order_by('-criado_em').first()
    if s is None or servico.situacao(s, LIMITE) == Sugestao.ERRO:
        alteracao.leitura = 'Leitura automática não terminou. Lance as determinações à mão.'
        alteracao.save(update_fields=['leitura'])
