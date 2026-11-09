"""SQLite file/WAL, distinct connections and a real barrier before every race."""
import os
from datetime import date
from unittest import skipUnless
from django.test import TransactionTestCase
from django.contrib.auth.models import User
from django.utils import timezone
from pedidos.models import MembroEquipe
from pedidos.test_concorrencia_lote05 import Corrida
from cooperados.models import Cooperado,LancamentoCapital as L,ParcelaCapital,Admissao,Setor
from cooperados import capital,associados
from assembleias.models import Encontro
from financeiro.models import Conta,Movimento

@skipUnless(os.environ.get('COOPEMA_TESTE_CONCORRENCIA')=='1','Exige SQLite em arquivo e conexões distintas.')
class GovernancaConcorrencia(Corrida,TransactionTestCase):
 serialized_rollback=True
 def setUp(self):
  self.admin=User.objects.create_user('conc06',password='x',is_staff=True);MembroEquipe.objects.create(user=self.admin,perfil='administrador');self.hoje=timezone.localdate();self.conta=Conta.objects.create(nome='FICTICIA',data_saldo=date(2025,1,1));self.a=Cooperado.objects.create(nome='A FICTICIO');self.b=Cooperado.objects.create(nome='B FICTICIO');self.ago=Encontro.objects.create(tipo='ago',status='realizada',data=date(2026,3,1),criado_por=self.admin)
 def test_disputa_recebimento_parcela_um_evento_um_movimento(self):
  capital.subscrever(self.a,self.admin,data=self.hoje);p=self.a.parcelas_capital.first();u=f'/api/v1/cooperados/capital/parcelas/{p.pk}/receber/';d={'data':str(self.hoje),'conta':self.conta.pk};self.assertEqual(self.correr([(u,d),(u,d)]),[200,422]);self.assertEqual(L.objects.filter(tipo=L.INTEGRALIZACAO).count(),1);self.assertEqual(Movimento.objects.count(),1)
 def off(self):
  self.a.situacao='desligado';self.a.desligamento=date(2025,1,1);self.a.save();L.objects.create(cooperado=self.a,tipo=L.INTEGRALIZACAO,valor=150,data=date(2025,1,1),criado_por=self.admin)
 def test_disputa_mesmo_saldo_restitui_so_uma_vez(self):
  self.off();u=f'/api/v1/cooperados/capital/{self.a.pk}/restituir/';d={'data':str(self.hoje),'conta':self.conta.pk,'encontro':self.ago.pk,'valor':'150.00'};self.assertEqual(self.correr([(u,d),(u,d)]),[200,422]);self.assertEqual(capital.integralizado(self.a),0);self.assertEqual(Movimento.objects.count(),1)
 def test_programacao_concorrente_reserva_unica(self):
  self.off();u=f'/api/v1/cooperados/capital/{self.a.pk}/programar/';d={'encontro':self.ago.pk,'parcelas':3,'vencimento':'2026-03-02'};self.assertEqual(self.correr([(u,d),(u,d)]),[200,422]);self.assertEqual(ParcelaCapital.objects.filter(devolucao=True).count(),3);self.assertEqual(Movimento.objects.count(),0)
 def test_pagamento_restituicao_parcela_unico(self):
  self.off();capital.programar_restituicao(self.a,self.admin,encontro=self.ago,parcelas=2,primeiro_vencimento=date(2026,3,2));p=self.a.parcelas_capital.first();u=f'/api/v1/cooperados/capital/parcelas/{p.pk}/pagar-restituicao/';d={'data':str(self.hoje),'conta':self.conta.pk};self.assertEqual(self.correr([(u,d),(u,d)]),[200,422]);self.assertEqual(capital.integralizado(self.a),75);self.assertEqual(Movimento.objects.count(),1)
 def test_transferencia_concorrente_nao_gasta_mesma_quota(self):
  L.objects.create(cooperado=self.a,tipo=L.SUBSCRICAO,valor=150,quotas=1,data=self.hoje,criado_por=self.admin);L.objects.create(cooperado=self.a,tipo=L.INTEGRALIZACAO,valor=150,data=self.hoje,criado_por=self.admin)
  for nome in ('C FICTICIO','D FICTICIO'):
   co=Cooperado.objects.create(nome=nome);L.objects.create(cooperado=co,tipo=L.SUBSCRICAO,valor=450,quotas=3,data=self.hoje,criado_por=self.admin)
  u=f'/api/v1/cooperados/capital/{self.a.pk}/transferir/';d={'para':self.b.pk,'quotas':1,'data':str(self.hoje),'termo':'TERMO FICTICIO'};self.assertEqual(self.correr([(u,d),(u,d)]),[200,422]);self.assertEqual(capital.quotas_do_associado(self.a),0);self.assertEqual(capital.quotas_do_associado(self.b),1);self.assertEqual(L.objects.filter(tipo=L.SAIDA).count(),1);self.assertEqual(Movimento.objects.count(),0)
 def test_chamada_concorrente_uma_por_assembleia(self):
  u='/api/v1/cooperados/capital/chamada/';d={'encontro':self.ago.pk,'quotas':1,'parcelas':2,'vencimento':str(self.hoje)};self.assertEqual(self.correr([(u,d),(u,d)]),[200,422]);self.assertEqual(L.objects.filter(tipo=L.SUBSCRICAO,encontro=self.ago).count(),2);self.assertEqual(ParcelaCapital.objects.count(),4)
 def test_aprovacao_concorrente_admissao_matricula_e_vinculo_unicos(self):
  s=Setor.objects.create(nome='FICTICIO',coordenador=self.a);s.auxiliares.add(self.b);a=associados.proposta(Admissao(nome='NOVO FICTICIO',cpf='52998224725',nascimento=date(1990,1,1),municipio='Gravataí',caf_numero='CAF-FICTICIA',setor=s,proposta_em=date(2026,1,1)),self.admin);associados.referendar(a,self.admin,coordenador_1=self.a,coordenador_2=self.b,data=date(2026,1,1));u=f'/api/v1/cooperados/admissoes/{a.pk}/aprovar/';d={'encontro':self.ago.pk};self.assertEqual(self.correr([(u,d),(u,d)]),[200,422]);self.assertEqual(Cooperado.objects.filter(cpf=a.cpf).count(),1);self.assertEqual(ParcelaCapital.objects.count(),10)
 def test_acesso_concorrente_um_usuario_por_cooperado(self):
  u=f'/api/v1/cooperados/cooperados/{self.a.pk}/criar-acesso/';self.assertEqual(self.correr([(u,{}),(u,{})]),[200,422]);self.a.refresh_from_db();self.assertEqual(User.objects.exclude(pk=self.admin.pk).count(),1);self.assertIsNotNone(self.a.user_id)
