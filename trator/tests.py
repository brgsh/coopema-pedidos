from datetime import date, timedelta
from decimal import Decimal
from tempfile import TemporaryDirectory

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from cooperados.models import Cooperado, Propriedade, Talhao, UnidadeProdutiva, VinculoUnidade
from fornecimentos import servicos as fornecimentos
from fornecimentos.models import Lancamento
from pedidos.models import MembroEquipe

from . import servicos
from .models import Configuracao, Equipamento, Manutencao, Servico, TipoServico

D = Decimal


class Base(TestCase):
    def setUp(self):
        self.pasta = TemporaryDirectory()
        self.addCleanup(self.pasta.cleanup)
        ajuste = override_settings(MEDIA_ROOT=self.pasta.name)
        ajuste.enable()
        self.addCleanup(ajuste.disable)

        self.hoje = timezone.localdate()
        self.admin = User.objects.create_user('admin', password='x', is_staff=True, is_superuser=True)
        self.operador = User.objects.create_user('ze', password='x', is_staff=True, first_name='Zé')
        MembroEquipe.objects.create(user=self.operador, perfil='operador')

        self.ana = self._cooperado('Ana', 'ana')
        self.beto = self._cooperado('Beto', 'beto')
        self.sitio = self.ana.unidades.get().propriedades.get()
        self.talhao = Talhao.objects.create(propriedade=self.sitio, nome='Talhão 1')

        self.trator = Equipamento.objects.create(nome='Massey 275', horimetro=D('1200.0'), revisao_a_cada=D('250'))
        self.grade = Equipamento.objects.create(nome='Grade 14 discos', tipo=Equipamento.IMPLEMENTO)
        self.lavracao = TipoServico.objects.create(nome='Lavração', valor_hora=D('150.00'))
        Configuracao.objects.create(pk=1, taxa_deslocamento=D('40.00'))

    def _cooperado(self, nome, usuario):
        c = Cooperado.objects.create(user=User.objects.create_user(usuario, password='x'), nome=nome)
        unidade = UnidadeProdutiva.objects.create(nome=f'Família {nome}')
        VinculoUnidade.objects.create(cooperado=c, unidade=unidade)
        Propriedade.objects.create(unidade=unidade, nome=f'Sítio {nome}')
        return c

    def pedir(self, **extra):
        dados = {'cooperado': self.ana, 'usuario': self.ana.user, 'tipo': self.lavracao, 'propriedade': self.sitio,
                 'talhao': self.talhao, 'area_estimada': D('1.5'), **extra}
        return servicos.solicitar(**dados)

    def agendado(self, **extra):
        s = self.pedir(**extra)
        servicos.agendar(s, self.admin, data=self.hoje, trator=self.trator, implemento=self.grade,
                         operador=self.operador)
        return s

    def executado(self, inicial='1200.0', final='1203.5'):
        s = self.agendado()
        servicos.registrar_execucao(s, self.operador, executado_em=self.hoje, horimetro_inicial=D(inicial),
                                    horimetro_final=D(final), combustivel_litros=D('20'), combustivel_valor=D('130'))
        return s


