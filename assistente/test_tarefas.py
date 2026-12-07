"""Assistente nos módulos: endpoint único, atendimento, atas e resumos. O modelo é sempre simulado."""
import json
from datetime import date, time, timedelta
from unittest import mock

from django.test import override_settings
from django.utils import timezone

from assembleias.models import Encontro, ItemPauta, Presenca
from assembleias.tests import Base as BaseAssembleias
from atendimento.tests import Base as BaseAtendimento
from gerencial import resumo

from . import servico
from .models import Sugestao

URL = '/api/v1/assistente/'


def post(client, dados):
    return client.post(URL, json.dumps(dados), content_type='application/json')


@override_settings(ASSISTENTE_SINCRONO=True)
class AtendimentoTests(BaseAtendimento):
    def pedir(self, usuario, dados, resposta):
        self.client.force_login(usuario)
        with mock.patch.object(servico, 'chamar', return_value=resposta) as chamar:
            r = post(self.client, dados)
        self.assertEqual(r.status_code, 200, r.content)
        r = post(self.client, {'id': r.json()['id']})
        return r.json(), chamar

    def test_cooperado_abre_com_as_proprias_palavras(self):
        r, chamar = self.pedir(self.ana.user, {'tarefa': 'atendimento.abrir',
                                               'texto': 'o trator nao veio na terca preciso gradear o aipim'},
                               {'categoria': 'trator', 'assunto': 'Trator não veio na terça',
                                'descricao': 'O trator não veio na terça. Preciso gradear a área do aipim.',
                                'prioridade': 'alta'})
        self.assertEqual(r['status'], 'pronta')
        self.assertEqual(r['saida']['campos'], {'categoria': 'trator', 'assunto': 'Trator não veio na terça',
                                                'texto': 'O trator não veio na terça. Preciso gradear a área do aipim.',
                                                'prioridade': 'alta'})
        self.assertIn('COOPEMA', chamar.call_args[0][0])

    def test_opcao_invalida_vira_padrao(self):
        r, _ = self.pedir(self.ana.user, {'tarefa': 'atendimento.abrir', 'texto': 'quero saber da minha cota'},
                          {'categoria': 'xyz', 'assunto': 'Cota', 'descricao': 'Quero saber da cota.',
                           'prioridade': 'altissima'})
        self.assertEqual((r['saida']['campos']['categoria'], r['saida']['campos']['prioridade']), ('outro', 'normal'))

    def test_rascunho_de_resposta_le_a_conversa_e_sugere_situacao(self):
        s = self.abrir()
        r, chamar = self.pedir(self.direcao, {'tarefa': 'atendimento.responder', 'texto': 'vamos na quinta',
                                              'params': {'solicitacao': s.pk}},
                               {'resposta': 'Ana, vamos levar a roçadeira na quinta.', 'situacao': 'aprovada'})
        self.assertEqual(r['saida']['campos'], {'texto': 'Ana, vamos levar a roçadeira na quinta.',
                                                'status': 'aprovada'})
        self.assertTrue(r['saida']['avisos'])
        entrada = chamar.call_args[0][1]
        self.assertIn('vamos na quinta', entrada)
        self.assertIn('Preciso na sexta.', entrada, 'a conversa vai junto')

    def test_cooperado_nao_pede_rascunho_de_resposta(self):
        s = self.abrir()
        self.client.force_login(self.ana.user)
        r = post(self.client, {'tarefa': 'atendimento.responder', 'texto': 'responda', 'params': {'solicitacao': s.pk}})
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Sugestao.objects.exists())

    def test_aviso(self):
        amanha = timezone.localdate() + timedelta(days=1)
        r, _ = self.pedir(self.direcao, {'tarefa': 'atendimento.aviso', 'texto': 'reunião amanhã 19h no galpão'},
                          {'tipo': 'convocacao', 'titulo': 'Reunião no galpão', 'texto': 'Convidamos...',
                           'quando': f'{amanha}T19:00', 'local': 'Galpão'})
        self.assertEqual(r['saida']['campos']['evento_em'], f'{amanha}T19:00')
        self.assertEqual(r['saida']['avisos'], [])

    def test_so_ve_os_proprios_pedidos(self):
        r, _ = self.pedir(self.ana.user, {'tarefa': 'atendimento.abrir', 'texto': 'quero saber da minha cota'},
                          {'categoria': 'financeiro', 'assunto': 'Cota', 'descricao': 'x', 'prioridade': 'normal'})
        self.client.force_login(self.beto.user)
        self.assertEqual(post(self.client, {'id': r['id']}).status_code, 404)

    def test_texto_curto_e_tarefa_desconhecida(self):
        self.client.force_login(self.ana.user)
        self.assertEqual(post(self.client, {'tarefa': 'atendimento.abrir', 'texto': 'oi'}).status_code, 422)
        self.assertEqual(post(self.client, {'tarefa': 'nada', 'texto': 'texto comprido'}).status_code, 422)

    def test_modelo_fora_do_ar_vira_erro_legivel(self):
        self.client.force_login(self.ana.user)
        with mock.patch.object(servico, 'chamar', side_effect=servico.Indisponivel('Assistente fora do ar (URLError).')):
            r = post(self.client, {'tarefa': 'atendimento.abrir', 'texto': 'preciso de visita técnica'})
        r = post(self.client, {'id': r.json()['id']}).json()
        self.assertEqual((r['status'], r['erro']), ('erro', 'Assistente fora do ar (URLError).'))

    def test_telas_anunciam_o_assistente(self):
        self.client.force_login(self.ana.user)
        r = self.client.get('/api/v1/atendimento/minhas-solicitacoes/').json()
        self.assertEqual([(a['tarefa'], a['alvo'], a['modo']) for a in r['assistente']],
                         [('atendimento.abrir', 'Abrir solicitação', 'preencher')])
        self.assertIn('Abrir solicitação', [a['titulo'] for a in r['acoes']], 'o alvo existe na tela')
        s = self.abrir()
        self.client.force_login(self.direcao)
        r = self.client.get(f'/api/v1/atendimento/atendimento/{s.pk}/').json()
        self.assertEqual(r['assistente'][0]['params'], {'solicitacao': s.pk})
        self.assertIn('Responder solicitação', [a['titulo'] for a in r['acoes']])
        r = self.client.get('/api/v1/atendimento/atendimento/avisos/novo/').json()
        self.assertIn('Publicar aviso no portal', [a['titulo'] for a in r['acoes']])
        self.assertEqual(r['assistente'][0]['alvo'], 'Publicar aviso no portal')


