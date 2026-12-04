import io
import json
import shutil
import tempfile
import zipfile
from datetime import date, datetime, timedelta, timezone as tz
from decimal import Decimal as D
from unittest import mock

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from fiscal.models import PRODUCAO, SAIDA, Nota, Participante, RegraFiscal
from fornecimentos.models import Comprador, Programa
from pedidos.models import MembroEquipe
from recibos.models import EmpenhoSmed, Rede

from . import servicos
from .models import AnexoProtocolo, Certidao, Processo, Protocolo, Tramite

MIDIA = tempfile.mkdtemp(prefix='protocolos-testes-')
PDF = b'%PDF-1.4 teste'

CSV = ('﻿ano_numero_ordena,situacao_formatado,data_abertura,assunto,subassunto,observacao_ultimo_tramite\n'
       '179965/2026,Tramitando,15/10/2026 14:44:34,GUIAS E NOTAS,NOTAS FISCAIS - SMED - EDUCAÇÃO,'
       '"Nome da Empresa: COOPEMA\nNº da Nota fiscal: 32565370\nValor da Nota fiscal: R$ 750,00\nPeríodo: 10/08/2026\n'
       'Contrato/ARP nº: CAGA 07/2026\nEmpenho nº: 19214/2026\nObservações: QUILOMBOLAS"\n'
       '176629/2026,Tramitando,09/10/2026 01:39:06,CHAMAMENTO PUBLICO,CHP 015-2026,Segue para análise\n'
       '180000/2026,Encerrado,16/10/2026 11:00:00,GUIAS E NOTAS,NOTAS FISCAIS - SMED - EDUCAÇÃO,Arquivado\n')


@override_settings(MEDIA_ROOT=MIDIA)
class Base(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MIDIA, ignore_errors=True)

    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', is_staff=True)
        MembroEquipe.objects.create(user=self.admin, perfil='administrador')
        prog = Programa.objects.get_or_create(sigla='PNAE-M', defaults={'nome': 'PNAE Municipal'})[0]
        self.smed = Comprador.objects.create(nome='Município de Gravataí', programa=prog)
        Rede.objects.filter(codigo=Rede.MUNICIPAL_GRAVATAI).update(comprador=self.smed)
        self.rede = Rede.objects.get(codigo=Rede.MUNICIPAL_GRAVATAI)
        self.part = Participante.objects.create(nome='Município de Gravataí', documento='87890992000158',
                                                logradouro='R', bairro='C', codigo_municipio='4309209',
                                                municipio='Gravataí', cep='94000000', comprador=self.smed)
        EmpenhoSmed.objects.create(rede=self.rede, numero='19214/2026', emissao=date(2026, 7, 1), contrato='CAGA 07/2026',
                                   valor=D('1000'), arquivo='empenho.pdf', nome_original='e.pdf', sha256='0' * 64,
                                   registrado_por=self.admin)

    def nota(self, numero=32565370, valor=D('750.00')):
        return Nota.objects.create(tipo=SAIDA, regra=RegraFiscal.objects.filter(tipo=SAIDA).first(),
                                   participante=self.part, ambiente=PRODUCAO, serie=1, numero=numero,
                                   status=Nota.AUTORIZADA, valor_total=valor, empenho_numero='19214/2026',
                                   entrega_em=date(2026, 8, 10), informacoes='Quilombolas — entregas de 10/08/2026.',
                                   emissao=datetime(2026, 10, 16, 15, tzinfo=tz.utc))

    def certidao(self, tipo, validade):
        return Certidao.objects.create(tipo=tipo, emissao=validade - timedelta(days=90), validade=validade,
                                       arquivo=SimpleUploadedFile('c.pdf', PDF), enviada_por=self.admin)