class FluxoTests(Base):
    def test_ciclo_completo_desconta_no_extrato(self):
        s = self.executado()
        self.assertEqual(s.protocolo(), f'T0001/{self.hoje.year}')
        self.assertEqual(s.horas(), D('3.5'))
        self.assertEqual(s.valor_total(), D('565.00'), '3,5 h × 150 + 40 de deslocamento; combustível não entra')
        self.trator.refresh_from_db()
        self.assertEqual(self.trator.horimetro, D('1203.5'))

        servicos.responder_cooperado(s, 'confirmar')
        servicos.conferir(s, self.admin, horas_cobradas=D('3.5'), taxa_deslocamento=D('40'), cobranca=Servico.EXTRATO)
        s.refresh_from_db()
        self.assertEqual((s.status, s.cobranca), (Servico.CONFERIDO, Servico.EXTRATO))
        self.assertEqual((s.lancamento.tipo, s.lancamento.valor), (Lancamento.DESCONTO, D('565.00')))
        _, resumo = fornecimentos.extrato(self.ana)
        self.assertEqual(resumo['descontos'], D('565.00'))

    def test_preco_fica_gravado_no_agendamento(self):
        s = self.agendado()
        self.lavracao.valor_hora = D('200')
        self.lavracao.save()
        Configuracao.objects.filter(pk=1).update(taxa_deslocamento=D('80'))
        servicos.registrar_execucao(s, self.operador, executado_em=self.hoje, horimetro_inicial=D('1200'),
                                    horimetro_final=D('1202'))
        self.assertEqual(s.valor_total(), D('340.00'))

    def test_propriedade_e_talhao_tem_que_ser_do_cooperado(self):
        do_beto = self.beto.unidades.get().propriedades.get()
        with self.assertRaisesMessage(ValidationError, 'não é de uma unidade'):
            self.pedir(propriedade=do_beto, talhao=None)
        with self.assertRaisesMessage(ValidationError, 'talhão não é'):
            self.pedir(propriedade=do_beto, talhao=self.talhao, cooperado=self.beto)
        s = self.pedir(propriedade=None)
        self.assertEqual(s.propriedade, self.sitio, 'propriedade vem do talhão')

    def test_manutencao_bloqueia_e_conflito_avisa(self):
        Manutencao.objects.create(equipamento=self.trator, tipo=Manutencao.CORRETIVA, inicio=self.hoje,
                                  descricao='Embreagem', registrado_por=self.admin)
        with self.assertRaisesMessage(ValidationError, 'em manutenção'):
            self.agendado()
        Manutencao.objects.update(fim=self.hoje)
        amanha = self.hoje + timedelta(days=1)
        s1, s2 = self.pedir(), self.pedir()
        self.assertEqual(servicos.agendar(s1, self.admin, data=amanha, trator=self.trator), [])
        avisos = servicos.agendar(s2, self.admin, data=amanha, trator=self.trator)
        self.assertIn(s1.protocolo(), avisos[0])

    def test_horimetro(self):
        s = self.agendado()
        with self.assertRaisesMessage(ValidationError, 'maior que o inicial'):
            servicos.registrar_execucao(s, self.operador, executado_em=self.hoje, horimetro_inicial=D('1205'),
                                        horimetro_final=D('1205'))
        avisos = servicos.registrar_execucao(s, self.operador, executado_em=self.hoje, horimetro_inicial=D('1100'),
                                             horimetro_final=D('1102'))
        self.assertIn('menor que o último', avisos[0])
        self.trator.refresh_from_db()
        self.assertEqual(self.trator.horimetro, D('1200.0'), 'horímetro do trator não volta para trás')

    def test_divergencia_e_correcao(self):
        s = self.executado()
        with self.assertRaises(ValidationError):
            servicos.responder_cooperado(s, 'divergencia', '')
        servicos.responder_cooperado(s, 'divergencia', 'Foram 3 horas, não 3,5.')
        with self.assertRaisesMessage(ValidationError, 'divergência'):
            servicos.conferir(s, self.admin, horas_cobradas=D('3'), taxa_deslocamento=D('40'), cobranca=Servico.EXTRATO)

        servicos.registrar_execucao(s, self.operador, executado_em=self.hoje, horimetro_inicial=D('1200.0'),
                                    horimetro_final=D('1203.0'))
        s.refresh_from_db()
        self.assertEqual((s.status, s.divergencia), (Servico.EXECUTADO, ''), 'corrigir pede nova confirmação')
        servicos.responder_cooperado(s, 'confirmar')
        with self.assertRaisesMessage(ValidationError, 'motivo da mudança'):
            servicos.conferir(s, self.admin, horas_cobradas=D('2'), taxa_deslocamento=D('40'), cobranca=Servico.EXTRATO)
        servicos.conferir(s, self.admin, horas_cobradas=D('3'), taxa_deslocamento=D('0'), cobranca=Servico.A_PARTE,
                          motivo='Vizinho do galpão: sem deslocamento')
        self.assertEqual(s.valor_total(), D('450.00'))
        self.assertIsNone(s.lancamento)
        servicos.marcar_pago(s, self.admin)
        self.assertEqual(s.cobranca, Servico.PAGO)

    def test_sem_confirmacao_ou_isento_exige_motivo(self):
        s = self.executado()
        with self.assertRaisesMessage(ValidationError, 'ainda não confirmou'):
            servicos.conferir(s, self.admin, horas_cobradas=D('3.5'), taxa_deslocamento=D('40'), cobranca=Servico.EXTRATO)
        servicos.responder_cooperado(s, 'confirmar')
        with self.assertRaisesMessage(ValidationError, 'não cobrar'):
            servicos.conferir(s, self.admin, horas_cobradas=D('3.5'), taxa_deslocamento=D('40'), cobranca=Servico.ISENTO)

    def test_recusar_e_cancelar(self):
        s = self.pedir()
        with self.assertRaises(ValidationError):
            servicos.recusar(s, self.admin, '')
        servicos.recusar(s, self.admin, 'Área alagada, sem acesso.')
        self.assertEqual(s.status, Servico.RECUSADO)
        executado = self.executado()
        with self.assertRaises(ValidationError):
            servicos.cancelar(executado, self.ana.user, 'Desisti')

    def test_revisao_e_custos(self):
        self.assertFalse(self.trator.revisao_vencida(), 'sem revisão registrada não há de onde contar')
        ontem = self.hoje - timedelta(days=1)
        Manutencao.objects.create(equipamento=self.trator, tipo=Manutencao.REVISAO, inicio=ontem, fim=ontem,
                                  horimetro=D('950'), custo=D('800'), descricao='Revisão 950 h',
                                  registrado_por=self.admin)
        self.assertTrue(self.trator.revisao_vencida(), '950 + 250 = 1200 = horímetro atual')
        s = self.executado()
        servicos.responder_cooperado(s, 'confirmar')
        servicos.conferir(s, self.admin, horas_cobradas=D('3.5'), taxa_deslocamento=D('40'), cobranca=Servico.EXTRATO)
        custos = servicos.custos(self.trator, self.hoje.year)
        self.assertEqual((custos['horas'], custos['combustivel'], custos['manutencao'], custos['cobrado']),
                         (D('3.5'), D('130'), D('800'), D('565.00')))


