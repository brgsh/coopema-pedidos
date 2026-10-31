"""
Regressão da integridade do financeiro depois da baixa e da conciliação (branch fix/financeiro-integridade-pos-baixa).

Cobre: parcelas em centavos inteiros, edição centralizada e travada, baixa/estorno/cancelamento transacionais e
idempotentes, tela velha, conciliação, origens espelhadas (NF-e, banco), exercício aprovado, Django Admin,
gravação direta e o relatório de auditoria somente leitura.
"""

import io
import re
from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path
from unittest import mock

from django.contrib import admin
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import RequestFactory
from django.urls import reverse

from cooperados.models import Cooperado
from fornecimentos.models import Lancamento as LancamentoDoCooperado

from . import extrato, servicos
from .models import Apuracao, Categoria, LinhaExtrato, Movimento
from .tests import Base


def historico(m):
    return Movimento.objects.get(pk=m.pk).history.count()


class Preparo(Base):
    def linha(self, valor='-250', id_externo='L1', data=None, conta=None):
        return LinhaExtrato.objects.create(conta=conta or self.banco, data=data or self.hoje, descricao='Banco',
                                           valor=D(valor), id_externo=id_externo)

    def conciliado(self, valor='250'):
        m = self.lancar('despesa', valor, dias=2)
        linha = self.linha('-' + valor)
        extrato.conciliar(linha, m, self.admin)
        m.refresh_from_db()
        return m, linha

    def fechar(self, ano):
        return Apuracao.objects.create(ano=ano, status=Apuracao.APROVADA)


# ─── Parcelas ────────────────────────────────────────────────────────────────

class ParcelasTests(Preparo):
    def parcelar(self, total, n, **extra):
        m = Movimento(tipo='despesa', descricao='Compra', categoria=self.energia, valor=D(total),
                      data=date(2026, 1, 15), **extra)
        return servicos.lancar(m, self.admin, parcelas=n)

    def test_soma_exata_e_nenhuma_parcela_zero(self):
        for total, n in (('100', 3), ('100', 6), ('0.10', 3), ('1000', 7), ('0.03', 3), ('99.99', 12), ('1.20', 120)):
            parcelas = self.parcelar(total, n)
            valores = [p.valor for p in parcelas]
            self.assertEqual(sum(valores), D(total), (total, n))
            self.assertTrue(all(v >= D('0.01') for v in valores), (total, n, valores))
            self.assertEqual(valores[:-1], [valores[0]] * (n - 1), 'o resto vai só para a última')

    def test_caso_atual_preservado(self):
        valores = [p.valor for p in self.parcelar('100', 3)]
        self.assertEqual(valores, [D('33.33'), D('33.33'), D('33.34')])

    def test_valores_que_hoje_davam_parcela_ruim(self):
        self.assertEqual([p.valor for p in self.parcelar('100', 6)], [D('16.66')] * 5 + [D('16.70')])
        self.assertEqual([p.valor for p in self.parcelar('0.03', 3)], [D('0.01')] * 3)

    def test_recusa_quando_nao_cabe_um_centavo_por_parcela(self):
        antes = Movimento.objects.count()
        for total, n in (('0.02', 3), ('0.01', 3), ('1.00', 120)):
            with self.assertRaisesMessage(ValidationError, 'pelo menos R$ 0,01'):
                self.parcelar(total, n)
        self.assertEqual(Movimento.objects.count(), antes, 'nada é criado')

    def test_recusa_mais_de_duas_casas(self):
        with self.assertRaisesMessage(ValidationError, 'duas casas'):
            self.parcelar('10.005', 2)

    def test_numero_de_parcelas_e_intervalo(self):
        for n in (0, 121):
            with self.assertRaisesMessage(ValidationError, '1 a 120'):
                self.parcelar('100', n)
        m = Movimento(tipo='despesa', descricao='x', categoria=self.energia, valor=D('100'), data=self.hoje)
        for meses in (0, 13, -1):
            with self.assertRaisesMessage(ValidationError, 'intervalo'):
                servicos.lancar(m, self.admin, parcelas=2, a_cada_meses=meses)

    def test_tudo_ou_nada_se_uma_parcela_falha(self):
        real = servicos._gravar
        chamadas = []

        def falha_na_segunda(*args, **kwargs):
            chamadas.append(1)
            if len(chamadas) == 2:
                raise ValidationError('falhou')
            return real(*args, **kwargs)

        antes = Movimento.objects.count()
        with mock.patch.object(servicos, '_gravar', side_effect=falha_na_segunda):
            with self.assertRaises(ValidationError):
                self.parcelar('90', 3)
        self.assertEqual(Movimento.objects.count(), antes)

    def test_primeira_paga_exige_conta(self):
        with self.assertRaisesMessage(ValidationError, 'escolha a conta'):
            self.parcelar('90', 3, data_pagamento=self.hoje)
        parcelas = self.parcelar('90', 3, data_pagamento=self.hoje, conta=self.banco)
        self.assertEqual([p.pago() for p in parcelas], [True, False, False])

    def test_descricao_cabe_nos_250_caracteres(self):
        m = Movimento(tipo='despesa', descricao='x' * 250, categoria=self.energia, valor=D('90'), data=self.hoje)
        parcelas = servicos.lancar(m, self.admin, parcelas=12)
        self.assertTrue(all(len(p.descricao) <= 250 for p in parcelas))
        self.assertTrue(parcelas[11].descricao.endswith('(12/12)'))


