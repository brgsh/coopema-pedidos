import errno
import json
import socket
import ssl
import unittest

import requests
from urllib3 import exceptions as ue
from .diagnostico_conexao import analisar,falha


def erro_encadeado(codigo=errno.ENETUNREACH):
    raiz=OSError(codigo,'TEXTO NAO CONFIAVEL senha=SEGREDO_FICTICIO XML=SEGREDO_FICTICIO')
    novo=ue.NewConnectionError(None,'XML=SEGREDO_FICTICIO');novo.__cause__=raiz
    maximo=ue.MaxRetryError(None,'/chave/SEGREDO_FICTICIO',reason=novo)
    return requests.ConnectionError(maximo)


class DiagnosticoConexaoTests(unittest.TestCase):
    def test_cadeia_completa_retem_errno_sem_repr(self):
        d=analisar(erro_encadeado())
        self.assertEqual(d['categoria'],'rota');self.assertEqual(d['errno'],[101])
        self.assertEqual(d['cadeia_classes'],['ConnectionError','MaxRetryError','NewConnectionError','OSError'])

    def test_categorias_independentes(self):
        casos=[(socket.gaierror(socket.EAI_AGAIN,'SEGREDO_FICTICIO'),'dns'),
            (erro_encadeado(errno.ECONNREFUSED),'tcp_recusado'),
            (erro_encadeado(errno.ETIMEDOUT),'timeout_conexao'),
            (requests.exceptions.ConnectTimeout('SEGREDO_FICTICIO'),'timeout_conexao'),
            (requests.exceptions.ReadTimeout('SEGREDO_FICTICIO'),'timeout_leitura'),
            (requests.exceptions.ProxyError('SEGREDO_FICTICIO'),'proxy'),
            (ssl.SSLError('SEGREDO_FICTICIO'),'tls'),
            (ue.NewConnectionError(None,'SEGREDO_FICTICIO'),'abertura_tcp'),
            (requests.RequestException('SEGREDO_FICTICIO'),'transporte')]
        for erro,categoria in casos:
            with self.subTest(categoria=categoria):self.assertEqual(analisar(erro)['categoria'],categoria)

    def test_log_e_mensagem_nao_expoem_segredos_ou_chave(self):
        with self.assertLogs('fiscal.diagnostico_conexao',level='WARNING') as log:
            e=falha(erro_encadeado(),servico='consulta',ambiente=1,
                endpoint='https://user:SEGREDO_FICTICIO@nfe.sefazrs.rs.gov.br/SEGREDO_FICTICIO?chave=SEGREDO_FICTICIO')
        bruto=''.join(log.output)+str(e)
        self.assertNotIn('SEGREDO_FICTICIO',bruto);self.assertNotIn('Traceback',bruto)
        self.assertIn('sem rota de rede',str(e));self.assertIn('Referência técnica:',str(e))
        d=json.loads(log.records[0].getMessage().split(' ',1)[1])
        self.assertEqual(d['errno'],[101]);self.assertEqual(d['host'],'nfe.sefazrs.rs.gov.br')
        self.assertIn(d['id'],str(e));self.assertIn('utc',d)

    def test_valores_fora_do_vocabulario_nao_vazam(self):
        with self.assertLogs('fiscal.diagnostico_conexao',level='WARNING') as log:
            falha(OSError(12345678901234567890,'SEGREDO_FICTICIO'),servico='SEGREDO_FICTICIO',ambiente='SEGREDO_FICTICIO',endpoint='https://SEGREDO_FICTICIO')
        self.assertNotIn('SEGREDO_FICTICIO',''.join(log.output));self.assertNotIn('12345678901234567890',''.join(log.output))

    def test_ciclo_excecoes_e_limitado(self):
        a=OSError(errno.ENETUNREACH,'x');b=ue.NewConnectionError(None,'x');a.__cause__=b;b.__cause__=a
        d=analisar(a);self.assertEqual(d['errno'],[101]);self.assertEqual(d['categoria'],'rota')

    def test_erro_dns_aninhado_prevalece_sobre_tcp(self):
        e=ue.NameResolutionError('SEGREDO_FICTICIO',None,socket.gaierror(socket.EAI_NONAME,'SEGREDO_FICTICIO'))
        self.assertEqual(analisar(requests.ConnectionError(ue.MaxRetryError(None,'x',reason=e)))['categoria'],'dns')