class ProtocoloTests(Base):
    def test_texto_no_modelo_do_portal(self):
        t = servicos.texto_protocolo(self.nota())
        self.assertEqual(t.splitlines(), [
            'Nome da Empresa: COOPEMA', 'Nº da Nota fiscal: 32565370', 'Valor da Nota fiscal: R$ 750,00',
            'Período: 10/08/2026', 'Contrato/ARP nº: CAGA 07/2026', 'Empenho nº: 19214/2026',
            'Observações: QUILOMBOLAS. NF EM 16.10.2026'])
        self.assertEqual(servicos._reais(D('9934.36')), 'R$ 9.934,36')

    def test_para_protocolar_e_registro_do_processo(self):
        n = self.nota()
        self.assertEqual(servicos.para_protocolar(), [n])
        p = servicos.protocolo_da_nota(n, self.admin)
        servicos.registrar_processo(p, ' 179965 / 2026 ', date(2026, 10, 15), self.admin)
        self.assertEqual(p.processo, '179965/2026')
        self.assertEqual(servicos.para_protocolar(), [])
        outra = servicos.protocolo_da_nota(self.nota(numero=32565371), self.admin)
        with self.assertRaises(ValidationError):
            servicos.registrar_processo(outra, '179965/2026', None, self.admin)
        with self.assertRaises(ValidationError):
            servicos.registrar_processo(outra, '179965', None, self.admin)

    def test_so_nota_da_smed(self):
        self.part.comprador = None
        self.part.save()
        with self.assertRaises(ValidationError):
            servicos.protocolo_da_nota(self.nota(), self.admin)

    def test_pacote_com_recibos_e_certidoes(self):
        hoje = timezone.localdate()
        for tipo in ('federal', 'fgts', 'trabalhista', 'estadual'):
            self.certidao(tipo, hoje + timedelta(days=60))
        self.certidao('municipal', hoje - timedelta(days=1))  # vencida: fica de fora e avisa
        p = servicos.protocolo_da_nota(self.nota(), self.admin)
        servicos.anexar(p, [SimpleUploadedFile('recibo 55.pdf', PDF)], self.admin)
        with mock.patch('fiscal.sefaz.danfe', return_value=PDF):
            dados, avisos = servicos.pacote(p)
        nomes = zipfile.ZipFile(io.BytesIO(dados)).namelist()
        self.assertIn('1 - NF 32565370 - DANFE.pdf', nomes)
        self.assertIn('2 - recibos assinados/01 - recibo 55.pdf', nomes)
        self.assertEqual(sum(1 for x in nomes if x.startswith('3 - certidões/')), 4)
        self.assertEqual(avisos, ['Sem certidão válida: CND Municipal (Gravataí).'])

    def test_certidao_vence_logo(self):
        c = self.certidao('fgts', timezone.localdate() + timedelta(days=5))
        [s] = [x for x in servicos.situacao_certidoes() if x['tipo'] == 'fgts']
        self.assertEqual((s['certidao'], s['vence_logo']), (c, True))

    def test_anexo_so_pdf_ou_imagem(self):
        p = servicos.protocolo_da_nota(self.nota(), self.admin)
        with self.assertRaises(ValidationError):
            servicos.anexar(p, [SimpleUploadedFile('planilha.xlsx', b'x')], self.admin)


