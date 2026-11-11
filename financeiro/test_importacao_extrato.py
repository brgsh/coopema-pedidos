"""Synthetic statement wizard, audit snapshots, atomic commits and legacy replay."""
import io
import json
from decimal import Decimal
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from openpyxl import load_workbook

from . import extrato
from .models import IdentidadeExtrato, LinhaExtrato, LoteExtrato, ModeloExtrato, RevisaoExtrato
from .tests import Base

P='/api/v1/financeiro/importacao/'
CSV=b'Data;Descricao;Valor;ID\n01/11/2026;CREDITO FICTICIO;100,00;00001\n02/11/2026;DEBITO FICTICIO;-25,50;00002\n'

class AssistenteTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)

    def post(self,path,data):
        return self.client.post(P+path,json.dumps(data),content_type='application/json')

    def criar(self,raw=CSV,nome='FICTICIO.csv',client=None):
        c=client or self.client
        return c.post(P+'criar/', {'conta':self.banco.pk,'arquivo':SimpleUploadedFile(nome,raw)})

    def preparar(self,raw=CSV,nome='FICTICIO.csv'):
        r=self.criar(raw,nome)
        self.assertEqual(r.status_code,200,r.content)
        return self.revisar(r.json(),{'conferencia_conta':'Conta fictícia conferida com documento de ensaio'})

    def revisar(self,lote,config):
        cfg={**lote['configuracao'],**config}
        r=self.post(lote['id']+'/revisar/',{'revisao':lote['revisao'],'configuracao':cfg})
        self.assertEqual(r.status_code,200,r.content)
        return r.json()

    def confirmar(self,lote):
        return self.post(lote['id']+'/confirmar/',{'revisao':lote['revisao']})

    def test_modelo_excel_primeira_aba_vazia_identificador_texto(self):
        r=self.client.get(P+'planilha.xlsx')
        self.assertEqual(r.status_code,200)
        b=b''.join(r.streaming_content)
        wb=load_workbook(io.BytesIO(b))
        self.assertEqual(wb.sheetnames,['Movimentações','Instruções'])
        self.assertEqual(wb.active.title,'Movimentações')
        self.assertEqual(wb['Movimentações'].column_dimensions['D'].number_format,'@')
        self.assertIsNone(wb['Movimentações']['A2'].value)
        for col,val in zip('ABCDE',['01/11/2026','MANUAL FICTICIO',100,'00005',None]):
            wb['Movimentações'][col+'2']=val
        dest=io.BytesIO();wb.save(dest)
        lote=self.preparar(dest.getvalue(),'MODELO.xlsx')
        self.assertEqual(lote['origem'],'manual')
        ms=[x for x in lote['linhas'] if x['classe']=='movimento']
        self.assertEqual(len(ms),1)
        self.assertEqual(ms[0]['identificador'],'00005')
        self.assertEqual(self.confirmar(lote).status_code,200)
        antes=LinhaExtrato.objects.count()
        extrato.importar(self.banco,'MODELO.xlsx',dest.getvalue())
        self.assertEqual(LinhaExtrato.objects.count(),antes)

    def test_previa_sem_linhas_bancarias_e_confirmacao_idempotente(self):
        lote=self.preparar()
        self.assertTrue(lote['resumo']['pode_confirmar'])
        self.assertEqual(LinhaExtrato.objects.count(),0)
        self.assertEqual(self.confirmar(lote).status_code,200)
        self.assertEqual(LinhaExtrato.objects.count(),2)
        historico=LinhaExtrato.history.count()
        self.assertEqual(self.confirmar(lote).status_code,200)
        self.assertEqual(LinhaExtrato.history.count(),historico)
        self.assertEqual(self.criar().json()['id'],lote['id'])
        extrato.importar(self.banco,'FICTICIO.csv',CSV)
        self.assertEqual(LinhaExtrato.objects.count(),2)

    def test_invalidas_saldo_e_correcao_auditada(self):
        lote=self.preparar(b'Data;Descricao;Valor\n01/11/2026;FICTICIO;10,001\n')
        self.assertFalse(lote['resumo']['pode_confirmar'])
        self.assertEqual(self.confirmar(lote).status_code,422)
        linha=next(x for x in lote['linhas'] if x['classe']=='invalida')
        cfg={'decisoes':{str(linha['numero']):{'data':'2026-11-01','descricao':'FICTICIO CORRIGIDO','valor':'10.01','motivo':'Correção sintética conferida'}},'saldo_inicial':'100','saldo_final':'110.02'}
        lote=self.revisar(lote,cfg)
        self.assertEqual(lote['resumo']['saldo']['situacao'],'divergente')
        lote=self.revisar(lote,{'saldo_final':'110.01'})
        self.assertTrue(lote['resumo']['pode_confirmar'])
        saved=LoteExtrato.objects.get(pk=lote['id'])
        self.assertIn('10,001',str(saved.revisoes.first().linhas))
        self.assertIn('10.01',str(saved.revisoes.last().linhas))

    def test_layout_novo_aba_colunas_e_credito_debito(self):
        raw=b'Quando|Historico novo|Entrou|Saiu\n01/11/2026|FICTICIO|200,00|\n02/11/2026|FICTICIO B||50,00\n'
        lote=self.criar(raw).json()
        lote=self.revisar(lote,{'separador':'|','cabecalho':1,'colunas':{'data':0,'descricao':1,'credito':2,'debito':3},'conferencia_conta':'Conta conferida no ensaio'})
        self.assertTrue(lote['resumo']['pode_confirmar'])
        self.assertEqual(lote['resumo']['entradas'],'200.00')
        self.assertEqual(lote['resumo']['saidas'],'50.00')

    def test_legado_conciliado_ignorado_e_mesmas_ocorrencias(self):
        extrato.importar(self.banco,'LEGADO.csv',CSV)
        anterior=list(LinhaExtrato.objects.order_by('pk'))
        anterior[0].ignorada=True;anterior[0].save()
        lote=self.preparar()
        self.assertFalse(lote['resumo']['pode_confirmar'])
        rows=[x for x in lote['linhas'] if x['classe']=='movimento']
        decisoes={str(r['numero']):{'duplicidade':'existente','linha_id':r['candidatos'][0]['id'],'motivo':'Correspondência sintética validada'} for r in rows}
        lote=self.revisar(lote,{'decisoes':decisoes})
        self.assertEqual(self.confirmar(lote).status_code,200)
        self.assertEqual(LinhaExtrato.objects.count(),2)
        self.assertTrue(LinhaExtrato.objects.get(pk=anterior[0].pk).ignorada)
        # Equal legitimate rows inside a new file have distinct native occurrences.
        raw=b'Data;Descricao;Valor\n03/11/2026;IGUAIS LEGITIMAS;7,99\n03/11/2026;IGUAIS LEGITIMAS;7,99\n'
        novo=self.preparar(raw)
        self.assertEqual(self.confirmar(novo).status_code,200)
        self.assertEqual(LinhaExtrato.objects.filter(descricao='IGUAIS LEGITIMAS').count(),2)

    def test_falha_segunda_linha_reverte_lote_linhas_alias_historico(self):
        lote=self.preparar()
        antes=LinhaExtrato.history.count()
        original=LinhaExtrato.save
        calls=[]
        def falha(obj,*args,**kwargs):
            calls.append(obj)
            if len(calls)==2:raise ValidationError('Falha sintética controlada')
            return original(obj,*args,**kwargs)
        from django.core.exceptions import ValidationError
        with patch.object(LinhaExtrato,'save',falha):
            self.assertEqual(self.confirmar(lote).status_code,422)
        self.assertEqual(LinhaExtrato.objects.count(),0)
        self.assertEqual(IdentidadeExtrato.objects.count(),0)
        self.assertEqual(LinhaExtrato.history.count(),antes)
        self.assertIsNone(LoteExtrato.objects.get(pk=lote['id']).confirmado_em)

    def test_previa_obsoleta_reconfere_e_reenvio_confirmado_prioritario(self):
        lote=self.preparar()
        extrato.importar(self.banco,'OUTRO.csv',b'Data;Descricao;Valor\n02/11/2026;OUTRO FICTICIO;1,23\n')
        r=self.confirmar(lote)
        self.assertEqual(r.status_code,200)
        self.assertTrue(r.json()['precisa_reconferir'])
        lote=r.json()
        self.assertEqual(self.confirmar(lote).status_code,200)
        extrato.importar(self.banco,'OUTRO2.csv',b'Data;Descricao;Valor\n02/11/2026;OUTRO FICTICIO 2;2,34\n')
        r=self.confirmar(lote)
        self.assertFalse(r.json()['precisa_reconferir'])
        self.assertTrue(r.json()['confirmado'])

    def test_modelos_permissoes_e_versoes_imutaveis(self):
        lote=self.preparar()
        r=self.post(lote['id']+'/modelo/',{'nome':'LAYOUT FICTICIO','banco':'FICTICIO'})
        self.assertEqual(r.status_code,200,r.content)
        mid=r.json()['id']
        self.assertFalse(ModeloExtrato.objects.get(pk=mid).ativo)
        self.assertEqual(self.post('modelos/'+str(mid)+'/ativar/',{}).status_code,200)
        self.assertEqual(self.post(lote['id']+'/modelo/',{'nome':'LAYOUT FICTICIO v2','banco':'FICTICIO','anterior':mid}).json()['versao'],2)
        for perfil in ('contador','conselho_fiscal','administrativo'):
            u=self._equipe('negado-'+perfil,perfil);self.client.force_login(u)
            self.assertEqual(self.client.get(P).status_code,403)
            self.assertEqual(self.client.get(P+lote['id']+'/').status_code,403)
            self.assertEqual(self.client.get(P+lote['id']+'/arquivo/').status_code,403)
        u=self._equipe('tesoureiro-ensaio','tesoureiro');self.client.force_login(u)
        self.assertEqual(self.client.get(P).status_code,200)
        self.assertEqual(self.post(lote['id']+'/modelo/',{'nome':'NEGADO'}).status_code,403)
        self.assertEqual(self.post('modelos/'+str(mid)+'/ativar/',{}).status_code,403)
        csrf=Client(enforce_csrf_checks=True);csrf.force_login(self.admin)
        self.assertEqual(csrf.post(P+lote['id']+'/confirmar/',{'revisao':1}).status_code,403)

    def test_pdf_cresol_multiplas_paginas_saldos_e_origem(self):
        from reportlab.pdfgen import canvas
        b=io.BytesIO();c=canvas.Canvas(b)
        for pn, texto in enumerate([
            ['Agência 0001   Conta 000123-4','Lançamentos',
             '02/11/2026          Saldo do Dia: + R$ 1.074,50',
             '02/11/2026     DEBITO FICTICIO       - R$ 25,50'],
            ['Lançamentos','01/11/2026          Saldo do Dia: + R$ 1.100,00',
             '01/11/2026     CREDITO FICTICIO      + R$ 100,00','Saldo Anterior: + R$ 1.000,00'],
        ],1):
            y=760
            for line in texto+['Consulta Posição consolidada','Página '+str(pn)+' de 2']:
                c.drawString(40,y,line);y-=20
            c.showPage()
        c.save()
        lote=self.preparar(b.getvalue(),'EXTRATO-FICTICIO.pdf')
        self.assertEqual(lote['meta']['paginas'],2)
        self.assertEqual(lote['resumo']['saldo']['situacao'],'conferida')
        ms=[x for x in lote['linhas'] if x['classe']=='movimento']
        self.assertEqual(len(ms),2)
        self.assertEqual([r['pagina'] for r in ms],[1,2])
        self.assertEqual(self.confirmar(lote).status_code,200)
        self.assertEqual(LinhaExtrato.objects.count(),2)

    def test_perda_de_permissao_apos_previa_bloqueia(self):
        lote=self.preparar()
        self.client.force_login(self.administrativo)
        self.assertEqual(self.confirmar(lote).status_code,403)
        self.assertEqual(LinhaExtrato.objects.count(),0)

    def test_identificador_bancario_conflitante_e_conta_divergente(self):
        from .tests import ExtratoTests
        source=ExtratoTests.ofx(self)
        lote=self.preparar(source,'BANCO-FICTICIO.ofx')
        self.assertEqual(self.confirmar(lote).status_code,200)
        changed=source.replace(b'<MEMO>',b'<MEMO>ALTERACAO FICTICIA ')
        outro=self.preparar(changed,'BANCO-FICTICIO.ofx')
        self.assertFalse(outro['resumo']['pode_confirmar'])
        self.assertEqual(self.confirmar(outro).status_code,422)

    def test_download_original_negado_para_consulta_e_acesso_sem_sessao(self):
        lote=self.preparar()
        r=self.client.get(P+lote['id']+'/arquivo/')
        self.assertEqual(b''.join(r.streaming_content),CSV)
        self.client.logout()
        self.assertEqual(self.client.get(P+lote['id']+'/arquivo/').status_code,401)

    def test_conta_divergente_mascarada_e_conferencia_manual(self):
        from .importacao_extrato import _comparar_conta
        self.banco.banco='Cresol';self.banco.agencia='0001';self.banco.numero='000123';self.banco.digito='4';self.banco.save()
        p,t=_comparar_conta(self.banco,{'banco':'Cresol','agencia':'0001','conta':'000123-4'}, {})
        self.assertEqual(p,[]);self.assertEqual(t,'automatica')
        p,t=_comparar_conta(self.banco,{'banco':'Cresol','agencia':'0001','conta':'***123-4'}, {})
        self.assertTrue(p);self.assertEqual(t,'manual')
        p,t=_comparar_conta(self.banco,{'banco':'Cresol','agencia':'0001','conta':'***123-4'}, {'conferencia_conta':'Documento sintético conferido'})
        self.assertEqual(p,[])
        p,t=_comparar_conta(self.banco,{'banco':'Cresol','agencia':'0001','conta':'999999-9'}, {'conferencia_conta':'Tentativa de contornar divergência'})
        self.assertTrue(p)

    def test_modelos_ativos_ambiguos_exigem_revisao_registrada(self):
        lote=self.preparar()
        for n in ('A','B'):
            r=self.post(lote['id']+'/modelo/',{'nome':'MODELO FICTICIO '+n,'banco':''})
            self.assertEqual(r.status_code,200)
            self.assertEqual(self.post('modelos/'+str(r.json()['id'])+'/ativar/',{}).status_code,200)
        novo=self.criar(CSV.replace(b'CREDITO FICTICIO',b'CREDITO FICTICIO OUTRO')).json()
        self.assertFalse(novo['resumo']['pode_confirmar'])
        self.assertTrue(any('mais de um modelo' in p for p in novo['resumo']['pendencias']))
        saved=LoteExtrato.objects.get(pk=novo['id'])
        self.assertFalse(saved.revisoes.last().resumo['pode_confirmar'])

    def test_pdf_sem_texto_oferece_modelo_manual(self):
        from reportlab.pdfgen import canvas
        b=io.BytesIO();c=canvas.Canvas(b);c.showPage();c.save()
        r=self.criar(b.getvalue(),'DIGITALIZADO-FICTICIO.pdf')
        self.assertEqual(r.status_code,422)
        self.assertIn('planilha Excel',r.content.decode())
        self.assertEqual(LoteExtrato.objects.count(),0)

    def test_identificador_csv_confiavel_em_sobreposicao(self):
        primeiro=self.preparar(CSV.replace(b';ID',b';Identificador'))
        primeiro=self.revisar(primeiro,{'identificador_confiavel':True})
        self.assertEqual(self.confirmar(primeiro).status_code,200)
        # A different file contains one previous stable bank ID.
        raw=b'Data;Descricao;Valor;Identificador\n01/11/2026;CREDITO FICTICIO;100,00;00001\n'
        outro=self.preparar(raw)
        outro=self.revisar(outro,{'identificador_confiavel':True})
        self.assertEqual(outro['resumo']['contagens']['repetida'],1)
        self.assertEqual(self.confirmar(outro).status_code,200)
        self.assertEqual(LinhaExtrato.objects.count(),2)

    def test_pdf_com_texto_parcial_em_uma_pagina_bloqueia(self):
        from reportlab.pdfgen import canvas
        b=io.BytesIO();c=canvas.Canvas(b)
        for n,rows in enumerate([
            ['Lançamentos','01/11/2026 Saldo do Dia: + R$ 100,00','01/11/2026 CREDITO FICTICIO + R$ 100,00'],
            ['Lançamentos','Saldo Anterior: + R$ 0,00'],
        ],1):
            y=760
            for line in rows+['Consulta Posição consolidada','Página '+str(n)+' de 2']:
                c.drawString(40,y,line);y-=20
            c.showPage()
        c.save()
        r=self.criar(b.getvalue(),'TEXTO-PARCIAL-FICTICIO.pdf')
        self.assertEqual(r.status_code,422)
        self.assertIn('página sem movimentações',r.json()['erro']['campos']['geral'][0])
        self.assertEqual(LoteExtrato.objects.count(),0)


