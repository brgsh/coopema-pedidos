"""Real file-backed SQLite, WAL and two independent connections for each race."""
import os
from unittest import skipUnless
from django.test import TransactionTestCase
from pedidos.test_concorrencia_lote05 import Corrida
from pedidos.api_campo import versao
from .tests import Base
from .models import Servico,OrdemServico
from fornecimentos.models import Lancamento
@skipUnless(os.environ.get('COOPEMA_TESTE_CONCORRENCIA')=='1','Exige SQLite em arquivo e conexões distintas.')
class TratorConcorrencia(Corrida,TransactionTestCase):
 serialized_rollback=True
 _cooperado=Base._cooperado;pedir=Base.pedir;agendado=Base.agendado;vistoriar=Base.vistoriar;etapa=Base.etapa;fazer=Base.fazer;executado=Base.executado
 def setUp(self):Base.setUp(self)
 def test_solicitacoes_simultaneas_protocolos_sequenciais_unicos(self):
  d={'cooperado':self.ana.pk,'tipo':self.lavracao.pk,'propriedade':self.sitio.pk,'talhao':self.talhao.pk,'area_estimada':'1','data_desejada':str(self.hoje),'hora_desejada':'09:00','prioridade':'normal'};u='/api/v1/trator/trator/servicos/novo/';self.assertEqual(self.correr([(u,d),(u,d)]),[200,200]);self.assertEqual(list(Servico.objects.order_by('numero').values_list('numero',flat=True)),[1,2])
 def test_agendamento_mesma_versao_uma_os_e_uma_alteracao(self):
  s=self.pedir();d={'acao':'agendar','versao':s.history.first().history_id,'agenda-data':str(self.hoje),'agenda-hora':'09:00','agenda-trator':self.trator.pk,'agenda-implemento':self.grade.pk,'agenda-operador':self.operador.pk};u=f'/api/v1/trator/trator/servicos/{s.pk}/';self.assertEqual(self.correr([(u,d),(u,d)]),[200,422]);self.assertEqual(OrdemServico.objects.count(),1)
 def test_conferencia_concorrente_um_desconto(self):
  s=self.executado();d={'acao':'conferir','versao':s.history.first().history_id,'conferir-horas_cobradas':'3.5','conferir-taxa_deslocamento':'40','conferir-cobranca':'extrato','conferir-motivo':'FICTICIO'};u=f'/api/v1/trator/trator/servicos/{s.pk}/';self.assertEqual(self.correr([(u,d),(u,d)]),[200,422]);self.assertEqual(Lancamento.objects.count(),1);s.refresh_from_db();self.assertEqual(s.valor_total(),565)
 def test_manutencoes_mesma_versao_uma_gravacao(self):
  e=self.trator;d={'versao':versao(e),'tipo':'corretiva','inicio':str(self.hoje),'descricao':'FICTICIO','horimetro':'1200','custo':'10'};u=f'/api/v1/trator/trator/equipamentos/{e.pk}/';self.assertEqual(self.correr([(u,d),(u,d)]),[200,422]);self.assertEqual(e.manutencoes.count(),1)
