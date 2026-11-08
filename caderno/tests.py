from pedidos.offline_testutils import login_offline
from datetime import date, time, timedelta
from decimal import Decimal
from tempfile import TemporaryDirectory

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from cooperados.models import Cooperado, Propriedade, Talhao, UnidadeProdutiva, VinculoUnidade
from pedidos.models import MembroEquipe, Produto
from trator import servicos as trator
from trator.models import Configuracao, Equipamento, Servico, TipoServico

from . import servicos
from .forms import AplicacaoForm, ColheitaForm
from .models import Aplicacao, Ciclo, Colheita, Cultura, OperacaoModelo, ResponsavelTecnico, Reuniao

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
        self.rt_user = User.objects.create_user('rt', password='x', is_staff=True, first_name='Rita')
        MembroEquipe.objects.create(user=self.rt_user, perfil='tecnico')
        self.rt = ResponsavelTecnico.objects.create(user=self.rt_user, nome='Rita Agrônoma', registro='RS-12345',
                                                    padrao=True)
        self.ana = self._cooperado('Ana', 'ana')
        self.beto = self._cooperado('Beto', 'beto')
        self.talhao = Talhao.objects.create(propriedade=Propriedade.objects.get(unidade__cooperados=self.ana),
                                            nome='Talhão 1', area_ha=D('2'))

        Configuracao.objects.create(pk=1, taxa_deslocamento=D('40'))
        self.lavracao = TipoServico.objects.create(nome='Lavração', valor_hora=D('150'))
        self.encanteirar = TipoServico.objects.create(nome='Encanteiramento', valor_hora=D('120'))
        self.alface = Cultura.objects.create(nome='Alface', sigla='alf', dias_ate_colheita=45, dias_de_colheita=10,
                                             produtividade=D('20000'),
                                             produto=Produto.objects.create(nome='Alface', unidade='maço'))
        OperacaoModelo.objects.create(cultura=self.alface, servico=self.lavracao, dias_antes=15, folga=5)
        OperacaoModelo.objects.create(cultura=self.alface, servico=self.encanteirar, dias_antes=2, folga=1)

    def _cooperado(self, nome, usuario):
        c = Cooperado.objects.create(user=User.objects.create_user(usuario, password='x'), nome=nome)
        unidade = UnidadeProdutiva.objects.create(nome=f'Família {nome}', caf_numero=f'CAF-{nome}')
        VinculoUnidade.objects.create(cooperado=c, unidade=unidade)
        Propriedade.objects.create(unidade=unidade, nome=f'Sítio {nome}')
        return c

    def daqui(self, dias):
        return (self.hoje + timedelta(days=dias)).isoformat()

    def linhas(self, *linhas):
        dados = {'form-TOTAL_FORMS': '5', 'form-INITIAL_FORMS': '0', 'form-MIN_NUM_FORMS': '0',
                 'form-MAX_NUM_FORMS': '1000'}
        for n, linha in enumerate(linhas):
            dados.update({f'form-{n}-{campo}': valor for campo, valor in linha.items()})
        return dados

    def compromisso(self, plantio=None, **extra):
        dados = {'cooperado': self.ana, 'usuario': self.rt_user, 'talhao': self.talhao, 'cultura': self.alface,
                 'area': D('0.5'), 'plantio_previsto': plantio or self.hoje + timedelta(days=30), **extra}
        return servicos.abrir_ciclo(**dados)

    def plantado(self, dias_atras=50):
        ciclo, _ = self.compromisso(plantio=self.hoje - timedelta(days=dias_atras))
        servicos.registrar_plantio(ciclo, self.ana.user, data=self.hoje - timedelta(days=dias_atras), forma='muda',
                                   origem_material='Viveiro Verde')
        return ciclo