class TelasTests(Base):
    def test_cooperado_pede_confirma_e_ve_comprovante(self):
        self.client.force_login(self.ana.user)
        self.assertContains(self.client.get(reverse('meus_servicos')), 'Lavração — R$ 150,00/h')
        self.client.post(reverse('meus_servicos'), {'tipo': self.lavracao.pk, 'talhao': self.talhao.pk,
                                                    'prioridade': 'normal', 'area_estimada': '1,5'})
        s = Servico.objects.get()
        self.assertEqual((s.cooperado, s.propriedade, s.area_estimada), (self.ana, self.sitio, D('1.5')))

        servicos.agendar(s, self.admin, data=self.hoje, trator=self.trator, operador=self.operador)
        servicos.registrar_execucao(s, self.operador, executado_em=self.hoje, horimetro_inicial=D('1200'),
                                    horimetro_final=D('1202'), combustivel_valor=D('99'))
        portal = self.client.get(reverse('portal'))
        self.assertContains(portal, 'Confirme o serviço de trator')
        self.assertContains(portal, 'Trator (1)')
        pagina = self.client.get(reverse('meu_servico', args=[s.pk]))
        self.assertContains(pagina, 'R$ 340,00')
        self.assertNotContains(pagina, 'R$ 99,00', msg_prefix='combustível não aparece ao cooperado')
        self.client.post(reverse('meu_servico', args=[s.pk]), {'acao': 'confirmar'})
        s.refresh_from_db()
        self.assertEqual(s.status, Servico.CONFIRMADO)

        comprovante = reverse('servico_trator_comprovante', args=[s.pk])
        self.assertEqual(self.client.get(comprovante).status_code, 404, 'só depois de conferido')
        servicos.conferir(s, self.admin, horas_cobradas=D('2'), taxa_deslocamento=D('40'), cobranca=Servico.EXTRATO)
        self.assertContains(self.client.get(comprovante), 'Descontado no extrato')

        self.client.force_login(self.beto.user)
        self.assertEqual(self.client.get(comprovante).status_code, 404)
        self.assertEqual(self.client.get(reverse('meu_servico', args=[s.pk])).status_code, 404)

    def test_cooperado_cancela(self):
        s = self.pedir()
        self.client.force_login(self.ana.user)
        self.client.post(reverse('meu_servico', args=[s.pk]), {'acao': 'cancelar', 'motivo': 'Choveu'})
        s.refresh_from_db()
        self.assertEqual((s.status, s.motivo), (Servico.CANCELADO, 'Choveu'))

    def test_operador_so_ve_o_trator(self):
        s = self.agendado()
        self.client.force_login(self.operador)
        self.assertRedirects(self.client.get(reverse('inicio')), reverse('trator'))
        for nome in ('admin_painel', 'clientes_lista', 'cooperados_lista', 'distribuir', 'solicitacoes'):
            self.assertEqual(self.client.get(reverse(nome)).status_code, 403, nome)
        agenda = self.client.get(reverse('trator'))
        self.assertContains(agenda, 'Meus serviços agendados')
        self.assertContains(agenda, s.protocolo())
        self.assertNotContains(agenda, '>Painel<')

        url = reverse('servico_trator', args=[s.pk])
        self.assertEqual(self.client.post(url, {'acao': 'conferir'}).status_code, 403)
        self.assertEqual(self.client.post(url, {'acao': 'agendar'}).status_code, 403)
        self.client.post(url, {'acao': 'execucao', 'execucao-executado_em': self.hoje.isoformat(),
                               'execucao-horimetro_inicial': '1200,0', 'execucao-horimetro_final': '1204,5',
                               'execucao-dias': '1'})
        s.refresh_from_db()
        self.assertEqual((s.status, s.horas(), s.registrado_por), (Servico.EXECUTADO, D('4.5'), self.operador))

    def test_equipe_agenda_e_confere_pelas_telas(self):
        s = self.pedir()
        self.client.force_login(self.admin)
        url = reverse('servico_trator', args=[s.pk])
        self.client.post(url, {'acao': 'agendar', 'agenda-data': self.hoje.isoformat(), 'agenda-trator': self.trator.pk,
                               'agenda-operador': self.operador.pk})
        s.refresh_from_db()
        self.assertEqual((s.status, s.valor_hora, s.taxa_deslocamento), (Servico.AGENDADO, D('150'), D('40')))
        servicos.registrar_execucao(s, self.operador, executado_em=self.hoje, horimetro_inicial=D('1200'),
                                    horimetro_final=D('1201'))
        servicos.responder_cooperado(s, 'confirmar')
        self.client.post(url, {'acao': 'conferir', 'conferir-horas_cobradas': '1,0',
                               'conferir-taxa_deslocamento': '40,00', 'conferir-cobranca': 'extrato'})
        s.refresh_from_db()
        self.assertEqual((s.status, s.lancamento.valor), (Servico.CONFERIDO, D('190.00')))

    def test_telas_abrem(self):
        s = self.executado()
        Manutencao.objects.create(equipamento=self.grade, tipo=Manutencao.CORRETIVA, inicio=self.hoje,
                                  descricao='Disco quebrado', registrado_por=self.admin)
        self.client.force_login(self.admin)
        for url in (reverse('trator'), reverse('servicos_trator'), reverse('servicos_trator') + '?situacao=executado&q=T1',
                    reverse('servico_trator_novo'), reverse('servico_trator', args=[s.pk]),
                    reverse('equipamentos'), reverse('equipamento_novo'), reverse('equipamento', args=[self.trator.pk]),
                    reverse('equipamento', args=[self.grade.pk]), reverse('equipamento_editar', args=[self.trator.pk]),
                    reverse('trator_precos'), reverse('trator_preco_editar', args=[self.lavracao.pk])):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertContains(self.client.get(reverse('trator')), 'Grade 14 discos</a> em manutenção')

    def test_precos_e_liberar_equipamento(self):
        self.client.force_login(self.admin)
        self.client.post(reverse('trator_precos'), {'form': 'taxa', 'taxa_deslocamento': '55,00'})
        self.client.post(reverse('trator_precos'), {'form': 'tipo', 'nome': 'Roçada', 'valor_hora': '120,00',
                                                    'ativo': 'on'})
        self.assertEqual(Configuracao.atual().taxa_deslocamento, D('55'))
        self.assertTrue(TipoServico.objects.filter(nome='Roçada', valor_hora=D('120')).exists())

        url = reverse('equipamento', args=[self.trator.pk])
        self.client.post(url, {'tipo': 'corretiva', 'inicio': date.today().isoformat(), 'descricao': 'Pneu'})
        manutencao = Manutencao.objects.get()
        self.assertIsNone(manutencao.fim)
        self.client.post(url, {'liberar': manutencao.pk})
        manutencao.refresh_from_db()
        self.assertIsNotNone(manutencao.fim)

        self.client.force_login(self.operador)
        self.assertEqual(self.client.get(reverse('trator_precos')).status_code, 403)
