"""Native validations and privacy through the new authenticated task contract."""
import json
from datetime import timedelta
from unittest.mock import patch
from django.test import Client
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.exceptions import ValidationError
from .tests import Base,D
from .models import Ciclo,Colheita,Ocorrencia,NotaInsumo
from . import servicos
class CadernoAPI(Base):
 def setUp(self):super().setUp();self.client.force_login(self.rt_user)
 def url(self,p):return '/api/v1/caderno/'+p
 def post(self,p,d):return self.client.post(self.url(p),json.dumps(d),content_type='application/json')
 def token(self,ci):return ci.history.first().history_id
 def test_rotas_nao_escapam_modulo_e_envios_exigem_caminho_canonico(self):
  for p in ('admin/','financeiro/','trator/','portal/caderno/campo/enviar/'):self.assertEqual(self.client.get(self.url(p)).status_code,404)
 def test_tecnico_nao_recebe_cpf_nem_arquivos_do_cadastro(self):
  ci,_=self.compromisso();self.ana.cpf='52998224725';self.ana.save();r=self.client.get(self.url(f'caderno/ciclos/{ci.pk}/'));self.assertEqual(r.status_code,200);self.assertNotIn('52998224725',r.content.decode());self.assertEqual(self.client.get('/api/v1/trator/trator/').status_code,403)
  unidade=self.ana.unidades.get();unidade.caf_numero='CAF-F07-FICTICIA';unidade.save();r=self.client.get(self.url(f'caderno/cooperados/{self.ana.pk}/'));self.assertEqual(r.json()['dados']['unidades'][0]['caf_numero'],'CAF-F07-FICTICIA');self.assertTrue(r.json()['dados']['unidades'][0]['propriedades']);self.assertNotIn('52998224725',r.content.decode())
 def test_cooperado_proprio_registro_sem_alterar_planejamento_alheio(self):
  ci,_=self.compromisso();self.client.force_login(self.beto.user);self.assertEqual(self.client.get(self.url(f'portal/caderno/ciclos/{ci.pk}/')).status_code,404);self.client.force_login(self.ana.user);self.assertEqual(self.client.get(self.url(f'portal/caderno/ciclos/{ci.pk}/')).status_code,200);self.assertEqual(self.post(f'portal/caderno/ciclos/{ci.pk}/',{'acao':'cancelar','motivo':'X'}).status_code,403);self.assertEqual(self.client.get(self.url('caderno/')).status_code,403)
 def test_plantio_data_futura_area_invalida_e_versao_antiga(self):
  ci,_=self.compromisso();v=self.token(ci);d={'acao':'plantio','versao':v,'plantio-data':self.daqui(1),'plantio-forma':'muda','plantio-origem_material':'FICTICIO','plantio-area':'1'};p=f'caderno/ciclos/{ci.pk}/';self.assertEqual(self.post(p,d).status_code,422);d['plantio-data']=str(self.hoje);d['plantio-area']='-1';self.assertEqual(self.post(p,d).status_code,422);d['plantio-area']='0.5';self.assertEqual(self.post(p,d).status_code,200);ci.refresh_from_db();self.assertEqual(ci.plantio,self.hoje);self.assertEqual(self.post(p,d).status_code,422)
 def test_formset_tudo_ou_nada_sem_aceitar_local_alheio(self):
  q=f'caderno/ciclos/novo/?cooperado={self.ana.pk}';d=self.linhas({'cultura':self.alface.pk,'local':f't:{self.talhao.pk}','area':'0.5','plantio_previsto':self.daqui(1)},{'cultura':self.alface.pk,'local':'p:999999','area':'1','plantio_previsto':self.daqui(1)});self.assertEqual(self.post(q,d).status_code,422);self.assertEqual(Ciclo.objects.count(),0)
 def test_colheita_unidade_quantidade_lote_autoria_historico(self):
  ci=self.plantado();p=f'caderno/ciclos/{ci.pk}/';d={'acao':'colheita','versao':self.token(ci),'colheita-data':str(self.hoje),'colheita-destino':'COOPEMA FICTICIO','colheita-quantidade':'-1','colheita-unidade':'kg'};self.assertEqual(self.post(p,d).status_code,422);d['colheita-quantidade']='5';self.assertEqual(self.post(p,d).status_code,422);d['colheita-unidade']='maço';self.assertEqual(self.post(p,d).status_code,200);co=Colheita.objects.get();self.assertEqual(co.registrado_por,self.rt_user);self.assertTrue(co.lote);self.assertTrue(co.history.exists())
 def test_arquivo_invalido_e_acesso_entre_titulares(self):
  ci=self.plantado();n=NotaInsumo.objects.create(cooperado=self.ana,data=self.hoje,descricao='FICTICIO',arquivo=SimpleUploadedFile('FICTICIO.pdf',b'%PDF FICTICIO'),registrado_por=self.ana.user);u=self.url(f'caderno/arquivos/nota/{n.pk}/');self.client.force_login(self.beto.user);self.assertEqual(self.client.get(u).status_code,404);self.client.force_login(self.ana.user);self.assertEqual(self.client.get(u).status_code,200);r=self.client.post(self.url('portal/caderno/'),{'data':str(self.hoje),'descricao':'FICTICIO','arquivo':SimpleUploadedFile('invalido.exe',b'MZ')});self.assertEqual(r.status_code,422)
 def test_csrf_sessao_senha_provisoria(self):
  c=Client(enforce_csrf_checks=True);self.assertEqual(c.get(self.url('caderno/')).status_code,401);c.force_login(self.rt_user);self.assertEqual(c.post(self.url('caderno/reunioes/nova/'),{'data':str(self.hoje)}).status_code,403)
 def test_compromisso_rollback_servico_falha(self):
  before=Ciclo.objects.count();d=self.linhas({'cultura':self.alface.pk,'local':f't:{self.talhao.pk}','area':'0.5','plantio_previsto':self.daqui(1)})
  with patch('caderno.servicos.gerar_pedidos_trator',side_effect=ValidationError('FALHA FICTICIA')):self.assertEqual(self.post(f'caderno/ciclos/novo/?cooperado={self.ana.pk}',d).status_code,422)
  self.assertEqual(Ciclo.objects.count(),before)

