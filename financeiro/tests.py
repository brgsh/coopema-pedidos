import io
from datetime import date, timedelta
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from cooperados.models import Cooperado
from fornecimentos.models import Lancamento as LancamentoDoCooperado
from pedidos.models import MembroEquipe

from . import analise, extrato, servicos
from .models import Categoria, Conta, ItemOrcamento, LinhaExtrato, Movimento, Projeto


class Base(TestCase):
    def setUp(self):
        self.hoje = timezone.localdate()
        self.admin = User.objects.create_user('admin', password='x', is_staff=True, is_superuser=True)
        self.direcao = self._equipe('direcao', 'direcao')
        self.administrativo = self._equipe('adm', 'administrativo')
        self.operador = self._equipe('ze', 'operador')
        self.banco = Conta.objects.create(nome='Sicredi', saldo_inicial=D('1000'), data_saldo=self.hoje - timedelta(days=400))
        self.caixa = Conta.objects.create(nome='Caixa', tipo='caixa', saldo_inicial=D('0'),
                                          data_saldo=self.hoje - timedelta(days=400))
        self.vendas = Categoria.objects.get(chave='vendas')
        self.taxa = Categoria.objects.get(chave='taxa_vendas')
        self.repasses = Categoria.objects.get(chave='repasses')
        self.energia = Categoria.objects.get(chave='energia')

    def _equipe(self, nome, perfil):
        user = User.objects.create_user(nome, password='x', is_staff=True)
        MembroEquipe.objects.create(user=user, perfil=perfil)
        return user

    def lancar(self, tipo='despesa', valor='100', categoria=None, dias=0, pago=False, conta=None, **extra):
        categoria = categoria or (self.energia if tipo == 'despesa' else self.taxa)
        m = Movimento(tipo=tipo, descricao=extra.pop('descricao', 'Lançamento'), categoria=categoria, valor=D(valor),
                      data=self.hoje + timedelta(days=dias), conta=conta or self.banco if pago else conta, **extra)
        if pago:
            m.data_pagamento = self.hoje
        return servicos.lancar(m, self.admin)[0]


