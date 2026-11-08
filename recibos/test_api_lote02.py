"""Full task parity at the API boundary; fabricated data and simulated transport only."""
import copy
import io
import json
from datetime import date,datetime,timedelta
from unittest.mock import patch
from django.test import Client,TransactionTestCase,override_settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from pedidos.perfis import pode
from .tests import Base,SEMANA,planilha_semana
from .test_smed import planilha_smed
from . import servicos,relatorio
from .models import (Importacao,LoteSmed,Entrega,Recibo,NumeracaoSemana,SequenciaRecibo,AlteracaoSemana,
                     AlteracaoItem,ModeloRecibo,DocumentosSemana,RegularizacaoFiscal)
from . import test_controle_integrado as apoio


def fonte(nome='fonte-FICTICIA.txt',data=b'FONTE INTEIRAMENTE FICTICIA SEM VALOR OFICIAL'):
    return SimpleUploadedFile(nome,data)


class TarefasAPITests(Base):
    def setUp(self):
        super().setUp();self.publicar();self.e=self.entrega(self.alfa,self.m['emef'],{self.alface:'5'})
        self.client.force_login(self.adm)
        self.q='?rede='+self.rede.codigo+'&data='+SEMANA.isoformat()

    def url(self,n,pk=None):return reverse('api_recibos_'+n,args=[pk] if pk is not None else [])+self.q
    def estado(self):return (Recibo.objects.count(),NumeracaoSemana.objects.count(),SequenciaRecibo.objects.get(rede=self.rede).proximo,Recibo.history.count())
    def enviar(self,n,data,pk=None):
        r=self.client.post(self.url(n,pk),data)
        self.assertLess(r.status_code,500,r.content[:700]);return r

    def test_leituras_perfis_downloads_erro_e_anonimo(self):
        nomes=['importacoes','lotes','alteracoes','configuracao','documentos','trilha','modelos','fiscal']
        for user in (self.adm,self.direcao,self.tesoureiro,self.operador):
            self.client.force_login(user)
            for n in nomes:
                allowed=pode(user,'recibos.importar' if n in ('importacoes','lotes','alteracoes') else 'recibos.ver')
                r=self.client.get(self.url(n));self.assertEqual(r.status_code,200 if allowed else 403,(n,user,r.content[:200]))
                self.assertIn('no-store',r['Cache-Control'])
        self.client.logout();self.assertEqual(self.client.get(self.url('fiscal')).status_code,401)

    def test_consolidada_reenvio_aplicacao_download_e_conflito(self):
        book=planilha_semana([('EMEF',['EMEF Alfa'])],['ALFACE'],{('EMEF Alfa','ALFACE'):5})
        r=self.enviar('importacoes',{'tipo':'semana','arquivo':fonte('consolidada.xlsx',book)});self.assertEqual(r.status_code,200)
        pk=r.json()['importacao']['id']
        repetido=self.enviar('importacoes',{'tipo':'semana','arquivo':fonte('outro-nome.xlsx',book)})
        self.assertFalse(repetido.json()['nova']);self.assertEqual(Importacao.objects.count(),1)
        d=self.client.get(self.url('importacao',pk));self.assertEqual(d.status_code,200)
        r=self.enviar('importacao',{'acao':'aplicar'},pk);self.assertEqual(r.status_code,200,r.content)
        self.assertEqual(Importacao.objects.get(pk=pk).status,'aplicada')
        d=self.client.get(reverse('api_recibos_download',args=['importacao',pk])+self.q)
        self.assertEqual(b''.join(d.streaming_content),book);self.assertIn('attachment',d['Content-Disposition'])
        servicos.ajustar_item(self.e.itens.get(),6,'Ajuste fictício antes de nova versão',self.adm)
        novo=book+b'\0'  # same readable XLSX, different content hash
        pk2=self.enviar('importacoes',{'tipo':'semana','arquivo':fonte('revisao.xlsx',novo)}).json()['importacao']['id']
        self.assertEqual(self.enviar('importacao',{'acao':'aplicar','motivo':'Revisão fictícia do arquivo'},pk2).status_code,422)
        self.assertEqual(self.e.itens.get().quantidade,6)
        # The same service must also protect the retained Django entry point.
        response=self.client.post(reverse('recibos_importacao',args=[pk2]),{'acao':'aplicar','motivo':'Revisão fictícia pela tela anterior'})
        self.assertEqual(response.status_code,302)
        self.assertEqual(self.e.itens.get().quantidade,6)

    def test_uploads_invalidos_e_objetos_outra_rede(self):
        for data in ({'tipo':'semana'},{'tipo':'semana','arquivo':fonte('arquivo.exe')},{'tipo':'smed','arquivo':fonte('a.xlsx')}):
            self.assertEqual(self.enviar('importacoes',data).status_code,422)
        self.assertEqual(self.enviar('lotes',{'competencia':'2026-10','arquivos':fonte('erro.zip')}).status_code,422)
        r=self.enviar('importacoes',{'tipo':'semana','arquivo':fonte('invalido.xlsx')});pk=r.json()['importacao']['id']
        d=self.client.get(self.url('importacao',pk));self.assertTrue(d.json()['erro'])
        cross=self.client.get(reverse('api_recibos_importacao',args=[pk]),{'rede':self.estadual.codigo,'data':SEMANA.isoformat()})
        self.assertEqual(cross.status_code,404)
        self.assertEqual(self.client.get(reverse('api_recibos_entrega',args=[self.e.pk]),{'rede':self.rede.codigo,'data':(SEMANA+timedelta(days=1)).isoformat()}).status_code,404)

    def test_lote_smed_decisao_simulacao_aplicacao_idempotente(self):
        book=planilha_smed(grupo='EMEF',produto='ALFACE',unidade='UN',colunas=('1 X','2 X'),escolas=[('EMEF Alfa',[5,5])],cronograma=[(datetime(2026,10,26),'ENTREGA DE 5 UN')])
        l=self.enviar('lotes',{'competencia':'2026-10','arquivos':fonte('EMEF-ALFACE.xlsx',book)}).json()['lote']['id']
        d=self.client.get(self.url('lote',l)).json();i=d['plano']['arquivos'][0]['importacao']['id']
        self.assertTrue(d['plano']['pendencias'])
        self.assertEqual(self.enviar('lote',{'acao':'aplicar'},l).status_code,422)
        r=self.enviar('lote',{'acao':'decidir','importacao':i,'dia_decisao':'2026-10-26','multiplicador':'1','arredondamento':'armazenado','motivo':'Escolha explícita fictícia da coluna'},l)
        self.assertEqual(r.status_code,200,r.content)
        self.assertEqual(r.json()['plano']['pendencias'],[])
        self.assertEqual(self.enviar('lote',{'acao':'aplicar','motivo':'Aplicação fictícia conferida'},l).status_code,200)
        antes=ItemState(self.e)
        rep=self.enviar('lotes',{'competencia':'2026-10','arquivos':fonte('mesmo.xlsx',book)}).json()
        self.assertTrue(rep['avisos']);self.assertEqual(Importacao.objects.count(),1)
        self.assertEqual(self.client.get(self.url('lote',rep['lote']['id'])).json()['plano']['linhas'],[])
        self.assertEqual(ItemState(self.e),antes)

    def test_alteracoes_proposta_nao_aplica_e_autoria(self):
        r=self.enviar('alteracoes',{'semana':SEMANA.isoformat(),'fonte':'E-mail fictício da SMED','documento':fonte()})
        pk=r.json()['alteracao']['id']
        rep=self.enviar('alteracoes',{'semana':SEMANA.isoformat(),'fonte':'E-mail fictício da SMED','documento':fonte()})
        self.assertFalse(rep.json()['nova'])
        r=self.enviar('alteracao',{'acao':'propor','tipo':'fixar','escola':self.alfa.pk,'modalidade':self.m['emef'].pk,'produto':self.alface.pk,'quantidade':'6','texto':'Fixar seis unidades, conforme documento fictício'},pk)
        self.assertEqual(r.status_code,200,r.content);i=AlteracaoItem.objects.get();self.assertEqual(self.e.itens.get().quantidade,5)
        self.assertEqual(self.enviar('alteracao',{'acao':'aplicar','item':i.pk},pk).status_code,200)
        self.assertEqual(self.e.itens.get().quantidade,6);i.refresh_from_db();self.assertEqual(i.decidido_por,self.adm)

    def test_documentos_configuracao_validacoes_e_rotas(self):
        self.assertEqual(self.enviar('documentos',{'modalidade':self.m['emef'].pk,'empenhos':'inválido','notas':'1','fonte':'Fonte fictícia'}).status_code,422)
        self.assertEqual(self.enviar('documentos',{'modalidade':self.m['emef'].pk,'empenhos':'27028/2026','notas':'32565541','fonte':'Fonte documental fictícia'}).status_code,200)
        self.assertEqual(self.enviar('configuracao',{'acao':'rotulo'}).status_code,403)
        self.client.force_login(self.direcao)
        r=self.enviar('configuracao',{'acao':'rotulo','modalidade':self.m['emef'].pk,'grupo':'GRUPO FICTICIO','motivo':'Contrato e grupo fictícios conferidos'})
        self.assertEqual(r.status_code,200,r.content)
        p=self.rede.precos.first() if hasattr(self.rede,'precos') else __import__('recibos.models',fromlist=['PrecoRede']).PrecoRede.objects.filter(rede=self.rede,produto=self.alface).first()
        self.assertEqual(self.enviar('configuracao',{'acao':'unidade','preco':p.pk,'unidade':'KG','motivo':'Tentativa fictícia de conversão'}).status_code,422)
        v=self.alfa.vinculos.get(modalidade=self.m['emef'])
        self.assertEqual(self.enviar('configuracao',{'acao':'rota_vinculo','vinculo':v.pk,'rota':self.r2.pk,'motivo':'Tentativa sem permissão do cadastro'}).status_code,403)
        self.client.force_login(self.admin)
        self.assertEqual(self.enviar('configuracao',{'acao':'rota_vinculo','vinculo':v.pk,'rota':self.r2.pk,'motivo':'Ajuste fictício da rota por vínculo'}).status_code,200)
        self.e.refresh_from_db();self.assertEqual(self.e.rota,self.r2)

    def test_ajuste_documentos_emissao_anulacao_snapshot_e_sequencia(self):
        self.assertEqual(self.enviar('entrega',{'acao':'ajustar','item':self.e.itens.get().pk,'quantidade':'6','motivo':'Ajuste com fonte inteiramente fictícia'},self.e.pk).status_code,200)
        self.assertEqual(self.e.itens.get().quantidade,6)
        self.assertEqual(self.client.post(reverse('api_recibos_emitir')+self.q,json.dumps({'entregas':[self.e.pk]}),content_type='application/json').status_code,200)
        r=Recibo.objects.get();snapshot=copy.deepcopy(r.dados);digest=r.hash;pdf=servicos.pdf_emitidos([r]);antes=self.estado()
        self.assertEqual(self.enviar('entrega',{'acao':'ajustar','item':self.e.itens.get().pk,'quantidade':'7','motivo':'Tentativa com documento emitido'},self.e.pk).status_code,422)
        self.assertEqual(self.enviar('recibo',{'acao':'anular','motivo':'Cancelamento fictício com fonte'},r.pk).status_code,403)
        self.client.force_login(self.direcao)
        self.assertEqual(self.enviar('recibo',{'acao':'anular','motivo':'Cancelamento fictício com motivo e fonte'},r.pk).status_code,200)
        r.refresh_from_db();self.assertEqual((r.dados,r.hash),(snapshot,digest));self.assertEqual(servicos.pdf_emitidos([r]),pdf)
        self.assertEqual(self.estado()[:3],antes[:3]);self.assertEqual(r.status,'anulado')
        body=self.client.get(self.url('recibo',r.pk)).content
        self.assertNotIn(b'resposta_base64',body);self.assertNotIn(b'"selo"',body)

    def test_trilha_csv_reimpressao_filtrada_e_modelos(self):
        rows=relatorio.trilha(self.rede,SEMANA)
        r=self.client.get(self.url('trilha')+'&formato=csv');self.assertEqual(r.content,relatorio.trilha_csv(rows))
        self.assertEqual(self.enviar('modelos',{'acao':'publicar','modelo':self.modelo.pk}).status_code,403)
        self.client.force_login(self.admin)
        data={'acao':'salvar','codigo':'TESTE_API','versao':'2','nome':'MODELO FICTICIO API','renderizador':self.modelo.renderizador,'configuracao':json.dumps(self.modelo.configuracao)}
        r=self.enviar('modelos',data);self.assertEqual(r.status_code,200,r.content);pk=r.json()['modelo']['id']
        previa=self.client.get(reverse('api_recibos_previa')+self.q+'&modelo='+str(pk));self.assertEqual(previa.status_code,200)
        self.assertEqual(self.enviar('modelos',{'acao':'publicar','modelo':pk}).status_code,200)
        servicos.emitir(self.rede,SEMANA,self.adm)
        self.assertEqual(self.client.get(self.url('imprimir')+'&escola='+str(self.beta.pk)).status_code,422)
        self.assertEqual(self.client.get(self.url('imprimir')+'&estado=pendente').status_code,422)
        self.assertTrue(self.client.get(self.url('imprimir')+'&escola='+str(self.alfa.pk)).content.startswith(b'%PDF'))

    def test_csrf_em_upload_e_acoes(self):
        c=Client(enforce_csrf_checks=True);c.force_login(self.adm)
        self.assertEqual(c.post(self.url('alteracoes'),{'semana':SEMANA.isoformat(),'fonte':'FICTICIA','documento':fonte()}).status_code,403)
        token=c.get(reverse('api_contexto')).json()['csrf']
        self.assertEqual(c.post(self.url('alteracoes'),{'semana':SEMANA.isoformat(),'fonte':'FICTICIA','documento':fonte()},HTTP_X_CSRFTOKEN=token).status_code,200)

    def test_modelo_usado_nao_altera_pdf_por_api_ou_admin(self):
        from django.core.exceptions import ValidationError
        [r],_=servicos.emitir(self.rede,SEMANA,self.adm)
        pdf=servicos.pdf_emitidos([r]);self.client.force_login(self.admin)
        config=copy.deepcopy(self.modelo.configuracao);config['vias']=['VIA ALTERADA','OUTRA VIA','TERCEIRA VIA']
        data={'acao':'salvar','modelo':self.modelo.pk,'codigo':self.modelo.codigo,'versao':self.modelo.versao,'nome':self.modelo.nome,'renderizador':self.modelo.renderizador,'configuracao':json.dumps(config)}
        self.assertEqual(self.enviar('modelos',data).status_code,422)
        self.modelo.configuracao=config
        with self.assertRaises(ValidationError):self.modelo.save()
        self.modelo.refresh_from_db();r.refresh_from_db();self.assertEqual(servicos.pdf_emitidos([r]),pdf)
        # Django Admin's ModelForm must surface the same validation, before save.
        from django.contrib import admin
        from django.test import RequestFactory
        req=RequestFactory().post('/admin/recibos/modelorecibo/');req.user=self.admin
        form=admin.site._registry[ModeloRecibo].get_form(req,self.modelo)({**data,'rede':self.rede.pk},instance=self.modelo)
        self.assertFalse(form.is_valid())
        self.assertIn('Esta versão já foi usada',str(form.non_field_errors()))

    def test_emissao_parcial_api_e_bloqueio_nao_consume_numero(self):
        from pedidos.models import Produto
        sem_preco=Produto.objects.create(nome='PENDENTE FICTICIO',unidade='un')
        pendente=self.entrega(self.beta,self.m['emef'],{sem_preco:'2'})
        url=reverse('api_recibos_emitir')+self.q
        antes=self.estado()
        empty=self.client.post(url,json.dumps({'entregas':[]}),content_type='application/json')
        self.assertEqual(empty.status_code,422);self.assertEqual(self.estado(),antes)
        blocked=self.client.post(url,json.dumps({'entregas':[pendente.pk]}),content_type='application/json')
        self.assertEqual(blocked.status_code,200);self.assertEqual(blocked.json()['emitidos'],[])
        self.assertEqual(self.estado(),antes)
        partial=self.client.post(url,json.dumps({'entregas':[self.e.pk,pendente.pk]}),content_type='application/json')
        self.assertEqual(partial.status_code,200)
        self.assertEqual(len(partial.json()['emitidos']),1)
        self.assertEqual(partial.json()['pendentes'][0]['entrega'],pendente.pk)
        self.assertEqual(Recibo.objects.get().entrega_id,self.e.pk)

    def test_erro_pdf_em_navegacao_html_e_json_api(self):
        url=self.url('imprimir')+'&estado=pendente'
        api=self.client.get(url);self.assertEqual(api.status_code,422)
        self.assertIn('application/json',api['Content-Type'])
        nav=self.client.get(url,HTTP_ACCEPT='text/html,application/xhtml+xml')
        self.assertEqual(nav.status_code,422);self.assertIn('text/html',nav['Content-Type'])
        self.assertContains(nav,'Voltar à conferência',status_code=422)
        self.assertIn('no-store',nav['Cache-Control'])


