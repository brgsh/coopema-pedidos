"""Native histories, ModelAdmin effects and real permission boundaries over fabricated data."""
import json
from datetime import date
from unittest.mock import patch
from django.contrib import admin
from django.contrib.auth.models import User,Permission
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client,RequestFactory
from django.utils import timezone
from recibos.tests import Base,SEMANA
from recibos.models import Rede,Rota,Escola,Modalidade,ModeloRecibo,VinculoModalidade,DocumentosSemana,Recibo,SequenciaRecibo
from fornecimentos.models import TabelaPreco,PrecoProduto
from pedidos.administracao import versao
from pedidos.models import MembroEquipe,Produto

A='/api/v1/administracao/'
class Lote08Tests(Base):
 def setUp(self):
  super().setUp();self.client.force_login(self.admin)
 def get(self,path):
  r=self.client.get(path);self.assertEqual(r.status_code,200,r.content[:300]);return r.json()
 def post(self,path,values,status=200):
  r=self.client.post(path,json.dumps(values),content_type='application/json');self.assertEqual(r.status_code,status,r.content[:1000]);return r.json()
 def prova(self,key,ids,op='excluir_lote'):
  return self.post(A+key+'/lote/',{'acao':'preparar_lote','selecionados':ids,'operacao':op})
 def confirmar(self,key,preview,status=200):
  token=next(c['valor'] for c in preview['acoes'][0]['campos'] if c['nome']=='preparacao')
  return self.post(A+key+'/lote/',{'acao':'executar_lote','preparacao':token,'motivo':'ENSAIO FICTICIO AUTORIZADO - origem teste','confirmacao':'CONFIRMAR'},status)
 def test_staff_negocio_super_e_permissao_parcial_sao_distintos(self):
  u=self._equipe('admnegocio','administrador');self.client.force_login(u)
  self.assertEqual(self.get(A)['dados']['catalogo'],[])
  self.assertEqual(self.client.get(A+'recibos/rede/').status_code,403)
  u.user_permissions.add(Permission.objects.get(content_type__app_label='recibos',codename='view_rede'));self.client.force_login(User.objects.get(pk=u.pk))
  self.get(A+'recibos/rede/');self.post(A+'recibos/rede/novo/',{'acao':'salvar','codigo':'VETADO','nome':'VETADO'},403)
 def test_conselho_com_permissao_modelo_indevida_continua_so_consulta(self):
  cf=self._equipe('cfadmin','conselho_fiscal');cf.user_permissions.set(Permission.objects.filter(content_type__app_label='recibos'))
  self.client.force_login(cf);d=self.get(A+f'recibos/rede/{self.rede.pk}/');self.assertFalse(d['acoes'])
  self.post(A+f'recibos/rede/{self.rede.pk}/',{'acao':'salvar','_versao':versao(self.rede),'codigo':self.rede.codigo,'nome':'VETADO'},403)
 def test_changelist_preserva_filtro_nativo_de_rede_e_busca(self):
  d=self.get(A+f'recibos/escola/?rede__id__exact={self.rede.pk}&q=Alfa');self.assertEqual([x['id'] for x in d['dados']['registros']],[self.alfa.pk])
  self.assertIn('rede__id__exact',[x['nome'] for x in d['filtros']])

 def test_escola_operador_e_anonimo_bloqueados(self):
  self.client.logout();self.assertEqual(self.client.get(A).status_code,401)
  self.client.force_login(self.operador);self.assertEqual(self.client.get(A+'recibos/rede/').status_code,403)
 def test_criar_alterar_versao_historia_e_repeticao_invalida(self):
  r=self.post(A+'recibos/rede/novo/',{'acao':'salvar','codigo':'F08','nome':'REDE FICTICIA','ativa':True})
  obj=Rede.objects.get(codigo='F08');self.assertIn(str(obj.pk),r['destino']);v=versao(obj)
  self.post(A+f'recibos/rede/{obj.pk}/',{'acao':'salvar','_versao':v,'codigo':'F08','nome':'REDE ALTERADA','ativa':True})
  self.post(A+f'recibos/rede/{obj.pk}/',{'acao':'salvar','_versao':v,'codigo':'F08','nome':'NAO GRAVAR'},422)
  obj.refresh_from_db();self.assertEqual(obj.nome,'REDE ALTERADA');self.assertEqual(obj.history.count(),2)
  self.assertEqual(obj.history.first().history_user,self.admin)
 def test_leitura_nao_muda_sequencia_snapshots_historico(self):
  before=(Recibo.objects.count(),Recibo.history.count(),list(SequenciaRecibo.objects.values_list('proximo',flat=True)),Rede.history.count())
  for path in [A,A+'recibos/rede/',A+f'recibos/rede/{self.rede.pk}/',A+f'recibos/rede/{self.rede.pk}/historico/','/api/v1/gestao/','/api/v1/auditoria/']:self.get(path)
  self.assertEqual(before,(Recibo.objects.count(),Recibo.history.count(),list(SequenciaRecibo.objects.values_list('proximo',flat=True)),Rede.history.count()))
 def test_campo_protegido_e_mutacao_somente_leitura(self):
  self.post(A+f'recibos/modelorecibo/{self.modelo.pk}/',{'acao':'salvar','_versao':versao(self.modelo),'status':'publicado'},403)
  self.post(A+'pedidos/pedido/novo/',{'acao':'salvar'},403)
  self.assertEqual(self.client.get(A+'recibos/sequenciarecibo/').status_code,403)
  self.assertEqual(self.client.get(A+'auth/user/').status_code,403)
 def tabela(self,nome='TABELA F08'):
  return TabelaPreco.objects.create(nome=nome,inicio=SEMANA,fim=date(2026,12,31),taxa=1)
 def payload_tabela(self,t,produto=None,preco='10',other=None):
  child=PrecoProduto.objects.filter(tabela=t).first();prefix='precos'
  # Discover the actual native formset prefix instead of mirroring an assumed relation name.
  from pedidos.administracao import inlines
  req=RequestFactory().get('/');req.user=self.admin
  fs=inlines(req,admin.site._registry[TabelaPreco],t)[0][1];prefix=fs.prefix
  return {'acao':'salvar','_versao':versao(t),'nome':t.nome,'inicio':'2026-10-26','fim':'2026-12-31','taxa':'2',prefix+'-TOTAL_FORMS':'1',prefix+'-INITIAL_FORMS':'1' if child or other else '0',prefix+'-MIN_NUM_FORMS':'0',prefix+'-MAX_NUM_FORMS':'1000',prefix+'-0-id':str((other or child).pk) if other or child else '',prefix+'-0-tabela':str(t.pk),prefix+'-0-produto':str((produto or self.alface).pk),prefix+'-0-preco':preco}
 def test_relacionados_validacao_conjunta_e_historico(self):
  t=self.tabela();url=A+f'fornecimentos/tabelapreco/{t.pk}/'
  self.post(url,self.payload_tabela(t,preco='-1'),422);t.refresh_from_db();self.assertEqual(t.taxa,1);self.assertEqual(t.precos.count(),0)
  self.post(url,self.payload_tabela(t,preco='12,50'));self.assertEqual(t.precos.get().preco,__import__('decimal').Decimal('12.50'));self.assertEqual(t.precos.count(),1);t.refresh_from_db();self.assertEqual(t.taxa,2)
 def test_falha_depois_do_pai_rollback_total(self):
  t=self.tabela();before=TabelaPreco.history.count()
  with patch.object(admin.site._registry[TabelaPreco],'save_related',side_effect=__import__('django.core.exceptions',fromlist=['ValidationError']).ValidationError('falha ficticia')):
   self.post(A+f'fornecimentos/tabelapreco/{t.pk}/',self.payload_tabela(t),422)
  t.refresh_from_db();self.assertEqual(t.taxa,1);self.assertFalse(t.precos.exists());self.assertEqual(TabelaPreco.history.count(),before)
 def test_inline_de_outro_pai_nao_pode_ser_reassociado(self):
  t=self.tabela();other=self.tabela('OUTRO');child=PrecoProduto.objects.create(tabela=other,produto=self.alface,preco=10)
  r=self.client.post(A+f'fornecimentos/tabelapreco/{t.pk}/',json.dumps(self.payload_tabela(t,other=child)),content_type='application/json');self.assertIn(r.status_code,[403,422]);child.refresh_from_db();self.assertEqual(child.tabela,other)
 def test_inline_concorrente_invalida_versao_do_pai(self):
  t=self.tabela();data=self.payload_tabela(t);PrecoProduto.objects.create(tabela=t,produto=self.alface,preco=20)
  self.post(A+f'fornecimentos/tabelapreco/{t.pk}/',data,422)
 def test_redes_conflitantes_nao_gravam_documento(self):
  m=Modalidade.objects.create(rede=self.estadual,nome='OUTRA',codigo='outra')
  self.post(A+'recibos/documentossemana/novo/',{'acao':'salvar','rede':self.rede.pk,'modalidade':m.pk,'data':'2026-11-09','notas':'NF FICTICIA'},422)
  self.assertFalse(DocumentosSemana.objects.filter(modalidade=m).exists())
 def test_exclusao_protegida_mostra_impedimento_sem_mutacao(self):
  p=self.prova('recibos/rede',[self.rede.pk]);self.assertTrue(p['dados']['efeito']['bloqueado']);self.assertFalse(p['acoes']);self.assertTrue(Rede.objects.filter(pk=self.rede.pk).exists())
 def test_exclusao_lote_historico_autoria_motivo_e_replay(self):
  objs=[Rede.objects.create(codigo='D'+str(i),nome='FICTICIA') for i in range(2)];ids=[o.pk for o in objs]
  p=self.prova('recibos/rede',ids);self.assertEqual(Rede.objects.filter(pk__in=ids).count(),2);self.confirmar('recibos/rede',p)
  self.assertEqual(Rede.objects.filter(pk__in=ids).count(),0)
  h=list(Rede.history.filter(id__in=ids,history_type='-'));self.assertEqual(len(h),2);self.assertTrue(all(x.history_user_id==self.admin.pk and 'FICTICIO' in x.history_change_reason for x in h))
  self.confirmar('recibos/rede',p,403)
 def test_previa_exclusao_preserva_rotulos_sem_html_do_admin(self):
  obj=Rede.objects.create(codigo='ROTULO-F08',nome='REDE FICTICIA <ESCOLA>')
  p=self.prova('recibos/rede',[obj.pk]);labels=json.dumps(p['dados']['efeito']['objetos'],ensure_ascii=False)
  self.assertIn('REDE FICTICIA <ESCOLA>',labels);self.assertNotIn('<a ',labels);self.assertNotIn('href=',labels)
  self.confirmar('recibos/rede',p);self.assertFalse(Rede.objects.filter(pk=obj.pk).exists())

 def test_exclusao_concorrente_ou_outro_usuario_recusa(self):
  o=Rede.objects.create(codigo='DEL',nome='FICTICIA');p=self.prova('recibos/rede',[o.pk]);o.nome='NOVO';o.save();self.confirmar('recibos/rede',p,422)
  p=self.prova('recibos/rede',[o.pk]);other=User.objects.create_superuser('outrora','',password='x');self.client.force_login(other);self.confirmar('recibos/rede',p,403)
 def test_publicacao_lote_falha_parcial_rollback(self):
  from recibos import servicos
  good=self.modelo;bad=ModeloRecibo.objects.create(rede=self.estadual,codigo='BAD',nome='SEM LAYOUT')
  before=ModeloRecibo.history.count();p=self.prova('recibos/modelorecibo',[good.pk,bad.pk],'publicar');self.confirmar('recibos/modelorecibo',p,422)
  good.refresh_from_db();self.assertNotEqual(good.status,ModeloRecibo.PUBLICADO);self.assertEqual(ModeloRecibo.history.count(),before)
 def test_historico_paginado_inclui_eventos_antigos_sem_gravacao(self):
  r=Rede.objects.create(codigo='HIST-PAG',nome='HISTORICO FICTICIO')
  for n in range(102):r.nome='HISTORICO '+str(n);r.save()
  before=r.history.count();d=self.get(A+f'recibos/rede/{r.pk}/historico/?pagina=2');self.assertEqual(d['paginacao']['total'],103);self.assertEqual(len(d['dados']['historico']),3);self.assertEqual(r.history.count(),before)
  self.assertEqual(self.client.get(A+f'recibos/rede/{r.pk}/historico/?pagina=3').status_code,422)
 def test_historico_do_removido_continua_consultavel_sem_restaurar(self):
  r=Rede.objects.create(codigo='HIST-DEL',nome='REMOVIDO FICTICIO');pk=r.pk;p=self.prova('recibos/rede',[pk]);self.confirmar('recibos/rede',p)
  d=self.get(A+f'recibos/rede/{pk}/historico/');self.assertTrue(d['dados']['objeto']['removido']);self.assertEqual(d['paginacao']['total'],2);self.assertFalse(d['acoes']);self.assertFalse(Rede.objects.filter(pk=pk).exists())
 def test_historico_nao_contorna_queryset_de_objeto_oculto(self):
  ma=admin.site._registry[Rede]
  with patch.object(type(ma),'get_queryset',lambda a,req:Rede.objects.none()):
   self.assertEqual(self.client.get(A+f'recibos/rede/{self.rede.pk}/historico/').status_code,404)

 def test_configuracao_nao_expoe_credencial_e_recusa_injecao(self):
  m=self.modelo;m.configuracao={'password':'SEGREDO_FICTICIO','vias':3};m.save()
  r=self.get(A+f'recibos/modelorecibo/{m.pk}/');self.assertNotIn('SEGREDO_FICTICIO',json.dumps(r))
  self.assertNotIn('configuracao',[x['nome'] for x in r['acoes'][0]['campos']])
 def test_csrf_metodo_sessao_e_cache_privado(self):
  c=Client(enforce_csrf_checks=True);c.force_login(self.admin)
  self.assertEqual(c.post(A+'recibos/rede/novo/',{'acao':'salvar'}).status_code,403)
  r=c.get('/api/v1/auditoria/');self.assertIn('no-store',r['Cache-Control']);self.assertIn('Cookie',r['Vary']);self.assertEqual(self.client.post('/api/v1/auditoria/',{}).status_code,405)
  c.logout();self.assertEqual(c.get('/api/v1/auditoria/').status_code,401)
 def test_auditoria_filtros_detalhe_autor_diff_e_csv_nativo(self):
  r=Rede.objects.create(codigo='AUD',nome='ANTES');r._history_user=self.admin;r._change_reason='ORIGEM FICTICIA';r.nome='DEPOIS';r.save();h=r.history.first()
  url='/api/v1/auditoria/?modelo=recibos.rede&objeto='+str(r.pk)+'&autor='+str(self.admin.pk)+'&acao=~'
  d=self.get(url);self.assertEqual(d['paginacao']['total'],1);self.assertEqual(d['eventos'][0]['id'],str(h.history_id))
  det=self.get('/api/v1/auditoria/recibos/rede/'+str(h.history_id)+'/')['dados']['evento'];self.assertEqual(det['anterior']['nome'],'ANTES');self.assertEqual(det['posterior']['nome'],'DEPOIS');self.assertEqual(det['quem'],'admin')
  api=self.client.get(url+'&formato=csv');native=self.client.get(url.replace('/api/v1/auditoria/','/admin-auditoria/')+'&formato=csv');self.assertEqual(api.content,native.content)
 def test_auditoria_credenciais_xml_json_arquivo_e_formula_sao_restritos(self):
  r=Rede.objects.create(codigo='SEC',nome='NOME');r._change_reason='token=NAO_EXIBIR senha="OUTRO_SEGREDO"';r.save();h=r.history.first()
  d=self.get('/api/v1/auditoria/recibos/rede/'+str(h.history_id)+'/');s=json.dumps(d);self.assertNotIn('NAO_EXIBIR',s);self.assertNotIn('OUTRO_SEGREDO',s)
  self.admin.first_name='=FORMULA';self.admin.save();r._history_user=self.admin;r._change_reason='=IMPORTAR(1)';r.save()
  r=self.client.get('/api/v1/auditoria/?modelo=recibos.rede&formato=csv');self.assertIn("'=IMPORTAR",r.content.decode())
  d=self.get('/api/v1/auditoria/auth/user/'+str(self.admin.history.first().history_id)+'/');self.assertNotIn('password',json.dumps(d))
 def test_conselho_nao_le_historia_de_pedido_ou_usuario_nem_total(self):
  cf=self._equipe('cf','conselho_fiscal');self.client.force_login(cf)
  d=self.get('/api/v1/auditoria/');self.assertNotIn('auth.user',[x['modelo'] for x in d['eventos']]);self.assertNotIn('pedidos.pedido',[x['modelo'] for x in d['eventos']])
  for url in ['/api/v1/auditoria/?modelo=auth.user','/api/v1/auditoria/auth/user/1/','/api/v1/gestao/fontes/pedidos/?ano=2026']:self.assertEqual(self.client.get(url).status_code,403)
 def test_ordenacao_paginacao_filtros_vazios_e_invalidos(self):
  for i in range(55):Rede.objects.create(codigo='PAGE'+str(i),nome='FICTICIA')
  d=self.get('/api/v1/auditoria/?modelo=recibos.rede');self.assertEqual(len(d['eventos']),50);ds=[r['quando'] for r in d['eventos']];self.assertEqual(ds,sorted(ds,reverse=True))
  self.get('/api/v1/auditoria/?modelo=recibos.rede&pagina=2')
  self.assertEqual(self.get('/api/v1/auditoria/?q=NAO_EXISTE_F08')['paginacao']['total'],0)
  for q in ['inicio=20261101','inicio=2026-02-30','inicio=2026-11-09&fim=2026-01-01','pagina=0','acao=?','autor=abc']:self.assertEqual(self.client.get('/api/v1/auditoria/?'+q).status_code,422)
 def test_gestao_perfil_e_periodos_separados(self):
  self.client.force_login(self.adm);d=self.get('/api/v1/gestao/');self.assertEqual(d['indicadores'],[]);self.assertEqual(self.client.get('/api/v1/gestao/numeros/').status_code,403)
  self.client.force_login(self.admin);d=self.get('/api/v1/gestao/numeros/?ano=2020&mes=1');metrics={r['id']:r for r in d['indicadores']};self.assertEqual(metrics['bruto']['valor'],'0');self.assertIn('todos os períodos',metrics['a_repassar']['periodo'])
  self.assertEqual(metrics['a_caminho']['periodo'],'2020');self.assertIn('mes=1',metrics['bruto']['comparacao_nativa'])
  for q in ['ano=x','mes=13','ano=2019']:self.assertEqual(self.client.get('/api/v1/gestao/numeros/?'+q).status_code,422)
 def test_fontes_gestao_reconciliam_estado_e_snapshot(self):
  self.publicar();e=self.entrega(self.alfa,self.m['emef'],{self.alface:'5'});from recibos import servicos
  servicos.emitir(self.rede,SEMANA,self.admin,entregas=[e]);r=Recibo.objects.get(entrega=e)
  d=self.get('/api/v1/gestao/numeros/?ano=2026&mes=10');f=next(x for x in d['estados_por_fonte'] if x['id']=='recibos');st=next(x for x in f['estados'] if x['estado']=='emitido');self.assertEqual(st['quantidade'],1);self.assertEqual(st['valor'],str(__import__('decimal').Decimal(str(r.dados['total']))))
  origem=self.get('/api/v1/gestao/fontes/recibos/?ano=2026&mes=10&estado=emitido');self.assertEqual(origem['paginacao']['total'],1);self.assertEqual(origem['dados']['registros'][0]['id'],r.pk)
 def test_filtros_fornecimento_repetidos_periodo_e_retorno_nativo(self):
  from cooperados.models import Cooperado
  from fornecimentos.models import Fornecimento,Programa
  from urllib.parse import urlencode
  c=Cooperado.objects.create(nome='FILTRO FICTICIO');p=Programa.objects.create(sigla='F08',nome='FICTICIO')
  objs=[Fornecimento.objects.create(cooperado=c,produto=self.alface,programa=p,data_entrega=dt,status=st,quantidade_solicitada=1,preco=1,taxa=0,criado_por=self.admin) for dt,st in [(date(2026,11,10),'confirmado'),(date(2026,11,10),'entregue'),(date(2026,11,10),'cancelado'),(date(2026,12,10),'entregue')]]
  query=urlencode([('inicio','2026-11-01'),('fim','2026-11-30'),('entrega','2026-11-10'),('programa',str(p.pk)),('estados','confirmado'),('estados','entregue')])
  native=self.client.get('/fornecimentos/?'+query);self.assertEqual(native.status_code,200);self.assertEqual({o.pk for o in native.context['fornecimentos']},{o.pk for o in objs[:2]});self.assertContains(native,'name="inicio" value="2026-11-01"')
  d=self.get('/api/v1/fornecimentos/lista/?'+query);self.assertEqual({r['id'] for r in d['tabelas'][0]['linhas']},{o.pk for o in objs[:2]});f=next(x for x in d['filtros'] if x['nome']=='estados');self.assertEqual(f['valor'],['confirmado','entregue']);self.assertTrue(f['multiplo'])
  comma=self.get('/api/v1/fornecimentos/lista/?inicio=2026-11-01&fim=2026-11-30&estados=confirmado,entregue');self.assertEqual({r['id'] for r in comma['tabelas'][0]['linhas']},{o.pk for o in objs[:2]})
  allrows=self.get('/api/v1/fornecimentos/lista/?situacao=todos');self.assertEqual(len(allrows['tabelas'][0]['linhas']),4)
  for q in ['inicio=20261101','inicio=2026-02-30','inicio=2026-12-01&fim=2026-11-01','estados=invalido','programa=abc']:
   self.assertEqual(self.client.get('/api/v1/fornecimentos/lista/?'+q).status_code,422)
 def test_filtro_conferencia_trator_preserva_contexto_nativo_e_api(self):
  from cooperados.models import Cooperado
  from trator.models import Servico,TipoServico
  from datetime import datetime
  c=Cooperado.objects.create(nome='TRATOR FICTICIO');t=TipoServico.objects.create(nome='FILTRO F08',valor_hora=10)
  objs=[Servico.objects.create(ano=2026,numero=n,cooperado=c,tipo=t,solicitado_por=self.admin,status='conferido',cobranca='extrato',conferido_em=timezone.make_aware(datetime(2026,m,10,12))) for n,m in [(1,11),(2,12)]]
  query='situacao=extrato&conferido_inicio=2026-11-01&conferido_fim=2026-11-30'
  r=self.client.get('/trator/servicos/?'+query);self.assertEqual(r.status_code,200);self.assertEqual([o.pk for o in r.context['servicos']],[objs[0].pk]);self.assertContains(r,'name="conferido_inicio" value="2026-11-01"')
  d=self.get('/api/v1/trator/trator/servicos/?'+query);self.assertEqual([x['id'] for x in d['dados']['servicos']],[objs[0].pk]);f={x['nome']:x['valor'] for x in d['filtros']};self.assertEqual(f['conferido_inicio'],'2026-11-01');self.assertEqual(f['conferido_fim'],'2026-11-30')

 def test_gestao_pendencias_vazias_e_paginacao(self):
  d=self.get('/api/v1/gestao/?q=NAO_EXISTE_F08');self.assertEqual(d['pendencias'],[]);self.assertEqual(d['totais']['alertas_filtrados'],0)
  self.assertEqual(self.client.get('/api/v1/gestao/?pagina=99').status_code,422);self.assertEqual(self.client.get('/api/v1/gestao/?gravidade=bad').status_code,422)


