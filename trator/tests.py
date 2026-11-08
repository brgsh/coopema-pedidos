from pedidos.offline_testutils import login_offline
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from tempfile import TemporaryDirectory

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from cooperados.models import Cooperado, Propriedade, Talhao, UnidadeProdutiva, VinculoUnidade
from fornecimentos import servicos as fornecimentos
from fornecimentos.models import Lancamento
from pedidos.models import MembroEquipe

from . import servicos
from .models import (Configuracao, Equipamento, Manutencao, OrdemServico, PerguntaChecklist, Registro, Servico,
                     TipoServico, Vistoria)

D = Decimal


def foto(nome='foto.jpg'):
    return SimpleUploadedFile(nome, b'\xff\xd8\xff fake jpeg', content_type='image/jpeg')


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
                 'talhao': self.talhao, 'area_estimada': D('1.5'), 'data_desejada': self.hoje,
                 'hora_desejada': time(9, 0), **extra}
        return servicos.solicitar(**dados)

    def agendado(self, **extra):
        s = self.pedir(**extra)
        servicos.agendar(s, self.admin, data=self.hoje, hora=time(8, 0), trator=self.trator, implemento=self.grade,
                         operador=self.operador)
        return s

    def vistoriar(self, equipamento, dia=None, usuario=None, **extra):
        """Vistoria da manhã aprovada (com o horímetro atual, se for trator)."""
        capturado = extra.pop('capturado_em', None)
        if dia is not None and capturado is None:
            capturado = timezone.make_aware(datetime.combine(dia, time(7, 0)))
        dados = {'latitude': D('-29.800000'), 'longitude': D('-50.900000'), 'foto': foto('equipamento.jpg'),
                 'capturado_em': capturado}
        if equipamento.tipo == Equipamento.TRATOR:
            dados.update(horimetro=equipamento.horimetro, foto_horimetro=foto('horimetro.jpg'))
        dados.update(extra)
        return servicos.registrar_vistoria(equipamento, usuario or self.operador, **dados)

    def etapa(self, servico, horimetro, usuario=None, vistoriar=True, **extra):
        """Registra a próxima etapa da OS em aberto, com fotos e GPS (faz a vistoria do dia se faltar)."""
        ordem = servicos.ordem_atual(servico)
        if vistoriar:
            dia = timezone.localtime(extra['capturado_em']).date() if extra.get('capturado_em') else self.hoje
            for equipamento in filter(None, (servico.trator, servico.implemento)):
                equipamento.refresh_from_db()
                if not Vistoria.do_dia(equipamento, dia) and not equipamento.parado_em(dia):
                    self.vistoriar(equipamento, dia)
        dados = {'horimetro': D(horimetro), 'latitude': D('-29.880000'), 'longitude': D('-50.990000'),
                 'precisao': 8, 'foto_trator': foto(), 'foto_horimetro': foto('horimetro.jpg'), **extra}
        registro, avisos = servicos.registrar_etapa(ordem, usuario or self.operador, **dados)
        servico.refresh_from_db()
        return registro, avisos

    def fazer(self, s, inicial='1200.0', final='1203.5', **fim):
        """Um dia completo: saída, início e fim."""
        self.etapa(s, inicial)
        self.etapa(s, inicial)
        self.etapa(s, final, **fim)
        return s

    def executado(self, inicial='1200.0', final='1203.5'):
        return self.fazer(self.agendado(), inicial, final, combustivel_litros=D('20'), combustivel_valor=D('130'))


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
        self.fazer(s, '1200', '1202')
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
        s1, s2 = self.pedir(data_desejada=amanha), self.pedir(data_desejada=amanha)
        self.assertEqual(servicos.agendar(s1, self.admin, data=amanha, hora=time(8, 0), trator=self.trator), [])
        avisos = servicos.agendar(s2, self.admin, data=amanha, hora=time(14, 0), trator=self.trator)
        self.assertIn(s1.protocolo(), avisos[0])

    def test_horimetro(self):
        s = self.agendado()
        _, avisos = self.etapa(s, '1100')
        self.assertIn('menor que o último registrado no Massey', avisos[0])
        with self.assertRaisesMessage(ValidationError, 'não pode ser menor'):
            self.etapa(s, '1099')
        self.etapa(s, '1101')
        with self.assertRaisesMessage(ValidationError, 'maior que o do início'):
            self.etapa(s, '1101')
        self.etapa(s, '1102')
        self.trator.refresh_from_db()
        self.assertEqual(self.trator.horimetro, D('1200.0'), 'horímetro do trator não volta para trás')
        self.assertEqual(s.horas(), D('1'), 'horas contam do início ao fim, não da saída')

    def test_divergencia(self):
        s = self.executado()
        with self.assertRaises(ValidationError):
            servicos.responder_cooperado(s, 'divergencia', '')
        servicos.responder_cooperado(s, 'divergencia', 'Foram 3 horas, não 3,5.')
        with self.assertRaisesMessage(ValidationError, 'divergência'):
            servicos.conferir(s, self.admin, horas_cobradas=D('3'), taxa_deslocamento=D('40'), cobranca=Servico.EXTRATO)
        servicos.conferir(s, self.admin, horas_cobradas=D('3'), taxa_deslocamento=D('0'), cobranca=Servico.A_PARTE,
                          motivo='Conferido com o cooperado; vizinho do galpão, sem deslocamento')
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
        login_offline(self.client, self.ana.user)
        self.assertContains(self.client.get(reverse('meus_servicos')), 'Lavração — R$ 150,00/h')
        self.client.post(reverse('meus_servicos'), {'tipo': self.lavracao.pk, 'talhao': self.talhao.pk,
                                                    'prioridade': 'normal', 'area_estimada': '1,5',
                                                    'data_desejada': self.hoje.isoformat(), 'hora_desejada': '08:30'})
        s = Servico.objects.get()
        self.assertEqual((s.cooperado, s.propriedade, s.area_estimada), (self.ana, self.sitio, D('1.5')))

        servicos.agendar(s, self.admin, data=self.hoje, hora=time(8, 30), trator=self.trator, operador=self.operador)
        self.fazer(s, '1200', '1202', combustivel_valor=D('99'))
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

        login_offline(self.client, self.beto.user)
        self.assertEqual(self.client.get(comprovante).status_code, 404)
        self.assertEqual(self.client.get(reverse('meu_servico', args=[s.pk])).status_code, 404)

    def test_cooperado_cancela(self):
        s = self.pedir()
        login_offline(self.client, self.ana.user)
        self.client.post(reverse('meu_servico', args=[s.pk]), {'acao': 'cancelar', 'motivo': 'Choveu'})
        s.refresh_from_db()
        self.assertEqual((s.status, s.motivo), (Servico.CANCELADO, 'Choveu'))

    def test_operador_so_ve_o_trator(self):
        s = self.agendado()
        login_offline(self.client, self.operador)
        self.assertRedirects(self.client.get(reverse('inicio')), reverse('trator'))
        for nome in ('admin_painel', 'clientes_lista', 'cooperados_lista', 'distribuir', 'solicitacoes'):
            self.assertEqual(self.client.get(reverse(nome)).status_code, 403, nome)
        agenda = self.client.get(reverse('trator'))
        self.assertContains(agenda, 'Meus serviços')
        self.assertContains(agenda, s.protocolo())
        self.assertNotContains(agenda, '>Painel<')

        url = reverse('servico_trator', args=[s.pk])
        self.assertEqual(self.client.post(url, {'acao': 'conferir'}).status_code, 403)
        self.assertEqual(self.client.post(url, {'acao': 'agendar'}).status_code, 403)

        self.assertRedirects(self.client.get(reverse('ordem_do_dia', args=[s.pk])), reverse('executar', args=[s.pk]))
        tela = self.client.get(reverse('executar', args=[s.pk]))
        self.assertContains(tela, 'Tirar foto')
        self.assertContains(tela, 'execucao.js')
        self.assertEqual(tela.context['estado']['proxima'], 'saida')

        enviar = reverse('executar_enviar', args=[s.pk])
        sem_vistoria = self.client.post(enviar, {'etapa': 'saida', 'dia': '1', 'horimetro': '1200,0', 'chave': 'z0',
                                                 'foto_trator': foto(), 'latitude': '-29.88', 'longitude': '-50.99'})
        self.assertIn('vistoria da manhã do Massey', sem_vistoria.json()['erros'][0])
        self.vistoriar(self.trator)
        self.vistoriar(self.grade)
        gps = {'latitude': '-29.88', 'longitude': '-50.99', 'precisao': '10'}
        sem_gps = self.client.post(enviar, {'etapa': 'saida', 'dia': '1', 'horimetro': '1200,0', 'foto_trator': foto(),
                                            'chave': 'a0'})
        self.assertEqual(sem_gps.status_code, 400)
        self.assertIn('localização', ' '.join(sem_gps.json()['erros']))
        fora = self.client.post(enviar, {'etapa': 'fim', 'dia': '1', 'horimetro': '1200,0', 'foto_trator': foto(),
                                         'foto_horimetro': foto(), 'continua': 'nao', 'chave': 'a1', **gps})
        self.assertIn('fora de ordem', fora.json()['erros'][0])
        for chave, etapa, horimetro in (('c1', 'saida', '1200,0'), ('c2', 'inicio', '1200,5'), ('c3', 'fim', '1204,5')):
            r = self.client.post(enviar, {'etapa': etapa, 'dia': '1', 'horimetro': horimetro, 'foto_trator': foto(),
                                          'foto_horimetro': foto(), 'continua': 'nao', 'chave': chave, **gps})
            self.assertTrue(r.json()['ok'], r.content)
        # O celular reenviou o último (perdeu a resposta): não duplica nem dá erro.
        de_novo = self.client.post(enviar, {'etapa': 'fim', 'dia': '1', 'chave': 'c3'})
        self.assertTrue(de_novo.json()['ok'])
        s.refresh_from_db()
        self.assertEqual((s.status, s.horas(), s.registrado_por), (Servico.EXECUTADO, D('4.0'), self.operador))
        self.assertEqual(Registro.objects.count(), 3)
        self.assertContains(self.client.get(reverse('ordem_imprimir', args=[s.ordens.get().pk])), 'Cooperado')

    def test_outro_operador_nao_registra(self):
        s = self.agendado()
        outro = User.objects.create_user('joao', password='x', is_staff=True)
        MembroEquipe.objects.create(user=outro, perfil='operador')
        with self.assertRaisesMessage(ValidationError, 'outro operador'):
            self.etapa(s, '1200', usuario=outro)
        login_offline(self.client, outro)
        self.assertEqual(self.client.get(reverse('executar', args=[s.pk])).status_code, 403)
        r = self.client.post(reverse('executar_enviar', args=[s.pk]), {'etapa': 'saida', 'dia': '1', 'chave': 'x'})
        self.assertIn('outro operador', r.json()['erros'][0])

    def test_equipe_agenda_e_confere_pelas_telas(self):
        s = self.pedir()
        login_offline(self.client, self.admin)
        url = reverse('servico_trator', args=[s.pk])
        self.client.post(url, {'acao': 'agendar', 'agenda-data': self.hoje.isoformat(), 'agenda-hora': '14:00',
                               'agenda-trator': self.trator.pk,
                               'agenda-operador': self.operador.pk})
        s.refresh_from_db()
        self.assertEqual((s.status, s.valor_hora, s.taxa_deslocamento), (Servico.AGENDADO, D('150'), D('40')))
        self.fazer(s, '1200', '1201')
        servicos.responder_cooperado(s, 'confirmar')
        self.client.post(url, {'acao': 'conferir', 'conferir-horas_cobradas': '1,0',
                               'conferir-taxa_deslocamento': '40,00', 'conferir-cobranca': 'extrato'})
        s.refresh_from_db()
        self.assertEqual((s.status, s.lancamento.valor), (Servico.CONFERIDO, D('190.00')))

    def test_telas_abrem(self):
        s = self.executado()
        Manutencao.objects.create(equipamento=self.grade, tipo=Manutencao.CORRETIVA, inicio=self.hoje,
                                  descricao='Disco quebrado', registrado_por=self.admin)
        login_offline(self.client, self.admin)
        for url in (reverse('trator'), reverse('servicos_trator'), reverse('servicos_trator') + '?situacao=executado&q=T1',
                    reverse('servico_trator_novo'), reverse('servico_trator', args=[s.pk]),
                    reverse('equipamentos'), reverse('equipamento_novo'), reverse('equipamento', args=[self.trator.pk]),
                    reverse('equipamento', args=[self.grade.pk]), reverse('equipamento_editar', args=[self.trator.pk]),
                    reverse('trator_precos'), reverse('trator_preco_editar', args=[self.lavracao.pk])):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertContains(self.client.get(reverse('trator')), 'Grade 14 discos</a> em manutenção')
        for url in (reverse('trator_checklist'), reverse('ordem_servico', args=[s.ordens.get().pk]),
                    reverse('ordem_imprimir', args=[s.ordens.get().pk])):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        registro = Registro.objects.first()
        self.assertEqual(self.client.get(reverse('registro_foto', args=[registro.pk, 'trator'])).status_code, 200)
        login_offline(self.client, self.beto.user)
        self.assertEqual(self.client.get(reverse('registro_foto', args=[registro.pk, 'trator'])).status_code, 404)
        self.assertEqual(self.client.get(reverse('ordem_imprimir', args=[s.ordens.get().pk])).status_code, 404)

    def test_precos_e_liberar_equipamento(self):
        login_offline(self.client, self.admin)
        self.client.post(reverse('trator_precos'), {'form': 'taxa', 'taxa_deslocamento': '55,00',
                                                    'expediente_inicio': '08:00', 'expediente_fim': '19:00',
                                                    'pausa_inicio': '12:00', 'pausa_fim': '14:00'})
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

        login_offline(self.client, self.operador)
        self.assertEqual(self.client.get(reverse('trator_precos')).status_code, 403)


