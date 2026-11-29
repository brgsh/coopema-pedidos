"""
Montagem, assinatura e validação da NF-e 4.00 (leiaute PL_010, com os grupos da reforma tributária disponíveis).

O certificado A1 (.pfx) fica no servidor, fora da pasta do sistema e do banco: caminho em FISCAL_CERTIFICADO e senha em
FISCAL_CERTIFICADO_SENHA, no arquivo de ambiente (/etc/coopema-pedidos/env). Nunca vai para o banco nem para a tela.
"""

import os
import random
import re
import unicodedata
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
from pathlib import Path

import base64
import hashlib

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.serialization import pkcs12
from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone
from lxml import etree

from .models import HOMOLOGACAO, PRODUCAO, Configuracao, Nota, Participante, RegraFiscal

NS = 'http://www.portalfiscal.inf.br/nfe'
VERSAO = '4.00'
UF_CODIGO = {'RS': '43', 'SC': '42', 'PR': '41', 'SP': '35'}
MODELO = '55'
XSD = Path(__file__).resolve().parent / 'schemas' / 'nfe_v4.00.xsd'
NOME_HOMOLOGACAO = 'NF-E EMITIDA EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL'
VERSAO_SISTEMA = 'COOPEMA 1.0'
OID_CNPJ = '2.16.76.1.3.3'  # ICP-Brasil: CNPJ da pessoa jurídica no certificado


def digitos(texto):
    return ''.join(c for c in str(texto or '') if c.isdigit())


def _dinheiro(valor, casas=2):
    return str(Decimal(valor).quantize(Decimal(1).scaleb(-casas), ROUND_HALF_UP))


TROCAS = str.maketrans({'—': '-', '–': '-', '‒': '-', '“': '"', '”': '"', '‘': "'", '’': "'", '…': '...',
                        'º': 'o', 'ª': 'a', '•': '-', '\u00a0': ' '})


def _texto(texto, limite):
    """
    Texto da nota: sem quebras e sem espaços duplos (a SEFAZ rejeita), só com caracteres do Latin-1 (o esquema aceita de
    "!" a "ÿ": acentos sim, travessão e aspas curvas não), no tamanho máximo do campo.
    """
    texto = str(texto or '').translate(TROCAS)
    texto = ''.join(c if ord(c) <= 0xFF else unicodedata.normalize('NFKD', c).encode('latin-1', 'ignore').decode('latin-1')
                    for c in texto)
    return re.sub(r'\s+', ' ', texto).strip()[:limite].strip()


# ─── Certificado ─────────────────────────────────────────────────────────────

class Certificado:
    def __init__(self, chave, cert, cadeia):
        self.chave, self.cert, self.cadeia = chave, cert, cadeia

    @property
    def titular(self):
        return self.cert.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)[0].value

    @property
    def validade(self):
        return self.cert.not_valid_after_utc

    @property
    def cnpj(self):
        """CNPJ do titular: no campo próprio da ICP-Brasil ou no fim do nome ("RAZÃO SOCIAL:CNPJ")."""
        try:
            alternativos = self.cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            for outro in alternativos:
                if isinstance(outro, x509.OtherName) and outro.type_id.dotted_string == OID_CNPJ:
                    achado = digitos(outro.value.decode('latin-1', 'ignore'))[-14:]
                    if len(achado) == 14:
                        return achado
        except x509.ExtensionNotFound:
            pass
        fim = self.titular.rsplit(':', 1)[-1]
        return digitos(fim) if len(digitos(fim)) == 14 else ''


def _senha_do_servidor():
    """
    Senha do certificado: FISCAL_CERTIFICADO_SENHA_ARQUIVO (arquivo só com a senha, o recomendado: não passa pelas regras
    de aspas do systemd nem fica no ambiente do processo) ou FISCAL_CERTIFICADO_SENHA.
    """
    arquivo = os.environ.get('FISCAL_CERTIFICADO_SENHA_ARQUIVO', '')
    if arquivo:
        try:
            return Path(arquivo).read_text(encoding='utf-8').rstrip('\r\n')
        except OSError:
            raise ValidationError('O arquivo da senha do certificado não foi encontrado ou não pode ser lido pelo sistema.')
    return getattr(settings, 'FISCAL_CERTIFICADO_SENHA', None) or os.environ.get('FISCAL_CERTIFICADO_SENHA', '')


def carregar_certificado(caminho=None, senha=None):
    caminho = caminho or getattr(settings, 'FISCAL_CERTIFICADO', '') or os.environ.get('FISCAL_CERTIFICADO', '')
    senha = senha if senha is not None else _senha_do_servidor()
    if not caminho:
        raise ValidationError('Certificado digital não configurado no servidor (FISCAL_CERTIFICADO).')
    try:
        dados = Path(caminho).read_bytes()
    except OSError:
        raise ValidationError('O arquivo do certificado não foi encontrado ou não pode ser lido pelo sistema.')
    try:
        chave, cert, cadeia = pkcs12.load_key_and_certificates(dados, senha.encode() if senha else None)
    except ValueError:
        raise ValidationError('Não foi possível abrir o certificado: senha errada ou arquivo inválido.')
    if chave is None or cert is None:
        raise ValidationError('O arquivo não traz a chave privada do certificado (precisa ser A1, .pfx).')
    return Certificado(chave, cert, cadeia or [])


