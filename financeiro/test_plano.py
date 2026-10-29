import importlib
from datetime import date
from decimal import Decimal as D
from unittest import mock

from django.apps import apps
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from cooperados.models import Cooperado

from . import sobras
from .models import Categoria, Movimento
from .padroes import PLANO

migracao = importlib.import_module('financeiro.migrations.0005_plano_de_contas_completo')


class PlanoTests(TestCase):
    def test_todo_o_plano_existe_ligado(self):
        for codigo, tipo, grupo, nome, chave, operacao, patrimonial, autorizacao, _ in PLANO:
            c = Categoria.objects.get(chave=chave)
            self.assertEqual((c.codigo, c.tipo, c.grupo, c.nome, c.operacao, c.patrimonial, c.autorizacao),
                             (codigo, tipo, grupo, nome, operacao, patrimonial, autorizacao), chave)

    def test_coerencia_do_plano(self):
        for codigo, tipo, _, nome, _, operacao, patrimonial, _, _ in PLANO:
            self.assertEqual(codigo[0] == '3', patrimonial, nome)
            self.assertEqual(tipo == 'receita', codigo.startswith('1') or codigo.startswith('3.1'), nome)
            if tipo == 'receita' and not patrimonial:
                self.assertTrue(operacao, f'receita sem operação: {nome}')

    def test_migracao_nao_apaga_e_reaproveita_pelo_nome(self):
        propria = Categoria.objects.create(tipo='despesa', nome='Lanches da equipe')
        Categoria.objects.filter(chave='embalagens').update(chave='', nome='Embalagens e caixas', codigo='')
        antiga = Categoria.objects.get(nome='Embalagens e caixas')
        migracao.aplicar_plano(apps, None)
        antiga.refresh_from_db()
        self.assertEqual((antiga.chave, antiga.codigo, antiga.operacao), ('embalagens', '2.1.05', 'comercializacao'))
        self.assertTrue(Categoria.objects.filter(pk=propria.pk, codigo='').exists())
        self.assertEqual(Categoria.objects.exclude(codigo='').count(), len(PLANO))

    def test_tela_mostra_codigo_e_avisa_categoria_fora_do_plano(self):
        admin = User.objects.create_user('admin', password='x', is_staff=True, is_superuser=True)
        self.client.force_login(admin)
        Categoria.objects.create(tipo='despesa', nome='Lanches da equipe')
        r = self.client.get(reverse('contas_financeiras'))
        self.assertContains(r, '2.4.09')
        self.assertContains(r, 'sem código, fora do plano')
        self.assertContains(r, 'exige AGE')
        self.assertContains(self.client.get(reverse('lancamento_novo')), '1.1.01 Comercialização da produção')


class NaoAssociadosTests(TestCase):
    def test_resultado_com_nao_associados_vai_todo_ao_fates(self):
        admin = User.objects.create_user('admin', password='x')
        ana = Cooperado.objects.create(nome='Ana')
        ano = timezone.localdate().year - 1
        for chave, tipo, valor in (('taxa_vendas', 'receita', 1000), ('vendas_nao_associados', 'receita', 500),
                                   ('compras_nao_associados', 'despesa', 300)):
            Movimento.objects.create(tipo=tipo, descricao=chave, categoria=Categoria.objects.get(chave=chave),
                                     valor=D(valor), data=date(ano, 5, 1), criado_por=admin)
        with mock.patch.object(sobras, 'movimentos_dos_associados', return_value={
                'comercializacao': {ana.pk: D('100')}, 'trator': {}, 'outras': {ana.pk: D('100')}}):
            a = sobras.apurar(ano)
        # comercialização: 1000 → 100 reserva, 50 FATES, 850 restante; não associados: 200 → tudo ao FATES
        self.assertEqual((a.sobras, a.reserva, a.fates, a.restante), (D('1200'), D('100.00'), D('250.00'), D('850.00')))
        self.assertEqual(a.rateios.get().sobra, D('850.00'))

    def test_gasto_de_qualquer_conta_do_fates_baixa_o_saldo(self):
        admin = User.objects.create_user('admin', password='x')
        from .models import Apuracao
        Apuracao.objects.create(ano=2020, status=Apuracao.APROVADA, fates=D('100'))
        for chave in ('fates', 'fates_educacao', 'fates_social'):
            Movimento.objects.create(tipo='despesa', descricao=chave, categoria=Categoria.objects.get(chave=chave),
                                     valor=D('10'), data=date(2021, 1, 1), criado_por=admin)
        self.assertEqual(sobras.saldo_do_fates(), D('70.00'))