@override_settings(ASSISTENTE_SINCRONO=True)
class AtaTests(BaseAssembleias):
    def setUp(self):
        super().setUp()
        self.encontro = Encontro.objects.create(tipo=Encontro.AGO, data=self.hoje, criado_por=self.admin)
        self.contas = ItemPauta.objects.create(encontro=self.encontro, ordem=1, titulo='Prestação de contas de 2025')
        self.fates = ItemPauta.objects.create(encontro=self.encontro, ordem=2, titulo='Uso do FATES')
        for c in self.cooperados[:10]:
            Presenca.objects.create(encontro=self.encontro, cooperado=c, nome=c.nome, presente=True)

    def resposta(self, **mais):
        return {'itens': [{'item': self.contas.pk, 'discussao': 'O tesoureiro apresentou as contas.',
                           'deliberacao': 'Aprovadas por unanimidade.', 'favor': 10, 'contra': 0, 'abstencoes': 0}],
                'presidente_mesa': 'Malcon', 'secretario_mesa': 'Claudio', 'hora_fim': '21:15',
                'fora_da_pauta': ['Festa de fim de ano'], **mais}

    def pedir(self, resposta):
        self.client.force_login(self.direcao)
        with mock.patch.object(servico, 'chamar', return_value=resposta) as chamar:
            r = post(self.client, {'tarefa': 'assembleias.anotacoes', 'texto': 'anotações da reunião ' * 3,
                                   'params': {'encontro': self.encontro.pk}})
        self.assertEqual(r.status_code, 200, r.content)
        return post(self.client, {'id': r.json()['id']}).json(), chamar

    def test_previa_e_aplicar(self):
        r, chamar = self.pedir(self.resposta())
        self.assertIn('Prestação de contas de 2025', chamar.call_args[0][0])
        self.assertIn(f'item {self.contas.pk}', chamar.call_args[0][0])
        saida = r['saida']
        self.assertEqual([p['titulo'] for p in saida['previa']],
                         ['Prestação de contas de 2025', 'Mesa e encerramento', 'Fora da pauta (não será gravado)'])
        self.assertTrue(any('Uso do FATES' in a for a in saida['avisos']), 'avisa o item sem anotação')
        self.contas.refresh_from_db()
        self.assertEqual(self.contas.discussao, '', 'nada é gravado antes de aplicar')
        r = post(self.client, {'id': r['id'], 'aplicar': True})
        self.assertEqual(r.status_code, 200, r.content)
        self.contas.refresh_from_db()
        self.encontro.refresh_from_db()
        self.assertEqual((self.contas.deliberacao, self.contas.favor, self.contas.contra), ('Aprovadas por unanimidade.', 10, 0))
        self.assertEqual((self.encontro.presidente_mesa, self.encontro.hora_fim), ('Malcon', time(21, 15)))
        self.assertEqual(self.contas.history.first().history_change_reason, 'anotações lidas pelo assistente')
        self.assertEqual(post(self.client, {'id': r.json().get('id') or Sugestao.objects.get().pk,
                                            'aplicar': True}).status_code, 422, 'não aplica duas vezes')

    def test_item_inventado_e_votos_demais(self):
        resposta = self.resposta()
        resposta['itens'][0]['favor'] = 15
        resposta['itens'].append({'item': 999999, 'discussao': 'x', 'deliberacao': None, 'favor': None,
                                  'contra': None, 'abstencoes': None})
        r, _ = self.pedir(resposta)
        self.assertEqual([i['item'] for i in r['saida']['itens']], [self.contas.pk])
        self.assertTrue(any('15 votos para 10 presentes' in a for a in r['saida']['avisos']))

    def test_sem_pauta_nao_pede(self):
        self.encontro.pauta.all().delete()
        self.client.force_login(self.direcao)
        r = post(self.client, {'tarefa': 'assembleias.anotacoes', 'texto': 'anotações da reunião ' * 3,
                               'params': {'encontro': self.encontro.pk}})
        self.assertEqual(r.status_code, 422)

    def test_ata_assinada_nao_aplica(self):
        r, _ = self.pedir(self.resposta())
        Encontro.objects.filter(pk=self.encontro.pk).update(status=Encontro.ASSINADA)
        self.assertEqual(post(self.client, {'id': r['id'], 'aplicar': True}).status_code, 422)
        self.contas.refresh_from_db()
        self.assertEqual(self.contas.discussao, '')

    def test_tela_do_encontro_anuncia_o_assistente(self):
        self.client.force_login(self.direcao)
        r = self.client.get(f'/api/v1/assembleias/assembleias/{self.encontro.pk}/').json()
        self.assertEqual([(a['tarefa'], a['modo']) for a in r['assistente']], [('assembleias.anotacoes', 'aplicar')])


