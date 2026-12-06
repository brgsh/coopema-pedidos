from datetime import date, datetime, timedelta, timezone as tz
from decimal import Decimal as D
from unittest import mock

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from financeiro import servicos as financeiro
from financeiro.models import Categoria, Conta, Movimento
from fiscal.models import PRODUCAO, SAIDA, Nota, Participante, RegraFiscal
from fornecimentos.models import Comprador, Empenho, Programa
from pedidos.models import MembroEquipe, NomeProdutoComprador, Produto

from . import portal as P
from . import servicos
from .models import AFM, Comprovante, Configuracao, NotaPortal, Sincronizacao

# ─── HTML de exemplo (formato das páginas do portal) ─────────────────────────

NF_PAGAS = """<html><body><BR>Notas Fiscais Pagas de 01/01/2026 a 30/06/2026<BR><B>HOSPITAL NOSSA SENHORA DA CONCEICAO</B>
<table id="tbl1"><tr><th>Processo</th><th>Nota Fiscal</th><th>Vencimento</th><th>Pagamento</th><th>Valor Emitido</th>
<th>Valor Pago</th><th>Valor Retido</th><th>OB</th><th>Data OB</th></tr>
<tr><td>123/2026</td><td>77</td><td>10/03/2026</td><td>12/03/2026</td><td>1.000,00</td><td>940,00</td><td>60,00</td>
<td>2026OB000123</td><td>12/03/2026</td></tr>
<tr><td colspan="9"><table><tr><td>INSS</td><td>ISSQN</td><td>IR</td><td>CSLL</td><td>COFINS</td><td>PIS/PASEP</td><td>%RET</td></tr>
<tr><td></td><td></td><td>12,00</td><td>10,00</td><td>30,00</td><td>8,00</td><td>6,00</td></tr></table></td></tr>
<tr><td>TOTAL DA PÁGINA</td><td>1.000,00</td><td>940,00</td><td>60,00</td></tr>
</table></body></html>"""

NF_VAZIA = """<html><BR>Notas Fiscais a Pagar de {d1} a {d2}<BR><B>HNSC</B>
<div class="alert alert-warning">Nenhuma nota encontrada</div></html>"""

ARQUIVO = """<div><a href="afm_dir.php?abrir=555" class="x" data-numero="60799"><span class="b">60799/2026</span>
aberta em 20/11/2026 às 10h15</a></div>"""

PENDENTES = """<div id="afms-content"><h4>HOSPITAL CRISTO REDENTOR</h4><b>Hortifrutigranjeiros</b><br>
<a href='https://web-app.ghc.com.br/x'>61000/2026 - Empenho: 2026NE0001</a><br>
60799/2026 - Empenho: 2026NE0002 - visualizada em 20/11/2026 - 10:15 horas, por Fulano<br></div><hr>"""

AFM_DOC = """<table><tr><td>HOSPITAL NOSSA SENHORA DA CONCEICAO S.A.</td></tr>
<tr><td>CNPJ - 92.787.118/0001-20</td><td>AUTORIZACAO DE FORNECIMENTO</td></tr>
<tr><td>Numero: 60799/2026</td><td>DATA: 20/11/2026</td></tr>
<tr><td>Processo 123/2026</td><td>Grupo: HORTIFRUTI</td><td>Contrato: 45/2025</td><td>Vigência: 01/01/2026 a 31/12/2026</td></tr>
<tr><td>Empenho: 2026NE000777</td></tr>
<tr><td>LOCAL DE ENTREGA ALMOXARIFADO CENTRAL</td></tr>
<tr><td>N.ITENS</td><td>COND. PAGTO</td><td>X</td><td>PRAZO</td><td>TOTAL</td></tr>
<tr><td>2</td><td>30 DIAS</td><td></td><td>5 DIAS</td><td>150,00</td></tr>
<tr><td>1</td><td>ALFACE CRESPA</td><td>1001</td><td>KG</td><td>20,000</td><td>5,0000</td><td>100,00</td></tr>
<tr><td>-MARCA: COOPEMA</td></tr>
<tr><td>2</td><td>BANANA CATURRA</td><td>1002</td><td>KG</td><td>10,000</td><td>5,0000</td><td>50,00</td></tr>
</table>"""


