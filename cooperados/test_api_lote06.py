"""Security boundaries, unchanged native effects and money/link atomicity."""
import io,json,tempfile
from datetime import date
from decimal import Decimal as D
from unittest.mock import patch
from django.test import TestCase,Client,override_settings
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.exceptions import ValidationError
from django.utils import timezone
from pedidos.models import MembroEquipe
from cooperados.models import Cooperado,DocumentoCooperado,UnidadeProdutiva,VinculoUnidade,ParcelaCapital,LancamentoCapital,Setor,Admissao
from cooperados import capital,associados,servicos,importacao
from assembleias.models import Encontro,Presenca,ItemPauta
from assembleias import servicos as reunioes
from atendimento.models import Solicitacao,Mensagem,Aviso,Ciencia
from atendimento import servicos as suporte
from financeiro.models import Conta,Movimento

class GovernancaAPI(TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.o=override_settings(MEDIA_ROOT=self.temp.name);self.o.enable();self.addCleanup(self.o.disable)
  self.admin=self.equipe('admin06','administrador');self.secretaria=self.equipe('secret06','secretario');self.tes=self.equipe('tes06','tesoureiro');self.cf=self.equipe('cf06','conselho_fiscal');self.tecnico=self.equipe('tec06','tecnico');self.operador=self.equipe('oper06','operador')
  self.a=Cooperado.objects.create(nome='A FICTICIO',user=User.objects.create_user('donoa06',password='x'));self.b=Cooperado.objects.create(nome='B FICTICIO',user=User.objects.create_user('donob06',password='x'))
  self.hoje=timezone.localdate();self.conta=Conta.objects.create(nome='BANCO FICTICIO',data_saldo=date(2025,1,1));self.ago=Encontro.objects.create(tipo='ago',status='realizada',data=date(2026,3,1),criado_por=self.admin)
  self.client.force_login(self.admin)
 def equipe(self,n,p):
  u=User.objects.create_user(n,password='x',is_staff=True);MembroEquipe.objects.create(user=u,perfil=p);return u
 def get(self,m,p):return self.client.get('/api/v1/'+m+'/'+p)
 def post(self,m,p,d):return self.client.post('/api/v1/'+m+'/'+p,data=json.dumps(d),content_type='application/json')
 def upload(self,m,p,d):return self.client.post('/api/v1/'+m+'/'+p,d)
 def test_api_nunca_resolve_outro_modulo_admin_ou_acoes_de_pedidos(self):
  for m in ('cooperados','atendimento','assembleias'):
   for p in ('admin/','financeiro/','notas/','cooperados/1/compromissos/','api/v1/contexto/'):
    self.assertEqual(self.get(m,p).status_code,404,(m,p))
 def test_papeis_de_consulta_e_escrita_independentes(self):
  setor=Setor.objects.create(nome='SETOR FICTICIO DE CONSULTA',coordenador=self.a)
  self.assertEqual(self.get('cooperados','setores/').json()['dados']['setores'][0]['id'],setor.pk)
  for user in (self.cf,self.tes,self.secretaria):
   self.client.force_login(user);self.assertEqual(self.get('cooperados','cooperados/').status_code,200)
  self.client.force_login(self.cf);r=self.get('cooperados',f'cooperados/{self.a.pk}/');self.assertEqual(r.json()['acoes'],[]);self.assertEqual(self.post('cooperados',f'capital/{self.a.pk}/subscrever/',{'data':str(self.hoje),'quotas':1}).status_code,403)
  self.client.force_login(self.tes);self.assertEqual(self.post('cooperados',f'cooperados/{self.a.pk}/',{'nome':'NAO'}).status_code,403)
  for user in (self.tecnico,self.operador):
   self.client.force_login(user)
   for m,p in [('cooperados','cooperados/'),('assembleias','assembleias/'),('atendimento','atendimento/')]:self.assertEqual(self.get(m,p).status_code,403)
 def test_portal_usa_titular_e_recusa_id_e_documento_alheio(self):
  d=DocumentoCooperado.objects.create(cooperado=self.b,tipo='outro',arquivo=SimpleUploadedFile('privado.pdf',b'%PDF FICTICIO'))
  self.client.force_login(self.a.user);r=self.get('cooperados','meu-cadastro/?cooperado='+str(self.b.pk));self.assertEqual(r.status_code,200);self.assertEqual(r.json()['dados']['cooperado']['id'],self.a.pk)
  self.assertEqual(self.get('cooperados',f'cooperados/{self.b.pk}/').status_code,403);self.assertEqual(self.get('cooperados',f'cooperados/documentos/{d.pk}/arquivo/').status_code,404)
  self.client.force_login(self.b.user);self.assertEqual(self.get('cooperados',f'cooperados/documentos/{d.pk}/arquivo/').status_code,200)
 def test_cadastro_edita_preservando_historico_e_referencias(self):
  from fornecimentos.models import Lancamento
  l=Lancamento.objects.create(cooperado=self.a,data=self.hoje,tipo='repasse',valor=10,descricao='FICTICIO',criado_por=self.admin)
  before=self.a.history.count();r=self.post('cooperados',f'cooperados/{self.a.pk}/',{'nome':'A ALTERADO FICTICIO','situacao':'ativo'});self.assertEqual(r.status_code,200);self.a.refresh_from_db();l.refresh_from_db();self.assertEqual(l.cooperado_id,self.a.pk);self.assertGreater(self.a.history.count(),before);self.assertIn('A FICTICIO',self.a.history.values_list('nome',flat=True))
 def test_importacao_diagnostico_divergencia_nao_escreve_e_reenvio_mantem(self):
  raw=b'NOME;MATRICULA\nA FICTICIO;NOVO\n';before=self.a.history.count()
  r=self.upload('cooperados','cooperados/importar/',{'acao':'diagnosticar','planilha':SimpleUploadedFile('teste.csv',raw)});self.assertEqual(r.status_code,200);self.assertEqual(r.json()['dados']['resultado']['gravacoes'],0);self.assertTrue(r.json()['dados']['resultado']['diagnostico'][0]['divergencias'])
  for _ in range(2):self.assertEqual(self.upload('cooperados','cooperados/importar/',{'planilha':SimpleUploadedFile('teste.csv',raw)}).status_code,200)
  self.a.refresh_from_db();self.assertEqual(self.a.matricula,'');self.assertEqual(self.a.history.count(),before)
 def test_importacao_erro_tardio_reverte_cooperado_unidade_vinculo_historico(self):
  UnidadeProdutiva.objects.create(nome='UNIDADE FICTICIA',caf_numero='ORIGINAL')
  before=(Cooperado.objects.count(),UnidadeProdutiva.objects.count(),VinculoUnidade.objects.count(),Cooperado.history.count())
  raw=b'NOME;UNIDADE;CAF\nNOVO FICTICIO;NOVA;NOVACAF\nCONFLITO;UNIDADE FICTICIA;DIVERGE\n';r=self.upload('cooperados','cooperados/importar/',{'planilha':SimpleUploadedFile('teste.csv',raw)});self.assertEqual(r.status_code,422);self.assertEqual((Cooperado.objects.count(),UnidadeProdutiva.objects.count(),VinculoUnidade.objects.count(),Cooperado.history.count()),before)
 def test_documento_substituido_permanece_hash_e_upload_invalido_recusado(self):
  p=f'cooperados/{self.a.pk}/documentos/'
  for body in (b'%PDF ANTIGO FICTICIO',b'%PDF NOVO FICTICIO'):
   self.assertEqual(self.upload('cooperados',p,{'tipo':'identidade','arquivo':SimpleUploadedFile('ficticio.pdf',body)}).status_code,200)
  old=DocumentoCooperado.objects.order_by('pk').first();self.assertIsNotNone(old.substituido_em);self.assertEqual(old.arquivo.read(),b'%PDF ANTIGO FICTICIO');self.assertEqual(self.upload('cooperados',p,{'tipo':'identidade','arquivo':SimpleUploadedFile('ruim.exe',b'x')}).status_code,422);self.assertEqual(DocumentoCooperado.objects.count(),2)
 def test_senha_provisoria_e_consulta_unica_por_secretaria(self):
  co=Cooperado.objects.create(nome='SEM ACESSO FICTICIO');self.client.force_login(self.secretaria)
  self.assertEqual(self.post('cooperados',f'cooperados/{co.pk}/criar-acesso/',{}).status_code,200);self.assertEqual(self.post('cooperados',f'cooperados/{co.pk}/criar-acesso/',{}).status_code,422)
  self.assertNotIn('senha',self.get('cooperados','acesso-gerado/').json()['dados']);r=self.post('cooperados','acesso-gerado/',{}).json()['dados']['acesso'];self.assertIn('senha',r);self.assertIsInstance(self.post('cooperados','acesso-gerado/',{}).json()['dados']['acesso'],str)
  co.refresh_from_db();self.client.force_login(co.user)
  for m,p in [('cooperados','meu-cadastro/'),('atendimento','minhas-solicitacoes/'),('assembleias','assembleias/')]:self.assertEqual(self.get(m,p).json()['erro']['codigo'],'senha_provisoria')
 def test_sessao_csrf_cache_e_download_privado(self):
  for m,p in [('cooperados','cooperados/'),('assembleias','assembleias/'),('atendimento','atendimento/')]:
   r=self.get(m,p);self.assertIn('no-store',r.headers['Cache-Control']);self.assertEqual(r.headers['Vary'],'Cookie')
  c=Client(enforce_csrf_checks=True);c.force_login(self.admin);self.assertEqual(c.post('/api/v1/cooperados/capital/chamada/',{}).status_code,403)
  self.client.logout();self.assertEqual(self.get('cooperados','cooperados/').status_code,401)
 def test_capital_parcela_reenvio_objeto_velho_e_rollback_financeiro(self):
  capital.subscrever(self.a,self.admin,data=self.hoje);p=self.a.parcelas_capital.first();old=ParcelaCapital.objects.get(pk=p.pk)
  with patch('cooperados.capital._movimento',side_effect=ValidationError('FALHA FICTICIA')):
   with self.assertRaises(ValidationError):capital.receber_parcela(p,self.admin,data=self.hoje,conta=self.conta)
  p.refresh_from_db();self.assertIsNone(p.pago_em);self.assertEqual(LancamentoCapital.objects.filter(tipo='integralizacao').count(),0)
  capital.receber_parcela(p,self.admin,data=self.hoje,conta=self.conta)
  with self.assertRaises(ValidationError):capital.receber_parcela(old,self.admin,data=self.hoje,conta=self.conta)
  self.assertEqual(Movimento.objects.count(),1)
 def desligado(self):
  self.a.situacao='desligado';self.a.desligamento=date(2025,1,1);self.a.save();LancamentoCapital.objects.create(cooperado=self.a,tipo='integralizacao',valor=150,data=date(2025,1,1),criado_por=self.admin)
 def test_restituicao_precisao_reserva_e_pagamento_atomico(self):
  self.desligado()
  for x in ('NaN','Infinity','0.001'):
   self.assertEqual(self.post('cooperados',f'capital/{self.a.pk}/restituir/',{'encontro':self.ago.pk,'conta':self.conta.pk,'valor':x,'data':str(self.hoje)}).status_code,422)
  capital.programar_restituicao(self.a,self.admin,encontro=self.ago,parcelas=2,primeiro_vencimento=date(2026,3,2))
  with self.assertRaises(ValidationError):capital.restituir(self.a,self.admin,valor=D(1),data=self.hoje,encontro=self.ago,conta=self.conta)
  p=self.a.parcelas_capital.first();old=ParcelaCapital.objects.get(pk=p.pk);capital.pagar_restituicao(p,self.admin,data=self.hoje,conta=self.conta)
  with self.assertRaises(ValidationError):capital.pagar_restituicao(old,self.admin,data=self.hoje,conta=self.conta)
  self.assertEqual(capital.integralizado(self.a),D(75));self.assertEqual(Movimento.objects.count(),1)
 def test_consultas_exportacoes_capital_nao_criam_lancamentos(self):
  for p in ('capital/','capital/livro-de-matricula/',f'capital/{self.a.pk}/','cooperados/importar/modelo.xlsx'):
   self.assertEqual(self.get('cooperados',p).status_code,200)
  self.assertEqual(Movimento.objects.count(),0);self.assertEqual(LancamentoCapital.objects.count(),0)
 def test_atendimento_titular_nunca_recebe_nota_prazo_historico_interno(self):
  s=suporte.abrir(cooperado=self.a,usuario=self.a.user,categoria='outro',assunto='FICTICIO',texto='ABERTURA')
  suporte.responder_equipe(s,self.admin,texto='SEGREDO EQUIPE',interna=True,status='aberta',prazo=self.hoje,prioridade='normal');self.client.force_login(self.a.user)
  raw=self.get('atendimento',f'minhas-solicitacoes/{s.pk}/').content.decode();self.assertNotIn('SEGREDO EQUIPE',raw);self.assertNotIn('prazo',raw);self.assertNotIn('history',raw);self.assertEqual(self.get('atendimento',f'atendimento/{s.pk}/').status_code,403)
  self.client.force_login(self.b.user);self.assertEqual(self.get('atendimento',f'minhas-solicitacoes/{s.pk}/').status_code,404);self.assertEqual(self.post('atendimento',f'minhas-solicitacoes/{s.pk}/',{'texto':'INVASAO'}).status_code,404)
 def test_anexo_interno_e_aviso_de_outro_grupo_inacessiveis(self):
  from cooperados.models import GrupoCooperado
  g=GrupoCooperado.objects.create(nome='FICTICIO');self.a.grupo=g;self.a.save();a=Aviso.objects.create(titulo='PRIVADO',texto='FICTICIO',grupo=g,publicado_por=self.admin,anexo=SimpleUploadedFile('privado.pdf',b'%PDF'))
  s=suporte.abrir(cooperado=self.a,usuario=self.a.user,categoria='outro',assunto='FICTICIO',texto='ABERTURA');m=Mensagem.objects.create(solicitacao=s,autor=self.admin,texto='INTERNA',interna=True,anexo=SimpleUploadedFile('interno.pdf',b'%PDF'))
  for user in (self.a.user,self.b.user):
   self.client.force_login(user);self.assertEqual(self.get('atendimento',f'atendimento/mensagens/{m.pk}/anexo/').status_code,404)
  self.client.force_login(self.b.user);self.assertNotIn('PRIVADO',self.get('atendimento','avisos/').content.decode());self.assertEqual(self.get('atendimento',f'avisos/{a.pk}/anexo/').status_code,404);self.assertEqual(self.post('atendimento',f'avisos/{a.pk}/ciente/',{}).status_code,404)
 def test_atendimento_contadores_cf_nao_marca_visto_e_ciencia_unica(self):
  s=suporte.abrir(cooperado=self.a,usuario=self.a.user,categoria='outro',assunto='FICTICIO',texto='ABERTURA');self.client.force_login(self.cf);self.get('atendimento',f'atendimento/{s.pk}/');s.refresh_from_db();self.assertTrue(s.novidade_equipe)
  self.client.force_login(self.secretaria);self.get('atendimento',f'atendimento/{s.pk}/');s.refresh_from_db();self.assertFalse(s.novidade_equipe)
  a=Aviso.objects.create(titulo='FICTICIO',texto='FICTICIO',publicado_por=self.admin);self.client.force_login(self.a.user)
  for _ in range(2):self.assertEqual(self.post('atendimento',f'avisos/{a.pk}/ciente/',{}).status_code,200)
  self.assertEqual(Ciencia.objects.count(),1)
 def test_assembleia_campos_prefixados_presencas_multiplas_e_configuracao(self):
  Presenca.objects.create(encontro=self.ago,cooperado=self.a,nome=self.a.nome)
  en=reunioes.criar_encontro(usuario=self.admin,tipo='ago',data=self.hoje,titulo='FICTICIO');item=en.pauta.first() or ItemPauta.objects.create(encontro=en,titulo='PAUTA',ordem=1);r=self.get('assembleias',f'assembleias/{en.pk}/');self.assertEqual(r.status_code,200)
  action=next(a for a in r.json()['acoes'] if a['titulo']=='Salvar pauta '+str(item.pk));self.assertIn('i'+str(item.pk)+'-titulo',[f['nome'] for f in action['campos']])
  self.assertEqual(self.post('assembleias',f'assembleias/{en.pk}/',{'acao':'presenca','presente':list(en.presencas.values_list('pk',flat=True))}).status_code,200);self.assertEqual(en.presencas.filter(presente=True).count(),2)
  self.client.force_login(self.cf);self.assertEqual(self.post('assembleias',f'assembleias/{en.pk}/',{'acao':'salvar_ata','texto':'NAO'}).status_code,403);self.assertEqual(self.get('assembleias','assembleias/cooperativa/').status_code,403)
 def test_ata_travada_reabre_com_motivo_preserva_arquivo_e_versao(self):
  en=reunioes.criar_encontro(usuario=self.admin,tipo='ago',data=self.hoje,titulo='FICTICIO');en.texto='ATA FICTICIA';en.status='realizada';en.save();path=f'assembleias/{en.pk}/'
  self.assertEqual(self.upload('assembleias',path,{'acao':'assinar','arquivo':SimpleUploadedFile('ata.pdf',b'%PDF ATA FICTICIA')}).status_code,200);en.refresh_from_db();old=en.arquivo.name;before=en.history.count()
  self.assertEqual(self.post('assembleias',path,{'acao':'salvar_ata','texto':'NAO'}).status_code,422);self.assertEqual(self.post('assembleias',path,{'acao':'reabrir','motivo':''}).status_code,422);self.assertEqual(self.post('assembleias',path,{'acao':'reabrir','motivo':'CORRECAO FICTICIA'}).status_code,200);en.refresh_from_db();self.assertEqual(en.arquivo.name,old);self.assertGreater(en.history.count(),before);self.assertTrue(any('anterior' in f['titulo'] for f in self.get('assembleias',path).json()['arquivos']))

 def test_ata_versao_autenticada_vinculada_ao_encontro_sem_caminho_exposto(self):
  en=reunioes.criar_encontro(usuario=self.admin,tipo='ago',data=self.hoje,titulo='VERSAO FICTICIA');en.texto='ATA FICTICIA';en.status='realizada';en.arquivo=SimpleUploadedFile('antiga.pdf',b'%PDF ANTIGA');en.save();h=en.history.first();url=f'assembleias/{en.pk}/versoes/{h.history_id}/arquivo/'
  self.assertEqual(self.get('assembleias',url).status_code,200);self.assertEqual(self.get('assembleias',url.removesuffix('arquivo/')).json()['dados']['versao']['texto'],'ATA FICTICIA');self.assertEqual(self.get('assembleias',f'assembleias/{self.ago.pk}/versoes/{h.history_id}/arquivo/').status_code,404)
  self.client.force_login(self.a.user);self.assertEqual(self.get('assembleias',url).status_code,403)

 def test_paginacao_cooperados_nao_trunca_resultado_nem_gera_financeiro(self):
  for i in range(25):Cooperado.objects.create(nome=f'PAGINA FICTICIA {i:02d}')
  r=self.get('cooperados','cooperados/?q=PAGINA');self.assertEqual(len(r.json()['dados']['cooperados']),20);self.assertEqual(r.json()['paginacao']['total'],25)
  r=self.get('cooperados','cooperados/?q=PAGINA&pagina=2');self.assertEqual(len(r.json()['dados']['cooperados']),5);self.assertEqual(self.get('cooperados','cooperados/?q=PAGINA&pagina=99').status_code,422);self.assertEqual(Movimento.objects.count(),0)

 def test_chamada_nao_confunde_subscricao_de_admissao_na_mesma_assembleia(self):
  capital.subscrever(self.a,self.admin,data=self.ago.data,encontro=self.ago)
  n=capital.chamada_extraordinaria(self.ago,self.admin,quotas=1,parcelas=2,primeiro_vencimento=self.hoje)
  self.assertEqual(n,2)
  with self.assertRaises(ValidationError):capital.chamada_extraordinaria(self.ago,self.admin,quotas=1,parcelas=2,primeiro_vencimento=self.hoje)

 def test_formulario_nao_desclassifica_nota_interna_ao_mudar_situacao(self):
  s=suporte.abrir(cooperado=self.a,usuario=self.a.user,categoria='outro',assunto='FICTICIO',texto='ABERTURA');before=s.mensagens.count()
  r=self.post('atendimento',f'atendimento/{s.pk}/',{'texto':'SEGREDO INTERNO','interna':True,'status':'aprovada','prioridade':'normal'});self.assertEqual(r.status_code,422);self.assertEqual(s.mensagens.count(),before);s.refresh_from_db();self.assertEqual(s.status,'aberta')

 def test_presencas_ids_da_reuniao_diferentes_do_cooperado_e_justificativas(self):
  Presenca.objects.create(encontro=self.ago,cooperado=self.a,nome=self.a.nome)
  en=reunioes.criar_encontro(usuario=self.admin,tipo='ago',data=self.hoje,titulo='PRESENCA FICTICIA');pa=en.presencas.get(cooperado=self.a);pb=en.presencas.get(cooperado=self.b);self.assertNotEqual(pa.pk,self.a.pk)
  r=self.get('assembleias',f'assembleias/{en.pk}/').json();a=next(x for x in r['acoes'] if x['acao']=='presenca');f=next(x for x in a['campos'] if x['nome']=='presente');self.assertEqual({o['id'] for o in f['opcoes']},{pa.pk,pb.pk})
  self.assertEqual(self.post('assembleias',f'assembleias/{en.pk}/',{'acao':'presenca','presente':[pa.pk],'just_'+str(pb.pk):'AUSENCIA FICTICIA'}).status_code,200);pa.refresh_from_db();pb.refresh_from_db();self.assertTrue(pa.presente);self.assertFalse(pb.presente);self.assertEqual(pb.justificativa,'AUSENCIA FICTICIA')
  self.assertEqual(self.post('assembleias',f'assembleias/{en.pk}/',{'acao':'presenca','presente':[self.ago.presencas.first().pk]}).status_code,422)
 def test_capital_desligado_e_desligamento_concluido_nao_oferecem_acoes_incompativeis(self):
  self.desligado();r=self.get('cooperados',f'capital/{self.a.pk}/').json();titles={a['titulo'] for a in r['acoes']};self.assertNotIn('Subscrever quotas',titles);self.assertNotIn('Transferir quotas',titles);self.assertEqual(r['dados']['capital_a_restituir_centavos'],15000);self.assertNotIn('a_integralizar',r['dados'])
