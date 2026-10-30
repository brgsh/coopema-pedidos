"""
Importação das notas do sistema anterior (XMLs autorizados) e o que se aprende delas: as operações fiscais (regras) como
a COOPEMA de fato emitia, os destinatários, o NCM dos produtos e o número de onde a numeração continua.

As regras criadas daqui vêm **não conferidas**: a contadora confere antes de valerem em produção.
"""

import io
import re
import unicodedata
import zipfile
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from django.db import transaction
from lxml import etree

from .models import Configuracao, NotaAnterior, Participante, ProdutoFiscal, RegraFiscal

NS = '{http://www.portalfiscal.inf.br/nfe}'
AUTORIZADA = ('100', '150')
CANCELAMENTO = ('135', '155')
# Campos comparados na conferência (rótulo, como achar no XML do item ou da nota)
CAMPOS = [('cfop', 'CFOP'), ('cst_icms', 'CST do ICMS'), ('cst_pis', 'CST do PIS'), ('cst_cofins', 'CST da COFINS'),
          ('cst_ibscbs', 'CST do IBS/CBS'), ('classificacao_tributaria', 'classificação tributária'),
          ('destinatario_ie', 'situação do destinatário perante o ICMS'), ('destinatario_tipo', 'tipo de destinatário'),
          ('pagamento', 'forma de pagamento'), ('consumidor_final', 'consumidor final'), ('finalidade', 'finalidade')]


def _x(el, caminho):
    achado = el.find('.//' + '/'.join(NS + p for p in caminho.split('/')))
    return achado.text if achado is not None and achado.text else ''


def _normal(texto):
    texto = unicodedata.normalize('NFKD', texto or '').encode('ascii', 'ignore').decode().upper()
    return re.sub(r'[^A-Z0-9]+', ' ', texto).strip()


# ─── Leitura dos arquivos ────────────────────────────────────────────────────

def ler_arquivos(caminhos):
    """Devolve (nome, bytes) de cada XML em zips, pastas ou arquivos; arquivo corrompido é contado e pulado."""
    ruins = 0
    for caminho in map(Path, caminhos):
        if caminho.is_dir():
            for arquivo in sorted(caminho.rglob('*.xml')):
                yield arquivo.name, arquivo.read_bytes()
        elif caminho.suffix.lower() == '.zip':
            with zipfile.ZipFile(caminho) as z:
                for info in z.infolist():
                    if info.is_dir() or not info.filename.lower().endswith('.xml'):
                        continue
                    try:
                        yield info.filename, z.read(info)
                    except (zipfile.BadZipFile, OSError, EOFError):
                        ruins += 1
        else:
            yield caminho.name, caminho.read_bytes()
    if ruins:
        yield None, ruins


def importar(caminhos, cnpj):
    """Grava as notas autorizadas do emitente `cnpj` e marca as canceladas. Devolve um resumo."""
    autorizadas, canceladas = {}, set()
    resumo = Counter()
    for nome, dados in ler_arquivos(caminhos):
        if nome is None:
            resumo['corrompidos'] += dados
            continue
        try:
            raiz = etree.fromstring(dados)
        except etree.XMLSyntaxError:
            resumo['ilegíveis'] += 1
            continue
        resumo['arquivos'] += 1
        for evento in raiz.iter(f'{NS}retEvento'):
            if _x(evento, 'infEvento/tpEvento') == '110111' and _x(evento, 'infEvento/cStat') in CANCELAMENTO:
                canceladas.add(_x(evento, 'infEvento/chNFe'))
        protocolo = raiz.find(f'.//{NS}protNFe')
        inf = raiz.find(f'.//{NS}infNFe')
        if inf is None or protocolo is None or _x(protocolo, 'infProt/cStat') not in AUTORIZADA:
            continue
        if _x(inf, 'emit/CNPJ') != cnpj:
            resumo['de outro emitente'] += 1
            continue
        autorizadas[inf.get('Id')[3:]] = (inf, protocolo, raiz)
    with transaction.atomic():
        for chave, (inf, protocolo, raiz) in autorizadas.items():
            dest = inf.find(f'{NS}dest')
            NotaAnterior.objects.update_or_create(chave=chave, defaults=dict(
                serie=int(_x(inf, 'ide/serie')), numero=int(_x(inf, 'ide/nNF')),
                emissao=datetime.fromisoformat(_x(inf, 'ide/dhEmi')), tipo=int(_x(inf, 'ide/tpNF')),
                natureza=_x(inf, 'ide/natOp')[:60], cfop=_x(inf, 'det/prod/CFOP'), nome=_x(dest, 'xNome')[:60],
                documento=_x(dest, 'CNPJ') or _x(dest, 'CPF'), valor=Decimal(_x(inf, 'total/ICMSTot/vNF') or '0'),
                protocolo=_x(protocolo, 'infProt/nProt'), cancelada=chave in canceladas,
                xml=etree.tostring(raiz, encoding='unicode')))
        NotaAnterior.objects.filter(chave__in=canceladas).update(cancelada=True)
    resumo['notas autorizadas'] = len(autorizadas)
    resumo['canceladas'] = NotaAnterior.objects.filter(cancelada=True).count()
    return resumo


