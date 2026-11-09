"""Financial v1 projections preserve native money, provenance and atomic decisions."""
import json,io
from decimal import Decimal as D
from unittest.mock import patch
from django.test import Client
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from pedidos.models import MembroEquipe
from .tests import Base
from .models import LinhaExtrato,Movimento,Conta,ItemOrcamento,Projeto
from . import servicos,extrato
P='/api/v1/financeiro/'
CSV=b'Data;Descricao;Valor\n09/11/2026;FICTICIO A;-25,50\n09/11/2026;FICTICIO B;40,00\n'
class APIFinanceiroTests(Base):
 def setUp(self):super().setUp();self.client.force_login(self.admin)
 def post(self,path,data):return self.client.post(P+path,data=json.dumps(data),content_type='application/json')
 def importar(self,data=CSV):return self.client.post(P+'extrato/',{'conta':self.banco.pk,'arquivo':SimpleUploadedFile('FICTICIO.csv',data)})
 def test_consultas_valores_filtros_e_ausencia_escrita(self):
  m=self.lancar(valor='25.50');before=(Movimento.objects.count(),Movimento.history.count(),LinhaExtrato.objects.count(),ItemOrcamento.objects.count())
  for url in ('','lancamentos/','lancamentos/?situacao=todos&q=inexistente','contas/','extrato/','resultado/?ano=2026','fluxo/?ano=2026','orcamento/?ano=2026','projecao/','viabilidade/','sobras/?ano=2026','exportar/','consulta/'+str(m.pk)+'/'):
   r=self.client.get(P+url);self.assertEqual(r.status_code,200,(url,r.content[:1200]));self.assertIn('no-store',r['Cache-Control']);self.assertNotIn('password',r.content.decode())
  self.assertEqual((Movimento.objects.count(),Movimento.history.count(),LinhaExtrato.objects.count(),ItemOrcamento.objects.count()),before)
  d=self.client.get(P+'consulta/'+str(m.pk)+'/').json()['dados']['movimento'];self.assertEqual(d['valor_centavos'],2550)
  self.assertEqual(self.client.get(P+'resultado/?ano=errado').status_code,404)
 def test_nativo_lancar_baixar_estornar_cancelar_e_historico(self):
  r=self.post('lancamentos/novo/',{'tipo':'despesa','descricao':'F05 FICTICIO','categoria':self.energia.pk,'valor':'25.50','data':str(self.hoje),'parcelas':1});self.assertEqual(r.status_code,200,r.content);m=Movimento.objects.get();self.assertEqual(m.criado_por,self.admin)
  self.assertEqual(self.post(f'lancamentos/{m.pk}/baixar/',{'data':str(self.hoje),'conta':self.banco.pk}).status_code,200);self.assertEqual(servicos.saldo_da_conta(self.banco),D('974.50'))
  self.assertEqual(self.post(f'lancamentos/{m.pk}/estornar/',{'motivo':'Estorno inteiramente fictício para teste.'}).status_code,200);self.assertEqual(servicos.saldo_da_conta(self.banco),D('1000'))
  self.assertEqual(self.post(f'lancamentos/{m.pk}/cancelar/',{'motivo':'Cancelamento inteiramente fictício para teste.'}).status_code,200);m.refresh_from_db();self.assertTrue(m.cancelado);self.assertGreaterEqual(m.history.count(),4)
 def test_edicao_versao_e_campos_travados(self):
  m=self.lancar(valor='25.50');versao=servicos.versao(m)
  payload={'tipo':m.tipo,'categoria':m.categoria_id,'valor':'26.50','data':str(m.data),'descricao':'F05 EDITADO','versao':versao}
  r=self.post(f'lancamentos/{m.pk}/',payload);self.assertEqual(r.status_code,200,r.content);m.refresh_from_db();self.assertEqual(m.valor,D('26.50'))
  payload['valor']='99';self.assertEqual(self.post(f'lancamentos/{m.pk}/',payload).status_code,422);m.refresh_from_db();self.assertEqual(m.valor,D('26.50'))
 def test_importar_reenviar_ignorar_preserva_decisao_e_rollback(self):
  self.assertEqual(self.importar().status_code,200);self.assertEqual(LinhaExtrato.objects.count(),2);l=LinhaExtrato.objects.first();self.assertEqual(self.post(f'extrato/{l.pk}/ignorar/',{}).status_code,200);h=l.history.count()
  self.assertEqual(self.importar().status_code,200);l.refresh_from_db();self.assertTrue(l.ignorada);self.assertEqual(l.history.count(),h);self.assertEqual(LinhaExtrato.objects.count(),2)
  self.assertEqual(self.importar(b'colunas inexistentes\n').status_code,422)
  novas=b'Data;Descricao;Valor\n10/11/2026;ROLLBACK A;-3\n11/11/2026;ROLLBACK B;-4\n';original=LinhaExtrato.objects.get_or_create;calls=[];count=LinhaExtrato.history.count()
  def fail(*a,**kw):
   calls.append(1)
   if len(calls)==2:raise ValidationError('FALHA FICTICIA NA SEGUNDA LINHA')
   return original(*a,**kw)
  with patch.object(LinhaExtrato.objects,'get_or_create',side_effect=fail):self.assertEqual(self.importar(novas).status_code,422)
  self.assertEqual(LinhaExtrato.objects.count(),2);self.assertEqual(LinhaExtrato.history.count(),count)
 def test_conciliacao_integral_parcial_desfazer_criar_e_estornar(self):
  self.assertEqual(self.importar().status_code,200);m=self.lancar(valor='25.50');partial=self.lancar(valor='10',descricao='F05 PARCIAL');l=LinhaExtrato.objects.get(valor=D('-25.50'))
  self.assertEqual(self.post(f'extrato/{l.pk}/conciliar/',{'movimento':partial.pk}).status_code,422);l.refresh_from_db();self.assertIsNone(l.movimento_id)
  self.assertEqual(self.post(f'extrato/{l.pk}/conciliar/',{'movimento':m.pk}).status_code,200);l.refresh_from_db();self.assertEqual(l.movimento_id,m.pk);self.assertEqual(servicos.saldo_da_conta(self.banco),D('974.50'))
  self.assertEqual(self.post(f'extrato/{l.pk}/desfazer/',{}).status_code,200);self.assertEqual(servicos.saldo_da_conta(self.banco),D('1000'))
  r=LinhaExtrato.objects.get(valor=D('40'));self.assertEqual(self.post(f'extrato/{r.pk}/criar/',{'categoria':self.taxa.pk,'descricao':'F05 ORIGEM BANCO'}).status_code,200);r.refresh_from_db();mid=r.movimento_id;self.assertIsNotNone(mid)
  self.assertEqual(self.post(f'extrato/{r.pk}/desfazer/',{}).status_code,200);self.assertTrue(Movimento.objects.get(pk=mid).cancelado);self.assertEqual(servicos.saldo_da_conta(self.banco),D('1000'))
 def test_perfis_csrf_e_excecao_duplicata(self):
  from cooperados.models import Cooperado
  co=Cooperado.objects.create(nome='F05 SENHA PROVISORIA FICTICIA',cpf='12345678909',user=self.admin,trocar_senha=True)
  provisoria=self.client.get(P);self.assertEqual(provisoria.status_code,403);self.assertEqual(provisoria.json()['erro']['codigo'],'senha_provisoria')
  co.trocar_senha=False;co.save();self.assertEqual(self.client.get(P).status_code,200)
  self.lancar(valor='100',documento='F05DOC',contraparte='CONTRAPARTE FICTICIA');data={'tipo':'despesa','categoria':self.energia.pk,'valor':'100','data':str(self.hoje),'documento':'F05DOC','contraparte':'CONTRAPARTE FICTICIA','descricao':'F05 DUPLICATA'}
  tes=self._equipe('tes-f05','tesoureiro');self.client.force_login(tes);self.assertEqual(self.post('lancamentos/novo/',data).status_code,422);data['justificativa_duplicidade']='Autorização fictícia com justificativa de documento diferente';self.assertEqual(self.post('lancamentos/novo/',data).status_code,422)
  self.client.force_login(self.admin);r=self.post('lancamentos/novo/',data);self.assertEqual(r.status_code,200,r.content);self.assertEqual(Movimento.objects.count(),2)
  cf=self._equipe('cf-f05','conselho_fiscal');self.client.force_login(cf);self.assertEqual(self.client.get(P+'extrato/').json()['acoes'],[]);self.assertEqual(self.post('orcamento/?ano=2026',{'o_1_1':'99'}).status_code,403)
  self.client.force_login(self.administrativo);self.assertEqual(self.client.get(P).status_code,403)
  c=Client(enforce_csrf_checks=True);c.force_login(self.admin);self.assertEqual(c.post(P+'repasses/',{'conta':self.banco.pk}).status_code,403);self.client.logout();self.assertEqual(self.client.get(P).status_code,401)
 def test_decimal_invalido_datas_arquivo_e_expor_erro_sem_caminho(self):
  for val in ('NaN','Infinity','10.001'):
   r=self.importar(('Data;Descricao;Valor\n09/11/2026;FICTICIO;'+val+'\n').encode());self.assertEqual(r.status_code,422,r.content)
  self.assertEqual(extrato._decimal('10.000'),D('10'))
  self.assertEqual(LinhaExtrato.objects.count(),0);self.assertEqual(self.client.get(P+'lancamentos/?inicio=data-invalida').status_code,404)
 def test_orcamento_exportacoes_projeto_e_sobras_nao_aprova_sozinho(self):
  self.assertEqual(self.post('orcamento/?ano=2026',{f'o_{self.energia.pk}_1':'25.50'}).status_code,200);self.assertEqual(ItemOrcamento.objects.get(ano=2026).valor,D('25.50'))
  self.assertEqual(self.post('orcamento/?ano=2027',{'copiar':'2026'}).status_code,200)
  p={'nome':'F05 PROJETO','investimento':'100','anos':'5','receita_anual':'50','custo_anual':'10','crescimento':'0','inflacao_custos':'0','valor_residual':'0','taxa_desconto':'10'};self.assertEqual(self.post('viabilidade/novo/',p).status_code,200);self.assertEqual(self.client.get(P+f'viabilidade/{Projeto.objects.get().pk}/').status_code,200)
  for ext in ('csv','xlsx'):
   a=self.client.get(P+f'exportar/?inicio=2026-01-01&fim=2026-12-31&formato={ext}');b=self.client.get(f'/financeiro/exportar/?inicio=2026-01-01&fim=2026-12-31&formato={ext}');self.assertEqual(a.status_code,200)
   if ext=='csv':self.assertEqual(a.content,b.content)
   else:
    from openpyxl import load_workbook
    self.assertEqual({w.title:list(w.values) for w in load_workbook(io.BytesIO(a.content),data_only=True)},{w.title:list(w.values) for w in load_workbook(io.BytesIO(b.content),data_only=True)})
  self.assertEqual(self.post('sobras/2026/apurar/',{'perc_reserva':'10','perc_fates':'5'}).status_code,200);self.assertEqual(self.post('sobras/2026/aprovar/',{'encontro':999,'a_distribuir':'0','a_reserva':'0','retido':'0'}).status_code,422)

 def test_identificador_banco_conflitante_preserva_original(self):
  from .tests import ExtratoTests
  source=ExtratoTests.ofx(self);self.assertEqual(self.importar().status_code,200)
  extrato.importar(self.banco,'FICTICIO.ofx',source)
  before=list(LinhaExtrato.objects.order_by('pk').values())
  changed=source.replace(b'150.00',b'151.00')
  if changed==source:changed=source.replace(b'100.00',b'101.00')
  # Same bank FITID with a changed description also constitutes a conflict.
  changed=source.replace(b'<FITID>A001',b'<FITID>A001').replace(b'<MEMO>',b'<MEMO>F05 ALTERADO ')
  self.assertNotEqual(changed,source)
  with self.assertRaises(ValidationError):extrato.importar(self.banco,'FICTICIO.ofx',changed)
  self.assertEqual(list(LinhaExtrato.objects.order_by('pk').values()),before)
 def test_anexo_autorizado_e_cadastro_somente_consulta(self):
  raw=b'%PDF-1.4\nCOMPROVANTE INTEIRAMENTE FICTICIO';m=self.lancar(anexo=SimpleUploadedFile('COMPROVANTE-FICTICIO.pdf',raw))
  r=self.client.get(P+f'documentos/{m.pk}/');self.assertEqual(r.status_code,200);self.assertEqual(b''.join(r.streaming_content),raw)
  cf=self._equipe('cf-arquivo-f05','conselho_fiscal');self.client.force_login(cf)
  self.assertEqual(self.client.get(P+f'cadastros/contas/{self.banco.pk}/').status_code,200);self.assertFalse(self.client.get(P+f'cadastros/contas/{self.banco.pk}/').json()['acoes'])
  self.client.force_login(self.operador);self.assertEqual(self.client.get(P+f'documentos/{m.pk}/').status_code,403)
  html=self.client.get(P+f'documentos/{m.pk}/',HTTP_ACCEPT='text/html');self.assertEqual(html.status_code,403);self.assertIn(b'/app/financeiro/',html.content)