# ─── Edição centralizada ─────────────────────────────────────────────────────

class EdicaoTests(Preparo):
    def test_em_aberto_edita_tudo_o_que_e_editavel(self):
        m = self.lancar('despesa', '100', dias=5)
        outra = self.lancar('despesa', '1', dias=1).categoria
        servicos.editar(m, self.admin, {'valor': D('120.50'), 'descricao': 'Novo', 'data': self.hoje + timedelta(days=9),
                                        'contraparte': 'RGE', 'documento': 'NF 1', 'observacoes': 'obs',
                                        'conta': self.banco, 'categoria': outra})
        m.refresh_from_db()
        self.assertEqual((m.valor, m.descricao, m.contraparte, m.conta), (D('120.50'), 'Novo', 'RGE', self.banco))

    def test_pago_nao_aceita_mudar_caixa_nem_classificacao(self):
        m = self.lancar('despesa', '100', pago=True)
        outra_categoria = Categoria.objects.filter(tipo='despesa').exclude(pk=m.categoria_id).first()
        for campo, novo in (('valor', D('101')), ('tipo', 'receita'), ('conta', self.caixa), ('conta_destino', self.caixa),
                            ('categoria', outra_categoria), ('data', m.data + timedelta(days=40))):
            with self.assertRaisesMessage(ValidationError, 'depois da baixa', msg=campo):
                servicos.editar(m, self.admin, {campo: novo})
        m.refresh_from_db()
        self.assertEqual((m.valor, m.tipo, m.conta, m.data), (D('100'), 'despesa', self.banco, self.hoje))

    def test_pago_edita_descritivos_sem_motivo(self):
        m = self.lancar('despesa', '100', pago=True)
        servicos.editar(m, self.admin, {'descricao': 'Luz de março', 'contraparte': 'RGE', 'documento': 'NF 9',
                                        'observacoes': 'conferida'})
        m.refresh_from_db()
        self.assertEqual((m.descricao, m.contraparte, m.documento, m.observacoes), ('Luz de março', 'RGE', 'NF 9', 'conferida'))
        self.assertTrue(m.pago())

    def test_conciliado_nao_aceita_mudar_caixa(self):
        m, linha = self.conciliado()
        with self.assertRaisesMessage(ValidationError, 'depois da baixa'):
            servicos.editar(m, self.admin, {'valor': D('251')})
        with self.assertRaisesMessage(ValidationError, 'depois da baixa'):
            servicos.editar(m, self.admin, {'conta': self.caixa})
        m.refresh_from_db()
        self.assertEqual((m.valor, m.conta, m.data_pagamento), (D('250'), self.banco, linha.data))
        self.assertEqual(servicos.saldo_da_conta(self.banco), D('750'))

    def test_data_de_pagamento_nunca_muda_pela_edicao(self):
        em_aberto = self.lancar('despesa', '10')
        pago = self.lancar('despesa', '10', pago=True)
        with self.assertRaisesMessage(ValidationError, 'desfazer baixa'):
            servicos.editar(em_aberto, self.admin, {'data_pagamento': self.hoje})
        with self.assertRaisesMessage(ValidationError, 'desfazer baixa'):
            servicos.editar(pago, self.admin, {'data_pagamento': None})
        pago.refresh_from_db()
        self.assertTrue(pago.pago())

    def test_campo_desconhecido_ou_de_sistema_e_recusado(self):
        m = self.lancar('despesa', '10')
        for campo in ('cancelado', 'origem', 'origem_id', 'grupo_parcelas', 'criado_por', 'motivo_cancelamento', 'inexistente'):
            with self.assertRaises(ValidationError, msg=campo):
                servicos.editar(m, self.admin, {campo: 'x'})

    def test_cancelado_nao_edita(self):
        m = self.lancar('despesa', '10')
        servicos.cancelar(m, self.admin, 'erro')
        with self.assertRaisesMessage(ValidationError, 'cancelado'):
            servicos.editar(m, self.admin, {'descricao': 'x'})

    def test_sem_mudanca_nao_cria_historico(self):
        m = self.lancar('despesa', '10')
        antes = historico(m)
        servicos.editar(m, self.admin, {'descricao': m.descricao, 'valor': D('10.00')})
        self.assertEqual(historico(m), antes)

    def test_historico_guarda_autor_e_campos(self):
        m = self.lancar('despesa', '10')
        servicos.editar(m, self.direcao, {'descricao': 'Outra'})
        ultimo = Movimento.objects.get(pk=m.pk).history.first()
        self.assertEqual(ultimo.history_user, self.direcao)
        self.assertIn('descricao', ultimo.history_change_reason)

    def test_tela_velha_nao_desfaz_a_baixa_de_outro(self):
        m = self.lancar('despesa', '100', dias=3)
        versao = servicos.versao(m)
        servicos.baixar(m, self.admin, data=self.hoje, conta=self.banco)
        with self.assertRaisesMessage(ValidationError, 'outra pessoa'):
            servicos.editar(m, self.admin, {'descricao': 'Editado com a tela velha'}, versao=versao)
        m.refresh_from_db()
        self.assertTrue(m.pago())
        self.assertNotEqual(m.descricao, 'Editado com a tela velha')
        servicos.editar(m, self.admin, {'descricao': 'Com a tela nova'}, versao=servicos.versao(m))

    def test_trocar_categoria_exige_autorizacao_da_assembleia(self):
        exigente = Categoria.objects.exclude(autorizacao='').filter(tipo='despesa').first()
        self.assertIsNotNone(exigente, 'o plano de contas tem categoria que exige assembleia')
        m = self.lancar('despesa', '100', dias=5)
        with self.assertRaisesMessage(ValidationError, 'exige autorização da assembleia'):
            servicos.editar(m, self.admin, {'categoria': exigente})
        m.refresh_from_db()
        self.assertNotEqual(m.categoria, exigente)

    def test_editar_valor_nao_reexige_autorizacao_de_categoria_antiga(self):
        exigente = Categoria.objects.exclude(autorizacao='').filter(tipo='despesa').first()
        m = self.lancar('despesa', '100', dias=5)
        Movimento.objects.filter(pk=m.pk).update(categoria=exigente)  # dado antigo, sem assembleia
        m.refresh_from_db()
        servicos.editar(m, self.admin, {'descricao': 'ajuste de texto'})

    def test_transferencia_pode_ser_editada_em_aberto(self):
        t = Movimento(tipo='transferencia', descricao='Saque', valor=D('50'), data=self.hoje, conta=self.banco,
                      conta_destino=self.caixa)
        t = servicos.lancar(t, self.admin)[0]
        servicos.editar(t, self.admin, {'valor': D('60')})
        t.refresh_from_db()
        self.assertEqual(t.valor, D('60'))


