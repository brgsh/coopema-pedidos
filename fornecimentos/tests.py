from datetime import date, timedelta
from decimal import Decimal
from tempfile import TemporaryDirectory

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from cooperados.models import Cooperado, GrupoCooperado, UnidadeProdutiva, VinculoUnidade
from pedidos.models import Chamada, Cliente, Contrato, ItemPedido, MembroEquipe, Pedido, Produto

from . import servicos
from .models import (Comprador, Compromisso, Empenho, Fornecimento, ItemProgramado, Lancamento, NotaFiscal, PrecoProduto,
                     Programa, RegraLimite, TabelaPreco)

ENTREGA = date(2026, 10, 26)
D = Decimal


class Base(TestCase):
    def setUp(self):
        self.pasta = TemporaryDirectory()
        self.addCleanup(self.pasta.cleanup)
        ajuste = override_settings(MEDIA_ROOT=self.pasta.name)
        ajuste.enable()
        self.addCleanup(ajuste.disable)

        self.admin = User.objects.create_user('admin', password='x', is_staff=True, is_superuser=True)
        self.direcao = User.objects.create_user('direcao', password='x', is_staff=True)
        MembroEquipe.objects.create(user=self.direcao, perfil='direcao')
        self.administrativo = User.objects.create_user('adm', password='x', is_staff=True)
        MembroEquipe.objects.create(user=self.administrativo, perfil='administrativo')

        self.alface = Produto.objects.create(nome='Alface', unidade='maço')
        self.tomate = Produto.objects.create(nome='Tomate')
        self.pnae = Programa.objects.get(sigla='PNAE Estadual')
        self.geral = TabelaPreco.objects.create(nome='Geral 2026', inicio=date(2026, 1, 1), fim=date(2026, 12, 31),
                                                taxa=D('10'))
        PrecoProduto.objects.create(tabela=self.geral, produto=self.alface, preco=D('3.00'))
        PrecoProduto.objects.create(tabela=self.geral, produto=self.tomate, preco=D('5.00'))

        self.ana = self._cooperado('Ana', 'ana', 'Família Souza', 'CAF-1')
        self.beto = self._cooperado('Beto', 'beto', 'Família Lima', 'CAF-2')

    def _cooperado(self, nome, usuario, unidade, caf):
        c = Cooperado.objects.create(user=User.objects.create_user(usuario, password='x'), nome=nome)
        VinculoUnidade.objects.create(cooperado=c, unidade=UnidadeProdutiva.objects.create(nome=unidade, caf_numero=caf))
        return c

    def pedir(self, cooperado=None, quantidade='10', produto=None, **extra):
        f, avisos = servicos.atribuir(cooperado=cooperado or self.ana, produto=produto or self.alface,
                                      programa=self.pnae, data_entrega=ENTREGA, quantidade=D(quantidade),
                                      usuario=self.admin, **extra)
        return f, avisos

    def ciclo_completo(self, f, aceita=None):
        servicos.responder(f, 'confirmar')
        servicos.registrar_entrega(f, f.quantidade_confirmada)
        servicos.conferir(f, D(aceita) if aceita else f.quantidade_entregue, 'Folhas murchas em parte do lote')
        return f