class LeituraTests(TestCase):
    def test_notas_pagas_com_retencoes(self):
        r = P.ler_nfs(NF_PAGAS, date(2026, 1, 1), date(2026, 6, 30))
        [n] = r['notas']
        self.assertEqual((n['nota_fiscal'], n['valor_emitido'], n['valor_retido'], n['data_ob']),
                         ('77', D('1000.00'), D('60.00'), date(2026, 3, 12)))
        self.assertEqual(n['retencoes']['IR'], '12.00')

    def test_portal_que_devolve_outra_pesquisa_e_erro(self):
        with self.assertRaises(P.PortalMudou):
            P.ler_nfs(NF_PAGAS, date(2026, 7, 1), date(2026, 12, 31))

    def test_pagina_sem_formato_esperado_e_erro(self):
        with self.assertRaises(P.PortalMudou):
            P.ler_nfs('<html>outra coisa</html>', date(2026, 1, 1), date(2026, 6, 30))
        with self.assertRaises(P.PortalMudou):
            P.ler_afm('<table><tr><td>nada</td></tr></table>')

    def test_afm_e_listas(self):
        afm = P.ler_afm(AFM_DOC)
        self.assertEqual((afm['numero'], afm['data'], afm['contrato'], afm['empenho'], afm['total']),
                         ('60799/2026', date(2026, 11, 20), '45/2025', '2026NE000777', D('150.00')))
        self.assertEqual([(i['especificacao'], i['quantidade'], i['marca']) for i in afm['itens']],
                         [('ALFACE CRESPA', D('20.000'), 'COOPEMA'), ('BANANA CATURRA', D('10.000'), '')])
        self.assertEqual(P.ler_arquivo_afms(ARQUIVO), [{'id': 555, 'numero': '60799/2026',
                                                        'texto': 'aberta em 20/11/2026 às 10h15'}])
        pend = P.ler_afms_pendentes(PENDENTES)
        self.assertEqual([(a['numero'], a['nova']) for a in pend], [('61000/2026', True), ('60799/2026', False)])

    def test_datas_da_afm(self):
        self.assertEqual(P.data_da_afm('Numero: 56059/26 | DATA: 03/12/26 |'), date(2026, 12, 3))
        self.assertEqual(P.data_da_afm('DATA DE EMISSAO: 3.12.2026'), date(2026, 12, 3))
        self.assertEqual(P.data_da_afm('sem rótulo | 01/12/2026 | x'), date(2026, 12, 1))
        self.assertIsNone(P.data_da_afm('Numero: 56059/26'), 'número da AFM não é data')

    def test_sem_senha_nao_tenta(self):
        with self.assertRaises(P.ErroPortal):
            P.Portal('18.028.147/0001-55', '')


class PortalFalso:
    """Faz o papel do portal nas sincronizações dos testes."""
    pagas = []

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def afms_pendentes(self):
        return P.ler_afms_pendentes(PENDENTES)

    def arquivo_afms(self):
        return P.ler_arquivo_afms(ARQUIVO)

    def afm(self, id_portal):
        return P.ler_afm(AFM_DOC)

    def nfs(self, emp, tipo, inicio, fim):
        assert isinstance(inicio, date) and isinstance(fim, date) and inicio <= fim, (inicio, fim)
        return list(self.pagas) if emp == 1 and tipo == P.PAGAS else []

    def tarefas(self):
        return [{'solicitacao': '9', 'tarefa': 'Atualizar certidões', 'vencimento': '10/12/2026'}]

    def retencoes(self):
        return [{'emp': 1, 'ano': 2026, 'titulo': 'Comprovante 2026'}]

    def comprovante(self, emp, ano):
        return {'fonte_pagadora': 'HNSC', 'codigos': [{'codigo': '6147 - IR', 'meses': [], 'pago': '1000',
                                                       'retido': '12'}]}