# ─── Baixa, estorno e cancelamento ───────────────────────────────────────────

class EstadoTests(Preparo):
    def test_baixar_duas_vezes_tem_um_efeito(self):
        m = self.lancar('despesa', '300', dias=3)
        servicos.baixar(m, self.admin, data=self.hoje, conta=self.banco)
        h = historico(m)
        with self.assertRaisesMessage(ValidationError, 'já está pago'):
            servicos.baixar(m, self.admin, data=self.hoje, conta=self.banco)
        self.assertEqual((historico(m), servicos.saldo_da_conta(self.banco)), (h, D('700')))

    def test_baixar_com_instancia_velha(self):
        m = self.lancar('despesa', '300', dias=3)
        velha = Movimento.objects.get(pk=m.pk)
        servicos.baixar(m, self.admin, data=self.hoje, conta=self.banco)
        self.assertFalse(velha.pago())
        with self.assertRaisesMessage(ValidationError, 'já está pago'):
            servicos.baixar(velha, self.admin, data=self.hoje, conta=self.caixa)
        m.refresh_from_db()
        self.assertEqual(m.conta, self.banco, 'a segunda baixa não troca a conta')

    def test_baixar_atualiza_a_instancia_recebida(self):
        m = self.lancar('despesa', '300', dias=3)
        servicos.baixar(m, self.admin, data=self.hoje, conta=self.banco)
        self.assertTrue(m.pago())

    def test_baixar_cancelado(self):
        m = self.lancar('despesa', '10')
        servicos.cancelar(m, self.admin, 'erro')
        with self.assertRaisesMessage(ValidationError, 'cancelado'):
            servicos.baixar(m, self.admin, data=self.hoje, conta=self.banco)

    def test_estornar_volta_o_saldo_e_guarda_o_historico(self):
        m = self.lancar('despesa', '300', pago=True)
        h = historico(m)
        servicos.estornar(m, self.admin, 'Paguei errado')
        self.assertEqual(servicos.saldo_da_conta(self.banco), D('1000'))
        self.assertEqual(historico(m), h + 1)
        versoes = list(Movimento.objects.get(pk=m.pk).history.order_by('history_id'))
        self.assertIsNotNone(versoes[-2].data_pagamento, 'a versão paga continua no histórico')
        self.assertIn('Paguei errado', versoes[-1].history_change_reason)

    def test_estornar_duas_vezes(self):
        m = self.lancar('despesa', '300', pago=True)
        servicos.estornar(m, self.admin, 'x')
        with self.assertRaisesMessage(ValidationError, 'não está pago'):
            servicos.estornar(m, self.admin, 'x')

    def test_estornar_conciliado_e_cancelado_recusa(self):
        m, _ = self.conciliado()
        with self.assertRaisesMessage(ValidationError, 'conciliado com o extrato'):
            servicos.estornar(m, self.admin, 'x')
        outro = self.lancar('despesa', '5', pago=True)
        Movimento.objects.filter(pk=outro.pk).update(cancelado=True)  # dado legado: pago e cancelado
        with self.assertRaisesMessage(ValidationError, 'cancelado'):
            servicos.estornar(outro, self.admin, 'x')

    def test_estornar_exige_motivo(self):
        m = self.lancar('despesa', '300', pago=True)
        with self.assertRaisesMessage(ValidationError, 'Informe o motivo'):
            servicos.estornar(m, self.admin, '  ')
        self.assertTrue(Movimento.objects.get(pk=m.pk).pago())

    def test_cancelar_pago_recusa(self):
        m = self.lancar('despesa', '300', pago=True)
        with self.assertRaisesMessage(ValidationError, 'Desfaça a baixa'):
            servicos.cancelar(m, self.admin, 'x')
        self.assertEqual(servicos.saldo_da_conta(self.banco), D('700'))

    def test_estornar_e_depois_cancelar(self):
        m = self.lancar('despesa', '300', pago=True)
        h = historico(m)
        servicos.estornar(m, self.admin, 'pagamento errado')
        servicos.cancelar(m, self.admin, 'lançamento duplicado')
        m.refresh_from_db()
        self.assertTrue(m.cancelado)
        self.assertEqual(historico(m), h + 2, 'cada passo deixa sua linha')
        self.assertEqual(servicos.saldo_da_conta(self.banco), D('1000'))

    def test_cancelar_duas_vezes_e_nao_reabre(self):
        m = self.lancar('despesa', '30')
        servicos.cancelar(m, self.admin, 'erro')
        with self.assertRaisesMessage(ValidationError, 'já cancelado'):
            servicos.cancelar(m, self.admin, 'erro')
        with self.assertRaises(ValidationError):
            servicos.baixar(m, self.admin, data=self.hoje, conta=self.banco)

    def test_cancelar_conciliado_recusa(self):
        m, _ = self.conciliado()
        with self.assertRaisesMessage(ValidationError, 'conciliado com o extrato'):
            servicos.cancelar(m, self.admin, 'x')

    def test_historico_guarda_o_autor_fora_de_requisicao(self):
        m = self.lancar('despesa', '30', dias=2)
        servicos.baixar(m, self.direcao, data=self.hoje, conta=self.banco)
        self.assertEqual(Movimento.objects.get(pk=m.pk).history.first().history_user, self.direcao)

    def test_saldos_nao_mudam_com_a_protecao(self):
        a = self.lancar('despesa', '300', dias=3)
        self.lancar('receita', '500', pago=True)
        servicos.baixar(a, self.admin, data=self.hoje, conta=self.banco)
        self.assertEqual(servicos.saldo_da_conta(self.banco), D('1200'))
        servicos.estornar(a, self.admin, 'x')
        self.assertEqual(servicos.saldo_da_conta(self.banco), D('1500'))


