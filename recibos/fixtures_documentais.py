"""Documentos e chaves exclusivamente fictícios, carregados SOMENTE pelos testes."""
from datetime import datetime, timedelta, timezone as tz
from functools import lru_cache

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from django.test import override_settings
from lxml import etree

from fiscal import nfe

EMITENTE_FICTICIO = '00000000000191'


@lru_cache(maxsize=2)
def certificado_ficticio(titular):
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'TESTE SEM VALOR FISCAL:' + titular)])
    agora = datetime.now(tz.utc)
    cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(agora - timedelta(days=400))
            .not_valid_after(agora + timedelta(days=400))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=True, key_encipherment=False,
                           data_encipherment=False, key_agreement=False, key_cert_sign=False, crl_sign=False,
                           encipher_only=False, decipher_only=False), critical=True))
    if titular.isascii() and titular.isdigit() and len(titular) == 14:
        cert = cert.add_extension(x509.SubjectAlternativeName([
            x509.OtherName(x509.ObjectIdentifier('2.16.76.1.3.3'), b'\x0c\x0e' + titular.encode())]), critical=False)
    cert = cert.sign(chave, hashes.SHA256())
    return nfe.Certificado(chave, cert, [])


def confianca_ficticia():
    return {'emitentes': {EMITENTE_FICTICIO: [certificado_ficticio(EMITENTE_FICTICIO).cert.fingerprint(hashes.SHA256()).hex()]},
            'protocolos': {'43': [certificado_ficticio('AUTORIDADE FICTICIA').cert.fingerprint(hashes.SHA256()).hex()]}}


def anexar_documento_ficticio(caso, nota):
    from assembleias.models import Cooperativa
    from fiscal.models import Configuracao, ItemNota, ProdutoFiscal
    if not getattr(caso, '_confianca_ficticia_ativa', False):
        contexto = override_settings(RECIBOS_CERTIFICADOS_CONFIAVEIS=confianca_ficticia())
        contexto.enable()
        caso.addCleanup(contexto.disable)
        caso._confianca_ficticia_ativa = True
    cooperativa, _ = Cooperativa.objects.get_or_create(pk=1)
    cooperativa.cnpj = EMITENTE_FICTICIO
    cooperativa.save()
    cfg = Configuracao.atual()
    cfg.ie, cfg.telefone = '0000000000', '5100000000'
    cfg.save()
    nota.regra.conferida = True
    nota.regra.save()
    ProdutoFiscal.objects.get_or_create(produto=caso.alface, defaults={'ncm': '07051900', 'unidade': 'UN'})
    if not nota.itens.exists():
        ItemNota.objects.create(nota=nota, produto=caso.alface, quantidade=1, valor_unitario=nota.valor_total)
    nota.codigo_numerico = '12345678'
    nota.chave = nfe.chave_de_acesso(uf='RS', emissao=nota.emissao, cnpj=EMITENTE_FICTICIO,
                                    serie=nota.serie, numero=nota.numero, codigo_numerico=nota.codigo_numerico)
    nota.protocolo = '143260000000001'
    nota.autorizada_em = nota.emissao
    processo = etree.Element('{%s}nfeProc' % nfe.NS, nsmap={None: nfe.NS}, versao='4.00')
    documento = nfe.montar(nota, cnpj=EMITENTE_FICTICIO, razao_social='EMITENTE FICTICIO', configuracao=cfg)
    processo.append(documento)
    nfe.assinar(documento, certificado_ficticio(EMITENTE_FICTICIO))
    protocolo = etree.SubElement(processo, '{%s}protNFe' % nfe.NS, versao='4.00')
    inf = etree.SubElement(protocolo, '{%s}infProt' % nfe.NS, Id='ID' + nota.protocolo)
    digest = documento.findtext('.//{%s}DigestValue' % nfe.DS)
    for tag, valor in (('tpAmb', '1'), ('verAplic', 'TESTE'), ('chNFe', nota.chave),
                       ('dhRecbto', nota.emissao.isoformat(timespec='seconds')), ('nProt', nota.protocolo),
                       ('digVal', digest), ('cStat', '100'), ('xMotivo', 'AUTORIZACAO FICTICIA')):
        etree.SubElement(inf, '{%s}%s' % (nfe.NS, tag)).text = valor
    nfe.assinar(protocolo, certificado_ficticio('AUTORIDADE FICTICIA'), elemento=inf)
    nota.xml = etree.tostring(documento, encoding='unicode')
    nota.xml_autorizado = etree.tostring(processo, encoding='unicode')
    nota.save()
    simular_captura(nota)
    return nota


def simular_captura(nota, codigo='100', instante=None):
    """Somente fixtures: não representa acesso oficial. Sem conexão externa."""
    import base64, hashlib
    from fiscal import consultas, sefaz
    from fiscal.models import CapturaConsulta
    from django.utils import timezone
    instante = instante or timezone.now()
    proc = etree.fromstring(nota.xml_autorizado.encode())
    prot = proc.find('{%s}protNFe' % nfe.NS)
    ret = etree.Element('{%s}retConsSitNFe' % nfe.NS, nsmap={None:nfe.NS}, versao='4.00')
    for tag, valor in [('tpAmb',str(nota.ambiente)),('verAplic','SIMULADO'),('cStat',codigo),('xMotivo','FICTICIO'),('cUF','43'),('dhRecbto',instante.isoformat()),('chNFe',nota.chave)]:
        etree.SubElement(ret,'{%s}%s'%(nfe.NS,tag)).text=valor
    if codigo in ('100','150'):ret.append(prot)
    bruto=etree.tostring(ret)
    d={'servico':'consulta','ambiente':nota.ambiente,'origem':sefaz.SERVIDORES[nota.ambiente]+sefaz.SERVICOS['consulta'][0],
       'recebida_em':instante.isoformat(),'resposta_base64':base64.b64encode(bruto).decode(),
       'resposta_sha256':hashlib.sha256(bruto).hexdigest(),'tls':'ICP-Brasil/hostname/mTLS','chave':nota.chave,
       'documento_hash':consultas.hash_documento(nota),'versao':1}
    return CapturaConsulta.objects.update_or_create(nota=nota,defaults={'documento_hash':d['documento_hash'],
       'recebida_em':instante,'codigo':codigo,'conteudo':d,'selo':consultas.selar(d)})[0]