class LancamentoTests(Base):
    def test_plano_de_contas_padrao(self):
        self.assertGreaterEqual(Categoria.objects.count(), 20)
        self.assertTrue(Categoria.objects.filter(chave='repasses', tipo='despesa').exists())

    def test_saldo_baixa_estorno_e_cancelamento(self):
        self.assertEqual(servicos.saldo_da_conta(self.banco), D('1000'))
        a_pagar = self.lancar('despesa', '300', dias=3)
        recebido = self.lancar('receita', '500', pago=True)
        self.assertEqual(servicos.saldo_da_conta(self.banco), D('1500'), 'só entra o que foi pago')
        servicos.baixar(a_pagar, self.admin, data=self.hoje, conta=self.banco)
        self.assertEqual(servicos.saldo_da_conta(self.banco), D('1200'))
        with self.assertRaisesMessage(ValidationError, 'já está pago'):
            servicos.baixar(a_pagar, self.admin, data=self.hoje, conta=self.banco)
        servicos.estornar(a_pagar, self.admin, 'Paguei errado')
        self.assertEqual(servicos.saldo_da_conta(self.banco), D('1500'))
        with self.assertRaisesMessage(ValidationError, 'Desfaça a baixa'):
            servicos.cancelar(recebido, self.admin, 'Lançado em duplicidade')  # pago: estorna antes
        servicos.estornar(recebido, self.admin, 'Lançado em duplicidade')
        servicos.cancelar(recebido, self.admin, 'Lançado em duplicidade')
        self.assertEqual(servicos.saldo_da_conta(self.banco), D('1000'))
        with self.assertRaisesMessage(ValidationError, 'Informe o motivo'):
            servicos.cancelar(a_pagar, self.admin, ' ')

    def test_transferencia(self):
        t = Movimento(tipo='transferencia', descricao='Saque', valor=D('200'), data=self.hoje, data_pagamento=self.hoje,
                      conta=self.banco, conta_destino=self.caixa)
        servicos.lancar(t, self.admin)
        self.assertEqual((servicos.saldo_da_conta(self.banco), servicos.saldo_da_conta(self.caixa)), (D('800'), D('200')))
        self.assertEqual(servicos.saldos()[1], D('1000'), 'transferência não muda o total')
        with self.assertRaisesMessage(ValidationError, 'a mesma'):
            servicos.lancar(Movimento(tipo='transferencia', descricao='x', valor=D('1'), data=self.hoje, conta=self.banco,
                                      conta_destino=self.banco), self.admin)

    def test_validacoes(self):
        with self.assertRaisesMessage(ValidationError, 'é de despesa, não de receita'):
            servicos.lancar(Movimento(tipo='receita', descricao='x', valor=D('1'), data=self.hoje,
                                      categoria=self.energia), self.admin)
        with self.assertRaisesMessage(ValidationError, 'escolha a conta'):
            servicos.lancar(Movimento(tipo='despesa', descricao='x', valor=D('1'), data=self.hoje, categoria=self.energia,
                                      data_pagamento=self.hoje), self.admin)
        with self.assertRaisesMessage(ValidationError, 'no futuro'):
            servicos.lancar(Movimento(tipo='despesa', descricao='x', valor=D('1'), data=self.hoje, categoria=self.energia,
                                      data_pagamento=self.hoje + timedelta(days=1), conta=self.banco), self.admin)

    def test_parcelas(self):
        m = Movimento(tipo='despesa', descricao='Compra', categoria=self.energia, valor=D('100'), data=date(2026, 1, 31))
        parcelas = servicos.lancar(m, self.admin, parcelas=3)
        self.assertEqual([p.valor for p in parcelas], [D('33.33'), D('33.33'), D('33.34')])
        self.assertEqual([p.data for p in parcelas], [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31)])
        self.assertEqual(len({p.grupo_parcelas for p in parcelas}), 1)
        self.assertEqual(parcelas[1].descricao, 'Compra (2/3)')

    def test_vencidos_e_totais(self):
        self.lancar('despesa', '100', dias=-3)
        self.lancar('despesa', '50', dias=4)
        self.lancar('receita', '70', dias=-1)
        t = servicos.totais_em_aberto(self.hoje)
        self.assertEqual((t['pagar']['total'], t['pagar']['vencido'], t['pagar']['semana']), (D('150'), D('100'), D('50')))
        self.assertEqual((t['receber']['n'], t['receber']['n_vencidos']), (1, 1))

    def test_trazer_repasses_do_extrato_dos_cooperados(self):
        c = Cooperado.objects.create(nome='Ana')
        for tipo, valor in (('repasse', '400'), ('adiantamento', '100'), ('desconto', '50')):
            LancamentoDoCooperado.objects.create(cooperado=c, data=self.hoje, tipo=tipo, valor=D(valor),
                                                 descricao='PIX', criado_por=self.admin)
        self.assertEqual(servicos.repasses_nao_trazidos().count(), 2, 'desconto não é dinheiro que sai')
        self.assertEqual(servicos.trazer_repasses(self.banco, self.admin), 2)
        self.assertEqual(servicos.trazer_repasses(self.banco, self.admin), 0, 'não traz duas vezes')
        self.assertEqual(servicos.saldo_da_conta(self.banco), D('500'))
        m = Movimento.objects.get(valor=D('400'))
        self.assertEqual((m.categoria, m.contraparte, m.origem), (self.repasses, 'Ana', 'extrato'))