# ─── Conciliação ─────────────────────────────────────────────────────────────

class ConciliacaoTests(Preparo):
    def test_duas_linhas_disputando_o_mesmo_lancamento(self):
        m = self.lancar('despesa', '250', dias=2)
        a, b = self.linha('-250', 'A'), self.linha('-250', 'B')
        velho = Movimento.objects.get(pk=m.pk)
        extrato.conciliar(a, m, self.admin)
        with self.assertRaises(ValidationError):
            extrato.conciliar(b, velho, self.admin)
        b.refresh_from_db()
        self.assertTrue(b.pendente())
        self.assertEqual(LinhaExtrato.objects.filter(movimento=m).count(), 1)

    def test_integrity_error_da_relacao_vira_validacao(self):
        m = self.lancar('despesa', '250', dias=2)
        a, b = self.linha('-250', 'A'), self.linha('-250', 'B')
        extrato.conciliar(a, m, self.admin)
        outro = self.lancar('despesa', '250', dias=2)
        with mock.patch.object(servicos, 'baixar'):  # a baixa passa; a linha já é do lançamento m
            b.movimento_id = None
            with mock.patch.object(type(b), 'save', side_effect=__import__('django').db.IntegrityError('uniq')):
                with self.assertRaises(ValidationError):
                    extrato.conciliar(b, outro, self.admin)

    def test_desfazer_de_lancamento_do_banco_estorna_e_cancela_em_ordem(self):
        linha = self.linha('1980.50', 'P')
        m = extrato.criar_lancamento(linha, self.admin, self.taxa, contraparte='Prefeitura')
        h = historico(m)
        extrato.desfazer(linha, self.admin)
        m.refresh_from_db()
        self.assertTrue(m.cancelado)
        self.assertFalse(m.pago(), 'nunca fica pago e cancelado')
        self.assertEqual(historico(m), h + 2)
        self.assertEqual(servicos.saldo_da_conta(self.banco), D('1000'))

    def test_desfazer_de_lancamento_comum_so_estorna(self):
        m, linha = self.conciliado()
        extrato.desfazer(linha, self.admin)
        m.refresh_from_db()
        self.assertEqual((m.pago(), m.cancelado), (False, False))
        self.assertTrue(linha.pendente())

    def test_conciliar_nao_aceita_lancamento_ja_pago_com_instancia_velha(self):
        m = self.lancar('despesa', '250', dias=2)
        velha = Movimento.objects.get(pk=m.pk)
        servicos.baixar(m, self.admin, data=self.hoje, conta=self.caixa)
        with self.assertRaises(ValidationError):
            extrato.conciliar(self.linha('-250'), velha, self.admin)


