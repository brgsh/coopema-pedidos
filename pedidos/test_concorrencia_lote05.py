"""File SQLite/WAL and simultaneous HTTP clients with distinct connections."""
import os,json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch
from django.db import connection,connections
from django.test import TransactionTestCase,Client
from django.core.files.uploadedfile import SimpleUploadedFile
from fiscal.tests import Base as FiscalBase
from fiscal.models import Nota,Configuracao
from financeiro.tests import Base as FinanceiroBase
from financeiro.models import Movimento,LinhaExtrato
from financeiro import extrato
from financeiro.test_api_lote05 import CSV
class Corrida:
 def correr(self,requests):
  self.assertNotIn('memory',str(connection.settings_dict['NAME']));self.assertEqual(connection.cursor().execute('pragma journal_mode').fetchone()[0].lower(),'wal');barrier=Barrier(2);clients=[Client(),Client()]
  for c in clients:c.force_login(self.admin)
  def run(c,r):
   try:
    connection.ensure_connection();raw=id(connection.connection);barrier.wait(timeout=20);url,data=r
    if callable(data):res=c.post(url,data())
    else:res=c.post(url,data=json.dumps(data),content_type='application/json')
    return res.status_code,raw,res.content[:300]
   finally:connections.close_all()
  with ThreadPoolExecutor(max_workers=2) as pool:rs=list(pool.map(lambda pair:run(*pair),zip(clients,requests)))
  self.assertEqual(len({r[1] for r in rs}),2);return sorted(r[0] for r in rs)
@skipUnless(os.environ.get('COOPEMA_TESTE_CONCORRENCIA')=='1','Exige SQLite em arquivo e conexões distintas.')
class FiscalConcorrenciaTests(Corrida,TransactionTestCase):
 serialized_rollback=True
 nota=FiscalBase.nota
 def setUp(self):FiscalBase.setUp(self)
 def test_preparacao_simultanea_uma_reserva_numero(self):
  n=self.nota();before=Configuracao.atual().proximo_numero;url=f'/api/v1/fiscal/notas/{n.pk}/'
  with patch('fiscal.nfe.carregar_certificado',return_value=self.certificado):self.assertEqual(self.correr([(url,{'acao':'preparar'}),(url,{'acao':'preparar'})]),[200,422])
  n.refresh_from_db();self.assertEqual(n.status,Nota.PRONTA);self.assertEqual(Configuracao.atual().proximo_numero,before+1)
 def test_duas_criacoes_mantem_unica_pendente(self):
  url='/api/v1/fiscal/notas/nova/?tipo=1';d={'tipo':'1','regra':self.venda.pk,'participante':self.escola.pk};self.assertEqual(self.correr([(url,d),(url,d)]),[200,422]);self.assertEqual(Nota.objects.count(),1)
@skipUnless(os.environ.get('COOPEMA_TESTE_CONCORRENCIA')=='1','Exige SQLite em arquivo e conexões distintas.')
class FinanceiroConcorrenciaTests(Corrida,TransactionTestCase):
 serialized_rollback=True
 _equipe=FinanceiroBase._equipe
 lancar=FinanceiroBase.lancar
 def setUp(self):FinanceiroBase.setUp(self)
 def test_importacoes_simultaneas_mesmas_linhas_sem_duplicar(self):
  url='/api/v1/financeiro/extrato/'
  def data():return {'conta':self.banco.pk,'arquivo':SimpleUploadedFile('FICTICIO.csv',CSV)}
  self.assertEqual(self.correr([(url,data),(url,data)]),[200,200]);self.assertEqual(LinhaExtrato.objects.count(),2)
 def test_disputa_mesma_linha_confere_baixa_e_historico(self):
  extrato.importar(self.banco,'FICTICIO.csv',CSV);m=self.lancar(valor='25.50');l=LinhaExtrato.objects.get(valor='-25.50');url=f'/api/v1/financeiro/extrato/{l.pk}/conciliar/';d={'movimento':m.pk}
  self.assertEqual(self.correr([(url,d),(url,d)]),[200,422]);l.refresh_from_db();m.refresh_from_db();self.assertEqual(l.movimento_id,m.pk);self.assertTrue(m.pago());self.assertEqual(l.history.count(),2)
 def test_repasses_simultaneos_vinculo_unico(self):
  from fornecimentos.models import Lancamento
  from cooperados.models import Cooperado
  co=Cooperado.objects.create(nome='COOPERADO F05 FICTICIO',cpf='12345678909');l=Lancamento.objects.create(cooperado=co,data=self.hoje,tipo='repasse',valor=10,descricao='F05 FICTICIO',criado_por=self.admin)
  url='/api/v1/financeiro/repasses/';d={'conta':self.banco.pk};self.assertEqual(self.correr([(url,d),(url,d)]),[200,200]);self.assertEqual(Movimento.objects.filter(origem='extrato',origem_id=l.pk).count(),1)
