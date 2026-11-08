"""Provas integradas SIMULADAS. Transporte HTTP substituído, kernel/SQLite reais."""
import copy
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal as D
import hashlib
import json
import os
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError, PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, connections, transaction
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from lxml import etree

from fiscal import sefaz, nfe, consultas
from fiscal.models import Nota, CapturaConsulta, ProgramacaoConsulta, PendenciaFiscal, RegraFiscal, ItemNota, RecepcaoOficial
from . import servicos, smed_servicos, regularizacao as reg
from .documentos import conferir, NS
from .fixtures_documentais import anexar_documento_ficticio, simular_captura, certificado_ficticio, EMITENTE_FICTICIO
from .models import Recibo, NumeracaoSemana, SequenciaRecibo, DocumentosSemana, RegularizacaoFiscal, AlocacaoFiscal
from .tests import Base, SEMANA


def arquivo():
    return SimpleUploadedFile('fonte-ficticia.txt', b'FONTE INTEGRALMENTE FICTICIA SEM VALOR OFICIAL')


def conexao_simulada(nota, *, codigo='100', alterar=None, instante=None):
    """Exercita Conexao.chamar real; somente Session.post é substituído."""
    instante=instante or timezone.now()
    ret=etree.Element('{%s}retConsSitNFe'%nfe.NS,nsmap={None:nfe.NS},versao='4.00')
    for tag,valor in [('tpAmb',str(nota.ambiente)),('verAplic','TESTE'),('cStat',codigo),('xMotivo','RESPOSTA SIMULADA'),('cUF','43'),('dhRecbto',instante.isoformat()),('chNFe',nota.chave)]:
        etree.SubElement(ret,'{%s}%s'%(nfe.NS,tag)).text=valor
    if codigo in ('100','150'):
        proc=etree.fromstring(nota.xml_autorizado.encode())
        ret.append(proc.find('n:protNFe',NS))
    if alterar:alterar(ret)
    c=sefaz.Conexao(nota.ambiente,certificado_ficticio(EMITENTE_FICTICIO))
    c.sessao.post=Mock(return_value=SimpleNamespace(status_code=200,content=etree.tostring(ret)))
    return c


