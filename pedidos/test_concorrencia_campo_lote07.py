"""Canonical offline receive endpoints racing with the same/independent UUIDs."""
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless
from django.db import connection,connections
from django.test import TransactionTestCase,Client
from pedidos.offline_testutils import login_offline
from caderno.tests import Base as CBase
from trator.tests import Base as TBase,foto
from caderno.models import Ocorrencia,Colheita
from trator.models import Registro
class Recebimento:
 def disputar(self,user,url,dados):
  self.assertNotIn('memory',str(connection.settings_dict['NAME']));self.assertEqual(connection.cursor().execute('PRAGMA journal_mode').fetchone()[0].lower(),'wal');barreira=Barrier(2);clientes=[Client(),Client()]
  for c in clientes:login_offline(c,user)
  def executar(par):
   c,i=par
   try:
    connection.ensure_connection();identidade=id(connection.connection);barreira.wait(timeout=20);r=c.post(url,dados(i));return r.status_code,identidade,r.content[:300]
   finally:connections.close_all()
  with ThreadPoolExecutor(max_workers=2) as pool:r=list(pool.map(executar,zip(clientes,range(2))))
  self.assertEqual(len({x[1] for x in r}),2);self.assertEqual([x[0] for x in r],[200,200],r)
@skipUnless(os.environ.get('COOPEMA_TESTE_CONCORRENCIA')=='1','SQLite em arquivo obrigatório.')
class CadernoRecebimento(Recebimento,TransactionTestCase):
 serialized_rollback=True
 _cooperado=CBase._cooperado;compromisso=CBase.compromisso;plantado=CBase.plantado
 def setUp(self):CBase.setUp(self)
 def test_uuid_ocorrencia_concorrente_uma_autoria(self):
  ci,_=self.compromisso();self.disputar(self.ana.user,'/portal/caderno/campo/enviar/',lambda i:{'acao':'ocorrencia','ciclo':ci.pk,'chave':'UUID-F07-UNICO','ocorrencia-data':str(self.hoje),'ocorrencia-tipo':'outro','ocorrencia-descricao':'FICTICIO'});self.assertEqual(Ocorrencia.objects.count(),1);self.assertEqual(Ocorrencia.objects.get().registrado_por,self.ana.user)
 def test_colheitas_independentes_codigo_sequencial_sem_colisao(self):
  ci=self.plantado();self.disputar(self.ana.user,'/portal/caderno/campo/enviar/',lambda i:{'acao':'colheita','ciclo':ci.pk,'chave':'UUID-F07-'+str(i),'colheita-data':str(self.hoje),'colheita-quantidade':'5','colheita-destino':'COOPEMA FICTICIO'});self.assertEqual(Colheita.objects.count(),2);self.assertEqual(len(set(Colheita.objects.values_list('lote',flat=True))),2)
@skipUnless(os.environ.get('COOPEMA_TESTE_CONCORRENCIA')=='1','SQLite em arquivo obrigatório.')
class TratorRecebimento(Recebimento,TransactionTestCase):
 serialized_rollback=True
 _cooperado=TBase._cooperado;pedir=TBase.pedir;agendado=TBase.agendado;vistoriar=TBase.vistoriar
 def setUp(self):TBase.setUp(self)
 def test_uuid_saida_concorrente_um_registro_uma_transicao(self):
  s=self.agendado()
  for e in (self.trator,self.grade):self.vistoriar(e)
  self.disputar(self.operador,f'/trator/servicos/{s.pk}/executar/enviar/',lambda i:{'chave':'UUID-SAIDA-F07','dia':'1','etapa':'saida','horimetro':'1200','latitude':'-29.9','longitude':'-50.9','foto_trator':foto()});self.assertEqual(Registro.objects.count(),1);self.assertEqual(Registro.objects.get().usuario,self.operador)