class PrecoTests(Base):
    def test_tabela_geral_e_do_grupo(self):
        organicos = GrupoCooperado.objects.create(nome='Orgânicos')
        tabela = TabelaPreco.objects.create(nome='Orgânicos 2026', grupo=organicos, inicio=date(2026, 1, 1),
                                            fim=date(2026, 12, 31), taxa=D('8'))
        PrecoProduto.objects.create(tabela=tabela, produto=self.alface, preco=D('4.50'))
        self.ana.grupo = organicos
        self.ana.save()

        self.assertEqual(servicos.preco_para(self.ana, self.alface, ENTREGA).preco, D('4.50'))
        self.assertEqual(servicos.preco_para(self.ana, self.tomate, ENTREGA).preco, D('5.00'), 'cai na geral')
        self.assertEqual(servicos.preco_para(self.beto, self.alface, ENTREGA).preco, D('3.00'))
        with self.assertRaisesMessage(ValidationError, 'não tem preço'):
            servicos.preco_para(self.ana, self.alface, date(2027, 1, 4))

    def test_venda_menos_taxa(self):
        f, _ = self.pedir(quantidade='10')
        self.assertEqual((f.preco, f.taxa), (D('3.00'), D('10')))
        self.assertEqual((f.valor_bruto(), f.valor_taxa(), f.valor_liquido()), (D('30.00'), D('3.00'), D('27.00')))

    def test_mudar_a_tabela_nao_mexe_no_que_ja_foi_pedido(self):
        f, _ = self.pedir()
        PrecoProduto.objects.filter(produto=self.alface).update(preco=D('9'))
        f.refresh_from_db()
        self.assertEqual(f.preco, D('3.00'))

    def test_tabelas_gerais_nao_se_sobrepoem(self):
        self.client.force_login(self.admin)
        resposta = self.client.post(reverse('tabela_nova'), {'nome': 'Outra', 'inicio': '2026-06-01', 'fim': '2026-12-31',
                                                             'taxa': '5'})
        self.assertContains(resposta, 'já vale para todos os cooperados')

    def test_grade_de_precos(self):
        self.client.force_login(self.admin)
        self.client.post(reverse('tabela_precos', args=[self.geral.pk]),
                         {f'preco_{self.alface.pk}': '3,25', f'preco_{self.tomate.pk}': ''})
        self.assertEqual(self.geral.precos.get().preco, D('3.25'))
        self.assertEqual(self.geral.precos.count(), 1)


class CicloTests(Base):
    def test_ciclo_completo_e_historico_com_motivo(self):
        f, _ = self.pedir()
        servicos.responder(f, 'confirmar')
        servicos.alterar_quantidade(f, D('8'), 'A escola reduziu o pedido desta semana')
        servicos.registrar_entrega(f, D('7'))
        self.assertTrue(f.entrega_parcial())
        servicos.conferir(f, D('6'), 'Um maço chegou estragado na conferência')
        self.assertEqual(f.status, Fornecimento.CONFERIDO)
        self.assertEqual((f.quantidade_solicitada, f.quantidade_confirmada, f.quantidade_entregue, f.quantidade_aceita),
                         (D('10'), D('8'), D('7'), D('6')))
        motivos = list(f.history.values_list('history_change_reason', flat=True))
        self.assertIn('A escola reduziu o pedido desta semana', motivos)
        self.assertIn('Entrega parcial: 7 de 8', motivos)

    def test_alterar_depois_de_confirmado_exige_motivo(self):
        f, _ = self.pedir()
        servicos.responder(f, 'confirmar')
        with self.assertRaises(ValidationError):
            servicos.alterar_quantidade(f, D('5'), 'curto')

    def test_cooperado_so_responde_antes_de_confirmar(self):
        f, _ = self.pedir()
        servicos.responder(f, 'confirmar')
        with self.assertRaises(ValidationError):
            servicos.responder(f, 'ajuste', quantidade=D('2'), justificativa='Quero diminuir a quantidade')

    def test_ajuste_e_recusa(self):
        f, _ = self.pedir()
        with self.assertRaises(ValidationError):
            servicos.responder(f, 'ajuste', quantidade=D('6'), justificativa='')
        servicos.responder(f, 'ajuste', quantidade=D('6'), justificativa='A geada queimou parte da horta')
        servicos.aprovar_ajuste(f)
        self.assertEqual((f.status, f.quantidade_confirmada), (Fornecimento.CONFIRMADO, D('6')))

        g, _ = self.pedir(produto=self.tomate)
        servicos.responder(g, 'recusar', justificativa='Não tenho tomate nesta época')
        self.assertEqual(g.status, Fornecimento.RECUSADO)

    def test_conferir_menos_exige_motivo(self):
        f, _ = self.pedir()
        servicos.responder(f, 'confirmar')
        servicos.registrar_entrega(f, D('10'))
        with self.assertRaises(ValidationError):
            servicos.conferir(f, D('9'))
        with self.assertRaises(ValidationError):
            servicos.conferir(f, D('11'))

    def test_desligado_nao_recebe_pedido(self):
        self.ana.situacao, self.ana.desligamento = Cooperado.DESLIGADO, date(2026, 1, 1)
        self.ana.save()
        with self.assertRaises(ValidationError):
            self.pedir()

    def test_distribuicao_dos_pedidos_dos_colegios(self):
        colegio = Cliente.objects.create(user=User.objects.create_user('colegio'), nome='Colégio', programa=self.pnae)
        Contrato.objects.create(cliente=colegio, chamada=Chamada.objects.create(nome='C', inicio=date(2026, 1, 1),
                                fim=date(2026, 12, 31)), inicio=date(2026, 1, 1), fim=date(2026, 12, 31))
        pedido = Pedido.objects.create(cliente=colegio, data_entrega=ENTREGA)
        ItemPedido.objects.create(pedido=pedido, produto=self.alface, quantidade=D('30'), preco=D('4'))
        a, _ = self.pedir(quantidade='20')
        b, _ = self.pedir(cooperado=self.beto, quantidade='15')
        servicos.responder(b, 'recusar', justificativa='Não vou ter alface nesta semana')
        linha = servicos.demanda_da_entrega(ENTREGA, self.pnae)[0]
        self.assertEqual((linha['pedido'], linha['distribuido'], linha['falta']), (D('30'), D('20'), D('10')))


