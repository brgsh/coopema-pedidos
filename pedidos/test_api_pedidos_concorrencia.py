"""Real file SQLite, clients/connections separated, quota rechecked at write."""
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier,local
from unittest import skipUnless
from unittest.mock import patch
from django.db import connection,connections
from django.test import Client,TransactionTestCase
from django.urls import reverse
from .tests import Base,SEGUNDA,SEGUNDA_SEGUINTE
from .models import Pedido,ItemPedido

@skipUnless(os.environ.get('COOPEMA_TESTE_CONCORRENCIA')=='1','Requer SQLite em arquivo isolado.')
class ConcorrenciaPedidosTests(TransactionTestCase):
 serialized_rollback=True
 def setUp(self):
  self.assertEqual(connection.vendor,'sqlite');self.assertNotIn('memory',str(connection.settings_dict['NAME']))
  self.assertEqual(connection.cursor().execute('PRAGMA journal_mode').fetchone()[0].lower(),'wal')
  Base.setUp(self)
 def corrida(self,momentos,quantidade='6',cancelar=None):
  clock=local();barreira=Barrier(2);clients=[Client(),Client()]
  for c in clients:c.force_login(self.user)
  def enviar(client,momento):
   try:
    clock.momento=momento;connection.ensure_connection();raw=connection.connection;barreira.wait(timeout=20)
    url=reverse('api_pedidos_detalhe',args=[cancelar]) if cancelar else reverse('api_pedidos_escola')
    dados={'acao':'cancelar','motivo':'Cancelamento concorrente fictício'} if cancelar else {'acao':'enviar',f'quantidade_{self.alface.pk}':quantidade}
    r=client.post(url,dados);return r.status_code,r.json(),id(raw)
   finally:connections.close_all()
  with patch('pedidos.prazo.agora',side_effect=lambda:getattr(clock,'momento',SEGUNDA)):
   with ThreadPoolExecutor(max_workers=2) as pool:
    fs=[pool.submit(enviar,c,m) for c,m in zip(clients,momentos)];r=[f.result(timeout=45) for f in fs]
  self.assertEqual(len({x[2] for x in r}),2)
  return r
 def test_reenvio_simultaneo_substitui_mesmo_ativo_sem_duplicar(self):
  rs=self.corrida([SEGUNDA,SEGUNDA]);self.assertEqual([r[0] for r in rs],[200,200],rs)
  self.assertEqual(len({r[1]['pedido']['id'] for r in rs}),1);self.assertEqual(Pedido.objects.count(),1)
  self.assertEqual(ItemPedido.objects.get().quantidade,6);self.assertEqual(self.cp_alface.saldo(),4)
 def test_duas_entregas_no_limite_do_mesmo_contrato(self):
  rs=self.corrida([SEGUNDA,SEGUNDA_SEGUINTE]);self.assertEqual(sorted(r[0] for r in rs),[200,422],rs)
  self.assertEqual(Pedido.objects.count(),1);self.assertEqual(self.cp_alface.consumido(),6);self.assertEqual(self.cp_alface.saldo(),4)
 def test_cancelamento_concorrente_nao_duplica_devolucao(self):
  r=self.corrida([SEGUNDA,SEGUNDA])[0];pk=r[1]['pedido']['id']
  rs=self.corrida([SEGUNDA,SEGUNDA],cancelar=pk);self.assertEqual(sorted(r[0] for r in rs),[200,422],rs)
  self.assertEqual(Pedido.objects.get().status,'cancelado');self.assertEqual(self.cp_alface.saldo(),10)
