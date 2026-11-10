import copy,json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless
import os
from django.test import TestCase,TransactionTestCase,Client
from django.contrib.auth.models import User
from django.db import close_old_connections,connection
from pedidos.models import MembroEquipe
from .models import TelaPerfil,Publicacao
from .esquema import padrao

ROOT='/api/v1/layout-visual/'
def usuario(name,role):
 u=User.objects.create_user(name,password='Ficticio-Editor-2026!',is_staff=True);MembroEquipe.objects.create(user=u,perfil=role);return u
class EditorTests(TestCase):
 def setUp(self):
  self.admin=usuario('admin_editor','administrador');self.equipe=usuario('comum_editor','administrativo');self.client.force_login(self.admin)
 def post(self,action,revision=0,role='administrador',**kwargs):return self.client.post(ROOT+'editor/'+action+'/',data=json.dumps({'perfil':role,'revisao':revision,**kwargs}),content_type='application/json')
 def save(self,role='administrador',revision=0,document=None):return self.post('salvar',revision,role,layout=document or padrao())
 def test_inicio_padrao_sem_criar_registro(self):
  self.assertIsNone(self.client.get(ROOT+'inicio/').json()['layout']);self.assertEqual(self.client.get(ROOT+'editor/').json()['revisao'],0);self.assertFalse(TelaPerfil.objects.exists())
 def test_rascunho_salva_recarrega_sem_publicar(self):
  data=self.save().json();self.assertEqual(data['revisao'],1);self.assertEqual(data['rascunho'],padrao());self.assertIsNone(data['publicada']);self.assertIsNone(self.client.get(ROOT+'inicio/').json()['layout']);self.assertFalse(Publicacao.objects.exists());self.assertEqual(self.client.get(ROOT+'editor/').json()['rascunho'],padrao())
 def test_publicacao_autor_data_versao_e_perfil(self):
  self.assertEqual(self.save(role='administrativo').status_code,200);r=self.post('publicar',1,'administrativo');self.assertEqual(r.status_code,200);self.assertEqual(r.json()['publicada']['numero'],2);self.assertEqual(r.json()['publicada']['autor'],'admin_editor');self.assertTrue(r.json()['publicada']['data']);self.assertIsNone(self.client.get(ROOT+'inicio/').json()['layout']);self.client.force_login(self.equipe);self.assertEqual(self.client.get(ROOT+'inicio/').json()['layout'],padrao())
 def test_comum_nao_consulta_edita_publica_reverte_nem_padrao(self):
  self.client.force_login(self.equipe)
  self.assertEqual(self.client.get(ROOT+'editor/?perfil=administrador').status_code,403)
  for action,kwargs in [('salvar',{'layout':padrao()}),('publicar',{}),('reverter',{'versao':1}),('padrao',{})]:self.assertEqual(self.post(action,**kwargs).status_code,403)
  self.assertFalse(TelaPerfil.objects.exists())
 def test_sem_sessao_bloqueado_inclusive_api(self):
  self.client.logout();self.assertEqual(self.client.get(ROOT+'inicio/').status_code,401);self.assertEqual(self.client.get(ROOT+'editor/').status_code,401);self.assertEqual(self.post('salvar',layout=padrao()).status_code,401)
 def test_csrf_obrigatorio(self):
  c=Client(enforce_csrf_checks=True);c.force_login(self.admin);self.assertEqual(c.post(ROOT+'editor/publicar/',data=json.dumps({'perfil':'administrador','revisao':0}),content_type='application/json').status_code,403);self.assertFalse(TelaPerfil.objects.exists())
 def test_sessao_nao_escolhe_outro_perfil_para_ler(self):self.assertEqual(self.client.get(ROOT+'inicio/?perfil=administrativo').status_code,403)
 def test_metodos_incorretos(self):self.assertEqual(self.client.get(ROOT+'editor/publicar/').status_code,405);self.assertEqual(self.client.post(ROOT+'inicio/').status_code,405)
 def test_publicar_sem_rascunho_recusa_atomicamente(self):
  self.assertEqual(self.post('publicar').status_code,422);self.assertFalse(TelaPerfil.objects.exists());self.assertFalse(Publicacao.objects.exists())
 def test_revisao_obsoleta_nao_perde_ajustes_e_nao_publica(self):
  self.save();new=padrao();new['elementos'][1]['desktop']['w']=7;self.assertEqual(self.save(revision=1,document=new).status_code,200)
  self.assertEqual(self.save(revision=1).status_code,409);self.assertEqual(self.post('publicar',1).status_code,409);self.assertEqual(TelaPerfil.objects.get().rascunho,new);self.assertFalse(Publicacao.objects.exists())
 def test_reversao_cria_historico_e_preserva_rascunho(self):
  self.save();self.post('publicar',1);a=Publicacao.objects.get();new=padrao();new['elementos'][1]['desktop']['w']=7;self.save(revision=2,document=new);self.post('publicar',3);r=self.post('reverter',4,versao=2);self.assertEqual(r.status_code,200);self.assertEqual(r.json()['publicada']['numero'],5);self.assertEqual(r.json()['layout_publicado'],padrao());self.assertEqual(r.json()['rascunho'],new);a.refresh_from_db();self.assertEqual(a.layout,padrao());self.assertEqual(Publicacao.objects.count(),3)
 def test_padrao_reversivel_nao_apaga_versoes(self):
  self.save();self.post('publicar',1);r=self.post('padrao',2);self.assertEqual(r.status_code,200);self.assertTrue(r.json()['publicada']['padrao']);self.assertIsNone(self.client.get(ROOT+'inicio/').json()['layout']);self.assertEqual(Publicacao.objects.count(),2);self.assertEqual(self.post('reverter',3,versao=2).json()['layout_publicado'],padrao())
 def test_reversao_nao_importa_versao_de_outro_perfil(self):
  self.save();self.post('publicar',1);self.assertEqual(self.post('reverter',0,'administrativo',versao=2).status_code,422);self.assertFalse(TelaPerfil.objects.filter(perfil='administrativo').exists())
 def test_dados_corrompidos_usam_padrao_sem_propagar_erro(self):
  self.save();self.post('publicar',1);Publicacao.objects.update(layout={'html':'<script>alert(1)</script>'});r=self.client.get(ROOT+'inicio/');self.assertEqual(r.status_code,200);self.assertIsNone(r.json()['layout']);self.assertTrue(r.json()['aviso'])
 def test_esquema_recusa_codigo_destinos_cores_componentes_e_geometria(self):
  bad=[]
  def variant(fn):d=padrao();fn(d);bad.append(d)
  variant(lambda d:d.update(html='<iframe/>'))
  variant(lambda d:d['elementos'][0].update(tipo='iframe'))
  variant(lambda d:d['elementos'][1]['props'].update(onClick='fetch()'))
  variant(lambda d:d['elementos'][1]['desktop'].update(x=True))
  variant(lambda d:d['elementos'][1]['desktop'].update(w=13))
  variant(lambda d:d['elementos'][2]['mobile'].update(y=9))
  variant(lambda d:d['elementos'].append(copy.deepcopy(d['elementos'][0])))
  for tipo,props in [('atalho',{'destino':'https://example.com'}),('atalho',{'destino':'javascript:alert(1)'}),('forma',{'forma':'retangulo','cor':'red;position:fixed'}),('icone',{'icone':'script','cor':'texto'})]:
   d=padrao();d['elementos'].append({'id':'ruim','tipo':tipo,'nome':'teste','props':props,'desktop':{'x':8,'y':6,'w':4,'h':4},'mobile':{'x':0,'y':65,'w':4,'h':4}});bad.append(d)
  for d in bad:
   with self.subTest(doc=d):self.assertEqual(self.save(document=d).status_code,422);self.assertFalse(TelaPerfil.objects.exists())
 def test_destino_que_perfil_nao_pode_usar_e_recusado(self):
  d=padrao();d['elementos'].append({'id':'atalho','tipo':'atalho','nome':'Financeiro','props':{'destino':'financeiro'},'desktop':{'x':8,'y':6,'w':4,'h':4},'mobile':{'x':0,'y':65,'w':4,'h':4}});self.assertEqual(self.save(role='administrativo',document=d).status_code,422)
 def test_texto_e_forma_permitidos_atras_de_cartao(self):
  d=padrao();d['elementos']+=[{'id':'forma','tipo':'forma','nome':'Fundo','props':{'forma':'circulo','cor':'#e1eee3'},'desktop':{'x':0,'y':0,'w':2,'h':2},'mobile':{'x':0,'y':0,'w':2,'h':2}},{'id':'texto','tipo':'texto','nome':'Aviso','props':{'texto':'<b>Texto literal</b>','tamanho':20,'cor':'texto','alinhamento':'left'},'desktop':{'x':8,'y':6,'w':4,'h':4},'mobile':{'x':0,'y':65,'w':4,'h':4}}];self.assertEqual(self.save(document=d).status_code,200)
 def test_nao_remove_identificacao_obrigatoria(self):
  d=padrao();d['elementos']=d['elementos'][1:];self.assertEqual(self.save(document=d).status_code,422)
 def test_campos_extras_ou_perfil_invalido_nao_gravam(self):
  self.assertEqual(self.post('salvar',layout=padrao(),administrador=True).status_code,422);self.assertEqual(self.save(role='inventado').status_code,422);self.assertEqual(self.post('salvar',revision=True,layout=padrao()).status_code,422);self.assertFalse(TelaPerfil.objects.exists())

