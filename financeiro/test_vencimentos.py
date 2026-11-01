"""
Regressão de emissão, vencimento, parcelas livres e duplicidade (branch feat/financeiro-vencimentos-parcelas).

`data` continua sendo a COMPETÊNCIA (resultado, orçamento, sobras, exercício aprovado); `vencimento` (ou `data`, se vazio)
é o que vence: listas, atrasos, projeção e sugestões do banco.
"""

from datetime import date, timedelta
from decimal import Decimal as D
from unittest import mock

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import RequestFactory
from django.urls import reverse

from pedidos.perfis import PERMISSOES, pode

from . import analise, extrato, servicos, sobras
from .models import Apuracao, Categoria, Conta, LinhaExtrato, Movimento
from .test_integridade import Preparo


def mov(testcase, tipo='despesa', valor='100', **extra):
    categoria = extra.pop('categoria', testcase.energia if tipo == 'despesa' else testcase.taxa)
    return Movimento(tipo=tipo, descricao=extra.pop('descricao', 'Lançamento'), categoria=categoria, valor=D(valor),
                     data=extra.pop('data', testcase.hoje), **extra)


class Contexto(Preparo):
    def setUp(self):
        super().setUp()
        self.tesoureiro = self._equipe('tes', 'tesoureiro')
        self.presidente = self._equipe('pres', 'presidente')


# ─── Modelo e legado ─────────────────────────────────────────────────────────

class ModeloTests(Contexto):
    def test_vence_em_cai_na_competencia_quando_nao_ha_vencimento(self):
        legado = servicos.lancar(mov(self, data=date(2026, 3, 10)), self.admin)[0]
        novo = servicos.lancar(mov(self, data=date(2026, 3, 10), vencimento=date(2026, 4, 9)), self.admin)[0]
        self.assertEqual((legado.vence_em(), novo.vence_em()), (date(2026, 3, 10), date(2026, 4, 9)))
        self.assertEqual(novo.data, date(2026, 3, 10), 'a competência não muda')

    def test_situacao_vencido_usa_o_vencimento(self):
        m = servicos.lancar(mov(self, data=date(2026, 1, 1), vencimento=date(2026, 2, 1)), self.admin)[0]
        self.assertEqual(m.situacao(hoje=date(2026, 1, 20)), 'aberto', 'competência passada, mas ainda não venceu')
        self.assertEqual(m.situacao(hoje=date(2026, 2, 2)), 'vencido')

    def test_legado_continua_vencendo_pela_data(self):
        m = servicos.lancar(mov(self, data=date(2026, 1, 1)), self.admin)[0]
        self.assertEqual(m.situacao(hoje=date(2026, 1, 2)), 'vencido')

    def test_save_direto_nao_muda_emissao_nem_vencimento_de_lancamento_pago(self):
        m = servicos.lancar(mov(self, data_pagamento=self.hoje, conta=self.banco, emissao=self.hoje,
                                vencimento=self.hoje), self.admin)[0]
        m = Movimento.objects.get(pk=m.pk)
        for campo in ('emissao', 'vencimento'):
            setattr(m, campo, self.hoje - timedelta(days=3))
            with self.assertRaisesMessage(ValidationError, 'serviço do financeiro'):
                m.save()
            m = Movimento.objects.get(pk=m.pk)

    def test_justificativa_de_duplicidade_nao_muda_depois_de_gravada(self):
        m = servicos.lancar(mov(self), self.admin)[0]
        m = Movimento.objects.get(pk=m.pk)
        m.justificativa_duplicidade = 'inventada depois'
        with self.assertRaisesMessage(ValidationError, 'serviço do financeiro'):
            m.save()
        with self.assertRaisesMessage(ValidationError, 'não pode ser alterado'):
            servicos.editar(m, self.admin, {'justificativa_duplicidade': 'x' * 30})


# ─── Datas: validação e edição ───────────────────────────────────────────────