class RelatoriosTests(Base):
    def test_resultado_e_fluxo(self):
        self.lancar('receita', '1000', categoria=self.taxa, pago=True)
        self.lancar('despesa', '300', pago=True)
        self.lancar('despesa', '200', dias=10)   # em aberto, mesmo mês ou próximo
        r = servicos.resultado(date(self.hoje.year, 1, 1), date(self.hoje.year, 12, 31))
        self.assertEqual(r['total_receitas'], D('1000'))
        self.assertGreaterEqual(r['total_despesas'], D('300'))
        caixa = servicos.resultado(date(self.hoje.year, 1, 1), date(self.hoje.year, 12, 31), so_pagos=True)
        self.assertEqual((caixa['total_receitas'], caixa['total_despesas'], caixa['resultado']), (D('1000'), D('300'), D('700')))
        inicial, meses = servicos.fluxo_de_caixa(self.hoje.year)
        self.assertEqual(inicial, D('1000'))
        self.assertEqual(meses[-1]['saldo'], D('1700'))
        self.assertEqual(meses[self.hoje.month - 1]['liquido'], D('700'))

    def test_orcamento(self):
        servicos.salvar_orcamento(self.hoje.year, {(self.energia.pk, 1): D('400'), (self.taxa.pk, 1): D('1000')})
        self.lancar('despesa', '450', dias=-(self.hoje.timetuple().tm_yday - 1))  # 1º de janeiro
        linha = [l for l in servicos.orcamento(self.hoje.year) if l['categoria'] == self.energia][0]
        self.assertEqual((linha['orcado'], linha['realizado'], linha['diferenca']), (D('400'), D('450'), D('50')))
        servicos.salvar_orcamento(self.hoje.year, {(self.energia.pk, 1): D('0')})
        self.assertFalse(ItemOrcamento.objects.filter(categoria=self.energia).exists(), 'zero apaga')
        with self.assertRaisesMessage(ValidationError, 'não pode ser negativo'):
            servicos.salvar_orcamento(self.hoje.year, {(self.energia.pk, 2): D('-1')})
        self.assertEqual(servicos.copiar_orcamento(self.hoje.year, self.hoje.year + 1), 1)
        with self.assertRaisesMessage(ValidationError, 'já tem orçamento'):
            servicos.copiar_orcamento(self.hoje.year, self.hoje.year + 1)

    def test_projecao_com_cenarios(self):
        primeiro = date(self.hoje.year, self.hoje.month, 1)
        proximo = servicos._mais_meses(primeiro, 1)
        servicos.salvar_orcamento(proximo.year, {(self.taxa.pk, proximo.month): D('2000'),
                                                 (self.energia.pk, proximo.month): D('500')})
        self.lancar('despesa', '800', dias=-40)        # vencida de meses atrás: cai no mês corrente
        self.lancar('despesa', '700', categoria=self.energia, dias=(proximo - self.hoje).days + 3)  # maior que o orçado
        base = analise.projetar(3, hoje=self.hoje)
        atual, seguinte = base['linhas'][:2]
        self.assertEqual(atual['saidas'], D('800'))
        self.assertEqual((seguinte['entradas'], seguinte['saidas']), (D('2000'), D('700')), 'vale o maior entre orçado e lançado')
        self.assertEqual(seguinte['saldo'], D('1000') - 800 + 2000 - 700)
        pessimista = analise.projetar(3, D('-15'), D('10'), hoje=self.hoje)
        self.assertEqual(pessimista['linhas'][1]['entradas'], D('1700'))
        self.assertEqual(pessimista['linhas'][1]['saidas'], D('770'))

    def test_viabilidade(self):
        p = Projeto(nome='Trator novo', investimento=D('1000'), anos=5, receita_anual=D('400'), custo_anual=D('0'),
                    taxa_desconto=D('10'), criado_por=self.admin)
        a = analise.analisar(p)
        self.assertEqual(a['vpl'], D('516.31'))           # 400 × 3,7908 − 1000
        self.assertAlmostEqual(a['tir'], 28.65, places=1)
        self.assertEqual(a['retorno'], 2.5)
        self.assertTrue(a['viavel'])
        ruim = analise.analisar(Projeto(nome='x', investimento=D('1000'), anos=3, receita_anual=D('200'), custo_anual=D('50'),
                                        taxa_desconto=D('10'), valor_residual=D('0')))
        self.assertFalse(ruim['viavel'])
        self.assertIsNone(ruim['retorno'])
        self.assertIsNone(analise.analisar(Projeto(nome='x', investimento=D('1000'), anos=3, receita_anual=D('0'),
                                                   custo_anual=D('10')))['tir'])
        com_residual = analise.analisar(Projeto(nome='x', investimento=D('1000'), anos=2, receita_anual=D('0'),
                                                custo_anual=D('0'), valor_residual=D('1210'), taxa_desconto=D('10')))
        self.assertEqual(com_residual['vpl'], D('0.00'))
        self.assertAlmostEqual(com_residual['tir'], 10.0, places=1)

    def test_exportar_para_o_contador(self):
        self.lancar('despesa', '123.45', pago=True, descricao='Conta de luz', contraparte='RGE', documento='NF 99')
        planilha = analise.exportar_xlsx(self.hoje - timedelta(days=1), self.hoje + timedelta(days=1))
        from openpyxl import load_workbook
        linhas = list(load_workbook(io.BytesIO(planilha)).active.values)
        self.assertEqual(linhas[0][5], 'Descrição')
        self.assertEqual((linhas[1][5], linhas[1][6], linhas[1][10]), ('Conta de luz', 'RGE', 123.45))
        csv = analise.exportar_csv(self.hoje, self.hoje).decode('utf-8-sig')
        self.assertIn('Conta de luz', csv)
        self.assertIn('123,45', csv)


