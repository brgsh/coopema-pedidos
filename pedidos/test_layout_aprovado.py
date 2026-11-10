"""Profile routes are presentation only; all data and actions still require native authorization."""
import json
from unittest.mock import patch
from django.contrib.auth.models import User
from django.test import Client
from django.db import connection
from recibos.tests import Base
from pedidos.models import Cliente,Pedido
from pedidos.perfis import PERFIS_EQUIPE,pode

class NavegacaoAprovadaTests(Base):
 def setUp(self):super().setUp();self.client.force_login(self.admin)
 def test_todos_perfis_recebem_apenas_destinos_autorizados_e_ate_quatro_atalhos(self):
  for p,_ in PERFIS_EQUIPE:
   u=self._equipe('layout_'+p,p);self.client.force_login(u);r=self.client.get('/api/v1/contexto/');self.assertEqual(r.status_code,200);d=r.json();links=[x['href'] for g in d['menu'] for x in g['itens']]
   self.assertEqual('/app/auditoria/' in links,pode(u,'auditoria'));self.assertEqual('/app/fiscal/notas/' in links,pode(u,'fiscal.ver'));self.assertEqual('/app/pedidos/equipe/' in links,pode(u,'pedidos'));self.assertEqual('/app/pedidos/cadastros/equipe/' in links,pode(u,'equipe'))
   self.assertLessEqual(len(d['mobile']),4);self.assertTrue(all(g['itens'] for g in d['menu']));self.assertTrue(all(x['href'].startswith('/app/') or x['href']=='#menu' for x in d['mobile']))
   r=self.client.get('/api/v1/rotina/');self.assertEqual(r.status_code,200,r.content[:400]);self.assertIn('private',r['Cache-Control']);self.assertIn('no-store',r['Cache-Control']);self.assertEqual(r['Vary'],'Cookie')
 def test_escola_conta_propria_documentos_e_url_forcada(self):
  u=User.objects.create_user('escola_layout',password='x');c=Cliente.objects.create(user=u,nome='ESCOLA PRIVADA A');outro=User.objects.create_user('escola_outro',password='x');cb=Cliente.objects.create(user=outro,nome='ESCOLA PRIVADA B');pb=Pedido.objects.create(cliente=cb,data_entrega=__import__('datetime').date(2026,11,16),af_numero='OUTRO TITULAR')
  self.client.force_login(u);d=self.client.get('/api/v1/rotina/').json();self.assertNotIn('OUTRO TITULAR',str(d));self.assertNotIn('ESCOLA PRIVADA B',str(d));self.assertEqual(self.client.get('/api/v1/pedidos/pedidos/'+str(pb.pk)+'/').status_code,404)
  self.assertEqual(self.client.get('/api/v1/gestao/').status_code,403);self.assertEqual(self.client.get('/api/v1/administracao/').status_code,403)
  m=self.client.get('/api/v1/contexto/').json()['mobile'];self.assertEqual([i['titulo'] for i in m],['Início','Fazer pedido','Meus pedidos','Conta'])
 def test_campos_de_preferencia_nao_alteram_papel_nem_permitem_consulta(self):
  self.client.force_login(self.operador);before=self.operador.equipe.perfil
  r=self.client.get('/api/v1/rotina/?perfil=administrador&visualizar_como=administrador');self.assertEqual(r.status_code,200);self.assertNotIn('/app/pedidos/cadastros/equipe/',str(r.json()));self.assertEqual(self.client.get('/api/v1/auditoria/?perfil=administrador').status_code,403);self.operador.equipe.refresh_from_db();self.assertEqual(self.operador.equipe.perfil,before)
 def test_rotina_e_catalogo_sao_get_e_nao_criam_registros(self):
  def snapshot():
   tables=[x for x in connection.introspection.table_names() if not x.startswith(('django_','auth_')) and x!='pedidos_historicaluser']
   with connection.cursor() as c:return {t:c.execute('select count(*) from "'+t+'"').fetchone()[0] for t in tables}
  # Warm no sources: this test deliberately observes the first GET.
  before=snapshot()
  for url in ['/api/v1/rotina/','/api/v1/cadastros/','/api/v1/contexto/']:self.assertEqual(self.client.get(url).status_code,200)
  self.assertEqual(before,snapshot());self.assertEqual(self.client.post('/api/v1/rotina/',{}).status_code,405)
 def test_contador_e_conselho_nao_ganham_acoes_ou_historico_restrito(self):
  for p in ['contador','conselho_fiscal']:
   u=self._equipe('consulta_'+p,p);self.client.force_login(u);self.assertEqual(self.client.get('/api/v1/rotina/').status_code,200);self.assertEqual(self.client.get('/api/v1/pedidos/cadastros/equipe/').status_code,403)
   self.assertEqual(self.client.post('/api/v1/financeiro/lancamentos/novo/',{'descricao':'NAO GRAVAR'}).status_code,403)
 def test_sessao_expirada_nao_entrega_tarefas_da_conta_anterior(self):
  self.client.get('/api/v1/rotina/');self.client.logout()
  for url in ['/api/v1/rotina/','/api/v1/cadastros/','/api/v1/contexto/']:self.assertEqual(self.client.get(url).status_code,401)
