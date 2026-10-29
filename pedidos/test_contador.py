from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from cooperados.models import Cooperado
from financeiro.models import Conta

from . import perfis
from .models import MembroEquipe

SENHA = 'Contadora-teste-4417'


class ContadorTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='x', is_staff=True, is_superuser=True)
        self.client.force_login(self.admin)
        r = self.client.post(reverse('equipe_novo'), {
            'nome': 'Joana Contadora', 'perfil': 'contador', 'usuario': 'joana', 'senha': SENHA,
            'email': 'joana@contabil.com.br'})
        self.assertEqual(r.status_code, 302, r.content[:3000])
        self.contadora = User.objects.get(username='joana')
        self.client.force_login(self.contadora)

    def test_cadastrada_pela_tela_de_equipe_sem_cargo_nem_associado(self):
        self.assertEqual(perfis.perfil(self.contadora), perfis.CONTADOR)
        self.assertIsNone(MembroEquipe.objects.get(user=self.contadora).cooperado)

    def test_entra_direto_no_financeiro(self):
        self.assertRedirects(self.client.get(reverse('inicio')), reverse('financeiro'))

    def test_consulta_o_que_precisa(self):
        hoje = timezone.localdate()
        socio = Cooperado.objects.create(nome='Ana')
        for nome, args, query in (
                ('financeiro', [], {}), ('lancamentos', [], {}), ('extrato_banco', [], {}), ('resultado', [], {}),
                ('sobras', [], {}), ('fluxo', [], {}), ('orcamento', [], {}), ('contas_financeiras', [], {}),
                ('exportar_financeiro', [], {}), ('capital_painel', [], {}), ('capital_socio', [socio.pk], {}),
                ('livro_de_matricula', [], {}), ('cooperados_lista', [], {}), ('encontros', [], {}),
                ('assembleias_livros', [], {}), ('distribuir', [], {})):
            self.assertEqual(self.client.get(reverse(nome, args=args), query).status_code, 200, nome)
        planilha = self.client.get(reverse('exportar_financeiro'), {
            'inicio': (hoje - timedelta(days=30)).isoformat(), 'fim': hoje.isoformat(), 'formato': 'xlsx'})
        self.assertEqual(planilha.status_code, 200)
        self.assertIn('spreadsheet', planilha['Content-Type'])

    def test_menu_mostra_so_o_que_ela_acessa(self):
        pagina = self.client.get(reverse('financeiro')).content.decode()
        for texto in ('Financeiro', 'Atas e assembleias', 'Cooperados', 'Fornecimentos'):
            self.assertIn(f'>{texto}', pagina)
        for texto in ('Visão geral', 'Trator', 'Caderno de campo', 'Cadastros', 'Auditoria', 'Atendimento'):
            self.assertNotIn(f'>{texto}', pagina)

    def test_nao_grava_nada(self):
        conta = Conta.objects.create(nome='Banco', saldo_inicial=D('0'), data_saldo=timezone.localdate())
        for nome, args in (('lancamento_novo', []), ('conta_editar', [conta.pk]), ('categoria_nova', []),
                           ('sobras_acao', [2025, 'apurar']), ('capital_chamada', []), ('setor_novo', []),
                           ('desligamento_novo', []), ('assembleias_livro_novo', []), ('encontro_novo', [])):
            self.assertEqual(self.client.post(reverse(nome, args=args), {}).status_code, 403, nome)
        for nome in ('equipe_lista', 'trator', 'caderno', 'visao_geral', 'auditoria', 'solicitacoes'):
            self.assertEqual(self.client.get(reverse(nome)).status_code, 403, nome)