OFX = """OFXHEADER:100
DATA:OFXSGML
VERSION:102
CHARSET:1252

<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><BANKTRANLIST>
<STMTTRN>
<TRNTYPE>DEBIT
<DTPOSTED>{d1}120000[-3:BRT]
<TRNAMT>-250.00
<FITID>A001
<MEMO>PAGAMENTO ENERGIA RGE
</STMTTRN>
<STMTTRN>
<TRNTYPE>CREDIT
<DTPOSTED>{d2}
<TRNAMT>1.980,50
<FITID>A002
<NAME>PIX RECEBIDO
<MEMO>PREFEITURA MORUNGAVA
</STMTTRN>
</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"""


class ExtratoTests(Base):
    def ofx(self):
        return OFX.format(d1=f'{self.hoje:%Y%m%d}', d2=f'{self.hoje:%Y%m%d}').encode('cp1252')

    def test_importa_ofx_sem_duplicar(self):
        self.assertEqual(extrato.importar(self.banco, 'extrato.ofx', self.ofx()), (2, 0))
        self.assertEqual(extrato.importar(self.banco, 'extrato.ofx', self.ofx()), (0, 2))
        energia, pix = LinhaExtrato.objects.order_by('id_externo')
        self.assertEqual((energia.valor, energia.descricao, pix.valor), (D('-250.00'), 'PAGAMENTO ENERGIA RGE', D('1980.50')))
        self.assertEqual(pix.descricao, 'PIX RECEBIDO PREFEITURA MORUNGAVA')

    def test_importa_csv_e_excel(self):
        csv = f'Data;Histórico;Crédito;Débito\n{self.hoje:%d/%m/%Y};Taxa de manutenção;;12,90\n{self.hoje:%d/%m/%Y};Depósito;1.500,00;\n'
        self.assertEqual(extrato.importar(self.banco, 'x.csv', csv.encode('cp1252')), (2, 0))
        self.assertEqual(sorted(LinhaExtrato.objects.values_list('valor', flat=True)), [D('-12.90'), D('1500.00')])
        self.assertEqual(extrato.importar(self.banco, 'x.csv', csv.encode('cp1252')), (0, 2), 'mesma planilha: nada novo')
        from openpyxl import Workbook
        livro = Workbook()
        livro.active.append(['Extrato do banco'])
        livro.active.append(['Data', 'Descrição', 'Valor'])
        livro.active.append([self.hoje, 'Tarifa', -9.5])
        livro.active.append([self.hoje, 'Tarifa', -9.5])  # duas linhas idênticas no mesmo dia são duas tarifas
        saida = io.BytesIO()
        livro.save(saida)
        self.assertEqual(extrato.importar(self.banco, 'x.xlsx', saida.getvalue()), (2, 0))
        with self.assertRaisesMessage(ValidationError, 'OFX, CSV ou Excel'):
            extrato.importar(self.banco, 'x.pdf', b'')
        with self.assertRaisesMessage(ValidationError, 'cabeçalho'):
            extrato.importar(self.banco, 'y.csv', b'a;b\n1;2\n')

    def test_conciliar_com_lancamento_em_aberto(self):
        extrato.importar(self.banco, 'extrato.ofx', self.ofx())
        a_pagar = self.lancar('despesa', '250', dias=2, descricao='Energia')
        linha = LinhaExtrato.objects.get(valor=D('-250.00'))
        self.assertEqual(extrato.sugestoes(linha), [a_pagar])
        extrato.conciliar(linha, a_pagar, self.admin)
        a_pagar.refresh_from_db()
        self.assertEqual((a_pagar.data_pagamento, a_pagar.conta), (linha.data, self.banco))
        self.assertEqual(servicos.saldo_da_conta(self.banco), D('750'))
        with self.assertRaisesMessage(ValidationError, 'já foi conciliada'):
            extrato.conciliar(linha, a_pagar, self.admin)
        with self.assertRaisesMessage(ValidationError, 'conciliado com o extrato'):
            servicos.cancelar(a_pagar, self.admin, 'x')
        extrato.desfazer(linha, self.admin)
        a_pagar.refresh_from_db()
        self.assertIsNone(a_pagar.data_pagamento)
        self.assertTrue(linha.pendente())

    def test_conciliar_valor_ou_sentido_diferente(self):
        extrato.importar(self.banco, 'extrato.ofx', self.ofx())
        linha = LinhaExtrato.objects.get(valor=D('-250.00'))
        with self.assertRaisesMessage(ValidationError, 'valor do banco'):
            extrato.conciliar(linha, self.lancar('despesa', '251'), self.admin)
        with self.assertRaisesMessage(ValidationError, 'sentidos diferentes'):
            extrato.conciliar(linha, self.lancar('receita', '250'), self.admin)

    def test_criar_lancamento_da_linha_e_ignorar(self):
        extrato.importar(self.banco, 'extrato.ofx', self.ofx())
        pix = LinhaExtrato.objects.get(valor=D('1980.50'))
        m = extrato.criar_lancamento(pix, self.admin, self.taxa, contraparte='Prefeitura')
        self.assertEqual((m.tipo, m.valor, m.pago(), m.conta), ('receita', D('1980.50'), True, self.banco))
        self.assertEqual(servicos.saldo_da_conta(self.banco), D('2980.50'))
        extrato.desfazer(pix, self.admin)
        m.refresh_from_db()
        self.assertTrue(m.cancelado, 'lançamento criado pela linha é cancelado ao desfazer')
        self.assertEqual(servicos.saldo_da_conta(self.banco), D('1000'))
        extrato.ignorar(pix)
        self.assertFalse(pix.pendente())