def conferir_certificado(certificado, cnpj, agora=None):
    """Lista de problemas (vazia se o certificado serve para emitir pela cooperativa)."""
    agora = agora or timezone.now()
    problemas = []
    if certificado.validade < agora:
        problemas.append(f'O certificado venceu em {certificado.validade:%d/%m/%Y}.')
    if certificado.cnpj and digitos(cnpj) and certificado.cnpj != digitos(cnpj):
        problemas.append(f'O certificado é do CNPJ {certificado.cnpj}, não do CNPJ da cooperativa.')
    return problemas


# ─── Chave de acesso ─────────────────────────────────────────────────────────

def digito_verificador(base):
    """Módulo 11 com pesos de 2 a 9, da direita para a esquerda (Manual de Orientação do Contribuinte)."""
    soma, peso = 0, 2
    for algarismo in reversed(base):
        soma += int(algarismo) * peso
        peso = 2 if peso == 9 else peso + 1
    resto = soma % 11
    return '0' if resto < 2 else str(11 - resto)


def dia_da_emissao(nota):
    """O dia da emissão no fuso do emissor (o mesmo do XML): é a data de competência do lançamento no financeiro."""
    return timezone.localtime(nota.emissao).date()


def vencimento_da_fatura(nota):
    """
    Vencimento da duplicata: emissão + o prazo da regra, para saída a prazo com forma de pagamento (diferente de "90 — sem
    pagamento"). Sem fatura, devolve None. É o que vai no grupo `cobr` do XML e no vencimento do contas a receber.
    """
    regra = nota.regra
    if nota.tipo == 1 and regra.a_prazo and regra.pagamento != '90':
        return dia_da_emissao(nota) + timedelta(days=regra.prazo_pagamento)
    return None


def chave_de_acesso(*, uf, emissao, cnpj, serie, numero, codigo_numerico, tipo_emissao=1):
    base = (f'{UF_CODIGO[uf]}{emissao:%y%m}{digitos(cnpj):0>14}{MODELO}{serie:03d}{numero:09d}{tipo_emissao}'
            f'{codigo_numerico:0>8}')
    return base + digito_verificador(base)


def _codigo_numerico(numero):
    """8 algarismos aleatórios, diferentes do número da nota (regra da SEFAZ)."""
    while True:
        codigo = f'{random.SystemRandom().randint(0, 99999999):08d}'
        if int(codigo) != numero:
            return codigo


# ─── Montagem do XML ─────────────────────────────────────────────────────────

def _sub(pai, tag, texto=None):
    el = etree.SubElement(pai, f'{{{NS}}}{tag}')
    if texto is not None:
        el.text = str(texto)
    return el


def _endereco(pai, tag, p, *, com_pais=True):
    e = _sub(pai, tag)
    _sub(e, 'xLgr', _texto(p.logradouro, 60))
    _sub(e, 'nro', _texto(p.numero, 60))
    if p.complemento:
        _sub(e, 'xCpl', _texto(p.complemento, 60))
    _sub(e, 'xBairro', _texto(p.bairro, 60))
    _sub(e, 'cMun', p.codigo_municipio)
    _sub(e, 'xMun', _texto(p.municipio, 60))
    _sub(e, 'UF', p.uf)
    _sub(e, 'CEP', digitos(p.cep))
    if com_pais:
        _sub(e, 'cPais', '1058')
        _sub(e, 'xPais', 'Brasil')
    if p.telefone:
        _sub(e, 'fone', digitos(p.telefone))
    return e


def _icms(imposto, regra, origem, valor):
    grupo = {'00': 'ICMS00', '40': 'ICMS40', '41': 'ICMS40', '50': 'ICMS40', '51': 'ICMS51', '90': 'ICMS90'}[regra.cst_icms]
    icms = _sub(_sub(imposto, 'ICMS'), grupo)
    _sub(icms, 'orig', origem)
    _sub(icms, 'CST', regra.cst_icms)
    valor_icms = Decimal('0')
    if regra.cst_icms == '00':
        valor_icms = (valor * regra.aliquota_icms / 100).quantize(Decimal('0.01'), ROUND_HALF_UP)
        _sub(icms, 'modBC', '3')
        _sub(icms, 'vBC', _dinheiro(valor))
        _sub(icms, 'pICMS', _dinheiro(regra.aliquota_icms, 4))
        _sub(icms, 'vICMS', _dinheiro(valor_icms))
    elif regra.cst_icms == '51':  # diferimento total, como nas entradas para CONAB e PAA
        for tag, v in (('modBC', '3'), ('pRedBC', '100.00'), ('vBC', '0.00'), ('pICMS', '0.00'), ('vICMSOp', '0.00'),
                       ('pDif', '100.0000'), ('vICMSDif', '0.00'), ('vICMS', '0.00')):
            _sub(icms, tag, v)
    elif regra.cst_icms == '90':
        for tag, v in (('modBC', '3'), ('vBC', '0.00'), ('pRedBC', '100.00'), ('pICMS', '0.00'), ('vICMS', '0.00')):
            _sub(icms, tag, v)
    return valor_icms, (valor if regra.cst_icms == '00' else Decimal('0'))