from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from django.db import connection,connections
from django.test import TransactionTestCase
class ConcorrenciaAdminTests(TransactionTestCase):
 serialized_rollback=True
 def setUp(self):
  self.assertNotIn('memory',str(connection.settings_dict['NAME']));self.assertEqual(connection.cursor().execute('PRAGMA journal_mode').fetchone()[0].lower(),'wal')
  self.u=User.objects.create_superuser('corrida_f08','',password='x');self.r=Rede.objects.create(codigo='CORRIDA-F08',nome='INICIAL')
 def corrida(self,delete=False):
  v=versao(self.r);barrier=Barrier(2);clients=[Client(),Client()]
  for c in clients:c.force_login(self.u)
  if delete:
   p=clients[0].post(A+'recibos/rede/lote/',json.dumps({'acao':'preparar_lote','selecionados':[self.r.pk],'operacao':'excluir_lote'}),content_type='application/json').json();token=next(c['valor'] for c in p['acoes'][0]['campos'] if c['nome']=='preparacao')
  def run(c,i):
   try:
    connection.ensure_connection();raw=id(connection.connection);barrier.wait(timeout=20)
    if delete:path=A+'recibos/rede/lote/';body={'acao':'executar_lote','preparacao':token,'confirmacao':'CONFIRMAR','motivo':'CORRIDA FICTICIA MOTIVO TESTE'}
    else:path=A+f'recibos/rede/{self.r.pk}/';body={'acao':'salvar','_versao':v,'codigo':self.r.codigo,'nome':'ALTERADO '+str(i),'ativa':True}
    r=c.post(path,json.dumps(body),content_type='application/json');return r.status_code,raw,r.json()
   finally:connections.close_all()
  with ThreadPoolExecutor(max_workers=2) as pool:r=list(pool.map(lambda pair:run(*pair),zip(clients,range(2))))
  self.assertEqual(len({x[1] for x in r}),2);return r
 def test_edicoes_simultaneas_uma_gravacao_e_uma_versao_vencida(self):
  r=self.corrida();self.assertEqual(sorted(x[0] for x in r),[200,422],r);self.assertEqual(self.r.history.count(),2)
 def test_exclusoes_simultaneas_um_efeito_e_um_reenvio_recusado(self):
  pk=self.r.pk;r=self.corrida(True);self.assertEqual(sorted(x[0] for x in r),[200,403],r);self.assertEqual(Rede.history.filter(id=pk,history_type='-').count(),1)