@override_settings(ASSISTENTE_SINCRONO=True)
class ResumoTests(BaseAtendimento):
    def test_fatos_sao_exatos_e_o_texto_vem_do_modelo(self):
        self.abrir()
        dados = resumo.fatos('diario', timezone.localdate() + timedelta(days=1))
        movimento = dados['secoes'][0]['linhas']
        self.assertIn('1 solicitação nova de cooperados no atendimento.', movimento)
        with mock.patch.object(servico, 'chamar', return_value={'texto': 'Ontem chegou uma solicitação nova.',
                                                                 'atencao': ['Responder a solicitação.']}) as chamar:
            s = resumo.gerar('diario', hoje=timezone.localdate() + timedelta(days=1))
        self.assertEqual(s.status, Sugestao.PRONTA)
        self.assertIn('1 solicitação nova', chamar.call_args[0][1])
        u = resumo.ultimo('diario')
        self.assertEqual((u['texto'], u['atencao'], u['gerando']), ('Ontem chegou uma solicitação nova.',
                                                                   ['Responder a solicitação.'], False))
        self.assertTrue(u['fatos'])

    def test_semanal_olha_a_semana_anterior(self):
        segunda = date(2026, 12, 7)
        (ini, fim), (a_ini, a_fim) = resumo._periodo('semanal', segunda)
        self.assertEqual((ini, fim, a_ini, a_fim), (date(2026, 11, 30), date(2026, 12, 6), segunda, date(2026, 12, 13)))

    def test_modelo_fora_mantem_o_ultimo_texto_e_mostra_os_fatos(self):
        with mock.patch.object(servico, 'chamar', return_value={'texto': 'Texto anterior do resumo.', 'atencao': []}):
            resumo.gerar('diario')
        with mock.patch.object(servico, 'chamar', side_effect=servico.Indisponivel('Assistente fora do ar (URLError).')):
            resumo.gerar('diario')
        u = resumo.ultimo('diario')
        self.assertEqual((u['texto'], u['erro']), ('Texto anterior do resumo.', 'Assistente fora do ar (URLError).'))

    def test_so_quem_ve_os_numeros_ve_o_resumo(self):
        with mock.patch.object(servico, 'chamar', return_value={'texto': 'Resumo de teste do dia.', 'atencao': []}):
            resumo.gerar('diario')
        self.client.force_login(self.direcao)
        r = self.client.get('/api/v1/gestao/').json()
        self.assertEqual(r['resumos'][0]['texto'], 'Resumo de teste do dia.')
        self.client.force_login(self.ana.user)
        self.assertNotEqual(self.client.get('/api/v1/gestao/').status_code, 200)

    def test_botao_gerar_e_comando(self):
        from django.core.management import call_command
        self.client.force_login(self.direcao)
        with mock.patch.object(servico, 'chamar', return_value={'texto': 'Resumo pelo botão da tela.', 'atencao': []}):
            r = self.client.post('/api/v1/gestao/resumo/gerar/', json.dumps({'tipo': 'semanal'}),
                                 content_type='application/json')
            self.assertEqual(r.status_code, 200, r.content)
            call_command('resumo_ia', '--tipo', 'diario', stdout=open('/dev/null', 'w'))
        self.assertEqual(set(Sugestao.objects.values_list('tarefa', flat=True)), {resumo.SEMANAL, resumo.DIARIO})