class ImportacaoTests(Base):
    def test_csv_liga_pelo_numero_e_valor(self):
        n = self.nota()
        imp = servicos.importar(CSV.encode('utf-8'), 'processos_2026.csv', self.admin)
        self.assertEqual((imp.resumo['lidos'], imp.resumo['novos'], imp.resumo['ligados']), (3, 3, 1))
        p = Processo.objects.get(numero='179965/2026')
        self.assertEqual((p.nota, p.nf_valor, p.empenho, p.contrato, p.ligacao), (n, D('750.00'), '19214/2026',
                                                                                  'CAGA 07/2026', 'numero'))
        self.assertIn('número da NF', Processo.objects.get(numero='180000/2026').aviso)
        self.assertEqual(Processo.objects.get(numero='176629/2026').aviso, '', 'chamamento não é nota')
        self.assertEqual(servicos.para_protocolar(), [])
        servicos.importar(CSV.encode('utf-8'), 'processos_2026.csv', self.admin)
        self.assertEqual(Processo.objects.count(), 3, 'reimportar só atualiza')

    def test_valor_diferente_avisa(self):
        self.nota(valor=D('700.00'))
        servicos.importar(CSV.encode('utf-8'), 'p.csv', self.admin)
        self.assertIn('difere', Processo.objects.get(numero='179965/2026').aviso)

    def test_json_com_tramites_e_pendencia(self):
        dados = {'gerado_em': '2026-12-04 10:00:00', 'processos': [{
            'ano_numero_ordena': '179965/2026', 'procodigo': '991', 'situacao_formatado': 'Tramitando',
            'data_abertura': '15/10/2026 14:44:34', 'pendenteRequerenteResponsavel': 't',
            'subassunto': 'NOTAS FISCAIS - SMED - EDUCAÇÃO', 'observacao_ultimo_tramite': 'Falta certidão do FGTS',
            'historico': [{'sequencia': 1, 'tipo': 'Abertura', 'data_hora': '15/10/2026 14:44:34'},
                          {'sequencia': 2, 'Movimento.tipoTramite': 'Encaminhamento', 'data_hora': '20/10/2026 09:00:00',
                           'observacao': 'Falta certidão do FGTS'}]}]}
        servicos.importar(json.dumps(dados).encode(), 'p.json', self.admin)
        p = Processo.objects.get()
        self.assertTrue(p.pendente_requerente)
        self.assertEqual(Tramite.objects.filter(processo=p).count(), 2)
        self.assertEqual(timezone.localtime(p.ultimo_tramite_em).date(), date(2026, 10, 20))
        self.assertEqual(p.tramites.last().descricao, 'Falta certidão do FGTS')
        self.assertEqual(servicos.pendencias()['pendentes_coopema'], 1)

    def test_parado(self):
        servicos.importar(CSV.encode('utf-8'), 'p.csv', self.admin)
        numeros = {p.numero for p in servicos.parados(date(2026, 12, 1))}
        self.assertEqual(numeros, {'179965/2026', '176629/2026'}, 'encerrado não conta como parado')

    def test_arquivo_errado(self):
        with self.assertRaises(ValidationError):
            servicos.importar(b'a,b\n1,2\n', 'x.csv', self.admin)
        with self.assertRaises(ValidationError):
            servicos.importar(b'{"x": 1', 'x.json', self.admin)

    def test_registrar_processo_liga_processo_importado(self):
        servicos.importar(CSV.encode('utf-8'), 'p.csv', self.admin)
        n = self.nota(numero=111)
        p = servicos.protocolo_da_nota(n, self.admin)
        servicos.registrar_processo(p, '180000/2026', None, self.admin)
        proc = Processo.objects.get(numero='180000/2026')
        self.assertEqual((proc.nota, proc.ligacao, proc.aviso), (n, 'protocolo', ''))