from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from django.test import TransactionTestCase
from django.db import connection, connections
from django.contrib.auth.models import User
from .models import Conta

class ConfirmacaoConcorrenteTests(TransactionTestCase):
    def test_confirmacoes_concorrentes_mesmo_arquivo_mantem_linhas_e_recibo(self):
        self.assertNotIn('memory',str(connection.settings_dict['NAME']))
        u=User.objects.create_user('gestor-concorrencia-extrato',password='x',is_staff=True,is_superuser=True)
        conta=Conta.objects.create(nome='BANCO CONCORRENTE FICTICIO')
        clientes=[Client(),Client()]
        lotes=[]
        for c in clientes:
            c.force_login(u)
            r=c.post(P+'criar/',{'conta':conta.pk,'arquivo':SimpleUploadedFile('CONCORRENTE.csv',CSV)})
            self.assertEqual(r.status_code,200,r.content)
            lote=r.json()
            cfg={**lote['configuracao'],'conferencia_conta':'Conta sintética conferida'}
            r=c.post(P+lote['id']+'/revisar/',json.dumps({'revisao':lote['revisao'],'configuracao':cfg}),content_type='application/json')
            self.assertEqual(r.status_code,200,r.content)
            lotes.append(r.json())
        barrier=Barrier(2)
        def executar(i):
            try:
                barrier.wait(timeout=20)
                r=clientes[i].post(P+lotes[i]['id']+'/confirmar/',json.dumps({'revisao':lotes[i]['revisao']}),content_type='application/json')
                return r.status_code,r.json()
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            resultados=list(pool.map(executar,range(2)))
        self.assertEqual([r[0] for r in resultados],[200,200])
        self.assertEqual(resultados[0][1]['id'],resultados[1][1]['id'])
        self.assertEqual(LinhaExtrato.objects.count(),2)
        self.assertEqual(LinhaExtrato.history.count(),2)
        self.assertEqual(LoteExtrato.objects.filter(confirmado_em__isnull=False).count(),1)