class CicloTests(Base):
    def test_compromisso_gera_pedidos_de_trator_na_janela(self):
        reuniao = Reuniao.objects.create(data=self.hoje, titulo='Planejamento dezembro')
        plantio = self.hoje + timedelta(days=30)
        ciclo, avisos = self.compromisso(plantio=plantio, reuniao=reuniao)
        self.assertEqual((ciclo.status, ciclo.responsavel_tecnico), (Ciclo.PLANEJADO, self.rt))
        lavracao, encanteirar = ciclo.servicos_trator.order_by('data_desejada')
        self.assertEqual((lavracao.tipo, lavracao.data_desejada, lavracao.data_limite),
                         (self.lavracao, plantio - timedelta(days=15), plantio - timedelta(days=10)))
        self.assertEqual((encanteirar.data_desejada, encanteirar.data_limite),
                         (plantio - timedelta(days=2), plantio - timedelta(days=1)))
        self.assertEqual((lavracao.talhao, lavracao.area_estimada, lavracao.hora_desejada),
                         (self.talhao, D('0.5'), time(8, 0)))
        self.assertEqual(len([a for a in avisos if a.startswith('Trator pedido')]), 2)

    def test_operacao_que_ja_passou_nao_e_pedida(self):
        ciclo, avisos = self.compromisso(plantio=self.hoje + timedelta(days=3))
        self.assertEqual(ciclo.servicos_trator.count(), 1, 'a lavração (15 dias antes, folga 5) já passou')
        self.assertTrue(any('já passou' in a for a in avisos))

    def test_talhao_de_outro_cooperado(self):
        with self.assertRaisesMessage(ValidationError, 'não é de uma unidade'):
            self.compromisso(cooperado=self.beto)

    def test_reprogramar_leva_os_pedidos_e_cancelar_cancela(self):
        ciclo, _ = self.compromisso(plantio=self.hoje + timedelta(days=30))
        lavracao = ciclo.servicos_trator.get(tipo=self.lavracao)
        trator.agendar(lavracao, self.admin, data=lavracao.data_desejada, hora=time(8, 0),
                       trator=Equipamento.objects.create(nome='Massey'))
        avisos = servicos.reprogramar(ciclo, self.rt_user, self.hoje + timedelta(days=40), 'Chuva')
        encanteirar = ciclo.servicos_trator.get(tipo=self.encanteirar)
        self.assertEqual(encanteirar.data_desejada, self.hoje + timedelta(days=38))
        self.assertTrue(any('já está agendado' in a for a in avisos))
        servicos.cancelar_ciclo(ciclo, self.rt_user, 'Desistiu')
        self.assertEqual(set(ciclo.servicos_trator.values_list('status', flat=True)), {Servico.CANCELADO})
        with self.assertRaisesMessage(ValidationError, 'não recebe mais registros'):
            servicos.registrar_plantio(ciclo, self.ana.user, data=self.hoje, forma='muda', origem_material='x')

    def test_plantio_aplicacao_colheita_e_lote(self):
        ciclo = self.plantado()
        self.assertEqual(ciclo.status, Ciclo.PLANTADO)
        form = AplicacaoForm({'data': self.hoje.isoformat(), 'tipo': 'agrotoxico', 'produto': 'Mata Pulgão',
                              'dose': '300 mL/100 L', 'area': '0,5'})
        self.assertTrue(form.is_valid(), form.errors)
        with self.assertRaisesMessage(ValidationError, 'receituário'):
            servicos.registrar_aplicacao(ciclo, self.ana.user, form.save(commit=False))
        form = AplicacaoForm({'data': self.hoje.isoformat(), 'tipo': 'agrotoxico', 'produto': 'Mata Pulgão',
                              'dose': '300 mL/100 L', 'area': '0,5', 'receituario': 'RA-998', 'carencia': '7'})
        form.is_valid()
        servicos.registrar_aplicacao(ciclo, self.ana.user, form.save(commit=False))
        # A carência é só registro: a colheita no mesmo dia é aceita.
        colheita = servicos.registrar_colheita(ciclo, self.ana.user, ColheitaForm(
            {'data': self.hoje.isoformat(), 'quantidade': '120', 'destino': 'COOPEMA'}).save(commit=False))
        segunda = servicos.registrar_colheita(ciclo, self.ana.user, ColheitaForm(
            {'data': self.hoje.isoformat(), 'quantidade': '30', 'destino': 'COOPEMA'}).save(commit=False))
        self.assertEqual(colheita.lote, f'C{self.ana.pk:04d}-ALF-T{self.talhao.pk}-{self.hoje:%y%m%d}')
        self.assertEqual(segunda.lote, colheita.lote + '-2')
        ciclo.refresh_from_db()
        self.assertEqual((ciclo.status, ciclo.colhido()), (Ciclo.COLHENDO, D('150')))

    def test_colheita_exige_plantio_e_nao_aceita_futuro(self):
        ciclo, _ = self.compromisso()
        with self.assertRaisesMessage(ValidationError, 'Registre o plantio'):
            servicos.registrar_colheita(ciclo, self.ana.user, Colheita(data=self.hoje, quantidade=D('1')))
        with self.assertRaisesMessage(ValidationError, 'futuro'):
            servicos.registrar_plantio(ciclo, self.ana.user, data=self.hoje + timedelta(days=1), forma='muda',
                                       origem_material='x')

    def test_servico_de_trator_entra_no_caderno(self):
        ciclo, _ = self.compromisso(plantio=self.hoje + timedelta(days=16))
        lavracao = ciclo.servicos_trator.get(tipo=self.lavracao)
        massey = Equipamento.objects.create(nome='Massey', horimetro=D('100'))
        trator.agendar(lavracao, self.admin, data=self.hoje, hora=time(8, 0), trator=massey, operador=self.admin)
        foto = lambda: SimpleUploadedFile('f.jpg', b'\xff\xd8', content_type='image/jpeg')
        trator.registrar_vistoria(massey, self.admin, latitude=D('-29'), longitude=D('-50'), foto=foto(),
                                  horimetro=D('100'), foto_horimetro=foto())
        for h in ('100', '100.5', '103.5'):
            trator.registrar_etapa(trator.ordem_atual(lavracao), self.admin, horimetro=D(h), latitude=D('-29.8'),
                                   longitude=D('-50.9'), foto_trator=foto(), foto_horimetro=foto())
        operacao = ciclo.operacaos.get()
        self.assertEqual((operacao.tipo, operacao.horas, operacao.servico_trator), ('maquina', D('3'), lavracao))
        self.assertIn('Lavração', operacao.descricao)

    def test_previsao_de_colheita(self):
        ciclo = self.plantado(dias_atras=45)  # colheita começa hoje, por 10 dias
        semanas, linhas = servicos.previsao_colheita(self.hoje, semanas=4)
        self.assertEqual(linhas[0]['cultura'], self.alface)
        self.assertEqual(sum(linhas[0]['semanas']), D('10000'), '0,5 ha × 20.000 maços/ha')
        self.assertEqual(linhas[0]['produtores'], [self.ana])
        self.assertEqual(ciclo.producao_prevista(), D('10000.00'))


