"""
Contratos e Autorizações de Fornecimento (AF) dos colégios estaduais, lidos pelo assistente local.

- Contrato (PDF, um por colégio por semestre/chamada): o assistente lê a tabela de produtos (quantidade e preço) e
  monta o RASCUNHO das cotas. Conferências por regra: soma dos itens × valor total do contrato e quantidade × preço.
  A pessoa escolhe o contrato (ou a chamada, para criar) e grava as cotas; cada mudança fica no histórico.
- AF (PDF, emitida pelo colégio por entrega ou período): o assistente lê número, data e itens; o sistema compara com o
  pedido do colégio naquela entrega e mostra as diferenças. A pessoa anexa a AF ao pedido (número e arquivo); as
  quantidades do pedido não mudam sozinhas.

Os formatos variam de colégio para colégio: por isso o assistente, e não uma regra fixa. Nada sai do servidor.
"""
import hashlib
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from assistente import servico
from assistente.models import Documento, Sugestao
from recibos import leitura

from . import nomes_produto as np
from .models import Chamada, Cliente, ClienteProduto, Contrato, NomeProdutoComprador, Pedido, Produto

CONTRATO, AF = 'estado.contrato', 'estado.af'
TIPOS = {CONTRATO: 'Contrato do colégio', AF: 'Autorização de Fornecimento (AF)'}
SEM_PESO = {'e', 'ee', 'eee', 'eeem', 'eeef', 'eeeb', 'escola', 'estadual', 'ensino', 'medio', 'fundamental',
            'de', 'da', 'do', 'dos', 'das', 'colegio', 'instituto', 'educacao', 'basica', 'eem', 'eef', 'professor',
            'professora', 'prof', 'dr', 'doutor'}


def _norm(texto):
    import unicodedata
    t = unicodedata.normalize('NFKD', str(texto or '')).encode('ascii', 'ignore').decode().lower()
    return ' '.join(re.sub(r'[^a-z0-9 ]', ' ', t).split())


def _dec(valor):
    try:
        d = Decimal(str(valor))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return d if d >= 0 else None


def _data(valor):
    try:
        return date.fromisoformat(valor) if valor else None
    except ValueError:
        return None


def achar_produto(nome):
    """(produto|None, aviso|None) pela regra única (pedidos.nomes_produto), com os nomes já confirmados do Estado."""
    return tuple(np.achar(NomeProdutoComprador.ESTADO, nome))


def _distintivas(nome):
    return {w for w in _norm(nome).split() if w not in SEM_PESO and len(w) > 1}


CNPJ_COMPARTILHADO = {'92941681000100'}  # Estado do RS (Secretaria da Educação): vem em todos os colégios


def achar_colegio(nome, cnpj):
    """
    (cliente|None, aviso|None) pelo NOME: fração das palavras distintivas do cadastro achadas no documento. O CNPJ só
    desempata, e o da Secretaria da Educação (igual para todos os colégios) é ignorado; CNPJ que contradiz o nome
    nunca decide.
    """
    alvo = _distintivas(nome)
    notas = []
    for c in Cliente.objects.all():
        nomes = _distintivas(c.nome)
        if nomes:
            notas.append((len(alvo & nomes) / len(nomes), len(alvo & nomes), c))
    notas.sort(key=lambda x: (-x[0], -x[1]))
    digitos = re.sub(r'\D', '', cnpj or '')
    por_cnpj = None
    if len(digitos) == 14 and digitos not in CNPJ_COMPARTILHADO:
        achados = [c for c in Cliente.objects.all() if re.sub(r'\D', '', c.documento or '') == digitos]
        por_cnpj = achados[0] if len(achados) == 1 else None
    if notas and notas[0][0] >= 0.99 and (len(notas) == 1 or notas[1][0] < 0.99 or notas[0][1] > notas[1][1]):
        escolhido = notas[0][2]
        if por_cnpj and por_cnpj != escolhido:
            return escolhido, f'O nome indica {escolhido.nome}, mas o CNPJ é de {por_cnpj.nome}. Confira.'
        return escolhido, None if por_cnpj == escolhido else f'Colégio identificado pelo nome: {escolhido.nome}.'
    if por_cnpj and (not notas or notas[0][2] == por_cnpj or notas[0][0] < 0.5):
        return por_cnpj, f'Colégio identificado pelo CNPJ: {por_cnpj.nome}. Confira o nome.'
    sugestao = f' (mais parecido: {notas[0][2].nome})' if notas and notas[0][0] >= 0.5 else ''
    return None, f'Colégio "{nome}" não identificado com certeza{sugestao}: escolha abaixo.'


