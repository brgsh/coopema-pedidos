"""F04: estado vazio, seleção de data e exportação, com fixtures sintéticas."""
from django.urls import reverse
from .tests import Base, SEMANA


class TrilhaCsvTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.adm)
        self.client.raise_request_exception = False
        self.url = reverse('recibos_trilha')

    def test_rede_vazia_sem_data_exporta_cabecalho(self):
        r = self.client.get(self.url, {'formato': 'csv'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'text/csv; charset=utf-8')
        self.assertEqual(r['Content-Disposition'], 'attachment; filename="trilha_sem_data.csv"')
        self.assertEqual(len(r.content.decode('utf-8-sig').splitlines()), 1)

    def test_data_omitida_usa_ultima_entrega(self):
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        r = self.client.get(self.url, {'formato': 'csv'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('20261026', r['Content-Disposition'])
        self.assertIn('EMEF Alfa', r.content.decode('utf-8-sig'))

    def test_data_invalida_nao_e_substituida_pela_ultima(self):
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        for texto in ('abc', '2026-02-30', '99999-10-26'):
            with self.subTest(data=texto):
                self.assertEqual(self.client.get(self.url, {'formato': 'csv', 'data': texto}).status_code, 404)

    def test_exportacao_valida(self):
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        r = self.client.get(self.url, {'formato': 'csv', 'data': SEMANA.isoformat()})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.content.decode('utf-8-sig').splitlines()), 2)

    def test_sem_permissao(self):
        self.client.force_login(self.operador)
        self.assertEqual(self.client.get(self.url, {'formato': 'csv'}).status_code, 403)
