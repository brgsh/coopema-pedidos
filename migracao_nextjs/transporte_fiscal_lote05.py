"""Offline fiscal simulator. Never creates an official reception/capture context."""
from pathlib import Path
import json,hashlib
from lxml import etree
from django.utils import timezone
from fiscal import sefaz,nfe
from fiscal.models import Nota
from fiscal.test_sefaz import envelope,ret_envio,ret_evento,protocolo
NS=nfe.NS

def instalar(runtime):
    from django.conf import settings
    assert str(settings.DATABASES['default']['NAME']).startswith(str(runtime/'temp'))
    assert not settings.COOPEMA_CONSULTAS_OFICIAIS
    settings.FISCAL_CERTIFICADO=str(runtime/'certificado-FICTICIO.pfx');settings.FISCAL_CERTIFICADO_SENHA='Ficticio-lote05!'
    settings.COOPEMA_TRANSPORTE_SIMULADO=True
    sefaz.conectar=lambda ambiente,certificado=None:Simulada(runtime,ambiente)

class Simulada(sefaz.Conexao):
    def __init__(self,runtime,ambiente=2):self.runtime=Path(runtime);self.ambiente=int(ambiente);self.ultimo_recebimento=None
    def chamar(self,servico,conteudo):
        p=self.runtime/'estado-fiscal-simulado.json';state=json.loads(p.read_text()) if p.exists() else {};root=etree.fromstring(conteudo.encode(),etree.XMLParser(resolve_entities=False,no_network=True));key=root.findtext(f'.//{{{NS}}}chNFe')
        inf=root.find(f'.//{{{NS}}}infNFe')
        if inf is not None:key=inf.get('Id','')[3:]
        n=Nota.objects.filter(chave=key).first() if key else None;mode=(n.informacoes if n else '')
        with (self.runtime/'transporte-fiscal-simulado.jsonl').open('a') as f:f.write(json.dumps({'servico':servico,'nota':n.pk if n else None,'ambiente':self.ambiente,'transporte':'ficticio sem socket','oficial':False,'instante':timezone.now().isoformat()})+'\n')
        if servico=='status':return envelope(f'<retConsStatServ xmlns="{NS}"><tpAmb>{self.ambiente}</tpAmb><cStat>107</cStat><xMotivo>SIMULADO: serviço disponível</xMotivo></retConsStatServ>')
        def salvar():p.write_text(json.dumps(state))
        if servico=='autorizacao':
            if 'F05_REJEICAO' in mode:return ret_envio(key,codigo='539',motivo='SIMULADO: rejeição de ensaio')
            if 'F05_PERDA' in mode and key not in state:state[key]='autorizada';salvar();raise ConnectionError('SIMULADO: resposta perdida após autorização')
            if 'F05_PROCESSAMENTO' in mode and key not in state:state[key]='processando';salvar();return ret_envio(lote='103')
            if key in state and state[key]=='autorizada':return ret_envio(key,codigo='204',motivo='SIMULADO: duplicidade; consultar')
            if 'F05_OUTRA_CHAVE' in mode:return ret_envio('4'*44)
            result=ret_envio(key)
            if 'F05_OUTRO_AMBIENTE' in mode:
                for e in result.iter(f'{{{NS}}}tpAmb'):e.text='1'
                return result
            state[key]='autorizada';salvar();return result
        if servico=='consulta':
            phase=state.get(key)
            if phase=='processando':state[key]='autorizada';salvar();code='105';prot='';msg='SIMULADO: processamento ainda pendente'
            elif phase in ('autorizada','cancelada'):code='101' if phase=='cancelada' else '100';prot=protocolo(key);msg='SIMULADO: autorização recuperada'
            else:code='217';prot='';msg='SIMULADO: nota não consta'
            return envelope(f'<retConsSitNFe xmlns="{NS}" versao="4.00"><tpAmb>{self.ambiente}</tpAmb><cStat>{code}</cStat><xMotivo>{msg}</xMotivo><chNFe>{key}</chNFe>{prot}</retConsSitNFe>')
        if servico=='evento':
            info=root.find(f'.//{{{NS}}}infEvento');tipo=info.findtext(f'{{{NS}}}tpEvento');seq=int(info.findtext(f'{{{NS}}}nSeqEvento'))
            if tipo=='110111':state[key]='cancelada';salvar()
            return ret_evento(key,tipo=tipo,sequencia=seq)
        if servico=='inutilizacao':
            def t(k):return root.findtext(f'.//{{{NS}}}'+k)
            now=timezone.localtime().isoformat(timespec='seconds')
            return envelope(f'<retInutNFe xmlns="{NS}" versao="4.00"><infInut><tpAmb>{self.ambiente}</tpAmb><verAplic>SIMULADO</verAplic><cStat>102</cStat><xMotivo>SIMULADO: inutilização homologada</xMotivo><cUF>43</cUF><ano>{t("ano")}</ano><CNPJ>{t("CNPJ")}</CNPJ><mod>55</mod><serie>{t("serie")}</serie><nNFIni>{t("nNFIni")}</nNFIni><nNFFin>{t("nNFFin")}</nNFFin><dhRecbto>{now}</dhRecbto><nProt>143260000000077</nProt></infInut></retInutNFe>')
        raise AssertionError('Serviço não simulado: '+servico)