def _percentual(valor):
    return _dinheiro(valor, 2 if Decimal(valor) == Decimal(valor).quantize(Decimal('0.01')) else 4)


def _ibscbs(imposto, regra, cfg, valor):
    """Grupo IBS/CBS do item (reforma tributária), com a redução da regra e, se houver, a compra governamental."""
    g = _sub(imposto, 'IBSCBS')
    _sub(g, 'CST', regra.cst_ibscbs)
    _sub(g, 'cClassTrib', regra.classificacao_tributaria)
    base = _sub(g, 'gIBSCBS')
    _sub(base, 'vBC', _dinheiro(valor))
    fator = (100 - regra.reducao_ibscbs) / 100
    valores = {}
    for grupo, tag, aliquota in (('gIBSUF', 'IBSUF', cfg.aliquota_ibs_uf), ('gIBSMun', 'IBSMun', cfg.aliquota_ibs_mun)):
        el = _sub(base, grupo)
        _sub(el, f'p{tag}', _percentual(aliquota))
        efetiva = aliquota * fator
        if regra.reducao_ibscbs:
            red = _sub(el, 'gRed')
            _sub(red, 'pRedAliq', _dinheiro(regra.reducao_ibscbs))
            _sub(red, 'pAliqEfet', _percentual(efetiva))
        valores[tag] = (valor * efetiva / 100).quantize(Decimal('0.01'), ROUND_HALF_UP)
        _sub(el, f'v{tag}', _dinheiro(valores[tag]))
    _sub(base, 'vIBS', _dinheiro(valores['IBSUF'] + valores['IBSMun']))
    cbs = _sub(base, 'gCBS')
    _sub(cbs, 'pCBS', _percentual(cfg.aliquota_cbs))
    efetiva = cfg.aliquota_cbs * fator
    if regra.reducao_ibscbs:
        red = _sub(cbs, 'gRed')
        _sub(red, 'pRedAliq', _dinheiro(regra.reducao_ibscbs))
        _sub(red, 'pAliqEfet', _percentual(efetiva))
    valores['CBS'] = (valor * efetiva / 100).quantize(Decimal('0.01'), ROUND_HALF_UP)
    _sub(cbs, 'vCBS', _dinheiro(valores['CBS']))
    if regra.ente_governamental:
        gov = _sub(base, 'gTribCompraGov')
        resto = (100 - regra.redutor_compra_governamental) / 100
        for tag, aliquota in (('IBSUF', cfg.aliquota_ibs_uf), ('IBSMun', cfg.aliquota_ibs_mun), ('CBS', cfg.aliquota_cbs)):
            _sub(gov, f'pAliq{tag}', _percentual(aliquota * resto))
            _sub(gov, f'vTrib{tag}', _dinheiro(valor * aliquota * resto / 100))
    return valores


def _pis_cofins(imposto, tag, cst, aliquota, valor):
    sufixo = 'PIS' if tag == 'PIS' else 'COFINS'
    grupo = _sub(imposto, tag)
    calculado = (valor * aliquota / 100).quantize(Decimal('0.01'), ROUND_HALF_UP)
    if cst == '01':
        g = _sub(grupo, f'{sufixo}Aliq')
        _sub(g, 'CST', cst)
        _sub(g, 'vBC', _dinheiro(valor))
        _sub(g, f'p{sufixo}', _dinheiro(aliquota, 4))
        _sub(g, f'v{sufixo}', _dinheiro(calculado))
        return calculado
    if cst in ('04', '05', '06', '07', '08', '09'):
        _sub(_sub(grupo, f'{sufixo}NT'), 'CST', cst)
        return Decimal('0')
    g = _sub(grupo, f'{sufixo}Outr')
    _sub(g, 'CST', cst)
    _sub(g, 'vBC', _dinheiro(valor))
    _sub(g, f'p{sufixo}', _dinheiro(aliquota, 4))
    _sub(g, f'v{sufixo}', _dinheiro(calculado))
    return calculado


def texto_funrural(regra, total):
    """Texto do FUNRURAL recolhido na entrada do produtor, como nas notas anteriores da COOPEMA."""
    if not regra.funrural:
        return ''
    valor = (total * regra.funrural / 100).quantize(Decimal('0.01'), ROUND_HALF_UP)
    virgula = lambda v: f'{v:.2f}'.replace('.', ',')
    return f'Recolhido FUNRURAL de {virgula(regra.funrural)}% sobre o valor da NF-e = R$ {virgula(valor)}.'