# ─── O que se aprende das notas ──────────────────────────────────────────────

def _infs(qs):
    for nota in qs.iterator():
        inf = etree.fromstring(nota.xml.encode()).find(f'.//{NS}infNFe')
        if inf is not None:
            yield nota, inf


def _valores_da_nota(inf):
    """Os campos da conferência numa nota (por item quando é do item)."""
    dest = inf.find(f'{NS}dest')
    comuns = {'destinatario_ie': _x(dest, 'indIEDest'), 'destinatario_tipo': 'cpf' if dest.find(f'{NS}CPF') is not None else 'cnpj',
              'pagamento': _x(inf, 'pag/detPag/tPag'), 'consumidor_final': _x(inf, 'ide/indFinal'),
              'finalidade': _x(inf, 'ide/finNFe')}
    for det in inf.findall(f'{NS}det'):
        icms = det.find(f'{NS}imposto/{NS}ICMS')[0]
        pis = det.find(f'{NS}imposto/{NS}PIS')[0]
        cofins = det.find(f'{NS}imposto/{NS}COFINS')[0]
        yield {**comuns, 'cfop': _x(det, 'prod/CFOP'), 'cst_icms': _x(icms, 'CST'), 'cst_pis': _x(pis, 'CST'),
               'cst_cofins': _x(cofins, 'CST'), 'cst_ibscbs': _x(det, 'imposto/IBSCBS/CST'),
               'classificacao_tributaria': _x(det, 'imposto/IBSCBS/cClassTrib')}


def estatisticas(natureza, tipo):
    """{'notas': n, 'itens': n, 'campos': {campo: {valor: itens}}, 'ultima': data} das notas não canceladas."""
    qs = NotaAnterior.objects.filter(natureza=natureza, tipo=tipo, cancelada=False)
    campos = defaultdict(Counter)
    notas = itens = 0
    textos_fisco, textos, funrural, governo, refs, aliquotas = Counter(), Counter(), Counter(), Counter(), 0, Counter()
    for nota, inf in _infs(qs):
        notas += 1
        for det in inf.findall(f'{NS}det'):
            if _x(det, 'imposto/ICMS/ICMS00/pICMS'):
                aliquotas[_x(det, 'imposto/ICMS/ICMS00/pICMS')] += 1
        for valores in _valores_da_nota(inf):
            itens += 1
            for campo, valor in valores.items():
                campos[campo][valor] += 1
        textos_fisco[_x(inf, 'infAdic/infAdFisco')] += 1
        cpl = _x(inf, 'infAdic/infCpl')
        achado = re.search(r'FUNRURAL de ([\d,]+)%', cpl)
        if achado:
            funrural[achado.group(1).replace(',', '.')] += 1
        textos[re.sub(r'Recolhido FUNRURAL.*', '', cpl).strip()] += 1
        governo[_x(inf, 'ide/gCompraGov/tpEnteGov')] += 1
        refs += inf.find(f'{NS}ide/{NS}NFref') is not None
    ultima = qs.order_by('-emissao').values_list('emissao', flat=True).first()
    return {'notas': notas, 'itens': itens, 'campos': {c: dict(v) for c, v in campos.items()},
            'ultima': ultima.date().isoformat() if ultima else '', 'com_referencia': refs,
            '_textos_fisco': textos_fisco, '_textos': textos, '_funrural': funrural, '_governo': governo,
            '_aliquotas': aliquotas}


