import io
import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from openpyxl import load_workbook

from . import extrato, servicos
from .models import IdentidadeExtrato, LinhaExtrato, Movimento, OrigemLinhaExtrato
from .tests import Base

A='/api/v1/financeiro/linhas/'
I='/api/v1/financeiro/importacao/'

class EdicaoExtratoTests(Base):
    def setUp(self):
        super().setUp();self.client.force_login(self.admin)
        self.csv=f'Data;Descricao;Valor\n{self.hoje};SAIDA FICTICIA;-25,50\n'.encode()
        extrato.importar(self.banco,'FICTICIO.csv',self.csv)
        self.linha=LinhaExtrato.objects.get()

    def post(self,path,dados):
        return self.client.post(path,json.dumps(dados),content_type='application/json')

    def prever(self,**mudancas):
        self.linha.refresh_from_db()
        dados={'data':str(self.linha.data),'descricao':self.linha.descricao,'valor':str(self.linha.valor),
               'versao_linha':extrato.versao_linha(self.linha),**mudancas}
        r=self.post(A+str(self.linha.pk)+'/prever/',dados)
        self.assertEqual(r.status_code,200,r.content)
        return r.json()

    def salvar(self,plano,**ack):
        return self.post(A+str(self.linha.pk)+'/salvar/',{'token':plano['token'],**ack})

    def vincular(self,banco=False):
        if banco:
            extrato.criar_lancamento(self.linha,self.admin,self.energia)
            self.linha.refresh_from_db();return self.linha.movimento
        m=self.lancar(valor='25.50')
        r=self.post('/api/v1/financeiro/extrato/'+str(self.linha.pk)+'/conciliar/',{'movimento':m.pk})
        self.assertEqual(r.status_code,200,r.content)
        self.linha.refresh_from_db();return m

    def test_vinculo_sem_justificativa_audita_operador_linha_e_lancamento(self):
        m=self.vincular()
        h=self.linha.history.first()
        self.assertEqual(h.history_user_id,self.admin.pk)
        self.assertEqual(h.movimento_id,m.pk)
        self.assertIn(str(m.pk),h.history_change_reason)
        self.assertTrue(h.history_date)

    def test_edicao_pendente_preserva_origem_identidade_reimportacao_e_reenvio(self):
        ident=self.linha.id_externo
        p=self.prever(valor='-26.51',descricao='SAIDA CORRIGIDA FICTICIA')
        self.assertFalse(p['desconciliar'])
        self.assertEqual(self.salvar(p).status_code,200)
        self.linha.refresh_from_db()
        self.assertEqual(self.linha.id_externo,ident)
        self.assertEqual(self.linha.valor,Decimal('-26.51'))
        origem=OrigemLinhaExtrato.objects.get(linha=self.linha)
        self.assertEqual(origem.descricao,'SAIDA FICTICIA')
        self.assertEqual(origem.valor,Decimal('-25.50'))
        self.assertEqual(extrato.importar(self.banco,'FICTICIO.csv',self.csv),(0,1))
        history=self.linha.history.count()
        self.assertTrue(self.salvar(p).json()['repetida'])
        self.assertEqual(self.linha.history.count(),history)

    def test_descricao_compativel_preserva_vinculo_baixa_e_saldo(self):
        m=self.vincular();hist=m.history.count();saldo=servicos.saldo_da_conta(self.banco)
        p=self.prever(descricao='DESCRICAO CONFERIDA FICTICIA')
        self.assertFalse(p['desconciliar'])
        self.assertEqual(self.salvar(p).status_code,200)
        self.linha.refresh_from_db();m.refresh_from_db()
        self.assertEqual(self.linha.movimento_id,m.pk)
        self.assertEqual(m.history.count(),hist)
        self.assertTrue(m.pago())
        self.assertEqual(servicos.saldo_da_conta(self.banco),saldo)

    def test_valor_incompativel_exige_confirmacao_e_desfaz_pela_regra_nativa(self):
        m=self.vincular()
        p=self.prever(valor='-30.50')
        self.assertTrue(p['desconciliar'])
        self.assertEqual(p['saldos_contas'][0]['antes'],'974.50')
        self.assertEqual(p['saldos_contas'][0]['depois'],'1000.00')
        self.assertEqual(self.salvar(p).status_code,422)
        self.assertEqual(self.salvar(p,confirmar_desconciliacao=True).status_code,200)
        self.linha.refresh_from_db();m.refresh_from_db()
        self.assertIsNone(self.linha.movimento_id)
        self.assertFalse(m.pago());self.assertFalse(m.cancelado)
        self.assertEqual(servicos.saldo_da_conta(self.banco),Decimal('1000'))

    def test_data_incompativel_tambem_exige_reabertura(self):
        self.vincular()
        p=self.prever(data=str(self.hoje+timedelta(days=1)))
        self.assertTrue(p['desconciliar'])
        self.assertEqual(self.salvar(p,confirmar_desconciliacao=True).status_code,200)
        self.linha.refresh_from_db();self.assertIsNone(self.linha.movimento_id)

    def test_origem_banco_estorna_e_cancela_conforme_servico_existente(self):
        m=self.vincular(banco=True)
        p=self.prever(valor='-27.50')
        self.assertTrue(p['cancelar_origem_banco'])
        self.assertEqual(self.salvar(p,confirmar_desconciliacao=True).status_code,200)
        m.refresh_from_db();self.assertTrue(m.cancelado);self.assertFalse(m.pago())
        self.assertGreaterEqual(m.history.count(),3)

    def test_concorrencia_versao_antiga_e_vinculo_nao_sobrescrevem_valores(self):
        versao=extrato.versao_linha(self.linha)
        p=self.prever(descricao='PRIMEIRA EDICAO FICTICIA')
        outro=self.prever(descricao='SEGUNDA EDICAO FICTICIA')
        self.assertEqual(self.salvar(p).status_code,200)
        self.assertEqual(self.salvar(outro).status_code,422)
        m=self.lancar(valor='25.50')
        with self.assertRaises(ValidationError):extrato.conciliar(self.linha,m,self.admin,versao=versao)
        stale=LinhaExtrato.objects.get(pk=self.linha.pk)
        novo=self.prever(data=str(self.hoje-timedelta(days=1)))
        self.assertEqual(self.salvar(novo).status_code,200)
        extrato.conciliar(stale,m,self.admin)
        stale.refresh_from_db();m.refresh_from_db()
        self.assertEqual(stale.descricao,'PRIMEIRA EDICAO FICTICIA')
        self.assertEqual(m.data_pagamento,self.hoje-timedelta(days=1))

    def test_falha_apos_desfazer_reverte_linha_lancamento_origem_e_historico(self):
        m=self.vincular();p=self.prever(valor='-29.50')
        h=self.linha.history.count();mh=m.history.count();original=LinhaExtrato.save
        def falhar(obj,*a,**kw):
            if getattr(obj,'_change_reason','').startswith('edição de linha bancária'):raise ValidationError('Falha sintética')
            return original(obj,*a,**kw)
        with patch.object(LinhaExtrato,'save',falhar):
            self.assertEqual(self.salvar(p,confirmar_desconciliacao=True).status_code,422)
        self.linha.refresh_from_db();m.refresh_from_db()
        self.assertEqual(self.linha.movimento_id,m.pk)
        self.assertTrue(m.pago())
        self.assertEqual(self.linha.history.count(),h);self.assertEqual(m.history.count(),mh)
        self.assertFalse(OrigemLinhaExtrato.objects.exists())

    def test_duplicidade_exige_conferencia_sem_mesclar_linhas_legitimas(self):
        extrato.importar(self.banco,'OUTRO.csv',f'Data;Descricao;Valor\n{self.hoje};OUTRA FICTICIA;-25,50\n'.encode())
        p=self.prever(descricao='OUTRA FICTICIA')
        self.assertEqual(len(p['duplicadas']),1)
        self.assertEqual(self.salvar(p).status_code,422)
        self.assertEqual(self.salvar(p,duplicidade_conferida=True).status_code,200)
        self.assertEqual(LinhaExtrato.objects.count(),2)

    def test_wizard_reimporta_apos_edicao_sem_reverter_correcao(self):
        p=self.prever(valor='-30.00');self.assertEqual(self.salvar(p).status_code,200)
        r=self.client.post(I+'criar/',{'conta':self.banco.pk,'arquivo':SimpleUploadedFile('FICTICIO.csv',self.csv)})
        self.assertEqual(r.status_code,200,r.content)
        lote=r.json();row=next(x for x in lote['linhas'] if x['classe']=='movimento')
        self.assertEqual(row['situacao'],'ambigua')
        cfg={**lote['configuracao'],'conferencia_conta':'Conta sintética conferida','decisoes':{str(row['numero']):{'duplicidade':'existente','linha_id':self.linha.pk,'motivo':'Correspondência conferida após edição'}}}
        r=self.post(I+lote['id']+'/revisar/',{'revisao':lote['revisao'],'configuracao':cfg});self.assertEqual(r.status_code,200,r.content)
        r=self.post(I+lote['id']+'/confirmar/',{'revisao':r.json()['revisao']});self.assertEqual(r.status_code,200,r.content)
        self.linha.refresh_from_db();self.assertEqual(self.linha.valor,Decimal('-30.00'));self.assertEqual(LinhaExtrato.objects.count(),1)

    def test_permissoes_csrf_token_invalido_e_reutilizacao_entre_usuarios(self):
        p=self.prever(descricao='CONFERIDA FICTICIA')
        outro=self._equipe('outro-tesoureiro','tesoureiro');self.client.force_login(outro)
        self.assertEqual(self.salvar(p).status_code,422)
        self.client.force_login(self.administrativo)
        self.assertEqual(self.salvar(p).status_code,403)
        self.client.force_login(self._equipe('conselho-consulta','conselho_fiscal'))
        self.assertEqual(self.client.get(A+str(self.linha.pk)+'/').status_code,200)
        self.assertEqual(self.salvar(p).status_code,403)
        csrf=Client(enforce_csrf_checks=True);csrf.force_login(self.admin)
        self.assertEqual(csrf.post(A+str(self.linha.pk)+'/salvar/',{'token':p['token']}).status_code,403)
        self.client.force_login(self.admin)
        self.assertEqual(self.post(A+str(self.linha.pk)+'/salvar/',{'token':{}}).status_code,422)

    def test_unico_envio_conteudo_e_referencia_textual(self):
        r=self.client.post(I+'criar/',{'conta':self.banco.pk,'arquivo':[SimpleUploadedFile('a.csv',self.csv),SimpleUploadedFile('b.csv',self.csv)]})
        self.assertEqual(r.status_code,422)
        r=self.client.post(I+'criar/',{'conta':self.banco.pk,'arquivo':SimpleUploadedFile('nome-sem-extensao',self.csv),'referencia_origem':'REFERENCIA TEXTUAL FICTICIA'})
        self.assertEqual(r.status_code,200,r.content)
        self.assertEqual(r.json()['formato'],'csv');self.assertEqual(r.json()['configuracao']['referencia_origem'],'REFERENCIA TEXTUAL FICTICIA')
        from .importacao_extrato import modelo_excel
        r=self.client.post(I+'criar/',{'conta':self.banco.pk,'arquivo':SimpleUploadedFile('extensao-incorreta.pdf',modelo_excel())})
        self.assertEqual(r.status_code,200,r.content);self.assertEqual(r.json()['formato'],'xlsx')


