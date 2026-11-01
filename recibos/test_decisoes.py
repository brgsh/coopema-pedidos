"""Decisões operacionais do gestor (01/11/2026): alface EMEFS 1 X inteiro por escola, MOLHO = UN só para ESPINAFRE e
TEMPERO VERDE da SMED Gravataí, rota 3 da Antônio Aires (EMEF e EJA) e numeração sem volta."""

import io
from datetime import date, datetime
from decimal import Decimal as D

from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.test import override_settings

from pedidos.models import Produto

from . import servicos
from . import smed_servicos as ss
from .models import (DecisaoColuna, DocumentosSemana, Entrega, Escola, ItemEntrega, Modalidade, PrecoRede, Recibo, Rota, SequenciaRecibo,
                     VinculoModalidade)
from .test_smed import OUTUBRO, planilha_smed
from .tests import MIDIA, SEMANA, Base


@override_settings(MEDIA_ROOT=MIDIA)
class AlfaceEmefsTests(Base):
    def setUp(self):
        super().setUp()
        Modalidade.objects.filter(pk=self.m['emef'].pk).update(rotulos_planilha=['EMEFS'])

    def lote(self, valores, total, grupo='EMEFS', produto='ALFACE', colunas=('1 X',)):
        conteudo = planilha_smed(grupo=grupo, produto=produto, unidade='UNIDADE', colunas=colunas,
                                 escolas=[('EMEF Alfa', valores[0]), ('EMEF Gama', valores[1])],
                                 cronograma=[(datetime(2026, 10, 26), f'ENTREGA DE {total} UNIDADES')])
        lote, _ = ss.receber_lote(self.rede, OUTUBRO, [(f'{grupo} {produto}.xlsx', conteudo)], self.adm, 'teste')
        return lote

    def test_meio_arredonda_para_cima_por_escola_sem_redistribuir(self):
        lote = self.lote(([2.5], [0.5]), 4)        # bruto 3; bancário daria 2 + 0 = 2; meio para cima: 3 + 1 = 4
        i = lote.arquivos.get()
        self.assertTrue(any('Escolha a coluna' in x for x in ss.planejar_lote(lote)['pendencias']))
        self.assertEqual(ss.aplicar_regra_alface_emefs(i, self.adm), [('2026-10-26', 'pendente', True)])
        d = i.decisoes.get()
        self.assertEqual((d.multiplicador, d.arredondamento, d.decidido_por), ('1', DecisaoColuna.INTEIRO, self.adm))
        self.assertIn('01/11/2026', d.motivo)
        ss.aplicar_lote(lote, self.adm)
        q = {it.entrega.escola.nome: (it.quantidade, it.quantidade_fonte, it.multiplicador)
             for it in ItemEntrega.objects.filter(entrega__data=date(2026, 10, 26)).select_related('entrega__escola')}
        self.assertEqual(q, {'EMEF Alfa': (D('3'), '2.5', '1'), 'EMEF Gama': (D('1'), '0.5', '1')})

    def test_fracao_comum_vai_ao_inteiro_mais_proximo(self):
        lote = self.lote(([2.4], [1.6]), 5)
        ss.aplicar_regra_alface_emefs(lote.arquivos.get(), self.adm)
        ss.aplicar_lote(lote, self.adm)
        self.assertEqual(sorted(ItemEntrega.objects.values_list('quantidade', flat=True)), [D('2'), D('2')])

    def test_idempotente_e_nao_muda_decisao_ja_tomada(self):
        lote = self.lote(([2.5], [0.5]), 4)
        i = lote.arquivos.get()
        ss.aplicar_regra_alface_emefs(i, self.adm)
        self.assertEqual(ss.aplicar_regra_alface_emefs(i, self.direcao), [('2026-10-26', 'já decidida', False)])
        self.assertEqual(i.decisoes.get().decidido_por, self.adm)

    def test_so_alface_das_emefs(self):
        Modalidade.objects.filter(pk=self.m['emei'].pk).update(rotulos_planilha=['EMEIS'])
        for grupo, produto in (('EMEIS', 'ALFACE'), ('EMEFS', 'BETERRABA')):
            lote = self.lote(([2.5], [0.5]), 4, grupo=grupo, produto=produto)
            with self.assertRaisesMessage(ValidationError, 'só para a planilha de ALFACE das EMEFS', msg=(grupo, produto)):
                ss.aplicar_regra_alface_emefs(lote.arquivos.get(), self.adm)

    def test_data_automatica_em_outra_coluna_nao_e_tocada(self):
        lote = self.lote(([1, 2], [3, 6]), 8, colunas=('1 X', '2 X'))     # 2 X fecha exatamente: automática
        i = lote.arquivos.get()
        [(dia, situacao, feito)] = ss.aplicar_regra_alface_emefs(i, self.adm)
        self.assertFalse(feito)
        self.assertIn('coluna 2 X: mantida', situacao)
        self.assertFalse(i.decisoes.exists())


