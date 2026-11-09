"""Boundary and role tests; all entities and uploads fabricated."""
import io,json
from decimal import Decimal
from datetime import date
from unittest.mock import patch
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from openpyxl import load_workbook
from . import prazo,servicos
from .models import Cliente,Produto,Pedido,ItemPedido,Contrato,ClienteProduto,MembroEquipe
from .tests import Base,em,SEGUNDA,QUINTA,ENTREGA


def fonte(nome='AF-FICTICIA.pdf',data=b'%PDF-1.4\nARQUIVO FICTICIO SEM VALOR OFICIAL'):return SimpleUploadedFile(nome,data)
def body(r):return b''.join(r.streaming_content) if r.streaming else r.content

def celulas(raw):
    w=load_workbook(io.BytesIO(raw));return {s.title:[tuple(c.value for c in row) for row in s] for s in w}

class APIEscolasTests(Base):
 def setUp(self):
  super().setUp();p=em(SEGUNDA);p.start();self.addCleanup(p.stop)
  self.outro=Cliente.objects.create(user=User.objects.create_user('outra-escola',password='Ficticia-2026!'),nome='Escola B FICTÍCIA')
  self.outro_contrato=Contrato.objects.create(cliente=self.outro,numero='B FICTICIO',inicio=date(2026,1,1),fim=date(2026,12,31))
  ClienteProduto.objects.create(cliente=self.outro,contrato=self.outro_contrato,produto=self.alface,quantidade_total=3,preco=2)
  self.client.force_login(self.user)
 def u(self,n,pk=None):return reverse('api_pedidos_'+n,args=[] if pk is None else [pk])
 def enviar(self,data=None):return self.client.post(self.u('escola'),data or {'acao':'enviar',f'quantidade_{self.alface.pk}':'2,5'})
 def test_contexto_cotas_proprias_e_menu(self):
  r=self.client.get(self.u('escola'));self.assertEqual(r.status_code,200)
  d=r.json();self.assertEqual(d['cliente']['id'],self.cliente.pk);self.assertEqual(len(d['contratos']),1)
  self.assertEqual(d['prazo']['entrega'],ENTREGA.isoformat());self.assertEqual(d['linhas'][0]['disponivel'],'10.00')
  menu=self.client.get(reverse('api_contexto')).json()['menu'];self.assertTrue(all(i['interface']=='next' for g in menu for i in g['itens']))
  self.assertIn('no-store',r['Cache-Control'])
 def test_envio_explicito_reenvio_e_precos_do_servidor(self):
  self.assertEqual(self.enviar({f'quantidade_{self.alface.pk}':'2'}).status_code,422)
  r=self.enviar();self.assertEqual(r.status_code,200,r.content);pk=r.json()['pedido']['id']
  r=self.enviar({'acao':'enviar',f'quantidade_{self.alface.pk}':'4','preco':'0.01'})
  self.assertEqual(r.status_code,200);self.assertFalse(r.json()['criado']);self.assertEqual(r.json()['pedido']['id'],pk)
  self.assertEqual(Pedido.objects.count(),1);self.assertEqual(ItemPedido.objects.get().preco,Decimal('2.50'));self.assertEqual(Pedido.objects.get().total(),10)
  self.assertEqual(self.client.get(self.u('escola')).json()['pedido']['id'],pk)
  self.assertEqual(Pedido.history.first().history_user,self.user)
  r=self.client.post(self.u('escola'),json.dumps({'acao':'enviar',f'quantidade_{self.alface.pk}':2}),content_type='application/json');self.assertEqual(r.status_code,200,r.content)
  self.assertEqual(r.json()['pedido']['id'],pk)
  self.assertEqual(self.client.post(self.u('detalhe',pk),json.dumps({'acao':'cancelar','motivo':{'invalido':True}}),content_type='application/json').status_code,422)
 def test_zero_invalidos_limite_e_sem_efeitos(self):
  for v in ('0','-1','nan','inf','10.01','abc'):
   r=self.enviar({'acao':'enviar',f'quantidade_{self.alface.pk}':v});self.assertEqual(r.status_code,422,(v,r.content))
  self.assertFalse(Pedido.objects.exists());self.assertEqual(self.cp_alface.saldo(),10)
 def test_objeto_corpo_url_filtro_e_download_outra_escola(self):
  p=Pedido.objects.create(cliente=self.outro,data_entrega=ENTREGA)
  for n,pk in [('detalhe',p.pk),('comprovante',p.pk),('af',p.pk),('contrato_arquivo',self.outro_contrato.pk)]:
   self.assertEqual(self.client.get(self.u(n,pk)).status_code,404,n)
  self.assertEqual(self.client.post(self.u('detalhe',p.pk),{'acao':'cancelar','motivo':'Tentativa com outro objeto'}).status_code,404)
  self.assertEqual(self.enviar({'acao':'enviar','cliente':self.outro.pk,f'quantidade_{self.alface.pk}':'1'}).status_code,404)
  self.assertEqual(self.client.get(self.u('escola_historico'),{'cliente':self.outro.pk}).status_code,404)
  self.assertEqual(self.enviar({'acao':'enviar','quantidade_999999':'1',f'quantidade_{self.alface.pk}':'1'}).status_code,404)
  self.assertEqual(Pedido.objects.count(),1)
 def test_prazo_escola_e_equipe(self):
  with em(QUINTA):
   self.assertFalse(self.client.get(self.u('escola')).json()['pode_enviar'])
   self.assertEqual(self.enviar().status_code,422)
   self.client.force_login(self.admin)
   r=self.client.post(self.u('equipe_cliente',self.cliente.pk),{'acao':'enviar',f'quantidade_{self.alface.pk}':'2'})
   self.assertEqual(r.status_code,200,r.content)
 def test_cancelamento_retorno_saldo_sem_rascunho(self):
  pk=self.enviar().json()['pedido']['id'];p=Pedido.objects.get(pk=pk)
  r=self.client.post(self.u('detalhe',pk),{'acao':'cancelar','motivo':'Cancelamento fictício pela escola'})
  self.assertEqual(r.status_code,200,r.content);self.assertEqual(self.cp_alface.saldo(),10)
  self.assertEqual(p.itens.count(),1);self.assertEqual(r.json()['pedido']['cancelado_por'],'maria')
  self.assertEqual(self.client.post(self.u('detalhe',pk),{'acao':'cancelar','motivo':'Nova tentativa fictícia'}).status_code,422)
  r=self.enviar();self.assertTrue(r.json()['criado']);self.assertNotEqual(r.json()['pedido']['id'],pk)
 def test_cancelamento_fora_do_prazo_escola_negado_equipe_permitido(self):
  pk=self.enviar().json()['pedido']['id']
  with em(QUINTA):
   self.assertEqual(self.client.post(self.u('detalhe',pk),{'acao':'cancelar','motivo':'Pedido de cancelamento tardio'}).status_code,422)
   self.client.force_login(self.admin)
   self.assertEqual(self.client.post(self.u('detalhe',pk),{'acao':'cancelar','motivo':'Cancelamento administrativo tardio'}).status_code,200)
 def test_af_e_arquivo_protegidos_validacao_e_cancelado(self):
  self.assertEqual(self.enviar({'acao':'enviar',f'quantidade_{self.alface.pk}':'1','af_arquivo':fonte('ruim.exe')}).status_code,422)
  self.assertFalse(Pedido.objects.exists())
  pk=self.enviar().json()['pedido']['id'];r=self.client.post(self.u('detalhe',pk),{'acao':'af','af_numero':'AF-FICTICIA','af_arquivo':fonte()})
  self.assertEqual(r.status_code,200,r.content)
  self.assertEqual(body(self.client.get(self.u('af',pk))),body(self.client.get(reverse('af_arquivo',args=[pk]))))
  cleared=self.client.post(self.u('detalhe',pk),{'acao':'af','af_arquivo-clear':'on'});self.assertEqual(cleared.status_code,200);self.assertFalse(cleared.json()['pedido']['tem_af'])
  self.assertEqual(self.client.post(self.u('detalhe',pk),{'acao':'af','af_arquivo':fonte('excede.pdf',b'x'*(10*1024*1024+1))}).status_code,422)
  self.client.post(self.u('detalhe',pk),{'acao':'cancelar','motivo':'Cancelamento fictício para ensaio'})
  self.assertEqual(self.client.post(self.u('detalhe',pk),{'acao':'af','af_numero':'INDEVIDA'}).status_code,422)
 def test_contrato_anexo_e_comprovante_nativo(self):
  self.contrato.arquivo.save('contrato-FICTICIO.pdf',fonte());pk=self.enviar().json()['pedido']['id']
  self.assertEqual(body(self.client.get(self.u('contrato_arquivo',self.contrato.pk))),body(self.client.get(reverse('contrato_arquivo',args=[self.contrato.pk]))))
  with patch('reportlab.rl_config.invariant',True):
   api=body(self.client.get(self.u('comprovante',pk)));old=body(self.client.get(reverse('recibo_pdf',args=[pk])))
  self.assertEqual(api,old);self.assertTrue(api.startswith(b'%PDF'))
 def test_filtros_vazios_permissoes_diretas(self):
  self.enviar();r=self.client.get(self.u('escola_historico'),{'entrega':'2027-01-04'});self.assertEqual(r.json()['pedidos'],[])
  self.assertEqual(self.client.get(self.u('escola_historico'),{'entrega':'errada'}).status_code,422)
  for n in ('equipe','auditoria','relatorio','guias'):self.assertEqual(self.client.get(self.u(n)).status_code,403,n)
  self.assertEqual(self.client.get(reverse('api_pedidos_catalogo',args=['clientes'])).status_code,403)
 def test_csrf_senha_provisoria_expiracao_e_negado(self):
  c=Client(enforce_csrf_checks=True);c.force_login(self.user)
  self.assertEqual(c.post(self.u('escola'),{'acao':'enviar'}).status_code,403)
  token=c.get(reverse('api_contexto')).json()['csrf'];self.assertEqual(c.post(self.u('escola'),{'acao':'enviar',f'quantidade_{self.alface.pk}':'1'},HTTP_X_CSRFTOKEN=token).status_code,200)
  self.cliente.trocar_senha=True;self.cliente.save();self.assertEqual(c.get(self.u('escola')).status_code,403)
  self.assertEqual(c.get(reverse('api_contexto')).status_code,200)
  c.logout();self.assertEqual(c.get(self.u('escola')).status_code,401)
  operador=User.objects.create_user('operador',is_staff=True);MembroEquipe.objects.create(user=operador,perfil='operador');c.force_login(operador)
  self.assertEqual(c.get(self.u('equipe')).status_code,403);self.assertEqual(c.get(self.u('escola')).status_code,404)
 def test_equipe_painel_historico_exportacoes_guias_e_autoria(self):
  self.client.force_login(self.admin);r=self.client.post(self.u('equipe_cliente',self.cliente.pk),{'acao':'enviar',f'quantidade_{self.alface.pk}':'2'})
  self.assertEqual(r.status_code,200,r.content);pk=r.json()['pedido']['id'];self.assertEqual(Pedido.history.first().history_user,self.admin)
  d=self.client.get(self.u('equipe')).json();self.assertEqual(d['total_centavos'],500);self.assertEqual(len(d['pedidos']),1)
  self.assertEqual(len(self.client.get(self.u('equipe_historico',self.cliente.pk)).json()['pedidos']),1)
  for n,old,args in [('relatorio','relatorio_geral_xlsx',[]),('relatorio_cliente','relatorio_cliente_xlsx',[self.cliente.pk])]:
   raw=body(self.client.get(self.u(n,args[0] if args else None)));legacy=body(self.client.get(reverse(old,args=args)))
   self.assertEqual(celulas(raw),celulas(legacy))
  with patch('reportlab.rl_config.invariant',True):
   self.assertEqual(body(self.client.get(self.u('guia',pk))),body(self.client.get(reverse('guia_pedido',args=[pk]))))
   self.assertEqual(body(self.client.get(self.u('guias'))),body(self.client.get(reverse('guias_entrega'))))
  self.assertFalse(__import__('recibos.models',fromlist=['Entrega']).Entrega.objects.exists())
 def test_falha_apos_remover_itens_restaura_pedido_e_historico(self):
  self.enviar();antes=list(ItemPedido.objects.values_list('id','quantidade','preco'));history=ItemPedido.history.count()
  original=ItemPedido.objects.create
  def falhar(**kwargs):
   if kwargs['produto'].pk==self.tomate.pk:raise __import__('django.core.exceptions',fromlist=['ValidationError']).ValidationError('Falha fictícia após primeiro item')
   return original(**kwargs)
  with patch.object(ItemPedido.objects,'create',side_effect=falhar):
   r=self.enviar({'acao':'enviar',f'quantidade_{self.alface.pk}':'2',f'quantidade_{self.tomate.pk}':'1'})
  self.assertEqual(r.status_code,422);self.assertEqual(list(ItemPedido.objects.values_list('id','quantidade','preco')),antes)
  self.assertEqual(ItemPedido.history.count(),history)
 def test_exportacao_filtrada_vazia_nao_amplia_selecao(self):
  self.enviar();self.client.force_login(self.admin)
  q={'entrega':'2027-01-04','estado':'ativo','cliente':self.cliente.pk}
  self.assertEqual(self.client.get(self.u('equipe'),q).json()['pedidos'],[])
  self.assertEqual(self.client.get(self.u('guias'),q).status_code,422)
  cells=celulas(body(self.client.get(self.u('relatorio'),q)))
  self.assertFalse(any(str(self.cliente) in str(row) for row in cells['Pedidos'][5:]))
 def test_conselho_consulta_auditoria_sem_pedidos(self):
  u=User.objects.create_user('conselho',is_staff=True);MembroEquipe.objects.create(user=u,perfil='conselho_fiscal');self.client.force_login(u)
  self.assertEqual(self.client.get(self.u('auditoria')).status_code,200)
  self.assertEqual(self.client.get(self.u('equipe')).status_code,403)