class ControleIntegradoTests(TransactionTestCase):
    serialized_rollback=True
    _equipe=Base._equipe
    nf_de_teste=Base.nf_de_teste
    sem_nf_de_teste=Base.sem_nf_de_teste
    entrega=Base.entrega
    publicar=Base.publicar

    def setUp(self):
        Base.setUp(self)
        self.publicar()
        self.entrega(self.alfa,self.m['emef'],{self.alface:'5'})
        self.nota=Nota.objects.get(numero=32565541)
        self.doc=DocumentosSemana.objects.get(rede=self.rede,data=SEMANA,modalidade=self.m['emef'])
        self.client.force_login(self.adm)

    def estado(self):
        return (Recibo.objects.count(),Recibo.history.count(),NumeracaoSemana.objects.count(),
                SequenciaRecibo.objects.get(rede=self.rede).proximo,SequenciaRecibo.history.count())

    def emitir(self):
        return self.client.post(reverse('recibos_emitir'),{'rede':self.rede.codigo,'data':SEMANA.isoformat()})

    def atualizar(self, nota=None, **kwargs):
        nota=nota or self.nota
        return consultas.consultar(nota.pk,conexao=conexao_simulada(nota,**kwargs))

    def unsigned(self):
        raiz=etree.fromstring(self.nota.xml_autorizado.encode())
        prot=raiz.find('n:protNFe',NS);prot.remove(prot.find('ds:Signature',NS))
        self.nota.xml_autorizado=etree.tostring(raiz,encoding='unicode');self.nota.save()

    def test_unsigned_consulta_suficiente_e_http_snapshot(self):
        self.unsigned()
        antes=self.estado();self.emitir();self.assertEqual(self.estado(),antes)
        self.atualizar()
        self.assertTrue(conferir(self.nota,self.rede)['aprovada'])
        self.emitir();r=Recibo.objects.get()
        p=r.dados['comprovacao_documental'][0]['consulta']
        self.assertIn('resposta_base64',p);self.assertEqual(p['codigo'],'100')
        self.assertEqual(r.hash,servicos._hash(r.dados))

    def test_ausencia_procedencia_nao_consumiu_numeros(self):
        CapturaConsulta.objects.all().delete()
        antes=self.estado();self.emitir();self.assertEqual(antes,self.estado())

    def test_frescor_15_minutos_e_futuro(self):
        for atraso,permitida in [(timedelta(minutes=14),True),(timedelta(minutes=16),False),(timedelta(seconds=-20),False)]:
            with self.subTest(atraso=atraso):
                simular_captura(self.nota,instante=timezone.now()-atraso)
                self.assertEqual(conferir(self.nota,self.rede)['aprovada'],permitida)

    def test_tamper_captura_hash_e_selo(self):
        c=CapturaConsulta.objects.get(nota=self.nota);d=copy.deepcopy(c.conteudo)
        d['resposta_sha256']='0'*64;c.conteudo=d;c.save()
        antes=self.estado();self.emitir();self.assertEqual(antes,self.estado())

    def test_cancelada_e_nao_localizada_preservam_original_e_abrem_pendencia(self):
        self.emitir();r=Recibo.objects.get();dados=copy.deepcopy(r.dados);xml=self.nota.xml_autorizado
        for codigo in ('101','217','110'):
            self.atualizar(codigo=codigo)
            self.assertFalse(conferir(self.nota,self.rede)['aprovada'])
        self.nota.refresh_from_db();r.refresh_from_db()
        self.assertEqual(self.nota.xml_autorizado,xml);self.assertEqual(r.dados,dados)
        self.assertEqual(PendenciaFiscal.objects.count(),3)
        self.assertGreater(len(servicos.pdf_emitidos([r])),1000)

    def test_resposta_divergente_ou_tecnica_preserva_captura(self):
        antes=CapturaConsulta.objects.get(nota=self.nota).selo
        for caminho,valor in [('n:chNFe','0'*44),('n:tpAmb','2'),('n:protNFe/n:infProt/n:nProt','143260000000009'),('n:protNFe/n:infProt/n:digVal','AAAAAAAAAAAAAAAAAAAAAAAAAAA='),('n:cStat','108')]:
            def alterar(r):r.find(caminho,NS).text=valor
            with self.subTest(caminho=caminho),self.assertRaises(ValidationError):self.atualizar(alterar=alterar)
            self.assertEqual(CapturaConsulta.objects.get(nota=self.nota).selo,antes)

    def test_mudanca_durante_consulta_recusa_sem_persistir(self):
        c=conexao_simulada(self.nota);post=c.sessao.post.return_value
        def resposta(*args,**kwargs):
            Nota.objects.filter(pk=self.nota.pk).update(empenho_numero='ALTERADO')
            return post
        c.sessao.post.side_effect=resposta
        antes=CapturaConsulta.objects.get(nota=self.nota).selo
        with self.assertRaises(ValidationError):consultas.consultar(self.nota.pk,conexao=c)
        self.assertEqual(CapturaConsulta.objects.get(nota=self.nota).selo,antes)

    def test_nunca_consulta_externa_dentro_de_transacao(self):
        c=conexao_simulada(self.nota)
        with transaction.atomic(),self.assertRaises(ValidationError):consultas.consultar(self.nota.pk,conexao=c)
        c.sessao.post.assert_not_called()

    def test_redirect_http_erro_e_dtd_sem_procedencia(self):
        for status,body in [(302,b'<x/>'),(500,b'<x/>'),(200,b'<!DOCTYPE x [<!ENTITY e "x">]><x>&e;</x>')]:
            c=conexao_simulada(self.nota);c.sessao.post.return_value=SimpleNamespace(status_code=status,content=body)
            with self.assertRaises(ConnectionError):consultas.consultar(self.nota.pk,conexao=c)
            self.assertIsNone(c.ultimo_recebimento)

    def test_marcador_arbitrario_nao_e_transporte(self):
        fake=Mock();fake.ultimo_recebimento=SimpleNamespace(servico='consulta')
        with self.assertRaises(ValidationError):consultas.consultar(self.nota.pk,conexao=fake)

    def test_prazos_0_7_30_retencao_ultima_sem_perder_snapshot(self):
        emissao=self.nota.emissao
        with patch('fiscal.sefaz.timezone.now',return_value=emissao+timedelta(seconds=1)):
            self.atualizar()
        self.emitir();r=Recibo.objects.get();congelada=copy.deepcopy(r.dados)
        for dia in (7,30):
            momento=emissao+timedelta(days=dia,seconds=1)
            with patch('fiscal.sefaz.timezone.now',return_value=momento):self.atualizar(instante=momento)
        p=ProgramacaoConsulta.objects.get(nota=self.nota)
        self.assertEqual(set(p.etapas),{'inicial','dia7','dia30'});self.assertTrue(p.encerrada)
        self.assertEqual(CapturaConsulta.objects.filter(nota=self.nota).count(),1)
        r.refresh_from_db();self.assertEqual(r.dados,congelada)
        self.assertNotEqual(r.dados['comprovacao_documental'][0]['consulta']['recebida_em'],CapturaConsulta.objects.get(nota=self.nota).conteudo['recebida_em'])
        self.assertEqual(consultas.processar_lote(agora=emissao+timedelta(days=40)),[])

    def test_importacao_tardia_satisfaz_so_etapas_vencidas(self):
        for dias,etapas in [(10,{'inicial','dia7'}),(35,{'inicial','dia7','dia30'})]:
            ProgramacaoConsulta.objects.all().delete()
            instante=self.nota.emissao+timedelta(days=dias)
            with patch('fiscal.sefaz.timezone.now',return_value=instante):self.atualizar(instante=instante)
            p=ProgramacaoConsulta.objects.get(nota=self.nota)
            self.assertEqual(set(p.etapas),etapas)
            self.assertGreater(p.etapas['inicial']['atraso_segundos'],0)

    def test_timeout_retry_progressivo_limite_alerta_e_retomada(self):
        p=consultas.programar(self.nota);inicial=CapturaConsulta.objects.get(nota=self.nota).selo
        momento=self.nota.emissao+timedelta(days=31)
        for i in range(6):
            with patch('fiscal.consultas.sefaz.conectar',side_effect=ConnectionError('SIMULADO')),override_settings(COOPEMA_CONSULTAS_OFICIAIS=True):
                self.assertEqual(consultas.processar_lote(limite=1,agora=momento),[(self.nota.pk,'pendente')])
            p.refresh_from_db();self.assertGreater(p.proxima,momento);momento=p.proxima
        self.assertIn('persistente',p.alerta);self.assertFalse(p.encerrada)
        self.assertEqual(CapturaConsulta.objects.get(nota=self.nota).selo,inicial)
        with patch('fiscal.sefaz.timezone.now',return_value=momento),patch('fiscal.consultas.sefaz.conectar',side_effect=lambda amb:conexao_simulada(self.nota)),override_settings(COOPEMA_CONSULTAS_OFICIAIS=True):
            consultas.processar_lote(limite=1,agora=momento)
        p.refresh_from_db();self.assertEqual(p.tentativas,0);self.assertTrue(p.encerrada)

    def test_lease_worker_apos_reinicio_e_token_obsoleto(self):
        p=consultas.programar(self.nota);p.token='antigo';p.ocupada_ate=timezone.now()+timedelta(minutes=1);p.save()
        self.assertEqual(consultas.processar_lote(),[])
        with self.assertRaises(ValidationError):consultas.consultar(self.nota.pk,conexao=conexao_simulada(self.nota),token='invalido')
        p.ocupada_ate=timezone.now()-timedelta(seconds=1);p.save()
        with patch('fiscal.consultas.sefaz.conectar',return_value=conexao_simulada(self.nota)),override_settings(COOPEMA_CONSULTAS_OFICIAIS=True):
            self.assertEqual(consultas.processar_lote(1),[(self.nota.pk,'ok')])

    def test_duas_workers_uma_chamada_e_conexoes_separadas(self):
        consultas.programar(self.nota);barreira=Barrier(2)
        def worker():
            try:
                connection.ensure_connection();ident=id(connection.connection);barreira.wait(20)
                return consultas.processar_lote(1),ident
            finally:connections.close_all()
        with patch('fiscal.consultas.sefaz.conectar',side_effect=lambda amb:conexao_simulada(Nota.objects.get(pk=self.nota.pk))),override_settings(COOPEMA_CONSULTAS_OFICIAIS=True):
            with ThreadPoolExecutor(2) as pool:
                result=list(pool.map(lambda _:worker(),range(2)))
        self.assertEqual(len({x[1] for x in result}),2)
        self.assertEqual(sum(len(x[0]) for x in result),1)

    def test_nao_inscreve_acervo_e_lote_limitado(self):
        self.assertFalse(ProgramacaoConsulta.objects.exists())
        with self.assertRaises(ValidationError):consultas.processar_lote(21)
        with self.assertRaises(ValidationError):consultas.consultar(self.nota.pk)

    def test_alteracao_apos_conferencia_bloqueia(self):
        self.assertTrue(smed_servicos.conferir_documentos(self.doc)[0]['conferida'])
        Nota.objects.filter(pk=self.nota.pk).update(valor_total=D('99'))
        antes=self.estado();self.emitir();self.assertEqual(antes,self.estado())

    def test_colisao_resolvida_por_referencia_explicita_com_fonte(self):
        outro=copy.copy(self.nota);outro.pk=None;outro.serie=2;outro.chave='2'*44;outro.save()
        self.assertFalse(smed_servicos.conferir_documentos(self.doc)[0]['conferida'])
        url=reverse('recibos_controle_fiscal')
        r=self.client.post(url,{'rede':self.rede.codigo,'acao':'referenciar','documentos':self.doc.pk,'nota':self.nota.pk,'chave':self.nota.chave,'motivo':'Fonte oficial fictícia da semana','fonte':arquivo()})
        self.assertEqual(r.status_code,302)
        self.assertTrue(smed_servicos.conferir_documentos(self.doc)[0]['conferida'])
        ref=self.doc.referencias_fiscais.get();self.assertEqual(ref.nota_id,self.nota.pk)

    def test_permissoes_objeto_e_get_sem_mutacao(self):
        url=reverse('recibos_controle_fiscal')
        self.assertEqual(self.client.get(url,{'rede':self.rede.codigo}).status_code,200)
        for usuario in (self.operador,self.tesoureiro,self.adm):
            self.client.force_login(usuario)
            r=self.client.post(url,{'rede':self.rede.codigo,'acao':'metadados','nota':self.nota.pk})
            self.assertEqual(r.status_code,403)
        self.client.force_login(self.adm)
        r=self.client.post(url,{'rede':self.estadual.codigo,'acao':'referenciar','documentos':self.doc.pk,'nota':self.nota.pk})
        self.assertEqual(r.status_code,404)

    def preparar_cadeia(self):
        item=self.nota.itens.get();item.quantidade=5;item.valor_unitario=D('3.66');item.save()
        self.nota.valor_total=D('18.30');anexar_documento_ficticio(self,self.nota)
        self.emitir();self.recibo=Recibo.objects.get()
        self.nova=self.nf_de_teste(32565542);i=self.nova.itens.get();i.quantidade=5;i.valor_unitario=D('3.66');i.save()
        self.nova.valor_total=D('18.30');anexar_documento_ficticio(self,self.nova)
        regra=copy.copy(self.nota.regra);regra.pk=None;regra.tipo=0;regra.finalidade=4;regra.nome='DEVOLUCAO FICTICIA';regra.cfop='1202';regra.save()
        self.devolucao=self.nf_de_teste(32565543);self.devolucao.tipo=0;self.devolucao.regra=regra
        self.devolucao.referencias=self.nota.chave;self.devolucao.valor_total=D('18.30')
        i=self.devolucao.itens.get();i.quantidade=5;i.valor_unitario=D('3.66');i.save()
        anexar_documento_ficticio(self,self.devolucao)
        self.linha=next(i for i,l in enumerate(self.recibo.dados['itens']) if l['produto']=='ALFACE')
        return self.recibo

    def caso(self, chave='regularizacao-ficticia-0001'):
        return reg.propor(self.recibo.pk,self.nota.pk,'documental','Regularização documental fictícia comprovada',arquivo(),self.adm,chave)

    def alocar(self,c,q='5'):
        return reg.alocar(c.pk,self.linha,self.nota.itens.get().pk,self.devolucao.itens.get().pk,self.nova.itens.get().pk,q,self.adm)

    def concluir(self,c):
        reg.transicionar(c.pk,'conferir','Conferência fictícia de toda a documentação',self.tesoureiro)
        return reg.transicionar(c.pk,'aprovar','Aprovação fictícia com fonte conferida',self.direcao)

    def test_cadeia_total_preserva_pdf_snapshot_sem_movimento(self):
        self.preparar_cadeia();r=self.recibo;dados=copy.deepcopy(r.dados);pdf=servicos.pdf_emitidos([r])
        from financeiro.models import Movimento
        antes=(Recibo.objects.count(),Movimento.objects.count())
        c=self.caso();self.alocar(c);c=self.concluir(c)
        self.assertEqual(c.estado,'concluida');r.refresh_from_db();self.assertEqual(r.dados,dados)
        self.assertEqual(servicos.pdf_emitidos([r]),pdf)
        self.assertEqual((Recibo.objects.count(),Movimento.objects.count()),antes)
        self.assertEqual(ProgramacaoConsulta.objects.count(),3)
        resp=self.client.get(reverse('recibos_regularizacao_pdf',args=[c.pk]),{'rede':self.rede.codigo})
        self.assertEqual(resp.status_code,200);self.assertTrue(resp.content.startswith(b'%PDF'))
        self.assertEqual(self.client.get(reverse('recibos_regularizacao_pdf',args=[c.pk]),{'rede':self.estadual.codigo}).status_code,404)

    def test_parciais_multiplos_sem_sobreposicao_e_reenvio(self):
        self.preparar_cadeia();c=self.caso();a=self.alocar(c,'2');self.assertEqual(self.alocar(c,'2').pk,a.pk);self.concluir(c)
        c2=self.caso('regularizacao-ficticia-0002');self.alocar(c2,'3');self.concluir(c2)
        self.assertEqual(AlocacaoFiscal.objects.count(),2)
        c3=self.caso('regularizacao-ficticia-0003')
        with self.assertRaises(ValidationError):self.alocar(c3,'0.0001')
        self.assertFalse(c3.alocacoes.exists())

    def test_idempotencia_da_proposta_e_aprovacao(self):
        self.preparar_cadeia();c=self.caso();self.assertEqual(self.caso().pk,c.pk)
        self.alocar(c);self.concluir(c);eventos=c.eventos.count()
        reg.transicionar(c.pk,'aprovar','Repetição da aprovação fictícia',self.direcao)
        self.assertEqual(c.eventos.count(),eventos)

    def test_oversupply_produto_unidade_valor_ciclo_e_fonte(self):
        self.preparar_cadeia();c=self.caso()
        with self.assertRaises(ValidationError):self.alocar(c,'6')
        with self.assertRaises(ValidationError):self.alocar(c,'NaN')
        item=self.nova.itens.get();item.unidade='KG';item.save()
        with self.assertRaises(ValidationError):self.alocar(c)
        item.unidade='UN';item.valor_unitario=D('3.67');item.save()
        self.alocar(c)
        p,_=reg.validar(c);self.assertTrue(p['divergencias'])
        self.nova.valor_total=D('18.35');anexar_documento_ficticio(self,self.nova)
        reg.transicionar(c.pk,'conferir','Valor divergente registrado para decisão fiscal',self.tesoureiro)
        with self.assertRaises(ValidationError):reg.transicionar(c.pk,'aprovar','Aprovação fictícia com valor divergente',self.direcao)

    def test_autor_nao_confere_e_evidencia_obsoleta_exige_reabrir(self):
        self.preparar_cadeia();c=self.caso();self.alocar(c)
        with self.assertRaises(PermissionDenied):reg.transicionar(c.pk,'aprovar','Tentativa pelo administrativo',self.adm)
        reg.transicionar(c.pk,'conferir','Conferência fictícia completa',self.tesoureiro)
        simular_captura(self.nova)
        with self.assertRaises(ValidationError):reg.transicionar(c.pk,'aprovar','Evidência diferente na aprovação',self.direcao)
        reg.reabrir(c.pk,'Devolver para nova análise de evidência',self.tesoureiro)
        self.concluir(c)

    def test_aprovacao_concorrente_de_parciais_nao_excede_cobertura(self):
        self.preparar_cadeia()
        c1=self.caso();self.alocar(c1,'3');c2=self.caso('regularizacao-ficticia-0002');self.alocar(c2,'3')
        for c in (c1,c2):reg.transicionar(c.pk,'conferir','Conferência fictícia para corrida',self.tesoureiro)
        barreira=Barrier(2)
        def worker(ident):
            try:
                user=get_user_model().objects.get(pk=self.direcao.pk);connection.ensure_connection();conn=id(connection.connection);barreira.wait(20)
                try:reg.transicionar(ident,'aprovar','Aprovação fictícia concorrente',user);return True,conn
                except ValidationError:return False,conn
            finally:connections.close_all()
        with ThreadPoolExecutor(2) as pool:result=list(pool.map(worker,[c1.pk,c2.pk]))
        self.assertEqual(len({x[1] for x in result}),2);self.assertEqual(sum(x[0] for x in result),1)

    def test_fonte_alterada_e_nf_cancelada_bloqueiam_conclusao(self):
        self.preparar_cadeia();c=self.caso();self.alocar(c)
        self.atualizar(nota=self.nova,codigo='101')
        with self.assertRaises(ValidationError):reg.transicionar(c.pk,'conferir','Conferência da NF cancelada simulada',self.tesoureiro)
        simular_captura(self.nova)
        Path(c.fonte.path).write_bytes(b'ALTERADO')
        with self.assertRaises(ValidationError):reg.transicionar(c.pk,'conferir','Conferência com fonte adulterada',self.tesoureiro)

    def test_tls_degradado_nao_cria_procedencia(self):
        for atributo in ('verify','trust_env','hostname'):
            c=conexao_simulada(self.nota)
            if atributo=='verify':c.sessao.verify=False
            elif atributo=='trust_env':c.sessao.trust_env=True
            else:c.sessao.get_adapter('https://').contexto.check_hostname=False
            with self.subTest(atributo=atributo),self.assertRaises(ConnectionError):consultas.consultar(self.nota.pk,conexao=c)
            c.sessao.post.assert_not_called()

    def test_consulta_manual_respeita_posse_de_outro_worker(self):
        p=consultas.programar(self.nota);p.token='outro';p.ocupada_ate=timezone.now()+timedelta(minutes=1);p.save()
        c=conexao_simulada(self.nota)
        with self.assertRaises(ValidationError):consultas.consultar(self.nota.pk,conexao=c)
        c.sessao.post.assert_not_called()

    def test_consulta_nao_aprova_certificado_arbitrario_do_emitente(self):
        self.atualizar()
        with override_settings(RECIBOS_CERTIFICADOS_CONFIAVEIS={}):
            self.assertFalse(conferir(self.nota,self.rede)['aprovada'])
            antes=self.estado();self.emitir();self.assertEqual(self.estado(),antes)

    def test_serie_zero_e_presenca_documental_distintas(self):
        self.nota.serie=0;anexar_documento_ficticio(self,self.nota)
        self.assertTrue(smed_servicos.conferir_documentos(self.doc)[0]['conferida'])
        self.nota.serie=None;self.nota.save()
        self.assertFalse(smed_servicos.conferir_documentos(self.doc)[0]['conferida'])

    def test_recepcao_autorizacao_real_handler_somente_transporte_simulado(self):
        self.nota.status=Nota.PRONTA;self.nota.save()
        c=conexao_simulada(self.nota)
        prot=etree.fromstring(self.nota.xml_autorizado.encode()).find('n:protNFe',NS)
        ret=etree.Element('{%s}retEnviNFe'%nfe.NS,nsmap={None:nfe.NS})
        etree.SubElement(ret,'{%s}cStat'%nfe.NS).text='104';ret.append(prot)
        c.sessao.post.return_value=SimpleNamespace(status_code=200,content=etree.tostring(ret))
        with patch('fiscal.sefaz.lancamento.lancar',return_value=None):sefaz.transmitir(self.nota,self.adm,c)
        r=RecepcaoOficial.objects.get(nota=self.nota)
        self.assertEqual(r.selo,consultas.selar(r.conteudo));self.assertEqual(r.conteudo['servico'],'autorizacao')
        self.assertTrue(ProgramacaoConsulta.objects.filter(nota=self.nota).exists())
        self.assertFalse(c.sessao.post.call_args.kwargs['allow_redirects'])
        self.assertEqual(c.sessao.post.call_args.kwargs['verify'],str(sefaz.RAIZ_ICP))

    def test_metadados_pela_rota_com_historico_xml_preservado(self):
        from fornecimentos.models import Empenho
        from fiscal.models import AjusteMetadados
        e=Empenho.objects.create(comprador=self.rede.comprador,numero='27028/2026',inicio=SEMANA,fim=SEMANA,criado_por=self.admin)
        xml=self.nota.xml_autorizado;historico=self.nota.history.count()
        self.client.force_login(self.direcao)
        r=self.client.post(reverse('recibos_controle_fiscal'),{'rede':self.rede.codigo,'acao':'metadados',
            'nota':self.nota.pk,'programa':self.nota.programa_entrega_id,'empenho':e.pk,
            'fonte':arquivo(),'motivo':'Vínculo oficial inteiramente fictício de teste'})
        self.assertEqual(r.status_code,302);self.assertEqual(AjusteMetadados.objects.count(),1)
        self.nota.refresh_from_db();self.assertEqual(self.nota.xml_autorizado,xml)
        self.assertEqual(self.nota.history.count(),historico+1)
        self.assertFalse(conferir(self.nota,self.rede)['aprovada'])
        self.atualizar();self.assertTrue(conferir(self.nota,self.rede)['aprovada'])

    def test_xml_ausente_resolvido_por_upload_auditado_e_consulta(self):
        original=self.nota.xml_autorizado;xml_assinado=self.nota.xml
        self.nota.xml_autorizado='';self.nota.save()
        self.client.post(reverse('recibos_controle_fiscal'),{'rede':self.rede.codigo,'acao':'fornecer_xml','nota':self.nota.pk,
            'fonte':SimpleUploadedFile('nfe-FICTICIA.xml',original.encode()),'motivo':'Fonte fiscal autorizada fictícia do teste'})
        self.nota.refresh_from_db();self.assertEqual(self.nota.xml_autorizado,original);self.assertEqual(self.nota.xml,xml_assinado)
        self.atualizar();self.assertTrue(conferir(self.nota,self.rede)['aprovada'])
        with self.assertRaises(ValidationError):reg.fornecer_xml(self.nota.pk,self.rede,
            SimpleUploadedFile('nfe-FICTICIA.xml',original.encode()),'Não substituir documento existente',self.adm)

    def test_todos_passos_pelas_rotas_e_demonstracao_sanitizada(self):
        self.preparar_cadeia();r=self.recibo;hash_original=r.hash
        url=reverse('recibos_controle_fiscal');rede={'rede':self.rede.codigo}
        self.client.post(url,{**rede,'acao':'propor','recibo':r.pk,'nota':self.nota.pk,'natureza':'mercadoria',
            'idempotencia':'demonstracao-http-ficticia-01','fonte':arquivo(),'motivo':'Devolução física fictícia com responsável e comprovante'})
        c=RegularizacaoFiscal.objects.get()
        self.client.post(url,{**rede,'acao':'alocar','caso':c.pk,'linha':self.linha,'original':self.nota.itens.get().pk,
            'devolucao':self.devolucao.itens.get().pk,'nova':self.nova.itens.get().pk,'quantidade':'5'})
        self.assertEqual(c.alocacoes.count(),1)
        self.client.force_login(self.tesoureiro)
        self.client.post(url,{**rede,'acao':'conferir','caso':c.pk,'motivo':'Conferência fictícia integral do fluxo HTTP'})
        c.refresh_from_db();self.assertEqual(c.estado,'em_analise')
        self.client.force_login(self.direcao)
        self.client.post(url,{**rede,'acao':'aprovar','caso':c.pk,'motivo':'Aprovação fictícia integral do fluxo HTTP'})
        c.refresh_from_db();self.assertEqual(c.estado,'concluida');r.refresh_from_db();self.assertEqual(r.hash,hash_original)
        pdf=self.client.get(reverse('recibos_regularizacao_pdf',args=[c.pk]),rede).content
        root=Path(os.environ['DJANGO_DB_PATH']).parent.parent/'evidencias'
        (root/'demonstrativo_regularizacao_FICTICIO.pdf').write_bytes(pdf)
        (root/'recibo_original_FICTICIO.pdf').write_bytes(servicos.pdf_emitidos([r]))
        (root/'demonstracao_integrada_sanitizada.json').write_text(json.dumps({'dados':'EXCLUSIVAMENTE FICTICIOS',
            'rotas_http':['propor','alocar','conferir','aprovar','demonstrativo'], 'estado':c.estado,
            'cobertura':c.prova['cobertura_proposta'],'snapshot_original_preservado':True,
            'historicos':c.eventos.count(),'transmissao_real':False},indent=2))

    def test_equivalencia_aprovada_e_precisao_sem_deduzir_valor(self):
        from .models import PrecoRede
        self.preparar_cadeia();c=self.caso()
        item=self.devolucao.itens.get();item.unidade='MOLHO';item.save()
        preco=PrecoRede.objects.get(rede=self.rede,produto=self.alface);preco.unidades_aceitas=['MOLHO'];preco.save()
        anexar_documento_ficticio(self,self.devolucao)
        self.alocar(c,'0.1234');c=self.concluir(c)
        self.assertEqual(c.prova['cobertura_proposta'][str(self.linha)],'0.1234')
        self.assertIn('MOLHO',next(iter(c.prova['equivalencias'].values()))['unidades_aceitas'])
        c2=self.caso('precisao-ficticia-regularizacao-2')
        with self.assertRaises(ValidationError):self.alocar(c2,'0.12345')

    def test_multiplas_devolucoes_e_novas_notas(self):
        self.preparar_cadeia();c1=self.caso();self.alocar(c1,'2');self.concluir(c1)
        velha_dev,velha_nova=self.devolucao,self.nova
        self.devolucao=copy.copy(velha_dev);self.devolucao.pk=None;self.devolucao.numero=32565544;self.devolucao.save()
        ItemNota.objects.create(nota=self.devolucao,produto=self.alface,quantidade=3,valor_unitario=D('3.66'))
        self.devolucao.valor_total=D('10.98');anexar_documento_ficticio(self,self.devolucao)
        self.nova=copy.copy(velha_nova);self.nova.pk=None;self.nova.numero=32565545;self.nova.save()
        ItemNota.objects.create(nota=self.nova,produto=self.alface,quantidade=3,valor_unitario=D('3.66'))
        self.nova.valor_total=D('10.98');anexar_documento_ficticio(self,self.nova)
        c2=self.caso('outra-devolucao-ficticia-0002');self.alocar(c2,'3');self.concluir(c2)
        self.assertEqual(RegularizacaoFiscal.objects.filter(estado='concluida').count(),2)
        self.assertEqual(ProgramacaoConsulta.objects.count(),5)

    def test_ciclo_e_nf_devolucao_sem_referencia_sao_recusados(self):
        self.preparar_cadeia();c=self.caso()
        with self.assertRaises(ValidationError):reg.alocar(c.pk,self.linha,self.nota.itens.get().pk,
            self.devolucao.itens.get().pk,self.nota.itens.get().pk,'1',self.adm)
        self.devolucao.referencias='';anexar_documento_ficticio(self,self.devolucao)
        with self.assertRaises(ValidationError):self.alocar(c)

    def test_expira_entre_montagem_e_reserva_sem_consumir(self):
        original=servicos.recibos_esperados
        def montar(*args,**kwargs):
            r=original(*args,**kwargs)
            c=CapturaConsulta.objects.get(nota=self.nota);c.selo='0'*64;c.save()
            return r
        antes=self.estado()
        with patch('recibos.servicos.recibos_esperados',side_effect=montar):self.emitir()
        self.assertEqual(self.estado(),antes)

    def test_migracao_aditiva_preserva_ambiguidades_e_historico(self):
        from django.db.migrations.executor import MigrationExecutor
        antes=(self.nota.xml,self.nota.xml_autorizado,self.nota.history.count(),DocumentosSemana.history.count())
        alvos=[('fiscal','0010_ajustemetadados_capturaconsulta_programacaoconsulta_and_more'),
               ('recibos','0006_regularizacaofiscal_historicoregularizacao_and_more')]
        try:
            MigrationExecutor(connection).migrate([('fiscal','0009_empenho_recibos_e_blocos'),('recibos','0005_fonte_dos_documentos_da_semana')])
            self.assertEqual(connection.cursor().execute('SELECT COUNT(*) FROM fiscal_nota').fetchone()[0],1)
        finally:
            MigrationExecutor(connection).migrate(alvos)
        self.nota.refresh_from_db()
        self.assertEqual((self.nota.xml,self.nota.xml_autorizado,self.nota.history.count(),DocumentosSemana.history.count()),antes)
        self.assertFalse(ProgramacaoConsulta.objects.exists());self.assertFalse(self.doc.referencias_fiscais.exists())
