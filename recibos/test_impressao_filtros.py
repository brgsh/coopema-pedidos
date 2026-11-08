"""F05: filtros explícitos nunca ampliam o escopo da impressão."""
from django.urls import reverse
from .tests import Base, SEMANA


class ImpressaoFiltrosTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.adm)
        self.client.raise_request_exception = False
        self.url = reverse('recibos_imprimir')

    def test_identificadores_invalidos(self):
        for campo in ('recibo', 'modalidade', 'rota'):
            for valor in ('abc', '-1', '0', '1.5', '9' * 100):
                with self.subTest(campo=campo, valor=valor):
                    r = self.client.get(self.url, {campo: valor, 'data': SEMANA.isoformat()})
                    self.assertEqual(r.status_code, 404)

    def test_identificadores_inexistentes(self):
        for campo in ('recibo', 'modalidade', 'rota'):
            with self.subTest(campo=campo):
                self.assertEqual(self.client.get(self.url, {campo: '999999', 'data': SEMANA.isoformat()}).status_code, 404)

    def test_modalidade_de_outra_rede(self):
        from .models import Modalidade
        m = Modalidade.objects.create(rede=self.estadual, codigo='teste', nome='Teste')
        self.assertEqual(self.client.get(self.url, {'modalidade': m.pk}).status_code, 404)

    def test_rota_e_numero_historico_e_nao_pk(self):
        from . import servicos
        from .models import Rota
        rota = Rota.objects.create(rede=self.rede, numero=7)
        self.assertNotEqual(rota.pk, rota.numero)
        self.publicar()
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'}, rota=rota)
        [recibo], _ = servicos.emitir(self.rede, SEMANA, self.adm)
        r = self.client.get(self.url, {'recibo': recibo.pk, 'rota': '7', 'data': SEMANA.isoformat()})
        self.assertEqual(r['Content-Type'], 'application/pdf')
        # Compatibilidade de leitura: JSON legado pode guardar número como texto.
        recibo.dados['rota'] = '7'
        recibo.hash = servicos._hash(recibo.dados)
        recibo.save()
        r = self.client.get(self.url, {'recibo': recibo.pk, 'rota': '7', 'data': SEMANA.isoformat()})
        self.assertEqual(r['Content-Type'], 'application/pdf')

    def test_recibo_de_outra_data_nao_imprime(self):
        from . import servicos
        self.publicar()
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        [recibo], _ = servicos.emitir(self.rede, SEMANA, self.adm)
        self.assertEqual(self.client.get(self.url, {'recibo': recibo.pk, 'data': '2026-11-02'}).status_code, 404)

    def test_recibo_de_outra_rede_nao_imprime(self):
        self.publicar()
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        recibos, _ = __import__('recibos.servicos', fromlist=['emitir']).emitir(self.rede, SEMANA, self.adm)
        self.assertEqual(len(recibos), 1)
        r = self.client.get(self.url, {'rede': self.estadual.codigo, 'recibo': recibos[0].pk, 'data': SEMANA.isoformat()})
        self.assertEqual(r.status_code, 404)

    def test_impressao_valida_e_sem_permissao(self):
        from . import servicos
        self.publicar()
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        [recibo], _ = servicos.emitir(self.rede, SEMANA, self.adm)
        r = self.client.get(self.url, {'recibo': recibo.pk, 'data': SEMANA.isoformat(), 'modalidade': self.m['emef'].pk, 'rota': self.r1.numero})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'application/pdf')
        self.assertTrue(r.content.startswith(b'%PDF-'))
        self.assertEqual(self.client.get(self.url, {'data': SEMANA.isoformat(), 'modalidade': '', 'rota': ''})['Content-Type'], 'application/pdf')
        self.client.force_login(self.operador)
        self.assertEqual(self.client.get(self.url, {'recibo': recibo.pk}).status_code, 403)
