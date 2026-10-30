"""Leitura de uma nota autorizada como ela saiu (itens, impostos, observações) e o nome padrão dos arquivos."""

import re
import unicodedata
from decimal import Decimal

from lxml import etree

NS = '{http://www.portalfiscal.inf.br/nfe}'


def _x(el, caminho):
    if el is None:
        return ''
    achado = el.find('.//' + '/'.join(NS + p for p in caminho.split('/')))
    return achado.text if achado is not None and achado.text else ''


def _d(texto):
    try:
        return Decimal(texto or '0')
    except Exception:
        return Decimal('0')


def _inf(xml):
    try:
        return etree.fromstring(xml.encode()).find(f'.//{NS}infNFe')
    except (etree.XMLSyntaxError, AttributeError):
        return None


def itens(xml):
    inf = _inf(xml)
    linhas = []
    for det in inf.findall(f'{NS}det') if inf is not None else []:
        icms = det.find(f'{NS}imposto/{NS}ICMS')
        linhas.append({
            'nome': _x(det, 'prod/xProd'), 'ncm': _x(det, 'prod/NCM'), 'cfop': _x(det, 'prod/CFOP'),
            'cst_icms': _x(icms[0], 'CST') if icms is not None and len(icms) else '',
            'cst_pis': _x(det, 'imposto/PIS/*/CST') or etree.QName(det.find(f'{NS}imposto/{NS}PIS')[0]).localname,
            'cst_cofins': _x(det, 'imposto/COFINS/*/CST'), 'cst_ibscbs': _x(det, 'imposto/IBSCBS/CST'),
            'classificacao': _x(det, 'imposto/IBSCBS/cClassTrib'), 'quantidade': _d(_x(det, 'prod/qCom')),
            'unidade': _x(det, 'prod/uCom'), 'unitario': _d(_x(det, 'prod/vUnCom')), 'total': _d(_x(det, 'prod/vProd'))})
    return linhas


def impostos(xml):
    inf = _inf(xml)
    t = lambda c: _d(_x(inf, c))
    tem_ibscbs = inf is not None and inf.find(f'.//{NS}IBSCBSTot') is not None
    return {
        'total': t('total/ICMSTot/vNF'), 'base_icms': t('total/ICMSTot/vBC'), 'valor_icms': t('total/ICMSTot/vICMS'),
        'pis': t('total/ICMSTot/vPIS'), 'cofins': t('total/ICMSTot/vCOFINS'), 'ibscbs': tem_ibscbs,
        'base_ibscbs': t('IBSCBSTot/vBCIBSCBS'), 'ibs_uf': (_d(_x(inf, 'gIBSUF/pIBSUF')), t('IBSCBSTot/gIBS/gIBSUF/vIBSUF')),
        'ibs_mun': (_d(_x(inf, 'gIBSMun/pIBSMun')), t('IBSCBSTot/gIBS/gIBSMun/vIBSMun')),
        'cbs': (_d(_x(inf, 'gCBS/pCBS')), t('IBSCBSTot/gCBS/vCBS')), 'reducao': _d(_x(inf, 'gIBSUF/gRed/pRedAliq')),
        'cst_ibscbs': _x(inf, 'IBSCBS/CST'), 'classificacao': _x(inf, 'IBSCBS/cClassTrib'),
        'ano': _x(inf, 'ide/dhEmi')[:4], 'do_xml': True,
    }


def observacoes(xml):
    inf = _inf(xml)
    return _x(inf, 'infAdic/infAdFisco'), _x(inf, 'infAdic/infCpl')


def nome_do_arquivo(nota, extensao):
    """"número da NF - identificação do cliente - dd-mm-aaaa.extensão", sem caracteres que atrapalhem no celular."""
    cliente = unicodedata.normalize('NFKD', nota.participante.nome).encode('ascii', 'ignore').decode()
    cliente = re.sub(r'[^A-Za-z0-9 .()-]+', ' ', cliente)
    cliente = re.sub(r'\s+', ' ', cliente).strip()[:80] or nota.participante.documento
    quando = (nota.emissao or nota.criado_em).astimezone() if (nota.emissao or nota.criado_em) else None
    data = f'{quando:%d-%m-%Y}' if quando else ''
    return f'{nota.numero or "rascunho"} - {cliente} - {data}.{extensao}'