from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from django.contrib.auth.models import User
from django.db import connection, connections
from django.test import TransactionTestCase
from django.utils import timezone
from .models import Conta

class EdicaoConcorrenciaTests(TransactionTestCase):
    def setUp(self):
        self.assertNotIn('memory',str(connection.settings_dict['NAME']))
        self.user=User.objects.create_user('gestor-edicao-concorrente',password='x',is_staff=True,is_superuser=True)
        self.conta=Conta.objects.create(nome='CONTA CONCORRENTE FICTICIA')
        raw=f'Data;Descricao;Valor\n{timezone.localdate()};SAIDA CONCORRENTE FICTICIA;-9,99\n'.encode()
        extrato.importar(self.conta,'FICTICIO.csv',raw)
        self.linha=LinhaExtrato.objects.get()
        self.clientes=[Client(),Client()]
        for c in self.clientes:c.force_login(self.user)

    def plano(self,descricao):
        r=self.clientes[0].post(A+str(self.linha.pk)+'/prever/',json.dumps({'versao_linha':extrato.versao_linha(self.linha),'data':str(self.linha.data),'descricao':descricao,'valor':str(self.linha.valor)}),content_type='application/json')
        self.assertEqual(r.status_code,200,r.content);return r.json()

    def correr(self,requisicoes):
        barrier=Barrier(2)
        def call(i):
            try:
                barrier.wait(timeout=20)
                path,dados=requisicoes[i]
                r=self.clientes[i].post(path,json.dumps(dados),content_type='application/json')
                return r.status_code,r.json()
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:return list(pool.map(call,range(2)))

    def test_edicoes_concorrentes_e_repeticao_da_mesma_confirmacao(self):
        p=self.plano('EDICAO A FICTICIA');q=self.plano('EDICAO B FICTICIA')
        path=A+str(self.linha.pk)+'/salvar/'
        r=self.correr([(path,{'token':p['token']}),(path,{'token':q['token']})])
        self.assertEqual(sorted(x[0] for x in r),[200,422])
        self.assertEqual(self.linha.history.count(),2);self.assertEqual(OrigemLinhaExtrato.objects.count(),1)
        self.linha.refresh_from_db()
        p=self.plano('REENVIO CONFIRMADO FICTICIO')
        r=self.correr([(path,{'token':p['token']}),(path,{'token':p['token']})])
        self.assertEqual([x[0] for x in r],[200,200]);self.assertEqual(r[0][1]['edicao'],r[1][1]['edicao'])
        self.assertEqual(self.linha.history.count(),3)

    def test_edicao_e_vinculo_concorrentes_preservam_versao(self):
        from .models import Categoria
        m=servicos.lancar(Movimento(tipo='despesa',descricao='MOVIMENTO CONCORRENTE FICTICIO',valor=Decimal('9.99'),categoria=Categoria.objects.get(chave='energia'),data=timezone.localdate()),self.user)[0]
        versao=extrato.versao_linha(self.linha);p=self.plano('EDICAO CONCORRENTE COM VINCULO')
        r=self.correr([(A+str(self.linha.pk)+'/salvar/',{'token':p['token']}),('/api/v1/financeiro/extrato/'+str(self.linha.pk)+'/conciliar/',{'movimento':m.pk,'versao_linha':versao})])
        self.assertEqual(sorted(x[0] for x in r),[200,422])
        self.linha.refresh_from_db();m.refresh_from_db()
        self.assertEqual(self.linha.movimento_id is not None,m.pago())
        self.assertEqual(self.linha.history.count(),2)