class EquivalenciaMolhoTests(Base):
    def preco(self, nome, rede=None, unidade='UN'):
        produto = Produto.objects.get_or_create(nome=nome, defaults={'unidade': 'maço'})[0]
        dia = date(2026, 1, 1 + PrecoRede.objects.filter(produto=produto).count())
        return PrecoRede.objects.create(rede=rede or self.rede, produto=produto, unidade=unidade, preco=D('4.04'),
                                        inicio=dia)

    def test_so_espinafre_e_tempero_verde_da_smed(self):
        for nome in ('ESPINAFRE', 'TEMPERO VERDE'):
            p = ss.aceitar_unidade(self.preco(nome), 'MOLHO', self.direcao, 'decisão do gestor 01/11/2026')
            self.assertEqual(p.unidades_aceitas, ['MOLHO'])
            self.assertEqual(p.history.first().history_user, self.direcao)
        for nome in ('ALFACE CRESPA', 'COUVE', 'RÚCULA'):
            with self.assertRaisesMessage(ValidationError, 'não aprovada', msg=nome):
                ss.aceitar_unidade(self.preco(nome), 'MOLHO', self.direcao, 'tentativa fora do escopo aprovado')

    def test_nao_vale_para_outra_rede_nem_outro_par_de_unidades(self):
        with self.assertRaisesMessage(ValidationError, 'não aprovada'):
            ss.aceitar_unidade(self.preco('ESPINAFRE', rede=self.estadual), 'MOLHO', self.direcao, 'outra rede, sem aprovação')
        with self.assertRaisesMessage(ValidationError, 'não aprovada'):
            ss.aceitar_unidade(self.preco('ESPINAFRE'), 'MAÇO', self.direcao, 'maço não foi aprovado')
        with self.assertRaisesMessage(ValidationError, 'Quilo'):
            ss.aceitar_unidade(self.preco('ESPINAFRE'), 'KG', self.direcao, 'quilo nunca vira unidade')

    def test_equivalencia_nao_supre_preco_ausente(self):
        tempero = Produto.objects.create(nome='TEMPERO VERDE', unidade='maço')
        e = self.entrega(self.alfa, self.m['eja'], {tempero: '5'})
        ItemEntrega.objects.filter(entrega=e).update(unidade_fonte='MOLHO')
        [item] = [x for x in servicos.recibos_esperados(self.rede, SEMANA)['itens'] if x['entrega'] == e]
        self.assertTrue(any('TEMPERO VERDE: sem preço' in p for p in item['pendencias']))
        self.assertFalse(PrecoRede.objects.filter(produto=tempero).exists())