class LotesAPI(Base):
 def setUp(self):
  super().setUp()
  from fornecimentos import servicos as fornecimentos
  from fornecimentos.models import TabelaPreco,PrecoProduto,Programa
  tabela=TabelaPreco.objects.create(nome='FICTICIA',inicio=self.hoje-timedelta(days=60),fim=self.hoje+timedelta(days=60),taxa=10);PrecoProduto.objects.create(tabela=tabela,produto=self.alface.produto,preco=3)
  self.entrega,_=fornecimentos.atribuir(cooperado=self.ana,produto=self.alface.produto,programa=Programa.objects.first(),data_entrega=self.hoje,quantidade=D(100),usuario=self.admin);fornecimentos.responder(self.entrega,'confirmar');self.ciclo=self.plantado();self.lote=servicos.registrar_colheita(self.ciclo,self.ana.user,Colheita(data=self.hoje,quantidade=120,destino='FICTICIO'));self.client.force_login(self.admin)
 def post(self,ids):return self.client.post(f'/api/v1/caderno/caderno/entregas/{self.entrega.pk}/lotes/',json.dumps({'lotes':ids}),content_type='application/json')
 def test_equipe_vincula_json_reenvia_e_rejeita_malformado_sem_limpar(self):
  u=f'/api/v1/caderno/caderno/entregas/{self.entrega.pk}/lotes/';self.assertEqual(self.client.get(u).status_code,200);self.assertEqual(self.post([self.lote.pk]).status_code,200);self.assertEqual(self.post([self.lote.pk]).status_code,200);self.assertEqual(self.entrega.lotes.count(),1)
  for ids in (['invalido'],[999999],['١']):self.assertEqual(self.post(ids).status_code,422);self.assertEqual(self.entrega.lotes.count(),1)
 def test_titular_tecnico_e_lote_incompativel(self):
  self.client.force_login(self.rt_user);self.assertEqual(self.client.get(f'/api/v1/caderno/caderno/entregas/{self.entrega.pk}/lotes/').status_code,403);self.client.force_login(self.beto.user);self.assertEqual(self.client.get(f'/api/v1/caderno/portal/pedidos/{self.entrega.pk}/lotes/').status_code,404);self.client.force_login(self.ana.user);u=f'/api/v1/caderno/portal/pedidos/{self.entrega.pk}/lotes/';self.assertEqual(self.client.get(u).status_code,200);self.assertEqual(self.client.post(u,json.dumps({'lotes':[self.lote.pk]}),content_type='application/json').status_code,200)
  ci,_=self.compromisso(cooperado=self.beto,talhao=None,propriedade=self.beto.unidades.get().propriedades.get());outro=Colheita.objects.create(ciclo=ci,data=self.hoje,quantidade=1,lote='OUTRO FICTICIO',registrado_por=self.beto.user);self.assertEqual(self.client.post(u,json.dumps({'lotes':[outro.pk]}),content_type='application/json').status_code,422);self.assertEqual(self.entrega.lotes.get().colheita_id,self.lote.pk)