@skipUnless(os.environ.get('COOPEMA_TESTE_CONCORRENCIA')=='1','SQLite em arquivo requerido')
class ConcorrenciaEditorTests(TransactionTestCase):
 def test_duas_conexoes_uma_vence_sem_sobrescrita(self):
  self.assertNotIn('memory',connection.settings_dict['NAME']);admin=usuario('concorrente_editor','administrador');TelaPerfil.objects.create(perfil='administrador');barrier=Barrier(2)
  def worker(width):
   close_old_connections();c=Client();c.force_login(User.objects.get(pk=admin.pk));d=padrao();d['elementos'][1]['desktop']['w']=width;barrier.wait(timeout=10)
   try:r=c.post(ROOT+'editor/salvar/',data=json.dumps({'perfil':'administrador','revisao':0,'layout':d}),content_type='application/json');return r.status_code,width
   finally:close_old_connections()
  with ThreadPoolExecutor(max_workers=2)as pool:results=list(pool.map(worker,[6,7]))
  self.assertEqual(sorted(x[0]for x in results),[200,409]);st=TelaPerfil.objects.get();self.assertEqual(st.revisao,1);self.assertEqual(st.rascunho['elementos'][1]['desktop']['w'],next(w for code,w in results if code==200));self.assertFalse(Publicacao.objects.exists())
