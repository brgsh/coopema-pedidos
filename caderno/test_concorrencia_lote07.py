"""Concurrent cycle transitions and harvest identifiers on SQLite file/WAL."""
import os
from unittest import skipUnless
from django.test import TransactionTestCase
from pedidos.test_concorrencia_lote05 import Corrida
from .tests import Base
from .models import Colheita,Ciclo
@skipUnless(os.environ.get('COOPEMA_TESTE_CONCORRENCIA')=='1','Exige SQLite em arquivo e conexões distintas.')
class CadernoConcorrencia(Corrida,TransactionTestCase):
 serialized_rollback=True
 _cooperado=Base._cooperado;compromisso=Base.compromisso;plantado=Base.plantado;daqui=Base.daqui
 def setUp(self):Base.setUp(self)
 def test_plantio_mesma_versao_grava_uma_transicao(self):
  ci,_=self.compromisso();d={'versao':ci.history.first().history_id,'acao':'plantio','plantio-data':str(self.hoje),'plantio-forma':'muda','plantio-origem_material':'FICTICIO','plantio-area':'0.5'};u=f'/api/v1/caderno/caderno/ciclos/{ci.pk}/';self.assertEqual(self.correr([(u,d),(u,d)]),[200,422]);ci.refresh_from_db();self.assertEqual(ci.plantio,self.hoje)
 def test_colheita_mesma_versao_primeira_transicao_nao_duplica(self):
  ci=self.plantado();d={'versao':ci.history.first().history_id,'acao':'colheita','colheita-data':str(self.hoje),'colheita-quantidade':'5','colheita-destino':'COOPEMA FICTICIO'};u=f'/api/v1/caderno/caderno/ciclos/{ci.pk}/';self.assertEqual(self.correr([(u,d),(u,d)]),[200,422]);self.assertEqual(Colheita.objects.count(),1)
 def test_reprogramacoes_mesma_versao_nao_sobrescrevem_historico(self):
  ci,_=self.compromisso();d={'versao':ci.history.first().history_id,'acao':'reprogramar','data':self.daqui(5),'motivo':'FICTICIO'};u=f'/api/v1/caderno/caderno/ciclos/{ci.pk}/';self.assertEqual(self.correr([(u,d),(u,d)]),[200,422]);ci.refresh_from_db();self.assertEqual(ci.plantio_previsto.isoformat(),self.daqui(5))
