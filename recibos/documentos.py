"""Gate somente de leitura: XML, cadastro e captura oficial fresca previamente obtida.

Não consulta rede dentro da emissão. O resumo vindo do canal oficial estabelece
o vínculo de infNFe; certificado embutido isolado não estabelece confiança.
"""
import base64
import binascii
import hashlib
import re
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from django.conf import settings
from django.utils import timezone
from lxml import etree

from fiscal import nfe

VERSAO = 'recibos-documental-consulta-v3'
MAX_XML = 5 * 1024 * 1024
NS = {'n': nfe.NS, 'ds': nfe.DS}


class DocumentoPendente(ValueError):
    pass


def _exigir(condicao, mensagem):
    if not condicao:
        raise DocumentoPendente(mensagem)


def _um(raiz, caminho):
    itens = raiz.findall(caminho, NS)
    _exigir(len(itens) == 1, 'estrutura documental ausente ou ambígua')
    return itens[0]


def _texto(raiz, caminho):
    return (_um(raiz, caminho).text or '').strip()


def _base64(texto):
    return base64.b64decode(re.sub(r'\s+', '', texto), validate=True)


def _data(texto):
    valor = datetime.fromisoformat(texto.replace('Z', '+00:00'))
    _exigir(timezone.is_aware(valor), 'data documental sem fuso horário')
    return valor


def _cnpj(valor):
    texto = str(valor or '').strip()
    digitos = nfe.digitos(texto)
    _exigir(len(digitos) == 14 and digitos.isascii()
            and all(c.isdigit() or c in './-' or c.isspace() for c in texto),
            'CNPJ obrigatório ausente ou inválido')
    return digitos


def _ler(texto):
    bruto = texto.encode('utf-8')
    _exigir(0 < len(bruto) <= MAX_XML, 'XML autorizado ausente ou acima do limite')
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True,
                             huge_tree=False, remove_comments=False)
    raiz = etree.fromstring(bruto, parser)
    _exigir(not raiz.getroottree().docinfo.doctype, 'XML com DTD não permitido')
    ids = raiz.xpath('//@Id | //@ID | //@id')
    _exigir(len(ids) == len(set(ids)), 'identificadores XML duplicados')
    return raiz, hashlib.sha256(bruto).hexdigest()


def _assinatura(pai, alvo, instante, confiaveis, *, cnpj=None):
    sig = _um(pai, 'ds:Signature')
    info = _um(sig, 'ds:SignedInfo')
    _exigir(_um(info, 'ds:CanonicalizationMethod').get('Algorithm') == nfe.C14N
            and _um(info, 'ds:SignatureMethod').get('Algorithm') == nfe.DS + 'rsa-sha1',
            'perfil de assinatura não suportado')
    ref = _um(info, 'ds:Reference')
    _exigir(alvo.get('Id') and ref.get('URI') == '#' + alvo.get('Id'),
            'assinatura não referencia o documento selecionado')
    transforms = _um(ref, 'ds:Transforms')
    _exigir([e.get('Algorithm') for e in transforms] == [nfe.DS + 'enveloped-signature', nfe.C14N]
            and all(len(e) == 0 for e in transforms), 'transformação de assinatura não suportada')
    _exigir(_um(ref, 'ds:DigestMethod').get('Algorithm') == nfe.DS + 'sha1',
            'perfil de resumo não suportado')
    digest = hashlib.sha1(nfe._c14n(alvo)).digest()
    _exigir(_base64(_texto(ref, 'ds:DigestValue')) == digest, 'integridade da referência XML divergente')
    cert = x509.load_der_x509_certificate(_base64(_texto(sig, 'ds:KeyInfo/ds:X509Data/ds:X509Certificate')))
    fingerprint = cert.fingerprint(hashes.SHA256()).hex()
    # A lista deve vir de aprovação independente; nunca do próprio documento.
    _exigir(isinstance(confiaveis, (list, tuple, set)) and fingerprint in confiaveis,
            'procedência pendente: certificado público não aprovado independentemente')
    _exigir(cert.not_valid_before_utc <= instante <= cert.not_valid_after_utc,
            'certificado fora da validade na data documental')
    chave = cert.public_key()
    _exigir(isinstance(chave, rsa.RSAPublicKey) and chave.key_size >= 2048, 'chave de assinatura não suportada')
    try:
        uso = cert.extensions.get_extension_for_class(x509.KeyUsage).value
        _exigir(uso.digital_signature, 'certificado sem uso de assinatura digital')
    except x509.ExtensionNotFound:
        pass
    try:
        basico = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
        _exigir(not basico.ca, 'certificado de AC não é certificado final de assinatura')
    except x509.ExtensionNotFound:
        pass
    if cnpj:
        titular = nfe.Certificado(None, cert, []).cnpj
        # MOC: um estabelecimento da mesma empresa pode assinar. A confiança
        # continua explicitamente aprovada por fingerprint PARA o emitente completo.
        _exigir(titular and re.fullmatch(r'[0-9]{14}', titular) and titular[:8] == cnpj[:8],
                'CNPJ-base do titular da assinatura diverge do emitente')
    chave.verify(_base64(_texto(sig, 'ds:SignatureValue')), nfe._c14n(info), padding.PKCS1v15(), hashes.SHA1())
    return fingerprint, base64.b64encode(digest).decode()


