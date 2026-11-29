"""Consulta de situação sem transmissão, lançamento financeiro ou alteração da NF.

O selo atesta a passagem pelo serviço local confiável; não é assinatura da SEFAZ.
A captura atual é substituível. Cópias completas em snapshots/históricos não são.
"""
import base64
from datetime import timedelta
import hashlib
import hmac
import json
import secrets
import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction, connection
from django.db.models import Q
from django.utils import timezone
from lxml import etree

from . import sefaz, nfe
from .models import Nota, CapturaConsulta, ProgramacaoConsulta, RecepcaoOficial, PendenciaFiscal

FRESCOR = timedelta(minutes=15)
ETAPAS = {'inicial': 0, 'dia7': 7, 'dia30': 30}


def serial(dados):
    return json.dumps(dados, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()


def hash_documento(nota):
    campos = ('chave', 'ambiente', 'serie', 'numero', 'xml', 'xml_autorizado', 'protocolo',
              'xml_cancelamento', 'status', 'emissao', 'autorizada_em', 'valor_total',
              'programa_entrega_id', 'empenho_id', 'empenho_numero', 'participante_id')
    dados = {k: str(getattr(nota, k)) for k in campos}
    dados['participante'] = [nota.participante.documento, nota.participante.comprador_id]
    dados['itens'] = list(nota.itens.order_by('pk').values('id', 'produto_id', 'quantidade', 'unidade', 'valor_unitario'))
    return hashlib.sha256(json.dumps(dados, sort_keys=True, default=str).encode()).hexdigest()


def selar(conteudo):
    return hmac.new(settings.SECRET_KEY.encode(), b'coopema-procedencia-v1\0' + serial(conteudo), hashlib.sha256).hexdigest()


def exigir(ok, mensagem):
    if not ok:
        raise ValidationError(mensagem)


def contexto_oficial(conexao, servico, nota):
    exigir(type(conexao) is sefaz.Conexao, 'Recepção sem transporte oficial reconhecido.')
    r = getattr(conexao, 'ultimo_recebimento', None)
    exigir(type(r) is sefaz.RecebimentoOficial and r.servico == servico and r.ambiente == nota.ambiente,
           'Ausência de contexto de recepção oficial.')
    exigir(r.origem == conexao.servidores[nota.ambiente] + conexao.servicos[servico][0]
           and r.origem in sefaz.origens_oficiais(nota.ambiente, servico), 'Origem oficial divergente.')
    exigir(-5 <= (timezone.now() - r.instante).total_seconds() <= 120, 'Contexto de recepção expirado.')
    return {'servico': servico, 'ambiente': r.ambiente, 'origem': r.origem,
            'recebida_em': r.instante.isoformat(), 'resposta_base64': base64.b64encode(r.bruto).decode(),
            'resposta_sha256': hashlib.sha256(r.bruto).hexdigest(),
            'tls': 'ICP-Brasil/hostname/mTLS' if conexao.autorizador == sefaz.RS else 'GlobalSign R46 (SVC-AN)/hostname/mTLS',
            'chave': nota.chave, 'documento_hash': hash_documento(nota), 'versao': 1}


def registrar_recepcao(nota, conexao, servico):
    # Integrações antigas/fakes não geram uma atestação de origem por acidente.
    if type(conexao) is not sefaz.Conexao or not getattr(conexao, 'ultimo_recebimento', None):
        return
    dados = contexto_oficial(conexao, servico, nota)
    RecepcaoOficial.objects.create(nota=nota, recebida_em=timezone.now(), conteudo=dados, selo=selar(dados))


def programar(nota):
    exigir(nota.emissao is not None, 'NF sem emissão: fiscal deve resolver o cadastro documental.')
    return ProgramacaoConsulta.objects.get_or_create(nota=nota, defaults={'proxima': timezone.now()})[0]


def _resposta(dados, nota):
    bruto = base64.b64decode(dados['resposta_base64'], validate=True)
    exigir(hashlib.sha256(bruto).hexdigest() == dados['resposta_sha256'], 'Resposta alterada.')
    raiz = etree.fromstring(bruto, etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True))
    exigir(not raiz.getroottree().docinfo.doctype, 'DTD recusado.')
    rets = list(raiz.iter('{%s}retConsSitNFe' % nfe.NS))
    exigir(len(rets) == 1, 'Resposta de consulta ausente ou ambígua.')
    ret = rets[0]
    def texto(p):
        els = ret.findall('/'.join('{%s}%s' % (nfe.NS, x) for x in p.split('/')))
        exigir(len(els) == 1, 'Campo ausente ou ambíguo na resposta oficial: ' + p)
        return els[0].text or ''
    exigir(ret.get('versao') == '4.00', 'Versão da consulta oficial não suportada.')
    exigir(texto('tpAmb') == str(nota.ambiente) and texto('chNFe') == nota.chave
           and texto('cUF') == nota.chave[:2], 'Chave/ambiente/UF da resposta divergente.')
    exigir(texto('verAplic') and texto('xMotivo'), 'Identificação do retorno oficial ausente.')
    processada = timezone.datetime.fromisoformat(texto('dhRecbto').replace('Z','+00:00'))
    recebida = timezone.datetime.fromisoformat(dados['recebida_em'])
    exigir(timezone.is_aware(processada) and abs((recebida-processada).total_seconds()) <= 300,
           'Instante de processamento da resposta oficial divergente.')
    codigo = texto('cStat')
    exigir(codigo in ('100', '150', '101', '151', '155', '110', '205', '301', '302', '303', '217'),
           'Resposta técnica não comprova situação fiscal; tentar posteriormente.')
    resultado = {'codigo': codigo, 'protocolo': '', 'digest': ''}
    if codigo in sefaz.AUTORIZADA:
        exigir(texto('protNFe/infProt/chNFe') == nota.chave and texto('protNFe/infProt/tpAmb') == str(nota.ambiente),
               'Identidade do protocolo oficial divergente.')
        exigir(texto('protNFe/infProt/cStat') in sefaz.AUTORIZADA, 'Situação do protocolo divergente.')
        resultado.update(protocolo=texto('protNFe/infProt/nProt'), digest=texto('protNFe/infProt/digVal'))
        exigir(resultado['protocolo'] == nota.protocolo, 'Protocolo oficial diverge da autorização preservada.')
        dh = timezone.datetime.fromisoformat(texto('protNFe/infProt/dhRecbto').replace('Z','+00:00'))
        exigir(timezone.is_aware(dh) and nota.autorizada_em is not None
               and abs((dh-nota.autorizada_em).total_seconds()) < 1, 'Data oficial da autorização divergente.')
        proc = etree.fromstring(nota.xml_autorizado.encode(), etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True))
        digests = proc.findall('.//{%s}NFe/{%s}Signature/{%s}SignedInfo/{%s}Reference/{%s}DigestValue' %
                               (nfe.NS, nfe.DS, nfe.DS, nfe.DS, nfe.DS))
        exigir(len(digests) == 1 and digests[0].text == resultado['digest'], 'Resumo oficial diverge do XML autorizado.')
    return resultado