class OrdemServicoTests(Base):
    def test_varios_dias_com_trator_na_propriedade(self):
        s = self.agendado()
        self.etapa(s, '1200')                       # saída
        self.etapa(s, '1200.4')                     # início no local (0,4 h de deslocamento)
        self.etapa(s, '1206.4', continua=True, combustivel_litros=D('30'))
        dia1, dia2 = s.ordens.order_by('dia')
        self.assertEqual((s.status, dia1.status, dia2.status), (Servico.ANDAMENTO, 'finalizada', 'aberta'))
        self.assertFalse(dia2.precisa_saida)
        self.assertEqual(dia2.proxima_etapa(), Registro.INICIO, 'trator dormiu lá: começa direto no início')
        self.assertEqual(dia2.numero(), f'{s.protocolo()}-2')

        with self.assertRaisesMessage(ValidationError, 'não pode ser menor'):
            self.etapa(s, '1206')
        self.etapa(s, '1206.4')
        self.etapa(s, '1210.4', combustivel_litros=D('20'), area_atendida=D('3'))
        self.assertEqual(s.status, Servico.EXECUTADO)
        self.assertEqual((s.horas(), s.dias, s.combustivel_litros, s.area_atendida), (D('10'), 2, D('50'), D('3')))
        self.assertEqual((s.horimetro_inicial, s.horimetro_final), (D('1200.4'), D('1210.4')))
        self.assertEqual(s.valor_total(), D('1540.00'), '10 h × 150 + uma taxa de deslocamento')
        with self.assertRaises(ValidationError):
            servicos.registrar_etapa(dia2, self.operador, horimetro=D('1211'), latitude=D('0'), longitude=D('0'),
                                     foto_trator=foto(), foto_horimetro=foto())

    def test_fotos_e_gps_obrigatorios(self):
        s = self.agendado()
        with self.assertRaisesMessage(ValidationError, 'GPS'):
            self.etapa(s, '1200', latitude=None)
        _, avisos = self.etapa(s, '1200', foto_horimetro=None)  # na saída a foto do horímetro é opcional
        self.assertEqual(avisos, [])
        with self.assertRaisesMessage(ValidationError, 'foto do horímetro'):
            self.etapa(s, '1200', foto_horimetro=None)
        with self.assertRaisesMessage(ValidationError, 'foto do trator'):
            self.etapa(s, '1200', foto_trator=None)

    def test_checklist(self):
        freio = PerguntaChecklist.objects.create(texto='Freio funcionando?', esperada='sim', bloqueia=True, ordem=1)
        oleo = PerguntaChecklist.objects.create(texto='Nível do óleo ok?', esperada='sim', ordem=2)
        diesel = PerguntaChecklist.objects.create(texto='Litros no tanque', tipo=PerguntaChecklist.NUMERO,
                                                  na_saida=False, no_fim=True)
        PerguntaChecklist.objects.create(texto='Só na roçada', ativa=True).servicos.add(
            TipoServico.objects.create(nome='Roçada', valor_hora=D('100')))
        self.assertEqual(list(PerguntaChecklist.para(Registro.SAIDA, self.lavracao)), [freio, oleo])

        s = self.agendado()
        with self.assertRaisesMessage(ValidationError, 'Responda o checklist'):
            self.etapa(s, '1200')
        with self.assertRaisesMessage(ValidationError, 'Não siga com o serviço: Freio funcionando?'):
            self.etapa(s, '1200', respostas={str(freio.pk): 'nao', str(oleo.pk): 'sim'})
        self.assertFalse(Registro.objects.exists())

        registro, avisos = self.etapa(s, '1200', respostas={str(freio.pk): 'sim', str(oleo.pk): 'nao'})
        self.assertTrue(registro.alerta)
        self.assertIn('COOPEMA foi avisada', avisos[0])
        self.assertEqual(registro.checklist[1], {'pergunta': 'Nível do óleo ok?', 'tipo': 'sim_nao', 'resposta': 'nao',
                                                 'alerta': True})
        freio.texto = 'Freio de mão funcionando?'
        freio.save()
        registro.refresh_from_db()
        self.assertEqual(registro.checklist[0]['pergunta'], 'Freio funcionando?', 'guarda a pergunta como era')

        self.etapa(s, '1200.5', respostas={str(freio.pk): 'sim', str(oleo.pk): 'sim', str(diesel.pk): '80'})
        registro, _ = self.etapa(s, '1203', respostas={str(diesel.pk): '55,5'})
        self.assertEqual(registro.checklist, [{'pergunta': 'Litros no tanque', 'tipo': 'numero', 'resposta': '55.5',
                                               'alerta': False}])

    def test_tela_do_checklist(self):
        login_offline(self.client, self.admin)
        self.client.post(reverse('trator_checklist'), {'texto': 'Pneus calibrados?', 'tipo': 'sim_nao', 'na_saida': 'on',
                                                       'obrigatoria': 'on', 'esperada': 'sim', 'ordem': '1',
                                                       'ativa': 'on'})
        self.assertTrue(PerguntaChecklist.objects.filter(texto='Pneus calibrados?', na_saida=True, no_inicio=False).exists())
        resposta = self.client.post(reverse('trator_checklist'), {'texto': 'Sem momento', 'tipo': 'sim_nao', 'ordem': '1'})
        self.assertContains(resposta, 'Marque pelo menos um momento')
        s = self.agendado()
        tela = self.client.get(reverse('executar', args=[s.pk]))
        self.assertContains(tela, 'Pneus calibrados?')
        self.assertContains(tela, 'data-bloqueia=""')
        login_offline(self.client, self.operador)
        self.assertEqual(self.client.get(reverse('trator_checklist')).status_code, 403)