def _predominante(contagem, padrao=''):
    return contagem.most_common(1)[0][0] if contagem else padrao


def criar_regras():
    """Uma regra por natureza de operação do histórico. Regra já conferida só tem o histórico atualizado."""
    criadas = atualizadas = 0
    for natureza, tipo in (NotaAnterior.objects.filter(cancelada=False).order_by()
                           .values_list('natureza', 'tipo').distinct()):
        est = estatisticas(natureza, tipo)
        if not est['itens']:
            continue
        campos = {c: Counter(v) for c, v in est['campos'].items()}
        historico = {k: v for k, v in est.items() if not k.startswith('_')}
        regra = RegraFiscal.objects.filter(nome=natureza, tipo=tipo).first()
        if regra and regra.conferida:
            regra.historico = historico
            regra.save(update_fields=['historico'])
            atualizadas += 1
            continue
        pis = _predominante(campos['cst_pis'], '07')
        dados = dict(
            natureza=natureza, cfop=_predominante(campos['cfop'], '5102'),
            finalidade=int(_predominante(campos['finalidade'], '1')),
            consumidor_final=_predominante(campos['consumidor_final'], '1') == '1',
            destinatario_tipo=_predominante(campos['destinatario_tipo']),
            destinatario_ie=','.join(sorted(campos['destinatario_ie'])),
            cst_icms=_predominante(campos['cst_icms'], '40'), cst_pis=pis,
            cst_cofins=_predominante(campos['cst_cofins'], pis),
            cst_ibscbs=_predominante(campos['cst_ibscbs'], '200') or '200',
            classificacao_tributaria=_predominante(campos['classificacao_tributaria'], '200020') or '200020',
            pagamento=_predominante(campos['pagamento'], '90'),
            observacao_icms=_predominante(est['_textos_fisco']),
            informacoes=_predominante(est['_textos']),
            # FUNRURAL e alíquota só valem se forem a regra nas notas, não um caso isolado
            funrural=Decimal(_predominante(est['_funrural'], '0')) if sum(est['_funrural'].values()) > est['notas'] / 2
            else Decimal('0'),
            aliquota_icms=Decimal(_predominante(est['_aliquotas'], '0'))
            if _predominante(campos['cst_icms']) == '00' else Decimal('0'),
            ente_governamental=_predominante(est['_governo']),
            exige_referencia=est['com_referencia'] > est['notas'] / 2,
            historico=historico, conferida=False)
        if dados['cst_icms'] == '90':
            dados['cbenef'] = 'SEM CBENEF'
        if regra:
            for campo, valor in dados.items():
                setattr(regra, campo, valor)
            regra._change_reason = 'refeita a partir das notas do sistema anterior'
            regra.save()
            atualizadas += 1
        else:
            regra = RegraFiscal(nome=natureza, tipo=tipo, **dados)
            regra._change_reason = 'criada a partir das notas do sistema anterior'
            regra.save()
            criadas += 1
    # As duas regras de ponto de partida, nunca conferidas, saem de cena quando há regras reais.
    if criadas:
        RegraFiscal.objects.filter(conferida=False, historico={}, notas__isnull=True).update(ativa=False)
    return criadas, atualizadas