def prova_atual(nota, agora=None):
    agora = agora or timezone.now()
    captura = CapturaConsulta.objects.filter(nota=nota).first()
    exigir(captura is not None, 'Consulta oficial pendente: equipe fiscal deve consultar a NF.')
    d = captura.conteudo
    exigir(isinstance(d,dict) and {'resposta_base64','resposta_sha256','documento_hash','servico',
        'chave','ambiente','origem','recebida_em'} <= d.keys(), 'Captura incompleta: consultar novamente com a equipe fiscal.')
    exigir(hmac.compare_digest(captura.selo, selar(d)), 'Evidência de consulta alterada ou chave de custódia divergente.')
    exigir(d.get('documento_hash') == captura.documento_hash == hash_documento(nota),
           'Documento/cadastro mudou após consulta: conferir e consultar novamente.')
    exigir(d.get('servico') == 'consulta' and d.get('chave') == nota.chave and d.get('ambiente') == nota.ambiente
           and d.get('origem') in sefaz.origens_oficiais(nota.ambiente, 'consulta'), 'Origem da evidência inválida.')
    instante = timezone.datetime.fromisoformat(d['recebida_em'])
    exigir(instante == captura.recebida_em and timedelta(seconds=-5) <= agora - instante <= FRESCOR,
           'Consulta com mais de 15 minutos: fiscal deve atualizar a situação antes de nova emissão.')
    r = _resposta(d, nota)
    exigir(r['codigo'] == captura.codigo and r['codigo'] in sefaz.AUTORIZADA,
           'Situação oficial incompatível com emissão: encaminhar ao fiscal, preservando recibos anteriores.')
    return {**d, 'selo': captura.selo, 'captura_id': captura.pk, **r}