class SemInternetTests(Base):
    def test_registro_enviado_depois_vale_pela_hora_do_celular(self):
        from datetime import datetime, time
        s = self.agendado()
        ontem = timezone.make_aware(datetime.combine(self.hoje - timedelta(days=1), time(7, 30)))
        registro, _ = self.etapa(s, '1200', capturado_em=ontem, chave='k1')
        self.assertEqual(registro.capturado_em, ontem)
        self.assertTrue(registro.enviado_depois())
        self.assertEqual(registro.ordem.data, self.hoje - timedelta(days=1), 'o dia é o do registro, não o do envio')
        mesmo, _ = self.etapa(s, '1999', chave='k1')
        self.assertEqual(mesmo.pk, registro.pk, 'mesma chave: não grava de novo')

        futuro, _ = self.etapa(s, '1200.5', capturado_em=timezone.now() + timedelta(days=2))
        self.assertLessEqual(futuro.capturado_em, timezone.now(), 'relógio adiantado vale como agora')

    def test_etapa_esperada(self):
        s = self.agendado()
        with self.assertRaisesMessage(ValidationError, 'esperava "Saída"'):
            self.etapa(s, '1200', etapa=Registro.INICIO)

    def test_app_instalavel(self):
        resposta = self.client.get('/sw.js')
        self.assertEqual(resposta['Content-Type'], 'application/javascript')
        self.assertContains(resposta, 'executar')
        self.assertContains(resposta, 'fila-nucleo')
        self.assertContains(resposta, "'sync'")
        import json
        manifesto = json.loads(self.client.get('/manifest.webmanifest').content)
        self.assertEqual((manifesto['display'], manifesto['start_url']), ('standalone', '/'))
        self.assertEqual({i['purpose'] for i in manifesto['icons']}, {'any', 'maskable'})
        self.assertContains(self.client.get('/offline/'), 'Sem internet')

        # Quem precisa trocar a senha também recebe os arquivos do app (não são redirecionados).
        self.ana.user.cooperado.trocar_senha = True
        self.ana.save()
        self.client.force_login(self.ana.user)
        self.assertEqual(self.client.get('/sw.js').status_code, 200)
        self.assertEqual(self.client.get('/manifest.webmanifest').status_code, 200)
        self.assertEqual(self.client.get('/_offline/contexto/').status_code, 302)

    def test_service_worker_e_fila(self):
        login_offline(self.client, self.operador)
        pagina = self.client.get(reverse('trator'))
        self.assertContains(pagina, 'fila-nucleo.js')
        self.assertContains(pagina, 'rel="manifest"')
        login_offline(self.client, self.ana.user)
        portal = self.client.get(reverse('portal'))
        self.assertContains(portal, 'fila.js', msg_prefix='o produtor também registra sem internet (caderno)')
        self.assertContains(portal, 'app.js')