class TelasTests(Base):
    def test_responsavel_tecnico_so_ve_o_caderno(self):
        login_offline(self.client, self.rt_user)
        self.assertRedirects(self.client.get(reverse('inicio')), reverse('caderno'))
        for nome in ('admin_painel', 'cooperados_lista', 'distribuir', 'trator', 'solicitacoes', 'clientes_lista'):
            self.assertEqual(self.client.get(reverse(nome)).status_code, 403, nome)
        pagina = self.client.get(reverse('caderno'))
        self.assertContains(pagina, 'Caderno de campo')
        self.assertNotContains(pagina, '>Painel<')
        # Administra o caderno: culturas, reuniões, compromissos.
        self.client.post(reverse('cultura_nova'), {'form': 'cultura', 'nome': 'Couve', 'sigla': 'cou',
                                                   'dias_ate_colheita': '60', 'dias_de_colheita': '30', 'ativa': 'on'})
        self.assertEqual(Cultura.objects.get(nome='Couve').sigla, 'COU')
        self.client.post(reverse('reuniao_nova'), {'data': self.hoje.isoformat(), 'titulo': 'Reunião de novembro'})
        reuniao = Reuniao.objects.get()
        url = reverse('ciclo_novo') + f'?reuniao={reuniao.pk}&cooperado={self.ana.pk}'
        resposta = self.client.post(url, {**self.linhas({'cultura': self.alface.pk, 'local': f't:{self.talhao.pk}',
                                                           'area': '0,8', 'plantio_previsto': self.daqui(30)}),
                                          'reuniao': reuniao.pk, 'proximo': '1'})
        self.assertRedirects(resposta, reverse('ciclo_novo') + f'?reuniao={reuniao.pk}')
        self.assertContains(self.client.get(reverse('reuniao', args=[reuniao.pk])), '0,8 ha')

    def test_telas_abrem(self):
        ciclo = self.plantado()
        Aplicacao.objects.create(ciclo=ciclo, data=self.hoje, tipo='fertilizante', produto='Esterco', dose='2 t/ha',
                                 area=D('0.5'), registrado_por=self.rt_user)
        reuniao = Reuniao.objects.create(data=self.hoje, titulo='R1')
        login_offline(self.client, self.admin)
        for url in (reverse('caderno'), reverse('caderno') + '?situacao=todos&q=ana', reverse('ciclo_novo'),
                    reverse('ciclo', args=[ciclo.pk]), reverse('reunioes'), reverse('reuniao', args=[reuniao.pk]),
                    reverse('reuniao_nova'), reverse('culturas'), reverse('cultura_nova'),
                    reverse('cultura_editar', args=[self.alface.pk]), reverse('responsaveis'),
                    reverse('responsavel_novo'), reverse('responsavel_editar', args=[self.rt.pk]),
                    reverse('previsao_colheita'), reverse('caderno_cooperado', args=[self.ana.pk]),
                    reverse('caderno_imprimir', args=[self.ana.pk])):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        impresso = self.client.get(reverse('caderno_imprimir', args=[self.ana.pk]))
        self.assertContains(impresso, 'Esterco')
        self.assertContains(impresso, 'Rita Agrônoma (CREA RS-12345)')
        self.assertContains(impresso, 'CAF-Ana')

    def test_cooperado_registra_no_proprio_caderno(self):
        ciclo, _ = self.compromisso(plantio=self.hoje)
        login_offline(self.client, self.ana.user)
        self.assertContains(self.client.get(reverse('meu_caderno')), 'Alface')
        url = reverse('meu_ciclo', args=[ciclo.pk])
        self.client.post(url, {'acao': 'plantio', 'plantio-data': self.hoje.isoformat(), 'plantio-forma': 'muda',
                               'plantio-origem_material': 'Viveiro Verde', 'plantio-material_organico': 'on'})
        ciclo.refresh_from_db()
        self.assertEqual((ciclo.status, ciclo.material_organico), (Ciclo.PLANTADO, True))
        self.client.post(url, {'acao': 'colheita', 'colheita-data': self.hoje.isoformat(),
                               'colheita-quantidade': '50', 'colheita-destino': 'COOPEMA'})
        self.assertEqual(ciclo.colheitas.count(), 1)
        self.assertContains(self.client.get(url), 'lote')
        # Plano (data, cancelar) é com a equipe/responsável técnico.
        self.assertEqual(self.client.post(url, {'acao': 'cancelar', 'motivo': 'x'}).status_code, 403)
        self.assertEqual(self.client.get(reverse('meu_caderno_imprimir')).status_code, 200)

        login_offline(self.client, self.beto.user)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_receituario_so_para_o_dono_e_equipe(self):
        ciclo = self.plantado()
        aplicacao = Aplicacao.objects.create(
            ciclo=ciclo, data=self.hoje, tipo='agrotoxico', produto='X', dose='1 L/ha', area=D('0.5'),
            receituario_arquivo=SimpleUploadedFile('r.pdf', b'%PDF-1.4'), registrado_por=self.ana.user)
        url = reverse('caderno_arquivo', args=['receituario', aplicacao.pk])
        login_offline(self.client, self.beto.user)
        self.assertEqual(self.client.get(url).status_code, 404)
        login_offline(self.client, self.ana.user)
        self.assertEqual(self.client.get(url).status_code, 200)
        login_offline(self.client, self.rt_user)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_responsavel_por_cooperado(self):
        outro_user = User.objects.create_user('rt2', password='x', is_staff=True)
        MembroEquipe.objects.create(user=outro_user, perfil='tecnico')
        outro = ResponsavelTecnico.objects.create(user=outro_user, nome='Paulo', registro='1', conselho='CFTA')
        outro.cooperados.add(self.beto)
        self.assertEqual(ResponsavelTecnico.de(self.beto), outro)
        self.assertEqual(ResponsavelTecnico.de(self.ana), self.rt, 'o padrão vale para quem não tem um próprio')


