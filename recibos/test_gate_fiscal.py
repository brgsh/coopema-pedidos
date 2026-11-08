"""F01/F02: vínculos fiscais explícitos, sem representar NF-e histórica real."""
from fiscal.models import Nota, ProgramaEntrega
from fornecimentos.models import Comprador, Empenho, Programa
from . import servicos, smed_servicos
from .models import DocumentosSemana
from .tests import Base, SEMANA


class GateFiscalTests(Base):
    def setUp(self):
        super().setUp()
        comprador = self.rede.comprador or Comprador.objects.create(nome='Comprador fictício do teste', programa=Programa.objects.first())
        self.rede.comprador = comprador
        self.rede.save()
        self.nota = Nota.objects.get(numero=32565541)
        self.nota.participante.comprador = comprador
        self.nota.participante.save()
        self.nota.programa_entrega = self.m['emef'].programa_entrega
        self.nota.save()
        self.doc = DocumentosSemana.objects.get(rede=self.rede, data=SEMANA, modalidade=self.m['emef'])

    def conferir(self):
        self.doc.refresh_from_db()
        return smed_servicos.conferir_documentos(self.doc)[0]

    def recusar(self, texto):
        c = self.conferir()
        self.assertFalse(c['conferida'])
        self.assertIn(texto, ' '.join(c['problemas']))

    def test_nf_valida(self):
        self.assertTrue(self.conferir()['conferida'])

    def test_programa_da_nota_ausente(self):
        self.nota.programa_entrega = None
        self.nota.save()
        self.recusar('programa')

    def test_programa_da_modalidade_ausente(self):
        self.m['emef'].programa_entrega = None
        self.m['emef'].save()
        self.recusar('modalidade sem programa')

    def test_programa_divergente(self):
        self.nota.programa_entrega = ProgramaEntrega.objects.create(nome='Outro programa fictício')
        self.nota.save()
        self.recusar('programa')

    def test_empenho_ausente(self):
        self.nota.empenho_numero = ''
        self.nota.save()
        self.recusar('empenho')

    def test_empenho_divergente(self):
        self.nota.empenho_numero = '999/2026'
        self.nota.save()
        self.recusar('empenho')

    def test_documento_sem_empenhos(self):
        self.doc.empenhos = ''
        self.doc.save()
        self.recusar('empenho')

    def test_comprador_sem_vinculo(self):
        self.nota.participante.comprador = None
        self.nota.participante.save()
        self.recusar('comprador')

    def test_comprador_divergente(self):
        self.nota.participante.comprador = Comprador.objects.create(nome='Outro comprador fictício', programa=Programa.objects.first())
        self.nota.participante.save()
        self.recusar('comprador')

    def test_rede_sem_comprador(self):
        self.rede.comprador = None
        self.rede.save()
        self.recusar('comprador')

    def test_homologacao(self):
        self.nota.ambiente = 2
        self.nota.save()
        self.recusar('produção')

    def test_colisao_de_ambiente(self):
        self.nota.pk = None
        self.nota.ambiente = 2
        self.nota.save()
        self.recusar('ambígua')

    def test_colisao_de_serie(self):
        self.nota.pk = None
        self.nota.serie = 2
        self.nota.save()
        self.recusar('ambígua')

    def test_sem_serie(self):
        self.nota.serie = None
        self.nota.save()
        self.recusar('série')

    def test_nota_de_entrada(self):
        self.nota.tipo = 0
        self.nota.save()
        self.recusar('saída')

    def test_nota_cancelada(self):
        self.nota.status = Nota.CANCELADA
        self.nota.save()
        self.recusar('situação')

    def test_empenho_vinculado_a_outro_comprador(self):
        outro = Comprador.objects.create(nome='Comprador de outro empenho fictício', programa=Programa.objects.first())
        self.nota.empenho = Empenho.objects.create(comprador=outro, numero=self.nota.empenho_numero,
                                                  inicio=SEMANA, fim=SEMANA, criado_por=self.adm)
        self.nota.save()
        self.recusar('empenho da NF pertence a outro comprador')

    def test_empenho_digitado_diverge_do_vinculo(self):
        self.nota.empenho = Empenho.objects.create(comprador=self.rede.comprador, numero=self.nota.empenho_numero,
                                                  inicio=SEMANA, fim=SEMANA, criado_por=self.adm)
        self.nota.empenho_numero = '999/2026'
        self.nota.save()
        self.recusar('diverge do empenho vinculado')

    def test_emissao_revalida_mesmo_apos_conferencia_valida(self):
        self.publicar()
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        self.assertTrue(self.conferir()['conferida'])
        self.nota.programa_entrega = None
        self.nota.save()
        feitos, pulados = servicos.emitir(self.rede, SEMANA, self.adm)
        self.assertEqual(feitos, [])
        self.assertIn('programa', pulados[0][1])