# ─── O que o assistente devolve ─────────────────────────────────────────────

def _esquema_itens():
    return {'type': 'array', 'items': {'type': 'object', 'properties': {
        'produto': {'type': 'string'}, 'unidade': {'type': ['string', 'null']},
        'quantidade': {'type': ['number', 'null']}, 'preco': {'type': ['number', 'null']},
        'total': {'type': ['number', 'null']}}, 'required': ['produto', 'unidade', 'quantidade', 'preco', 'total']}}


def esquema(tipo):
    data = {'type': ['string', 'null'], 'pattern': '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'}
    comum = {'escola': {'type': ['string', 'null']}, 'cnpj': {'type': ['string', 'null']}, 'itens': _esquema_itens()}
    if tipo == CONTRATO:
        props = {**comum, 'chamada': {'type': ['string', 'null']}, 'semestre': {'type': ['integer', 'null']},
                 'valor_total': {'type': ['number', 'null']}}
    else:
        props = {**comum, 'numero': {'type': ['string', 'null']}, 'emissao': data, 'entrega': data}
    return {'type': 'object', 'properties': props, 'required': list(props)}


def instrucoes(tipo):
    if tipo == CONTRATO:
        return """Você lê o contrato de um colégio estadual do RS com a cooperativa COOPEMA (PNAE, agricultura familiar).
Devolva: escola (nome do colégio CONTRATANTE, como escrito), cnpj do colégio (não o da COOPEMA, 18.028.147/0001-55),
chamada (ex.: "02/2026"), semestre (1 ou 2), valor_total (valor total do contrato em reais) e itens: cada linha
da tabela de produtos com produto (nome como escrito, ex.: "Aipim descascado"), unidade (kg, unidade, maço...),
quantidade (do semestre), preco (unitário) e total. Números com ponto decimal (1.050,00 -> 1050.00).
Não invente linhas; linha sem quantidade fica com quantidade null."""
    return """Você lê uma Autorização de Fornecimento (AF) que um colégio estadual do RS mandou para a cooperativa
COOPEMA. Devolva: escola (nome do colégio que emitiu), cnpj do colégio (não o da COOPEMA, 18.028.147/0001-55),
numero da AF (como escrito, ex.: "3/2026", "10/2026"), emissao (data de emissão da AF, AAAA-MM-DD), entrega (data
da entrega, se escrita; senão null) e itens: produto (como escrito), unidade, quantidade, preco (unitário) e total.
Só itens com quantidade preenchida; os que estão sem quantidade (total "-") ficam de fora. Números com ponto
decimal (1.291,20 -> 1291.20). Não invente."""


def recorte(tipo, texto):
    """Só o que interessa ao modelo (menos texto = resposta mais rápida no processador)."""
    if tipo == AF:
        return texto[:5000]
    inicio = texto[:1500]
    i = texto.upper().find('QUARTA')
    if i < 0:
        return texto[:7000]
    f = texto.upper().find('QUINTA', i)
    return inicio + '\n[...]\n' + texto[i:(f if f > i else i + 5000)][:5000]


# ─── Rascunho ────────────────────────────────────────────────────────────────