def _virgula(valor):
    return f'{valor:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def produtores_da_nota(nota):
    """[(nome, CAF)] dos cooperados cujas entregas esta nota vende, sem repetir."""
    vistos = {}
    for f in nota.fornecimentos.select_related('cooperado', 'unidade').order_by('cooperado__nome'):
        caf = (f.unidade.caf_numero if f.unidade_id else '') or ''
        if not caf and f.cooperado_id:
            unidade = f.cooperado.unidade_principal()
            caf = unidade.caf_numero if unidade else ''
        vistos.setdefault(f.cooperado.nome, f'CAF {caf}' if caf else 'CAF não informada')
    return list(vistos.items())


def informacoes_complementares(nota, total=None):
    """
    Texto das informações complementares, na ordem da COOPEMA: demais observações da operação; bloco preenchido pela
    nota (depósito, empenho, entrega, programa); IRPJ retido; FUNRURAL; RECIBOS; observações desta nota; PRODUTORES.
    """
    regra, cfg = nota.regra, Configuracao.atual()
    total = total if total is not None else sum((i.valor_total() for i in nota.itens.all()), Decimal('0'))
    partes = [regra.informacoes]
    if regra.modelo_observacoes:
        campos = {'banco': cfg.dados_bancarios, 'empenho': nota.empenho_numero or (nota.empenho.numero if nota.empenho_id else ''),
                  'entrega': f'{nota.entrega_em:%d/%m/%Y}' if nota.entrega_em else '',
                  'programa': nota.programa_entrega.nome if nota.programa_entrega_id else ''}
        partes.append(re.sub(r'\[\[(\w+)\]\]', lambda m: campos.get(m.group(1), m.group(0)), regra.modelo_observacoes))
    if regra.irpj:
        valor = (total * regra.irpj / 100).quantize(Decimal('0.01'), ROUND_HALF_UP)
        partes.append(f'Recolhido IRPJ de {_virgula(regra.irpj)}% sobre o valor da NF-e = R$ {_virgula(valor)}.')
    partes.append(texto_funrural(regra, total))
    if regra.listar_recibos and nota.lista_de_recibos():
        partes.append('RECIBOS: ' + '; '.join(nota.lista_de_recibos()) + ';')
    partes.append(nota.informacoes)
    if regra.listar_produtores:
        produtores = produtores_da_nota(nota)
        if produtores:
            partes.append('PRODUTORES: ' + '; '.join(f'{nome} ({caf})' for nome, caf in produtores) + '.')
    return ' '.join(p.strip() for p in partes if p and p.strip())


