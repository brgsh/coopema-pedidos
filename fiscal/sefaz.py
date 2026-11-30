"""
Conversa com a SEFAZ-RS: status do serviço, autorização, consulta, cancelamento, carta de correção e inutilização.

Envelopes SOAP 1.1 montados aqui, no formato do Manual de Orientação do Contribuinte (endereços e SOAPAction conferidos
com a nfelib/akretion). Não usamos o cliente SOAP da nfelib porque ele depende da xsdata < 26, que não funciona no
Python 3.14 do servidor. A conexão exige o certificado ICP-Brasil do servidor (confere a cadeia e o nome), apresenta o
A1 da cooperativa e nunca reenvia sozinha: sem resposta, a nota é consultada pela chave antes de qualquer reenvio.

Todo XML assinado vai exatamente como foi assinado, e as respostas são lidas do XML bruto da SEFAZ.
"""

import secrets
from dataclasses import dataclass
import ssl
import tempfile
from datetime import datetime
from pathlib import Path

import requests
from cryptography.hazmat.primitives import serialization
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from lxml import etree
from requests.adapters import HTTPAdapter

from . import lancamento, nfe
from .models import PRODUCAO, CartaCorrecao, Configuracao, Inutilizacao, Nota
from .diagnostico_conexao import falha as falha_transporte

NS = nfe.NS
RAIZ_ICP = Path(__file__).resolve().parent / 'certificados' / 'icp-brasil-raiz-v10.pem'
LOGO = Path(__file__).resolve().parent.parent / 'pedidos' / 'static' / 'pedidos' / 'logo-completa.jpg'
TEMPO_LIMITE = 40  # segundos
AUTORIZADA = ('100', '150')
DENEGADA = ('110', '205', '301', '302', '303')
CANCELADA = ('101', '151', '155')
EVENTO_REGISTRADO = ('135', '136', '155')
SEM_RESPOSTA = ('Sem resposta da SEFAZ ({erro}). A nota pode ter sido recebida: use "Consultar na SEFAZ" antes de '
                'transmitir de novo.')

# Serviço → (caminho, namespace do WSDL, método). Endereços da SEFAZ-RS (autorizadora própria do RS).
SERVICOS = {
    'status': ('NfeStatusServico/NfeStatusServico4.asmx', 'NFeStatusServico4', 'nfeStatusServicoNF'),
    'autorizacao': ('NfeAutorizacao/NFeAutorizacao4.asmx', 'NFeAutorizacao4', 'nfeAutorizacaoLote'),
    'consulta': ('NfeConsulta/NfeConsulta4.asmx', 'NFeConsultaProtocolo4', 'nfeConsultaNF'),
    'inutilizacao': ('nfeinutilizacao/nfeinutilizacao4.asmx', 'NFeInutilizacao4', 'nfeInutilizacaoNF'),
    'evento': ('recepcaoevento/recepcaoevento4.asmx', 'NFeRecepcaoEvento4', 'nfeRecepcaoEvento'),
}
SERVIDORES = {PRODUCAO: 'https://nfe.sefazrs.rs.gov.br/ws/', 2: 'https://nfe-homologacao.sefazrs.rs.gov.br/ws/'}

# Contingência do RS: SVC-AN (Sefaz Virtual de Contingência do Ambiente Nacional). Endereços conferidos em 29/11/2026
# na "Relação de Serviços Web" do Portal Nacional da NF-e (produção e homologação). O servidor usa certificado
# SERPRO sob a raiz GlobalSign Root R46 (SHA-256 4FA3126D…D93C40C9), não ICP-Brasil: a raiz fica fixa só para ele.
RS, SVC_AN = 'rs', 'svc-an'
RAIZ_SVC_AN = Path(__file__).resolve().parent / 'certificados' / 'globalsign-root-r46.pem'
SERVICOS_SVC_AN = {
    'status': ('NFeStatusServico4/NFeStatusServico4.asmx', 'NFeStatusServico4', 'nfeStatusServicoNF'),
    'autorizacao': ('NFeAutorizacao4/NFeAutorizacao4.asmx', 'NFeAutorizacao4', 'nfeAutorizacaoLote'),
    'consulta': ('NFeConsultaProtocolo4/NFeConsultaProtocolo4.asmx', 'NFeConsultaProtocolo4', 'nfeConsultaNF'),
}  # eventos (cancelamento, CC-e) e inutilização seguem pela SEFAZ-RS
SERVIDORES_SVC_AN = {PRODUCAO: 'https://www.sefazvirtual.fazenda.gov.br/', 2: 'https://hom.sefazvirtual.fazenda.gov.br/'}
AUTORIZADORES = {RS: (SERVIDORES, SERVICOS, RAIZ_ICP), SVC_AN: (SERVIDORES_SVC_AN, SERVICOS_SVC_AN, RAIZ_SVC_AN)}