class DatasTests(Contexto):
    def test_vencimento_antes_da_emissao_e_recusado(self):
        with self.assertRaisesMessage(ValidationError, 'anterior à emissão'):
            servicos.lancar(mov(self, emissao=date(2026, 5, 10), vencimento=date(2026, 5, 9)), self.admin)
        servicos.lancar(mov(self, emissao=date(2026, 5, 10), vencimento=date(2026, 5, 10)), self.admin)
        servicos.lancar(mov(self, emissao=date(2026, 5, 10)), self.admin)   # só uma das duas: aceita
        servicos.lancar(mov(self, vencimento=date(2026, 5, 9)), self.admin)

    def test_edicao_revalida_vencimento_contra_emissao(self):
        m = servicos.lancar(mov(self, emissao=date(2026, 5, 10), vencimento=date(2026, 6, 10)), self.admin)[0]
        with self.assertRaisesMessage(ValidationError, 'anterior à emissão'):
            servicos.editar(m, self.admin, {'vencimento': date(2026, 5, 1)})
        with self.assertRaisesMessage(ValidationError, 'anterior à emissão'):
            servicos.editar(m, self.admin, {'emissao': date(2026, 7, 1)})
        servicos.editar(m, self.admin, {'vencimento': date(2026, 7, 20)})
        m.refresh_from_db()
        self.assertEqual(m.vence_em(), date(2026, 7, 20))

    def test_editar_vencimento_nao_mexe_na_competencia(self):
        m = servicos.lancar(mov(self, data=date(2026, 12, 20)), self.admin)[0]
        servicos.editar(m, self.admin, {'vencimento': date(2027, 1, 19)})
        m.refresh_from_db()
        self.assertEqual((m.data, m.vence_em()), (date(2026, 12, 20), date(2027, 1, 19)))

    def test_pago_ou_conciliado_trava_emissao_e_vencimento(self):
        pago = servicos.lancar(mov(self, emissao=self.hoje, vencimento=self.hoje, data_pagamento=self.hoje,
                                   conta=self.banco), self.admin)[0]
        for campo in ('emissao', 'vencimento'):
            with self.assertRaisesMessage(ValidationError, 'depois da baixa', msg=campo):
                servicos.editar(pago, self.admin, {campo: self.hoje + timedelta(days=1)})
        m, _ = self.conciliado('77')
        with self.assertRaisesMessage(ValidationError, 'depois da baixa'):
            servicos.editar(m, self.admin, {'vencimento': self.hoje + timedelta(days=9)})
        self.assertIn('vencimento', servicos.campos_travados(pago))
        self.assertIn('emissao', servicos.campos_travados(pago))

    def test_exercicio_aprovado_tem_precedencia_ate_para_datas(self):
        antigo = servicos.lancar(mov(self, data=date(self.hoje.year - 1, 6, 10)), self.admin)[0]
        self.fechar(self.hoje.year - 1)
        for campo, valor in (('vencimento', date(self.hoje.year, 2, 1)), ('emissao', date(self.hoje.year - 1, 6, 1))):
            with self.assertRaisesMessage(ValidationError, 'já foi aprovado', msg=campo):
                servicos.editar(antigo, self.admin, {campo: valor})
        novo = Movimento(tipo='despesa', descricao='x', categoria=self.energia, valor=D('5'),
                         data=date(self.hoje.year - 1, 7, 1), vencimento=date(self.hoje.year, 1, 5))
        with self.assertRaisesMessage(ValidationError, 'já foi aprovado'):
            servicos.lancar(novo, self.admin)

    def test_nao_ha_excecao_a_regra_de_vencimento(self):
        """Nenhum caso excepcional foi identificado (docs/FINANCEIRO_VENCIMENTOS.md): a regra vale sempre."""
        for tipo in ('despesa', 'receita'):
            with self.assertRaises(ValidationError):
                servicos.lancar(mov(self, tipo=tipo, emissao=date(2026, 5, 10), vencimento=date(2026, 5, 9)), self.admin)


# ─── Competência × vencimento nos consumidores ───────────────────────────────

class ConsumidoresTests(Contexto):
    def virada(self, tipo='receita'):
        """Emitido em 20/12, vence em 19/01: competência em dezembro, atraso só depois de 19/01."""
        return servicos.lancar(mov(self, tipo=tipo, valor='500', data=date(2026, 12, 20), emissao=date(2026, 12, 20),
                                   vencimento=date(2027, 1, 19)), self.admin)[0]

    def test_resultado_orcamento_e_sobras_seguem_a_competencia(self):
        self.virada()
        dez = servicos.resultado(date(2026, 12, 1), date(2026, 12, 31))
        jan = servicos.resultado(date(2027, 1, 1), date(2027, 1, 31))
        self.assertEqual((dez['total_receitas'], jan['total_receitas']), (D('500'), D('0')))
        servicos.salvar_orcamento(2026, {(self.taxa.pk, 12): D('400')})
        linha = [l for l in servicos.orcamento(2026) if l['categoria'] == self.taxa][0]
        self.assertEqual(linha['meses'][11]['realizado'], D('500'))
        linhas, _ = sobras.resultado_por_operacao(2026)
        self.assertEqual(sum(l['receitas'] for l in linhas), D('500'))
        linhas27, _ = sobras.resultado_por_operacao(2027)
        self.assertEqual(sum(l['receitas'] for l in linhas27), D('0'))

    def test_atraso_e_a_receber_seguem_o_vencimento(self):
        m = self.virada()
        antes = servicos.totais_em_aberto(date(2026, 12, 28))['receber']
        self.assertEqual((antes['n_vencidos'], antes['total']), (0, D('500')), 'competência passada, não vencida')
        depois = servicos.totais_em_aberto(date(2027, 1, 20))['receber']
        self.assertEqual((depois['n_vencidos'], depois['vencido']), (1, D('500')))
        semana = servicos.totais_em_aberto(date(2027, 1, 15))['receber']
        self.assertEqual((semana['n_semana'], semana['semana']), (1, D('500')), 'vence dentro de 7 dias')
        self.assertEqual(list(servicos.em_aberto('receita', date(2026, 12, 21), 7)), [], 'ainda longe do vencimento')
        self.assertEqual(list(servicos.em_aberto('receita', date(2027, 1, 14), 7)), [m])

    def test_em_aberto_ordena_pelo_vencimento(self):
        tarde = servicos.lancar(mov(self, data=date(2026, 1, 1), vencimento=date(2026, 3, 1), descricao='tarde'), self.admin)[0]
        cedo = servicos.lancar(mov(self, data=date(2026, 2, 1), vencimento=date(2026, 2, 5), descricao='cedo'), self.admin)[0]
        legado = servicos.lancar(mov(self, data=date(2026, 2, 20), descricao='legado'), self.admin)[0]
        self.assertEqual(list(servicos.em_aberto('despesa', date(2026, 1, 1))), [cedo, legado, tarde])

    def test_lista_filtra_vencidos_pelo_vencimento(self):
        a_vencer = servicos.lancar(mov(self, data=self.hoje - timedelta(days=40), vencimento=self.hoje + timedelta(days=10),
                                       descricao='AVencer'), self.admin)[0]
        vencido = servicos.lancar(mov(self, data=self.hoje + timedelta(days=5), vencimento=self.hoje - timedelta(days=2),
                                      descricao='JaVenceu'), self.admin)[0]
        self.client.force_login(self.direcao)
        pagina = self.client.get(reverse('lancamentos') + '?situacao=vencidos')
        self.assertContains(pagina, 'JaVenceu')
        self.assertNotContains(pagina, 'AVencer')

    def test_lista_mostra_vencimento_e_competencia(self):
        servicos.lancar(mov(self, data=date(2026, 12, 20), vencimento=date(2027, 1, 19), descricao='Virada'), self.admin)
        self.client.force_login(self.direcao)
        pagina = self.client.get(reverse('lancamentos') + '?situacao=todos')
        self.assertContains(pagina, 'vence 19/01/2027')
        self.assertContains(pagina, 'competência 20/12/2026')

    def test_sugestao_do_banco_usa_o_vencimento(self):
        m = servicos.lancar(mov(self, valor='250', data=self.hoje - timedelta(days=200),
                                vencimento=self.hoje + timedelta(days=1)), self.admin)[0]
        linha = self.linha('-250')
        self.assertEqual(extrato.sugestoes(linha), [m], 'a competência é antiga, mas o vencimento está na janela')
        legado = servicos.lancar(mov(self, valor='251', data=self.hoje - timedelta(days=3)), self.admin)[0]
        self.assertEqual(extrato.sugestoes(self.linha('-251', 'L2')), [legado])

    def test_projecao_usa_o_vencimento(self):
        primeiro = date(self.hoje.year, self.hoje.month, 1)
        proximo = servicos._mais_meses(primeiro, 1)
        servicos.lancar(mov(self, valor='900', data=primeiro, vencimento=proximo + timedelta(days=4)), self.admin)
        base = analise.projetar(3, hoje=self.hoje)
        atual, seguinte = base['linhas'][:2]
        self.assertEqual((atual['saidas'], seguinte['saidas']), (D('0'), D('900')))

    def test_exportacao_para_o_contador_continua_na_competencia(self):
        servicos.lancar(mov(self, data=date(2026, 12, 20), vencimento=date(2027, 1, 19), descricao='Virada'), self.admin)
        dez = list(analise.linhas_para_o_contador(date(2026, 12, 1), date(2026, 12, 31)))
        jan = list(analise.linhas_para_o_contador(date(2027, 1, 1), date(2027, 1, 31)))
        self.assertEqual((len(dez), len(jan)), (1, 0))

    def test_pagamento_parcial_nao_existe_ainda(self):
        """Fora do escopo (sem modelo de baixas): a baixa sempre quita o valor inteiro."""
        m = servicos.lancar(mov(self, valor='300'), self.admin)[0]
        servicos.baixar(m, self.admin, data=self.hoje, conta=self.banco)
        self.assertEqual(servicos.saldo_da_conta(self.banco), D('700'))
        import inspect
        self.assertNotIn('valor', inspect.signature(servicos.baixar).parameters)