class HorarioTests(Base):
    def test_horarios_do_expediente(self):
        configuracao = Configuracao.atual()
        horarios = [h.strftime('%H:%M') for h in configuracao.horarios()]
        self.assertEqual(horarios[0], '08:00')
        self.assertEqual(horarios[-1], '18:30')
        self.assertIn('11:30', horarios)
        self.assertNotIn('12:00', horarios)
        self.assertNotIn('13:30', horarios)
        self.assertIn('14:00', horarios)
        self.assertEqual(len(horarios), 18)

    def test_pedido_exige_data_futura_e_horario_valido(self):
        with self.assertRaisesMessage(ValidationError, 'fora do atendimento'):
            self.pedir(hora_desejada=time(12, 30))
        with self.assertRaisesMessage(ValidationError, 'fora do atendimento'):
            self.pedir(hora_desejada=time(19, 0))
        with self.assertRaisesMessage(ValidationError, 'já passou'):
            self.pedir(data_desejada=self.hoje - timedelta(days=1))
        with self.assertRaisesMessage(ValidationError, 'antes da data desejada'):
            self.pedir(data_desejada=self.hoje + timedelta(days=5), data_limite=self.hoje + timedelta(days=2))
        futuro = self.pedir(data_desejada=self.hoje + timedelta(days=60), hora_desejada=time(14, 0),
                            data_limite=self.hoje + timedelta(days=65))
        self.assertEqual((futuro.hora_desejada, futuro.status), (time(14, 0), Servico.SOLICITADO))

    def test_agendamento_com_horario(self):
        s = self.pedir(data_desejada=self.hoje + timedelta(days=3), hora_desejada=time(9, 0))
        with self.assertRaisesMessage(ValidationError, 'fora do atendimento'):
            servicos.agendar(s, self.admin, data=self.hoje, hora=time(13, 0), trator=self.trator)
        avisos = servicos.agendar(s, self.admin, data=self.hoje, hora=time(16, 0), trator=self.trator)
        self.assertIn('Fora do que o produtor pediu', avisos[0])
        self.assertEqual(s.hora_agendada, time(16, 0))
        self.assertIn('às 16:00', s.history.first().history_change_reason)

    def test_expediente_configuravel(self):
        login_offline(self.client, self.admin)
        self.client.post(reverse('trator_precos'), {'form': 'taxa', 'taxa_deslocamento': '40,00',
                                                    'expediente_inicio': '07:00', 'expediente_fim': '17:00',
                                                    'pausa_inicio': '', 'pausa_fim': ''})
        configuracao = Configuracao.atual()
        self.assertEqual([h.strftime('%H:%M') for h in configuracao.horarios()][:2], ['07:00', '07:30'])
        self.assertIn(time(12, 0), configuracao.horarios(), 'sem intervalo')
        login_offline(self.client, self.ana.user)
        tela = self.client.get(reverse('meus_servicos'))
        self.assertContains(tela, '<option value="07:00">')
        self.assertContains(tela, 'das 07:00 às 17:00')

    def test_tela_do_produtor_mostra_horarios(self):
        login_offline(self.client, self.ana.user)
        tela = self.client.get(reverse('meus_servicos'))
        self.assertContains(tela, '<option value="11:30">')
        self.assertNotContains(tela, '<option value="12:00">')
        self.assertContains(tela, 'sem atendimento das 12:00 às 14:00')
        resposta = self.client.post(reverse('meus_servicos'), {'tipo': self.lavracao.pk, 'prioridade': 'normal',
                                                               'data_desejada': self.hoje.isoformat(),
                                                               'hora_desejada': '12:30'})
        self.assertFalse(Servico.objects.exists())
        self.assertContains(resposta, 'Horário de início')

    def test_propriedade_ganha_localizacao_no_primeiro_inicio(self):
        s = self.agendado()
        self.etapa(s, '1200', latitude=D('-29.000001'), longitude=D('-50.000001'))  # saída: na COOPEMA
        self.sitio.refresh_from_db()
        self.assertIsNone(self.sitio.latitude, 'a saída é na COOPEMA, não na propriedade')
        self.etapa(s, '1200.5', latitude=D('-29.880000'), longitude=D('-50.990000'))
        self.sitio.refresh_from_db()
        self.assertEqual((self.sitio.latitude, self.sitio.longitude), (D('-29.880000'), D('-50.990000')))