def conferir(nota, rede, *, cadeia=False):
    """Falha de qualquer nível impede nova emissão; sem escrita ou acesso externo."""
    resultado = {'versao': VERSAO, 'estrutura': False, 'correspondencia': False,
                 'assinaturas': False, 'confianca_local': False, 'aprovada': False,
                 'situacao_externa': 'não consultada', 'problemas': [], 'evidencia': None}
    try:
        _exigir(nota.xml_autorizado, 'XML autorizado com protocolo ausente')
        raiz, xml_hash = _ler(nota.xml_autorizado)
        _exigir(raiz.tag == '{%s}nfeProc' % nfe.NS, 'é necessário o processo autorizado nfeProc')
        _exigir(not nfe.validar(raiz, esquema=nfe.ESQUEMAS / 'procNFe_v4.00.xsd'),
                'XML autorizado incompatível com o esquema local NF-e 4.00')
        documento = _um(raiz, 'n:NFe')
        inf = _um(documento, 'n:infNFe')
        protocolo = _um(raiz, 'n:protNFe')
        prot = _um(protocolo, 'n:infProt')
        resultado['estrutura'] = True
        ide = _um(inf, 'n:ide')
        chave = nota.chave or ''
        _exigir(not type(nota).objects.filter(chave=chave).exclude(pk=nota.pk).exists(),
                'chave ambígua em mais de um cadastro; responsável fiscal deve resolver a duplicidade sem alterar o XML')
        _exigir(re.fullmatch(r'[0-9]{44}', chave) and chave[-1] == nfe.digito_verificador(chave[:-1]),
                'chave da NF ausente ou inválida')
        _exigir(inf.get('Id') == 'NFe' + chave and _texto(prot, 'n:chNFe') == chave,
                'chave do XML/protocolo diverge da NF selecionada')
        _exigir(nota.ambiente == 1 and _texto(ide, 'n:tpAmb') == '1' and _texto(prot, 'n:tpAmb') == '1',
                'ambiente do cadastro/XML/protocolo não é produção')
        _exigir(nota.status == nota.AUTORIZADA and _texto(prot, 'n:cStat') in ('100', '150'),
                'autorização não comprovada pelo cadastro e protocolo')
        _exigir((nota.tipo == 1 or cadeia) and _texto(ide, 'n:tpNF') == str(nota.tipo) and _texto(ide, 'n:mod') == '55',
                'tipo/modelo do documento incompatível com a entrega')
        _exigir(nota.serie is not None and 0 <= nota.serie <= 999 and int(_texto(ide, 'n:serie')) == nota.serie
                and int(_texto(ide, 'n:nNF')) == nota.numero, 'série/número do XML divergem da NF selecionada')
        _exigir(nota.protocolo and _texto(prot, 'n:nProt') == nota.protocolo,
                'número do protocolo ausente ou divergente')
        _exigir(not nota.xml_cancelamento, 'evento de cancelamento registrado: fiscal deve conferir a situação')
        emissao = _data(_texto(ide, 'n:dhEmi'))
        autorizacao = _data(_texto(prot, 'n:dhRecbto'))
        _exigir(nota.emissao and abs((emissao - nota.emissao).total_seconds()) < 1,
                'data de emissão diverge do cadastro')
        _exigir(emissao <= autorizacao <= timezone.now() + timedelta(minutes=5), 'cronologia documental incompatível')
        _exigir(nota.autorizada_em and abs((autorizacao - nota.autorizada_em).total_seconds()) < 1,
                'data da autorização ausente ou divergente')
        from assembleias.models import Cooperativa
        cooperativa = Cooperativa.objects.first()  # não usar atual(): get_or_create escreveria no gate
        emitente = _cnpj(cooperativa.cnpj if cooperativa else '')
        _exigir(_texto(inf, 'n:emit/n:CNPJ') == emitente, 'emitente do XML diverge da cooperativa')
        destinatario = _cnpj(nota.participante.documento)
        _exigir(rede.comprador_id and _cnpj(rede.comprador.documento) == destinatario
                and _texto(inf, 'n:dest/n:CNPJ') == destinatario,
                'destinatário do XML diverge da NF/comprador da rede')
        montada = (_texto(ide, 'n:cUF') + emissao.strftime('%y%m') + emitente + '55'
                   + str(nota.serie).zfill(3) + str(nota.numero).zfill(9)
                   + _texto(ide, 'n:tpEmis') + _texto(ide, 'n:cNF'))
        _exigir(montada + nfe.digito_verificador(montada) == chave
                and _texto(ide, 'n:cDV') == chave[-1], 'identificadores da chave e XML incompatíveis')
        _exigir(Decimal(_texto(inf, 'n:total/n:ICMSTot/n:vNF')) == nota.valor_total,
                'valor documental diverge do cadastro da NF')
        itens = list(nota.itens.order_by('pk'))
        detalhes = inf.findall('n:det', NS)
        _exigir(len(itens) == len(detalhes), 'itens do cadastro divergem do XML')
        for ordem, (item, det) in enumerate(zip(itens, detalhes), 1):
            prod = _um(det, 'n:prod')
            _exigir(det.get('nItem') == str(ordem)
                    and Decimal(_texto(prod, 'n:qCom')) == item.quantidade
                    and Decimal(_texto(prod, 'n:vUnCom')) == item.valor_unitario
                    and _texto(prod, 'n:uCom').upper() == (item.unidade_fiscal() or 'UN').upper()
                    and _texto(prod, 'n:cProd') == str(item.codigo or item.produto_id),
                    'item/quantidade/unidade/valor do cadastro diverge do XML')
        if nota.xml:
            original, _ = _ler(nota.xml)
            _exigir(original.tag == '{%s}NFe' % nfe.NS
                    and nfe._c14n(original) == nfe._c14n(etree.fromstring(etree.tostring(documento),
                        etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True))),
                    'XML da NF diverge do XML incluído no processo autorizado')
        resultado['correspondencia'] = True
        from fiscal.consultas import prova_atual
        from django.core.exceptions import ValidationError
        try:
            consulta = prova_atual(nota)
        except ValidationError as erro:
            raise DocumentoPendente('; '.join(erro.messages))
        # digVal vincula infNFe, não o KeyInfo/Signature inteiro. Preservar a
        # aprovação independente do certificado do emitente impede aceitar a
        # troca da assinatura por certificado arbitrário para o mesmo infNFe.
        confianca = getattr(settings,'RECIBOS_CERTIFICADOS_CONFIAVEIS',{})
        emitentes = confianca.get('emitentes',{}) if isinstance(confianca,dict) else {}
        _exigir(isinstance(emitentes,dict),'lista de certificados do emitente inválida')
        assinante, digest = _assinatura(documento, inf, emissao, emitentes.get(emitente,[]), cnpj=emitente)
        _exigir(_texto(prot, 'n:digVal') == digest, 'protocolo não corresponde ao resumo da NF assinada')
        _exigir(consulta['digest'] == digest, 'resumo oficial não corresponde à NF assinada')
        autoridade = None
        resultado.update(assinaturas=True, assinatura_nf=True,
                         procedencia_protocolo='consulta oficial vinculada por chave/protocolo/digVal',
                         confianca_local=True, aprovada=True)
        resultado['evidencia'] = {'versao': VERSAO, 'xml_sha256': xml_hash, 'chave': chave,
                                 'nota_id':nota.pk,
                                 'protocolo': nota.protocolo, 'emitente_cert_sha256': assinante,
                                 'protocolo_cert_sha256': autoridade, 'situacao_externa': consulta['codigo'],
                                 'consulta': consulta}
        resultado['situacao_externa'] = consulta['codigo']
    except DocumentoPendente as erro:
        resultado['problemas'].append(f'{erro}. Responsável fiscal: fornecer/cotejar documento e procedência; '
                                     'não editar NF autorizada para contornar a pendência.')
    except (etree.Error, ValueError, TypeError, OverflowError, InvalidOperation, InvalidSignature,
            binascii.Error, IndexError):
        # Não revelar conteúdo do XML, certificado ou dados pessoais em mensagens.
        resultado['problemas'].append('XML, assinatura ou campos documentais inválidos. Responsável fiscal: '
                                     'fornecer o processo autorizado original e evidência de procedência.')
    return resultado