class LoteEntregaTests(Base):
    def setUp(self):
        super().setUp()
        from fornecimentos import servicos as fornecimentos
        from fornecimentos.models import PrecoProduto, Programa, TabelaPreco
        tabela = TabelaPreco.objects.create(nome='Geral', inicio=self.hoje - timedelta(days=60),
                                            fim=self.hoje + timedelta(days=60), taxa=D('10'))
        PrecoProduto.objects.create(tabela=tabela, produto=self.alface.produto, preco=D('3'))
        self.entrega, _ = fornecimentos.atribuir(
            cooperado=self.ana, produto=self.alface.produto, programa=Programa.objects.first(),
            data_entrega=self.hoje, quantidade=D('100'), usuario=self.admin)
        fornecimentos.responder(self.entrega, 'confirmar')
        self.ciclo = self.plantado()
        self.lote = servicos.registrar_colheita(self.ciclo, self.ana.user, ColheitaForm(
            {'data': self.hoje.isoformat(), 'quantidade': '120', 'destino': 'COOPEMA'}).save(commit=False))

    def test_regras_dos_lotes_possiveis(self):
        self.assertEqual(list(servicos.lotes_possiveis(self.entrega)), [self.lote])
        couve = Cultura.objects.create(nome='Couve', sigla='COU', dias_ate_colheita=50,
                                       produto=Produto.objects.create(nome='Couve'))
        outro_ciclo, _ = self.compromisso(cultura=couve, plantio=self.hoje - timedelta(days=60))
        servicos.registrar_plantio(outro_ciclo, self.ana.user, data=self.hoje - timedelta(days=60), forma='muda',
                                   origem_material='x')
        de_couve = servicos.registrar_colheita(outro_ciclo, self.ana.user, Colheita(data=self.hoje, quantidade=D('5')))
        with self.assertRaisesMessage(ValidationError, 'não serve para esta entrega'):
            servicos.informar_lotes(self.entrega, [de_couve], self.admin)
        servicos.informar_lotes(self.entrega, [self.lote], self.admin)
        self.assertEqual(self.entrega.lotes.get().colheita, self.lote)
        servicos.informar_lotes(self.entrega, [], self.admin)
        self.assertFalse(self.entrega.lotes.exists())

    def test_produtor_informa_e_equipe_ve(self):
        login_offline(self.client, self.ana.user)
        self.assertContains(self.client.get(reverse('meus_fornecimentos')), 'informar lote')
        self.client.post(reverse('meus_lotes', args=[self.entrega.pk]), {'lotes': [self.lote.pk]})
        self.assertContains(self.client.get(reverse('meus_fornecimentos')), 'lote informado')
        login_offline(self.client, self.beto.user)
        self.assertEqual(self.client.get(reverse('meus_lotes', args=[self.entrega.pk])).status_code, 404)

        login_offline(self.client, self.admin)
        detalhe = self.client.get(reverse('fornecimento_detalhe', args=[self.entrega.pk]))
        self.assertContains(detalhe, f'Lote {self.lote.lote}')
        self.client.post(reverse('lotes_entrega', args=[self.entrega.pk]), {})
        self.assertFalse(self.entrega.lotes.exists())
        # Do código na caixa ao ciclo de origem.
        busca = self.client.get(reverse('caderno'), {'q': self.lote.lote.lower()})
        self.assertRedirects(busca, reverse('ciclo', args=[self.ciclo.pk]))

    def test_caderno_mostra_para_quem_foi(self):
        servicos.informar_lotes(self.entrega, [self.lote], self.ana.user)
        login_offline(self.client, self.rt_user)
        self.assertContains(self.client.get(reverse('ciclo', args=[self.ciclo.pk])), 'entregue à COOPEMA')
        self.assertContains(self.client.get(reverse('caderno_imprimir', args=[self.ana.pk])), 'entregas:')


