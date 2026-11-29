from django.contrib.auth.models import User
from django.test import TestCase

from . import nomes_produto as np
from .models import MembroEquipe, NomeProdutoComprador, Produto


class RegraTests(TestCase):
    def setUp(self):
        self.couve = Produto.objects.create(nome='Couve')
        self.moranga = Produto.objects.create(nome='Moranga')
        self.aipim = Produto.objects.create(nome='Aipim')
        self.tomate = Produto.objects.create(nome='Tomate')
        self.alface = Produto.objects.create(nome='Alface Crespa')
        self.u = User.objects.create(username='equipe', is_staff=True)

    def test_nunca_por_parecido(self):
        for nome in ('Couve Flor', 'Couve-flor', 'Morango', 'Batata doce', 'Tomate cereja'):
            r = np.identificar(nome)
            self.assertIsNone(r.produto, nome)
            self.assertIn('não identificado', r.aviso)
        self.assertIn(self.couve, np.identificar('Couve flor').sugestoes, 'parecido só como sugestão')

    def test_igual_plural_e_qualificadores(self):
        self.assertEqual(np.identificar('AIPIM').como, 'igual')
        self.assertEqual(np.identificar('Tomates').produto, self.tomate)
        self.assertEqual(np.identificar('Aipim descascado kg').produto, self.aipim)
        self.assertEqual(np.identificar('Moranga in natura').produto, self.moranga)
        self.assertEqual(np.identificar('Alface crespa u.n.').produto, self.alface)
        self.assertEqual(np.identificar('Aipim 5 kg').produto, self.aipim)

    def test_confirmado_vale_so_na_origem(self):
        np.confirmar(NomeProdutoComprador.ESTADO, 'Mandioca desc.', self.aipim, self.u)
        self.assertEqual(np.achar(NomeProdutoComprador.ESTADO, 'mandioca  DESC').produto, self.aipim)
        self.assertIsNone(np.achar(NomeProdutoComprador.OUTRO, 'Mandioca desc.').produto)
        np.confirmar(NomeProdutoComprador.ESTADO, 'Mandioca desc.', self.moranga, self.u)
        self.assertEqual(NomeProdutoComprador.objects.count(), 1, 'trocar não duplica')
        self.assertEqual(np.achar(NomeProdutoComprador.ESTADO, 'Mandioca desc.').produto, self.moranga)
        self.assertEqual(NomeProdutoComprador.objects.get().history.count(), 2)

    def test_tela(self):
        MembroEquipe.objects.create(user=self.u, perfil='administrativo')
        self.client.force_login(self.u)
        r = self.client.post('/nomes-de-produto/', {'acao': 'novo', 'origem': 'estado', 'nome': 'Couve-flor',
                                                    'produto': self.couve.pk})
        self.assertEqual(r.status_code, 302)
        r = self.client.get('/nomes-de-produto/?teste=Couve+flor')
        self.assertContains(r, 'Couve-flor')
        self.assertContains(r, 'não identificado')