@override_settings(MEDIA_ROOT=MIDIA)
class RotaDoVinculoTests(Base):
    def setUp(self):
        super().setUp()
        self.r3 = Rota.objects.create(rede=self.rede, numero=3)
        self.eja = VinculoModalidade.objects.get(escola=self.alfa, modalidade=self.m['eja'])     # rota 2

    def test_vinculo_muda_e_so_entregas_sem_recibo_acompanham(self):
        self.publicar()
        emitida = self.entrega(self.alfa, self.m['eja'], {self.alface: '4'}, data=date(2026, 10, 19))
        DocumentosSemana.objects.create(rede=self.rede, data=date(2026, 10, 19), modalidade=self.m['eja'],
                                             empenhos='27028/2026', notas='32565541')
        [r], _ = servicos.emitir(self.rede, date(2026, 10, 19), self.adm)
        futura = self.entrega(self.alfa, self.m['eja'], {self.alface: '6'})
        manual = self.entrega(self.alfa, self.m['eja'], {self.alface: '1'}, data=date(2026, 11, 2))
        servicos.trocar_rota(manual, self.r1, 'troca pontual pedida pela escola', self.adm)
        emef = self.entrega(self.alfa, self.m['emef'], {self.alface: '9'})
        gama = self.entrega(self.gama, self.m['emef'], {self.alface: '7'})
        rotas = lambda: {k: v for k, v in servicos.consolidacoes(
            servicos.recibos_esperados(self.rede, SEMANA)['itens'])['por_rota'].items()}
        antes = rotas()

        res = ss.definir_rota_do_vinculo(self.eja, self.r3, self.direcao, 'decisão do gestor de 01/11/2026')
        self.assertEqual((res['antes'], res['depois']), (self.r2, self.r3))
        self.assertEqual(res['movidas'], [futura])
        self.assertEqual({e.pk for e, _ in res['mantidas']}, {emitida.pk, manual.pk})
        self.eja.refresh_from_db()
        self.assertEqual(self.eja.rota, self.r3)
        self.assertEqual(self.eja.history.first().history_user, self.direcao)
        for e, rota in ((futura, self.r3), (emitida, self.r2), (manual, self.r1), (emef, self.r1), (gama, self.r2)):
            e.refresh_from_db()
            self.assertEqual(e.rota, rota, e)
        r.refresh_from_db()
        self.assertEqual(r.dados['rota'], 2, 'o recibo emitido guarda a rota da época')
        self.alfa.refresh_from_db()
        self.assertEqual(self.alfa.rota_padrao, self.r1, 'a rota-padrão da escola não muda')
        self.assertEqual(VinculoModalidade.objects.get(escola=self.alfa, modalidade=self.m['emef']).rota, None)
        depois = rotas()
        self.assertEqual(set(depois) - set(antes), {3} if 3 not in antes else set())
        mudou = {k for k in set(antes) | set(depois) if antes.get(k) != depois.get(k)}
        self.assertEqual(mudou, {2, 3}, 'só as rotas de origem e destino da EJA mudam')
        self.assertEqual(sum(antes.values(), D('0')), sum(depois.values(), D('0')))

    def test_idempotente_e_rota_de_outra_rede(self):
        ss.definir_rota_do_vinculo(self.eja, self.r3, self.adm, 'decisão do gestor de 01/11/2026')
        n = self.eja.history.count()
        ss.definir_rota_do_vinculo(self.eja, self.r3, self.adm, 'decisão do gestor de 01/11/2026')
        self.assertEqual(self.eja.history.count(), n)
        outra = Rota.objects.create(rede=self.estadual, numero=3)
        with self.assertRaisesMessage(ValidationError, 'outra rede'):
            ss.definir_rota_do_vinculo(self.eja, outra, self.adm, 'decisão do gestor de 01/11/2026')