class SemInternetTests(Base):
    def enviar(self, **dados):
        return self.client.post(reverse('caderno_enviar'), dados)

    def test_registros_pela_fila_do_celular(self):
        ciclo, _ = self.compromisso(plantio=self.hoje)
        login_offline(self.client, self.ana.user)
        tela = self.client.get(reverse('caderno_campo'))
        self.assertContains(tela, 'campo.js')
        self.assertEqual(tela.context['estado']['ciclos'][0]['lote'], f'C{self.ana.pk:04d}-ALF-T{self.talhao.pk}')

        hora = (timezone.now() - timedelta(hours=3)).isoformat()
        r = self.enviar(acao='plantio', ciclo=ciclo.pk, chave='k1', capturado_em=hora,
                        **{'plantio-data': self.hoje.isoformat(), 'plantio-forma': 'muda',
                           'plantio-origem_material': 'Viveiro'})
        self.assertTrue(r.json()['ok'], r.content)
        self.assertTrue(self.enviar(acao='plantio', ciclo=ciclo.pk, chave='k1b',
                                    **{'plantio-data': self.hoje.isoformat()}).json()['ok'], 'reenvio do plantio')

        dados = {'acao': 'aplicacao', 'ciclo': ciclo.pk, 'chave': 'k2', 'capturado_em': hora,
                 'aplicacao-data': self.hoje.isoformat(), 'aplicacao-tipo': 'biologico', 'aplicacao-produto': 'Bt',
                 'aplicacao-dose': '1 L/ha', 'aplicacao-area': '0,5'}
        self.assertTrue(self.enviar(**dados).json()['ok'])
        self.assertTrue(self.enviar(**dados).json()['ok'], 'mesma chave')
        self.assertEqual(ciclo.aplicacaos.count(), 1)
        self.assertIsNotNone(ciclo.aplicacaos.get().capturado_em)

        sem_receita = dict(dados, chave='k3', **{'aplicacao-tipo': 'agrotoxico'})
        r = self.enviar(**sem_receita)
        self.assertEqual(r.status_code, 400)
        self.assertIn('receituário', r.json()['erros'][0])
        com_foto = dict(sem_receita, chave='k4', **{'aplicacao-receituario_arquivo': SimpleUploadedFile(
            'r.jpg', b'\xff\xd8', content_type='image/jpeg')})
        self.assertTrue(self.enviar(**com_foto).json()['ok'])

        base = f'C{self.ana.pk:04d}-ALF-T{self.talhao.pk}-{self.hoje:%y%m%d}'
        colheita = {'acao': 'colheita', 'ciclo': ciclo.pk, 'colheita-data': self.hoje.isoformat(),
                    'colheita-quantidade': '80', 'colheita-destino': 'COOPEMA'}
        self.assertEqual(self.enviar(chave='k5', lote=base, **colheita).json()['mensagens'], [f'Lote {base} recebido.'])
        r = self.enviar(chave='k6', lote=base, **colheita)  # o celular não sabia do primeiro: código ocupado
        self.assertIn(f'{base}-2', r.json()['avisos'][0])
        self.assertTrue(self.enviar(chave='k7', lote='INVENTADO-1', **colheita).json()['ok'])
        self.assertEqual(sorted(ciclo.colheitas.values_list('lote', flat=True)), [base, f'{base}-2', f'{base}-3'])

    def test_so_o_proprio_ciclo(self):
        ciclo, _ = self.compromisso(plantio=self.hoje)
        login_offline(self.client, self.beto.user)
        r = self.enviar(acao='operacao', ciclo=ciclo.pk, chave='x', **{'operacao-data': self.hoje.isoformat(),
                                                                      'operacao-tipo': 'capina',
                                                                      'operacao-descricao': 'Capina'})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(ciclo.operacaos.exists())

    def test_produtor_tem_a_fila_e_a_tela_fica_guardada(self):
        login_offline(self.client, self.ana.user)
        self.assertContains(self.client.get(reverse('meu_caderno')), 'fila-nucleo.js')
        self.assertContains(self.client.get('/sw.js'), '/portal/caderno/campo/')