@override_settings(GHC_SENHA='x', GHC_PAUSA=0)
class Base(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', is_staff=True)
        MembroEquipe.objects.create(user=self.admin, perfil='administrador')
        self.programa = Programa.objects.get(sigla='GHC')
        self.hnsc = Comprador.objects.create(nome='HNSC', programa=self.programa, documento='92.787.118/0001-20')
        self.conta = Conta.objects.create(nome='Sicredi c/c', data_saldo=date(2026, 1, 1))
        self.config = Configuracao.atual()
        self.config.comprador_hnsc, self.config.conta, self.config.responsavel = self.hnsc, self.conta, self.admin
        self.config.save()
        self.alface = Produto.objects.create(nome='Alface Crespa', unidade='kg')
        self.banana = Produto.objects.create(nome='Banana', unidade='kg')

    def nota(self, numero=77, valor=D('1000.00')):
        part = Participante.objects.create(nome='HNSC', documento='92787118000120', logradouro='R', bairro='C',
                                           codigo_municipio='4314902', municipio='Porto Alegre', cep='91350200',
                                           comprador=self.hnsc)
        nota = Nota.objects.create(tipo=SAIDA, regra=RegraFiscal.objects.filter(tipo=SAIDA).first(), participante=part,
                                   ambiente=PRODUCAO, serie=1, numero=numero, status=Nota.AUTORIZADA,
                                   valor_total=valor, emissao=datetime(2026, 2, 10, 15, tzinfo=tz.utc))
        m = Movimento(tipo=Movimento.RECEITA, categoria=Categoria.objects.get(chave='vendas_institucional'),
                      descricao=f'NF-e {numero}', valor=valor, data=date(2026, 2, 10), vencimento=date(2026, 3, 10),
                      origem='nfe', origem_id=nota.pk, criado_por=self.admin)
        financeiro.lancar(m, self.admin)
        Nota.objects.filter(pk=nota.pk).update(movimento=m)
        nota.refresh_from_db()
        return nota

    def sincronizar(self, pagas=()):
        PortalFalso.pagas = list(pagas)
        with mock.patch.object(P, 'Portal', PortalFalso):
            return servicos.sincronizar()


class SincronizacaoTests(Base):
    def test_le_afm_notas_tarefas_e_comprovante(self):
        s = self.sincronizar()
        self.assertEqual(s.situacao, Sincronizacao.OK, s.erro)
        afm = AFM.objects.get()
        self.assertEqual((afm.numero, afm.unidade, afm.itens.count()), ('60799/2026', 1, 2), 'unidade pelo CNPJ')
        self.assertEqual([a['numero'] for a in s.novas_no_portal()], ['61000/2026'])
        self.assertEqual(len(s.tarefas), 1)
        self.assertTrue(Comprovante.objects.filter(unidade=1, ano=2026).exists())
        self.assertEqual(self.sincronizar().resumo['afms_novas'], 0, 'não lê de novo a mesma AFM')
        AFM.objects.update(data=None)
        self.sincronizar()
        self.assertEqual(AFM.objects.get().data, date(2026, 11, 20), 'recupera a data das AFMs já lidas')
        self.assertFalse(servicos.pendencias()['nunca_leu'])

    def test_paga_da_baixa_e_lanca_retencao_patrimonial(self):
        nota = self.nota()
        s = self.sincronizar(P.ler_nfs(NF_PAGAS, date(2026, 1, 1), date(2026, 6, 30))['notas'])
        self.assertEqual(s.resumo['baixadas'], 1, s.resumo)
        np = NotaPortal.objects.get()
        self.assertEqual((np.nota, np.aviso), (nota, ''))
        m = Movimento.objects.get(pk=nota.movimento_id)
        self.assertEqual((m.data_pagamento, m.conta), (date(2026, 3, 12), self.conta))
        r = np.retencao_movimento
        self.assertEqual((r.valor, r.data_pagamento, r.categoria.chave, r.categoria.patrimonial),
                         (D('60.00'), date(2026, 3, 12), 'tributos_retidos', True))
        self.assertEqual(financeiro.saldo_da_conta(self.conta) - self.conta.saldo_inicial, D('940.00'),
                         'o caixa fecha com o depósito')
        self.sincronizar(P.ler_nfs(NF_PAGAS, date(2026, 1, 1), date(2026, 6, 30))['notas'])
        self.assertEqual(Movimento.objects.filter(origem='ghc_retencao').count(), 1, 'não lança duas vezes')

    def test_valor_diferente_nao_da_baixa(self):
        nota = self.nota(valor=D('999.00'))
        self.sincronizar(P.ler_nfs(NF_PAGAS, date(2026, 1, 1), date(2026, 6, 30))['notas'])
        np = NotaPortal.objects.get()
        self.assertIsNone(np.baixada_em)
        self.assertIn('difere', np.aviso)
        self.assertIsNone(Movimento.objects.get(pk=nota.movimento_id).data_pagamento)

    def test_sem_conta_so_avisa(self):
        self.config.conta = None
        self.config.save()
        self.nota()
        self.sincronizar(P.ler_nfs(NF_PAGAS, date(2026, 1, 1), date(2026, 6, 30))['notas'])
        self.assertIn('falta dar baixa', NotaPortal.objects.get().aviso)

    def test_nota_do_sistema_anterior_sem_lancamento_nao_gera_aviso(self):
        nota = self.nota()
        Nota.objects.filter(pk=nota.pk).update(importada=True, movimento=None)
        self.sincronizar(P.ler_nfs(NF_PAGAS, date(2026, 1, 1), date(2026, 6, 30))['notas'])
        np = NotaPortal.objects.get()
        self.assertEqual((np.nota_id, np.aviso, np.baixada_em), (nota.pk, '', None))
        self.assertEqual(servicos.pendencias()['com_aviso'], 0)

    def test_nota_do_sistema_sem_lancamento_ganha_lancamento_na_baixa(self):
        nota = self.nota()
        Movimento.objects.filter(pk=nota.movimento_id).delete()
        Nota.objects.filter(pk=nota.pk).update(movimento=None)
        RegraFiscal.objects.filter(pk=nota.regra_id).update(
            categoria_financeira=Categoria.objects.get(chave='vendas_institucional'))
        self.sincronizar(P.ler_nfs(NF_PAGAS, date(2026, 1, 1), date(2026, 6, 30))['notas'])
        np = NotaPortal.objects.get()
        self.assertIsNotNone(np.baixada_em, np.aviso)
        nota.refresh_from_db()
        self.assertEqual((nota.movimento.valor, nota.movimento.data_pagamento), (D('1000.00'), date(2026, 3, 12)))

    def test_nota_do_sistema_sem_categoria_explica_o_motivo(self):
        nota = self.nota()
        Movimento.objects.filter(pk=nota.movimento_id).delete()
        Nota.objects.filter(pk=nota.pk).update(movimento=None)
        RegraFiscal.objects.filter(pk=nota.regra_id).update(categoria_financeira=None)
        self.sincronizar(P.ler_nfs(NF_PAGAS, date(2026, 1, 1), date(2026, 6, 30))['notas'])
        self.assertIn('não tem categoria financeira', NotaPortal.objects.get().aviso)

    def test_botao_nao_aparece_para_nota_do_sistema_anterior(self):
        nota = self.nota()
        Nota.objects.filter(pk=nota.pk).update(importada=True, movimento=None)
        self.sincronizar(P.ler_nfs(NF_PAGAS, date(2026, 1, 1), date(2026, 6, 30))['notas'])
        self.client.force_login(self.admin)
        r = self.client.get(reverse('ghc_painel'))
        self.assertContains(r, 'Nota do sistema anterior')
        self.assertNotContains(r, 'value="baixar"')
        np = NotaPortal.objects.get()
        with self.assertRaisesMessage(ValidationError, 'sistema anterior'):
            servicos.baixar(np, self.admin)

    def test_nota_inexistente_fica_com_aviso(self):
        self.sincronizar(P.ler_nfs(NF_PAGAS, date(2026, 1, 1), date(2026, 6, 30))['notas'])
        self.assertIn('não encontrada', NotaPortal.objects.get().aviso)

    @override_settings(GHC_SENHA='')
    def test_sem_senha_grava_erro(self):
        s = servicos.sincronizar()
        self.assertEqual(s.situacao, Sincronizacao.ERRO)
        self.assertIn('GHC_SENHA', s.erro)


class AFMTests(Base):
    def setUp(self):
        super().setUp()
        self.sincronizar()
        self.afm = AFM.objects.get()

    def test_importar_vira_empenho_e_aprende_o_nome(self):
        segunda = date(2026, 11, 30)
        self.assertEqual(servicos.semana_sugerida(self.afm), segunda, 'data + 5 dias → próxima segunda')
        with self.assertRaises(ValidationError):  # Banana caturra não é identificada sozinha
            servicos.importar(self.afm, self.admin, semana=segunda, produtos={})
        banana = self.afm.itens.get(item=2)
        empenho = servicos.importar(self.afm, self.admin, semana=segunda, produtos={banana.pk: self.banana})
        self.assertEqual((empenho.comprador, empenho.inicio, empenho.numero), (self.hnsc, segunda, 'AFM 60799/2026'))
        self.assertEqual(sorted((i.produto.nome, i.quantidade) for i in empenho.itens.all()),
                         [('Alface Crespa', D('20.00')), ('Banana', D('10.00'))])
        self.assertEqual(empenho.entregas(), [segunda])
        self.assertTrue(NomeProdutoComprador.objects.filter(origem='ghc', produto=self.banana).exists())
        self.afm.refresh_from_db()
        self.assertEqual((self.afm.situacao, self.afm.empenho), (AFM.IMPORTADA, empenho))
        with self.assertRaises(ValidationError):
            servicos.importar(self.afm, self.admin, semana=segunda, produtos={})

    def test_exige_segunda_e_comprador(self):
        with self.assertRaises(ValidationError):
            servicos.importar(self.afm, self.admin, semana=date(2026, 12, 1), produtos={})
        self.config.comprador_hnsc = None
        self.config.save()
        with self.assertRaises(ValidationError):
            servicos.importar(self.afm, self.admin, semana=date(2026, 11, 30), produtos={})
        self.assertFalse(Empenho.objects.exists())

    def test_ignorar_e_reabrir(self):
        with self.assertRaises(ValidationError):
            servicos.ignorar(self.afm, self.admin, 'x')
        servicos.ignorar(self.afm, self.admin, 'lançada à mão antes')
        self.assertEqual(self.afm.situacao, AFM.IGNORADA)
        servicos.reabrir(self.afm, self.admin)
        self.assertEqual(self.afm.situacao, AFM.NOVA)


class TelasTests(Base):
    def setUp(self):
        super().setUp()
        self.sincronizar()
        self.afm = AFM.objects.get()

    def usuario(self, nome, perfil):
        u = User.objects.create_user(nome, password='x', is_staff=True)
        MembroEquipe.objects.create(user=u, perfil=perfil)
        return u

    def test_acesso(self):
        for perfil, esperado in (('tesoureiro', 200), ('contador', 200), ('operador', 403), ('tecnico', 403)):
            self.client.force_login(self.usuario(perfil, perfil))
            self.assertEqual(self.client.get(reverse('ghc_painel')).status_code, esperado, perfil)
        self.client.force_login(User.objects.get(username='contador'))
        r = self.client.post(reverse('ghc_afm', args=[self.afm.pk]), {'acao': 'ignorar', 'motivo': 'tentando'})
        self.assertEqual(r.status_code, 404, 'contador só consulta')

    def test_painel_conferir_e_importar(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse('ghc_painel'))
        self.assertContains(r, '60799/2026')
        self.assertContains(r, '61000/2026', msg_prefix='AFM nova a abrir no portal')
        self.assertContains(r, 'Atualizar certidões')
        r = self.client.get(reverse('ghc_afm', args=[self.afm.pk]))
        self.assertContains(r, 'Alface Crespa (identificado)')
        banana = self.afm.itens.get(item=2)
        r = self.client.post(reverse('ghc_afm', args=[self.afm.pk]),
                             {'acao': 'importar', 'semana': '2026-11-30', f'produto_{banana.pk}': self.banana.pk})
        self.assertRedirects(r, reverse('ghc_painel'), fetch_redirect_response=False)
        self.assertTrue(Empenho.objects.filter(numero='AFM 60799/2026').exists())

    def test_configuracao_grava_responsavel(self):
        tesoureiro = self.usuario('tes', 'tesoureiro')
        self.client.force_login(tesoureiro)
        r = self.client.post(reverse('ghc_configuracao'), {'comprador_hnsc': self.hnsc.pk, 'conta': self.conta.pk,
                                                            'baixa_automatica': 'on', 'desde': '2026-01-01'})
        self.assertRedirects(r, reverse('ghc_painel'), fetch_redirect_response=False)
        self.assertEqual(Configuracao.atual().responsavel, tesoureiro)

    def test_visao_geral_mostra_pendencias(self):
        from gerencial.servicos import pendencias
        grupos = {g['area']: g['itens'] for g in pendencias(self.admin)}
        textos = ' '.join(i['texto'] for i in grupos['GHC'])
        self.assertIn('AFM do GHC para conferir', textos)
        self.assertIn('abrir lá uma vez', textos)

    def test_botao_atualizar(self):
        self.client.force_login(self.admin)
        with mock.patch.object(servicos, 'sincronizar') as sinc, mock.patch('threading.Thread') as linha:
            linha.return_value.start = lambda: sinc()
            r = self.client.post(reverse('ghc_painel'), {'acao': 'atualizar'})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(sinc.called)

    def test_vencimento_do_portal_nas_contas_a_receber(self):
        from gerencial import a_receber
        nota = self.nota()
        NotaPortal.objects.create(unidade=1, processo='1/2026', nota_fiscal='77', situacao=NotaPortal.A_PAGAR,
                                  vencimento=date(2026, 4, 30), valor_emitido=D('1000.00'), nota=nota)
        [l] = [x for x in a_receber.situacao(date(2026, 5, 10))['em_aberto'] if x['numero'] == 77]
        self.assertEqual((l['vencimento'], l['dias']), (date(2026, 4, 30), 10))
        self.assertIn('portal do fornecedor', l['avisos'][0])