def _itens(brutos):
    itens, soma = [], Decimal('0')
    for b in brutos or []:
        q, p, t = _dec(b.get('quantidade')), _dec(b.get('preco')), _dec(b.get('total'))
        if not q:
            continue
        achado = np.achar(NomeProdutoComprador.ESTADO, b.get('produto'))
        produto, aviso = achado.produto, achado.aviso
        avisos = [aviso] if aviso else []
        if p is not None and t is not None and abs((q * p) - t) > Decimal('0.05'):
            avisos.append(f'{q} × {p} = {(q * p):.2f}, mas o documento diz {t:.2f}.')
        total = t if t is not None else (q * p if p is not None else None)
        soma += total or Decimal('0')
        itens.append({'texto': str(b.get('produto') or '')[:120], 'unidade': str(b.get('unidade') or '')[:20],
                      'produto_id': produto.pk if produto else None, 'produto_nome': produto.nome if produto else None,
                      'sugestoes': [{'id': p.pk, 'nome': p.nome} for p in achado.sugestoes],
                      'quantidade': str(q), 'preco': str(p) if p is not None else None,
                      'total': str(total.quantize(Decimal('0.01'))) if total is not None else None, 'avisos': avisos})
    return itens, soma


def pedido_da_af(cliente, emissao, entrega):
    """O pedido ativo do colégio que a AF autoriza: na data de entrega dita ou o primeiro até 3 semanas depois da emissão."""
    pedidos = Pedido.objects.filter(cliente=cliente, status=Pedido.ATIVO)
    if entrega:
        achado = pedidos.filter(data_entrega=entrega).first()
        if achado:
            return achado
    if emissao:
        return (pedidos.filter(data_entrega__range=(emissao - timedelta(days=3), emissao + timedelta(days=21)))
                .order_by('data_entrega').first())
    return None


def comparar(pedido, itens):
    """Diferenças AF × pedido, por produto."""
    no_pedido = {i.produto_id: i.quantidade for i in pedido.itens.all()} if pedido else {}
    na_af = {}
    for i in itens:
        if i['produto_id']:
            na_af[i['produto_id']] = na_af.get(i['produto_id'], Decimal('0')) + Decimal(i['quantidade'])
    linhas = []
    nomes = {p.pk: p.nome for p in Produto.objects.filter(pk__in=set(no_pedido) | set(na_af))}
    for pid in sorted(set(no_pedido) | set(na_af), key=lambda x: nomes.get(x, '')):
        a, p = na_af.get(pid), no_pedido.get(pid)
        linhas.append({'produto': nomes.get(pid, '?'), 'af': str(a) if a is not None else None,
                       'pedido': str(p) if p is not None else None, 'igual': a is not None and p is not None and a == p})
    return linhas


def montar_rascunho(tipo, saida):
    itens, soma = _itens(saida.get('itens'))
    cliente, aviso = achar_colegio(saida.get('escola'), saida.get('cnpj'))
    avisos = [aviso] if aviso else []
    r = {'escola': saida.get('escola'), 'cnpj': saida.get('cnpj'), 'cliente_id': cliente.pk if cliente else None,
         'cliente_nome': cliente.nome if cliente else None, 'itens': itens, 'soma': str(soma.quantize(Decimal('0.01'))),
         'avisos': avisos}
    sem_produto = sum(1 for i in itens if not i['produto_id'])
    if sem_produto:
        avisos.append(f'{sem_produto} item(ns) sem produto identificado: não entram ao gravar.')
    if tipo == CONTRATO:
        total = _dec(saida.get('valor_total'))
        r.update({'chamada': saida.get('chamada'), 'semestre': saida.get('semestre'),
                  'valor_total': str(total) if total is not None else None})
        if total is not None and abs(total - soma) > Decimal('0.05'):
            avisos.append(f'A soma dos itens lidos (R$ {soma:.2f}) não bate com o valor do contrato (R$ {total:.2f}): '
                          'confira as linhas no PDF.')
        chamada = _chamada(saida.get('chamada'), saida.get('semestre'))
        r['chamada_id'] = chamada.pk if chamada else None
        contrato = Contrato.objects.filter(cliente=cliente, chamada=chamada).first() if cliente and chamada else None
        r['contrato_id'] = contrato.pk if contrato else None
    else:
        emissao, entrega = _data(saida.get('emissao')), _data(saida.get('entrega'))
        r.update({'numero': (saida.get('numero') or '')[:50], 'emissao': str(emissao) if emissao else None,
                  'entrega': str(entrega) if entrega else None})
        pedido = pedido_da_af(cliente, emissao, entrega) if cliente else None
        r['pedido_id'] = pedido.pk if pedido else None
        r['comparacao'] = comparar(pedido, itens) if pedido else []
        if cliente and not pedido:
            avisos.append('Nenhum pedido ativo do colégio perto da data da AF: escolha o pedido abaixo.')
        elif pedido and not all(l['igual'] for l in r['comparacao']):
            avisos.append('A AF e o pedido têm diferenças (tabela abaixo). Anexar a AF não muda as quantidades.')
    return r