class CompromissoTests(Base):
    def test_varios_produtos_por_talhao_ou_propriedade_com_quantidade(self):
        couve = Cultura.objects.create(nome='Couve', sigla='COU', dias_ate_colheita=60, dias_de_colheita=30,
                                       produto=Produto.objects.create(nome='Couve', unidade='maço'))
        propriedade = self.talhao.propriedade
        reuniao = Reuniao.objects.create(data=self.hoje, titulo='Planejamento')
        login_offline(self.client, self.rt_user)
        url = reverse('ciclo_novo') + f'?reuniao={reuniao.pk}&cooperado={self.ana.pk}'
        tela = self.client.get(url)
        self.assertContains(tela, f'value="p:{propriedade.pk}"')
        self.assertContains(tela, f'value="t:{self.talhao.pk}"')
        self.assertContains(tela, 'Alface (maço)')

        self.client.post(url, {**self.linhas(
            {'cultura': self.alface.pk, 'local': f't:{self.talhao.pk}', 'quantidade': '600', 'area': '0,3',
             'plantio_previsto': self.daqui(30)},
            {'cultura': couve.pk, 'local': f'p:{propriedade.pk}', 'quantidade': '400',
             'plantio_previsto': self.daqui(40)}), 'reuniao': reuniao.pk})
        alface, de_couve = Ciclo.objects.order_by('cultura__nome')
        self.assertEqual((alface.talhao, alface.quantidade_comprometida, alface.area), (self.talhao, D('600'), D('0.3')))
        self.assertEqual((de_couve.talhao, de_couve.propriedade, de_couve.area), (None, propriedade, None))
        self.assertEqual(de_couve.local(), f'{propriedade} (propriedade toda)')
        self.assertEqual(de_couve.producao_prevista(), D('400'), 'vale o compromisso, não área × produtividade')
        self.assertEqual(alface.reuniao, reuniao)
        reuniao_tela = self.client.get(reverse('reuniao', args=[reuniao.pk]))
        self.assertContains(reuniao_tela, '600 maço')
        self.assertContains(reuniao_tela, 'propriedade toda')

    def test_linha_sem_quantidade_nem_area_e_tudo_ou_nada(self):
        login_offline(self.client, self.rt_user)
        url = reverse('ciclo_novo') + f'?cooperado={self.ana.pk}'
        resposta = self.client.post(url, self.linhas(
            {'cultura': self.alface.pk, 'local': f't:{self.talhao.pk}', 'quantidade': '10',
             'plantio_previsto': self.daqui(30)},
            {'cultura': self.alface.pk, 'local': f't:{self.talhao.pk}', 'plantio_previsto': self.daqui(30)}))
        self.assertContains(resposta, 'Linha 2')
        self.assertFalse(Ciclo.objects.exists())
        outro = Propriedade.objects.get(unidade__cooperados=self.beto)
        resposta = self.client.post(url, self.linhas({'cultura': self.alface.pk, 'local': f'p:{outro.pk}',
                                                      'quantidade': '10', 'plantio_previsto': self.daqui(30)}))
        self.assertFalse(Ciclo.objects.exists(), 'propriedade de outro produtor nem aparece como opção')

    def test_talhao_escolhido_no_plantio_e_lote_da_propriedade(self):
        propriedade = self.talhao.propriedade
        ciclo, _ = self.compromisso(talhao=None, propriedade=propriedade, area=None, quantidade=D('300'),
                                    plantio=self.hoje + timedelta(days=20))
        self.assertEqual(servicos.prefixo_do_lote(ciclo), f'C{self.ana.pk:04d}-ALF-P{propriedade.pk}')
        self.assertEqual(ciclo.servicos_trator.first().talhao, None)
        login_offline(self.client, self.ana.user)
        tela = self.client.get(reverse('meu_ciclo', args=[ciclo.pk]))
        self.assertContains(tela, 'Em qual talhão')
        self.client.post(reverse('meu_ciclo', args=[ciclo.pk]), {
            'acao': 'plantio', 'plantio-data': self.hoje.isoformat(), 'plantio-forma': 'muda',
            'plantio-origem_material': 'Viveiro', 'plantio-talhao': self.talhao.pk})
        ciclo.refresh_from_db()
        self.assertEqual((ciclo.talhao, ciclo.status), (self.talhao, Ciclo.PLANTADO))
        self.assertEqual(servicos.prefixo_do_lote(ciclo), f'C{self.ana.pk:04d}-ALF-T{self.talhao.pk}')
        outro = Talhao.objects.create(propriedade=Propriedade.objects.get(unidade__cooperados=self.beto), nome='X')
        ciclo2, _ = self.compromisso(talhao=None, propriedade=propriedade, area=None, quantidade=D('1'),
                                     plantio=self.hoje)
        with self.assertRaisesMessage(ValidationError, 'não é da propriedade'):
            servicos.registrar_plantio(ciclo2, self.ana.user, data=self.hoje, forma='muda', origem_material='x',
                                       talhao=outro)

    def test_exige_quantidade_ou_area(self):
        with self.assertRaisesMessage(ValidationError, 'área ou a quantidade'):
            self.compromisso(area=None)
