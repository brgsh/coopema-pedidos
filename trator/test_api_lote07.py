"""Server prices, native state machine, object boundaries and rollback."""
import json
from unittest.mock import patch
from django.test import Client
from django.core.exceptions import ValidationError
from django.contrib.auth.models import User
from pedidos.models import MembroEquipe
from fornecimentos.models import Lancamento
from .tests import Base,D
from .models import Servico,Manutencao,Registro
from . import servicos
class TratorAPI(Base):
 def setUp(self):super().setUp();self.client.force_login(self.admin)
 def url(self,p):return '/api/v1/trator/'+p
 def post(self,p,d):return self.client.post(self.url(p),json.dumps(d),content_type='application/json')
 def test_alias_envio_e_outro_modulo_nao_resolvem(self):
  for p in ('admin/','caderno/','trator/servicos/1/executar/enviar/','trator/vistoria/1/enviar/'):self.assertEqual(self.client.get(self.url(p)).status_code,404)
 def test_operador_so_objeto_atribuido_e_sem_conferencia(self):
  s=self.agendado();other=User.objects.create_user('outro',is_staff=True);MembroEquipe.objects.create(user=other,perfil='operador');self.client.force_login(other);self.assertEqual(self.client.get(self.url(f'trator/servicos/{s.pk}/executar/')).status_code,403);self.client.force_login(self.operador);r=self.client.get(self.url(f'trator/servicos/{s.pk}/'));self.assertEqual(r.status_code,200);self.assertFalse(any(x['acao']=='conferir' for x in r.json()['acoes']));self.assertEqual(self.post(f'trator/servicos/{s.pk}/',{'acao':'conferir'}).status_code,403)
 def test_portal_entre_titulares_e_preco_calculado_no_servidor(self):
  s=self.agendado();self.client.force_login(self.beto.user);self.assertEqual(self.client.get(self.url(f'portal/trator/{s.pk}/')).status_code,404);self.client.force_login(self.ana.user);r=self.client.get(self.url(f'portal/trator/{s.pk}/'));self.assertEqual(r.json()['dados']['estimativa']['valor_hora_centavos'],15000)
 def test_manutencao_bloqueia_e_conflito_gera_aviso(self):
  s=self.pedir();p=f'trator/servicos/{s.pk}/';d={'acao':'agendar','versao':s.history.first().history_id,'agenda-data':str(self.hoje),'agenda-hora':'08:00','agenda-trator':self.trator.pk,'agenda-implemento':self.grade.pk,'agenda-operador':self.operador.pk};m=Manutencao.objects.create(equipamento=self.trator,inicio=self.hoje,tipo='corretiva',descricao='FICTICIO',registrado_por=self.admin);self.assertEqual(self.post(p,d).status_code,422);m.fim=self.hoje;m.save();self.trator.manutencoes.all().delete();self.assertEqual(self.post(p,d).status_code,200);s2=self.pedir();d['versao']=s2.history.first().history_id;r=self.post(f'trator/servicos/{s2.pk}/',d);self.assertEqual(r.status_code,200);self.assertIn('já tem',r.json()['mensagem'])
 def test_conferencia_valores_invalidos_repeticao_um_desconto(self):
  s=self.executado();p=f'trator/servicos/{s.pk}/';d={'acao':'conferir','versao':s.history.first().history_id,'conferir-horas_cobradas':'-1','conferir-taxa_deslocamento':'40','conferir-cobranca':'extrato','conferir-motivo':'ENSAIO'};self.assertEqual(self.post(p,d).status_code,422);d['conferir-horas_cobradas']='3.5';self.assertEqual(self.post(p,d).status_code,200);self.assertEqual(Lancamento.objects.filter(tipo='desconto').count(),1);self.assertEqual(self.post(p,d).status_code,422)
 def test_falha_apos_desconto_rollback_total(self):
  s=self.executado();p=f'trator/servicos/{s.pk}/';v=s.history.first().history_id;d={'acao':'conferir','versao':v,'conferir-horas_cobradas':'3.5','conferir-taxa_deslocamento':'40','conferir-cobranca':'extrato','conferir-motivo':'ENSAIO'}
  with patch('trator.servicos._gravar',side_effect=ValidationError('FALHA FICTICIA')):self.assertEqual(self.post(p,d).status_code,422)
  s.refresh_from_db();self.assertEqual(s.status,Servico.EXECUTADO);self.assertEqual(Lancamento.objects.count(),0);self.assertEqual(s.history.first().history_id,v)
 def test_idempotencia_recusa_chave_de_outro_servico(self):
  s=self.agendado();r,_=self.etapa(s,'1200',chave='IDEMP-F07');s2=self.agendado();o=servicos.ordem_atual(s2)
  with self.assertRaises(ValidationError):servicos.registrar_etapa(o,self.operador,horimetro=D('1200'),latitude=0,longitude=0,foto_trator=None,chave='IDEMP-F07')
  self.assertEqual(Registro.objects.count(),1)
 def test_csrf_e_consulta_nao_escrevem(self):
  c=Client(enforce_csrf_checks=True);c.force_login(self.admin);self.assertEqual(c.post(self.url('trator/precos/'),{}).status_code,403);u=User.objects.create_user('cf',is_staff=True);MembroEquipe.objects.create(user=u,perfil='conselho_fiscal');self.client.force_login(u);self.assertEqual(self.client.get(self.url('trator/')).status_code,200);self.assertEqual(self.post('trator/equipamentos/novo/',{}).status_code,403)