def _chamada(texto, semestre):
    m = re.search(r'(\d{1,2})\s*/\s*(\d{4})', texto or '')
    candidatas = list(Chamada.objects.all())
    if m:
        numero, ano = int(m.group(1)), m.group(2)
        achadas = [c for c in candidatas if re.search(rf'\b0?{numero}\s*/\s*{ano}\b', c.nome)]
        if len(achadas) == 1:
            return achadas[0]
    return None


# ─── Receber, ler e aplicar ──────────────────────────────────────────────────

def receber(tipo, nome, conteudo, usuario):
    """Guarda o PDF e pede a leitura em segundo plano. Devolve o Documento."""
    if tipo not in TIPOS:
        raise ValidationError('Tipo de documento inválido.')
    if not nome.lower().endswith(('.pdf', '.docx', '.doc', '.odt', '.txt')):
        raise ValidationError('Envie o PDF (ou documento de texto) do contrato ou da AF.')
    if len(conteudo) > 15 * 1024 * 1024:
        raise ValidationError('Arquivo grande demais (15 MB).')
    try:
        texto = leitura.texto(nome, conteudo)
    except leitura.SemTexto as e:
        aviso = str(e) if 'imagem' in str(e) else f'{e} Documento digitalizado como imagem ainda não é lido.'
        raise ValidationError(aviso) from e
    sha = hashlib.sha256(conteudo).hexdigest()
    doc = Documento(tipo=tipo, nome_original=nome[:255], sha256=sha, enviado_por=usuario)
    doc.arquivo.save(f'{sha[:16]}_{nome[-60:]}', ContentFile(conteudo), save=False)
    doc.save()

    def preparar(sugestao):
        return instrucoes(tipo), esquema(tipo), lambda saida: montar_rascunho(tipo, saida), \
            {'max_tokens': 3500, 'timeout': 1500}

    doc.sugestao = servico.pedir(tipo, usuario, recorte(tipo, texto), {'documento': doc.pk}, preparar)
    doc.save(update_fields=['sugestao'])
    return doc


def situacao(doc):
    if doc.sugestao is None:
        return Sugestao.ERRO
    return servico.situacao(doc.sugestao, 1800)


def reidentificar(rascunho):
    """Itens sem produto ganham o que já foi confirmado depois da leitura (outro documento, outra pessoa)."""
    if not rascunho:
        return rascunho
    confirmados = np.confirmados_da_origem(NomeProdutoComprador.ESTADO)
    for i in rascunho.get('itens') or []:
        if i.get('produto_id'):
            continue
        r = np.identificar(i.get('texto'), confirmados=confirmados)
        if r.produto:
            i.update({'produto_id': r.produto.pk, 'produto_nome': r.produto.nome,
                      'avisos': [a for a in i.get('avisos', []) if 'não identificado' not in a]
                      + ([r.aviso] if r.aviso else []) + (['Nome já confirmado antes.'] if r.como == 'confirmado' else [])})
    return rascunho


def _rascunho(doc):
    if situacao(doc) != Sugestao.PRONTA:
        raise ValidationError('A leitura deste documento ainda não terminou (ou falhou).')
    if doc.aplicado_em:
        raise ValidationError(f'Este documento já foi aplicado: {doc.resultado}')
    return reidentificar(doc.sugestao.saida)