def ItemState(e):return list(e.itens.values_list('produto_id','quantidade_original','quantidade'))


class FiscalAPITests(TransactionTestCase):
    serialized_rollback=True
    _equipe=Base._equipe;nf_de_teste=Base.nf_de_teste;entrega=Base.entrega;publicar=Base.publicar
    emitir=apoio.ControleIntegradoTests.emitir
    setUp=apoio.ControleIntegradoTests.setUp

    def url(self):return reverse('api_recibos_fiscal')+'?rede='+self.rede.codigo+'&data='+SEMANA.isoformat()
    def post(self,data):
        r=self.client.post(self.url(),data);self.assertLess(r.status_code,500,r.content[:700]);return r

    def test_cadeia_fiscal_nativa_por_api_e_prova_alterada(self):
        apoio.ControleIntegradoTests.preparar_cadeia(self);r=self.recibo;snapshot=copy.deepcopy(r.dados)
        params={'acao':'propor','recibo':r.pk,'nota':self.nota.pk,'natureza':'mercadoria','idempotencia':'ficticio-lote02-caso-api','motivo':'Proposta fictícia com documentação e comprovante','fonte':fonte()}
        self.assertEqual(self.post(params).status_code,200)
        c=RegularizacaoFiscal.objects.get();params['fonte']=fonte();self.assertEqual(self.post(params).status_code,200);self.assertEqual(RegularizacaoFiscal.objects.count(),1)
        self.assertEqual(self.post({'acao':'alocar','caso':c.pk,'linha':self.linha,'original':self.nota.itens.get().pk,'devolucao':self.devolucao.itens.get().pk,'nova':self.nova.itens.get().pk,'quantidade':'5'}).status_code,200)
        self.assertEqual(self.post({'acao':'aprovar','caso':c.pk,'motivo':'Tentativa indevida pelo proponente'}).status_code,403)
        self.client.force_login(self.tesoureiro)
        self.assertEqual(self.post({'acao':'conferir','caso':c.pk,'motivo':'Conferência fictícia da cadeia fiscal'}).status_code,200)
        self.nova.empenho_numero='99999/2026';self.nova.save()
        self.client.force_login(self.direcao)
        self.assertEqual(self.post({'acao':'aprovar','caso':c.pk,'motivo':'Aprovação deve bloquear fonte alterada'}).status_code,422)
        self.nova.empenho_numero=self.nota.empenho_numero;self.nova.save()
        from .fixtures_documentais import simular_captura
        simular_captura(self.nova)
        self.client.force_login(self.tesoureiro)
        self.assertEqual(self.post({'acao':'reabrir','caso':c.pk,'motivo':'Reabrir após mudança da prova fictícia'}).status_code,200)
        self.assertEqual(self.post({'acao':'conferir','caso':c.pk,'motivo':'Conferir novamente a prova fictícia'}).status_code,200)
        self.client.force_login(self.direcao)
        self.assertEqual(self.post({'acao':'aprovar','caso':c.pk,'motivo':'Aprovação fictícia após nova conferência'}).status_code,200)
        c.refresh_from_db();self.assertEqual(c.estado,'concluida');r.refresh_from_db();self.assertEqual(r.dados,snapshot)
        p=self.client.get(reverse('api_recibos_demonstrativo',args=[c.pk])+'?rede='+self.rede.codigo+'&data='+SEMANA.isoformat());self.assertTrue(p.content.startswith(b'%PDF'))

    def test_xml_vinculo_consulta_simulada_e_escopo(self):
        original=self.nota.xml_autorizado;self.nota.xml_autorizado='';self.nota.save()
        self.assertEqual(self.post({'acao':'fornecer_xml','nota':self.nota.pk,'fonte':fonte('FICTICIO.xml',original.encode()),'motivo':'XML autorizado fictício recebido do responsável'}).status_code,200)
        self.assertEqual(self.post({'acao':'referenciar','documentos':self.doc.pk,'nota':self.nota.pk,'chave':self.nota.chave,'fonte':fonte(),'motivo':'Vínculo e fonte oficial fictícios conferidos'}).status_code,200)
        self.nota.refresh_from_db()
        with patch('fiscal.consultas.sefaz.conectar',return_value=apoio.conexao_simulada(self.nota)),override_settings(COOPEMA_CONSULTAS_OFICIAIS=True):
            self.assertEqual(self.post({'acao':'consultar','nota':self.nota.pk}).status_code,200)
        dados=self.client.get(self.url()).content
        self.assertNotIn(b'resposta_base64',dados);self.assertNotIn(b'"xml_autorizado":',dados)
        self.assertEqual(self.client.post(reverse('api_recibos_fiscal')+'?rede='+self.estadual.codigo+'&data='+SEMANA.isoformat(),{'acao':'consultar','nota':self.nota.pk}).status_code,404)