# ─── Parcelas livres ─────────────────────────────────────────────────────────

class ParcelasLivresTests(Contexto):
    def livres(self, total, vencimentos, **extra):
        return servicos.lancar(mov(self, valor=total, descricao='Compra', **extra), self.admin, vencimentos=vencimentos)

    def test_soma_exata_e_ordem_previsivel(self):
        entrada = [(date(2026, 3, 10), D('30.01')), (date(2026, 1, 10), D('50.00')), (date(2026, 2, 10), D('19.99'))]
        parcelas = self.livres('100.00', entrada)
        self.assertEqual([p.vencimento for p in parcelas], [date(2026, 1, 10), date(2026, 2, 10), date(2026, 3, 10)])
        self.assertEqual([p.valor for p in parcelas], [D('50.00'), D('19.99'), D('30.01')])
        self.assertEqual(sum(p.valor for p in parcelas), D('100.00'))
        self.assertEqual([p.descricao for p in parcelas], ['Compra (1/3)', 'Compra (2/3)', 'Compra (3/3)'])
        self.assertEqual(len({p.grupo_parcelas for p in parcelas}), 1)
        self.assertTrue(all(p.grupo_parcelas for p in parcelas))

    def test_mesma_data_mantem_a_ordem_de_entrada(self):
        parcelas = self.livres('10.00', [(date(2026, 1, 5), D('4.00')), (date(2026, 1, 5), D('6.00'))])
        self.assertEqual([p.valor for p in parcelas], [D('4.00'), D('6.00')])

    def test_soma_diferente_do_total_e_recusada(self):
        antes = Movimento.objects.count()
        with self.assertRaisesMessage(ValidationError, 'soma das parcelas'):
            self.livres('100.00', [(date(2026, 1, 5), D('60.00')), (date(2026, 2, 5), D('39.99'))])
        self.assertEqual(Movimento.objects.count(), antes)

    def test_parcela_abaixo_de_um_centavo_ou_com_tres_casas(self):
        with self.assertRaisesMessage(ValidationError, 'pelo menos R$ 0,01'):
            self.livres('10.00', [(date(2026, 1, 5), D('10.00')), (date(2026, 2, 5), D('0.00'))])
        with self.assertRaisesMessage(ValidationError, 'pelo menos R$ 0,01'):
            self.livres('10.00', [(date(2026, 1, 5), D('11.00')), (date(2026, 2, 5), D('-1.00'))])
        with self.assertRaisesMessage(ValidationError, 'duas casas'):
            self.livres('10.00', [(date(2026, 1, 5), D('5.005')), (date(2026, 2, 5), D('4.995'))])

    def test_vencimento_antes_da_emissao_recusa_tudo(self):
        antes = Movimento.objects.count()
        with self.assertRaisesMessage(ValidationError, 'anterior à emissão'):
            self.livres('10.00', [(date(2026, 1, 5), D('5.00')), (date(2026, 1, 1), D('5.00'))], emissao=date(2026, 1, 3))
        self.assertEqual(Movimento.objects.count(), antes)

    def test_tudo_ou_nada(self):
        real = servicos._gravar
        n = []

        def falha(*a, **k):
            n.append(1)
            if len(n) == 2:
                raise ValidationError('falhou')
            return real(*a, **k)

        antes = Movimento.objects.count()
        with mock.patch.object(servicos, '_gravar', side_effect=falha):
            with self.assertRaises(ValidationError):
                self.livres('10.00', [(date(2026, 1, 5), D('5.00')), (date(2026, 2, 5), D('5.00'))])
        self.assertEqual(Movimento.objects.count(), antes)

    def test_limites_e_conflito_com_parcelas_iguais(self):
        with self.assertRaises(ValidationError):
            self.livres('10.00', [])
        with self.assertRaisesMessage(ValidationError, '1 a 120'):
            self.livres('121.00', [(date(2026, 1, 1) + timedelta(days=i), D('1.00')) for i in range(121)] + [])
        with self.assertRaisesMessage(ValidationError, 'ou parcelas iguais'):
            servicos.lancar(mov(self, valor='10.00'), self.admin, parcelas=3,
                            vencimentos=[(date(2026, 1, 5), D('5.00')), (date(2026, 2, 5), D('5.00'))])

    def test_competencia_acompanha_o_vencimento_da_parcela(self):
        """Mesma convenção das parcelas iguais (E4): cada parcela cai no mês da própria data."""
        p1, p2 = self.livres('10.00', [(date(2026, 1, 5), D('5.00')), (date(2026, 2, 5), D('5.00'))])
        self.assertEqual((p1.data, p2.data), (date(2026, 1, 5), date(2026, 2, 5)))

    def test_primeira_parcela_pode_vir_paga_so_ela(self):
        parcelas = self.livres('10.00', [(self.hoje, D('4.00')), (self.hoje + timedelta(days=30), D('6.00'))],
                               data_pagamento=self.hoje, conta=self.banco)
        self.assertEqual([p.pago() for p in parcelas], [True, False])

    def test_uma_so_parcela_vira_lancamento_unico(self):
        [p] = self.livres('10.00', [(date(2026, 4, 1), D('10.00'))])
        self.assertEqual((p.vencimento, p.valor, p.descricao), (date(2026, 4, 1), D('10.00'), 'Compra (1/1)'))

    def test_parcelas_iguais_agora_gravam_o_vencimento(self):
        parcelas = servicos.lancar(mov(self, valor='90', data=date(2026, 1, 31), vencimento=date(2026, 2, 28),
                                       emissao=date(2026, 1, 31)), self.admin, parcelas=3)
        self.assertEqual([p.vencimento for p in parcelas], [date(2026, 2, 28), date(2026, 3, 28), date(2026, 4, 28)])
        self.assertEqual([p.data for p in parcelas], [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31)],
                         'a competência das parcelas comuns segue como antes')
        self.assertEqual({p.emissao for p in parcelas}, {date(2026, 1, 31)})

    def test_grupo_com_parcela_paga_nao_aceita_mexer_no_valor(self):
        a, b, c = self.livres('90.00', [(self.hoje + timedelta(days=30 * i), D('30.00')) for i in range(3)])
        servicos.baixar(a, self.admin, data=self.hoje, conta=self.banco)
        with self.assertRaisesMessage(ValidationError, 'grupo de parcelas'):
            servicos.editar(b, self.admin, {'valor': D('31.00')})
        servicos.editar(b, self.admin, {'vencimento': b.vencimento + timedelta(days=5)})   # renegociar a data é operacional
        b.refresh_from_db()
        self.assertEqual(b.valor, D('30.00'))

    def test_grupo_cancelado_ou_de_exercicio_fechado_nao_aceita_mexer_no_valor(self):
        a, b = self.livres('20.00', [(date(2026, 1, 5), D('10.00')), (date(2026, 2, 5), D('10.00'))])
        servicos.cancelar(a, self.admin, 'parcela cancelada')
        with self.assertRaisesMessage(ValidationError, 'grupo de parcelas'):
            servicos.editar(b, self.admin, {'valor': D('11.00')})
        x, y = self.livres('20.00', [(date(2025, 12, 5), D('10.00')), (date(2026, 2, 5), D('10.00'))])
        self.fechar(2025)
        with self.assertRaisesMessage(ValidationError, 'grupo de parcelas'):
            servicos.editar(y, self.admin, {'valor': D('11.00')})

    def test_grupo_todo_em_aberto_aceita_corrigir_valor(self):
        a, b = self.livres('20.00', [(date(2026, 1, 5), D('10.00')), (date(2026, 2, 5), D('10.00'))])
        servicos.editar(b, self.admin, {'valor': D('11.00')})
        b.refresh_from_db()
        self.assertEqual(b.valor, D('11.00'))

    def test_parcelas_do_mesmo_grupo_nao_duplicam_contabilizacao(self):
        self.livres('100.00', [(date(2026, 1, 5), D('40.00')), (date(2026, 2, 5), D('60.00'))])
        r = servicos.resultado(date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual(r['total_despesas'], D('100.00'))


# ─── Duplicidade ─────────────────────────────────────────────────────────────

class DuplicidadeTests(Contexto):
    def base(self, **extra):
        dados = dict(valor='250', documento='NF 123', contraparte='RGE Sul', vencimento=self.hoje + timedelta(days=10),
                     emissao=self.hoje)
        dados.update(extra)
        return mov(self, **dados)

    def test_segundo_lancamento_igual_e_bloqueado_com_candidato_e_motivo(self):
        primeiro = servicos.lancar(self.base(), self.direcao)[0]
        antes = Movimento.objects.count()
        with self.assertRaises(servicos.DuplicidadeProvavel) as ctx:
            servicos.lancar(self.base(), self.tesoureiro)
        self.assertEqual(Movimento.objects.count(), antes)
        [candidato] = ctx.exception.candidatos
        self.assertEqual(candidato['movimento'], primeiro)
        texto = ' '.join(candidato['motivos'])
        for esperado in ('documento', 'contraparte', 'valor', 'vencimento'):
            self.assertIn(esperado, texto)
        self.assertIn(f'#{primeiro.pk}', str(ctx.exception))

    def test_igualdade_sozinha_nao_e_prova(self):
        servicos.lancar(self.base(), self.direcao)
        servicos.lancar(self.base(valor='251'), self.tesoureiro)                                   # outro valor
        servicos.lancar(self.base(documento='NF 124'), self.tesoureiro)                            # outro documento
        servicos.lancar(self.base(contraparte='Outro fornecedor'), self.tesoureiro)                # outro fornecedor
        servicos.lancar(self.base(tipo='receita', categoria=self.taxa), self.tesoureiro)           # outro tipo
        servicos.lancar(self.base(documento=''), self.tesoureiro)                                  # sem documento: não verifica
        servicos.lancar(self.base(documento='', contraparte=''), self.tesoureiro)

    def test_vencimento_ou_emissao_diferente_nao_afasta_a_suspeita(self):
        """Revisão pré-deploy: o mesmo documento relançado com outra data (erro de digitação, 2ª via) é duplicata."""
        primeiro = servicos.lancar(self.base(), self.direcao)[0]
        for extra, esperado in (({'vencimento': self.hoje + timedelta(days=40)}, 'vencimento diferente'),
                                ({'emissao': self.hoje - timedelta(days=1)}, 'emissão diferente'),
                                ({'vencimento': None, 'data': self.hoje - timedelta(days=5)}, 'vencimento diferente')):
            antes = Movimento.objects.count()
            with self.assertRaises(servicos.DuplicidadeProvavel, msg=extra) as ctx:
                servicos.lancar(self.base(**extra), self.tesoureiro)
            self.assertEqual(Movimento.objects.count(), antes)
            [c] = ctx.exception.candidatos
            self.assertEqual(c['movimento'], primeiro)
            self.assertIn(esperado, ' '.join(c['motivos']))
            self.assertIn(f'#{primeiro.pk}', ' '.join(c['motivos']))

    def test_parcela_avulsa_do_mesmo_documento_exige_justificativa(self):
        """Parcelas lançadas uma a uma (fora de um grupo) podem ser legítimas, mas quem decide é a direção."""
        servicos.lancar(self.base(), self.tesoureiro)
        with self.assertRaises(servicos.DuplicidadeProvavel):
            servicos.lancar(self.base(vencimento=self.hoje + timedelta(days=40)), self.tesoureiro)
        [segunda] = servicos.lancar(self.base(vencimento=self.hoje + timedelta(days=40)), self.direcao,
                                    justificativa_duplicidade='Segunda parcela do boleto NF 123, conferida no carnê.')
        self.assertIn('carnê', Movimento.objects.get(pk=segunda.pk).justificativa_duplicidade)

    def test_parcelamento_contra_lancamento_avulso_do_mesmo_documento_e_barrado(self):
        servicos.lancar(self.base(valor='30'), self.tesoureiro)
        with self.assertRaises(servicos.DuplicidadeProvavel) as ctx:
            servicos.lancar(self.base(valor='90'), self.tesoureiro, parcelas=3)
        self.assertEqual(len(ctx.exception.candidatos), 1, 'o mesmo candidato aparece uma vez só')

    def test_edicao_que_cria_duplicata_passa_pela_mesma_checagem(self):
        primeiro = servicos.lancar(self.base(), self.direcao)[0]
        outro = servicos.lancar(self.base(documento='NF 999', vencimento=self.hoje + timedelta(days=3)),
                                self.tesoureiro)[0]
        with self.assertRaises(servicos.DuplicidadeProvavel) as ctx:
            servicos.editar(outro, self.tesoureiro, {'documento': 'NF 123'})
        self.assertEqual(ctx.exception.candidatos[0]['movimento'], primeiro)
        self.assertEqual(Movimento.objects.get(pk=outro.pk).documento, 'NF 999', 'nada foi gravado')
        with self.assertRaisesMessage(ValidationError, 'autorização'):
            servicos.editar(outro, self.tesoureiro, {'documento': 'NF 123'},
                            justificativa_duplicidade='Texto longo do tesoureiro, sem a permissão necessária.')
        servicos.editar(outro, self.direcao, {'documento': 'NF 123'},
                        justificativa_duplicidade='Notas distintas, mesmo número em séries diferentes, conferidas.')
        outro.refresh_from_db()
        self.assertEqual(outro.documento, 'NF 123')
        self.assertIn('séries diferentes', outro.justificativa_duplicidade)
        servicos.editar(outro, self.tesoureiro, {'descricao': 'Só a descrição'})   # campo neutro: não checa de novo

    def test_edicao_pela_tela_mostra_os_candidatos(self):
        servicos.lancar(self.base(), self.direcao)
        outro = servicos.lancar(self.base(documento='NF 999'), self.tesoureiro)[0]
        dados = {'tipo': 'despesa', 'descricao': 'Lançamento', 'categoria': self.energia.pk, 'valor': '250',
                 'data': self.hoje.isoformat(), 'documento': 'NF 123', 'contraparte': 'RGE Sul',
                 'emissao': self.hoje.isoformat(), 'vencimento': (self.hoje + timedelta(days=10)).isoformat(),
                 'versao': servicos.versao(outro)}
        self.client.force_login(self.tesoureiro)
        resposta = self.client.post(reverse('lancamento_editar', args=[outro.pk]), dados)
        self.assertContains(resposta, 'Possível lançamento duplicado')
        self.assertNotContains(resposta, 'Lançar mesmo assim')
        self.assertEqual(Movimento.objects.get(pk=outro.pk).documento, 'NF 999')
        self.client.force_login(self.direcao)
        resposta = self.client.post(reverse('lancamento_editar', args=[outro.pk]), dados)
        self.assertContains(resposta, 'justificativa_duplicidade')
        self.client.post(reverse('lancamento_editar', args=[outro.pk]),
                         {**dados, 'justificativa_duplicidade': 'Duas notas distintas conferidas no comprovante.'})
        self.assertEqual(Movimento.objects.get(pk=outro.pk).documento, 'NF 123')

    def test_lancamentos_recorrentes_sem_documento_passam(self):
        for _ in range(3):
            servicos.lancar(mov(self, valor='1500', contraparte='Locador', descricao='Aluguel'), self.tesoureiro)

    def test_parcelas_de_um_mesmo_titulo_nao_se_acusam_entre_si(self):
        parcelas = servicos.lancar(self.base(valor='90'), self.tesoureiro, parcelas=3)
        self.assertEqual(len(parcelas), 3)
        iguais = servicos.lancar(self.base(valor='60', documento='NF 9', contraparte='X'), self.tesoureiro,
                                 vencimentos=[(self.hoje + timedelta(days=i), D('20.00')) for i in (1, 2, 3)])
        self.assertEqual(len(iguais), 3, 'três parcelas de mesmo valor e datas diferentes não são duplicatas')

    def test_reenviar_o_mesmo_parcelamento_e_barrado(self):
        servicos.lancar(self.base(valor='90'), self.tesoureiro, parcelas=3)
        antes = Movimento.objects.count()
        with self.assertRaises(servicos.DuplicidadeProvavel) as ctx:
            servicos.lancar(self.base(valor='90'), self.tesoureiro, parcelas=3)
        self.assertEqual(Movimento.objects.count(), antes)
        self.assertEqual(len(ctx.exception.candidatos), 3, 'um candidato por parcela repetida')

    def test_cancelado_nao_conta_como_duplicata(self):
        primeiro = servicos.lancar(self.base(), self.direcao)[0]
        servicos.cancelar(primeiro, self.direcao, 'lançado errado')
        servicos.lancar(self.base(), self.tesoureiro)

    def test_documento_normalizado_e_numero_do_documento(self):
        servicos.lancar(self.base(documento='NF-e 000123'), self.direcao)
        for variante in ('nfe000123', 'NFE 000123', 'nf-e   000123'):
            with self.assertRaises(servicos.DuplicidadeProvavel, msg=variante):
                servicos.lancar(self.base(documento=variante, contraparte='rge  sul'), self.tesoureiro)
        with self.assertRaises(servicos.DuplicidadeProvavel):   # só o número, mesmo fornecedor, valor e vencimento
            servicos.lancar(self.base(documento='000123'), self.tesoureiro)

    def test_lancamento_de_origem_tambem_e_candidato(self):
        origem = mov(self, tipo='receita', valor='250', documento='NF-e 321', contraparte='Escola Morungava',
                     vencimento=self.hoje + timedelta(days=10), emissao=self.hoje, origem='nfe', origem_id=321)
        origem = servicos.lancar_de_origem(origem, self.admin, 'NF-e autorizada')
        manual = mov(self, tipo='receita', categoria=self.taxa, valor='250', documento='321',
                     contraparte='escola morungava', vencimento=self.hoje + timedelta(days=10), emissao=self.hoje)
        with self.assertRaises(servicos.DuplicidadeProvavel) as ctx:
            servicos.lancar(manual, self.tesoureiro)
        self.assertIn('NF-e', ' '.join(ctx.exception.candidatos[0]['motivos']))

    def test_lancamento_de_origem_nao_passa_pelo_detector_e_continua_idempotente(self):
        def novo():
            return mov(self, valor='250', documento='NF 5', contraparte='Y', origem='extrato', origem_id=55,
                       vencimento=self.hoje)
        servicos.lancar_de_origem(novo(), self.admin, 'repasse')
        from django.db import IntegrityError, transaction
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                servicos.lancar_de_origem(novo(), self.admin, 'repasse')
        self.assertEqual(Movimento.objects.filter(origem='extrato', origem_id=55).count(), 1)
        # origens diferentes com os mesmos dados não se bloqueiam
        outro = mov(self, valor='250', documento='NF 5', contraparte='Y', origem='extrato', origem_id=56, vencimento=self.hoje)
        servicos.lancar_de_origem(outro, self.admin, 'repasse')

    def test_lancamento_do_banco_nao_passa_pelo_detector(self):
        servicos.lancar(self.base(valor='250', documento='', contraparte=''), self.direcao)
        linha = self.linha('-250')
        extrato.criar_lancamento(linha, self.direcao, self.energia)   # origem 'banco': a conciliação é que trata

    def test_excecao_so_com_autorizacao_justificativa_e_fica_registrada(self):
        primeiro = servicos.lancar(self.base(), self.direcao)[0]
        justificativa = 'Duas notas distintas do mesmo fornecedor com valor idêntico, conferidas no recibo.'
        # sem permissão: negado, mesmo com justificativa
        for usuario in (self.tesoureiro, self.administrativo, self.operador):
            with self.assertRaisesMessage(ValidationError, 'autorização', msg=usuario.username):
                servicos.lancar(self.base(), usuario, justificativa_duplicidade=justificativa)
        self.assertEqual(Movimento.objects.filter(documento='NF 123').count(), 1)
        # justificativa vazia ou genérica demais: negado até para quem pode
        for curta in ('', '  ', 'ok', 'duplicado'):
            with self.assertRaises(ValidationError, msg=repr(curta)):
                servicos.lancar(self.base(), self.direcao, justificativa_duplicidade=curta)
        # com permissão e justificativa concreta: passa e registra
        [segundo] = servicos.lancar(self.base(), self.direcao, justificativa_duplicidade=justificativa)
        segundo = Movimento.objects.get(pk=segundo.pk)
        self.assertIn(justificativa, segundo.justificativa_duplicidade)
        self.assertIn(f'#{primeiro.pk}', segundo.justificativa_duplicidade)
        ultimo = segundo.history.first()
        self.assertEqual(ultimo.history_user, self.direcao)
        self.assertEqual(ultimo.justificativa_duplicidade, segundo.justificativa_duplicidade, 'o histórico também guarda')

    def test_justificativa_so_e_gravada_quando_houve_duplicidade(self):
        [m] = servicos.lancar(self.base(documento='NF 888'), self.direcao,
                              justificativa_duplicidade='Texto longo sem nenhuma duplicidade para registrar.')
        self.assertEqual(Movimento.objects.get(pk=m.pk).justificativa_duplicidade, '')

    def test_permissao_financeiro_autorizar(self):
        self.assertIn('financeiro.autorizar', PERMISSOES)
        permitidos = {u.username for u in (self.admin, self.direcao, self.presidente, self.tesoureiro, self.administrativo,
                                           self.operador) if pode(u, 'financeiro.autorizar')}
        self.assertEqual(permitidos, {'admin', 'direcao', 'pres'})
        self.assertTrue(pode(self.tesoureiro, 'financeiro.editar'), 'o tesoureiro lança, mas não autoriza')
        self.assertFalse(PERMISSOES['financeiro.autorizar'] & {'tesoureiro', 'contador', 'conselho_fiscal', 'secretario'})

    def test_view_mostra_candidatos_e_nega_a_excecao_ao_tesoureiro(self):
        servicos.lancar(self.base(), self.direcao)
        dados = {'tipo': 'despesa', 'descricao': 'Lançamento', 'categoria': self.energia.pk, 'valor': '250',
                 'data': self.hoje.isoformat(), 'documento': 'NF 123', 'contraparte': 'RGE Sul',
                 'emissao': self.hoje.isoformat(), 'vencimento': (self.hoje + timedelta(days=10)).isoformat(),
                 'parcelas': '1'}
        self.client.force_login(self.tesoureiro)
        resposta = self.client.post(reverse('lancamento_novo'), dados)
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, 'Possível lançamento duplicado')
        self.assertContains(resposta, 'mesmo documento')
        self.assertNotContains(resposta, 'Lançar mesmo assim')           # quem não autoriza não vê o botão
        resposta = self.client.post(reverse('lancamento_novo'), {**dados, 'justificativa_duplicidade':
                                    'Tentativa do tesoureiro com texto bem longo.'})
        self.assertContains(resposta, 'autorização')
        self.assertEqual(Movimento.objects.filter(documento='NF 123').count(), 1)

    def test_view_permite_a_excecao_para_a_direcao(self):
        servicos.lancar(self.base(), self.tesoureiro)
        dados = {'tipo': 'despesa', 'descricao': 'Lançamento', 'categoria': self.energia.pk, 'valor': '250',
                 'data': self.hoje.isoformat(), 'documento': 'NF 123', 'contraparte': 'RGE Sul',
                 'emissao': self.hoje.isoformat(), 'vencimento': (self.hoje + timedelta(days=10)).isoformat(),
                 'parcelas': '1'}
        self.client.force_login(self.direcao)
        resposta = self.client.post(reverse('lancamento_novo'), dados)
        self.assertContains(resposta, 'Lançar mesmo assim')
        self.assertContains(resposta, 'justificativa_duplicidade')
        self.client.post(reverse('lancamento_novo'), {**dados, 'justificativa_duplicidade':
                         'Segunda nota do mesmo fornecedor, conferida com o comprovante.'})
        self.assertEqual(Movimento.objects.filter(documento='NF 123').count(), 2)

    def test_admin_nao_cria_lancamento_nem_contorna_a_excecao(self):
        modelo = admin.site._registry[Movimento]
        pedido = RequestFactory().get('/')
        pedido.user = self.tesoureiro
        self.assertFalse(modelo.has_add_permission(pedido))
        self.assertIn('justificativa_duplicidade', modelo.get_readonly_fields(pedido, None))
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get('/admin/financeiro/movimento/add/').status_code, 403)

    def test_deteccao_ocorre_dentro_da_transacao(self):
        """A checagem e a gravação ficam na mesma transação (um savepoint novo): é o que impede a corrida entre dois pedidos."""
        servicos.lancar(self.base(), self.direcao)
        fundo = len(connection.savepoint_ids)
        profundidades = []
        real = servicos.encontrar_duplicados

        def espiao(*a, **k):
            profundidades.append(len(connection.savepoint_ids))
            return real(*a, **k)

        with mock.patch.object(servicos, 'encontrar_duplicados', side_effect=espiao):
            with self.assertRaises(servicos.DuplicidadeProvavel):
                servicos.lancar(self.base(), self.tesoureiro)
        self.assertTrue(profundidades and all(p > fundo for p in profundidades), (fundo, profundidades))

    def test_corrida_real_esta_no_script_de_verificacao(self):
        """A corrida entre threads não roda no banco de teste (SQLite em memória trava tabela); ver o script."""
        from pathlib import Path
        script = Path(__file__).resolve().parent.parent / 'scripts' / 'verificar_concorrencia_financeiro.py'
        self.assertTrue(script.exists())


