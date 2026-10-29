from datetime import date, timedelta
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from assembleias.models import Encontro
from financeiro import servicos as financeiro
from financeiro.models import Conta, Movimento
from gerencial import servicos as gerencial

from . import associados, capital
from .models import Cooperado, LancamentoCapital as L, ParcelaCapital, Setor


class Base(TestCase):
    def setUp(self):
        self.hoje = timezone.localdate()
        self.admin = User.objects.create_user('admin', password='x', is_staff=True, is_superuser=True)
        self.conta = Conta.objects.create(nome='Banco', saldo_inicial=D('0'), data_saldo=self.hoje - timedelta(days=400))
        self.client.force_login(self.admin)

    def socio(self, nome, quotas=1, pago=True):
        c = Cooperado.objects.create(nome=nome, matricula=str(Cooperado.objects.count() + 1))
        capital.subscrever(c, self.admin, data=self.hoje - timedelta(days=30), quotas=quotas)
        if pago:
            for p in c.parcelas_capital.all():
                capital.receber_parcela(p, self.admin, data=self.hoje, conta=self.conta)
        return c

    def assembleia(self, **extra):
        dados = dict(tipo=Encontro.AGO, data=self.hoje - timedelta(days=1), status=Encontro.REALIZADA,
                     criado_por=self.admin)
        dados.update(extra)
        return Encontro.objects.create(**dados)


class SubscricaoTests(Base):
    def test_uma_quota_gera_entrada_de_15_e_nove_parcelas_de_15(self):
        c = Cooperado.objects.create(nome='Ana')
        capital.subscrever(c, self.admin, data=date(2026, 1, 31))
        parcelas = list(c.parcelas_capital.all())
        self.assertEqual([p.valor for p in parcelas], [D('15.00')] * 10)
        self.assertEqual(sum(p.valor for p in parcelas), capital.VALOR_DA_QUOTA)
        self.assertEqual(parcelas[0].vencimento, date(2026, 1, 31))
        self.assertEqual(parcelas[1].vencimento, date(2026, 2, 28))
        self.assertEqual(parcelas[9].vencimento, date(2026, 10, 31))
        self.assertEqual((capital.quotas_do_associado(c), capital.integralizado(c), capital.a_integralizar(c)),
                         (1, 0, D('150.00')))

    def test_varias_quotas_somam_certo(self):
        c = Cooperado.objects.create(nome='Ana')
        capital.subscrever(c, self.admin, data=self.hoje, quotas=3)
        self.assertEqual(sum(p.valor for p in c.parcelas_capital.all()), D('450.00'))

    def test_pagar_parcela_entra_no_caixa_sem_virar_receita(self):
        c = self.socio('Ana', pago=False)
        primeira = c.parcelas_capital.first()
        capital.receber_parcela(primeira, self.admin, data=self.hoje, conta=self.conta)
        self.assertEqual(capital.integralizado(c), D('15.00'))
        self.assertEqual(financeiro.saldo_da_conta(self.conta), D('15.00'))
        m = Movimento.objects.get()
        self.assertTrue(m.categoria.patrimonial)
        resultado = financeiro.resultado(self.hoje - timedelta(days=1), self.hoje + timedelta(days=1))
        self.assertEqual(resultado['total_receitas'], 0)
        with self.assertRaisesMessage(ValidationError, 'já foi paga'):
            capital.receber_parcela(primeira, self.admin, data=self.hoje, conta=self.conta)

    def test_pagamento_futuro_ou_sem_conta_e_recusado(self):
        c = self.socio('Ana', pago=False)
        p = c.parcelas_capital.first()
        with self.assertRaisesMessage(ValidationError, 'futuro'):
            capital.receber_parcela(p, self.admin, data=self.hoje + timedelta(days=1), conta=self.conta)
        with self.assertRaisesMessage(ValidationError, 'conta'):
            capital.receber_parcela(p, self.admin, data=self.hoje, conta=None)

    def test_aprovar_admissao_subscreve_a_primeira_quota(self):
        coord = Cooperado.objects.create(nome='Coord')
        aux = Cooperado.objects.create(nome='Aux')
        setor = Setor.objects.create(nome='Hortaliças', coordenador=coord)
        setor.auxiliares.add(aux)
        a = associados.proposta(associados.Admissao(
            nome='Joana', cpf='52998224725', nascimento=date(1990, 5, 5), municipio='Gravataí', caf_numero='RS1',
            setor=setor, proposta_em=self.hoje, criado_por=self.admin), self.admin)
        associados.referendar(a, self.admin, coordenador_1=coord, coordenador_2=aux, data=self.hoje)
        novo = associados.aprovar(a, self.admin, self.assembleia(data=self.hoje))
        self.assertEqual(capital.quotas_do_associado(novo), 1)
        self.assertEqual(novo.parcelas_capital.count(), 10)