class VistoriaTests(Base):
    def test_sem_vistoria_nao_sai_nem_comeca(self):
        s = self.agendado()
        ontem = self.hoje - timedelta(days=1)
        as_ = lambda h: timezone.make_aware(datetime.combine(ontem, time(h, 0)))
        with self.assertRaisesMessage(ValidationError, 'vistoria da manhã do Massey'):
            self.etapa(s, '1200', vistoriar=False, capturado_em=as_(8))
        self.vistoriar(self.trator, ontem)
        with self.assertRaisesMessage(ValidationError, 'vistoria da manhã do Grade'):
            self.etapa(s, '1200', vistoriar=False, capturado_em=as_(8))
        self.vistoriar(self.grade, ontem)
        self.etapa(s, '1200', vistoriar=False, capturado_em=as_(8))     # saída
        self.etapa(s, '1200.5', vistoriar=False, capturado_em=as_(9))   # início no mesmo dia: a vistoria já vale
        self.etapa(s, '1203', vistoriar=False, capturado_em=as_(17), continua=True)
        # Hoje (o trator dormiu lá): sem deslocamento, mas a vistoria da manhã é de novo.
        self.assertEqual(servicos.ordem_atual(s).proxima_etapa(), Registro.INICIO, 'sem checklist de deslocamento')
        with self.assertRaisesMessage(ValidationError, 'vistoria da manhã'):
            self.etapa(s, '1203', vistoriar=False)
        self.vistoriar(self.trator)
        self.vistoriar(self.grade)
        self.etapa(s, '1203', vistoriar=False)

    def test_reprovacao_deixa_parado_ate_liberar(self):
        pneu = PerguntaChecklist.objects.create(texto='Pneus em ordem?', na_vistoria=True, na_saida=False,
                                                no_inicio=False, esperada='sim', bloqueia=True,
                                                tipo_equipamento='trator')
        vistoria, avisos = self.vistoriar(self.trator, respostas={str(pneu.pk): 'nao'}, observacoes='Furado')
        self.assertTrue(vistoria.reprovada)
        self.assertIn('REPROVADO', avisos[0])
        self.assertIn('Pneus em ordem?', vistoria.manutencao.descricao)
        self.assertTrue(self.trator.parado_em(self.hoje))
        s = self.pedir()
        with self.assertRaisesMessage(ValidationError, 'em manutenção'):
            servicos.agendar(s, self.admin, data=self.hoje, hora=time(8, 0), trator=self.trator)
        with self.assertRaisesMessage(ValidationError, 'está parado'):
            self.vistoriar(self.trator, respostas={str(pneu.pk): 'sim'})

        # A equipe conserta e libera; o operador refaz a vistoria e ela passa a valer.
        vistoria.manutencao.fim = self.hoje - timedelta(days=1)
        vistoria.manutencao.save()
        nova, _ = self.vistoriar(self.trator, respostas={str(pneu.pk): 'sim'})
        self.assertFalse(nova.reprovada)
        self.assertEqual(Vistoria.do_dia(self.trator, self.hoje), nova)

    def test_perguntas_por_equipamento(self):
        geral = PerguntaChecklist.objects.create(texto='Limpo?', na_vistoria=True)
        so_trator = PerguntaChecklist.objects.create(texto='Óleo do motor?', na_vistoria=True, tipo_equipamento='trator')
        so_grade = PerguntaChecklist.objects.create(texto='Discos inteiros?', na_vistoria=True)
        so_grade.equipamentos.add(self.grade)
        PerguntaChecklist.objects.create(texto='Só no serviço', na_vistoria=False)
        self.assertEqual(set(PerguntaChecklist.da_vistoria(self.trator)), {geral, so_trator})
        self.assertEqual(set(PerguntaChecklist.da_vistoria(self.grade)), {geral, so_grade})
        with self.assertRaisesMessage(ValidationError, 'Responda o checklist'):
            self.vistoriar(self.grade, respostas={str(geral.pk): 'sim'})

    def test_trator_exige_horimetro_e_foto_implemento_nao(self):
        with self.assertRaisesMessage(ValidationError, 'horímetro'):
            self.vistoriar(self.trator, foto_horimetro=None)
        vistoria, _ = self.vistoriar(self.grade)
        self.assertIsNone(vistoria.horimetro)
        with self.assertRaisesMessage(ValidationError, 'GPS'):
            self.vistoriar(self.trator, latitude=None)

    def test_uma_por_dia_e_horimetro_atualiza(self):
        primeira, _ = self.vistoriar(self.trator, horimetro=D('1210'))
        self.trator.refresh_from_db()
        self.assertEqual(self.trator.horimetro, D('1210'))
        segunda, avisos = self.vistoriar(self.trator)
        self.assertEqual(segunda, primeira)
        self.assertIn('já tinha vistoria hoje', avisos[0])

    def test_telas(self):
        PerguntaChecklist.objects.create(texto='Freio?', na_vistoria=True, esperada='sim', bloqueia=True)
        login_offline(self.client, self.operador)
        agenda = self.client.get(reverse('trator'))
        self.assertContains(agenda, 'Vistoria da manhã de hoje')
        self.assertContains(agenda, 'Massey 275: falta')
        tela = self.client.get(reverse('vistoria'))
        self.assertContains(tela, 'Grade 14 discos')
        self.assertContains(tela, 'vistoria.js')
        self.assertContains(tela, 'data-bloqueia="1"')
        self.assertEqual(tela.content.decode().count('name="horimetro"'), 1, 'só o trator tem horímetro')

        url = reverse('vistoria_enviar', args=[self.trator.pk])
        pergunta = PerguntaChecklist.objects.get()
        dados = {'horimetro': '1200,0', 'latitude': '-29.8', 'longitude': '-50.9', 'chave': 'v1',
                 'foto': foto(), 'foto_horimetro': foto(), f'p_{pergunta.pk}': 'nao'}
        r = self.client.post(url, dados)
        self.assertTrue(r.json()['ok'])
        self.assertIn('REPROVADO', r.json()['avisos'][0])
        self.assertTrue(self.client.post(url, {'chave': 'v1'}).json()['ok'], 'reenvio não duplica')
        self.assertEqual(Vistoria.objects.count(), 1)
        self.assertContains(self.client.get(reverse('trator')), 'Massey 275: parado')

        login_offline(self.client, self.admin)
        pagina = self.client.get(reverse('equipamento', args=[self.trator.pk]))
        self.assertContains(pagina, 'Vistorias da manhã')
        self.assertContains(pagina, 'reprovado')
        v = Vistoria.objects.get()
        self.assertEqual(self.client.get(reverse('vistoria_foto', args=[v.pk, 'equipamento'])).status_code, 200)
        login_offline(self.client, self.ana.user)
        self.assertEqual(self.client.get(reverse('vistoria_foto', args=[v.pk, 'equipamento'])).status_code, 403)

    def test_execucao_mostra_situacao_das_vistorias(self):
        s = self.agendado()
        self.vistoriar(self.trator)
        login_offline(self.client, self.operador)
        estado = self.client.get(reverse('executar', args=[s.pk])).context['estado']
        self.assertEqual([e['nome'] for e in estado['equipamentos']], ['Massey 275', 'Grade 14 discos'])
        self.assertEqual(estado['vistorias']['estados'][str(self.trator.pk)], 'ok')
        self.assertEqual(estado['vistorias']['estados'][str(self.grade.pk)], 'pendente')