class TelasTests(Base):
    def usuario(self, nome, perfil):
        u = User.objects.create_user(nome, password='x', is_staff=True)
        MembroEquipe.objects.create(user=u, perfil=perfil)
        return u

    def test_acesso(self):
        for perfil, esperado in (('tesoureiro', 200), ('contador', 200), ('operador', 403)):
            self.client.force_login(self.usuario(perfil, perfil))
            self.assertEqual(self.client.get(reverse('protocolos_painel')).status_code, esperado, perfil)

    def test_fluxo_pela_tela(self):
        n = self.nota()
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('protocolos_painel')), 'NF-e 32565370')
        r = self.client.get(reverse('protocolos_preparar', args=[n.pk]))
        self.assertContains(r, 'Contrato/ARP nº: CAGA 07/2026')
        self.client.post(reverse('protocolos_preparar', args=[n.pk]),
                         {'acao': 'anexar', 'tipo': 'recibo', 'arquivos': [SimpleUploadedFile('r.pdf', PDF)]})
        self.assertEqual(AnexoProtocolo.objects.count(), 1)
        with mock.patch('fiscal.sefaz.danfe', return_value=PDF):
            r = self.client.get(reverse('protocolos_pacote', args=[n.pk]))
        self.assertEqual(r['Content-Type'], 'application/zip')
        self.client.post(reverse('protocolos_preparar', args=[n.pk]), {'acao': 'processo', 'processo': '179965/2026'})
        self.assertEqual(Protocolo.objects.get().processo, '179965/2026')
        r = self.client.post(reverse('protocolos_painel'), {'arquivo': SimpleUploadedFile('p.csv', CSV.encode())})
        self.assertEqual(r.status_code, 302)
        proc = Processo.objects.get(numero='179965/2026')
        self.assertEqual(proc.ligacao, 'protocolo')
        self.assertContains(self.client.get(reverse('protocolos_processo', args=[proc.pk])), 'NF-e 32565370')

    def test_certidao_pela_tela_e_consulta_nao_grava(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse('protocolos_certidoes'), {
            'tipo': 'fgts', 'emissao': '2026-12-01', 'validade': '2026-12-30', 'arquivo': SimpleUploadedFile('f.pdf', PDF)})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Certidao.objects.count(), 1)
        self.client.force_login(self.usuario('contador', 'contador'))
        r = self.client.post(reverse('protocolos_certidoes'), {'tipo': 'fgts'})
        self.assertEqual(r.status_code, 404)

    def test_visao_geral_e_contas_a_receber(self):
        from gerencial import a_receber
        from gerencial.servicos import pendencias
        n = self.nota()
        Nota.objects.filter(pk=n.pk).update(emissao=datetime(2026, 1, 1, tzinfo=tz.utc))
        grupos = {g['area']: g['itens'] for g in pendencias(self.admin)}
        textos = ' '.join(i['texto'] for i in grupos['Protocolos na prefeitura'])
        self.assertIn('sem protocolo na prefeitura', textos)
        self.assertIn('sem certidão válida', textos)
        [linha] = [l for l in a_receber.situacao()['em_aberto'] if l['numero'] == 32565370]
        self.assertIn('SMED: ainda sem protocolo na prefeitura', linha['avisos'])
        servicos.importar(CSV.encode('utf-8'), 'p.csv', self.admin)
        [linha] = [l for l in a_receber.situacao()['em_aberto'] if l['numero'] == 32565370]
        self.assertTrue(any(a.startswith('prefeitura: processo 179965/2026 — Tramitando') for a in linha['avisos']))


# ─── Login e leitura automática do portal ────────────────────────────────────

from . import portal as P  # noqa: E402


class Resp:
    def __init__(self, texto, status=200):
        self.content, self.status_code, self.text = texto.encode(), status, texto

    def json(self):
        return json.loads(self.text)


class SessaoFalsa:
    """Responde como o portal: página de login, tela com a chave, captcha (ou não), validaLogin e usuário."""
    captcha = 'null'
    login = 'true;$("#janela_1062_102_1").closeJanela();GLWViewLoginEstrutura.loginCompleto("1",true,false,null)'
    chamadas = []

    def __init__(self):
        self.headers = {}
        SessaoFalsa.chamadas = []

    def close(self):
        pass

    def get(self, url, **kw):
        SessaoFalsa.chamadas.append(('GET', url, kw.get('params', {}).get('processo')))
        if 'getDadosSessaoUsuarioJson' in str(kw.get('params')):
            return Resp('{"usucodigo": "1", "usunome": "COOPEMA"}')
        return Resp("<script>window['__sLocalIpAddress'] = \"179.232.80.138\";</script>")

    def post(self, url, params=None, data=None, **kw):
        proc = params['processo']
        SessaoFalsa.chamadas.append(('POST', url, proc, data))
        if proc == 'montaTela':
            return Resp('<script> var LOGIN_CRYPTO_KEY = "855a7f75751db1cb02151599a0670015"; </script>')
        if proc == 'getExigeCaptchaFormularioAjax':
            return Resp(SessaoFalsa.captcha)
        if proc == 'validaLogin':
            return Resp(SessaoFalsa.login)
        if params.get('rot') == '61072':
            return Resp(json.dumps({'total': 1, 'dados': [{'valor': {
                'ano_numero_ordena': '179965/2026', 'procodigo': '991', 'situacao_formatado': 'Tramitando',
                'data_abertura': '15/10/2026 14:44:34', 'subassunto': 'NOTAS FISCAIS - SMED - EDUCAÇÃO',
                'observacao_ultimo_tramite': 'Nº da Nota fiscal: 32565370\nValor da Nota fiscal: R$ 750,00'}}]}))
        if params.get('rot') == '16379':
            return Resp(json.dumps({'dados': [{'valor': {'sequencia': 1, 'tipo': 'Abertura',
                                                          'data_hora': '15/10/2026 14:44:34'}}]}))
        raise AssertionError(proc)


