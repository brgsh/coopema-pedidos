from datetime import date, time, timedelta
from decimal import Decimal as D
from tempfile import TemporaryDirectory

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from atendimento.models import Aviso
from caderno import servicos as caderno
from caderno.models import Cultura, Reuniao as Planejamento
from cooperados.models import Cooperado, Propriedade, Talhao, UnidadeProdutiva, VinculoUnidade
from pedidos.models import MembroEquipe, Produto

from . import servicos
from .models import Cooperativa, Encontro, Modelo, Presenca, quorum_minimo


class Base(TestCase):
    def setUp(self):
        self.pasta = TemporaryDirectory()
        self.addCleanup(self.pasta.cleanup)
        ajuste = override_settings(MEDIA_ROOT=self.pasta.name)
        ajuste.enable()
        self.addCleanup(ajuste.disable)
        self.hoje = timezone.localdate()
        self.admin = User.objects.create_user('admin', password='x', is_staff=True, is_superuser=True)
        self.direcao = self._equipe('direcao', 'direcao')
        self.administrativo = self._equipe('adm', 'administrativo')
        self.operador = self._equipe('ze', 'operador')
        self.cooperados = [self._cooperado(f'Cooperado {n:02d}') for n in range(1, 13)]
        cooperativa = Cooperativa.atual()
        cooperativa.cnpj, cooperativa.sede = '12.345.678/0001-90', 'Estrada Geral, 100, Morungava'
        cooperativa.municipio, cooperativa.presidente, cooperativa.secretario = 'Gravataí/RS', 'Maria Presidente', 'João Secretário'
        cooperativa.save()

    def _equipe(self, nome, perfil):
        user = User.objects.create_user(nome, password='x', is_staff=True)
        MembroEquipe.objects.create(user=user, perfil=perfil)
        return user

    def _cooperado(self, nome):
        c = Cooperado.objects.create(user=User.objects.create_user(nome.lower().replace(' ', ''), password='x'),
                                     nome=nome)
        VinculoUnidade.objects.create(cooperado=c, unidade=UnidadeProdutiva.objects.create(nome=f'Fam {nome}'))
        Propriedade.objects.create(unidade=c.unidades.get(), nome=f'Sítio {nome}')
        return c

    def encontro(self, tipo=Encontro.AGO, dias=30, **extra):
        e = servicos.criar_encontro(usuario=self.admin, tipo=tipo, data=self.hoje + timedelta(days=dias),
                                    hora=time(9, 0), **extra)
        return e

    def presentes(self, encontro, n):
        ids = [p.pk for p in encontro.presencas.all()[:n]]
        servicos.registrar_presencas(encontro, ids)