def origens_oficiais(ambiente, servico):
    """Endereços oficiais aceitos para a resposta de um serviço: o da SEFAZ-RS e o da contingência SVC-AN."""
    return {servidores[ambiente] + servicos[servico][0] for servidores, servicos, _ in AUTORIZADORES.values()
            if servico in servicos and ambiente in servidores}


def em_contingencia():
    return bool(Configuracao.atual().contingencia_inicio)


def autorizador_da_nota(nota):
    """Nota emitida em contingência (tpEmis 6) fala com a SVC-AN enquanto a contingência durar; o resto, com o RS."""
    return SVC_AN if getattr(nota, 'tipo_emissao', 1) == 6 and em_contingencia() else RS


def exigir_modo_certo(nota):
    """Nota ainda não transmitida tem de estar assinada no modo atual (normal ou contingência)."""
    if nota.transmitida_em is not None:
        return
    if em_contingencia() and nota.tipo_emissao != 6:
        raise ValidationError('A emissão está em contingência (SVC-AN): use "Assinar de novo em contingência" '
                              'antes de transmitir.')
    if not em_contingencia() and nota.tipo_emissao == 6:
        raise ValidationError('A contingência foi encerrada: use "Assinar de novo" para emitir pela SEFAZ-RS.')
WSDL = 'http://www.portalfiscal.inf.br/nfe/wsdl/'
SOAP = 'http://schemas.xmlsoap.org/soap/envelope/'


# ─── Conexão ─────────────────────────────────────────────────────────────────

def contexto_tls(certificado, raiz=RAIZ_ICP):
    """TLS que exige o certificado ICP-Brasil do servidor e apresenta o A1 da cooperativa."""
    contexto = ssl.create_default_context(cafile=str(raiz))
    senha = secrets.token_bytes(32)
    with tempfile.TemporaryDirectory() as pasta:  # só o usuário do sistema lê; apagada logo depois
        cert = Path(pasta) / 'cert.pem'
        chave = Path(pasta) / 'chave.pem'
        cert.write_bytes(b''.join(c.public_bytes(serialization.Encoding.PEM)
                                  for c in [certificado.cert, *certificado.cadeia]))
        chave.write_bytes(certificado.chave.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(senha)))
        contexto.load_cert_chain(cert, chave, password=senha)
    return contexto


class _Adaptador(HTTPAdapter):
    def __init__(self, contexto):
        self.contexto = contexto
        super().__init__(max_retries=0)

    def init_poolmanager(self, *args, **kwargs):
        kwargs['ssl_context'] = self.contexto
        return super().init_poolmanager(*args, **kwargs)