class PortalPrefeituraTests(Base):
    def test_cifra_no_formato_do_portal(self):
        k = '855a7f75751db1cb02151599a0670015'
        pacote = P.cifrar(k, 'segredo-123')
        self.assertEqual(set(json.loads(__import__('base64').b64decode(pacote))), {'p1', 'p2', 'p3'})
        self.assertEqual(P.decifrar(k, pacote), 'segredo-123')
        self.assertEqual(P.formatar_documento('18028147000155'), '18.028.147/0001-55')

    def test_login_campos(self):
        with mock.patch.object(P.requests, 'Session', SessaoFalsa):
            p = P.Prefeitura('18028147000155', 'segredo-123', pausa=0)
            p.entrar()
        login = [c for c in SessaoFalsa.chamadas if c[0] == 'POST' and c[2] == 'validaLogin'][0][3]
        dados, chave = json.loads(login['dados']), json.loads(login['chave'])
        self.assertEqual(dados['cpfcnpj'], '18.028.147/0001-55')
        self.assertEqual(dados['senha'], __import__('hashlib').md5(b'segredo-123').hexdigest())
        self.assertEqual(P.decifrar('855a7f75751db1cb02151599a0670015', chave['senhaCrypto']), 'segredo-123')
        self.assertEqual(login['ip'], '179.232.80.138')
        self.assertEqual(p.usuario['usunome'], 'COOPEMA')

    def test_captcha_para(self):
        with mock.patch.object(P.requests, 'Session', SessaoFalsa), mock.patch.object(SessaoFalsa, 'captcha', '{"captcha":1}'):
            with self.assertRaises(P.PrecisaDePessoa):
                P.Prefeitura('x', 'y', pausa=0).entrar()
        self.assertFalse([c for c in SessaoFalsa.chamadas if len(c) > 2 and c[2] == 'validaLogin'], 'nem tenta o login')

    def test_login_recusado(self):
        with mock.patch.object(P.requests, 'Session', SessaoFalsa), \
                mock.patch.object(SessaoFalsa, 'login', 'false;Message.alerta("Senha inválida")'):
            with self.assertRaises(P.ErroPortal):
                P.Prefeitura('x', 'y', pausa=0).entrar()

    @override_settings(PREFEITURA_LOGIN='18028147000155', PREFEITURA_SENHA='segredo', PREFEITURA_PAUSA=0)
    def test_sincronizar_grava_processos_e_tramites(self):
        n = self.nota()
        with mock.patch.object(P.requests, 'Session', SessaoFalsa):
            imp = servicos.sincronizar(anos=[2026])
        self.assertEqual(imp.situacao, 'ok', imp.erro)
        proc = Processo.objects.get(numero='179965/2026')
        self.assertEqual((proc.nota, proc.tramites.count()), (n, 1))

    @override_settings(PREFEITURA_LOGIN='', PREFEITURA_SENHA='')
    def test_sem_login_grava_erro_e_avisa(self):
        imp = servicos.sincronizar()
        self.assertEqual(imp.situacao, 'erro')
        self.assertIn('PREFEITURA_LOGIN', servicos.pendencias()['erro_leitura'])