# ─── Origens espelhadas (D1) ─────────────────────────────────────────────────

class OrigemTests(Preparo):
    def de_origem(self, origem, **extra):
        m = Movimento(tipo='receita', descricao='Origem', categoria=self.taxa, valor=D('100'), data=self.hoje, **extra)
        return servicos.lancar_de_origem(m, self.admin, f'de {origem}')

    def test_lancamento_de_origem_so_edita_descricao_obs_e_anexo(self):
        m = self.de_origem('nfe')
        Movimento.objects.filter(pk=m.pk).update(origem='nfe', origem_id=1)
        m.refresh_from_db()
        for campo, novo in (('valor', D('1')), ('categoria', self.vendas), ('data', self.hoje - timedelta(days=1)),
                            ('contraparte', 'Outro'), ('documento', 'NF 2')):
            with self.assertRaisesMessage(ValidationError, 'nasceu de', msg=campo):
                servicos.editar(m, self.admin, {campo: novo})
        servicos.editar(m, self.admin, {'descricao': 'Texto novo', 'observacoes': 'ok'})

    def test_lancamento_do_banco_nao_se_estorna_nem_cancela_a_mao(self):
        linha = self.linha('80', 'Q')
        m = extrato.criar_lancamento(linha, self.admin, self.taxa)
        for acao in (lambda: servicos.estornar(m, self.admin, 'x'), lambda: servicos.cancelar(m, self.admin, 'x')):
            with self.assertRaises(ValidationError):
                acao()
        self.assertTrue(Movimento.objects.get(pk=m.pk).pago())

    def test_nfe_nao_se_cancela_a_mao_enquanto_a_nota_vale(self):
        m = self.de_origem('nfe')
        Movimento.objects.filter(pk=m.pk).update(origem='nfe', origem_id=7)
        m.refresh_from_db()
        ativa = mock.Mock(status='autorizada')
        with mock.patch.object(servicos, '_nota_do_movimento', return_value=ativa):
            with self.assertRaisesMessage(ValidationError, 'cancele a NF-e'):
                servicos.cancelar(m, self.admin, 'x')
            servicos.cancelar(m, self.admin, 'cancelamento da NF-e', por_origem='nfe')  # o módulo fiscal pode
        self.assertTrue(Movimento.objects.get(pk=m.pk).cancelado)

    def test_nfe_com_nota_cancelada_pode_ser_cancelada_a_mao_depois_do_estorno(self):
        m = self.de_origem('nfe', data_pagamento=self.hoje, conta=self.banco)
        Movimento.objects.filter(pk=m.pk).update(origem='nfe', origem_id=8)
        m.refresh_from_db()
        cancelada = mock.Mock(status='cancelada')
        with mock.patch.object(servicos, '_nota_do_movimento', return_value=cancelada):
            servicos.estornar(m, self.admin, 'recebimento lançado errado')  # estorno de baixa é permitido
            servicos.cancelar(m, self.admin, 'nota já cancelada na SEFAZ')
        self.assertTrue(Movimento.objects.get(pk=m.pk).cancelado)

    def test_repasse_e_capital_continuam_corrigiveis_ate_haver_fluxo_na_origem(self):
        """Bloqueador documentado (docs/FINANCEIRO_INTEGRIDADE.md): sem reversão no módulo de origem, não se trava."""
        for origem in ('extrato', 'capital'):
            m = self.de_origem(origem, data_pagamento=self.hoje, conta=self.banco)
            Movimento.objects.filter(pk=m.pk).update(origem=origem, origem_id=900 + len(origem))
            m.refresh_from_db()
            servicos.estornar(m, self.admin, 'baixa errada')
            servicos.cancelar(m, self.admin, 'lançamento errado')
            self.assertTrue(Movimento.objects.get(pk=m.pk).cancelado)

    def test_capital_e_repasses_criam_pelo_servico_publico(self):
        c = Cooperado.objects.create(nome='Ana')
        LancamentoDoCooperado.objects.create(cooperado=c, data=self.hoje, tipo='repasse', valor=D('400'),
                                             descricao='PIX', criado_por=self.admin)
        self.assertEqual(servicos.trazer_repasses(self.banco, self.admin), 1)
        m = Movimento.objects.get(origem='extrato')
        self.assertEqual(m.history.first().history_user, self.admin)