def montar(nota, *, cnpj, razao_social, configuracao=None):
    """XML da NF-e (sem assinatura). Também confere os cadastros e devolve a lista do que falta, se faltar."""
    cfg = configuracao or Configuracao.atual()
    regra, p = nota.regra, nota.participante
    itens = list(nota.itens.select_related('produto', 'produto__fiscal'))
    faltas = []
    if not cfg.ie:
        faltas.append('Informe a inscrição estadual da cooperativa em Notas fiscais → Configuração.')
    if not digitos(cnpj):
        faltas.append('Informe o CNPJ em Atas e assembleias → Dados da cooperativa.')
    if not itens:
        faltas.append('A nota não tem itens.')
    for item in itens:
        if not item.ncm_fiscal():
            faltas.append(f'{item.nome()}: falta o NCM (dados fiscais do produto).')
    if p.indicador_ie == Participante.CONTRIBUINTE and not p.ie:
        faltas.append(f'{p}: contribuinte do ICMS precisa da inscrição estadual.')
    if regra.pagamento == '99' and not regra.descricao_pagamento:
        faltas.append(f'Regra "{regra}": com forma de pagamento "Outros", descreva o pagamento.')
    if regra.exige_referencia and not nota.lista_de_referencias() and not nota.referencias_produtor.exists():
        faltas.append(f'A operação "{regra}" exige a nota do produtor referenciada (aba Referências).')
    if regra.tipo != nota.tipo:
        faltas.append('A regra fiscal é de outro tipo de nota (entrada × saída).')
    if nota.ambiente == PRODUCAO and not regra.conferida:
        faltas.append(f'Regra "{regra}" ainda não foi conferida pela contadora: em produção não se emite com ela.')
    if faltas:
        raise ValidationError(faltas)

    emissao = timezone.localtime(nota.emissao)
    interestadual = p.uf != cfg.uf
    cfop = regra.cfop_interestadual if interestadual and regra.cfop_interestadual else regra.cfop
    raiz = etree.Element(f'{{{NS}}}NFe', nsmap={None: NS})
    inf = _sub(raiz, 'infNFe')
    inf.set('versao', VERSAO)
    inf.set('Id', f'NFe{nota.chave}')

    ide = _sub(inf, 'ide')
    for tag, valor in (('cUF', UF_CODIGO[cfg.uf]), ('cNF', nota.codigo_numerico), ('natOp', _texto(regra.natureza, 60)),
                       ('mod', MODELO), ('serie', nota.serie), ('nNF', nota.numero),
                       ('dhEmi', emissao.isoformat(timespec='seconds')), ('tpNF', nota.tipo),
                       ('idDest', 2 if interestadual else 1), ('cMunFG', cfg.codigo_municipio), ('tpImp', 1),
                       ('tpEmis', nota.tipo_emissao), ('cDV', nota.chave[-1]), ('tpAmb', nota.ambiente), ('finNFe', regra.finalidade),
                       ('indFinal', 1 if regra.consumidor_final else 0), ('indPres', 9), ('indIntermed', 0),
                       ('procEmi', 0), ('verProc', VERSAO_SISTEMA)):
        _sub(ide, tag, valor)
    if nota.tipo_emissao == 6:  # contingência SVC-AN: quando entrou e por quê (MOC, grupo B, campos B28/B29)
        if not cfg.contingencia_inicio or len((cfg.contingencia_justificativa or '').strip()) < 15:
            raise ValidationError('Contingência sem data de entrada ou sem motivo (mínimo 15 letras).')
        _sub(ide, 'dhCont', timezone.localtime(cfg.contingencia_inicio).isoformat(timespec='seconds'))
        _sub(ide, 'xJust', _texto(cfg.contingencia_justificativa, 256))
    for ref in nota.lista_de_referencias():
        _sub(_sub(ide, 'NFref'), 'refNFe', ref)
    for ref in nota.referencias_produtor.all():
        nfp = _sub(_sub(ide, 'NFref'), 'refNFP')
        for tag, valor in (('cUF', UF_CODIGO[ref.uf]), ('AAMM', f'{ref.emissao:%y%m}'), ('CPF', digitos(ref.cpf)),
                           ('IE', digitos(ref.ie)), ('mod', ref.modelo), ('serie', ref.serie), ('nNF', ref.numero)):
            _sub(nfp, tag, valor)
    if regra.ente_governamental:
        gov = _sub(ide, 'gCompraGov')
        _sub(gov, 'tpEnteGov', regra.ente_governamental)
        _sub(gov, 'pRedutor', _dinheiro(regra.redutor_compra_governamental))
        _sub(gov, 'tpOperGov', 1)

    emit = _sub(inf, 'emit')
    _sub(emit, 'CNPJ', digitos(cnpj))
    _sub(emit, 'xNome', _texto(cfg.razao_social or razao_social, 60))
    if cfg.nome_fantasia:
        _sub(emit, 'xFant', _texto(cfg.nome_fantasia, 60))
    _endereco(emit, 'enderEmit', cfg)
    _sub(emit, 'IE', cfg.ie)
    if cfg.im and cfg.cnae:
        _sub(emit, 'IM', cfg.im)
        _sub(emit, 'CNAE', cfg.cnae)
    _sub(emit, 'CRT', cfg.crt)

    dest = _sub(inf, 'dest')
    _sub(dest, 'CNPJ' if p.cnpj() else 'CPF', p.documento)
    _sub(dest, 'xNome', NOME_HOMOLOGACAO if nota.ambiente == HOMOLOGACAO else _texto(p.nome, 60))
    _endereco(dest, 'enderDest', p)
    _sub(dest, 'indIEDest', p.indicador_ie)
    if p.ie and p.indicador_ie != Participante.ISENTO:
        _sub(dest, 'IE', p.ie)
    if p.email:
        _sub(dest, 'email', p.email)

    total_produtos = total_icms = total_bc = total_pis = total_cofins = Decimal('0')
    reforma = {'IBSUF': Decimal('0'), 'IBSMun': Decimal('0'), 'CBS': Decimal('0')}
    for n, item in enumerate(itens, 1):
        fiscal = getattr(item.produto, 'fiscal', None) if item.produto_id else None
        valor = item.valor_total()
        det = _sub(inf, 'det')
        det.set('nItem', str(n))
        prod = _sub(det, 'prod')
        unidade = item.unidade_fiscal() or 'UN'
        for tag, v in (('cProd', item.codigo or item.produto_id), ('cEAN', 'SEM GTIN'), ('xProd', _texto(item.nome(), 120)),
                       ('NCM', item.ncm_fiscal())):
            _sub(prod, tag, v)
        if fiscal and fiscal.cest:
            _sub(prod, 'CEST', fiscal.cest)
        if regra.cbenef:
            _sub(prod, 'cBenef', regra.cbenef)
        for tag, v in (('CFOP', cfop), ('uCom', unidade), ('qCom', _dinheiro(item.quantidade, 4)),
                       ('vUnCom', _dinheiro(item.valor_unitario, 10)), ('vProd', _dinheiro(valor)), ('cEANTrib', 'SEM GTIN'),
                       ('uTrib', unidade), ('qTrib', _dinheiro(item.quantidade, 4)),
                       ('vUnTrib', _dinheiro(item.valor_unitario, 10)), ('indTot', 1)):
            _sub(prod, tag, v)
        imposto = _sub(det, 'imposto')
        icms, bc = _icms(imposto, regra, fiscal.origem if fiscal else '0', valor)
        total_pis += _pis_cofins(imposto, 'PIS', regra.cst_pis, regra.aliquota_pis, valor)
        total_cofins += _pis_cofins(imposto, 'COFINS', regra.cst_cofins, regra.aliquota_cofins, valor)
        if cfg.informar_ibscbs:
            for k, v in _ibscbs(imposto, regra, cfg, valor).items():
                reforma[k] += v
        total_produtos, total_icms, total_bc = total_produtos + valor, total_icms + icms, total_bc + bc

    tot = _sub(_sub(inf, 'total'), 'ICMSTot')
    for tag, v in (('vBC', total_bc), ('vICMS', total_icms), ('vICMSDeson', 0), ('vFCP', 0), ('vBCST', 0), ('vST', 0),
                   ('vFCPST', 0), ('vFCPSTRet', 0), ('vProd', total_produtos), ('vFrete', 0), ('vSeg', 0), ('vDesc', 0),
                   ('vII', 0), ('vIPI', 0), ('vIPIDevol', 0), ('vPIS', total_pis), ('vCOFINS', total_cofins), ('vOutro', 0),
                   ('vNF', total_produtos)):
        _sub(tot, tag, _dinheiro(v))
    if cfg.informar_ibscbs:
        rt = _sub(tot.getparent(), 'IBSCBSTot')
        _sub(rt, 'vBCIBSCBS', _dinheiro(total_produtos))
        gibs = _sub(rt, 'gIBS')
        for grupo, tag in (('gIBSUF', 'IBSUF'), ('gIBSMun', 'IBSMun')):
            el = _sub(gibs, grupo)
            for t, v in (('vDif', 0), ('vDevTrib', 0), (f'v{tag}', reforma[tag])):
                _sub(el, t, _dinheiro(v))
        for t, v in (('vIBS', reforma['IBSUF'] + reforma['IBSMun']), ('vCredPres', 0), ('vCredPresCondSus', 0)):
            _sub(gibs, t, _dinheiro(v))
        gcbs = _sub(rt, 'gCBS')
        for t, v in (('vDif', 0), ('vDevTrib', 0), ('vCBS', reforma['CBS']), ('vCredPres', 0), ('vCredPresCondSus', 0)):
            _sub(gcbs, t, _dinheiro(v))
        _sub(tot.getparent(), 'vNFTot', _dinheiro(total_produtos))

    _sub(_sub(inf, 'transp'), 'modFrete', 9)
    vencimento = vencimento_da_fatura(nota)
    if vencimento is not None:
        cobr = _sub(inf, 'cobr')
        fat = _sub(cobr, 'fat')
        for tag, v in (('nFat', nota.numero), ('vOrig', _dinheiro(total_produtos)), ('vDesc', '0.00'),
                       ('vLiq', _dinheiro(total_produtos))):
            _sub(fat, tag, v)
        dup = _sub(cobr, 'dup')
        for tag, v in (('nDup', '001'), ('dVenc', vencimento.isoformat()), ('vDup', _dinheiro(total_produtos))):
            _sub(dup, tag, v)
    det_pag = _sub(_sub(inf, 'pag'), 'detPag')
    if regra.pagamento != '90':
        _sub(det_pag, 'indPag', 1 if regra.a_prazo else 0)
    _sub(det_pag, 'tPag', regra.pagamento)
    if regra.pagamento == '99':
        _sub(det_pag, 'xPag', _texto(regra.descricao_pagamento, 60))
    _sub(det_pag, 'vPag', _dinheiro(0 if regra.pagamento == '90' else total_produtos))

    informacoes = informacoes_complementares(nota, total_produtos)
    if regra.observacao_icms or informacoes:
        adic = _sub(inf, 'infAdic')
        if regra.observacao_icms:
            _sub(adic, 'infAdFisco', _texto(regra.observacao_icms, 2000))
        if informacoes:
            _sub(adic, 'infCpl', _texto(informacoes, 5000))
    if cfg.resp_cnpj:
        resp = _sub(inf, 'infRespTec')
        _sub(resp, 'CNPJ', cfg.resp_cnpj)
        _sub(resp, 'xContato', _texto(cfg.resp_contato or razao_social, 60))
        _sub(resp, 'email', cfg.resp_email)
        _sub(resp, 'fone', cfg.resp_fone or cfg.telefone)
    nota.valor_total = total_produtos
    return raiz