# ─── Auditoria (somente leitura) ─────────────────────────────────────────────

class AuditoriaVencimentosTests(Contexto):
    def rodar(self):
        import io
        from django.core.management import call_command
        saida = io.StringIO()
        call_command('auditar_financeiro', stdout=saida)
        return saida.getvalue()

    def test_a10_vencimento_antes_da_emissao(self):
        m = servicos.lancar(mov(self, emissao=date(2026, 5, 1), vencimento=date(2026, 6, 1)), self.admin)[0]
        Movimento.objects.filter(pk=m.pk).update(vencimento=date(2026, 4, 1))
        self.assertIn('A10', self.rodar())

    def test_a11_duplicidade_provavel_sem_autorizacao(self):
        a = servicos.lancar(mov(self, documento='NF 1', contraparte='X', vencimento=date(2026, 5, 1)), self.admin)[0]
        b = servicos.lancar(mov(self, documento='NF 2', contraparte='X', vencimento=date(2026, 5, 1)), self.admin)[0]
        Movimento.objects.filter(pk=b.pk).update(documento='NF 1')
        texto = self.rodar()
        self.assertIn('A11', texto)
        self.assertIn(f'#{a.pk}', texto)

    def test_a11_ignora_o_que_foi_autorizado_e_as_parcelas(self):
        servicos.lancar(mov(self, documento='NF 1', contraparte='X', vencimento=date(2026, 5, 1)), self.admin)
        servicos.lancar(mov(self, documento='NF 1', contraparte='X', vencimento=date(2026, 5, 1)), self.admin,
                        justificativa_duplicidade='Segunda nota do mesmo fornecedor, conferida no comprovante.')
        servicos.lancar(mov(self, valor='90', documento='NF 7', contraparte='Y'), self.admin, parcelas=3)
        self.assertNotIn('A11', self.rodar())


