"""Fictitious inputs, native services, real authorization boundaries."""
import io,json
from datetime import date
from decimal import Decimal as D
from unittest.mock import patch
from django.test import Client
from django.urls import reverse
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from .tests import Base,ENTREGA
from .models import (Fornecimento,Compromisso,Comprador,Empenho,ItemProgramado,NotaFiscal,Lancamento,RegraLimite)
from . import servicos as s
from pedidos.models import User,MembroEquipe,Cliente,Pedido,ItemPedido

def fonte(nome='FONTE-FICTICIA.pdf'):return SimpleUploadedFile(nome,b'%PDF-1.4\nFONTE INTEIRAMENTE FICTICIA')
class APILote04Tests(Base):
 def setUp(self):
  super().setUp();self.client.force_login(self.administrativo)
  for c in (self.ana,self.beto):Compromisso.objects.create(cooperado=c,produto=self.alface,programa=self.pnae)
  self.comprador=Comprador.objects.create(nome='COMPRADOR FICTICIO',programa=self.pnae)
  self.empenho=Empenho.objects.create(comprador=self.comprador,numero='EMP-FICTICIO',inicio=ENTREGA,fim=ENTREGA,criado_por=self.admin)
  s.salvar_cronograma(self.empenho,{(ENTREGA,self.alface.pk):D('10')})
  self.q='?entrega='+ENTREGA.isoformat()+'&programa='+str(self.pnae.pk)
 def u(self,name,pk=None):return reverse('api_fornecimentos_'+name,args=[] if pk is None else [pk])
 def preparar(self):return self.client.get(self.u('distribuir')+self.q).json()
 def token(self):return self.preparar()['acoes'][0]['campos'][0]['valor']
 def aplicar(self,token=None,qa='5',qb='5'):
  return self.client.post(self.u('distribuir')+self.q,{'acao':'aplicar','preparacao':token or self.token(),f'q_{self.alface.pk}_{self.ana.pk}':qa,f'q_{self.alface.pk}_{self.beto.pk}':qb})
 def test_previa_leitura_origem_programa_data_vazio_sem_escrita(self):
  n=Fornecimento.objects.count();h=Fornecimento.history.count();d=self.preparar();self.assertEqual(d['tabelas'][0]['linhas'][0]['pedido'],'10.00')
  self.assertTrue(d['tabelas'][0]['linhas'][0]['fontes_empenhos']);self.assertEqual((Fornecimento.objects.count(),Fornecimento.history.count()),(n,h))
  self.assertEqual(self.client.get(self.u('distribuir'),{'programa':'999999','entrega':ENTREGA.isoformat()}).status_code,404)
  self.assertEqual(self.client.get(self.u('distribuir'),{'programa':self.pnae.pk,'entrega':'ruim'}).status_code,422)
  self.assertEqual(self.client.get(self.u('distribuir'),{'programa':self.pnae.pk,'entrega':'2027-01-04'}).json()['tabelas'][0]['linhas'],[])
 def test_rateio_parcial_reenvio_atualizado_e_saldo(self):
  t=self.token();r=self.aplicar(t,qa='3',qb='2');self.assertEqual(r.status_code,200,r.content);self.assertEqual(Fornecimento.objects.count(),2)
  self.assertEqual(s.demanda_da_entrega(ENTREGA,self.pnae)[0]['falta'],5)
  self.assertEqual(self.aplicar(t).status_code,422);self.assertEqual(Fornecimento.objects.count(),2)
  self.assertEqual(self.aplicar(qa='2',qb='3').status_code,200);self.assertEqual(s.demanda_da_entrega(ENTREGA,self.pnae)[0]['falta'],0)
 def test_previa_alterada_por_cronograma_precos_compromissos(self):
  t=self.token();s.salvar_cronograma(self.empenho,{(ENTREGA,self.alface.pk):D(8)},'Ajuste fictício da fonte de demanda')
  self.assertEqual(self.aplicar(t).status_code,422);self.assertFalse(Fornecimento.objects.exists())
  t=self.token();self.geral.taxa=5;self.geral.save();self.assertEqual(self.aplicar(t,qa='4',qb='4').status_code,422)
  t=self.token();Compromisso.objects.filter(cooperado=self.beto).delete();self.assertEqual(self.aplicar(t,qa='8',qb='0').status_code,422)
 def test_falha_segundo_item_rollback_total_e_historico(self):
  original=s.atribuir;count=[0]
  def falhar(**kw):
   count[0]+=1
   if count[0]==2:raise ValidationError('Falha fictícia no segundo item')
   return original(**kw)
  with patch.object(s,'atribuir',side_effect=falhar):r=self.aplicar()
  self.assertEqual(r.status_code,422);self.assertFalse(Fornecimento.objects.exists());self.assertEqual(Fornecimento.history.count(),0)
 def test_limite_precision_excesso_token_e_outro_usuario(self):
  self.assertEqual(self.aplicar(qa='10',qb='1').status_code,422)
  self.assertEqual(self.aplicar(qa='nan',qb='0').status_code,422)
  t=self.token();self.client.force_login(self.admin);self.assertEqual(self.aplicar(t).status_code,422)
  RegraLimite.objects.create(programa=self.pnae,exercicio=2026,limite=D(10),bloquear=True)
  self.assertEqual(self.aplicar(qa='5',qb='5').status_code,422);self.assertFalse(Fornecimento.objects.exists())
 def test_fluxo_cooperado_ajuste_entrega_parcial_conferencia_extrato(self):
  self.aplicar();f=Fornecimento.objects.get(cooperado=self.ana);self.client.force_login(self.ana.user)
  self.assertEqual(self.client.post(self.u('detalhe',f.pk),{'acao':'ajuste','quantidade':'4','motivo':'Ajuste fictício por disponibilidade'}).status_code,200)
  f.refresh_from_db();self.assertEqual(f.status,'ajuste');self.assertEqual(s.demanda_da_entrega(ENTREGA,self.pnae)[0]['distribuido'],9)
  self.client.force_login(self.administrativo)
  for data in ({'acao':'aprovar_ajuste'},{'acao':'entrega','quantidade':'3','motivo':'Entrega parcial fictícia'},{'acao':'conferir','quantidade':'2','motivo':'Divergência fictícia na qualidade'}):
   r=self.client.post(self.u('detalhe',f.pk),data);self.assertEqual(r.status_code,200,r.content)
  f.refresh_from_db();self.assertEqual(f.status,'conferido');self.assertEqual(f.quantidade_aceita,2);self.assertTrue(f.entrega_parcial());self.assertEqual(f.valor_liquido(),D('5.40'))
  self.assertEqual(f.history.first().history_user,self.administrativo)
  self.assertEqual(s.extrato(self.ana)[1]['liquido'],D('5.40'))
 def test_entrega_maior_nao_contorna_limite_configurado(self):
  RegraLimite.objects.create(programa=self.pnae,exercicio=2026,limite=D(20),bloquear=True)
  f,_=self.pedir(quantidade='5');self.client.force_login(self.ana.user)
  self.client.post(self.u('detalhe',f.pk),{'acao':'confirmar'});self.client.force_login(self.administrativo)
  r=self.client.post(self.u('detalhe',f.pk),{'acao':'entrega','quantidade':'8'})
  self.assertEqual(r.status_code,422);f.refresh_from_db();self.assertEqual(f.status,'confirmado');self.assertIsNone(f.quantidade_entregue)
 def test_cancelamento_recusa_restauram_falta(self):
  self.aplicar();a=Fornecimento.objects.get(cooperado=self.ana);b=Fornecimento.objects.get(cooperado=self.beto)
  self.client.force_login(self.ana.user);self.assertEqual(self.client.post(self.u('detalhe',a.pk),{'acao':'recusar','motivo':'Recusa fictícia por indisponibilidade'}).status_code,200)
  self.client.force_login(self.administrativo);self.assertEqual(self.client.post(self.u('detalhe',b.pk),{'acao':'cancelar','motivo':'Cancelamento fictício pela equipe'}).status_code,200)
  self.assertEqual(s.demanda_da_entrega(ENTREGA,self.pnae)[0]['falta'],10)
 def test_pedido_ativo_alterado_cancelado_reflete_demanda(self):
  c=Cliente.objects.create(user=User.objects.create_user('escola-ficticia'),nome='ESCOLA FICTICIA',programa=self.pnae)
  p=Pedido.objects.create(cliente=c,data_entrega=ENTREGA);i=ItemPedido.objects.create(pedido=p,produto=self.alface,quantidade=2,preco=1)
  self.assertEqual(s.demanda_da_entrega(ENTREGA,self.pnae)[0]['pedido'],12)
  t=self.token();i.quantidade=3;i.save();self.assertEqual(self.aplicar(t).status_code,422)
  p.status='cancelado';p.save();self.assertEqual(s.demanda_da_entrega(ENTREGA,self.pnae)[0]['pedido'],10)
 def test_dois_cooperados_url_post_documentos_sem_leitura_cruzada(self):
  a,_=self.pedir();b,_=self.pedir(cooperado=self.beto);self.ciclo_completo(b)
  n=NotaFiscal.objects.create(cooperado=self.beto,numero='B-FICTICIA',emissao=ENTREGA,valor=30,enviada_por=self.beto.user,arquivo=fonte());n.fornecimentos.add(b)
  l=Lancamento.objects.create(cooperado=self.beto,data=ENTREGA,tipo='repasse',valor=1,descricao='PIX FICTICIO',criado_por=self.admin,comprovante=fonte())
  self.client.force_login(self.ana.user)
  for name,pk in [('detalhe',b.pk),('nota',n.pk),('nota_arquivo',n.pk),('comprovante',l.pk)]:self.assertEqual(self.client.get(self.u(name,pk)).status_code,404,name)
  self.assertEqual(self.client.post(self.u('detalhe',b.pk),{'acao':'confirmar'}).status_code,404)
  self.assertEqual(self.client.post(self.u('minhas_notas'),{'acao':'enviar','numero':'A','emissao':ENTREGA.isoformat(),'valor':'30','arquivo':fonte(),'fornecimentos':[b.pk]}).status_code,422)
  self.assertEqual(self.client.get(self.u('meus'),{'cooperado':self.beto.pk}).status_code,404)
 def test_nota_cadastro_validadores_conferencia_sem_repasse_automatico(self):
  f,_=self.pedir();self.ciclo_completo(f);self.client.force_login(self.ana.user)
  data={'acao':'enviar','numero':'NF-FICTICIA','emissao':ENTREGA.isoformat(),'valor':'30','arquivo':fonte(),'fornecimentos':[f.pk]}
  r=self.client.post(self.u('minhas_notas'),data);self.assertEqual(r.status_code,200,r.content);pk=r.json()['nota']['id'];self.assertEqual(Lancamento.objects.count(),0)
  self.client.force_login(self.administrativo);self.assertEqual(self.client.post(self.u('nota',pk),{'status':'corrigir'}).status_code,422)
  self.assertEqual(self.client.post(self.u('nota',pk),{'status':'aprovada','parecer':'Conferência documental fictícia'}).status_code,200)
  self.assertEqual(Lancamento.objects.count(),0);self.assertEqual(s.extrato(self.ana)[1]['liquido'],D(27))
  a=self.client.get(self.u('nota_arquivo',pk));b=self.client.get(reverse('nota_arquivo',args=[pk]));self.assertEqual(b''.join(a.streaming_content),b''.join(b.streaming_content))
 def test_extrato_lancamento_comprovante_e_valores_nativos(self):
  f,_=self.pedir();self.ciclo_completo(f)
  r=self.client.post(self.u('extrato',self.ana.pk),{'acao':'lancar','tipo':'repasse','data':ENTREGA.isoformat(),'valor':'7','descricao':'Repasse FICTICIO','comprovante':fonte()});self.assertEqual(r.status_code,200,r.content)
  self.assertEqual(s.extrato(self.ana)[1]['a_receber'],20);l=Lancamento.objects.get();self.assertEqual(l.history.first().history_user,self.administrativo)
  self.client.force_login(self.ana.user);self.assertEqual(self.client.get(self.u('meu_extrato')).status_code,200)
  self.assertEqual(self.client.post(self.u('meu_extrato'),{'tipo':'repasse','valor':'99'}).status_code,403)
 def test_perfis_consulta_tesouraria_e_negados(self):
  for profile,write in [('conselho_fiscal',False),('tesoureiro',True),('direcao',False),('operador',False)]:
   u=User.objects.create_user('f04-'+profile,is_staff=True);MembroEquipe.objects.create(user=u,perfil=profile);self.client.force_login(u)
   r=self.client.get(self.u('distribuir')+self.q);self.assertEqual(r.status_code,403 if profile=='operador' else 200)
   if r.status_code==200:self.assertEqual(bool(r.json()['acoes']),write)
  self.client.force_login(self.ana.user);self.assertEqual(self.client.get(self.u('portal')).status_code,200)
 def test_csrf_senha_provisoria_expiracao_anexo_invalido(self):
  c=Client(enforce_csrf_checks=True);c.force_login(self.administrativo);self.assertEqual(c.post(self.u('distribuir')+self.q,{}).status_code,403)
  self.client.force_login(self.ana.user);self.ana.trocar_senha=True;self.ana.save();self.assertEqual(self.client.get(self.u('portal')).status_code,403)
  self.client.logout();self.assertEqual(self.client.get(self.u('portal')).status_code,401)
 def test_cadastros_precos_cronograma_compromissos_e_permissoes(self):
  self.client.force_login(self.admin)
  for t in ('compradores','empenhos','tabelas','grupos','programas','limites'):
   self.assertEqual(self.client.get(reverse('api_fornecimentos_catalogo',args=[t])).status_code,200,t)
  u=reverse('api_fornecimentos_catalogo_item',args=['empenhos',self.empenho.pk])
  self.assertEqual(self.client.post(u,{'acao':'cronograma',f'q_{self.alface.pk}_20261026':'8'}).status_code,422)
  self.assertEqual(self.client.post(u,{'acao':'cronograma',f'q_{self.alface.pk}_20261026':'8','motivo':'Cronograma ajustado por fonte fictícia'}).status_code,200)
  self.assertEqual(self.empenho.itens.get().quantidade,8)
  u=reverse('api_fornecimentos_catalogo_item',args=['tabelas',self.geral.pk]);self.assertEqual(self.client.post(u,{'acao':'precos',f'preco_{self.alface.pk}':'3,50',f'preco_{self.tomate.pk}':'5'}).status_code,200)
  self.assertEqual(s.preco_para(self.ana,self.alface,ENTREGA).preco,D('3.50'))
  self.assertEqual(self.client.post(self.u('compromissos',self.ana.pk),{'c':[f'{self.pnae.pk}_{self.tomate.pk}']}).status_code,200)
  self.client.force_login(self.direcao);self.assertEqual(self.client.post(self.u('compromissos',self.ana.pk),{'c':[]}).status_code,403)
 def test_cotas_periodos_filtros_e_anexos_invalidos(self):
  self.assertEqual(self.client.get(self.u('cotas'),{'ano':'inválido'}).status_code,422)
  self.assertEqual(self.client.get(self.u('extrato',self.ana.pk),{'inicio':'2026-12-31','fim':'2026-01-01'}).status_code,422)
  self.assertEqual(self.client.get(self.u('lista'),{'situacao':'impossivel'}).status_code,422)
  f,_=self.pedir();self.ciclo_completo(f);self.client.force_login(self.ana.user)
  self.assertEqual(self.client.post(self.u('minhas_notas'),{'acao':'enviar','numero':'erro','emissao':ENTREGA.isoformat(),'valor':'-1','arquivo':fonte('mal.exe'),'fornecimentos':[f.pk]}).status_code,422)

 def test_grade_precos_inclui_inativo_e_legado_rateio_recusa_previa_antiga(self):
  self.client.force_login(self.admin);self.alface.ativo=False;self.alface.save()
  u=reverse('api_fornecimentos_catalogo_item',args=['tabelas',self.geral.pk]);d=self.client.get(u).json()
  campos=[a for a in d['acoes'] if a['acao']=='precos'][0]['campos'];self.assertIn(f'preco_{self.alface.pk}',[f['nome'] for f in campos])
  self.alface.ativo=True;self.alface.save();url=reverse('rateio')+self.q;page=self.client.get(url);t=page.context['preparacao']
  s.salvar_cronograma(self.empenho,{(ENTREGA,self.alface.pk):D(8)},'Fonte fictícia alterada após prévia')
  self.client.post(url,{'preparacao':t,f'q_{self.alface.pk}_{self.ana.pk}':'4',f'q_{self.alface.pk}_{self.beto.pk}':'4'})
  self.assertFalse(Fornecimento.objects.exists())
  self.assertEqual(self.client.get(reverse('distribuir'),{'programa':'999999'}).status_code,404)
 def test_equipe_cadastro_nota_nao_amplia_permissao_admin(self):
  f,_=self.pedir();self.ciclo_completo(f)
  self.assertEqual(self.client.post(self.u('notas'),{'acao':'enviar','cooperado':self.ana.pk,'numero':'NF','emissao':str(ENTREGA),'valor':'30','arquivo':fonte()}).status_code,403)
  self.client.force_login(self.admin)
  r=self.client.post(self.u('notas'),{'acao':'enviar','cooperado':self.ana.pk,'numero':'NF','emissao':str(ENTREGA),'valor':'30','arquivo':fonte(),'fornecimentos':[f.pk]});self.assertEqual(r.status_code,200,r.content)