class Conexao:
    """Uma conexão com a SEFAZ-RS no ambiente da nota (produção ou homologação)."""

    def __init__(self, ambiente, certificado=None, *, raiz=None, tempo=TEMPO_LIMITE, autorizador=RS):
        if autorizador not in AUTORIZADORES:
            raise ValueError('autorizador desconhecido')
        self.ambiente, self.tempo, self.autorizador = int(ambiente), tempo, autorizador
        self.servidores, self.servicos, raiz_oficial = AUTORIZADORES[autorizador]
        raiz = raiz or raiz_oficial
        self.raiz = raiz_oficial
        self.sessao = requests.Session()
        self.sessao.trust_env = False
        self.sessao.mount('https://', _Adaptador(contexto_tls(certificado or nfe.carregar_certificado(), raiz)))
        # A mesma raiz e só ela: o requests acrescenta o "verify" ao contexto TLS.
        self.sessao.verify = str(raiz)

    def envelope(self, servico, conteudo):
        _, wsdl, _ = self.servicos[servico]
        return (f'<?xml version="1.0" encoding="utf-8"?><soap:Envelope xmlns:soap="{SOAP}"><soap:Body>'
                f'<nfeDadosMsg xmlns="{WSDL}{wsdl}">{conteudo}</nfeDadosMsg></soap:Body></soap:Envelope>')

    def chamar(self, servico, conteudo):
        """Envia e devolve a raiz do XML de resposta. Falha de rede ou resposta estranha vira ConnectionError."""
        if servico not in self.servicos:
            raise ValidationError(f'Serviço "{servico}" não existe na contingência SVC-AN.')
        caminho, wsdl, metodo = self.servicos[servico]
        cabecalhos = {'Content-Type': 'text/xml; charset=utf-8', 'SOAPAction': f'"{WSDL}{wsdl}/{metodo}"'}
        self.ultimo_recebimento = None
        contexto = self.sessao.get_adapter('https://').contexto
        if (self.sessao.verify != str(self.raiz) or self.sessao.trust_env
                or contexto.verify_mode != ssl.CERT_REQUIRED or not contexto.check_hostname):
            raise ConnectionError('Política TLS oficial alterada; recepção recusada.')
        try:
            resposta = self.sessao.post(self.servidores[self.ambiente] + caminho, timeout=self.tempo, headers=cabecalhos,
                                        data=self.envelope(servico, conteudo).encode('utf-8'), allow_redirects=False,
                                        verify=self.sessao.verify)
        except (requests.RequestException, ssl.SSLError, OSError) as erro:
            raise falha_transporte(erro,servico=servico,ambiente=self.ambiente,
                        endpoint=self.servidores[self.ambiente]+caminho) from None
        if resposta.status_code == 403:
            raise ValidationError('A SEFAZ recusou o certificado digital (acesso negado). Confira se é o A1 da '
                                  'cooperativa e se está dentro da validade.')
        if len(resposta.content) > 5 * 1024 * 1024:
            raise ConnectionError('HTTP ou tamanho da resposta oficial inválido')
        try:
            raiz = etree.fromstring(resposta.content, etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True))
            if raiz.getroottree().docinfo.doctype:
                raise ConnectionError('DTD na resposta oficial')
        except etree.XMLSyntaxError:
            raise ConnectionError(f'resposta inesperada (HTTP {resposta.status_code})')
        if raiz.find(f'.//{{{SOAP}}}Fault') is not None:
            falha = raiz.find(f'.//{{{SOAP}}}Fault')
            raise ConnectionError('erro SOAP: ' + ' '.join(falha.itertext()).strip()[:200])
        if resposta.status_code != 200:
            raise ConnectionError('HTTP da resposta oficial inválido')
        # Só o transporte validado cria este contexto. Nunca aceitar origem/TLS
        # enviados por formulário, importador de XML ou atributo de uma NF.
        self.ultimo_recebimento = RecebimentoOficial(servico, self.ambiente,
            self.servidores[self.ambiente] + caminho, timezone.now(), bytes(resposta.content))
        return raiz

    # Mensagens (Manual de Orientação do Contribuinte, NF-e 4.00)

    def status_servico(self):
        return self.chamar('status', f'<consStatServ xmlns="{NS}" versao="4.00"><tpAmb>{self.ambiente}</tpAmb>'
                                     f'<cUF>43</cUF><xServ>STATUS</xServ></consStatServ>')

    def autorizar(self, nfe_assinada, lote):
        # Na SVC-AN, modo assíncrono (sem depender de resposta síncrona): volta 103 e a nota é consultada pela chave.
        sinc = 0 if getattr(self, "autorizador", RS) == SVC_AN else 1
        return self.chamar('autorizacao', f'<enviNFe xmlns="{NS}" versao="4.00"><idLote>{lote}</idLote>'
                                          f'<indSinc>{sinc}</indSinc>{nfe_assinada}</enviNFe>')

    def consultar(self, chave):
        return self.chamar('consulta', f'<consSitNFe xmlns="{NS}" versao="4.00"><tpAmb>{self.ambiente}</tpAmb>'
                                       f'<xServ>CONSULTAR</xServ><chNFe>{chave}</chNFe></consSitNFe>')

    def evento(self, evento_assinado, lote):
        return self.chamar('evento', f'<envEvento xmlns="{NS}" versao="1.00"><idLote>{lote}</idLote>'
                                     f'{evento_assinado}</envEvento>')

    def inutilizar(self, pedido_assinado):
        return self.chamar('inutilizacao', pedido_assinado)