class TelasTests(Base):
    def test_acesso_so_direcao_e_administrador(self):
        for usuario, esperado in ((self.admin, 200), (self.direcao, 200), (self.administrativo, 403), (self.operador, 403)):
            self.client.force_login(usuario)
            self.assertEqual(self.client.get(reverse('financeiro')).status_code, esperado, usuario)
            self.assertEqual(self.client.get(reverse('lancamentos')).status_code, esperado, usuario)
        self.client.force_login(self.direcao)
        self.assertContains(self.client.get(reverse('visao_geral')), '>Financeiro</a>')

    def test_telas_abrem(self):
        self.lancar('despesa', '10', dias=-2, descricao='Vencida')
        self.client.force_login(self.admin)
        projeto = Projeto.objects.create(nome='P', investimento=D('100'), receita_anual=D('50'), criado_por=self.admin)
        for url in (reverse('financeiro'), reverse('lancamentos'), reverse('lancamentos') + '?situacao=vencidos&tipo=despesa&q=venc',
                    reverse('lancamento_novo') + '?tipo=receita', reverse('contas_financeiras'), reverse('conta_nova'),
                    reverse('categoria_nova'), reverse('extrato_banco'), reverse('resultado'), reverse('resultado') + '?mes=3&base=caixa',
                    reverse('fluxo'), reverse('orcamento'), reverse('projecao'), reverse('projetos'), reverse('projeto_novo'),
                    reverse('projeto', args=[projeto.pk]), reverse('projeto_editar', args=[projeto.pk]),
                    reverse('exportar_financeiro')):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertContains(self.client.get(reverse('lancamentos') + '?situacao=vencidos'), 'Vencida')
        self.assertEqual(self.client.get(reverse('resultado') + '?mes=13').status_code, 404)
        arquivo = self.client.get(reverse('exportar_financeiro') + '?formato=xlsx')
        self.assertEqual(arquivo.status_code, 200)
        self.assertIn('attachment', arquivo['Content-Disposition'])

    def test_fluxo_pela_tela(self):
        self.client.force_login(self.direcao)
        self.client.post(reverse('lancamento_novo'), {
            'tipo': 'despesa', 'descricao': 'Material de limpeza', 'categoria': self.energia.pk, 'valor': '89,90',
            'data': self.hoje.isoformat(), 'parcelas': '2'})
        m1, m2 = Movimento.objects.order_by('data')
        self.assertEqual((m1.descricao, m1.valor + m2.valor), ('Material de limpeza (1/2)', D('89.90')))
        self.client.post(reverse('lancamento_acao', args=[m1.pk, 'baixar']), {'data': self.hoje.isoformat(), 'conta': self.banco.pk})
        m1.refresh_from_db()
        self.assertTrue(m1.pago())
        self.client.post(reverse('lancamento_acao', args=[m2.pk, 'cancelar']), {'motivo': 'Desisti'})
        m2.refresh_from_db()
        self.assertTrue(m2.cancelado)
        self.client.post(reverse('orcamento') + f'?ano={self.hoje.year}', {f'o_{self.energia.pk}_3': '1.200,50'})
        self.assertEqual(ItemOrcamento.objects.get().valor, D('1200.50'))
        self.client.post(reverse('projeto_novo'), {'nome': 'Câmara fria', 'investimento': '50000', 'anos': '8',
                                                   'receita_anual': '15000', 'custo_anual': '4000', 'crescimento': '3',
                                                   'inflacao_custos': '4', 'valor_residual': '10000', 'taxa_desconto': '10'})
        self.assertTrue(Projeto.objects.filter(nome='Câmara fria').exists())

    def test_importar_pela_tela(self):
        self.client.force_login(self.direcao)
        arquivo = SimpleUploadedFile('extrato.ofx', OFX.format(d1=f'{self.hoje:%Y%m%d}', d2=f'{self.hoje:%Y%m%d}').encode('cp1252'))
        self.client.post(reverse('extrato_banco'), {'conta': self.banco.pk, 'arquivo': arquivo})
        self.assertEqual(LinhaExtrato.objects.count(), 2)
        self.assertContains(self.client.get(reverse('extrato_banco')), 'PAGAMENTO ENERGIA RGE')
        linha = LinhaExtrato.objects.get(valor=D('-250.00'))
        self.client.post(reverse('extrato_acao', args=[linha.pk, 'criar']), {'categoria': self.energia.pk, 'descricao': 'Luz'})
        linha.refresh_from_db()
        self.assertEqual(linha.movimento.descricao, 'Luz')
