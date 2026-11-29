"""
Empenhos da SMED: leitura do PDF da nota de empenho por regra (o formato do sistema da prefeitura é fixo; não
precisa do assistente) e o controle de saldo: quanto foi empenhado por produto, grupo de escolas e trimestre ×
quanto já está programado nas entregas (planilhas aplicadas e alterações). Avisa antes de estourar.

A conferência é obrigatória: a soma dos itens precisa bater com o valor do empenho; o que não bate vira aviso.
"""
import hashlib
import io
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Sum

from . import smed_servicos as ss
from .models import EmpenhoSmed, Entrega, ItemEmpenhoSmed, ItemEntrega, Modalidade, normalizar

GRUPOS = (('emei', r'\bEMEI'), ('emef', r'\bEMEF'), ('eja', r'\bEJA\b'), ('quilombolas', r'QUILOMBOL'),
          ('filantropica-ii', r'FILANTR\S*\s+II\b'), ('filantropica-i', r'FILANTR|ABEMGRA'))
ITEM = re.compile(r'(\d+)\s+([\d.]+,\d{2,5})\s*([A-ZÇ]+)\s+(.*?)\s+([\d.]+,\d{4})\s+([\d.]+,\d{2})'
                  r'(?=\s+\d+\s+[\d.]+,\d{2,5}\s*[A-ZÇ]|\s*(?:Total:|Valor deste Empenho))', re.S)
ALERTA = Decimal('0.9')


def _dec(texto):
    return Decimal(texto.replace('.', '').replace(',', '.'))


def _campo(padrao, texto):
    m = re.search(padrao, texto)
    return ' '.join(m.group(1).split()) if m else ''


def _trimestre(historico, emissao):
    m = re.search(r'(\d)\s*[º°o]?\s*TRIMESTRE(?:\s+DE\s+(\d{4}))?', historico.upper())
    if not m:
        return None, None
    n, ano = int(m.group(1)), int(m.group(2) or emissao.year)
    if not 1 <= n <= 4:
        return None, None
    inicio = date(ano, 3 * n - 2, 1)
    fim = date(ano + (n == 4), 1 if n == 4 else 3 * n + 1, 1)
    return inicio, date.fromordinal(fim.toordinal() - 1)


def ler(conteudo):
    """PDF -> dict com cabeçalho, itens e avisos. Levanta ValidationError se não for uma nota de empenho."""
    import pypdf
    try:
        texto = '\n'.join(p.extract_text() or '' for p in pypdf.PdfReader(io.BytesIO(conteudo)).pages)
    except Exception as e:
        raise ValidationError(f'Não foi possível ler o PDF ({e.__class__.__name__}).') from e
    if 'Nota de Empenho' not in texto or not re.search(r'Empenho:\s*\d', texto):
        raise ValidationError('O arquivo não parece uma nota de empenho da prefeitura.')
    emissao = _campo(r'Data Emiss[aã]o:\s*(\d\d/\d\d/\d{4})', texto)
    d, m, a = (int(x) for x in emissao.split('/'))
    emissao = date(a, m, d)
    mh = re.search(r'Hist[oó]rico\n(.*?)Fica empenhada', texto, re.S)
    historico = ' '.join(mh.group(1).split()) if mh else ''
    inicio_tabela = texto.find('Item Qtde')
    fim_tabela = min((p for p in (texto.find('Total:', inicio_tabela), texto.find('Valor deste Empenho', inicio_tabela))
                      if p > 0), default=-1)
    tabela = texto[inicio_tabela:fim_tabela + 25] if inicio_tabela >= 0 and fim_tabela > 0 else ''
    itens = [{'ordem': int(i[0]), 'quantidade': _dec(i[1]), 'unidade': i[2], 'descricao': ' '.join(i[3].split())[:300],
              'preco': _dec(i[4]), 'total': _dec(i[5])} for i in ITEM.findall(tabela)]
    valor = _dec(_campo(r'Valor deste Empenho:\s*([\d.,]+)', texto) or '0')
    avisos = []
    soma = sum((i['total'] for i in itens), Decimal('0'))
    if soma != valor:
        avisos.append(f'A soma dos itens lidos (R$ {soma:.2f}) não bate com o valor do empenho (R$ {valor:.2f}): '
                      'confira os itens no PDF.')
    for i in itens:
        if (i['quantidade'] * i['preco']).quantize(Decimal('0.01')) != i['total']:
            avisos.append(f'Item {i["ordem"]}: quantidade × preço não dá o total.')
    contrato = _campo(r'N[uú]mero do Contrato:\s*([^\n]*)', texto)
    if contrato.startswith('Contrato Superior'):
        contrato = ''
    return {'numero': _campo(r'Empenho:\s*(\S+)', texto), 'emissao': emissao, 'contrato': contrato[:60],
            'pedido': _campo(r'Pedido:\s*([^\n]*)', texto)[:60], 'valor': valor,
            'ordem_compra': _campo(r'Ordem de Compra:\s*([^\n]*)', texto)[:60], 'historico': historico,
            'itens': itens, 'avisos': avisos}


def _produto(rede, descricao):
    nome = re.split(r'[.(,]', descricao, 1)[0].strip().replace('-', ' ')
    sinonimos = {'mandioca': 'aipim'}
    produto = ss.achar_produto(rede, nome) or ss.achar_produto(rede, sinonimos.get(normalizar(nome), nome))
    return produto, nome