class LimiteTests(Base):
    def setUp(self):
        super().setUp()
        self.regra = RegraLimite.objects.create(programa=self.pnae, exercicio=2026, limite=D('100'))

    def test_realizado_e_comprometido_sem_contar_duas_vezes(self):
        f, _ = self.pedir(quantidade='10')          # 30,00 comprometido
        self.ciclo_completo(f)                      # vira 30,00 realizado
        self.pedir(produto=self.tomate, quantidade='4')  # 20,00 comprometido
        apuracao = servicos.apurar(self.ana.unidade_principal(), self.regra)
        self.assertEqual((apuracao['realizado'], apuracao['comprometido'], apuracao['saldo']),
                         (D('30.00'), D('20.00'), D('50.00')))
        cancelado, _ = self.pedir(quantidade='5')
        servicos.cancelar(cancelado, 'Colégio cancelou o pedido da semana')
        self.assertEqual(servicos.apurar(self.ana.unidade_principal(), self.regra)['saldo'], D('50.00'))

    def test_avisa_ou_bloqueia_acima_do_limite(self):
        _, avisos = self.pedir(quantidade='30')     # 90,00 = 90%
        self.assertIn('90% do limite', avisos[0])
        _, avisos = self.pedir(quantidade='10')     # passaria para 120,00
        self.assertIn('passa do limite', avisos[0])
        self.regra.bloquear = True
        self.regra.save()
        with self.assertRaisesMessage(ValidationError, 'passa do limite'):
            self.pedir(quantidade='1')

    def test_pnae_e_paa_nao_se_misturam(self):
        paa = Programa.objects.get(sigla='CONAB PAA')
        regra_paa = RegraLimite.objects.create(programa=paa, exercicio=2026, limite=D('50'))
        self.pedir(quantidade='10')
        unidade = self.ana.unidade_principal()
        self.assertEqual(servicos.apurar(unidade, regra_paa)['saldo'], D('50'))
        self.assertEqual(servicos.apurar(unidade, self.regra)['saldo'], D('70.00'))

    def test_sem_regra_avisa(self):
        self.regra.delete()
        _, avisos = self.pedir()
        self.assertIn('Não há limite cadastrado', avisos[0])


