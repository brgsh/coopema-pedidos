"""Native fiscal actions through v1, simulated responses and secret boundaries."""
import json
from unittest.mock import patch
from django.test import Client
from django.contrib.auth.models import User
from django.utils import timezone
from pedidos.models import MembroEquipe
from .tests import Base
from .models import Nota,Configuracao,Inutilizacao
from . import sefaz,nfe
from .test_sefaz import Falsa,ret_envio,ret_evento,envelope,protocolo,NS
P='/api/v1/fiscal/'
class APIFiscalTests(Base):
 def setUp(self):
  super().setUp();self.client.force_login(self.admin);self.certificate_patch=patch('fiscal.nfe.carregar_certificado',return_value=self.certificado);self.certificate_patch.start();self.addCleanup(self.certificate_patch.stop)
 def post(self,path,data):return self.client.post(P+path,data=json.dumps(data),content_type='application/json')
 def detail(self,n):return f'notas/{n.pk}/'
 def test_leitura_nao_reserva_numero_ou_cria_nota_sem_segredos(self):
  cfg=Configuracao.atual();n=self.nota();before=(Nota.objects.count(),cfg.proximo_numero,n.history.count())
  for path in ('notas/','notas/nova/?tipo=1',self.detail(n),'notas/regras/','notas/configuracao/','notas/programas/','notas/produtos/','notas/cadastros/','notas/destinatarios/','notas/empenho/','notas/inutilizacoes/'):
   r=self.client.get(P+path);self.assertEqual(r.status_code,200,(path,r.content[:700]));self.assertNotIn(b'PRIVATE KEY',r.content);self.assertNotIn(b'FISCAL_CERTIFICADO_SENHA',r.content);self.assertIn('no-store',r['Cache-Control'])
  n.refresh_from_db();cfg.refresh_from_db();self.assertEqual((Nota.objects.count(),cfg.proximo_numero,n.history.count()),before)
 def test_criar_rascunho_por_tipo_e_incluir_item(self):
  r=self.post('notas/nova/?tipo=1',{'tipo':'1','regra':self.venda.pk,'participante':self.escola.pk});self.assertEqual(r.status_code,200,r.content);n=Nota.objects.get();self.assertIsNone(n.numero)
  r=self.post(self.detail(n),{'acao':'item','produto':self.alface.pk,'quantidade':'2','valor_unitario':'3.50'});self.assertEqual(r.status_code,200,r.content);self.assertEqual(n.itens.get().valor_total(),n.itens.get().quantidade*n.itens.get().valor_unitario)
  self.assertEqual(self.post('notas/nova/?tipo=1',{'tipo':'1','regra':self.venda.pk,'participante':self.escola.pk}).status_code,422)
 def test_preparar_perda_autorizacao_retransmitir_consulta_sem_duplicar(self):
  n=self.nota();r=self.post(self.detail(n),{'acao':'preparar'});self.assertEqual(r.status_code,200,r.content);n.refresh_from_db();num=n.numero;key=n.chave;seq=Configuracao.atual().proximo_numero
  with patch('fiscal.sefaz.conectar',return_value=Falsa(ConnectionError('SIMULADO: perda após autorização'))):self.assertEqual(self.post(self.detail(n),{'acao':'transmitir'}).status_code,422)
  n.refresh_from_db();self.assertEqual(n.status,Nota.PRONTA);self.assertIsNotNone(n.transmitida_em)
  c=Falsa(envelope(f'<retConsSitNFe xmlns="{NS}"><tpAmb>2</tpAmb><cStat>100</cStat><chNFe>{key}</chNFe>{protocolo(key)}</retConsSitNFe>'))
  with patch('fiscal.sefaz.conectar',return_value=c):self.assertEqual(self.post(self.detail(n),{'acao':'transmitir'}).status_code,200)
  n.refresh_from_db();self.assertEqual((n.numero,n.chave,n.status),(num,key,Nota.AUTORIZADA));self.assertEqual(Configuracao.atual().proximo_numero,seq);self.assertEqual([x[0] for x in c.enviados],['consulta']);self.assertEqual(Nota.objects.count(),1)
 def test_processamento_retardado_bloqueia_retransmissao(self):
  n=self.preparar(self.nota())
  with patch('fiscal.sefaz.conectar',return_value=Falsa(ret_envio(lote='103'))):self.assertEqual(self.post(self.detail(n),{'acao':'transmitir'}).status_code,200)
  n.refresh_from_db();self.assertTrue(n.recibo)
  c=Falsa(envelope(f'<retConsSitNFe xmlns="{NS}"><tpAmb>2</tpAmb><cStat>105</cStat><xMotivo>SIMULADO: aguardando</xMotivo><chNFe>{n.chave}</chNFe></retConsSitNFe>'))
  with patch('fiscal.sefaz.conectar',return_value=c):self.assertEqual(self.post(self.detail(n),{'acao':'transmitir'}).status_code,422)
  self.assertEqual([x[0] for x in c.enviados],['consulta']);n.refresh_from_db();self.assertEqual(n.status,Nota.PRONTA)
 def test_chave_ambiente_divergente_nao_autoriza(self):
  n=self.preparar(self.nota());raw=n.xml
  for kind in ('chave','ambiente'):
   response=ret_envio('4'*44 if kind=='chave' else n.chave)
   if kind=='ambiente':
    for e in response.iter(f'{{{NS}}}tpAmb'):e.text='1'
   with patch('fiscal.sefaz.conectar',return_value=Falsa(response)):
    # Clear only the test fixture's previous uncertain timestamp for independent cases.
    Nota.objects.filter(pk=n.pk).update(transmitida_em=None)
    self.assertEqual(self.post(self.detail(n),{'acao':'transmitir'}).status_code,422)
   n.refresh_from_db();self.assertEqual((n.status,n.xml,n.xml_autorizado),(Nota.PRONTA,raw,''))
 def test_rejeicao_documentos_e_eventos_preservam_xml_autorizado(self):
  n=self.preparar(self.nota())
  with patch('fiscal.sefaz.conectar',return_value=Falsa(ret_envio(n.chave,codigo='539',motivo='SIMULADO: rejeição'))):self.assertEqual(self.post(self.detail(n),{'acao':'transmitir'}).status_code,200)
  n.refresh_from_db();self.assertEqual(n.status,Nota.REJEITADA);numero=n.numero;self.assertEqual(self.post(self.detail(n),{'acao':'preparar'}).status_code,200);n.refresh_from_db();self.assertEqual(n.numero,numero)
  Nota.objects.filter(pk=n.pk).update(transmitida_em=None)
  with patch('fiscal.sefaz.conectar',return_value=Falsa(ret_envio(n.chave))):self.assertEqual(self.post(self.detail(n),{'acao':'transmitir'}).status_code,200)
  n.refresh_from_db();raw=n.xml_autorizado
  with patch('fiscal.sefaz.conectar',return_value=Falsa(ret_evento(n.chave,tipo='110110'))):self.assertEqual(self.post(self.detail(n),{'acao':'carta','texto':'Correção inteiramente fictícia para ensaio de endereço.'}).status_code,200)
  n.refresh_from_db();self.assertEqual(n.xml_autorizado,raw)
  xml=self.client.get(P+self.detail(n)+'xml/');self.assertEqual(xml.content,self.client.get('/notas/'+str(n.pk)+'/xml/').content);self.assertNotIn('xml_autorizado',self.client.get(P+self.detail(n)).json()['dados']['nota'])
  hist=n.history.first();v=self.client.get(P+self.detail(n)+f'versoes/{hist.history_id}/xml/');self.assertEqual(v.content,raw.encode());self.assertTrue(self.client.get(P+self.detail(n)+'danfe.pdf').content.startswith(b'%PDF'))
  self.assertEqual(self.post(self.detail(n),{'acao':'dados'}).status_code,422)
  with patch('fiscal.sefaz.conectar',return_value=Falsa(ret_evento(n.chave))):self.assertEqual(self.post(self.detail(n),{'acao':'cancelar','justificativa':'Cancelamento integralmente fictício para teste.'}).status_code,200)
  n.refresh_from_db();self.assertEqual(n.status,Nota.CANCELADA);self.assertEqual(n.xml_autorizado,raw);self.assertEqual(self.post(self.detail(n),{'acao':'carta','texto':'Nova correção proibida após cancelamento.'}).status_code,422)
 def test_papeis_configuracao_escrita_arquivos_csrf_expiracao(self):
  n=self.preparar(self.nota())
  from cooperados.models import Cooperado
  co=Cooperado.objects.create(nome='F05 SENHA PROVISORIA FICTICIA',cpf='12345678909',user=self.admin,trocar_senha=True)
  provisoria=self.client.get(P+self.detail(n));self.assertEqual(provisoria.status_code,403);self.assertEqual(provisoria.json()['erro']['codigo'],'senha_provisoria')
  co.trocar_senha=False;co.save();self.assertEqual(self.client.get(P+self.detail(n)).status_code,200)
  u=User.objects.create_user('consulta-f05',password='x',is_staff=True);MembroEquipe.objects.create(user=u,perfil='conselho_fiscal');self.client.force_login(u)
  d=self.client.get(P+self.detail(n));self.assertEqual(d.status_code,200);self.assertFalse(d.json()['acoes']);self.assertIn(self.post(self.detail(n),{'acao':'preparar'}).status_code,(403,404));self.assertFalse(self.client.get(P+'notas/configuracao/').json()['acoes'])
  MembroEquipe.objects.filter(user=u).update(perfil='operador');self.assertEqual(self.client.get(P+self.detail(n)+'xml/').status_code,403)
  html=self.client.get(P+self.detail(n)+'xml/',HTTP_ACCEPT='text/html');self.assertEqual(html.status_code,403);self.assertIn(b'/app/fiscal/notas/',html.content);self.assertIn('text/html',html['Content-Type'])
  secure=Client(enforce_csrf_checks=True);secure.force_login(self.admin);self.assertEqual(secure.post(P+self.detail(n),{'acao':'preparar'}).status_code,403)
  self.client.logout();self.assertEqual(self.client.get(P+self.detail(n)).status_code,401)
 def test_inutilizacao_selecao_vazia_invalidos(self):
  self.assertEqual(self.post('notas/gerar/entrada/',{'cooperado':999,'regra':self.entrada.pk,'entrega':[]}).status_code,404)
  self.assertEqual(self.post('notas/inutilizacoes/',{'serie':1,'inicio':0,'fim':0,'justificativa':'Justificativa inteiramente fictícia'}).status_code,422)
  self.assertEqual(self.post('notas/nova/?tipo=1',{'tipo':'1','regra':{},'participante':self.escola.pk}).status_code,422)
  self.assertEqual(self.client.get(P+'../../api/v1/contexto/').status_code,404)
 def test_inutilizacao_valida_reenvio_bloqueado(self):
  from migracao_nextjs.transporte_fiscal_lote05 import Simulada
  from django.conf import settings
  from pathlib import Path
  # The simulator has no sockets and is deliberately not official transport.
  runtime=Path(settings.DATABASES['default']['NAME']).parent.parent
  payload={'serie':1,'inicio':100,'fim':100,'justificativa':'Faixa inteiramente fictícia para ensaio de inutilização.'}
  with patch('fiscal.sefaz.conectar',side_effect=lambda ambiente,certificado=None:Simulada(runtime,ambiente)):
   r=self.post('notas/inutilizacoes/',payload);self.assertEqual(r.status_code,200,r.content);self.assertEqual(Inutilizacao.objects.count(),1)
   self.assertEqual(self.post('notas/inutilizacoes/',payload).status_code,422);self.assertEqual(Inutilizacao.objects.count(),1)
  registro=Inutilizacao.objects.get();self.assertTrue(registro.xml);self.assertEqual(self.client.get(P+f'notas/inutilizacoes/{registro.pk}/xml/').content,registro.xml.encode())
 def test_estado_recusa_acao_e_versao_de_outra_nota(self):
  n=self.preparar(self.nota());other=self.nota();history=other.history.first()
  self.assertEqual(self.client.get(P+self.detail(n)+f'versoes/{history.history_id}/xml/').status_code,404)
  for status in (Nota.PRONTA,Nota.AUTORIZADA,Nota.CANCELADA,Nota.DENEGADA,Nota.INUTILIZADA):
   Nota.objects.filter(pk=n.pk).update(status=status);self.assertEqual(self.post(self.detail(n),{'acao':'item','produto':self.alface.pk,'quantidade':1,'valor_unitario':1}).status_code,422)

 def test_protocolo_incompleto_nao_autoriza(self):
  n=self.preparar(self.nota());response=ret_envio(n.chave)
  for inf in response.iter(f'{{{NS}}}infProt'):
   for el in list(inf):
    if el.tag==f'{{{NS}}}nProt':inf.remove(el)
  with patch('fiscal.sefaz.conectar',return_value=Falsa(response)):
   self.assertEqual(self.post(self.detail(n),{'acao':'transmitir'}).status_code,422)
  n.refresh_from_db();self.assertEqual(n.status,Nota.PRONTA);self.assertEqual(n.xml_autorizado,'')

 def test_preco_unitario_preserva_dez_casas_na_api(self):
  n=self.nota();n.itens.all().delete()
  r=self.post(self.detail(n),{'acao':'item','produto':self.alface.pk,'quantidade':'2','valor_unitario':'3.5001234567'})
  self.assertEqual(r.status_code,200,r.content)
  item=self.client.get(P+self.detail(n)).json()['dados']['itens'][0]
  self.assertEqual(__import__('decimal').Decimal(item['valor_unitario']),__import__('decimal').Decimal('3.5001234567'));self.assertNotIn('valor_unitario_centavos',item)
  self.assertEqual(n.itens.get().valor_total(),__import__('decimal').Decimal('7.00'))