def conectar(ambiente, certificado=None, autorizador=RS):
    return Conexao(ambiente, certificado, autorizador=autorizador)


@dataclass(frozen=True)
class RecebimentoOficial:
    servico: str
    ambiente: int
    origem: str
    instante: datetime
    bruto: bytes


def _lote():
    return timezone.now().strftime('%Y%m%d%H%M%S%f')[:15]


def _achar(raiz, nome):
    return next(raiz.iter(f'{{{NS}}}{nome}'), None)


def _texto(el, caminho):
    return el.findtext('/'.join(f'{{{NS}}}{p}' for p in caminho.split('/'))) if el is not None else None


def _data(texto):
    try:
        return datetime.fromisoformat(texto)
    except (TypeError, ValueError):
        return timezone.now()


def _xml(el):
    return etree.tostring(el, encoding='unicode')


def _gravar(objeto, motivo):
    objeto._change_reason = motivo[:100]
    objeto.save()
    if isinstance(objeto, Nota) and objeto.status == Nota.CANCELADA:
        from .consultas import _pendencias, hash_documento
        _pendencias(objeto, 'Cancelamento registrado: preservar recibo e encaminhar ao responsável fiscal.', hash_documento(objeto))
    return objeto


# ─── Status do serviço ───────────────────────────────────────────────────────

def status_servico(ambiente=None, conexao=None, autorizador=RS):
    """(código, mensagem) do serviço de autorização (SEFAZ-RS ou SVC-AN). Sem efeito fiscal: testa a ligação."""
    ambiente = ambiente or Configuracao.atual().ambiente
    conexao = conexao or conectar(ambiente, autorizador=autorizador)
    nome = 'SEFAZ-RS' if autorizador == RS else 'contingência SVC-AN'
    try:
        ret = _achar(conexao.status_servico(), 'retConsStatServ')
    except ConnectionError as erro:
        raise ValidationError(f'Não foi possível falar com a {nome}: {erro}')
    return _texto(ret, 'cStat'), _texto(ret, 'xMotivo')


# ─── Autorização e consulta ──────────────────────────────────────────────────

def _processo(nota, protocolo):
    """nfeProc: a NF-e assinada exatamente como foi enviada mais o protocolo como veio da SEFAZ."""
    return f'<nfeProc xmlns="{NS}" versao="{nfe.VERSAO}">{nota.xml}{_xml(protocolo)}</nfeProc>'


def _aplicar_protocolo(nota, protocolo, conexao=None):
    inf = protocolo.find(f'{{{NS}}}infProt')
    codigo, mensagem = _texto(inf, 'cStat'), _texto(inf, 'xMotivo')
    if _texto(inf,'tpAmb') and _texto(inf,'tpAmb')!=str(nota.ambiente):
        raise ValidationError('O protocolo pertence a outro ambiente fiscal; nada foi autorizado localmente.')
    if _texto(inf, 'chNFe') and _texto(inf, 'chNFe') != nota.chave:
        raise ValidationError('A SEFAZ devolveu protocolo de outra chave de acesso.')
    nota.motivo = f'{codigo} — {mensagem}'
    if codigo in AUTORIZADA+DENEGADA and (not _texto(inf,'tpAmb') or not _texto(inf,'chNFe') or not _texto(inf,'nProt')):
        raise ValidationError('Protocolo incompleto: faltam ambiente, chave ou número do protocolo. Consulte e reconcilie antes de continuar.')
    if codigo in AUTORIZADA:
        nota.status, nota.protocolo = Nota.AUTORIZADA, _texto(inf, 'nProt')
        nota.autorizada_em, nota.xml_autorizado = _data(_texto(inf, 'dhRecbto')), _processo(nota, protocolo)
        _gravar(nota, f'SEFAZ: {nota.motivo}')
        if type(conexao) is Conexao and getattr(conexao, 'ultimo_recebimento', None):
            from .consultas import programar
            programar(nota)
        problema = lancamento.lancar(nota)
        if problema:
            nota.motivo = f'{nota.motivo}. Não lançada no financeiro: {problema}'[:500]
        # Aviso à escola só depois que a autorização estiver gravada (se a transação cair, nada sai).
        from . import envio
        transaction.on_commit(lambda pk=nota.pk: envio.avisar_escola(pk))
    elif codigo in DENEGADA:
        nota.status, nota.protocolo, nota.xml_autorizado = Nota.DENEGADA, _texto(inf, 'nProt') or '', _processo(nota, protocolo)
    elif codigo == '204':  # duplicidade: já foi autorizada antes (a resposta anterior se perdeu)
        return consultar(nota, conexao)
    else:
        nota.status = Nota.REJEITADA
    return _gravar(nota, f'SEFAZ: {nota.motivo}')