class ExtratoTests(Base):
    def test_saldo(self):
        f, _ = self.pedir(quantidade='10')
        self.ciclo_completo(f)                       # líquido 27,00
        g, _ = self.pedir(produto=self.tomate, quantidade='2')
        servicos.responder(g, 'confirmar')           # previsto 9,00
        Lancamento.objects.create(cooperado=self.ana, data=ENTREGA, tipo='repasse', valor=D('20'),
                                  descricao='PIX', criado_por=self.admin)
        Lancamento.objects.create(cooperado=self.ana, data=ENTREGA, tipo='ajuste', valor=D('1.50'),
                                  descricao='Frete', criado_por=self.admin)
        linhas, resumo = servicos.extrato(self.ana)
        self.assertEqual(resumo['a_receber'], D('8.50'))
        self.assertEqual(resumo['previsto'], D('9.00'))
        self.assertEqual((resumo['bruto'], resumo['taxa'], resumo['liquido'], resumo['pago']),
                         (D('30.00'), D('3.00'), D('27.00'), D('20')))
        self.assertEqual(len(linhas), 3)


class TelasTests(Base):
    def test_cooperado_responde_pelo_portal(self):
        f, _ = self.pedir()
        self.client.force_login(self.ana.user)
        self.assertRedirects(self.client.get(reverse('inicio')), reverse('portal'))
        painel = self.client.get(reverse('portal'))
        self.assertContains(painel, 'Confirmo 10 maço')
        self.client.post(reverse('responder', args=[f.pk]), {'acao': 'confirmar'})
        f.refresh_from_db()
        self.assertEqual(f.status, Fornecimento.CONFIRMADO)
        self.assertEqual(f.history.first().history_user, self.ana.user)

    def test_painel_do_cooperado(self):
        RegraLimite.objects.create(programa=self.pnae, exercicio=2026, limite=D('100'))
        f, _ = self.pedir()
        self.ciclo_completo(f)
        self.client.force_login(self.ana.user)
        with override_settings():
            from unittest import mock
            with mock.patch('django.utils.timezone.localdate', return_value=date(2026, 10, 23)):
                painel = self.client.get(reverse('portal'))
        self.assertContains(painel, 'R$ 27,00')           # a receber
        self.assertContains(painel, 'PNAE Estadual 2026')  # medidor do limite
        self.assertContains(painel, '1 entrega sem nota fiscal')

    def test_isolamento(self):
        f, _ = self.pedir(cooperado=self.beto)
        nota = NotaFiscal.objects.create(cooperado=self.beto, numero='1', emissao=ENTREGA, valor=D('1'),
                                         arquivo=SimpleUploadedFile('nf.pdf', b'%PDF'), enviada_por=self.beto.user)
        self.client.force_login(self.ana.user)
        self.assertEqual(self.client.post(reverse('responder', args=[f.pk]), {'acao': 'confirmar'}).status_code, 404)
        f.refresh_from_db()
        self.assertEqual(f.status, Fornecimento.ATRIBUIDO)
        self.assertEqual(self.client.get(reverse('nota_arquivo', args=[nota.pk])).status_code, 404)
        for tela in ('portal', 'meus_fornecimentos', 'minhas_notas', 'meu_extrato'):
            self.assertNotContains(self.client.get(reverse(tela)), 'Beto', msg_prefix=tela)
        for url in (reverse('distribuir'), reverse('fornecimentos_lista'), reverse('notas_lista'),
                    reverse('extrato_cooperado', args=[self.beto.pk]), reverse('tabelas_lista'), reverse('cotas')):
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_cooperado_nao_marca_entrega_de_outro_na_nota(self):
        f, _ = self.pedir(cooperado=self.beto)
        servicos.responder(f, 'confirmar')
        servicos.registrar_entrega(f, D('10'))
        self.client.force_login(self.ana.user)
        resposta = self.client.post(reverse('minhas_notas'), {
            'numero': '10', 'emissao': '2026-10-26', 'valor': '30', 'link': 'https://nfe.exemplo/10',
            'fornecimentos': [f.pk]})
        self.assertEqual(resposta.status_code, 200)
        self.assertFalse(NotaFiscal.objects.exists())

    def test_nota_com_link_ou_arquivo_e_conferencia(self):
        f, _ = self.pedir()
        servicos.responder(f, 'confirmar')
        servicos.registrar_entrega(f, D('10'))
        self.client.force_login(self.ana.user)
        resposta = self.client.post(reverse('minhas_notas'), {'numero': '10', 'emissao': '2026-10-26', 'valor': '30'})
        self.assertContains(resposta, 'Envie o arquivo da nota')
        self.client.post(reverse('minhas_notas'), {'numero': '10', 'emissao': '2026-10-26', 'valor': '30',
                                                   'link': 'https://nfe.exemplo/10', 'fornecimentos': [f.pk]})
        nota = NotaFiscal.objects.get()
        self.assertEqual(list(nota.fornecimentos.all()), [f])

        self.client.force_login(self.administrativo)
        self.client.post(reverse('nota_detalhe', args=[nota.pk]), {'status': 'corrigir', 'parecer': ''})
        nota.refresh_from_db()
        self.assertEqual(nota.status, NotaFiscal.ENVIADA, 'correção exige observação')
        self.client.post(reverse('nota_detalhe', args=[nota.pk]), {'status': 'aprovada'})
        nota.refresh_from_db()
        self.assertEqual((nota.status, nota.conferida_por), (NotaFiscal.APROVADA, self.administrativo))

    def test_equipe_pela_tela(self):
        self.client.force_login(self.administrativo)
        resposta = self.client.post(reverse('distribuir'), {
            'cooperado': self.ana.pk, 'produto': self.alface.pk, 'quantidade': '12,5', 'programa': self.pnae.pk,
            'origem': 'pedidos', 'data_entrega': '2026-10-26'})
        self.assertRedirects(resposta, reverse('distribuir') + f'?entrega=2026-10-26&programa={self.pnae.pk}')
        f = Fornecimento.objects.get()
        self.assertEqual(f.quantidade_solicitada, D('12.5'))
        self.client.post(reverse('fornecimento_acao', args=[f.pk, 'alterar']),
                         {'quantidade': '9', 'motivo': 'O colégio diminuiu o pedido'})
        f.refresh_from_db()
        self.assertEqual(f.quantidade_solicitada, D('9'))
        self.client.post(reverse('lancamento_novo', args=[self.ana.pk]),
                         {'tipo': 'repasse', 'data': '2026-10-30', 'valor': '10', 'descricao': 'PIX outubro'})
        self.assertEqual(self.ana.lancamentos.get().criado_por, self.administrativo)

    def test_direcao_so_consulta_e_nao_configura(self):
        f, _ = self.pedir()
        self.client.force_login(self.direcao)
        for url in (reverse('distribuir'), reverse('fornecimentos_lista'), reverse('fornecimento_detalhe', args=[f.pk]),
                    reverse('notas_lista'), reverse('cotas'), reverse('extrato_cooperado', args=[self.ana.pk])):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertEqual(self.client.post(reverse('fornecimento_acao', args=[f.pk, 'cancelar']),
                                          {'motivo': 'Tentativa da direção de cancelar'}).status_code, 403)
        self.assertEqual(self.client.post(reverse('distribuir'), {}).status_code, 403)
        for url in (reverse('tabelas_lista'), reverse('limites'), reverse('regra_nova')):
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_telas_abrem(self):
        RegraLimite.objects.create(programa=self.pnae, exercicio=2026, limite=D('100'))
        grupo = GrupoCooperado.objects.create(nome='Orgânicos')
        f, _ = self.pedir()
        self.ciclo_completo(f)
        nota = NotaFiscal.objects.create(cooperado=self.ana, numero='1', emissao=ENTREGA, valor=D('1'),
                                         link='https://nfe.exemplo/1', enviada_por=self.ana.user)
        self.client.force_login(self.admin)
        urls = [
            reverse('distribuir'), reverse('distribuir') + '?entrega=2026-10-26', reverse('fornecimentos_lista'),
            reverse('fornecimentos_lista') + '?situacao=todos&q=ana', reverse('fornecimento_detalhe', args=[f.pk]),
            reverse('notas_lista'), reverse('nota_detalhe', args=[nota.pk]), reverse('cotas'),
            reverse('cotas') + '?ano=2026&todas=1', reverse('extrato_cooperado', args=[self.ana.pk]),
            reverse('tabelas_lista'), reverse('tabela_nova'), reverse('tabela_precos', args=[self.geral.pk]),
            reverse('tabela_editar', args=[self.geral.pk]), reverse('grupo_editar', args=[grupo.pk]),
            reverse('limites'), reverse('regra_nova'), reverse('auditoria'),
            reverse('cooperado_editar', args=[self.ana.pk]), '/admin/fornecimentos/fornecimento/',
        ]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.client.force_login(self.ana.user)
        for nome in ('portal', 'meus_fornecimentos', 'minhas_notas', 'meu_extrato', 'meu_cadastro'):
            self.assertEqual(self.client.get(reverse(nome)).status_code, 200, nome)


