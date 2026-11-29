from datetime import date
from decimal import Decimal as D
from unittest import mock

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from assistente import servico
from assistente.models import Sugestao
from pedidos.models import Produto

from . import alteracoes as alt
from . import assistente
from . import leitura
from .models import AlteracaoItem, Entrega, Escola, ItemEntrega, VinculoModalidade
from .tests import MIDIA, SEMANA, Base

DOCUMENTO = """De: SMED/Gravataí
Para: COOPEMA
EMEIS
Na EMEI Muno de Zacarias cancelar, na semana do dia 26.10.2026, a beterraba.
Na EMEI Nossa Senhora reduzir, na semana do dia 26.10.2026, metade da alface.
FUNDAMENTAL
Na EMEF Alfa cancelar na semana do dia 26.10.2026, o alface. Reduzir 1 kg de beterraba.
Na EMEF Gama entregar na semana do dia 26.10.2026, 3 kg de beterraba.
Na EMEF Zeta entregar na semana do dia 20.07.2026, 1 kg de beterraba.
Cancelar para a semana de 26 de outubro toda a entrega da beterraba pra todas as escolas do Fundamental
Planilha, em anexo, de 153 kg de CUCA para a entrega no dia 28 de outubro.
Gravataí, 21 de outubro de 2026."""


def det(linha, acao, escola=None, grupo=None, produtos=(), fator=None, semana='2026-10-26', ate=None):
    return {'linha': linha, 'acao': acao, 'escola': escola, 'grupo': grupo, 'fator': fator, 'semana': semana,
            'ate': ate, 'produtos': [{'nome': n, 'quantidade': q, 'unidade': 'kg' if q else None} for n, q in produtos]}


RESPOSTA = {'determinacoes': [
    det(4, 'cancelar', 'EMEI Muno de Zacarias', 'EMEI', [('beterraba', None)]),
    det(5, 'reduzir', 'EMEI Nossa Senhora', 'EMEI', [('alface', None)], fator=0.5),
    det(7, 'cancelar', 'EMEF Alfa', 'EMEF', [('alface', None)]),
    det(7, 'diminuir', 'EMEF Alfa', 'EMEF', [('beterraba', 1)]),
    det(8, 'entregar', 'EMEF Gama', 'EMEF', [('beterraba', 3)]),
    det(9, 'entregar', 'EMEF Zeta', 'EMEF', [('beterraba', 1)], semana='2026-07-20'),
    det(10, 'cancelar', None, 'EMEF', [('beterraba', None)]),
    det(11, 'observar'),
]}