# ─── Exercício aprovado (D2) ─────────────────────────────────────────────────

class ExercicioTests(Preparo):
    def setUp(self):
        super().setUp()
        self.ano = self.hoje.year - 1
        self.antigo = Movimento(tipo='despesa', descricao='Antigo', categoria=self.energia, valor=D('100'),
                                data=date(self.ano, 6, 10))
        self.antigo = servicos.lancar(self.antigo, self.admin)[0]  # lançado enquanto o exercício estava aberto

    def test_exercicio_em_rascunho_nao_protege(self):
        Apuracao.objects.create(ano=self.ano)
        servicos.editar(self.antigo, self.admin, {'valor': D('110')})

    def test_aprovado_protege_lancar_editar_e_cancelar(self):
        self.fechar(self.ano)
        novo = Movimento(tipo='despesa', descricao='Tarde', categoria=self.energia, valor=D('5'), data=date(self.ano, 12, 31))
        with self.assertRaisesMessage(ValidationError, 'já foi aprovado'):
            servicos.lancar(novo, self.admin)
        with self.assertRaisesMessage(ValidationError, 'já foi aprovado'):
            servicos.editar(self.antigo, self.admin, {'valor': D('110')})
        with self.assertRaisesMessage(ValidationError, 'já foi aprovado'):
            servicos.cancelar(self.antigo, self.admin, 'x')
        self.antigo.refresh_from_db()
        self.assertEqual((self.antigo.valor, self.antigo.cancelado), (D('100'), False))

    def test_nao_da_para_empurrar_lancamento_para_exercicio_aprovado(self):
        self.fechar(self.ano)
        atual = self.lancar('despesa', '10', dias=1)
        with self.assertRaisesMessage(ValidationError, 'já foi aprovado'):
            servicos.editar(atual, self.admin, {'data': date(self.ano, 3, 1)})

    def test_aprovado_permite_baixar_estornar_e_descrever(self):
        self.fechar(self.ano)
        servicos.baixar(self.antigo, self.admin, data=self.hoje, conta=self.banco)
        servicos.editar(self.antigo, self.admin, {'descricao': 'Antigo, comprovante anexado'})
        servicos.estornar(self.antigo, self.admin, 'conferência')

    def test_transferencia_e_categoria_patrimonial_nao_entram_na_apuracao(self):
        self.fechar(self.ano)
        capital = Categoria.objects.get(chave='capital_social')
        m = Movimento(tipo='receita', descricao='Capital', categoria=capital, valor=D('10'), data=date(self.ano, 5, 1))
        servicos.lancar(m, self.admin)
        t = Movimento(tipo='transferencia', descricao='Saque', valor=D('10'), data=date(self.ano, 5, 2),
                      conta=self.banco, conta_destino=self.caixa)
        servicos.lancar(t, self.admin)

    def test_trazer_repasses_pula_o_que_cai_em_exercicio_aprovado(self):
        self.fechar(self.ano)
        c = Cooperado.objects.create(nome='Ana')
        LancamentoDoCooperado.objects.create(cooperado=c, data=date(self.ano, 3, 1), tipo='repasse', valor=D('10'),
                                             descricao='antigo', criado_por=self.admin)
        LancamentoDoCooperado.objects.create(cooperado=c, data=self.hoje, tipo='repasse', valor=D('20'),
                                             descricao='novo', criado_por=self.admin)
        self.assertEqual(servicos.trazer_repasses(self.banco, self.admin), 1)
        self.assertEqual(servicos.repasses_em_exercicio_encerrado().count(), 1)
        self.assertFalse(Movimento.objects.filter(valor=D('10'), origem='extrato').exists())