def transmitir(nota, usuario=None, conexao=None):
    """Envia a nota assinada para autorização (modo síncrono)."""
    if nota.status != Nota.PRONTA:
        raise ValidationError('Só se transmite nota assinada e ainda não autorizada.')
    exigir_modo_certo(nota)
    conexao = conexao or conectar(nota.ambiente, autorizador=autorizador_da_nota(nota))
    if nota.transmitida_em is not None:
        consultar(nota,conexao)
        if nota.status!=Nota.PRONTA:return nota
        if not nota.motivo.startswith('217 —'):
            raise ValidationError('Resposta ainda pendente. Consulte e reconcilie antes de retransmitir.')
    nota.transmitida_em = timezone.now()
    _gravar(nota, 'transmitida à SEFAZ')
    try:
        raiz = conexao.autorizar(nota.xml, _lote())
    except ConnectionError as erro:
        nota.motivo = SEM_RESPOSTA.format(erro=erro)[:500]
        _gravar(nota, 'sem resposta da SEFAZ')
        raise ValidationError(nota.motivo)
    ret = _achar(raiz, 'retEnviNFe')
    from .consultas import registrar_recepcao
    registrar_recepcao(nota, conexao, 'autorizacao')
    codigo, mensagem = _texto(ret, 'cStat'), _texto(ret, 'xMotivo')
    if _texto(ret,'tpAmb') and _texto(ret,'tpAmb')!=str(nota.ambiente):raise ValidationError('O retorno da transmissão pertence a outro ambiente fiscal.')
    if codigo == '103':
        nota.recibo = _texto(ret, 'infRec/nRec') or ''
        nota.motivo = f'{codigo} — {mensagem}: em processamento, consulte em instantes.'
        return _gravar(nota, 'lote em processamento')
    protocolo = _achar(ret, 'protNFe') if codigo == '104' else None
    if protocolo is None:
        nota.status, nota.motivo = Nota.REJEITADA, f'{codigo} — {mensagem}'
        return _gravar(nota, f'lote rejeitado: {nota.motivo}')
    return _aplicar_protocolo(nota, protocolo, conexao)


def consultar(nota, conexao=None):
    """Situação da nota na SEFAZ pela chave de acesso. Recupera autorização perdida e cancelamento feito por fora."""
    if len(nota.chave) != 44:
        raise ValidationError('A nota ainda não tem chave de acesso.')
    conexao = conexao or conectar(nota.ambiente, autorizador=autorizador_da_nota(nota))
    try:
        ret = _achar(conexao.consultar(nota.chave), 'retConsSitNFe')
    except ConnectionError as erro:
        raise ValidationError(f'Não foi possível consultar a SEFAZ: {erro}')
    codigo, mensagem = _texto(ret, 'cStat'), _texto(ret, 'xMotivo')
    if _texto(ret,'tpAmb') and _texto(ret,'tpAmb')!=str(nota.ambiente):raise ValidationError('A consulta pertence a outro ambiente fiscal.')
    if _texto(ret,'chNFe') and _texto(ret,'chNFe')!=nota.chave:raise ValidationError('A consulta pertence a outra chave fiscal.')
    protocolo = _achar(ret, 'protNFe')
    from .consultas import registrar_recepcao
    registrar_recepcao(nota, conexao, 'consulta')
    if codigo in AUTORIZADA + DENEGADA + CANCELADA and protocolo is not None and nota.status in (Nota.PRONTA, Nota.REJEITADA):
        _aplicar_protocolo(nota, protocolo, conexao)
    if codigo in CANCELADA and nota.status != Nota.CANCELADA:
        nota.status = Nota.CANCELADA
        lancamento.cancelar(nota, nota.criado_por)
    if codigo == '217' and nota.status == Nota.PRONTA:
        mensagem += ': pode transmitir'
    nota.motivo = f'{codigo} — {mensagem}'
    return _gravar(nota, f'consulta: {nota.motivo}')