# ─── Interface ───────────────────────────────────────────────────────────────

class InterfaceTests(Contexto):
    def dados(self, **extra):
        d = {'tipo': 'despesa', 'descricao': 'Compra', 'categoria': self.energia.pk, 'valor': '100,00',
             'data': '2026-03-01', 'parcelas': '1'}
        d.update(extra)
        return d

    def test_formulario_novo_tem_competencia_emissao_e_vencimento(self):
        self.client.force_login(self.direcao)
        pagina = self.client.get(reverse('lancamento_novo'))
        self.assertContains(pagina, 'Competência')
        form = pagina.context['form']
        for campo in ('emissao', 'vencimento', 'parcelas_livres'):
            self.assertIn(campo, form.fields)
        self.assertNotIn('justificativa_duplicidade', form.fields, 'só aparece quando há candidato')

    def test_post_cria_com_vencimento_e_emissao(self):
        self.client.force_login(self.tesoureiro)
        self.client.post(reverse('lancamento_novo'), self.dados(emissao='2026-03-01', vencimento='2026-04-01'))
        m = Movimento.objects.get()
        self.assertEqual((m.data, m.emissao, m.vencimento), (date(2026, 3, 1), date(2026, 3, 1), date(2026, 4, 1)))

    def test_vencimento_anterior_a_emissao_mostra_o_erro(self):
        self.client.force_login(self.tesoureiro)
        resposta = self.client.post(reverse('lancamento_novo'), self.dados(emissao='2026-03-10', vencimento='2026-03-01'),
                                    follow=True)
        self.assertContains(resposta, 'anterior à emissão')
        self.assertFalse(Movimento.objects.exists())

    def test_post_com_parcelas_livres(self):
        self.client.force_login(self.tesoureiro)
        texto = '15/05/2026 60,00\n10/04/2026 40,00'
        self.client.post(reverse('lancamento_novo'), self.dados(parcelas_livres=texto))
        parcelas = list(Movimento.objects.order_by('vencimento'))
        self.assertEqual([(p.vencimento, p.valor) for p in parcelas], [(date(2026, 4, 10), D('40.00')),
                                                                       (date(2026, 5, 15), D('60.00'))])

    def test_parcelas_livres_invalidas_nao_criam_nada(self):
        self.client.force_login(self.tesoureiro)
        for texto in ('10/04/2026', '31/02/2026 100,00', '10/04/2026 abc', '10/04/2026 60,00\n10/05/2026 30,00'):
            self.client.post(reverse('lancamento_novo'), self.dados(parcelas_livres=texto))
        self.assertFalse(Movimento.objects.exists())

    def test_edicao_trava_emissao_e_vencimento_de_lancamento_pago(self):
        m = servicos.lancar(mov(self, emissao=self.hoje, vencimento=self.hoje, data_pagamento=self.hoje, conta=self.banco),
                            self.admin)[0]
        self.client.force_login(self.direcao)
        form = self.client.get(reverse('lancamento_editar', args=[m.pk])).context['form']
        self.assertTrue(form.fields['emissao'].disabled and form.fields['vencimento'].disabled)
        self.assertNotIn('parcelas_livres', form.fields)