# ─── Assinatura e validação ──────────────────────────────────────────────────

DS = 'http://www.w3.org/2000/09/xmldsig#'
C14N = 'http://www.w3.org/TR/2001/REC-xml-c14n-20010315'


def _c14n(elemento):
    # libxml 2.14.6 introduz xmlns="" indevido ao canonicalizar determinadas
    # subárvores. Materializar a raiz preservando namespaces em escopo evita
    # esse desvio; C14N 1.0 também herda atributos xml:* dos ancestrais.
    copia = etree.fromstring(etree.tostring(elemento, with_tail=False),
                            etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True))
    herdados = {}
    for ancestral in reversed(list(elemento.iterancestors())):
        herdados.update({k: v for k, v in ancestral.attrib.items() if k.startswith('{http://www.w3.org/XML/1998/namespace}')})
    for chave, valor in herdados.items():
        if chave not in copia.attrib:
            copia.set(chave, valor)
    return etree.tostring(copia, method='c14n', exclusive=False, with_comments=False)


def assinar(raiz, certificado, elemento=None):
    """
    Assinatura XMLDSig envelopada da infNFe, como o Manual de Orientação pede: RSA-SHA1, digest SHA1, C14N inclusiva e
    a Signature sem prefixo (namespace padrão do xmldsig), irmã da infNFe. Feita à mão porque as bibliotecas que
    trocam o prefixo "ds:" depois de assinar invalidam a assinatura.
    """
    inf = elemento if elemento is not None else raiz.find(f'{{{NS}}}infNFe')
    digest = base64.b64encode(hashlib.sha1(_c14n(inf)).digest()).decode()
    assinatura = etree.SubElement(raiz, f'{{{DS}}}Signature', nsmap={None: DS})
    info = etree.SubElement(assinatura, f'{{{DS}}}SignedInfo')
    etree.SubElement(info, f'{{{DS}}}CanonicalizationMethod', Algorithm=C14N)
    etree.SubElement(info, f'{{{DS}}}SignatureMethod', Algorithm=f'{DS}rsa-sha1')
    referencia = etree.SubElement(info, f'{{{DS}}}Reference', URI=f'#{inf.get("Id")}')
    transformacoes = etree.SubElement(referencia, f'{{{DS}}}Transforms')
    etree.SubElement(transformacoes, f'{{{DS}}}Transform', Algorithm=f'{DS}enveloped-signature')
    etree.SubElement(transformacoes, f'{{{DS}}}Transform', Algorithm=C14N)
    etree.SubElement(referencia, f'{{{DS}}}DigestMethod', Algorithm=f'{DS}sha1')
    etree.SubElement(referencia, f'{{{DS}}}DigestValue').text = digest
    valor = certificado.chave.sign(_c14n(info), padding.PKCS1v15(), hashes.SHA1())
    etree.SubElement(assinatura, f'{{{DS}}}SignatureValue').text = base64.b64encode(valor).decode()
    dados = etree.SubElement(etree.SubElement(assinatura, f'{{{DS}}}KeyInfo'), f'{{{DS}}}X509Data')
    etree.SubElement(dados, f'{{{DS}}}X509Certificate').text = base64.b64encode(
        certificado.cert.public_bytes(serialization.Encoding.DER)).decode()
    return raiz