class TransferenciaTests(Base):
    def setUp(self):
        super().setUp()
        self.a, self.b, self.c, self.d = (self.socio(n, quotas=q) for n, q in
                                           (('A', 3), ('B', 3), ('C', 3), ('D', 3)))

    def test_transfere_quotas_integralizadas_com_termo(self):
        capital.transferir(self.a, self.b, self.admin, quotas=1, data=self.hoje, termo='Folha 3')
        self.assertEqual((capital.quotas_do_associado(self.a), capital.quotas_do_associado(self.b)), (2, 4))
        self.assertEqual((capital.integralizado(self.a), capital.integralizado(self.b)), (D('300.00'), D('600.00')))

    def test_exige_termo_quotas_suficientes_e_integralizadas(self):
        with self.assertRaisesMessage(ValidationError, 'termo'):
            capital.transferir(self.a, self.b, self.admin, quotas=1, data=self.hoje, termo=' ')
        with self.assertRaisesMessage(ValidationError, 'tem 3 quota'):
            capital.transferir(self.a, self.b, self.admin, quotas=4, data=self.hoje, termo='1')
        devedor = self.socio('Devedor', quotas=2, pago=False)
        with self.assertRaisesMessage(ValidationError, 'integralizadas'):
            capital.transferir(devedor, self.a, self.admin, quotas=1, data=self.hoje, termo='1')

    def test_limite_de_um_terco_por_socio(self):
        # 12 quotas no total: o limite é 4
        capital.transferir(self.a, self.b, self.admin, quotas=1, data=self.hoje, termo='1')
        with self.assertRaisesMessage(ValidationError, '1/3'):
            capital.transferir(self.a, self.b, self.admin, quotas=1, data=self.hoje, termo='2')

    def test_nao_transfere_com_ou_para_desligado(self):
        self.b.situacao = Cooperado.DESLIGADO
        self.b.save()
        with self.assertRaisesMessage(ValidationError, 'não é mais associado'):
            capital.transferir(self.a, self.b, self.admin, quotas=1, data=self.hoje, termo='1')


class RestituicaoTests(Base):
    def desligar(self, socio, em):
        socio.situacao, socio.desligamento = Cooperado.DESLIGADO, em
        socio.save()

    def test_so_depois_da_assembleia_que_aprova_as_contas_do_exercicio(self):
        ano = self.hoje.year
        c = self.socio('Ana')
        with self.assertRaisesMessage(ValidationError, 'desligado'):
            capital.restituir(c, self.admin, valor=D('50'), data=self.hoje, encontro=self.assembleia(), conta=self.conta)
        self.desligar(c, date(ano - 1, 6, 10))
        cedo = self.assembleia(data=date(ano - 1, 3, 20))  # examina as contas do ano anterior ao desligamento
        with self.assertRaisesMessage(ValidationError, 'art. 13'):
            capital.restituir(c, self.admin, valor=D('50'), data=self.hoje, encontro=cedo, conta=self.conta)
        extra = self.assembleia(tipo=Encontro.AGE, data=date(ano, 1, 1))
        with self.assertRaisesMessage(ValidationError, 'ordinária'):
            capital.restituir(c, self.admin, valor=D('50'), data=self.hoje, encontro=extra, conta=self.conta)

    def test_restitui_em_parcelas_ate_o_saldo(self):
        ano = self.hoje.year
        c = self.socio('Ana')
        self.desligar(c, date(ano - 1, 6, 10))
        ago = self.assembleia(data=date(ano, 1, 1))
        capital.restituir(c, self.admin, valor=D('100'), data=self.hoje, encontro=ago, conta=self.conta)
        self.assertEqual(capital.integralizado(c), D('50.00'))
        with self.assertRaisesMessage(ValidationError, 'entre R$ 0,01'):
            capital.restituir(c, self.admin, valor=D('50.01'), data=self.hoje, encontro=ago, conta=self.conta)
        capital.restituir(c, self.admin, valor=D('50'), data=self.hoje, encontro=ago, conta=self.conta)
        self.assertEqual(capital.integralizado(c), 0)
        self.assertEqual(financeiro.saldo_da_conta(self.conta), D('0.00'))
        self.assertEqual(Movimento.objects.filter(tipo='despesa', categoria__chave='restituicao_capital').count(), 2)