class RegrasTests(Base):
    def test_quorum_do_art_40(self):
        self.assertEqual([quorum_minimo(c, 90) for c in (1, 2, 3)], [60, 46, 10])
        self.assertEqual([quorum_minimo(c, 100) for c in (1, 2, 3)], [67, 51, 10], '2/3 arredonda para cima')
        self.assertEqual(quorum_minimo(3, 8), 8, 'com menos de 10 associados, todos')

    def test_cria_com_pauta_padrao_e_lista_de_presenca(self):
        e = self.encontro()
        self.assertEqual(e.pauta.count(), 5)
        self.assertEqual(e.presencas.count(), 12)
        self.assertEqual((e.aptos, e.presidente_mesa, e.local), (12, 'Maria Presidente', 'Estrada Geral, 100, Morungava'))
        self.assertEqual(self.encontro(Encontro.ADMINISTRACAO).pauta.count(), 4)

    def test_edital_vem_preenchido(self):
        e = self.encontro()
        e.hora_segunda, e.hora_terceira = time(10, 0), time(11, 0)
        e.edital_em, e.convocada_por = self.hoje, 'seu presidente, Maria Presidente'
        e.save()
        edital = servicos.gerar_edital(e)
        for trecho in ('EDITAL DE CONVOCAÇÃO — Assembleia Geral Ordinária', 'CNPJ 12.345.678/0001-90',
                       'Estrada Geral, 100, Morungava', f'{e.data.day} de ', '1ª convocação: às 09h00',
                       'no mínimo 8', '2ª convocação: às 10h00', 'no mínimo 7', '3ª convocação: às 11h00',
                       'existentes na data de expedição deste edital é de 12', 'ORDEM DO DIA:',
                       '1. Prestação de contas do exercício de', 'seu presidente, Maria Presidente'):
            self.assertIn(trecho, edital)
        self.assertNotIn('[[', edital)

    def test_o_que_falta_vira_linha_para_escrever(self):
        Cooperativa.objects.update(cnpj='')
        edital = servicos.gerar_edital(self.encontro())
        self.assertIn('CNPJ ________________', edital)
        self.assertIn('às ________________', edital, 'hora da 2ª convocação não informada')

    def test_ata_com_presenca_e_deliberacoes(self):
        e = self.encontro()
        self.presentes(e, 9)
        e.edital_em, e.hora_fim = self.hoje, time(11, 30)
        e.save()
        item = e.pauta.first()
        item.discussao, item.deliberacao, item.favor, item.contra = 'Foi lido o relatório.', 'Contas aprovadas.', 8, 1
        item.save()
        ata = servicos.gerar_ata(e)
        for trecho in ('ATA DA Assembleia Geral Ordinária DA COOPEMA', 'presença de 9 associados, de um total de 12',
                       'quórum de instalação de 8 associados', 'Maria Presidente', 'João Secretário',
                       'Item 1 — Prestação de contas', 'Foi lido o relatório.',
                       'Deliberação: Contas aprovadas. (votos: 8 a favor, 1 contra.)', 'encerrou a assembleia às 11h30',
                       'art. 44, § 1º'):
            self.assertIn(trecho, ata)
        self.assertIn('Deliberação: ________________', ata, 'item sem decisão fica em branco')

    def test_exercicio_da_ago_e_o_ano_anterior(self):
        e = servicos.criar_encontro(usuario=self.admin, tipo='ago', data=date(2027, 2, 20))
        self.assertIn('exercício de 2026', servicos.gerar_edital(e))

    def test_avisos_do_prazo(self):
        e = self.encontro(dias=30)
        self.assertTrue(any('Informe a data do edital' in a for a in servicos.avisos_da_convocacao(e)))
        e.edital_em = e.data - timedelta(days=5)
        self.assertTrue(any('fora do prazo' in a for a in servicos.avisos_da_convocacao(e)))
        e.edital_em = e.data - timedelta(days=10)
        self.assertFalse(any('prazo' in a and 'fora' in a for a in servicos.avisos_da_convocacao(e)))
        julho = servicos.criar_encontro(usuario=self.admin, tipo='ago', data=date(2027, 7, 10))
        self.assertTrue(any('três primeiros meses' in a for a in servicos.avisos_da_convocacao(julho)))
        self.assertEqual([a for a in servicos.avisos_da_convocacao(self.encontro('administracao'))], [])

    def test_quorum_para_encerrar_e_ata_assinada_trava(self):
        e = self.encontro()
        self.presentes(e, 5)
        with self.assertRaisesMessage(ValidationError, 'Não há quórum: 5 presentes, são necessários 8'):
            servicos.encerrar(e, self.admin)
        e.convocacao = 3
        e.save()
        with self.assertRaisesMessage(ValidationError, 'necessários 10 na terceira'):
            servicos.encerrar(e, self.admin)
        self.presentes(e, 10)
        servicos.encerrar(e, self.admin)
        self.assertEqual((e.status, bool(e.texto)), (Encontro.REALIZADA, True), 'na 3ª convocação bastam 10 associados')
        with self.assertRaisesMessage(ValidationError, 'Anexe'):
            servicos.arquivar_assinada(e, self.admin, None)
        servicos.arquivar_assinada(e, self.admin, SimpleUploadedFile('ata.pdf', b'%PDF-1.4'))
        self.assertTrue(e.travada())
        with self.assertRaisesMessage(ValidationError, 'Informe o motivo'):
            servicos.reabrir(e, self.admin, ' ')
        servicos.reabrir(e, self.admin, 'Corrigir data')
        self.assertEqual(e.status, Encontro.REALIZADA)

    def test_reuniao_comum_nao_tem_quorum_legal(self):
        e = self.encontro('administracao')
        self.assertTrue(e.instalada())
        servicos.encerrar(e, self.admin)
        self.assertIn('ATA DA Reunião do Conselho de Administração', e.texto)

    def test_convocacao_no_portal_pede_ciencia(self):
        e = self.encontro()
        aviso = servicos.convocar_no_portal(e, self.admin)
        self.assertEqual((aviso.tipo, aviso.pede_ciencia, e.status), ('convocacao', True, Encontro.CONVOCADA))
        self.assertIn('EDITAL DE CONVOCAÇÃO', aviso.texto)
        with self.assertRaisesMessage(ValidationError, 'já está no portal'):
            servicos.convocar_no_portal(e, self.admin)
        self.client.force_login(self.cooperados[0].user)
        self.assertContains(self.client.get(reverse('portal')), 'Convocação: ')

    def test_planejamento_traz_os_compromissos(self):
        c = self.cooperados[0]
        plan = Planejamento.objects.create(data=self.hoje, titulo='Planejamento')
        cultura = Cultura.objects.create(nome='Alface', sigla='ALF', dias_ate_colheita=45,
                                         produto=Produto.objects.create(nome='Alface', unidade='maço'))
        caderno.abrir_ciclo(cooperado=c, usuario=self.admin, cultura=cultura,
                            propriedade=Propriedade.objects.get(unidade__cooperados=c), quantidade=D('600'),
                            plantio_previsto=self.hoje + timedelta(days=20), reuniao=plan)
        e = self.encontro('planejamento', planejamento=plan)
        ata = servicos.gerar_ata(e)
        self.assertIn('Cooperado 01: Alface', ata)
        self.assertIn('entregar 600 maço', ata)