# ─── Eventos ─────────────────────────────────────────────────────────────────

def _registrar_evento(evento, ambiente, conexao):
    erros = nfe.validar_evento(evento)
    if erros:
        raise ValidationError(['O evento não passou na validação do esquema oficial:'] + erros[:5])
    conexao = conexao or conectar(ambiente)
    try:
        raiz = conexao.evento(nfe.para_texto(evento), _lote())
    except ConnectionError as erro:
        raise ValidationError(f'Sem resposta da SEFAZ ({erro}). Consulte a nota antes de tentar de novo.')
    lote = _achar(raiz, 'retEnvEvento')
    if _texto(lote, 'cStat') != '128':
        raise ValidationError(f'SEFAZ recusou o lote: {_texto(lote, "cStat")} — {_texto(lote, "xMotivo")}')
    retorno = _achar(lote, 'retEvento')
    inf = retorno.find(f'{{{NS}}}infEvento')
    codigo = _texto(inf, 'cStat')
    enviado=evento.find(f'{{{NS}}}infEvento')
    for campo in ('tpAmb','chNFe','tpEvento','nSeqEvento'):
        if _texto(inf,campo)!=_texto(enviado,campo):
            raise ValidationError('O retorno do evento diverge do documento selecionado: '+campo)
    if codigo not in EVENTO_REGISTRADO:
        raise ValidationError(f'SEFAZ não registrou o evento: {codigo} — {_texto(inf, "xMotivo")}')
    if not _texto(inf,'nProt'):raise ValidationError('Retorno do evento sem protocolo; concilie antes de repetir.')
    processo = f'<procEventoNFe xmlns="{NS}" versao="1.00">{nfe.para_texto(evento)}{_xml(retorno)}</procEventoNFe>'
    return _texto(inf, 'nProt'), _data(_texto(inf, 'dhRegEvento')), processo


def cancelar(nota, justificativa, usuario=None, *, cnpj=None, certificado=None, conexao=None):
    """Cancelamento: só nota autorizada, dentro de 24 horas, com justificativa de 15 a 255 caracteres."""
    from assembleias.models import Cooperativa
    justificativa = ' '.join((justificativa or '').split())
    if not nota.cancelavel():
        raise ValidationError('Só se cancela nota autorizada há menos de 24 horas. Depois disso, fale com a contadora.')
    if not 15 <= len(justificativa) <= 255:
        raise ValidationError('A justificativa do cancelamento tem de 15 a 255 caracteres.')
    certificado = certificado or nfe.carregar_certificado()
    evento = nfe.evento_cancelamento(nota, justificativa, cnpj=cnpj or Cooperativa.atual().cnpj, certificado=certificado)
    protocolo, quando, processo = _registrar_evento(evento, nota.ambiente, conexao)
    nota.status, nota.cancelamento_justificativa = Nota.CANCELADA, justificativa
    nota.cancelamento_protocolo, nota.cancelada_em, nota.xml_cancelamento = protocolo, quando, processo
    nota.motivo = f'Cancelada: protocolo {protocolo}'
    _gravar(nota, f'cancelada: {justificativa}')
    lancamento.cancelar(nota, usuario)
    return nota


def carta_correcao(nota, texto, usuario, *, cnpj=None, certificado=None, conexao=None):
    from assembleias.models import Cooperativa
    texto = ' '.join((texto or '').split())
    if nota.status != Nota.AUTORIZADA:
        raise ValidationError('Carta de correção só para nota autorizada (e não cancelada).')
    if not 15 <= len(texto) <= 1000:
        raise ValidationError('A correção tem de 15 a 1000 caracteres.')
    sequencia = (nota.cartas.aggregate(m=Max('sequencia'))['m'] or 0) + 1
    if sequencia > 20:
        raise ValidationError('A nota já tem 20 cartas de correção, o máximo.')
    certificado = certificado or nfe.carregar_certificado()
    evento = nfe.evento_carta_correcao(nota, texto, sequencia, cnpj=cnpj or Cooperativa.atual().cnpj,
                                       certificado=certificado)
    protocolo, quando, processo = _registrar_evento(evento, nota.ambiente, conexao)
    return CartaCorrecao.objects.create(nota=nota, sequencia=sequencia, texto=texto, protocolo=protocolo,
                                        registrada_em=quando, xml=processo, criado_por=usuario)


