"""SQLite WAL file: competing previews/limits/responses on separate connections."""
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless
from django.db import connection,connections
from django.test import Client,TransactionTestCase
from django.urls import reverse
from decimal import Decimal as D
from datetime import date
from .tests import Base,ENTREGA
from . import preparacao,servicos as s
from .models import Compromisso,Fornecimento,Comprador,Empenho,RegraLimite

@skipUnless(os.environ.get('COOPEMA_TESTE_CONCORRENCIA')=='1','SQLite em arquivo e conexões distintas necessários.')
class ConcorrenciaLote04Tests(TransactionTestCase):
 serialized_rollback=True
 _cooperado=Base._cooperado
 def setUp(self):
  self.assertNotIn('memory',str(connection.settings_dict['NAME']));self.assertEqual(connection.cursor().execute('PRAGMA journal_mode').fetchone()[0].lower(),'wal');Base.setUp(self)
  for c in (self.ana,self.beto):Compromisso.objects.create(cooperado=c,produto=self.alface,programa=self.pnae)
  co=Comprador.objects.create(nome='COMPRADOR FICTICIO',programa=self.pnae);emp=Empenho.objects.create(comprador=co,numero='FICTICIO',inicio=ENTREGA,fim=ENTREGA,criado_por=self.admin);s.salvar_cronograma(emp,{(ENTREGA,self.alface.pk):D(10)})
 def correr(self,user,envios):
  barrier=Barrier(2);cs=[Client(),Client()]
  for c in cs:c.force_login(user)
  def run(c,item):
   try:
    connection.ensure_connection();raw=connection.connection;barrier.wait(timeout=20);r=c.post(*item);return r.status_code,r.json(),id(raw)
   finally:connections.close_all()
  with ThreadPoolExecutor(max_workers=2) as pool:
   fs=[pool.submit(run,c,i) for c,i in zip(cs,envios)];out=[f.result(timeout=45) for f in fs]
  self.assertEqual(len({r[2] for r in out}),2);return out
 def test_rateio_simultaneo_mesma_previa_aplica_uma_vez(self):
  t=preparacao.emitir(ENTREGA,self.pnae,self.admin);url=reverse('api_fornecimentos_distribuir')+f'?programa={self.pnae.pk}&entrega={ENTREGA}'
  data={'acao':'aplicar','preparacao':t,f'q_{self.alface.pk}_{self.ana.pk}':'5',f'q_{self.alface.pk}_{self.beto.pk}':'5'}
  rs=self.correr(self.admin,[(url,data),(url,data)]);self.assertEqual(sorted(r[0] for r in rs),[200,422],rs);self.assertEqual(Fornecimento.objects.count(),2);self.assertEqual(s.demanda_da_entrega(ENTREGA,self.pnae)[0]['falta'],0)
 def test_duas_atribuicoes_disputam_limite_anual(self):
  RegraLimite.objects.create(programa=self.pnae,exercicio=2026,limite=20,bloquear=True);env=[]
  for dia in (ENTREGA,date(2026,11,2)):
   t=preparacao.emitir(dia,self.pnae,self.admin);url=reverse('api_fornecimentos_distribuir')+f'?programa={self.pnae.pk}&entrega={dia}'
   env.append((url,{'acao':'atribuir','preparacao':t,'cooperado':self.ana.pk,'produto':self.alface.pk,'programa':self.pnae.pk,'data_entrega':str(dia),'quantidade':'6','origem':'avulsa'}))
  rs=self.correr(self.admin,env);self.assertEqual(sorted(r[0] for r in rs),[200,422],rs);self.assertEqual(Fornecimento.objects.count(),1);self.assertEqual(s.apurar(self.ana.unidade_principal(),RegraLimite.objects.get())['comprometido'],18)
 def test_duas_respostas_nao_sobrescrevem_confirmacao(self):
  f,_=s.atribuir(cooperado=self.ana,produto=self.alface,programa=self.pnae,data_entrega=ENTREGA,quantidade=D(5),usuario=self.admin)
  url=reverse('api_fornecimentos_detalhe',args=[f.pk]);rs=self.correr(self.ana.user,[(url,{'acao':'confirmar'}),(url,{'acao':'recusar','motivo':'Recusa concorrente inteiramente fictícia'})])
  self.assertEqual(sorted(r[0] for r in rs),[200,422],rs);f.refresh_from_db();self.assertIn(f.status,('confirmado','recusado'));self.assertEqual(f.history.count(),2)
