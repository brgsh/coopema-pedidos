from tempfile import TemporaryDirectory

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from cooperados.models import Cooperado, GrupoCooperado
from pedidos.models import MembroEquipe

from . import servicos
from .models import Aviso, Ciencia, Solicitacao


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
        self.ana = Cooperado.objects.create(user=User.objects.create_user('ana', password='x'), nome='Ana Souza')
        self.beto = Cooperado.objects.create(user=User.objects.create_user('beto', password='x'), nome='Beto Lima')

    def abrir(self, cooperado=None, **extra):
        cooperado = cooperado or self.ana
        dados = {'categoria': 'equipamento', 'assunto': 'Roçadeira emprestada', 'texto': 'Preciso na sexta.', **extra}
        return servicos.abrir(cooperado=cooperado, usuario=cooperado.user, **dados)


class SolicitacaoTests(Base):
    def test_protocolo_sequencial_e_primeira_mensagem(self):
        s1, s2 = self.abrir(), self.abrir(self.beto)
        self.assertEqual((s1.numero, s2.numero), (1, 2))
        self.assertEqual(s1.protocolo(), f'0001/{s1.ano}')
        self.assertEqual(s1.mensagens.get().texto, 'Preciso na sexta.')
        self.assertTrue(s1.novidade_equipe)
        self.assertFalse(s1.novidade_cooperado)
        with self.assertRaises(ValidationError):
            self.abrir(texto='  ')

    def test_aguardando_exige_texto_visivel_e_resposta_volta_para_analise(self):
        s = self.abrir()
        with self.assertRaisesMessage(ValidationError, 'aguardando informações'):
            servicos.responder_equipe(s, self.direcao, status=Solicitacao.AGUARDANDO)
        with self.assertRaisesMessage(ValidationError, 'nota interna'):
            servicos.responder_equipe(s, self.direcao, texto='Qual o talhão?', interna=True,
                                      status=Solicitacao.AGUARDANDO)
        servicos.responder_equipe(s, self.direcao, texto='Qual o talhão?', status=Solicitacao.AGUARDANDO)
        s.refresh_from_db()
        self.assertTrue(s.novidade_cooperado)
        self.assertFalse(s.novidade_equipe)

        servicos.responder_cooperado(s, self.ana.user, texto='Talhão 2.')
        s.refresh_from_db()
        self.assertEqual(s.status, Solicitacao.ANALISE)
        self.assertTrue(s.novidade_equipe)
        self.assertEqual(s.mensagens.last().status_novo, Solicitacao.ANALISE)

    def test_indeferida_fecha_para_o_cooperado_e_equipe_reabre(self):
        s = self.abrir()
        with self.assertRaises(ValidationError):
            servicos.responder_equipe(s, self.direcao, status=Solicitacao.INDEFERIDA)
        servicos.responder_equipe(s, self.direcao, texto='Equipamento em manutenção.', status=Solicitacao.INDEFERIDA)
        with self.assertRaisesMessage(ValidationError, 'encerrada'):
            servicos.responder_cooperado(s, self.ana.user, texto='Mas preciso!')
        servicos.responder_equipe(s, self.direcao, status=Solicitacao.ANALISE)
        servicos.responder_cooperado(s, self.ana.user, texto='Obrigada.')

    def test_nota_interna_nao_avisa_nem_aparece_ao_cooperado(self):
        s = self.abrir()
        servicos.marcar_vista(s, pela_equipe=False)
        anexo = SimpleUploadedFile('orcamento.pdf', b'%PDF-1.4', content_type='application/pdf')
        servicos.responder_equipe(s, self.direcao, texto='Ver com o Zé se a roçadeira voltou.', interna=True,
                                  anexo=anexo)
        s.refresh_from_db()
        self.assertFalse(s.novidade_cooperado)
        interna = s.mensagens.get(interna=True)

        self.client.force_login(self.ana.user)
        pagina = self.client.get(reverse('minha_solicitacao', args=[s.pk]))
        self.assertContains(pagina, 'Preciso na sexta.')
        self.assertNotContains(pagina, 'Ver com o Zé')
        self.assertEqual(self.client.get(reverse('mensagem_anexo', args=[interna.pk])).status_code, 404)

        self.client.force_login(self.direcao)
        self.assertEqual(self.client.get(reverse('mensagem_anexo', args=[interna.pk])).status_code, 200)

    def test_mudanca_de_situacao_sempre_visivel(self):
        s = self.abrir()
        servicos.responder_equipe(s, self.direcao, texto='Liberado.', interna=True, status=Solicitacao.APROVADA)
        self.assertFalse(s.mensagens.last().interna)

    def test_responsavel_e_prazo_ficam_no_historico(self):
        s = self.abrir()
        servicos.responder_equipe(s, self.direcao, responsavel=self.direcao)
        s.refresh_from_db()
        self.assertEqual(s.responsavel, self.direcao)
        self.assertIn('responsável', s.history.first().history_change_reason)
        with self.assertRaisesMessage(ValidationError, 'Nada para gravar'):
            servicos.responder_equipe(s, self.direcao, responsavel=self.direcao)

    def test_cooperado_nao_ve_solicitacao_de_outro(self):
        s = self.abrir(self.beto)
        self.client.force_login(self.ana.user)
        self.assertEqual(self.client.get(reverse('minha_solicitacao', args=[s.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('solicitacoes')).status_code, 403)
        self.assertNotContains(self.client.get(reverse('minhas_solicitacoes')), 'Roçadeira')

    def test_telas_do_cooperado_e_da_equipe(self):
        self.client.force_login(self.ana.user)
        resposta = self.client.post(reverse('minhas_solicitacoes'), {
            'categoria': 'assistencia', 'assunto': 'Visita técnica', 'texto': 'Pulgão na couve.',
            'prioridade': 'alta'})
        s = Solicitacao.objects.get()
        self.assertRedirects(resposta, reverse('minha_solicitacao', args=[s.pk]))

        self.client.force_login(self.direcao)
        lista = self.client.get(reverse('solicitacoes'))
        self.assertContains(lista, 'Visita técnica')
        self.assertContains(lista, 'nova mensagem')
        self.assertContains(self.client.get(reverse('solicitacoes'), {'q': s.protocolo()}), 'Visita técnica')
        self.client.get(reverse('solicitacao_detalhe', args=[s.pk]))
        s.refresh_from_db()
        self.assertFalse(s.novidade_equipe, 'abrir a tela marca como vista')

        self.client.post(reverse('solicitacao_detalhe', args=[s.pk]), {
            'texto': 'Vamos na quinta.', 'status': 'aprovada', 'prioridade': 'alta', 'responsavel': self.direcao.pk})
        s.refresh_from_db()
        self.assertEqual(s.status, Solicitacao.APROVADA)

        self.client.force_login(self.ana.user)
        portal = self.client.get(reverse('portal'))
        self.assertContains(portal, 'A COOPEMA respondeu')
        self.assertContains(portal, 'Solicitações (1)')
        self.assertContains(self.client.get(reverse('minha_solicitacao', args=[s.pk])), 'Vamos na quinta.')
        self.assertNotContains(self.client.get(reverse('portal')), 'A COOPEMA respondeu')

    def test_equipe_registra_em_nome_do_cooperado(self):
        self.client.force_login(self.direcao)
        self.assertContains(self.client.get(reverse('solicitacao_nova_equipe')), 'Registrar solicitação')
        self.client.post(reverse('solicitacao_nova_equipe'), {
            'cooperado': self.beto.pk, 'categoria': 'trator', 'assunto': 'Lavrar 1 ha', 'texto': 'Ligou hoje.',
            'prioridade': 'normal'})
        s = Solicitacao.objects.get()
        self.assertEqual((s.cooperado, s.aberta_por), (self.beto, self.direcao))
        self.assertTrue(s.novidade_cooperado)
        self.assertFalse(s.novidade_equipe)


class AvisoTests(Base):
    def publicar(self, **extra):
        return Aviso.objects.create(titulo='Assembleia geral', texto='Pauta: prestação de contas.',
                                    publicado_por=self.direcao, **extra)

    def test_destinatarios_por_grupo(self):
        organicos = GrupoCooperado.objects.create(nome='Orgânicos')
        self.ana.grupo = organicos
        self.ana.save()
        Cooperado.objects.create(nome='Caio', situacao=Cooperado.DESLIGADO)
        geral, do_grupo = self.publicar(), self.publicar(grupo=organicos)
        self.assertEqual(set(geral.destinatarios()), {self.ana, self.beto})
        self.assertEqual(set(do_grupo.destinatarios()), {self.ana})
        self.assertEqual(set(Aviso.para(self.beto)), {geral})
        with self.assertRaisesMessage(ValidationError, 'não é para'):
            servicos.registrar_ciencia(do_grupo, self.beto, self.beto.user)

    def test_ciencia_pelo_portal(self):
        aviso = self.publicar()
        self.client.force_login(self.ana.user)
        portal = self.client.get(reverse('portal'))
        self.assertContains(portal, 'Assembleia geral')
        self.assertContains(portal, 'Avisos (1)')
        self.client.post(reverse('dar_ciencia', args=[aviso.pk]), {'voltar': 'portal'})
        self.client.post(reverse('dar_ciencia', args=[aviso.pk]))  # repetir não duplica
        self.assertEqual(Ciencia.objects.filter(aviso=aviso).count(), 1)
        self.assertNotContains(self.client.get(reverse('portal')), 'Li e estou ciente')
        self.assertContains(self.client.get(reverse('meus_avisos')), 'ciente em')

    def test_equipe_acompanha_registra_e_retira(self):
        aviso = self.publicar()
        servicos.registrar_ciencia(aviso, self.ana, self.ana.user)
        self.client.force_login(self.direcao)
        pagina = self.client.get(reverse('aviso_detalhe', args=[aviso.pk]))
        self.assertContains(pagina, 'Ainda não confirmaram (1)')
        self.assertContains(pagina, 'Confirmaram (1)')
        self.assertContains(self.client.get(reverse('avisos')), '1 de 2')

        self.client.post(reverse('aviso_acao', args=[aviso.pk]), {'acao': 'ciencia', 'cooperado': self.beto.pk})
        self.assertEqual(Ciencia.objects.get(cooperado=self.beto).usuario, self.direcao)

        self.client.post(reverse('aviso_acao', args=[aviso.pk]), {'acao': 'retirar'})
        aviso.refresh_from_db()
        self.assertIsNotNone(aviso.retirado_em)
        self.client.force_login(self.ana.user)
        self.assertNotContains(self.client.get(reverse('meus_avisos')), 'Pauta: prestação')

    def test_convocacao_exige_data_e_cooperado_nao_publica(self):
        self.client.force_login(self.direcao)
        resposta = self.client.post(reverse('aviso_novo'), {'tipo': 'convocacao', 'titulo': 'AGO', 'texto': 'Venham.',
                                                            'pede_ciencia': 'on'})
        self.assertEqual(resposta.status_code, 200)
        self.assertFalse(Aviso.objects.exists())
        self.client.post(reverse('aviso_novo'), {'tipo': 'convocacao', 'titulo': 'AGO', 'texto': 'Venham.',
                                                 'evento_em': '2026-11-14T09:00', 'local': 'Sede'})
        self.assertTrue(Aviso.objects.filter(titulo='AGO').exists())

        self.client.force_login(self.ana.user)
        self.assertEqual(self.client.get(reverse('aviso_novo')).status_code, 403)

    def test_anexo_so_para_destinatarios(self):
        organicos = GrupoCooperado.objects.create(nome='Orgânicos')
        aviso = self.publicar(grupo=organicos, anexo=SimpleUploadedFile('edital.pdf', b'%PDF-1.4'))
        self.client.force_login(self.ana.user)
        self.assertEqual(self.client.get(reverse('aviso_anexo', args=[aviso.pk])).status_code, 404)
        self.ana.grupo = organicos
        self.ana.save()
        self.assertEqual(self.client.get(reverse('aviso_anexo', args=[aviso.pk])).status_code, 200)