class TelasTests(Base):
    def test_fluxo_pela_tela(self):
        self.client.force_login(self.administrativo)
        resposta = self.client.post(reverse('encontro_novo'), {'tipo': 'ago', 'data': (self.hoje + timedelta(days=40)).isoformat(),
                                                               'hora': '09:00'})
        e = Encontro.objects.get()
        self.assertRedirects(resposta, reverse('encontro', args=[e.pk]))
        pagina = self.client.get(reverse('encontro', args=[e.pk]))
        self.assertContains(pagina, 'EDITAL DE CONVOCAÇÃO')
        self.assertContains(pagina, 'Informe a data do edital')

        presentes = [p.pk for p in e.presencas.all()[:9]]
        self.client.post(reverse('encontro', args=[e.pk]), {'acao': 'presenca', 'presente': presentes,
                                                            'convidados': 'Dra. Assessora\nSr. Contador'})
        self.assertEqual((e.presentes(), e.presencas.filter(cooperado__isnull=True).count()), (11, 2))

        self.client.post(reverse('encontro', args=[e.pk]), {'acao': 'pauta_nova', 'titulo': 'Compra de equipamento'})
        item = e.pauta.get(titulo='Compra de equipamento')
        self.client.post(reverse('encontro', args=[e.pk]), {
            'acao': 'pauta_item', 'item': item.pk, f'i{item.pk}-titulo': item.titulo, f'i{item.pk}-discussao': 'Debatido.',
            f'i{item.pk}-deliberacao': 'Aprovada a compra.', f'i{item.pk}-favor': '10'})
        self.client.post(reverse('encontro', args=[e.pk]), {'acao': 'gerar_ata'})
        e.refresh_from_db()
        self.assertIn('Aprovada a compra.', e.texto)
        self.client.post(reverse('encontro', args=[e.pk]), {'acao': 'salvar_ata', 'texto': e.texto + '\nAcréscimo manual.'})
        self.client.post(reverse('encontro', args=[e.pk]), {'acao': 'encerrar'})
        e.refresh_from_db()
        self.assertEqual(e.status, Encontro.REALIZADA)
        self.client.post(reverse('encontro', args=[e.pk]), {'acao': 'assinar', 'arquivo': SimpleUploadedFile('a.pdf', b'%PDF-1.4')})
        e.refresh_from_db()
        self.assertEqual(e.status, Encontro.ASSINADA)
        self.client.post(reverse('encontro', args=[e.pk]), {'acao': 'salvar_ata', 'texto': 'adulterado'})
        e.refresh_from_db()
        self.assertIn('Acréscimo manual.', e.texto, 'ata assinada não muda')
        self.assertEqual(self.client.get(reverse('encontro_ata_arquivo', args=[e.pk])).status_code, 200)

    def test_impressos_abrem(self):
        e = self.encontro()
        self.client.force_login(self.direcao)
        for nome in ('encontros', 'encontro_novo', 'assembleias_cooperativa', 'assembleias_modelos'):
            self.assertEqual(self.client.get(reverse(nome)).status_code, 200, nome)
        for nome in ('encontro', 'encontro_edital', 'encontro_ata', 'encontro_presenca'):
            self.assertEqual(self.client.get(reverse(nome, args=[e.pk])).status_code, 200, nome)
        self.assertContains(self.client.get(reverse('encontro_presenca', args=[e.pk])), 'Cooperado 01')
        self.assertContains(self.client.get(reverse('encontro_ata', args=[e.pk])), 'Rascunho para revisão')

    def test_permissoes(self):
        e = self.encontro()
        modelo = Modelo.objects.filter(finalidade='ata', tipo='ago', ativo=True).get()
        self.client.force_login(self.administrativo)
        self.assertEqual(self.client.get(reverse('assembleias_cooperativa')).status_code, 403)
        self.assertEqual(self.client.get(reverse('assembleias_modelo', args=[modelo.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('assembleias_modelos')).status_code, 200)
        self.client.force_login(self.direcao)
        self.client.post(reverse('assembleias_modelo', args=[modelo.pk]), {
            'nome': modelo.nome, 'corpo': 'ATA CURTA [[data]]', 'pauta_padrao': 'Único item', 'ativo': 'on'})
        modelo.refresh_from_db()
        self.assertEqual(modelo.corpo, 'ATA CURTA [[data]]')
        self.client.post(reverse('assembleias_cooperativa'), {'razao_social': 'Outra', 'fim_exercicio_mes': '12'})
        self.assertEqual(Cooperativa.atual().razao_social, 'Outra')
        for usuario in (self.operador, self.cooperados[0].user):
            self.client.force_login(usuario)
            self.assertEqual(self.client.get(reverse('encontros')).status_code, 403)
            self.assertEqual(self.client.get(reverse('encontro', args=[e.pk])).status_code, 403)
        self.client.force_login(self.administrativo)
        self.assertContains(self.client.get(reverse('visao_geral')), 'Atas e assembleias')

    def test_modelos_prontos_existem_para_todos_os_tipos(self):
        for tipo, _ in Encontro.TIPOS:
            for finalidade in ('edital', 'ata'):
                self.assertTrue(Modelo.objects.filter(finalidade=finalidade, tipo=tipo, ativo=True).exists(),
                                f'{finalidade} {tipo}')