def _pendencias(nota, motivo, identidade):
    from recibos.models import Recibo
    for recibo in Recibo.objects.all().iterator():
        provas = recibo.dados.get('comprovacao_documental', [])
        chaves = {p.get('chave') for p in provas}
        from recibos.models import RegularizacaoFiscal
        ligado = RegularizacaoFiscal.objects.filter(recibo=recibo).filter(
            Q(original=nota) | Q(alocacoes__devolucao__nota=nota) | Q(alocacoes__nova__nota=nota)).exists()
        legado = not provas and str(nota.numero) in re.split(r'[;,\s]+', recibo.dados.get('notas', ''))
        if nota.chave in chaves or ligado or legado:
            PendenciaFiscal.objects.get_or_create(nota=nota, recibo=recibo, identidade=identidade,
                defaults={'motivo': motivo})


def consultar(nota_id, *, conexao=None, agora=None, token=None):
    exigir(not connection.in_atomic_block, 'Consulta externa deve ocorrer fora de transação de escrita.')
    exigir(conexao is not None or getattr(settings,'COOPEMA_CONSULTAS_OFICIAIS',False),
           'Consultas reais desabilitadas: aprovar plano de acesso e consumo antes da ativação.')
    manual=token is None
    if manual:
        nota=Nota.objects.get(pk=nota_id);programar(nota)
        with transaction.atomic():
            p=ProgramacaoConsulta.objects.select_for_update().get(nota=nota)
            exigir(p.ocupada_ate is None or p.ocupada_ate<=timezone.now(), 'Consulta já em curso: aguarde a conclusão ou a liberação em até dois minutos.')
            token=secrets.token_hex(16);p.token=token;p.ocupada_ate=timezone.now()+timedelta(minutes=2)
            p.save(update_fields=['token','ocupada_ate'])
    try:
        return _consultar(nota_id,conexao=conexao,agora=agora,token=token)
    except (ValidationError,ConnectionError,ValueError,etree.Error,OSError):
        if manual:_registrar_falha(nota_id,token,timezone.now())
        raise


def _registrar_falha(ident,token,agora):
    with transaction.atomic():
        p=ProgramacaoConsulta.objects.select_for_update().get(nota_id=ident)
        if p.token==token:
            p.tentativas+=1
            p.proxima=agora+timedelta(minutes=min(1440,5*2**min(p.tentativas-1,9)))
            p.token,p.ocupada_ate='',None
            p.alerta=('Falha persistente: intervenção fiscal; captura anterior preservada.'
                if p.tentativas>=5 or agora>=p.nota.emissao+timedelta(days=30) else 'Consulta pendente; retry limitado.')
            p.save()


