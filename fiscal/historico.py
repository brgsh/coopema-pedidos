"""
Importação de notas autorizadas (XMLs do sistema anterior): viram notas do sistema como as outras, e delas saem as
operações fiscais (regras) como a COOPEMA de fato emitia, os destinatários, o NCM dos produtos e a numeração.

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

from .models import (Configuracao, ItemNota, Nota, NotaAnterior, Participante, ProdutoFiscal, ProgramaEntrega,
                     ReferenciaProdutor, RegraFiscal)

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


def _fontes(caminhos):
    yield from ler_arquivos(caminhos)
    for anterior in NotaAnterior.objects.all():  # importação antiga, guardada à parte: entra também
        yield anterior.chave, anterior.xml.encode()


def ler(caminhos, cnpj):
    """{chave: (inf, protocolo, texto do nfeProc)} das notas autorizadas do emitente, as chaves canceladas e um resumo."""
    autorizadas, canceladas, resumo = {}, set(), Counter()
    for nome, dados in _fontes(caminhos):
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
        autorizadas[inf.get('Id')[3:]] = (inf, protocolo, etree.tostring(raiz, encoding='unicode'))
    return autorizadas, canceladas, resumo


# ─── O que se aprende das notas ──────────────────────────────────────────────

MARCADORES = ('DEPOSITO EM FAVOR', 'Recolhido IRPJ', 'Recolhido FUNRURAL', 'RECIBOS:', 'PRODUTORES:')
MODELO_PREFEITURA = ('DEPOSITO EM FAVOR DESTE EMITENTE: [[banco]]. AQUISICAO DE ALIMENTO ESCOLAR PARA ESCOLAS MUNICIPAIS '
                     'CONFORME EMPENHO No [[empenho]]. Entrega em: [[entrega]]. Programa: [[programa]].')


def _fixo(texto):
    """A parte fixa das observações: tudo antes do primeiro trecho que muda de nota para nota."""
    corte = min([texto.find(m) for m in MARCADORES if m in texto] or [len(texto)])
    return re.sub(r'\s+', ' ', texto[:corte]).strip()


def programa(nome):
    """Nome único do programa, que nas notas foi escrito de vários jeitos (EMEFs, EMEIS, Quilombilas, "- Entrega: ...")."""
    n = re.split(r' - | ENTREGA', _normal(nome))[0].strip()
    for prefixo, canonico in (('EMEF', 'EMEF'), ('EMEI', 'EMEI'), ('EJA', 'EJA'), ('FILANTROP', 'FILANTROPICAS'),
                              ('QUILOMB', 'QUILOMBOLAS')):
        if n.startswith(prefixo):
            return canonico
    return n


def _variaveis(texto):
    """Empenho, entrega, programa, recibos, banco e IRPJ escritos nas observações (notas da prefeitura)."""
    t = re.sub(r'\s+', ' ', texto)
    achar = lambda padrao: (re.search(padrao, t) or [None, ''])[1].strip()
    entrega = achar(r'Entrega(?: em)?:? ?(\d{2}/\d{2}/\d{4})')
    return {'banco': achar(r'DEPOSITO EM FAVOR DESTE EMITENTE: ?(.+?)\. (?:AQUISICAO|[A-Z]{4,})'),
            'empenho': achar(r'EMPENHO No ?([\w/.-]+?)\.?(?: |$)'), 'programa': programa(achar(r'Programa: ?([^.]+?)\.')),
            'entrega': datetime.strptime(entrega, '%d/%m/%Y').date() if entrega else None,
            'recibos': achar(r'RECIBOS: ?([\d; ]+)'), 'irpj': achar(r'Recolhido IRPJ de ([\d,]+)%').replace(',', '.')}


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


def estatisticas(infs):
    """{'notas', 'itens', 'campos': {campo: {valor: itens}}, 'ultima'} e contagens auxiliares, das notas dadas."""
    campos = defaultdict(Counter)
    notas = itens = refs = 0
    textos_fisco, textos, funrural, governo, aliquotas = Counter(), Counter(), Counter(), Counter(), Counter()
    prefeitura = Counter()
    ultima = ''
    for inf in infs:
        notas += 1
        ultima = max(ultima, _x(inf, 'ide/dhEmi')[:10])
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
        textos[_fixo(cpl)] += 1
        variaveis = _variaveis(cpl)
        if 'DEPOSITO EM FAVOR' in cpl:
            prefeitura['deposito'] += 1
        if variaveis['banco']:
            prefeitura['banco:' + variaveis['banco']] += 1
        if variaveis['irpj']:
            prefeitura['irpj:' + variaveis['irpj']] += 1
        if variaveis['recibos']:
            prefeitura['recibos'] += 1
        governo[_x(inf, 'ide/gCompraGov/tpEnteGov')] += 1
        refs += inf.find(f'{NS}ide/{NS}NFref') is not None
    return {'notas': notas, 'itens': itens, 'campos': {c: dict(v) for c, v in campos.items()}, 'ultima': ultima,
            'com_referencia': refs, '_textos_fisco': textos_fisco, '_textos': textos, '_funrural': funrural,
            '_governo': governo, '_aliquotas': aliquotas, '_prefeitura': prefeitura}


def _predominante(contagem, padrao=''):
    return contagem.most_common(1)[0][0] if contagem else padrao


def categoria_padrao(natureza, tipo, finalidade):
    """Categoria do financeiro para a operação nova (a gestão pode trocar)."""
    from financeiro.models import Categoria
    n = _normal(natureza)
    if tipo == 0 and finalidade == 4:
        chave = 'devolucoes_vendas'
    elif tipo == 1 and finalidade == 1:
        chave = ('vendas_pnae_municipal' if 'PORTO ALEGRE' in n or 'PNAE' in n else
                 'vendas_pnae_estadual' if 'ALIMENTACAO ESCOLAR' in n else 'vendas_paa' if 'PAA' in n else
                 'vendas_institucional' if 'FOME ZERO' in n or 'SEGURANCA' in n else 'vendas')
    else:
        return None  # entrada da produção: o pagamento ao associado já entra pelos repasses
    return Categoria.objects.filter(chave=chave).first()


def criar_regras(autorizadas, canceladas=()):
    """Uma regra por natureza de operação. Regra já conferida só tem o histórico atualizado. Devolve o mapa e contagens."""
    grupos = defaultdict(list)
    for chave, (inf, _, _) in autorizadas.items():
        if chave not in canceladas:
            grupos[(_x(inf, 'ide/natOp')[:60], int(_x(inf, 'ide/tpNF')))].append(inf)
    for chave, (inf, _, _) in autorizadas.items():  # operação só com canceladas também precisa existir
        grupos.setdefault((_x(inf, 'ide/natOp')[:60], int(_x(inf, 'ide/tpNF'))), [])
    regras, criadas, atualizadas = {}, 0, 0
    for (natureza, tipo), infs in grupos.items():
        est = estatisticas(infs)
        campos = {c: Counter(v) for c, v in est['campos'].items()}
        historico = {k: v for k, v in est.items() if not k.startswith('_')}
        historico['bancos'] = {k[6:]: v for k, v in est['_prefeitura'].items() if k.startswith('banco:')}
        regra = RegraFiscal.objects.filter(nome=natureza, tipo=tipo).first()
        if regra and regra.conferida:
            regra.historico = historico
            regra.save(update_fields=['historico'])
            regras[(natureza, tipo)] = regra
            atualizadas += 1
            continue
        pis = _predominante(campos['cst_pis'], '07')
        finalidade = int(_predominante(campos['finalidade'], '1'))
        dados = dict(
            natureza=natureza, cfop=_predominante(campos['cfop'], '5102' if tipo else '1102'), finalidade=finalidade,
            consumidor_final=_predominante(campos['consumidor_final'], '1') == '1',
            destinatario_tipo=_predominante(campos['destinatario_tipo']),
            destinatario_ie=','.join(sorted(campos['destinatario_ie'])),
            cst_icms=_predominante(campos['cst_icms'], '40'), cst_pis=pis,
            cst_cofins=_predominante(campos['cst_cofins'], pis),
            cst_ibscbs=_predominante(campos['cst_ibscbs'], '200') or '200',
            classificacao_tributaria=_predominante(campos['classificacao_tributaria'], '200020') or '200020',
            pagamento=_predominante(campos['pagamento'], '90'),
            observacao_icms=_predominante(est['_textos_fisco']), informacoes=_predominante(est['_textos']),
            funrural=Decimal(_predominante(est['_funrural'], '0')) if sum(est['_funrural'].values()) > est['notas'] / 2
            else Decimal('0'),
            aliquota_icms=Decimal(_predominante(est['_aliquotas'], '0'))
            if _predominante(campos['cst_icms']) == '00' else Decimal('0'),
            ente_governamental=_predominante(est['_governo']),
            exige_referencia=est['com_referencia'] > est['notas'] / 2 and tipo == 0 and finalidade == 1,
            historico=historico, conferida=False)
        if dados['cst_icms'] == '90':
            dados['cbenef'] = 'SEM CBENEF'
        pref, metade = est['_prefeitura'], est['notas'] / 2
        venda = tipo == 1 and finalidade == 1
        if venda and pref['deposito'] > metade:  # notas da prefeitura: bloco de depósito, empenho, entrega e programa
            dados['modelo_observacoes'] = MODELO_PREFEITURA
            dados['listar_produtores'] = True
            dados['prazo_pagamento'] = 0
        irpj = Counter({k[5:]: v for k, v in pref.items() if k.startswith('irpj:')})
        if venda and sum(irpj.values()) > metade:
            dados['irpj'] = Decimal(_predominante(irpj))
        if venda and pref['recibos'] > metade:
            dados['listar_recibos'] = True
        if regra:
            for campo, valor in dados.items():
                setattr(regra, campo, valor)
            regra._change_reason = 'refeita a partir das notas autorizadas'
            regra.save()
            atualizadas += 1
        else:
            regra = RegraFiscal(nome=natureza, tipo=tipo, categoria_financeira=categoria_padrao(natureza, tipo, finalidade),
                                **dados)
            regra._change_reason = 'criada a partir das notas autorizadas'
            regra.save()
            criadas += 1
        regras[(natureza, tipo)] = regra
    if criadas:  # as regras de ponto de partida, nunca conferidas nem usadas, saem de cena
        RegraFiscal.objects.filter(conferida=False, historico={}, notas__isnull=True).update(ativa=False)
    return regras, criadas, atualizadas


PROGRAMAS = {'PNAE Estadual': ('ALIMENTACAO ESCOLAR',), 'PNAE Municipal': ('PNAE', 'PORTO ALEGRE', 'MUNICIPIO'),
             'GHC': ('HOSPITAL', 'CONCEICAO'), 'CONAB PAA': ('PAA', 'FOME ZERO', 'SEGURANCA', 'CONAB')}


def _programa_do_comprador(natureza, nome, ie):
    """O programa do comprador criado a partir das notas (a gestão confere depois)."""
    from fornecimentos.models import Programa
    texto = _normal(natureza + ' ' + nome)
    if 'MUNICIPIO' in texto or 'PORTO ALEGRE' in texto or 'PNAE' in _normal(natureza) and ie != '1':
        sigla = 'PNAE Municipal'
    elif 'HOSPITAL' in texto or 'CONCEICAO' in texto:
        sigla = 'GHC'
    elif 'ALIMENTACAO ESCOLAR' in _normal(natureza):
        sigla = 'PNAE Estadual'
    else:
        sigla = 'CONAB PAA'
    return Programa.objects.filter(sigla=sigla).first() or Programa.objects.order_by('pk').first()


def _formatar_documento(d):
    if len(d) == 14:
        return f'{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}'
    return d


def ligar_cadastros(participantes, naturezas):
    """
    Os destinatários são os compradores e cooperados do sistema: liga cada um, cria o comprador que falta (com o programa
    deduzido da operação) e o cooperado de cada produtor das notas de entrada. Devolve (compradores novos, cooperados novos).
    """
    from cooperados.models import Cooperado
    from fornecimentos.models import Comprador
    compradores = cooperados = 0
    for documento, p in participantes.items():
        if len(documento) == 11:
            if p.cooperado_id:
                continue
            cooperado = Cooperado.objects.filter(cpf=documento).first()
            if cooperado is None:
                endereco = f'{p.logradouro}, {p.numero}' + (f' — {p.complemento}' if p.complemento else '') + \
                           f', {p.bairro}, {p.municipio}/{p.uf}, CEP {p.cep}'
                cooperado = Cooperado.objects.create(
                    nome=p.nome, cpf=documento, endereco=endereco, telefone=p.telefone, situacao=Cooperado.ATIVO,
                    observacoes=f'Cadastrado a partir das notas fiscais de entrada (IE de produtor {p.ie}). '
                                'Falta a CAF e a unidade produtiva.')
                cooperados += 1
            if not hasattr(cooperado, 'fiscal'):
                p.cooperado = cooperado
                p.save(update_fields=['cooperado'])
        else:
            if p.cliente_id or p.comprador_id:
                continue
            comprador = next((c for c in Comprador.objects.filter(fiscal__isnull=True)
                              if ''.join(x for x in c.documento if x.isdigit()) == documento), None)
            if comprador is None:
                natureza = naturezas.get(documento, '')
                comprador = Comprador.objects.create(
                    nome=p.nome[:200], documento=_formatar_documento(documento),
                    programa=_programa_do_comprador(natureza, p.nome, str(p.indicador_ie)),
                    observacoes='Cadastrado a partir das notas fiscais emitidas. Confira o programa.')
                compradores += 1
            elif not comprador.documento:
                comprador.documento = _formatar_documento(documento)
                comprador.save(update_fields=['documento'])
            p.comprador = comprador
            p.save(update_fields=['comprador'])
    return compradores, cooperados


def dados_do_emitente(autorizadas):
    """Razão social, nome fantasia, endereço e telefone como na nota de produção mais recente (cadastro da SEFAZ)."""
    producao = [inf for inf, _, _ in autorizadas.values() if _x(inf, 'ide/tpAmb') == '1']
    if not producao:
        return False
    emit = max(producao, key=lambda inf: _x(inf, 'ide/dhEmi')).find(f'{NS}emit')
    cfg = Configuracao.atual()
    for campo, caminho, tamanho in (('razao_social', 'xNome', 60), ('nome_fantasia', 'xFant', 60),
                                    ('logradouro', 'enderEmit/xLgr', 60), ('numero', 'enderEmit/nro', 60),
                                    ('complemento', 'enderEmit/xCpl', 60), ('bairro', 'enderEmit/xBairro', 60),
                                    ('codigo_municipio', 'enderEmit/cMun', 7), ('municipio', 'enderEmit/xMun', 60),
                                    ('uf', 'enderEmit/UF', 2), ('cep', 'enderEmit/CEP', 8), ('telefone', 'enderEmit/fone', 14),
                                    ('ie', 'IE', 14)):
        valor = _x(emit, caminho)[:tamanho]
        if valor:
            setattr(cfg, campo, valor)
    cfg._change_reason = 'emitente como nas notas autorizadas (cadastro da SEFAZ)'
    cfg.save()
    return True


def dados_bancarios(regras):
    """A conta de depósito mais usada nas notas da prefeitura, se a Configuração ainda não tiver."""
    cfg = Configuracao.atual()
    contas = Counter()
    for regra in regras.values():
        for chave, n in (regra.historico.get('bancos') or {}).items():
            contas[chave] += n
    if contas and not cfg.dados_bancarios:
        cfg.dados_bancarios = contas.most_common(1)[0][0][:120]
        cfg.save(update_fields=['dados_bancarios'])
    return cfg.dados_bancarios


def cadastrar_participantes(autorizadas):
    """Destinatários das vendas e produtores das entradas; liga ao cooperado e ao comprador pelo documento."""
    from cooperados.models import Cooperado
    from pedidos.models import Cliente
    from .nfe import NOME_HOMOLOGACAO
    vistos = {}
    for inf, _, _ in sorted(autorizadas.values(), key=lambda v: _x(v[0], 'ide/dhEmi')):
        dest = inf.find(f'{NS}dest')
        documento = _x(dest, 'CNPJ') or _x(dest, 'CPF')
        if documento:
            vistos[documento] = dest  # fica o endereço mais recente
    participantes, novos = {}, 0
    clientes = {''.join(c for c in cl.documento if c.isdigit()): cl for cl in Cliente.objects.filter(fiscal__isnull=True)}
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
        if len(documento) == 14 and participante.cliente_id is None and documento in clientes:
            participante.cliente = clientes.pop(documento)
            participante.save(update_fields=['cliente'])
        participantes[documento] = participante
    return participantes, novos


def cadastrar_ncm(autorizadas):
    """NCM do histórico por nome; grava nos produtos de nome igual. Devolve ({nome normalizado: produto}, gravados)."""
    from pedidos.models import Produto
    das_notas = {}
    for inf, _, _ in sorted(autorizadas.values(), key=lambda v: _x(v[0], 'ide/dhEmi')):
        for det in inf.findall(f'{NS}det'):
            das_notas[_normal(_x(det, 'prod/xProd'))] = (_x(det, 'prod/NCM'), _x(det, 'prod/uCom')[:6] or 'KG')
    cfg = Configuracao.atual()
    cfg.ncm_historico = {**cfg.ncm_historico, **{nome: list(v) for nome, v in das_notas.items()}}
    cfg.save(update_fields=['ncm_historico'])
    produtos = {_normal(p.nome): p for p in Produto.objects.all()}
    gravados = 0
    for nome, produto in produtos.items():
        if nome in das_notas and not hasattr(produto, 'fiscal'):
            ncm, unidade = das_notas[nome]
            ProdutoFiscal.objects.create(produto=produto, ncm=ncm, unidade=unidade)
            gravados += 1
    return produtos, gravados


def _data(texto):
    try:
        return datetime.fromisoformat(texto)
    except (TypeError, ValueError):
        return None


@transaction.atomic
def criar_notas(autorizadas, canceladas, regras, participantes, produtos):
    """Cada XML vira uma nota do sistema (autorizada ou cancelada), com itens e referências. Não lança no financeiro."""
    existentes = dict(Nota.objects.exclude(chave='').values_list('chave', 'status'))
    novas = 0
    for chave, (inf, protocolo, texto) in sorted(autorizadas.items(), key=lambda kv: _x(kv[1][0], 'ide/dhEmi')):
        cancelada = chave in canceladas
        if chave in existentes:
            if cancelada and existentes[chave] != Nota.CANCELADA:
                Nota.objects.filter(chave=chave).update(status=Nota.CANCELADA)
                from .consultas import _pendencias, hash_documento
                nota_cancelada = Nota.objects.get(chave=chave)
                _pendencias(nota_cancelada, 'Cancelamento importado: responsável fiscal deve conferir o evento original.',
                            hash_documento(nota_cancelada))
            continue
        dest = inf.find(f'{NS}dest')
        natureza, tipo = _x(inf, 'ide/natOp')[:60], int(_x(inf, 'ide/tpNF'))
        refs = [r.text for r in inf.iter(f'{NS}refNFe')]
        nfe = inf.getparent()
        variaveis = _variaveis(_x(inf, 'infAdic/infCpl'))
        programa = (ProgramaEntrega.objects.get_or_create(nome=variaveis['programa'][:60])[0]
                    if variaveis['programa'] else None)
        nota = Nota.objects.create(
            empenho_numero=variaveis['empenho'][:50], entrega_em=variaveis['entrega'], programa_entrega=programa,
            recibos=variaveis['recibos'].strip(' ;'),
            tipo=tipo, regra=regras[(natureza, tipo)], participante=participantes[_x(dest, 'CNPJ') or _x(dest, 'CPF')],
            ambiente=int(_x(inf, 'ide/tpAmb') or 1), serie=int(_x(inf, 'ide/serie')), numero=int(_x(inf, 'ide/nNF')),
            codigo_numerico=_x(inf, 'ide/cNF'), chave=chave, emissao=_data(_x(inf, 'ide/dhEmi')),
            status=Nota.CANCELADA if cancelada else Nota.AUTORIZADA, referencias='\n'.join(refs),
            valor_total=Decimal(_x(inf, 'total/ICMSTot/vNF') or '0'), xml=etree.tostring(nfe, encoding='unicode'),
            xml_autorizado=texto, protocolo=_x(protocolo, 'infProt/nProt'),
            autorizada_em=_data(_x(protocolo, 'infProt/dhRecbto')), motivo=_x(protocolo, 'infProt/xMotivo')[:500],
            importada=True)
        itens = []
        for det in inf.findall(f'{NS}det'):
            nome = _x(det, 'prod/xProd')
            itens.append(ItemNota(
                nota=nota, produto=produtos.get(_normal(nome)), codigo=_x(det, 'prod/cProd')[:60], ncm=_x(det, 'prod/NCM'),
                unidade=_x(det, 'prod/uCom')[:6], descricao=nome[:120], quantidade=Decimal(_x(det, 'prod/qCom') or '0'),
                valor_unitario=Decimal(_x(det, 'prod/vUnCom') or '0')))
        ItemNota.objects.bulk_create(itens)
        for ref in inf.iter(f'{NS}refNFP'):
            aamm = _x(ref, 'AAMM')
            ReferenciaProdutor.objects.create(
                nota=nota, emissao=datetime(2000 + int(aamm[:2]), int(aamm[2:]), 1).date(), cpf=_x(ref, 'CPF'),
                ie=_x(ref, 'IE'), modelo=_x(ref, 'mod') or '04', serie=int(_x(ref, 'serie') or 0),
                numero=int(_x(ref, 'nNF') or 0), uf='RS')
        novas += 1
    return novas


def acertar_numeracao():
    """A numeração continua depois da maior nota da série no ambiente atual (nunca volta). (série, próximo, IE gravada)"""
    cfg = Configuracao.atual()
    maior = (Nota.objects.filter(serie=cfg.serie, ambiente=cfg.ambiente, numero__isnull=False).order_by('-numero')
             .values_list('numero', flat=True).first())
    if cfg.ambiente == 2:  # em teste a numeração é outra; olha a de produção para não começar abaixo dela
        maior = max(maior or 0, Nota.objects.filter(serie=cfg.serie, ambiente=1, numero__isnull=False)
                    .order_by('-numero').values_list('numero', flat=True).first() or 0)
    if maior and cfg.proximo_numero <= maior:
        cfg.proximo_numero = maior + 1
        cfg._change_reason = f'numeração continua após a nota {maior}'
        cfg.save()
    ie = None
    if not cfg.ie:
        ultima = Nota.objects.filter(importada=True).order_by('-emissao').first()
        if ultima:
            cfg.ie = _x(etree.fromstring(ultima.xml_autorizado.encode()), 'emit/IE')
            cfg.save()
            ie = cfg.ie
    return cfg.serie, cfg.proximo_numero, ie


def importar_tudo(caminhos, cnpj):
    """Lê, cria as operações, os destinatários, o NCM e as notas, e acerta a numeração. Devolve um resumo."""
    autorizadas, canceladas, contagem = ler(caminhos, cnpj)
    resumo = dict(contagem)
    regras, criadas, atualizadas = criar_regras(autorizadas, canceladas)
    participantes, novos = cadastrar_participantes(autorizadas)
    naturezas = {}
    for inf, _, _ in autorizadas.values():
        dest = inf.find(f'{NS}dest')
        naturezas.setdefault(_x(dest, 'CNPJ'), _x(inf, 'ide/natOp'))
    compradores, cooperados = ligar_cadastros(participantes, naturezas)
    dados_do_emitente(autorizadas)
    banco = dados_bancarios(regras)
    produtos, ncm = cadastrar_ncm(autorizadas)
    resumo['notas novas'] = criar_notas(autorizadas, canceladas, regras, participantes, produtos)
    NotaAnterior.objects.all().delete()
    serie, proximo, ie = acertar_numeracao()
    resumo.update({'notas autorizadas lidas': len(autorizadas), 'canceladas': len(canceladas & set(autorizadas)),
                   'regras criadas': criadas, 'regras atualizadas': atualizadas, 'destinatários': len(participantes),
                   'destinatários novos': novos, 'compradores criados': compradores, 'cooperados criados': cooperados,
                   'conta para depósito': banco, 'programas da entrega': ProgramaEntrega.objects.count(),
                   'produtos com NCM gravado': ncm, 'série': serie, 'próxima nota': proximo,
                   'IE gravada': ie or ''})
    return resumo


def sugestao_de_ncm(nome, tabela):
    """(ncm, unidade, nome nas notas) do produto de nome parecido no histórico, ou None."""
    alvo = _normal(nome)
    if alvo in tabela:
        return (*tabela[alvo], alvo)
    candidatos = [n for n in tabela if n and (n.startswith(alvo + ' ') or alvo.startswith(n + ' '))]
    if len(candidatos) == 1 or len({tabela[c][0] for c in candidatos}) == 1 and candidatos:
        return (*tabela[candidatos[0]], candidatos[0])
    return None