def registrar(rede, nome, conteudo, usuario):
    """Guarda o PDF e os itens. O mesmo empenho de novo devolve o existente. (empenho, novo)."""
    if not nome.lower().endswith('.pdf'):
        raise ValidationError('Envie o PDF da nota de empenho.')
    if len(conteudo) > 10 * 1024 * 1024:
        raise ValidationError('PDF grande demais (10 MB).')
    lido = ler(conteudo)
    existente = EmpenhoSmed.objects.filter(rede=rede, numero=lido['numero']).first()
    if existente:
        return existente, False
    avisos = list(lido['avisos'])
    codigo = next((c for c, padrao in GRUPOS if re.search(padrao, lido['historico'].upper())), None)
    modalidade = Modalidade.objects.filter(rede=rede, codigo=codigo).first() if codigo else None
    if modalidade is None:
        avisos.append('Grupo de escolas não identificado no histórico: informe a modalidade.')
    inicio, fim = _trimestre(lido['historico'], lido['emissao'])
    if inicio is None:
        avisos.append('Período (trimestre) não identificado no histórico: informe início e fim.')
    with transaction.atomic():
        e = EmpenhoSmed(rede=rede, numero=lido['numero'], emissao=lido['emissao'], contrato=lido['contrato'],
                        pedido=lido['pedido'], ordem_compra=lido['ordem_compra'], valor=lido['valor'],
                        historico=lido['historico'], modalidade=modalidade, inicio=inicio, fim=fim,
                        complemento=bool(re.search(r'COMPLEMENT|REFOR', lido['historico'].upper())),
                        nome_original=nome[:255], sha256=hashlib.sha256(conteudo).hexdigest(), registrado_por=usuario)
        for i in lido['itens']:
            produto, curto = _produto(rede, i['descricao'])
            if produto is None:
                avisos.append(f'Item {i["ordem"]} ("{curto}"): produto não identificado no cadastro.')
        e.avisos = avisos
        e.arquivo.save(f'{e.sha256[:16]}_{nome[-60:]}', ContentFile(conteudo), save=False)
        e.save()
        for i in lido['itens']:
            produto, _ = _produto(rede, i['descricao'])
            ItemEmpenhoSmed.objects.create(empenho=e, produto=produto, **i)
    return e, True


def corrigir(empenho, usuario, *, modalidade=None, inicio=None, fim=None):
    """A pessoa informa o grupo e/ou o período que o histórico não deixou claro (fica no histórico do registro)."""
    if modalidade is not None:
        if modalidade.rede_id != empenho.rede_id:
            raise ValidationError('Modalidade de outra rede.')
        empenho.modalidade = modalidade
    if inicio and fim:
        if fim < inicio:
            raise ValidationError('O fim do período é antes do início.')
        empenho.inicio, empenho.fim = inicio, fim
    empenho._history_user = usuario
    empenho.save()
    return empenho


def saldo(rede, ano=None):
    """
    Linhas por (grupo, período, produto): empenhado (soma dos empenhos, complementos inclusos) × programado (entregas
    programadas no período, no grupo, com o produto) × saldo. `situacao`: ok, atencao (≥90%), estourado (>100%),
    conferir (empenho sem grupo/período/produto).
    """
    grupos = defaultdict(lambda: {'quantidade': Decimal('0'), 'valor': Decimal('0'), 'empenhos': [], 'unidades': set()})
    pendentes = []
    for item in ItemEmpenhoSmed.objects.filter(empenho__rede=rede).select_related('empenho__modalidade', 'produto'):
        e = item.empenho
        if ano and e.emissao.year != ano:
            continue
        if not (e.modalidade_id and e.inicio and item.produto_id):
            pendentes.append(item)
            continue
        g = grupos[(e.modalidade, e.inicio, e.fim, item.produto)]
        g['quantidade'] += item.quantidade
        g['valor'] += item.total
        g['unidades'].add(item.unidade)
        if e.numero not in g['empenhos']:
            g['empenhos'].append(e.numero)
    linhas = []
    for (modalidade, inicio, fim, produto), g in grupos.items():
        programado = (ItemEntrega.objects.filter(entrega__rede=rede, entrega__modalidade=modalidade,
                                                 entrega__status=Entrega.PROGRAMADA,
                                                 entrega__data__range=(inicio, fim), produto=produto)
                      .aggregate(t=Sum('quantidade'))['t'] or Decimal('0'))
        uso = programado / g['quantidade'] if g['quantidade'] else Decimal('0')
        situacao = 'estourado' if uso > 1 else 'atencao' if uso >= ALERTA else 'ok'
        linhas.append({'modalidade': modalidade, 'inicio': inicio, 'fim': fim, 'produto': produto,
                       'unidade': '/'.join(sorted(g['unidades'])), 'empenhado': g['quantidade'], 'valor': g['valor'],
                       'programado': programado, 'saldo': g['quantidade'] - programado,
                       'uso': (uso * 100).quantize(Decimal('1')), 'situacao': situacao, 'empenhos': g['empenhos']})
    linhas.sort(key=lambda l: (l['inicio'], l['modalidade'].ordem, l['produto'].nome))
    return linhas, pendentes