class ChamarTests(BaseAtendimento):
    """A gramática do llama.cpp às vezes trava no meio do texto: repete uma vez sem ela."""

    def resposta(self, conteudo, fim='stop'):
        import io
        corpo = json.dumps({'choices': [{'message': {'content': conteudo}, 'finish_reason': fim}]}).encode()
        return mock.MagicMock(__enter__=lambda s: io.BytesIO(corpo), __exit__=lambda *a: False)

    def test_sem_gramatica_primeiro(self):
        esquema = {'type': 'object', 'required': ['texto'], 'properties': {'texto': {'type': 'string'}}}
        with mock.patch('urllib.request.urlopen', side_effect=[self.resposta('Claro!\n```json\n{"texto": "ação"}\n```')]) as urlopen:
            self.assertEqual(servico.chamar('sistema', 'texto', esquema), {'texto': 'ação'})
        self.assertEqual(urlopen.call_count, 1)
        primeiro = json.loads(urlopen.call_args_list[0][0][0].data)
        self.assertNotIn('response_format', primeiro)
        self.assertIn('JSON Schema', primeiro['messages'][0]['content'])

    def test_fora_do_formato_repete_com_gramatica(self):
        esquema = {'type': 'object', 'required': ['cor'], 'properties': {'cor': {'enum': ['azul', 'verde']}}}
        with mock.patch('urllib.request.urlopen', side_effect=[self.resposta('{"cor": "roxo"}'),
                                                               self.resposta('{"cor": "azul"}')]) as urlopen:
            self.assertEqual(servico.chamar('s', 't', esquema), {'cor': 'azul'})
        self.assertIn('response_format', json.loads(urlopen.call_args_list[1][0][0].data))

    def test_as_duas_fora_do_formato_e_erro(self):
        esquema = {'type': 'object', 'required': ['texto'], 'properties': {'texto': {'type': 'string'}}}
        with mock.patch('urllib.request.urlopen', side_effect=[self.resposta('{"outro": 1}'),
                                                               self.resposta('{"texto": "corta', 'length')]):
            with self.assertRaises(servico.Indisponivel):
                servico.chamar('sistema', 'texto', esquema)

    def test_conferir(self):
        esquema = {'type': 'object', 'required': ['a', 'v'], 'properties': {
            'a': {'type': 'array', 'maxItems': 2, 'items': {'type': 'string'}},
            'v': {'type': ['integer', 'null'], 'minimum': 0},
            'q': {'type': ['string', 'null'], 'pattern': '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'}}}
        servico.conferir(esquema, {'a': ['x'], 'v': None, 'q': '2026-12-07'})
        for ruim in ({'a': ['x'], 'v': -1}, {'a': ['x', 'y', 'z'], 'v': 1}, {'a': [1], 'v': 1}, {'a': [], 'v': True},
                     {'a': [], 'v': 1, 'q': 'sexta'}, {'a': []}):
            with self.assertRaises(ValueError, msg=ruim):
                servico.conferir(esquema, ruim)


class AvisoDataTests(BaseAtendimento):
    def test_dia_da_semana_corrige_a_conta_do_modelo(self):
        from atendimento.assistente import _converter_aviso
        hoje = timezone.localdate()
        sexta = next(hoje + timedelta(days=i) for i in range(1, 8) if (hoje + timedelta(days=i)).weekday() == 4)
        errado = (sexta + timedelta(days=1)).isoformat() + 'T19:00'
        r = _converter_aviso({'tipo': 'convocacao', 'titulo': 'x', 'texto': 'y', 'quando': errado, 'local': None},
                             'reunião sexta 19h no galpão')
        self.assertEqual(r['campos']['evento_em'], sexta.isoformat() + 'T19:00')
        self.assertIn('Data ajustada', r['avisos'][0])
        r = _converter_aviso({'tipo': 'convocacao', 'titulo': 'x', 'texto': 'y', 'quando': errado, 'local': None},
                             'reunião sexta dia 25/12 às 19h')
        self.assertEqual(r['campos']['evento_em'], errado, 'com data escrita, não mexe; só avisa')
        self.assertIn('Confira a data', r['avisos'][0])