def cadastrar_participantes():
    """Destinatários das vendas e produtores das entradas, com endereço; liga a cooperado e comprador pelo documento."""
    from cooperados.models import Cooperado
    from pedidos.models import Cliente
    novos = 0
    vistos = {}
    for nota, inf in _infs(NotaAnterior.objects.filter(cancelada=False).order_by('emissao')):
        dest = inf.find(f'{NS}dest')
        documento = _x(dest, 'CNPJ') or _x(dest, 'CPF')
        if documento:
            vistos[documento] = dest  # fica o endereço mais recente
    from .nfe import NOME_HOMOLOGACAO
    for documento, dest in vistos.items():
        nome = _x(dest, 'xNome')[:60]
        if nome == NOME_HOMOLOGACAO:  # nota de teste: o nome verdadeiro não está no XML
            existente = Participante.objects.filter(documento=documento).first()
            nome = existente.nome if existente else documento
        dados = dict(nome=nome, indicador_ie=int(_x(dest, 'indIEDest') or 9), ie=_x(dest, 'IE'),
                     email=_x(dest, 'email')[:254], logradouro=_x(dest, 'enderDest/xLgr')[:60] or '-',
                     numero=_x(dest, 'enderDest/nro')[:60] or 'S/N', complemento=_x(dest, 'enderDest/xCpl')[:60],
                     bairro=_x(dest, 'enderDest/xBairro')[:60] or '-', codigo_municipio=_x(dest, 'enderDest/cMun'),
                     municipio=_x(dest, 'enderDest/xMun')[:60], uf=_x(dest, 'enderDest/UF') or 'RS',
                     cep=_x(dest, 'enderDest/CEP'), telefone=_x(dest, 'enderDest/fone')[:14])
        participante, criado = Participante.objects.update_or_create(documento=documento, defaults=dados)
        novos += criado
        if len(documento) == 11 and participante.cooperado_id is None:
            cooperado = Cooperado.objects.filter(cpf=documento, fiscal__isnull=True).first()
            if cooperado:
                participante.cooperado = cooperado
                participante.save(update_fields=['cooperado'])
        if len(documento) == 14 and participante.cliente_id is None:
            for cliente in Cliente.objects.filter(fiscal__isnull=True):
                if ''.join(c for c in cliente.documento if c.isdigit()) == documento:
                    participante.cliente = cliente
                    participante.save(update_fields=['cliente'])
                    break
    return novos, len(vistos)


def cadastrar_ncm():
    """NCM e unidade dos produtos do sistema cujo nome bate com o das notas. Devolve (gravados, nomes sem par)."""
    from pedidos.models import Produto
    das_notas = {}
    for nota, inf in _infs(NotaAnterior.objects.filter(cancelada=False).order_by('emissao')):
        for det in inf.findall(f'{NS}det'):
            das_notas[_normal(_x(det, 'prod/xProd'))] = (_x(det, 'prod/NCM'), _x(det, 'prod/uCom')[:6] or 'KG')
    cfg = Configuracao.atual()
    cfg.ncm_historico = {nome: list(v) for nome, v in sorted(das_notas.items())}
    cfg.save(update_fields=['ncm_historico'])
    gravados = 0
    usados = set()
    for produto in Produto.objects.filter(fiscal__isnull=True):
        nome = _normal(produto.nome)
        if nome in das_notas:
            ncm, unidade = das_notas[nome]
            ProdutoFiscal.objects.create(produto=produto, ncm=ncm, unidade=unidade)
            gravados += 1
            usados.add(nome)
    return gravados, sorted(set(das_notas) - usados - {_normal(p.produto.nome) for p in ProdutoFiscal.objects.select_related('produto')})


def acertar_numeracao():
    """A numeração continua depois da maior nota da série (nunca volta atrás). Devolve (série, próximo número)."""
    cfg = Configuracao.atual()
    maior = NotaAnterior.objects.filter(serie=cfg.serie).order_by('-numero').values_list('numero', flat=True).first()
    if maior and cfg.proximo_numero <= maior:
        cfg.proximo_numero = maior + 1
        cfg._change_reason = f'numeração continua após a nota {maior} do sistema anterior'
        cfg.save()
    ie = None
    ultima = NotaAnterior.objects.order_by('-emissao').first()
    if ultima and not cfg.ie:
        inf = etree.fromstring(ultima.xml.encode()).find(f'.//{NS}infNFe')
        cfg.ie = _x(inf, 'emit/IE')
        cfg.save()
        ie = cfg.ie
    return cfg.serie, cfg.proximo_numero, ie


def sugestao_de_ncm(nome, tabela):
    """(ncm, unidade, nome nas notas) do produto de nome parecido no histórico, ou None."""
    alvo = _normal(nome)
    if alvo in tabela:
        return (*tabela[alvo], alvo)
    candidatos = [n for n in tabela if n and (n.startswith(alvo + ' ') or alvo.startswith(n + ' '))]
    if len(candidatos) == 1 or len({tabela[c][0] for c in candidatos}) == 1 and candidatos:
        return (*tabela[candidatos[0]], candidatos[0])
    return None