class ComandoDecisoesTests(Base):
    def rodar(self, *args):
        saida = io.StringIO()
        call_command('aplicar_decisoes_gestor', *args, stdout=saida)
        return saida.getvalue()

    def test_simulacao_nao_grava_e_execucao_registra_autor(self):
        self.sem_nf_de_teste()
        Modalidade.objects.filter(rede=self.rede).update(rotulos_planilha=[])
        texto = self.rodar()
        self.assertIn('SIMULAÇÃO', texto)
        self.assertFalse([m for m in Modalidade.objects.filter(rede=self.rede) if m.rotulos_planilha])
        with self.assertRaisesMessage(CommandError, '--usuario'):
            self.rodar('--executar')
        self.rodar('--executar', '--usuario', 'direcao')
        esperado = {'emef': ['EMEFS'], 'emei': ['EMEIS'], 'eja': ['EJA'], 'quilombolas': ['QUILOMBOLAS'],
                    'filantropica-i': ['ABEMGRA'], 'filantropica-ii': ['FILANTRÓPICAS II']}
        m = {x.codigo: x for x in Modalidade.objects.filter(rede=self.rede)}
        self.assertEqual({c: m[c].rotulos_planilha for c in esperado}, esperado)
        self.assertEqual(m['emef'].history.first().history_user, self.direcao)
        self.assertIsNone(m['emef'].programa_entrega_id, 'rótulo não é programa fiscal')
        self.assertIn('já estava', self.rodar('--executar', '--usuario', 'direcao'))

    def test_antonio_aires_por_chave_interna(self):
        aires = Escola.objects.create(rede=self.rede, nome='EMEF Antônio Aires de Almeida', rota_padrao=self.r1)
        r3 = Rota.objects.create(rede=self.rede, numero=3)
        Escola.objects.filter(pk=aires.pk).update(rota_padrao=r3)
        VinculoModalidade.objects.create(escola=aires, modalidade=self.m['emef'], ordem=10)
        r4 = Rota.objects.create(rede=self.rede, numero=4)
        eja = VinculoModalidade.objects.create(escola=aires, modalidade=self.m['eja'], ordem=11, rota=r4)
        texto = self.rodar('--executar', '--usuario', 'direcao')
        self.assertIn(f'candidata id {aires.pk}', texto)
        self.assertIn('--escola-aires=ID', texto)
        eja.refresh_from_db()
        self.assertEqual(eja.rota, r4, 'sem a chave interna nada muda')
        with self.assertRaisesMessage(CommandError, 'não é nenhuma das candidatas'):
            self.rodar('--executar', '--usuario', 'direcao', '--escola-aires', str(self.alfa.pk))
        self.rodar('--executar', '--usuario', 'direcao', '--escola-aires', str(aires.pk))
        eja.refresh_from_db()
        emef = VinculoModalidade.objects.get(escola=aires, modalidade=self.m['emef'])
        self.assertEqual((emef.rota, eja.rota), (r3, r3))
        self.assertEqual(VinculoModalidade.objects.get(escola=self.alfa, modalidade=self.m['eja']).rota, self.r2,
                         'as outras escolas não mudam')
        self.assertIn('já na rota 3', self.rodar('--executar', '--usuario', 'direcao', '--escola-aires', str(aires.pk)))

    def test_sem_cadastro_nao_faz_nada(self):
        self.assertIn('Nenhuma escola cadastrada', self.rodar())


@override_settings(MEDIA_ROOT=MIDIA)
class NumeracaoSemVoltaTests(Base):
    def test_proximo_nao_cai_sobre_numero_emitido_ou_reservado(self):
        self.publicar()
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        [r], _ = servicos.emitir(self.rede, SEMANA, self.adm)
        seq = SequenciaRecibo.objects.get(rede=self.rede)
        self.assertEqual(r.numero, 6505)
        self.assertGreater(seq.proximo, 6505 + 3, 'o bloco do roteiro (4 vínculos) fica reservado')
        for errado in (6505, 6508):
            seq.proximo = errado
            with self.assertRaisesMessage(ValidationError, 'já usados ou reservados', msg=errado):
                seq.save()
        seq.proximo = 6509
        seq.save()

    def test_rede_sem_uso_aceita_qualquer_inicio(self):
        s = SequenciaRecibo.objects.get(rede=self.rede)
        s.proximo = 6609
        s.save()
        self.assertFalse(Recibo.objects.exists())