@override_settings(MEDIA_ROOT=MIDIA, ASSISTENTE_SINCRONO=True)
class LeituraTests(Base):
    def setUp(self):
        super().setUp()
        self.anjos = Escola.objects.create(rede=self.rede, nome='EMEI Nossa Senhora dos Anjos', rota_padrao=self.r1)
        VinculoModalidade.objects.create(escola=self.anjos, modalidade=self.m['emei'], ordem=5)
        self.e_alfa = self.entrega(self.alfa, self.m['emef'], {self.alface: '10', self.beterraba: '4'})
        self.e_gama = self.entrega(self.gama, self.m['emef'], {self.beterraba: '6'})
        self.zacarias = Escola.objects.create(rede=self.rede, nome='EMEI Mundo de Zacarias', rota_padrao=self.r1)
        VinculoModalidade.objects.create(escola=self.zacarias, modalidade=self.m['emei'], ordem=6)
        self.e_zac = self.entrega(self.zacarias, self.m['emei'], {self.beterraba: '2'})
        self.e_anjos = self.entrega(self.anjos, self.m['emei'], {self.alface: '8'})

    def receber(self, resposta=RESPOSTA, nome='alteracao.txt', conteudo=DOCUMENTO.encode()):
        with mock.patch.object(servico, 'chamar', return_value=resposta) as chamar:
            a, _ = alt.registrar(self.rede, SEMANA, nome, conteudo, 'e-mail 21/10', self.adm)
            s = assistente.ler(a, self.adm)
        a.refresh_from_db()
        return a, s, chamar

    def test_documento_vira_propostas_sem_aplicar_nada(self):
        a, s, chamar = self.receber()
        self.assertEqual(s.status, Sugestao.PRONTA, s.erro)
        sistema, texto, esquema = chamar.call_args.args[:3]
        self.assertIn('4: Na EMEI Muno de Zacarias', texto, 'linhas numeradas')
        self.assertIn('2026-10-26', sistema)
        itens = list(a.itens.all())
        self.assertTrue(all(i.origem == AlteracaoItem.ASSISTENTE and i.status == AlteracaoItem.PROPOSTA for i in itens))
        self.assertIn('propôs', a.leitura)
        self.assertEqual(ItemEntrega.objects.get(entrega=self.e_alfa, produto=self.alface).quantidade, D('10'))
        por = {(i.tipo, i.escola.nome if i.escola else None, i.produto.nome if i.produto else None): i for i in itens}
        zac = por[('cancelar_produto', 'EMEI Mundo de Zacarias', 'BETERRABA')]
        self.assertIn('semelhança', zac.avisos[0], 'nome escrito errado: escolhida por semelhança, com aviso')
        anjos = por[('reduzir', 'EMEI Nossa Senhora dos Anjos', 'ALFACE')]
        self.assertEqual((anjos.fator, anjos.avisos), (D('0.5'), []), '"EMEI Nossa Senhora" = dos Anjos (regra da gestão)')
        self.assertEqual(por[('diminuir', 'EMEF Alfa', 'BETERRABA')].quantidade, D('1'))
        self.assertEqual(por[('fixar', 'EMEF Gama', 'BETERRABA')].depois, {'quantidade': '3'})
        zeta = [i for i in itens if i.escola is None and i.tipo == 'fixar']
        self.assertEqual(len(zeta), 1)
        self.assertTrue(any('não identificada' in x for x in zeta[0].avisos))
        self.assertTrue(any('20/07/2026' in x for x in zeta[0].avisos), 'semana diferente da do documento')
        grupo = [i for i in itens if 'grupo inteiro' in ' '.join(i.avisos)]
        self.assertEqual({i.escola for i in grupo}, {self.alfa, self.gama}, 'uma por escola do grupo com o produto')
        planilha = [i for i in itens if i.tipo == 'observar']
        self.assertTrue(any('importação dos lotes' in x for x in planilha[0].avisos))

    def test_aplicar_as_propostas(self):
        a, _, _ = self.receber()
        for i in a.itens.exclude(escola=None).exclude(tipo='observar').filter(avisos=[]):
            alt.aplicar(i, self.adm)
        q = lambda e, p: ItemEntrega.objects.get(entrega=e, produto=p).quantidade
        self.assertEqual(q(self.e_alfa, self.alface), D('0'))
        self.assertEqual(q(self.e_alfa, self.beterraba), D('3'), 'diminuir 1 kg de 4')
        self.assertEqual(q(self.e_gama, self.beterraba), D('3'), 'entregar 3 kg substitui os 6 programados')
        self.assertEqual(q(self.e_anjos, self.alface), D('4'))
        zeta = a.itens.get(escola=None, tipo='fixar')
        with self.assertRaisesMessage(ValidationError, 'não identificou a escola'):
            alt.aplicar(zeta, self.adm)

    def test_assistente_fora_do_ar_e_documento_sem_texto(self):
        with mock.patch.object(servico, 'chamar', side_effect=servico.Indisponivel('Assistente fora do ar.')):
            a, _ = alt.registrar(self.rede, SEMANA, 'x.txt', DOCUMENTO.encode(), 'e-mail', self.adm)
            assistente.ler(a, self.adm)
        a.refresh_from_db()
        self.assertIn('fora do ar', a.leitura)
        self.assertFalse(a.itens.exists())
        b, _ = alt.registrar(self.rede, SEMANA, 'foto.jpg', b'\xff\xd8imagem', 'e-mail', self.adm)
        assistente.ler(b, self.adm)
        b.refresh_from_db()
        self.assertIn('à mão', b.leitura)

    def test_tela_le_ao_receber(self):
        self.client.force_login(self.adm)
        with mock.patch.object(servico, 'chamar', return_value=RESPOSTA):
            r = self.client.post(reverse('recibos_alteracoes'), {
                'rede': self.rede.codigo, 'semana': '2026-10-26', 'fonte': 'e-mail 21/10',
                'documento': SimpleUploadedFile('alteracao.txt', DOCUMENTO.encode())}, follow=True)
        a = r.context['a']
        self.assertTrue(a.itens.filter(origem=AlteracaoItem.ASSISTENTE).exists())


