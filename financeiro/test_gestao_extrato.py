import io
import json
from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import Client

from . import extrato, gestao_extrato as gestao, importacao_extrato as importar, servicos
from .models import ExclusaoExtrato, IdentidadeExtrato, LinhaExtrato, LoteExtrato, Movimento, RegraClassificacaoExtrato
from .tests import Base

P = '/api/v1/financeiro/importacoes/'


class GestaoExtratoTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        self.csv = ('Data;Descricao;Valor\n' + f'{self.hoje};SAIDA FICTICIA;-25,50\n' + f'{self.hoje};ENTRADA FICTICIA;35,00\n').encode()
        self.lote = self.importar(self.csv)
        self.saida = self.lote.linhas_registradas.get(valor__lt=0)
        self.entrada = self.lote.linhas_registradas.get(valor__gt=0)

    def importar(self, conteudo):
        lote = importar.criar(self.banco, SimpleUploadedFile('FICTICIO.csv', conteudo), self.admin)
        if not lote.confirmado_em:
            config = {**lote.configuracao, 'conferencia_conta': 'Conta fictícia conferida', 'saldo_tipo': 'indisponivel',
                      'saldo_indisponivel_motivo': 'Documento sintético sem saldo', 'confirmar_sem_saldo': True}
            lote = importar.revisar(lote, config, self.admin)
            if not lote.resumo['pode_confirmar']:
                # Keep the native balance-review option used by the existing wizard tests.
                self.fail(lote.resumo['pendencias'])
            lote, _ = importar.confirmar(lote, lote.revisao, self.admin)
        return lote

    def post(self, caminho, dados):
        return self.client.post(caminho, json.dumps(dados), content_type='application/json')

    def prever(self, **selecao):
        return gestao.prever(self.lote, self.banco, {'modo': 'todas', **selecao}, self.admin)

    def excluir(self, plano, **dados):
        return gestao.excluir({'token': plano['token'], **dados}, self.admin)

    def test_exclusao_integral_preserva_origem_historico_saldos_e_reenvio(self):
        antes = servicos.saldo_da_conta(self.banco)
        plano = self.prever()
        self.assertEqual(plano['quantidade'], 2)
        self.assertEqual(plano['entradas'], '35.00')
        self.assertEqual(plano['saidas'], '25.50')
        resultado = self.excluir(plano)
        self.assertEqual(resultado['quantidade'], 2)
        self.assertEqual(gestao.ativas().count(), 0)
        self.assertEqual(LinhaExtrato.objects.count(), 2)
        self.assertEqual(servicos.saldo_da_conta(self.banco), antes)
        self.assertEqual(gestao.resumo_lote(self.lote)['estado'], 'Excluído')
        self.assertTrue(self.excluir(plano)['repetida'])
        self.assertEqual(ExclusaoExtrato.objects.count(), 1)
        self.saida.refresh_from_db()
        self.assertEqual(self.saida.history.first().history_user_id, self.admin.pk)
        self.assertEqual(extrato.dados_originais(self.saida)['valor'], Decimal('-25.50'))
        with connection.cursor() as cursor:
            self.assertEqual(cursor.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            self.assertFalse(cursor.execute('PRAGMA foreign_key_check').fetchall())

    def test_parcial_preserva_demais_e_outro_lote(self):
        outro = self.importar(f'Data;Descricao;Valor\n{self.hoje};OUTRO;-123,45\n'.encode())
        self.excluir(self.prever(modo='selecionadas', linhas=[self.saida.pk]))
        self.assertEqual(gestao.ativas().count(), 2)
        self.assertEqual(outro.linhas_registradas.filter(excluida_em__isnull=True).count(), 1)
        with self.assertRaises(ValidationError):
            self.prever(modo='selecionadas', linhas=[outro.linhas_registradas.get().pk])

    def test_integral_independe_da_pagina(self):
        for i in range(65):
            LinhaExtrato.objects.create(conta=self.banco, importacao=self.lote, data=self.hoje,
                descricao='FICTICIA '+str(i), valor=1, id_externo='volume-'+str(i))
        self.assertEqual(self.prever()['quantidade'], 67)
        self.excluir(self.prever())
        self.assertEqual(gestao.ativas().count(), 0)

    def test_vinculada_bloqueia_e_apenas_elegiveis_exige_confirmacao(self):
        movimento = self.lancar(valor='25.50')
        extrato.conciliar(self.saida, movimento, self.admin)
        plano = self.prever()
        self.assertEqual(len(plano['bloqueadas']), 1)
        with self.assertRaises(ValidationError):
            self.excluir(plano)
        self.excluir(plano, somente_elegiveis=True)
        self.saida.refresh_from_db(); movimento.refresh_from_db()
        self.assertIsNone(self.saida.excluida_em)
        self.assertTrue(movimento.pago())
        self.assertEqual(self.saida.movimento_id, movimento.pk)

    def test_desconciliacao_independente_explica_saldo_preserva_lancamento(self):
        movimento = self.lancar(valor='25.50')
        extrato.conciliar(self.saida, movimento, self.admin)
        plano = gestao.prever_desconciliacao(self.saida, self.admin)
        self.assertEqual(plano['saldos'][0]['depois'], '1000.00')
        gestao.desconciliar(self.saida, {'token': plano['token']}, self.admin)
        self.excluir(self.prever())
        movimento.refresh_from_db()
        self.assertFalse(movimento.cancelado)
        self.assertFalse(movimento.pago())
        self.assertEqual(servicos.saldo_da_conta(self.banco), Decimal('1000'))

    def test_banco_estorna_cancela_e_reimporta_novo_registro_conciliavel(self):
        extrato.criar_lancamento(self.saida, self.admin, self.energia)
        movimento = self.saida.movimento
        plano = gestao.prever_desconciliacao(self.saida, self.admin)
        gestao.desconciliar(self.saida, {'token': plano['token']}, self.admin)
        self.excluir(self.prever(modo='selecionadas', linhas=[self.saida.pk]))
        novo = importar.criar(self.banco, SimpleUploadedFile('FICTICIO.csv', self.csv), self.admin)
        self.assertNotEqual(novo.pk, self.lote.pk)
        config = {**self.lote.configuracao, 'decisoes': {
            str(r['numero']): {'duplicidade': 'existente', 'linha_id': self.saida.pk if Decimal(r['valor']) < 0 else self.entrada.pk,
                              'motivo': 'Reimportação fictícia conferida'} for r in novo.linhas if r['classe'] == 'movimento'}}
        novo = importar.revisar(novo, config, self.admin)
        self.assertTrue(novo.resumo['pode_confirmar'], novo.resumo)
        novo, _ = importar.confirmar(novo, novo.revisao, self.admin)
        nova = LinhaExtrato.objects.get(reimportada_de=self.saida)
        self.assertEqual(nova.importacao_id, novo.pk)
        self.saida.refresh_from_db()
        self.assertIsNotNone(self.saida.excluida_em)
        extrato.criar_lancamento(nova, self.admin, self.energia)
        movimento.refresh_from_db()
        self.assertTrue(movimento.cancelado)
        self.assertNotEqual(nova.movimento_id, movimento.pk)
        self.assertEqual(importar.criar(self.banco, SimpleUploadedFile('FICTICIO.csv', self.csv), self.admin).pk, novo.pk)
        self.assertEqual(gestao.ativas().count(), 2)

    def test_retirada_impede_acoes_e_reimportacao_legada_sem_conferencia(self):
        self.excluir(self.prever())
        self.saida.refresh_from_db()
        with self.assertRaises(ValidationError):
            extrato.criar_lancamento(self.saida, self.admin, self.energia)
        with self.assertRaises(ValidationError):
            extrato.importar(self.banco, 'FICTICIO.csv', self.csv)

    def test_mudanca_na_linha_invalida_selecao(self):
        plano = self.prever()
        extrato.ignorar(self.saida, True, self.admin)
        with self.assertRaises(ValidationError):
            self.excluir(plano)
        self.assertEqual(ExclusaoExtrato.objects.count(), 0)
        self.assertEqual(gestao.ativas().count(), 2)

    def test_mudanca_na_dependencia_invalida_selecao(self):
        plano = self.prever()
        extrato.criar_lancamento(self.saida, self.admin, self.energia)
        with self.assertRaises(ValidationError):
            self.excluir(plano)
        self.assertEqual(gestao.ativas().count(), 2)

    def test_falha_parcial_reverte_linhas_e_recibo(self):
        plano = self.prever()
        original = LinhaExtrato.save
        chamadas = 0
        def falhar(linha, *args, **kwargs):
            nonlocal chamadas
            chamadas += 1
            if chamadas == 2:
                raise RuntimeError('Falha fictícia')
            return original(linha, *args, **kwargs)
        with patch.object(LinhaExtrato, 'save', falhar), self.assertRaises(RuntimeError):
            self.excluir(plano)
        self.assertEqual(gestao.ativas().count(), 2)
        self.assertEqual(ExclusaoExtrato.objects.count(), 0)

    def test_permissoes_csrf_e_token_de_outro_operador(self):
        plano = self.prever()
        with self.assertRaises(ValidationError):
            gestao.excluir({'token': plano['token']}, self.direcao)
        self.client.force_login(self.operador)
        self.assertEqual(self.post(P+'prever/?lote='+str(self.lote.pk), {'modo': 'todas'}).status_code, 403)
        protegido = Client(enforce_csrf_checks=True); protegido.force_login(self.admin)
        self.assertEqual(protegido.post(P+'excluir/', json.dumps({'token': plano['token']}), content_type='application/json').status_code, 403)

    def test_vinculo_escopo_conta_e_mudanca_movimento(self):
        errado = self.lancar(valor='25.50', conta=self.caixa)
        self.assertNotIn(errado, extrato.sugestoes(self.saida))
        with self.assertRaises(ValidationError):
            extrato.conciliar(self.saida, errado, self.admin)
        certo = self.lancar(valor='25.50', conta=self.banco)
        versao = servicos.versao(certo)
        servicos.editar(certo, self.admin, {'descricao': 'Outra descrição'})
        with self.assertRaises(ValidationError):
            extrato.conciliar(self.saida, certo, self.admin, versao_movimento=versao)

    def test_regra_e_troca_categoria_na_criacao(self):
        RegraClassificacaoExtrato.objects.create(conta=self.banco, padrao='saida ficticia', categoria=self.energia, criada_por=self.admin)
        sugestao = gestao.classificacao(self.saida, [])
        self.assertEqual(sugestao['categorias'][0]['id'], self.energia.pk)
        self.assertIn('Regra cadastrada', sugestao['explicacao'])
        movimento = extrato.criar_lancamento(self.saida, self.admin, self.repasses)
        self.assertEqual(movimento.categoria_id, self.repasses.pk)

    def test_historico_confirmado_varias_opcoes_e_generico_sem_categoria(self):
        for categoria in [self.energia, self.energia, self.repasses, self.repasses]:
            linha = LinhaExtrato.objects.create(conta=self.banco, data=self.hoje, descricao='TARIFA FICTICIA RECORRENTE', valor=-7,
                                               id_externo='historico-'+str(LinhaExtrato.objects.count()))
            extrato.criar_lancamento(linha, self.admin, categoria)
        self.saida.descricao = 'TARIFA FICTICIA RECORRENTE'
        self.assertEqual(len(gestao.classificacao(self.saida, [])['categorias']), 2)
        self.saida.descricao = 'Pagamento de títulos'
        self.assertEqual(gestao.classificacao(self.saida, [])['categorias'], [])
        self.assertEqual(gestao.classificacao(self.saida, [self.lancar()])['categorias'], [])

    def test_api_resumo_paginas_e_historico(self):
        self.assertEqual(self.client.get(P).status_code, 200)
        self.assertEqual(self.client.get(P+'linhas/?lote='+str(self.lote.pk)).json()['total'], 2)
        self.assertEqual(self.client.get(P+'classificacao/', {'linha': [self.saida.pk]}).status_code, 200)
        self.excluir(self.prever())
        self.assertEqual(len(self.client.get(P+'linhas/?lote='+str(self.lote.pk)).json()['historico']), 1)

    def test_ofx_reimportacao_preserva_alias_e_lote_anterior(self):
        from .tests import ExtratoTests
        source = ExtratoTests.ofx(self)
        lote = importar.criar(self.banco, SimpleUploadedFile('FICTICIO.ofx', source), self.admin)
        lote = importar.revisar(lote, {**lote.configuracao, 'conferencia_conta': 'Conta fictícia conferida'}, self.admin)
        lote, _ = importar.confirmar(lote, lote.revisao, self.admin)
        antigas = list(lote.linhas_registradas.all())
        plano = gestao.prever(lote, self.banco, {'modo': 'todas'}, self.admin)
        self.excluir(plano)
        novo = importar.criar(self.banco, SimpleUploadedFile('FICTICIO.ofx', source), self.admin)
        self.assertFalse(novo.resumo['pode_confirmar'])
        decisoes = {}
        for r in novo.linhas:
            if r.get('candidatos'):
                decisoes[str(r['numero'])] = {'duplicidade': 'existente', 'linha_id': r['candidatos'][0]['id'], 'motivo': 'Retirada e reimportação fictícia conferida'}
        novo = importar.revisar(novo, {**novo.configuracao, 'conferencia_conta': 'Conta fictícia conferida', 'decisoes': decisoes}, self.admin)
        self.assertTrue(novo.resumo['pode_confirmar'], novo.resumo)
        novo, _ = importar.confirmar(novo, novo.revisao, self.admin)
        self.assertEqual(novo.linhas_registradas.count(), len(antigas))
        self.assertEqual(gestao.resumo_lote(lote)['estado'], 'Excluído')
        for linha in novo.linhas_registradas.all():
            self.assertEqual(IdentidadeExtrato.objects.get(conta=self.banco, identificador=linha.id_externo).linha_id, linha.pk)
            self.assertIsNotNone(linha.reimportada_de_id)
        self.assertEqual(importar.criar(self.banco, SimpleUploadedFile('FICTICIO.ofx', source), self.admin).pk, novo.pk)


from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from django.contrib.auth.models import User
from django.db import connections
from django.test import TransactionTestCase
from django.utils import timezone
from .models import Categoria, Conta


class GestaoConcorrenciaTests(TransactionTestCase):
    def setUp(self):
        self.assertNotIn('memory', str(connection.settings_dict['NAME']))
        self.usuario = User.objects.create_user('gestor-concorrente-ficticio', is_superuser=True, is_staff=True)
        self.conta = Conta.objects.create(nome='CONTA FICTÍCIA CONCORRÊNCIA')
        self.linha = LinhaExtrato.objects.create(conta=self.conta, data=timezone.localdate(), descricao='CONCORRÊNCIA FICTÍCIA', valor=-10, id_externo='ficticio-1')
        self.clientes = [Client(), Client()]
        for cliente in self.clientes:
            cliente.force_login(self.usuario)

    def correr(self, requisicoes):
        barreira = Barrier(2)
        def enviar(i):
            try:
                barreira.wait(timeout=20)
                url, dados, formato = requisicoes[i]
                if formato == 'json':
                    return self.clientes[i].post(url, json.dumps(dados), content_type='application/json').status_code
                return self.clientes[i].post(url, dados).status_code
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as executor:
            return list(executor.map(enviar, range(2)))

    def test_mesma_confirmacao_simultanea_recupera_um_recibo(self):
        plano = gestao.prever(None, self.conta, {'modo': 'todas'}, self.usuario)
        pedido = (P+'excluir/', {'token': plano['token']}, 'json')
        self.assertEqual(self.correr([pedido, pedido]), [200, 200])
        self.assertEqual(ExclusaoExtrato.objects.count(), 1)
        self.assertEqual(self.linha.history.count(), 2)

    def test_exclusao_e_conciliacao_preservam_consistencia(self):
        plano = gestao.prever(None, self.conta, {'modo': 'todas'}, self.usuario)
        movimento = servicos.lancar(Movimento(tipo='despesa', descricao='CANDIDATO FICTÍCIO', categoria=Categoria.objects.get(chave='energia'), valor=Decimal('10'), data=timezone.localdate()), self.usuario)[0]
        pedidos = [(P+'excluir/', {'token': plano['token']}, 'json'),
                   ('/api/v1/financeiro/extrato/'+str(self.linha.pk)+'/conciliar/',
                    {'movimento': movimento.pk, 'versao_linha': extrato.versao_linha(self.linha)}, 'form')]
        self.assertEqual(sorted(self.correr(pedidos)), [200, 422])
        self.linha.refresh_from_db(); movimento.refresh_from_db()
        self.assertFalse(self.linha.excluida_em and self.linha.movimento_id)
        self.assertEqual(movimento.pago(), bool(self.linha.movimento_id))