# ─── Gravação direta, Admin e arquitetura ────────────────────────────────────

class ProtecaoTests(Preparo):
    def test_save_direto_nao_muda_o_que_esta_pago(self):
        m = self.lancar('despesa', '100', pago=True)
        m = Movimento.objects.get(pk=m.pk)
        m.valor = D('1')
        with self.assertRaisesMessage(ValidationError, 'serviço do financeiro'):
            m.save()
        self.assertEqual(Movimento.objects.get(pk=m.pk).valor, D('100'))

    def test_save_direto_nao_muda_estado_nem_origem(self):
        m = Movimento.objects.get(pk=self.lancar('despesa', '100').pk)
        for campo, novo in (('data_pagamento', self.hoje), ('cancelado', True), ('origem', 'nfe')):
            m = Movimento.objects.get(pk=m.pk)
            setattr(m, campo, novo)
            with self.assertRaisesMessage(ValidationError, 'serviço do financeiro', msg=campo):
                m.save()

    def test_save_direto_ainda_serve_para_descricao(self):
        m = Movimento.objects.get(pk=self.lancar('despesa', '100', pago=True).pk)
        m.descricao = 'texto'
        m.save()
        self.assertEqual(Movimento.objects.get(pk=m.pk).descricao, 'texto')

    def test_delete_recusa(self):
        m = self.lancar('despesa', '100')
        with self.assertRaisesMessage(ValidationError, 'não podem ser apagados'):
            m.delete()
        self.assertTrue(Movimento.objects.filter(pk=m.pk).exists())

    def test_admin_somente_leitura_e_sem_apagar(self):
        m = self.lancar('despesa', '100')
        modelo_admin = admin.site._registry[Movimento]
        pedido = RequestFactory().get('/')
        pedido.user = self.admin
        lidos = set(modelo_admin.get_readonly_fields(pedido, m))
        for campo in ('tipo', 'valor', 'conta', 'conta_destino', 'categoria', 'data', 'data_pagamento', 'cancelado',
                      'origem', 'origem_id', 'autorizacao'):
            self.assertIn(campo, lidos, campo)
        self.assertFalse(modelo_admin.has_delete_permission(pedido, m))
        self.assertFalse(modelo_admin.has_add_permission(pedido))

    def test_arquitetura_so_o_servico_grava_movimento(self):
        raiz = Path(__file__).resolve().parent.parent
        proibidos = [re.compile(r'Movimento\.objects[^\n]*\.(update|delete|bulk_update)\('),
                     re.compile(r'\b(financeiro|servicos)\._(gravar|validar)\(')]
        achados = []
        for arquivo in raiz.rglob('*.py'):
            relativo = arquivo.relative_to(raiz).as_posix()
            if (arquivo.parts[-2] == 'migrations' or '.venv' in arquivo.parts or 'test' in arquivo.name
                    or relativo == 'financeiro/servicos.py'):
                continue
            texto = arquivo.read_text(encoding='utf-8')
            achados += [f'{relativo}: {p.pattern}' for p in proibidos if p.search(texto)]
        self.assertEqual(achados, [])


# ─── Telas ───────────────────────────────────────────────────────────────────