def gravar_cotas(doc, usuario, *, contrato=None, cliente=None, chamada=None, escolhas=None):
    """
    Grava as cotas do rascunho no contrato (cria o contrato do colégio na chamada, se preciso). `escolhas`
    {índice do item: produto} vem da pessoa, para as linhas que o sistema não identificou (ou identificou errado).
    """
    r = _rascunho(doc)
    escolhas = escolhas or {}
    with transaction.atomic():
        if contrato is None:
            if cliente is None or chamada is None:
                raise ValidationError('Escolha o contrato, ou o colégio e a chamada para criar o contrato.')
            contrato, criado = Contrato.objects.get_or_create(
                cliente=cliente, chamada=chamada, defaults={'inicio': chamada.inicio, 'fim': chamada.fim})
        if not contrato.arquivo:
            doc.arquivo.open('rb')
            contrato.arquivo.save(doc.nome_original[-80:], ContentFile(doc.arquivo.read()), save=False)
            doc.arquivo.close()
            contrato._change_reason, contrato._history_user = 'contrato lido pelo assistente', usuario
            contrato.save()
        feitos, corrigidos = 0, []
        for n, i in enumerate(r['itens']):
            produto_id = escolhas[n].pk if escolhas.get(n) else i['produto_id']
            if not produto_id:
                continue
            if escolhas.get(n) and escolhas[n].pk != i['produto_id']:
                corrigidos.append(f'produto {n + 1}')
            if escolhas.get(n) and escolhas[n].pk != i['produto_id'] and i.get('texto'):
                # a pessoa escolheu: vale para os próximos contratos e AFs
                np.confirmar(NomeProdutoComprador.ESTADO, i['texto'], escolhas[n], usuario)
            cota = ClienteProduto.objects.filter(contrato=contrato, cliente=contrato.cliente,
                                                 produto_id=produto_id).first()
            if cota is None:
                cota = ClienteProduto(contrato=contrato, cliente=contrato.cliente, produto_id=produto_id)
            cota.quantidade_total = Decimal(i['quantidade'])
            cota.preco = Decimal(i['preco']) if i['preco'] else cota.preco or Decimal('0')
            cota._change_reason, cota._history_user = f'contrato lido pelo assistente ({doc.nome_original})'[:100], usuario
            cota.save()
            feitos += 1
        doc.aplicado_em, doc.aplicado_por = timezone.now(), usuario
        doc.resultado = f'{feitos} cota(s) gravada(s) em {contrato}.'[:300]
        doc.save(update_fields=['aplicado_em', 'aplicado_por', 'resultado'])
        if doc.sugestao:
            servico.marcar(doc.sugestao, Sugestao.ACEITA, corrigidos)
    return contrato, feitos


def anexar_af(doc, usuario, pedido):
    """Anexa a AF ao pedido: número e arquivo. As quantidades do pedido não mudam."""
    r = _rascunho(doc)
    with transaction.atomic():
        pedido = Pedido.objects.select_for_update().get(pk=pedido.pk)
        if pedido.af_numero and pedido.af_numero != r.get('numero'):
            raise ValidationError(f'O pedido já tem a AF {pedido.af_numero}.')
        pedido.af_numero = r.get('numero') or pedido.af_numero
        doc.arquivo.open('rb')
        pedido.af_arquivo.save(doc.nome_original[-80:], ContentFile(doc.arquivo.read()), save=False)
        doc.arquivo.close()
        pedido._change_reason, pedido._history_user = 'AF lida pelo assistente', usuario
        pedido.save()
        doc.aplicado_em, doc.aplicado_por = timezone.now(), usuario
        doc.resultado = f'AF {pedido.af_numero} anexada ao pedido de {pedido.data_entrega:%d/%m/%Y} ({pedido.cliente}).'[:300]
        doc.save(update_fields=['aplicado_em', 'aplicado_por', 'resultado'])
        if doc.sugestao:
            servico.marcar(doc.sugestao, Sugestao.ACEITA)
    return pedido
