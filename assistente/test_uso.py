"""Desfecho das sugestões (usada como veio, corrigida, descartada) e a tela Uso do assistente."""
import json
from unittest import mock

from django.test import override_settings

from atendimento.tests import Base as BaseAtendimento

from . import servico
from .models import Sugestao

URL = '/api/v1/assistente/'
RESPOSTA = {'categoria': 'trator', 'assunto': 'Trator não veio', 'descricao': 'O trator não veio na terça.',
            'prioridade': 'alta'}


def post(client, dados):
    return client.post(URL, json.dumps(dados), content_type='application/json')


class CompararTests(BaseAtendimento):
    def test_ignora_espacos_maiusculas_e_checkbox(self):
        self.assertEqual(servico.comparar({'a': 'Olá  mundo', 'b': True, 'c': 'x'},
                                          {'a': 'olá mundo', 'b': 'true', 'c': 'y', 'd': 'z'}), ['c'])
        self.assertEqual(servico.comparar({'a': False}, {'a': ''}), [])


@override_settings(ASSISTENTE_SINCRONO=True)
class DesfechoTests(BaseAtendimento):
    def pedir(self):
        self.client.force_login(self.ana.user)
        with mock.patch.object(servico, 'chamar', return_value=RESPOSTA):
            r = post(self.client, {'tarefa': 'atendimento.abrir', 'texto': 'o trator nao veio na terca'})
        return Sugestao.objects.get(pk=r.json()['id'])

    def test_enviado_sem_mudar_e_aceita(self):
        s = self.pedir()
        r = post(self.client, {'id': s.pk, 'enviado': {'categoria': 'trator', 'assunto': 'Trator não veio',
                                                       'texto': 'O trator não veio na terça.', 'prioridade': 'alta'}})
        self.assertEqual(r.status_code, 200, r.content)
        s.refresh_from_db()
        self.assertEqual((s.desfecho, s.alterados), (Sugestao.ACEITA, []))

    def test_enviado_com_mudanca_e_corrigida_e_vale_o_primeiro(self):
        s = self.pedir()
        post(self.client, {'id': s.pk, 'enviado': {'categoria': 'trator', 'assunto': 'Trator não veio',
                                                   'texto': 'O trator não veio na terça.', 'prioridade': 'normal'}})
        post(self.client, {'id': s.pk, 'descartar': True})
        s.refresh_from_db()
        self.assertEqual((s.desfecho, s.alterados), (Sugestao.CORRIGIDA, ['prioridade']))

    def test_descartar(self):
        s = self.pedir()
        post(self.client, {'id': s.pk, 'descartar': True})
        s.refresh_from_db()
        self.assertEqual(s.desfecho, Sugestao.DESCARTADA)

    def test_outro_usuario_nao_marca(self):
        s = self.pedir()
        self.client.force_login(self.direcao)
        r = post(self.client, {'id': s.pk, 'descartar': True})
        self.assertEqual(r.status_code, 404)
        s.refresh_from_db()
        self.assertEqual(s.desfecho, '')

    def test_tela_de_uso(self):
        s = self.pedir()
        servico.marcar(s, Sugestao.ACEITA, ['prioridade'])
        Sugestao.objects.create(tarefa='atendimento.abrir', entrada='x', status=Sugestao.ERRO, erro='fora do ar')
        self.client.force_login(self.direcao)
        with mock.patch.object(servico, 'disponivel', return_value=True):
            r = self.client.get('/assistente/uso/?dias=7')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Atendimento — abrir solicitação')
        self.assertContains(r, 'prioridade (1)')
        self.assertContains(r, 'fora do ar')
        self.client.force_login(self.ana.user)
        self.assertEqual(self.client.get('/assistente/uso/').status_code, 403)