@override_settings(MEDIA_ROOT=MIDIA)
class TiposNovosTests(Base):
    def setUp(self):
        super().setUp()
        self.e = self.entrega(self.alfa, self.m['emef'], {self.alface: '10', self.beterraba: '4'})
        self.quarta = self.entrega(self.alfa, self.m['emef'], {self.alface: '6'}, data=date(2026, 10, 28))
        self.a, _ = alt.registrar(self.rede, SEMANA, 'doc.txt', b'documento qualquer', 'e-mail', self.adm)

    def propor(self, tipo, **extra):
        return alt.propor(self.a, self.adm, tipo=tipo, escola=self.alfa, modalidade=self.m['emef'],
                          texto='trecho do documento', **extra)

    def test_aumentar_diminuir_e_semana_inteira(self):
        alt.aplicar(self.propor(AlteracaoItem.AUMENTAR, produto=self.beterraba, quantidade=D('2')), self.adm)
        self.assertEqual(self.e.itens.get(produto=self.beterraba).quantidade, D('6'))
        alt.aplicar(self.propor(AlteracaoItem.DIMINUIR, produto=self.beterraba, quantidade=D('10')), self.adm)
        self.assertEqual(self.e.itens.get(produto=self.beterraba).quantidade, D('0'), 'não fica negativo')
        alt.aplicar(self.propor(AlteracaoItem.CANCELAR_PRODUTO, produto=self.alface), self.adm)
        self.assertEqual(self.quarta.itens.get(produto=self.alface).quantidade, D('0'), 'vale para a quarta também')

    def test_reduzir_todas_as_planilhas_e_aumentar_produto_novo(self):
        item = self.propor(AlteracaoItem.REDUZIR, fator=D('0.5'))
        self.assertIn('itens', item.antes)
        alt.aplicar(item, self.adm)
        self.assertEqual(sorted(ItemEntrega.objects.filter(entrega__escola=self.alfa).values_list('quantidade', flat=True)),
                         [D('2'), D('3'), D('5')])
        cebola = Produto.objects.create(nome='CEBOLA', unidade='kg')
        alt.aplicar(self.propor(AlteracaoItem.AUMENTAR, produto=cebola, quantidade=D('3')), self.adm)
        self.assertEqual(self.e.itens.get(produto=cebola).quantidade, D('3'), 'sem programação: acrescenta')

    def test_periodo(self):
        novembro = self.entrega(self.alfa, self.m['emef'], {self.alface: '9'}, data=date(2026, 11, 9))
        alt.aplicar(self.propor(AlteracaoItem.CANCELAR_ESCOLA, ate=date(2026, 11, 9)), self.adm)
        self.assertEqual(set(Entrega.objects.filter(escola=self.alfa, modalidade=self.m['emef']).values_list('status', flat=True)),
                         {Entrega.CANCELADA})
        with self.assertRaisesMessage(ValidationError, 'não pode ser antes'):
            self.propor(AlteracaoItem.CANCELAR_ESCOLA, semana=date(2026, 11, 9), ate=date(2026, 11, 2))

    def test_validacao_quantidade(self):
        with self.assertRaisesMessage(ValidationError, 'informe a quantidade'):
            self.propor(AlteracaoItem.DIMINUIR, produto=self.alface)


class LeituraDeArquivosTests(Base):
    def test_txt_eml_docx(self):
        self.assertIn('beterraba', leitura.texto('a.txt', 'Na EMEF Alfa cancelar a beterraba.'.encode('cp1252')))
        eml = (b'From: SMED <smed@exemplo>\r\nSubject: cancelamento\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n'
               b'Solicito o cancelamento da planilha de repolho para a EMEI Bem Me Quer.')
        self.assertIn('repolho', leitura.texto('m.eml', eml))
        import io, zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('word/document.xml', '<w:document><w:body><w:p><w:r><w:t>Na EMEI Beta cancelar o repolho.'
                                            '</w:t></w:r></w:p></w:body></w:document>')
        self.assertIn('repolho', leitura.texto('d.docx', buf.getvalue()))
        with self.assertRaises(leitura.SemTexto):
            leitura.texto('f.png', b'\x89PNG')