class RateioTests(Base):
    def setUp(self):
        super().setUp()
        self.municipal = Programa.objects.get(sigla='PNAE Municipal')
        self.carla = self._cooperado('Carla', 'carla', 'Família Rocha', 'CAF-3')
        for c in (self.ana, self.beto, self.carla):
            Compromisso.objects.create(cooperado=c, programa=self.municipal, produto=self.alface)
        self.smed = Comprador.objects.create(nome='SMED Gravataí', programa=self.municipal)
        self.empenho = Empenho.objects.create(comprador=self.smed, numero='123/2026', inicio=date(2026, 10, 1),
                                              fim=date(2026, 12, 31), criado_por=self.admin)

    def programar(self, quantidade, dia=ENTREGA, produto=None):
        servicos.salvar_cronograma(self.empenho, {(dia, (produto or self.alface).pk): D(quantidade)})

    def test_programas_da_coopema(self):
        self.assertEqual(set(Programa.objects.values_list('sigla', flat=True)),
                         {'PNAE Estadual', 'PNAE Municipal', 'GHC', 'CONAB PAA'})

    def test_partes_iguais_e_sobra_para_quem_recebeu_menos(self):
        anterior, _ = self.pedir(cooperado=self.carla, quantidade='5')
        anterior.programa = self.municipal
        anterior.data_entrega = date(2026, 10, 19)
        anterior.save()
        rateio, avisos = servicos.propor_rateio(ENTREGA, self.municipal, self.alface, D('11'))
        partes = {r['cooperado'].nome: r['quantidade'] for r in rateio}
        self.assertEqual(partes, {'Ana': D('4'), 'Beto': D('4'), 'Carla': D('3')})
        self.assertEqual(avisos, [])

    def test_fracao_e_menos_unidades_que_produtores(self):
        rateio, _ = servicos.propor_rateio(ENTREGA, self.municipal, self.alface, D('2.5'))
        self.assertEqual(sorted(r['quantidade'] for r in rateio), [D('0'), D('1'), D('1.5')])

    def test_so_quem_marcou_o_produto_no_programa(self):
        Compromisso.objects.filter(cooperado=self.beto).delete()
        Compromisso.objects.create(cooperado=self.beto, programa=self.pnae, produto=self.alface)
        rateio, _ = servicos.propor_rateio(ENTREGA, self.municipal, self.alface, D('10'))
        self.assertEqual({r['cooperado'].nome for r in rateio}, {'Ana', 'Carla'})
        _, avisos = servicos.propor_rateio(ENTREGA, self.municipal, self.tomate, D('10'))
        self.assertIn('Nenhum cooperado ativo se comprometeu', avisos[0])

    def test_quem_estouraria_limite_que_bloqueia_fica_de_fora(self):
        RegraLimite.objects.create(programa=self.municipal, exercicio=2026, limite=D('20'), bloquear=True)
        anterior, _ = servicos.atribuir(cooperado=self.ana, produto=self.alface, programa=self.municipal,
                                        data_entrega=date(2026, 10, 19), quantidade=D('6'), usuario=self.admin)
        rateio, avisos = servicos.propor_rateio(ENTREGA, self.municipal, self.alface, D('6'))
        self.assertEqual({r['cooperado'].nome: r['quantidade'] for r in rateio}, {'Beto': D('3'), 'Carla': D('3')})
        self.assertIn('Ana ficou de fora', avisos[0])

    def ciclo(self, cooperado, quantidade, colheita_de):
        from caderno.models import Ciclo, Cultura
        cultura, _ = Cultura.objects.get_or_create(nome='Alface crespa', defaults={
            'sigla': 'ALF', 'produto': self.alface, 'dias_ate_colheita': 60, 'dias_de_colheita': 14})
        return Ciclo.objects.create(cooperado=cooperado, cultura=cultura, quantidade_comprometida=D(quantidade),
                                    plantio_previsto=colheita_de - timedelta(days=60), status=Ciclo.PLANTADO,
                                    criado_por=self.admin)

    def test_rateio_respeita_a_previsao_de_colheita(self):
        inicio = ENTREGA - timedelta(days=13)  # colheita de 14 dias terminando no dia da entrega
        self.ciclo(self.ana, '14', inicio)     # 1 por dia: 7 na semana da entrega
        self.ciclo(self.beto, '28', inicio)    # 2 por dia: 14
        rateio, avisos = servicos.propor_rateio(ENTREGA, self.municipal, self.alface, D('30'))
        partes = {r['cooperado'].nome: (r['quantidade'], r['previsto']) for r in rateio}
        self.assertEqual(partes, {'Ana': (D('7'), D('7.00')), 'Beto': (D('14'), D('14.00')), 'Carla': (D('9'), None)})
        self.assertIn('acima da previsão', ' '.join(avisos))
        # dentro da previsão: partes iguais entre quem tem colheita; quem não usa o caderno só recebe o excesso
        rateio, _ = servicos.propor_rateio(ENTREGA, self.municipal, self.alface, D('12'))
        self.assertEqual({r['cooperado'].nome: r['quantidade'] for r in rateio},
                         {'Ana': D('6'), 'Beto': D('6'), 'Carla': D('0')})

    def test_sem_colheita_na_data_e_excesso_sem_produtor(self):
        inicio = ENTREGA - timedelta(days=13)
        self.ciclo(self.ana, '14', inicio)
        self.ciclo(self.beto, '14', inicio)
        self.ciclo(self.carla, '14', ENTREGA + timedelta(days=30))  # colhe só depois
        servicos.atribuir(cooperado=self.ana, produto=self.alface, programa=self.municipal,
                          data_entrega=ENTREGA - timedelta(days=2), quantidade=D('3'), usuario=self.admin)
        rateio, avisos = servicos.propor_rateio(ENTREGA, self.municipal, self.alface, D('20'))
        partes = {r['cooperado'].nome: r['quantidade'] for r in rateio}
        self.assertEqual(partes, {'Ana': D('4'), 'Beto': D('7'), 'Carla': D('0')}, 'Ana já tinha 3 na semana')
        texto = ' '.join(avisos)
        self.assertIn('9 acima da previsão de colheita dos comprometidos', texto)
        self.assertIn('Sem colheita prevista para esta entrega no caderno: Carla', texto)

    def test_cronograma_vira_demanda_e_rateio_pela_tela(self):
        self.programar('9')
        linha = servicos.demanda_da_entrega(ENTREGA, self.municipal)[0]
        self.assertEqual((linha['pedido'], linha['falta']), (D('9'), D('9')))
        self.assertEqual(servicos.demanda_da_entrega(ENTREGA, self.pnae), [], 'PNAE Estadual não vê a SMED')

        self.client.force_login(self.administrativo)
        url = f"{reverse('rateio')}?entrega=2026-10-26&programa={self.municipal.pk}"
        tela = self.client.get(url)
        self.assertEqual(tela.status_code, 200)
        dados = {f'q_{self.alface.pk}_{c.pk}': '3' for c in (self.ana, self.beto, self.carla)}
        dados[f'q_{self.alface.pk}_{self.carla.pk}'] = '0'
        dados[f'q_{self.alface.pk}_{self.ana.pk}'] = '6'
        dados['preparacao']=tela.context['preparacao']
        resposta = self.client.post(url, dados)
        self.assertRedirects(resposta, f"{reverse('distribuir')}?entrega=2026-10-26&programa={self.municipal.pk}")
        self.assertEqual({f.cooperado.nome: f.quantidade_solicitada for f in Fornecimento.objects.all()},
                         {'Ana': D('6'), 'Beto': D('3')})
        self.assertEqual(servicos.demanda_da_entrega(ENTREGA, self.municipal)[0]['falta'], D('0'))
        self.assertTrue(all(f.origem == Fornecimento.PEDIDOS for f in Fornecimento.objects.all()))

    def test_ajuste_da_quarta_exige_motivo_e_fica_no_historico(self):
        self.programar('9')
        with self.assertRaises(ValidationError):
            self.programar('6')
        servicos.salvar_cronograma(self.empenho, {(ENTREGA, self.alface.pk): D('0')},
                                   'Feriado municipal: SMED cancelou a semana')
        item = ItemProgramado.objects.get()
        self.assertEqual(item.quantidade, D('0'))
        self.assertEqual(item.history.first().history_change_reason, 'Cancelado: Feriado municipal: SMED cancelou a semana')
        self.assertEqual(servicos.demanda_da_entrega(ENTREGA, self.municipal), [])

    def test_cronograma_pela_tela(self):
        self.client.force_login(self.administrativo)
        url = reverse('empenho_detalhe', args=[self.empenho.pk])
        tela = self.client.get(url + f'?produto={self.alface.pk}')
        self.assertEqual(len(tela.context['datas']), 13, 'segundas de 01/10 a 31/12')
        self.client.post(url, {'produtos': [self.alface.pk], f'q_{self.alface.pk}_20261026': '12',
                               f'q_{self.alface.pk}_20261102': '8,5'})
        self.assertEqual(sorted(self.empenho.itens.values_list('quantidade', flat=True)), [D('8.5'), D('12')])
        resposta = self.client.post(url, {'produtos': [self.alface.pk], f'q_{self.alface.pk}_20261026': '10',
                                          f'q_{self.alface.pk}_20261102': '8,5'})
        self.assertEqual(resposta.status_code, 200, 'sem motivo, não salva')
        self.assertEqual(self.empenho.itens.get(data_entrega=ENTREGA).quantidade, D('12'))
        self.client.post(url, {'produtos': [self.alface.pk], f'q_{self.alface.pk}_20261026': '10',
                               f'q_{self.alface.pk}_20261102': '8,5', 'motivo': 'SMED ajustou na quarta-feira'})
        self.assertEqual(self.empenho.itens.get(data_entrega=ENTREGA).quantidade, D('10'))
        self.assertContains(self.client.get(url), 'SMED ajustou na quarta-feira')

    def test_compromissos_pela_tela(self):
        self.client.force_login(self.administrativo)
        url = reverse('compromissos', args=[self.beto.pk])
        self.client.post(url, {'c': [f'{self.pnae.pk}_{self.tomate.pk}', f'{self.municipal.pk}_{self.tomate.pk}',
                                     '999_1', 'lixo']})
        self.assertEqual(set(self.beto.compromissos.values_list('programa__sigla', 'produto__nome')),
                         {('PNAE Estadual', 'Tomate'), ('PNAE Municipal', 'Tomate')})
        self.client.force_login(self.direcao)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.post(url, {'c': []}).status_code, 403)
        self.client.force_login(self.ana.user)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertContains(self.client.get(reverse('meu_cadastro')), 'Alface')

    def test_telas_abrem(self):
        self.programar('9')
        self.client.force_login(self.admin)
        urls = [reverse('compradores'), reverse('comprador_editar', args=[self.smed.pk]), reverse('empenho_novo'),
                reverse('empenho_novo') + f'?comprador={self.smed.pk}', reverse('empenho_detalhe', args=[self.empenho.pk]),
                reverse('empenho_editar', args=[self.empenho.pk]), reverse('compromissos', args=[self.ana.pk]),
                reverse('rateio') + f'?entrega=2026-10-26&programa={self.municipal.pk}',
                reverse('distribuir') + f'?entrega=2026-10-26&programa={self.municipal.pk}',
                reverse('cliente_novo')]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 200, url)