# ─── Inutilização ────────────────────────────────────────────────────────────

def inutilizar(*, serie, inicio, fim, justificativa, usuario, cnpj=None, certificado=None, conexao=None):
    """Inutiliza números que não serão usados. Não aceita número de nota autorizada, cancelada ou que pode ter ido."""
    from assembleias.models import Cooperativa
    cfg = Configuracao.atual()
    justificativa = ' '.join((justificativa or '').split())
    if not (1 <= inicio <= fim) or fim - inicio > 9999:
        raise ValidationError('Faixa inválida (do número deve ser até o número; no máximo 10 mil por vez).')
    if not 15 <= len(justificativa) <= 255:
        raise ValidationError('A justificativa tem de 15 a 255 caracteres.')
    if Inutilizacao.objects.filter(ambiente=cfg.ambiente,serie=serie,inicio__lte=fim,fim__gte=inicio).exists():
        raise ValidationError('Já existe pedido de inutilização que cobre esta faixa. Confira o registro e recupere o protocolo antes de tentar novamente.')
    na_faixa = Nota.objects.filter(ambiente=cfg.ambiente, serie=serie, numero__range=(inicio, fim))
    impedidas = [n for n in na_faixa if n.status not in (Nota.REJEITADA, Nota.PRONTA)
                 or (n.status == Nota.PRONTA and n.transmitida_em is not None)]
    if impedidas:
        raise ValidationError('Na faixa há nota que não pode ser inutilizada: ' + ', '.join(
            f'{n.numero} ({n.get_status_display().lower()})' for n in impedidas[:5])
            + '. Nota transmitida sem resposta: consulte antes.')
    certificado = certificado or nfe.carregar_certificado()
    pedido = nfe.pedido_de_inutilizacao(ambiente=cfg.ambiente, cnpj=cnpj or Cooperativa.atual().cnpj, serie=serie,
                                        inicio=inicio, fim=fim, justificativa=justificativa, certificado=certificado)
    erros = nfe.validar(pedido, nfe.ESQUEMAS / 'inutNFe_v4.00.xsd')
    if erros:
        raise ValidationError(['O pedido não passou na validação do esquema oficial:'] + erros[:5])
    registro = Inutilizacao.objects.create(ambiente=cfg.ambiente, serie=serie, inicio=inicio, fim=fim,
                                           justificativa=justificativa, criado_por=usuario)
    conexao = conexao or conectar(cfg.ambiente, certificado)
    try:
        raiz = conexao.inutilizar(nfe.para_texto(pedido))
    except ConnectionError as erro:
        registro.motivo = f'Sem resposta da SEFAZ ({erro}).'[:500]
        _gravar(registro, 'sem resposta')
        raise ValidationError(registro.motivo)
    ret = _achar(raiz, 'retInutNFe')
    inf = ret.find(f'{{{NS}}}infInut')
    codigo, mensagem = _texto(inf, 'cStat'), _texto(inf, 'xMotivo')
    registro.motivo = f'{codigo} — {mensagem}'
    if codigo != '102':
        _gravar(registro, 'recusada')
        raise ValidationError(f'SEFAZ não homologou a inutilização: {registro.motivo}')
    for campo,esperado in [('tpAmb',cfg.ambiente),('serie',serie),('nNFIni',inicio),('nNFFin',fim)]:
        try:confere=int(_texto(inf,campo))==esperado
        except (TypeError,ValueError):confere=False
        if not confere:raise ValidationError('O retorno da inutilização diverge da faixa ou ambiente selecionado: '+campo)
    if _texto(inf,'CNPJ')!=nfe.digitos(cnpj or Cooperativa.atual().cnpj) or not _texto(inf,'nProt'):
        raise ValidationError('O retorno da inutilização tem emitente divergente ou protocolo ausente.')
    registro.protocolo, registro.homologada_em = _texto(inf, 'nProt'), _data(_texto(inf, 'dhRecbto'))
    registro.xml = f'<procInutNFe xmlns="{NS}" versao="{nfe.VERSAO}">{nfe.para_texto(pedido)}{_xml(ret)}</procInutNFe>'
    with transaction.atomic():
        _gravar(registro, 'homologada')
        for n in na_faixa:
            n.status, n.motivo = Nota.INUTILIZADA, f'Número inutilizado: protocolo {registro.protocolo}'
            _gravar(n, 'número inutilizado')
        cfg = Configuracao.objects.select_for_update().get(pk=1)
        if cfg.serie == serie and cfg.proximo_numero <= fim:
            cfg.proximo_numero = fim + 1
            cfg.save()
    return registro