class ChamadaTests(Base):
    def test_chamada_extraordinaria_vale_para_todos_os_ativos(self):
        a, b = self.socio('A'), self.socio('B')
        sai = self.socio('Saiu')
        sai.situacao = Cooperado.DESLIGADO
        sai.save()
        age = self.assembleia(tipo=Encontro.AGE, data=self.hoje)
        n = capital.chamada_extraordinaria(age, self.admin, quotas=1, parcelas=3,
                                           primeiro_vencimento=self.hoje + timedelta(days=30))
        self.assertEqual(n, 2)
        self.assertEqual(capital.quotas_do_associado(a), 2)
        self.assertEqual(a.parcelas_capital.filter(pago_em__isnull=True).count(), 3)
        self.assertEqual(capital.quotas_do_associado(sai), 1)
        with self.assertRaisesMessage(ValidationError, 'Já há uma chamada'):
            capital.chamada_extraordinaria(age, self.admin, quotas=1, parcelas=3, primeiro_vencimento=self.hoje)

    def test_exige_assembleia_realizada(self):
        rascunho = self.assembleia(status=Encontro.RASCUNHO)
        with self.assertRaisesMessage(ValidationError, 'já realizada'):
            capital.chamada_extraordinaria(rascunho, self.admin, quotas=1, parcelas=1, primeiro_vencimento=self.hoje)


class TelasTests(Base):
    def test_telas_e_fluxo(self):
        c = self.socio('Ana', pago=False)
        for nome, args in (('capital_painel', []), ('capital_socio', [c.pk]), ('livro_de_matricula', [])):
            self.assertEqual(self.client.get(reverse(nome, args=args)).status_code, 200, nome)
        p = c.parcelas_capital.first()
        self.client.post(reverse('capital_receber', args=[p.pk]), {'data': self.hoje.isoformat(), 'conta': self.conta.pk})
        p.refresh_from_db()
        self.assertEqual(p.pago_em, self.hoje)
        livro = self.client.get(reverse('livro_de_matricula'))
        self.assertContains(livro, 'Ana')

    def test_subscrever_associado_antigo_pela_tela(self):
        c = Cooperado.objects.create(nome='Antigo', matricula='7')
        self.client.post(reverse('capital_subscrever', args=[c.pk]), {'quotas': '2', 'data': self.hoje.isoformat()})
        self.assertEqual(capital.quotas_do_associado(c), 2)

    def test_leitor_nao_grava(self):
        from pedidos.models import MembroEquipe
        c = self.socio('Ana', pago=False)
        fiscal = User.objects.create_user('fiscal', password='x', is_staff=True)
        MembroEquipe.objects.create(user=fiscal, perfil='conselho_fiscal')
        self.client.force_login(fiscal)
        self.assertEqual(self.client.get(reverse('capital_socio', args=[c.pk])).status_code, 200)
        r = self.client.post(reverse('capital_receber', args=[c.parcelas_capital.first().pk]), {})
        self.assertEqual(r.status_code, 403)

    def test_alertas_na_visao_geral(self):
        c = self.socio('Ana', pago=False)
        ParcelaCapital.objects.filter(cooperado=c).update(vencimento=self.hoje - timedelta(days=5))
        textos = [i['texto'] for g in gerencial.pendencias(self.admin) for i in g['itens']]
        self.assertTrue(any('parcela de capital atrasada' in t for t in textos), textos)
        self.assertTrue(any('mínimo do estatuto' in t for t in textos), textos)

    def test_resumo(self):
        self.socio('A', quotas=2)
        r = capital.resumo()
        self.assertEqual((r['quotas'], r['subscrito'], r['integralizado'], r['a_integralizar']),
                         (2, D('300.00'), D('300.00'), D('0.00')))
