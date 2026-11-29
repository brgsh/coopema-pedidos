from datetime import timedelta
from unittest import mock

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from assistente import servico
from assistente.models import Sugestao
from pedidos.offline_testutils import login_offline

from . import assistente
from .models import Aplicacao, Ciclo
from .tests import Base


def resposta_aplicacao(hoje):
    return {'acao': 'aplicacao', 'plantio': None, 'operacao': None, 'ocorrencia': None, 'colheita': None,
            'aplicacao': {'data': hoje.isoformat(), 'tipo': 'alternativo', 'produto': 'Calda bordalesa',
                          'principio_ativo': None, 'dose': '300 mL em 20 L', 'area': 0.5, 'alvo': 'míldio',
                          'carencia': None, 'receituario': None, 'aplicador': 'Ana', 'observacoes': None}}


class ConverterTests(Base):
    def test_campos_com_nomes_do_formulario(self):
        r = assistente.converter(resposta_aplicacao(self.hoje), ['aplicacao', 'operacao', 'ocorrencia'], self.hoje)
        self.assertEqual(r['acao'], 'aplicacao')
        self.assertEqual(r['campos'], {'aplicacao-data': self.hoje.isoformat(), 'aplicacao-tipo': 'alternativo',
                                       'aplicacao-produto': 'Calda bordalesa', 'aplicacao-dose': '300 mL em 20 L',
                                       'aplicacao-area': '0,5', 'aplicacao-alvo': 'míldio',
                                       'aplicacao-aplicador': 'Ana'})
        self.assertEqual(r['avisos'], [])

    def test_descarta_opcao_invalida_e_corrige_data_futura(self):
        amanha = (self.hoje + timedelta(days=1)).isoformat()
        r = assistente.converter({'acao': 'ocorrencia', 'ocorrencia': {'data': amanha, 'tipo': 'meteoro',
                                  'descricao': 'pulgão na couve', 'intensidade': 'alta', 'observacoes': None}},
                                 ['aplicacao', 'operacao', 'ocorrencia'], self.hoje)
        self.assertNotIn('ocorrencia-tipo', r['campos'])
        self.assertEqual(r['campos']['ocorrencia-data'], self.hoje.isoformat())
        self.assertEqual(r['campos']['ocorrencia-intensidade'], 'alta')
        self.assertTrue(r['avisos'])

    def test_agrotoxico_sem_receituario_avisa(self):
        saida = resposta_aplicacao(self.hoje)
        saida['aplicacao']['tipo'] = 'agrotoxico'
        r = assistente.converter(saida, ['aplicacao'], self.hoje)
        self.assertIn('receituário', r['avisos'][0])

    def test_acao_fora_das_permitidas(self):
        with self.assertRaises(servico.Indisponivel):
            assistente.converter({'acao': 'colheita', 'colheita': {'data': self.hoje.isoformat()}},
                                 ['aplicacao', 'operacao', 'ocorrencia'], self.hoje)

    def test_acoes_seguem_a_situacao_do_ciclo(self):
        planejado, _ = self.compromisso()
        self.assertEqual(assistente.acoes_permitidas(planejado), ['plantio', 'aplicacao', 'operacao', 'ocorrencia'])
        plantado = self.plantado()
        self.assertEqual(assistente.acoes_permitidas(plantado), ['aplicacao', 'operacao', 'ocorrencia', 'colheita'])
        props = assistente.esquema(assistente.acoes_permitidas(plantado))['properties']
        self.assertNotIn('plantio', props)
        self.assertNotIn('maquina', props['operacao']['properties']['tipo']['enum'])


@override_settings(ASSISTENTE_SINCRONO=True)
class TelaTests(Base):
    def setUp(self):
        super().setUp()
        self.ciclo = self.plantado()
        login_offline(self.client, self.ana.user)

    def postar(self, **dados):
        return self.client.post(reverse('caderno_interpretar'), dados)

    def test_tela_de_campo_conhece_o_endereco(self):
        tela = self.client.get(reverse('caderno_campo'))
        self.assertEqual(tela.context['estado']['interpretar'], reverse('caderno_interpretar'))

    def test_do_texto_ao_formulario_preenchido(self):
        with mock.patch.object(servico, 'chamar', return_value=resposta_aplicacao(self.hoje)) as chamar:
            r = self.postar(ciclo=self.ciclo.pk, texto='hoje passei calda bordalesa 300 mL em 20 L contra míldio')
        self.assertEqual(r.json()['status'], Sugestao.PRONTA, r.content)
        sistema, texto, esquema = chamar.call_args.args
        self.assertIn('Ana', sistema)
        self.assertIn(self.hoje.isoformat(), sistema)
        self.assertIn('calda bordalesa', texto)
        s = self.postar(id=r.json()['id']).json()
        self.assertEqual(s['acao'], 'aplicacao')
        self.assertEqual(s['campos']['aplicacao-produto'], 'Calda bordalesa')
        sug = Sugestao.objects.get()
        self.assertEqual((sug.usuario, sug.tarefa, sug.contexto), (self.ana.user, 'caderno.registro',
                                                                 {'ciclo': self.ciclo.pk}))
        self.assertFalse(Aplicacao.objects.filter(ciclo=self.ciclo).exists(), 'a sugestão não grava no caderno')

    def test_assistente_fora_do_ar(self):
        with mock.patch.object(servico, 'chamar', side_effect=servico.Indisponivel('Assistente fora do ar.')):
            r = self.postar(ciclo=self.ciclo.pk, texto='capinei a mandioca de manhã')
        s = self.postar(id=r.json()['id']).json()
        self.assertEqual(s['status'], Sugestao.ERRO)
        self.assertIn('fora do ar', s['erro'])

    def test_so_a_propria_lavoura_e_o_proprio_pedido(self):
        from cooperados.models import Propriedade
        outro, _ = self.compromisso(cooperado=self.beto, talhao=None,
                                    propriedade=Propriedade.objects.get(unidade__cooperados=self.beto))
        self.assertEqual(self.postar(ciclo=outro.pk, texto='capinei tudo hoje').status_code, 400)
        self.assertEqual(self.postar(ciclo=self.ciclo.pk, texto='oi').status_code, 400)
        with mock.patch.object(servico, 'chamar', return_value=resposta_aplicacao(self.hoje)):
            pk = self.postar(ciclo=self.ciclo.pk, texto='passei calda hoje cedo').json()['id']
        login_offline(self.client, self.beto.user)
        self.assertEqual(self.postar(id=pk).status_code, 404)

    def test_pendente_esquecido_vira_erro(self):
        s = Sugestao.objects.create(tarefa=assistente.TAREFA, usuario=self.ana.user, entrada='x')
        Sugestao.objects.filter(pk=s.pk).update(criado_em=timezone.now() - timedelta(minutes=10))
        self.assertEqual(self.postar(id=s.pk).json()['status'], Sugestao.ERRO)

    def test_lavoura_encerrada_nao_aceita(self):
        Ciclo.objects.filter(pk=self.ciclo.pk).update(status='encerrado')
        self.assertEqual(self.postar(ciclo=self.ciclo.pk, texto='colhi 10 maços hoje').status_code, 400)