@lru_cache(maxsize=8)
def _esquema(caminho=XSD):
    return etree.XMLSchema(etree.parse(str(caminho)))


def validar(raiz, esquema=XSD):
    """Erros do XML contra o esquema oficial (lista vazia = válido)."""
    esquema = _esquema(esquema)
    if esquema.validate(raiz):
        return []
    return [f'linha {e.line}: {e.message}' for e in esquema.error_log]


def para_texto(raiz):
    return etree.tostring(raiz, encoding='unicode')


# ─── Preparar a nota ─────────────────────────────────────────────────────────

def preparar(nota, usuario=None, *, certificado=None, cnpj=None, razao_social=None):
    """Numera (se ainda não tem número), monta, assina e valida. A nota fica pronta para transmitir."""
    from django.db import transaction
    from assembleias.models import Cooperativa
    if not nota.editavel():
        raise ValidationError('Esta nota não pode mais ser alterada.')
    cooperativa = Cooperativa.atual()
    cnpj = cnpj or cooperativa.cnpj
    razao_social = razao_social or cooperativa.razao_social
    certificado = certificado or carregar_certificado()
    problemas = conferir_certificado(certificado, cnpj)
    if problemas:
        raise ValidationError(problemas)
    with transaction.atomic():
        cfg = Configuracao.objects.select_for_update().get_or_create(pk=1)[0]
        if nota.numero is None:
            nota.serie, nota.numero = cfg.serie, cfg.proximo_numero
            cfg.proximo_numero += 1
            cfg.save()
        nota.ambiente = cfg.ambiente if nota.status == Nota.RASCUNHO else nota.ambiente
        nota.emissao = timezone.now()
        nota.codigo_numerico = nota.codigo_numerico or _codigo_numerico(nota.numero)
        nota.tipo_emissao = 6 if cfg.contingencia_inicio else 1
        nota.chave = chave_de_acesso(uf=cfg.uf, emissao=timezone.localtime(nota.emissao), cnpj=cnpj, serie=nota.serie,
                                     numero=nota.numero, codigo_numerico=nota.codigo_numerico,
                                     tipo_emissao=nota.tipo_emissao)
        raiz = montar(nota, cnpj=cnpj, razao_social=razao_social, configuracao=cfg)
        # Valida o XML relido do texto: é exatamente o que vai para a SEFAZ.
        assinada = etree.fromstring(para_texto(assinar(raiz, certificado)).encode())
        erros = validar(assinada)
        if erros:
            raise ValidationError(['O XML não passou na validação do esquema oficial:'] + erros[:10])
        nota.xml, nota.status, nota.motivo = para_texto(assinada), Nota.PRONTA, ''
        nota._change_reason = f'assinada: chave {nota.chave}'
        nota.save()
    return nota