class TelasTests(Preparo):
    def test_edicao_de_lancamento_pago_mostra_campos_travados(self):
        m = self.lancar('despesa', '100', pago=True)
        self.client.force_login(self.direcao)
        resposta = self.client.get(reverse('lancamento_editar', args=[m.pk]))
        self.assertEqual(resposta.status_code, 200)
        form = resposta.context['form']
        for campo in ('valor', 'tipo', 'conta', 'categoria', 'data'):
            self.assertTrue(form.fields[campo].disabled, campo)
        self.assertNotIn('data_pagamento', form.fields)
        self.assertNotIn('parcelas', form.fields)
        self.assertFalse(form.fields['descricao'].disabled)

    def test_post_nao_muda_campo_travado(self):
        m = self.lancar('despesa', '100', pago=True)
        self.client.force_login(self.direcao)
        resposta = self.client.get(reverse('lancamento_editar', args=[m.pk]))
        dados = {'tipo': 'receita', 'descricao': 'Novo texto', 'categoria': self.taxa.pk, 'valor': '1,00',
                 'data': self.hoje.isoformat(), 'conta': self.caixa.pk,
                 'versao': resposta.context['form']['versao'].value()}
        self.client.post(reverse('lancamento_editar', args=[m.pk]), dados)
        m.refresh_from_db()
        self.assertEqual((m.descricao, m.valor, m.tipo, m.conta), ('Novo texto', D('100'), 'despesa', self.banco))
        self.assertTrue(m.pago())

    def test_post_com_tela_velha_e_recusado(self):
        m = self.lancar('despesa', '100', dias=2)
        self.client.force_login(self.direcao)
        versao = self.client.get(reverse('lancamento_editar', args=[m.pk])).context['form']['versao'].value()
        servicos.baixar(m, self.admin, data=self.hoje, conta=self.banco)
        dados = {'tipo': 'despesa', 'descricao': 'Tela velha', 'categoria': self.energia.pk, 'valor': '100',
                 'data': (self.hoje + timedelta(days=2)).isoformat(), 'versao': versao}
        resposta = self.client.post(reverse('lancamento_editar', args=[m.pk]), dados, follow=True)
        m.refresh_from_db()
        self.assertTrue(m.pago())
        self.assertNotEqual(m.descricao, 'Tela velha')
        self.assertContains(resposta, 'outra pessoa')

    def test_cancelar_pago_pela_tela_mostra_o_motivo_da_recusa(self):
        m = self.lancar('despesa', '100', pago=True)
        self.client.force_login(self.direcao)
        resposta = self.client.post(reverse('lancamento_acao', args=[m.pk, 'cancelar']), {'motivo': 'x'}, follow=True)
        self.assertContains(resposta, 'Desfaça a baixa')
        self.assertFalse(Movimento.objects.get(pk=m.pk).cancelado)


# ─── Relatório de auditoria (somente leitura) ────────────────────────────────

class AuditoriaTests(Preparo):
    def rodar(self, *args):
        saida = io.StringIO()
        call_command('auditar_financeiro', *args, stdout=saida)
        return saida.getvalue()

    def test_sem_problemas(self):
        self.lancar('despesa', '10', pago=True)
        self.assertIn('Nenhuma violação', self.rodar())

    def test_aponta_violacoes_sem_mexer_em_nada(self):
        pago_e_cancelado = self.lancar('despesa', '10', pago=True)
        Movimento.objects.filter(pk=pago_e_cancelado.pk).update(cancelado=True)
        conciliado, linha = self.conciliado('250')
        Movimento.objects.filter(pk=conciliado.pk).update(valor=D('251'))
        sem_conta = self.lancar('despesa', '7', pago=True)
        Movimento.objects.filter(pk=sem_conta.pk).update(conta=None)
        zerada = self.lancar('despesa', '9')
        Movimento.objects.filter(pk=zerada.pk).update(valor=D('0'))
        alterado = self.lancar('despesa', '40', pago=True)
        alterado = Movimento.objects.get(pk=alterado.pk)
        alterado.valor = D('41')
        alterado._servico_autorizado = True
        alterado.save()
        self.fechar(self.hoje.year - 2)
        antes = (Movimento.objects.count(), sum(historico(m) for m in Movimento.objects.all()),
                 list(Movimento.objects.order_by('pk').values_list('valor', 'cancelado', 'conta_id', 'data_pagamento')))
        texto = self.rodar()
        for codigo in ('A01', 'A02', 'A03', 'A04', 'A09'):
            self.assertIn(codigo, texto, codigo)
        depois = (Movimento.objects.count(), sum(historico(m) for m in Movimento.objects.all()),
                  list(Movimento.objects.order_by('pk').values_list('valor', 'cancelado', 'conta_id', 'data_pagamento')))
        self.assertEqual(antes, depois, 'o relatório não grava nada')

    def test_aponta_divergencia_de_origem(self):
        c = Cooperado.objects.create(nome='Ana')
        LancamentoDoCooperado.objects.create(cooperado=c, data=self.hoje, tipo='repasse', valor=D('400'),
                                             descricao='PIX', criado_por=self.admin)
        servicos.trazer_repasses(self.banco, self.admin)
        m = Movimento.objects.get(origem='extrato')
        servicos.estornar(m, self.admin, 'baixa errada')
        self.assertIn('A07', self.rodar())

    def test_json(self):
        pago_e_cancelado = self.lancar('despesa', '10', pago=True)
        Movimento.objects.filter(pk=pago_e_cancelado.pk).update(cancelado=True)
        import json
        dados = json.loads(self.rodar('--json'))
        self.assertEqual(dados['violacoes'][0]['codigo'], 'A01')