# ─── DANFE ───────────────────────────────────────────────────────────────────

def danfe(nota):
    """PDF do DANFE (BrazilFiscalReport). Só de nota autorizada ou cancelada (esta com a marca de cancelada)."""
    if nota.status not in (Nota.AUTORIZADA, Nota.CANCELADA) or not nota.xml_autorizado:
        raise ValidationError('O DANFE sai só de nota autorizada.')
    from brazilfiscalreport.danfe import Danfe, DanfeConfig
    config = DanfeConfig(watermark_cancelled=nota.status == Nota.CANCELADA, logo=str(LOGO) if LOGO.exists() else None)
    return bytes(Danfe(xml=nota.xml_autorizado, config=config).output())


# ─── Contingência SVC-AN ─────────────────────────────────────────────────────

@transaction.atomic
def entrar_em_contingencia(justificativa, usuario):
    """
    Liga a emissão pela SVC-AN (SEFAZ-RS fora do ar). As notas assinadas a partir daqui saem com tpEmis 6, dhCont e
    xJust. Nota já enviada ao RS sem resposta NÃO pode ir para a contingência com o mesmo número.
    """
    justificativa = ' '.join((justificativa or '').split())
    if not 15 <= len(justificativa) <= 256:
        raise ValidationError('Explique o motivo da contingência (15 a 256 caracteres), ex.: "SEFAZ-RS fora do ar '
                              'desde 09h, sem resposta à autorização".')
    cfg = Configuracao.objects.select_for_update().get_or_create(pk=1)[0]
    if cfg.contingencia_inicio:
        raise ValidationError('A contingência já está ligada.')
    cfg.contingencia_inicio, cfg.contingencia_justificativa = timezone.now(), justificativa
    cfg._change_reason, cfg._history_user = f'contingência SVC-AN: {justificativa}'[:100], usuario
    cfg.save()
    return cfg


@transaction.atomic
def sair_da_contingencia(usuario):
    """Volta à SEFAZ-RS. Notas da SVC-AN já autorizadas valem (a SVC repassa ao RS); as não transmitidas reassinam."""
    cfg = Configuracao.objects.select_for_update().get_or_create(pk=1)[0]
    if not cfg.contingencia_inicio:
        raise ValidationError('A contingência não está ligada.')
    pendentes = Nota.objects.filter(tipo_emissao=6, status=Nota.PRONTA).exclude(transmitida_em=None)
    if pendentes.exists():
        raise ValidationError('Há nota enviada à SVC-AN ainda sem resposta: consulte antes de sair da contingência ('
                              + ', '.join(str(n.numero) for n in pendentes[:5]) + ').')
    cfg.contingencia_inicio, cfg.contingencia_justificativa = None, ''
    cfg._change_reason, cfg._history_user = 'fim da contingência SVC-AN', usuario
    cfg.save()
    return cfg


@transaction.atomic
def reabrir_para_assinar(nota, usuario=None):
    """
    Nota assinada que NUNCA foi transmitida volta para edição (mesmo número), para ser assinada no outro modo
    (normal ↔ contingência). A chave muda com o tipo de emissão; como nada foi à SEFAZ, isso é permitido.
    """
    nota = Nota.objects.select_for_update().get(pk=nota.pk)
    if nota.status != Nota.PRONTA or nota.transmitida_em is not None:
        raise ValidationError('Só volta para edição a nota assinada que nunca foi transmitida.')
    nota.status, nota.xml, nota.motivo = Nota.RASCUNHO, '', 'voltou para edição para assinar de novo'
    nota._change_reason = 'reaberta para assinar de novo'
    if usuario is not None:
        nota._history_user = usuario
    nota.save()
    return nota