# ─── Eventos (cancelamento, carta de correção) e inutilização ──────────────────

ESQUEMAS = XSD.parent
CANCELAMENTO, CARTA_CORRECAO = '110111', '110110'
# Texto obrigatório da carta de correção, copiado do esquema oficial (e110110_v1.00.xsd).
CONDICAO_DE_USO_CCE = 'A Carta de Correcao e disciplinada pelo paragrafo 1o-A do art. 7o do Convenio S/N, de 15 de dezembro de 1970 e pode ser utilizada para regularizacao de erro ocorrido na emissao de documento fiscal, desde que o erro nao esteja relacionado com: I - as variaveis que determinam o valor do imposto tais como: base de calculo, aliquota, diferenca de preco, quantidade, valor da operacao ou da prestacao; II - a correcao de dados cadastrais que implique mudanca do remetente ou do destinatario; III - a data de emissao ou de saida.'


def _agora():
    return timezone.localtime().isoformat(timespec='seconds')


def evento(*, tipo, chave, cnpj, ambiente, sequencia, detalhes, certificado, uf='RS'):
    """Evento assinado (layout 1.00). `detalhes` = [(tag, valor)] do detEvento, depois da descrição."""
    raiz = etree.Element(f'{{{NS}}}evento', nsmap={None: NS})
    raiz.set('versao', '1.00')
    inf = _sub(raiz, 'infEvento')
    inf.set('Id', f'ID{tipo}{chave}{sequencia:02d}')
    for tag, valor in (('cOrgao', UF_CODIGO[uf]), ('tpAmb', ambiente), ('CNPJ', digitos(cnpj)), ('chNFe', chave),
                       ('dhEvento', _agora()), ('tpEvento', tipo), ('nSeqEvento', sequencia), ('verEvento', '1.00')):
        _sub(inf, tag, valor)
    det = _sub(inf, 'detEvento')
    det.set('versao', '1.00')
    _sub(det, 'descEvento', {CANCELAMENTO: 'Cancelamento', CARTA_CORRECAO: 'Carta de Correcao'}[tipo])
    for tag, valor in detalhes:
        _sub(det, tag, valor)
    return etree.fromstring(para_texto(assinar(raiz, certificado, inf)).encode())


def evento_cancelamento(nota, justificativa, *, cnpj, certificado):
    return evento(tipo=CANCELAMENTO, chave=nota.chave, cnpj=cnpj, ambiente=nota.ambiente, sequencia=1,
                  certificado=certificado, detalhes=[('nProt', nota.protocolo), ('xJust', _texto(justificativa, 255))])


def evento_carta_correcao(nota, texto, sequencia, *, cnpj, certificado):
    return evento(tipo=CARTA_CORRECAO, chave=nota.chave, cnpj=cnpj, ambiente=nota.ambiente, sequencia=sequencia,
                  certificado=certificado, detalhes=[('xCorrecao', _texto(texto, 1000)), ('xCondUso', CONDICAO_DE_USO_CCE)])


def pedido_de_inutilizacao(*, ambiente, cnpj, serie, inicio, fim, justificativa, certificado, uf='RS', ano=None):
    ano = ano if ano is not None else timezone.localdate().year % 100
    raiz = etree.Element(f'{{{NS}}}inutNFe', nsmap={None: NS})
    raiz.set('versao', VERSAO)
    inf = _sub(raiz, 'infInut')
    inf.set('Id', f'ID{UF_CODIGO[uf]}{ano:02d}{digitos(cnpj):0>14}{MODELO}{serie:03d}{inicio:09d}{fim:09d}')
    for tag, valor in (('tpAmb', ambiente), ('xServ', 'INUTILIZAR'), ('cUF', UF_CODIGO[uf]), ('ano', f'{ano:02d}'),
                       ('CNPJ', digitos(cnpj)), ('mod', MODELO), ('serie', serie), ('nNFIni', inicio), ('nNFFin', fim),
                       ('xJust', _texto(justificativa, 255))):
        _sub(inf, tag, valor)
    return etree.fromstring(para_texto(assinar(raiz, certificado, inf)).encode())


def validar_evento(raiz):
    """Valida o evento dentro de um envEvento (é o que a SEFAZ recebe)."""
    tipo = raiz.findtext(f'.//{{{NS}}}tpEvento')
    pasta = ESQUEMAS / ('cancelamento' if tipo == CANCELAMENTO else 'cce')
    nome = 'envEventoCancNFe_v1.00.xsd' if tipo == CANCELAMENTO else 'envCCe_v1.00.xsd'
    lote = etree.Element(f'{{{NS}}}envEvento', nsmap={None: NS})
    lote.set('versao', '1.00')
    _sub(lote, 'idLote', '1')
    lote.append(etree.fromstring(para_texto(raiz).encode()))
    return validar(lote, pasta / nome)