class APICadastrosTests(Base):
 def setUp(self):
  super().setUp();self.client.force_login(self.admin)
 def u(self,tipo,pk=None):return reverse('api_pedidos_catalogo_item',args=[tipo,pk]) if pk else reverse('api_pedidos_catalogo',args=[tipo])
 def test_formularios_nativos_listas_e_perfis(self):
  for t in ('clientes','produtos','contratos','chamadas','equipe'):
   r=self.client.get(self.u(t));self.assertEqual(r.status_code,200,(t,r.content));self.assertTrue(r.json()['formulario'])
  admin=User.objects.create_user('administrativo',is_staff=True);MembroEquipe.objects.create(user=admin,perfil='administrativo');self.client.force_login(admin)
  self.assertEqual(self.client.get(self.u('clientes')).status_code,200);self.assertEqual(self.client.get(self.u('equipe')).status_code,403)
 def test_criar_cliente_senha_unica_bloquear_desbloquear(self):
  r=self.client.post(self.u('clientes'),{'acao':'salvar','nome':'Escola C FICTÍCIA','usuario':'escola-c','senha':'Senha-ficticia-2026!','email':'','telefone':'','documento':'','programa':'','endereco':'Rua fictícia','observacoes':''})
  self.assertEqual(r.status_code,200,r.content);pk=r.json()['objeto']['id'];self.assertTrue(Cliente.objects.get(pk=pk).trocar_senha)
  u=reverse('api_pedidos_credenciais');d=self.client.post(u).json()['credenciais'];self.assertEqual(d['usuario'],'escola-c');self.assertIsNone(self.client.post(u).json()['credenciais'])
  for expected in (False,True):
   self.assertEqual(self.client.post(self.u('clientes',pk),{'acao':'acesso'}).status_code,200);self.assertEqual(Cliente.objects.get(pk=pk).ativo,expected)
  self.assertEqual(self.client.post(self.u('clientes',pk),{'acao':'nova_senha'}).status_code,200)
 def test_produto_contrato_cotas_e_rollback(self):
  r=self.client.post(self.u('produtos'),{'acao':'salvar','nome':'Produto FICTICIO','unidade':'un','preco_padrao':'3,50','ativo':'on'})
  self.assertEqual(r.status_code,200,r.content);self.assertEqual(Produto.objects.get(pk=r.json()['objeto']['id']).preco_padrao,Decimal('3.50'))
  u=self.u('contratos',self.contrato.pk)
  r=self.client.post(u,{'acao':'salvar','cliente':self.cliente.pk,'chamada':self.chamada.pk,'numero':'CONTRATO FICTICIO','inicio':'2026-01-01','fim':'2026-12-31','observacoes':''})
  self.assertEqual(r.status_code,200,r.content)
  r=self.client.post(u,{'acao':'cotas',f'ativo_{self.alface.pk}':'on',f'quantidade_{self.alface.pk}':'12',f'preco_{self.alface.pk}':'3'})
  self.assertEqual(r.status_code,200,r.content);self.cp_alface.refresh_from_db();self.assertEqual(self.cp_alface.quantidade_total,12)
  with em(SEGUNDA):servicos.salvar_pedido(self.cliente,{self.alface.pk:Decimal(5)})
  self.assertEqual(self.client.post(u,{'acao':'cotas',f'ativo_{self.alface.pk}':'on',f'quantidade_{self.alface.pk}':'1',f'preco_{self.alface.pk}':'0'}).status_code,422)
  self.cp_alface.refresh_from_db();self.assertEqual(self.cp_alface.preco,3)
 def test_equipe_auto_protecao_e_campos_nativos(self):
  r=self.client.post(self.u('equipe'),{'acao':'salvar','nome':'Equipe FICTICIA','usuario':'nova-equipe','senha':'Acesso-ficticio-2026!','perfil':'administrativo','email':''})
  self.assertEqual(r.status_code,200,r.content);pk=r.json()['objeto']['id'];self.assertFalse(User.objects.get(pk=pk).is_superuser)
  self.assertEqual(self.client.post(reverse('api_pedidos_credenciais')).json()['credenciais']['nome'],'Equipe FICTICIA')
  self.assertEqual(self.client.post(self.u('equipe',self.admin.pk),{'acao':'acesso'}).status_code,422)
  self.assertEqual(self.client.post(self.u('equipe',self.admin.pk),{'acao':'salvar','nome':'Admin','usuario':'admin','perfil':'administrativo','email':''}).status_code,422)
 def test_importacao_tsv_sintetica_reenvio_sem_ler_corpus(self):
  from pathlib import Path
  from uuid import uuid4
  from django.conf import settings
  from django.core.management import call_command
  d=Path(settings.MEDIA_ROOT)/('importacao-FICTICIA-'+uuid4().hex);d.mkdir(parents=True)
  produtos=d/'produtos-FICTICIOS.tsv';clientes=d/'clientes-FICTICIOS.tsv'
  produtos.write_text('NOME\tUNIDADE\nPRODUTO IMPORTADO FICTICIO\tun\n')
  clientes.write_text('FANTASIA\tCNPJ\tPFONE1\tFONE1\tENDERECO\tBAIRRO\tCEP\nESCOLA IMPORTADA FICTICIA\t\t00\t00000000\tRua ficticia\tEnsaio\t00000000\n')
  try:
   for _ in range(2):call_command('importar_dados',produtos=produtos,clientes=clientes,senha='Acesso-FICTICIO-2026!',stdout=io.StringIO())
   self.assertEqual(Produto.objects.filter(nome='PRODUTO IMPORTADO FICTICIO').count(),1)
   escola=Cliente.objects.get(nome='ESCOLA IMPORTADA FICTICIA');self.assertTrue(escola.trocar_senha)
   self.assertTrue(escola.user.check_password('Acesso-FICTICIO-2026!'))
  finally:produtos.unlink();clientes.unlink();d.rmdir()
 def test_chamada_criacao_adicao_cotas_planilha(self):
  r=self.client.post(self.u('chamadas'),{'acao':'salvar','nome':'Chamada FICTICIA 2027','inicio':'2027-01-01','fim':'2027-12-31','observacoes':'Fictícia'})
  self.assertEqual(r.status_code,200,r.content);pk=r.json()['objeto']['id'];self.assertEqual(self.client.post(self.u('chamadas',pk),{'acao':'adicionar','clientes':[self.cliente.pk]}).status_code,200)
  d=self.client.get(self.u('chamadas',pk));self.assertEqual(d.status_code,200,d.content);self.assertEqual(len(d.json()['contratos']),1)
  self.assertEqual(self.client.get(reverse('api_pedidos_planilha',args=[pk])).status_code,200)