@override_settings(MEDIA_ROOT=MIDIA, ASSISTENTE_SINCRONO=True)
class AndamentoTests(Base):
    def test_estimativa_de_frases(self):
        linhas = DOCUMENTO.split('\n')
        self.assertEqual(assistente.estimar_frases(linhas), 8, '7 frases, uma com duas ordens; cabeçalhos fora')

    def test_andamento_ao_vivo(self):
        vistos = []

        def chamar(sistema, texto, esquema, **opcoes):
            opcoes['ao_progresso']('{"determinacoes":[{"linha":4},{"linha":5},{"linha":7}', 30)
            vistos.append(AlteracaoSemana.objects.get().leitura)
            return RESPOSTA

        from .models import AlteracaoSemana
        with mock.patch.object(servico, 'chamar', side_effect=chamar):
            a, _ = alt.registrar(self.rede, SEMANA, 'x.txt', DOCUMENTO.encode(), 'e-mail', self.adm)
            assistente.ler(a, self.adm)
        self.assertIn('3 de ~8 frase(s) em 30 s; faltam ~50 s', vistos[0])
        a.refresh_from_db()
        self.assertIn('propôs', a.leitura)

    def test_stream_do_modelo(self):
        linhas = [b'data: {"choices":[{"delta":{"content":"{\\"a\\":"}}]}\n', b'\n',
                  b'data: {"choices":[{"delta":{"content":"1}"}}]}\n', b'data: [DONE]\n']

        class Resposta:
            def __enter__(self): return iter(linhas)
            def __exit__(self, *a): return False

        progresso = []
        with mock.patch('urllib.request.urlopen', return_value=Resposta()):
            r = servico.chamar('s', 't', {}, ao_progresso=lambda p, s: progresso.append(p), intervalo=0)
        self.assertEqual(r, {'a': 1})
        self.assertEqual(progresso[-1], '{"a":1}')


class RegrasDoTextoTests(Base):
    def test_semana_e_grupo_lidos_da_frase(self):
        self.assertEqual(assistente.semana_escrita('Na EMEF X cancelar, para a semana do dia 20.07.2026, a cebola.'),
                         date(2026, 7, 20))
        self.assertIsNone(assistente.semana_escrita('Gravataí, 15.07.2026.'))
        self.assertEqual(assistente.grupo_do_texto('Cancelamos a Couve flor para as EMEFS na semana de 06/04'), 'EMEF')
        self.assertEqual(assistente.grupo_do_texto('pra todas as escolas do Filantrópicas I e II.'), 'FILANTROPICAS')
        self.assertEqual(assistente.grupo_do_texto('pra todas as Filantrópicas II na quantidade'), 'FILANTROPICAS_II')


@override_settings(MEDIA_ROOT=MIDIA, ASSISTENTE_SINCRONO=True)
class CorrigirProdutoTests(LeituraTests):
    def test_couve_flor_nao_vira_couve_e_correcao_ensina(self):
        couve = Produto.objects.create(nome='COUVE')
        flor = Produto.objects.create(nome='COUVE-FLOR ORGÂNICA')
        resposta = {'determinacoes': [det(8, 'entregar', 'EMEF Gama', 'EMEF', [('couve flor', 3)])]}
        a, s, _ = self.receber(resposta)
        item = a.itens.get()
        self.assertIsNone(item.produto, 'não troca Couve-flor por Couve')
        self.assertEqual((item.tipo, item.produto_lido, item.pretendido['tipo']),
                         (AlteracaoItem.OBSERVAR, 'couve flor', AlteracaoItem.FIXAR))
        alt.corrigir_produto(item, flor, self.adm)
        item.refresh_from_db()
        self.assertEqual((item.tipo, item.produto, item.quantidade), (AlteracaoItem.FIXAR, flor, D('3')))
        self.assertEqual(assistente.achar_produto(self.rede, 'Couve Flor')[0], flor, 'aprendeu para a rede')
        self.assertNotEqual(assistente.achar_produto(self.rede, 'couve')[0], flor)
        self.assertEqual(assistente.achar_produto(self.rede, 'couve')[0], couve)