def _consultar(nota_id, *, conexao=None, agora=None, token=None):
    exigir(not connection.in_atomic_block, 'Consulta externa deve ocorrer fora de transação de escrita.')
    nota = Nota.objects.get(pk=nota_id)
    exigir(nota.ambiente in sefaz.SERVIDORES and re.fullmatch(r'[0-9]{44}',nota.chave or '')
           and nota.chave[-1] == nfe.digito_verificador(nota.chave[:-1]), 'Chave/ambiente inválidos: responsável fiscal deve fornecer o documento original.')
    exigir(nota.chave.startswith('43'), 'Autoridade de outra UF ainda não homologada neste fluxo SEFAZ-RS.')
    programar(nota)
    if conexao is None:
        exigir(getattr(settings, 'COOPEMA_CONSULTAS_OFICIAIS', False),
               'Consultas reais desabilitadas: aprovar plano de acesso e consumo antes da ativação.')
        conexao = sefaz.conectar(nota.ambiente)
    antes = hash_documento(nota)
    conexao.consultar(nota.chave)
    dados = contexto_oficial(conexao, 'consulta', nota)
    resultado = _resposta(dados, nota)
    recebida = timezone.datetime.fromisoformat(dados['recebida_em'])
    agora = agora or recebida
    with transaction.atomic():
        atual = Nota.objects.select_for_update().get(pk=nota_id)
        exigir(hash_documento(atual) == antes, 'NF mudou durante a consulta: nenhuma evidência aplicada.')
        p = ProgramacaoConsulta.objects.select_for_update().get(nota=atual)
        exigir(not token or p.token == token, 'Worker perdeu a posse da programação.')
        velha = CapturaConsulta.objects.filter(nota=atual).first()
        exigir(not velha or velha.recebida_em <= recebida, 'Resposta mais antiga que a captura atual.')
        CapturaConsulta.objects.update_or_create(nota=atual, defaults={
            'documento_hash': antes, 'recebida_em': recebida, 'codigo': resultado['codigo'],
            'conteudo': dados, 'selo': selar(dados)})
        for etapa, dias in ETAPAS.items():
            vencimento = atual.emissao + timedelta(days=dias)
            if vencimento <= recebida and etapa not in p.etapas:
                p.etapas[etapa] = {'capturada_em': recebida.isoformat(), 'vencimento': vencimento.isoformat(),
                                   'atraso_segundos': max(0, (recebida - vencimento).total_seconds()),
                                   'resposta_sha256': dados['resposta_sha256']}
        p.encerrada = 'dia30' in p.etapas
        futuras = [atual.emissao + timedelta(days=d) for e, d in ETAPAS.items() if e not in p.etapas]
        p.proxima = min(futuras) if futuras else agora
        p.tentativas, p.alerta, p.token, p.ocupada_ate = 0, '', '', None
        p.save()
        if resultado['codigo'] not in sefaz.AUTORIZADA:
            _pendencias(atual, 'Situação oficial ' + resultado['codigo'] + ': revisão fiscal necessária.', dados['resposta_sha256'])
        elif velha and velha.documento_hash != antes:
            _pendencias(atual, 'Documento/cadastro diverge da consulta anterior: revisão fiscal dos recibos necessária.', antes)
    return resultado


def processar_lote(limite=5, agora=None):
    """Somente inscrições explícitas. Sem cron/timer instalado e no máximo 20 por execução."""
    exigir(1 <= limite <= 20, 'Limite de lote deve ficar entre 1 e 20.')
    agora = agora or timezone.now()
    feitos = []
    from django.db.models import Q
    for _ in range(limite):
        with transaction.atomic():
            p = ProgramacaoConsulta.objects.select_for_update().filter(encerrada=False, proxima__lte=agora).filter(
                Q(ocupada_ate__isnull=True) | Q(ocupada_ate__lte=agora)).order_by('proxima', 'pk').first()
            if not p:
                break
            p.token, p.ocupada_ate = secrets.token_hex(16), agora + timedelta(minutes=2)
            p.save(update_fields=['token', 'ocupada_ate'])
            ident, token = p.nota_id, p.token
        try:
            consultar(ident, token=token, agora=agora)
            feitos.append((ident, 'ok'))
        except (ValidationError, ConnectionError, ValueError, etree.Error, OSError):
            _registrar_falha(ident,token,agora)
            feitos.append((ident, 'pendente'))
    return feitos
