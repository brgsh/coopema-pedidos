import io
from datetime import date, timedelta
from tempfile import TemporaryDirectory

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook

from pedidos.models import Cliente, MembroEquipe, Pedido

from . import importacao
from .models import Cooperado, DocumentoCooperado, Propriedade, Talhao, UnidadeProdutiva, VinculoUnidade, cpf_valido

CPF_A = '52998224725'
CPF_B = '11144477735'
PDF = b'%PDF-1.4 teste'


def xlsx(linhas, nome='cooperados.xlsx'):
    livro = Workbook()
    for linha in linhas:
        livro.active.append(linha)
    saida = io.BytesIO()
    livro.save(saida)
    return SimpleUploadedFile(nome, saida.getvalue())


def csv(texto, nome='cooperados.csv', codificacao='utf-8'):
    return SimpleUploadedFile(nome, texto.encode(codificacao))


class Base(TestCase):
    def setUp(self):
        self.pasta = TemporaryDirectory()
        self.addCleanup(self.pasta.cleanup)
        ajuste = override_settings(MEDIA_ROOT=self.pasta.name)
        ajuste.enable()
        self.addCleanup(ajuste.disable)

        self.admin = User.objects.create_user('admin', password='senha-de-teste-1', is_staff=True, is_superuser=True)
        self.direcao = self._equipe('direcao')
        self.administrativo = self._equipe('administrativo')

        self.ana = self._cooperado('Ana Souza', 'ana', CPF_A)
        self.beto = self._cooperado('Beto Lima', 'beto', CPF_B)
        self.unidade = UnidadeProdutiva.objects.create(nome='Família Souza', caf_numero='CAF123',
                                                       caf_validade=date.today() + timedelta(days=365))
        VinculoUnidade.objects.create(cooperado=self.ana, unidade=self.unidade)
        self.doc_beto = DocumentoCooperado.objects.create(
            cooperado=self.beto, tipo='identidade', arquivo=SimpleUploadedFile('rg.pdf', PDF))

    def _equipe(self, perfil):
        user = User.objects.create_user(perfil, password='senha-de-teste-2', is_staff=True)
        MembroEquipe.objects.create(user=user, perfil=perfil)
        return user

    def _cooperado(self, nome, usuario, cpf):
        user = User.objects.create_user(usuario, password='senha-de-teste-3')
        return Cooperado.objects.create(user=user, nome=nome, cpf=cpf)


class IsolamentoTests(Base):
    """Critério de aceite da Fase 1: um cooperado nunca vê dados de outro."""

    def test_cooperado_ve_so_o_proprio_cadastro(self):
        self.client.force_login(self.ana.user)
        tela = self.client.get(reverse('meu_cadastro'))
        self.assertContains(tela, 'Ana Souza')
        self.assertContains(tela, 'CAF123')
        self.assertNotContains(tela, 'Beto')

    def test_cooperado_nao_abre_documento_de_outro(self):
        self.client.force_login(self.ana.user)
        self.assertEqual(self.client.get(reverse('documento_arquivo', args=[self.doc_beto.pk])).status_code, 404)
        self.client.force_login(self.beto.user)
        self.assertEqual(self.client.get(reverse('documento_arquivo', args=[self.doc_beto.pk])).status_code, 200)

    def test_cooperado_nao_entra_nas_telas_da_equipe(self):
        self.client.force_login(self.ana.user)
        urls = [
            reverse('cooperados_lista'), reverse('cooperado_novo'), reverse('cooperado_editar', args=[self.beto.pk]),
            reverse('unidades_lista'), reverse('unidade_editar', args=[self.unidade.pk]),
            reverse('cooperados_importar'), reverse('cooperados_modelo'),
            reverse('admin_painel'), reverse('clientes_lista'), reverse('auditoria'),
        ]
        for url in urls:
            self.assertIn(self.client.get(url).status_code, (302, 403), url)
        resposta = self.client.post(reverse('cooperado_criar_acesso', args=[self.beto.pk]))
        self.assertEqual(resposta.status_code, 403)

    def test_cooperado_nao_usa_a_area_de_pedidos(self):
        self.client.force_login(self.ana.user)
        self.assertRedirects(self.client.get(reverse('inicio')), reverse('meu_cadastro'))
        self.assertRedirects(self.client.get(reverse('painel')), reverse('meu_cadastro'))
        self.assertEqual(self.client.get(reverse('historico')).status_code, 404)
        colegio = Cliente.objects.create(user=User.objects.create_user('colegio'), nome='Colégio')
        pedido = Pedido.objects.create(cliente=colegio, data_entrega=date(2026, 10, 26))
        self.assertEqual(self.client.get(reverse('recibo_pdf', args=[pedido.pk])).status_code, 404)

    def test_colegio_nao_ve_cooperados(self):
        colegio = Cliente.objects.create(user=User.objects.create_user('colegio'), nome='Colégio')
        self.client.force_login(colegio.user)
        self.assertEqual(self.client.get(reverse('cooperados_lista')).status_code, 403)
        self.assertEqual(self.client.get(reverse('documento_arquivo', args=[self.doc_beto.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('meu_cadastro')).status_code, 404)

    def test_acesso_bloqueado_nao_entra(self):
        self.ana.user.is_active = False
        self.ana.user.save()
        self.assertFalse(self.client.login(username='ana', password='senha-de-teste-3'))


class PerfisTests(Base):
    def test_direcao_so_consulta(self):
        self.client.force_login(self.direcao)
        tela = self.client.get(reverse('cooperado_editar', args=[self.ana.pk]))
        self.assertEqual(tela.status_code, 200)
        self.assertTrue(tela.context['form'].fields['nome'].disabled)
        self.assertNotContains(tela, 'Criar acesso')
        self.assertEqual(self.client.get(reverse('documento_arquivo', args=[self.doc_beto.pk])).status_code, 200)

        resposta = self.client.post(reverse('cooperado_editar', args=[self.ana.pk]), {'nome': 'Outro nome'})
        self.assertEqual(resposta.status_code, 403)
        self.ana.refresh_from_db()
        self.assertEqual(self.ana.nome, 'Ana Souza')
        for url in (reverse('cooperado_novo'), reverse('cooperados_importar')):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.client.post(reverse('talhao_novo', args=[1])).status_code, 403)

    def test_administrativo_edita(self):
        self.client.force_login(self.administrativo)
        resposta = self.client.post(reverse('cooperado_editar', args=[self.ana.pk]), {
            'nome': 'Ana  Souza  Lima', 'cpf': '529.982.247-25', 'situacao': 'ativo',
        })
        self.assertRedirects(resposta, reverse('cooperado_editar', args=[self.ana.pk]))
        self.ana.refresh_from_db()
        self.assertEqual(self.ana.nome, 'Ana Souza Lima')
        self.assertEqual(self.ana.cpf, CPF_A)
        self.assertEqual(self.ana.history.first().history_user, self.administrativo)

    def test_telas_abrem(self):
        propriedade = Propriedade.objects.create(unidade=self.unidade, nome='Sítio Boa Vista')
        Talhao.objects.create(propriedade=propriedade, nome='Estufa A')
        urls = [
            reverse('cooperados_lista'), reverse('cooperados_lista') + '?q=529&situacao=todos&pendencias=1',
            reverse('cooperado_novo'), reverse('cooperado_editar', args=[self.ana.pk]),
            reverse('unidades_lista'), reverse('unidades_lista') + '?q=souza',
            reverse('unidade_editar', args=[self.unidade.pk]), reverse('propriedade_editar', args=[propriedade.pk]),
            reverse('cooperados_importar'), reverse('cooperados_modelo'), reverse('auditoria'),
            '/admin/cooperados/cooperado/', '/admin/cooperados/unidadeprodutiva/',
        ]
        for user in (self.admin, self.administrativo, self.direcao):
            self.client.force_login(user)
            for url in urls:
                so_edicao = url in (reverse('cooperado_novo'), reverse('cooperados_importar'))
                esperado = 403 if user == self.direcao and so_edicao else 200
                if url.startswith('/admin/') and user != self.admin:
                    esperado = 403  # o /admin/ do Django é só do administrador
                if url == reverse('auditoria') and user == self.administrativo:
                    esperado = 403
                self.assertEqual(self.client.get(url).status_code, esperado, f'{user} {url}')


class CadastroTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)

    def test_cpf(self):
        self.assertTrue(cpf_valido(CPF_A))
        self.assertFalse(cpf_valido('52998224724'))
        self.assertFalse(cpf_valido('11111111111'))
        resposta = self.client.post(reverse('cooperado_novo'), {'nome': 'Caio', 'cpf': '123.456.789-00', 'situacao': 'ativo'})
        self.assertContains(resposta, 'CPF inválido')
        resposta = self.client.post(reverse('cooperado_novo'), {'nome': 'Caio', 'cpf': CPF_A, 'situacao': 'ativo'})
        self.assertContains(resposta, 'Já existe um cooperado com este CPF')

    def test_desligado_precisa_de_data(self):
        resposta = self.client.post(reverse('cooperado_editar', args=[self.ana.pk]),
                                    {'nome': 'Ana Souza', 'situacao': 'desligado'})
        self.assertContains(resposta, 'Informe a data do desligamento')

    def test_criar_acesso_com_senha_provisoria(self):
        caio = Cooperado.objects.create(nome='Caio da Silva Prado', telefone='(51) 98888-1111')
        resposta = self.client.post(reverse('cooperado_criar_acesso', args=[caio.pk]))
        self.assertRedirects(resposta, reverse('credenciais'), fetch_redirect_response=False)
        caio.refresh_from_db()
        self.assertEqual(caio.user.username, 'caio.prado')
        self.assertTrue(caio.trocar_senha)
        tela = self.client.get(reverse('credenciais'))
        self.assertIn('Portal do Cooperado', tela.context['texto'])
        self.assertIn('wa.me/5551988881111', tela.context['whatsapp'])

        senha = self.client.session.get('credenciais', {}).get('senha') or tela.context['senha']
        self.client.logout()
        self.assertTrue(self.client.login(username='caio.prado', password=senha))
        self.assertRedirects(self.client.get(reverse('meu_cadastro')), reverse('trocar_senha'))
        self.client.post(reverse('trocar_senha'), {
            'old_password': senha, 'new_password1': 'Abobora-Nova-55', 'new_password2': 'Abobora-Nova-55'})
        caio.refresh_from_db()
        self.assertFalse(caio.trocar_senha)
        self.assertEqual(self.client.get(reverse('meu_cadastro')).status_code, 200)

    def test_vincular_unidade_nova_e_existente(self):
        self.client.post(reverse('cooperado_vincular', args=[self.beto.pk]),
                         {'unidade': '', 'nome_nova': '  Família   Lima ', 'papel': 'titular'})
        lima = UnidadeProdutiva.objects.get(nome='Família Lima')
        self.client.post(reverse('cooperado_vincular', args=[self.beto.pk]),
                         {'unidade': self.unidade.pk, 'papel': 'membro'})
        self.assertEqual(set(self.beto.unidades.all()), {lima, self.unidade})

        vinculo = VinculoUnidade.objects.get(cooperado=self.beto, unidade=self.unidade)
        self.client.post(reverse('vinculo_remover', args=[vinculo.pk]))
        self.assertEqual(list(self.beto.unidades.all()), [lima])
        self.assertTrue(UnidadeProdutiva.objects.filter(pk=self.unidade.pk).exists(), 'a unidade continua')

    def test_caf_unica(self):
        outra = UnidadeProdutiva.objects.create(nome='Outra')
        resposta = self.client.post(reverse('unidade_editar', args=[outra.pk]), {'nome': 'Outra', 'caf_numero': 'caf123'})
        self.assertContains(resposta, 'Esta CAF já está cadastrada')

    def test_propriedade_e_talhoes(self):
        resposta = self.client.post(reverse('propriedade_nova', args=[self.unidade.pk]),
                                    {'nome': 'Sítio Boa Vista', 'area_ha': '3,5', 'condicao': 'propria'})
        propriedade = Propriedade.objects.get()
        self.assertRedirects(resposta, reverse('propriedade_editar', args=[propriedade.pk]))
        self.assertEqual(str(propriedade.area_ha), '3.50')
        self.client.post(reverse('talhao_novo', args=[propriedade.pk]), {'nome': 'Estufa A', 'area_ha': '0,2'})
        self.client.post(reverse('talhao_novo', args=[propriedade.pk]), {'nome': 'estufa a'})
        self.assertEqual(propriedade.talhoes.count(), 1, 'nome repetido na mesma propriedade')
        talhao = propriedade.talhoes.get()
        self.client.post(reverse('talhao_ativo', args=[talhao.pk]))
        talhao.refresh_from_db()
        self.assertFalse(talhao.ativo)

    def test_documento_novo_substitui_sem_apagar(self):
        url = reverse('documento_novo', args=[self.ana.pk])
        self.client.post(url, {'tipo': 'caf', 'arquivo': SimpleUploadedFile('caf.pdf', PDF)})
        self.client.post(url, {'tipo': 'caf', 'validade': '2027-12-31', 'arquivo': SimpleUploadedFile('caf2.pdf', PDF)})
        self.client.post(url, {'tipo': 'outro', 'arquivo': SimpleUploadedFile('a.pdf', PDF)})
        self.client.post(url, {'tipo': 'outro', 'arquivo': SimpleUploadedFile('b.pdf', PDF)})
        self.client.post(url, {'tipo': 'outro', 'arquivo': SimpleUploadedFile('virus.exe', b'MZ')})

        cafs = self.ana.documentos.filter(tipo='caf')
        self.assertEqual(cafs.count(), 2, 'o anterior continua guardado')
        self.assertEqual(cafs.filter(substituido_em__isnull=True).get().validade, date(2027, 12, 31))
        self.assertEqual(self.ana.documentos.filter(tipo='outro').count(), 2, 'arquivo .exe recusado')
        self.assertEqual(self.ana.documentos_atuais().count(), 3)
        self.assertEqual(self.ana.documentos.first().enviado_por, self.admin)

    def test_pendencias(self):
        hoje = timezone.localdate()
        caio = Cooperado.objects.create(nome='Caio')
        self.assertEqual(caio.pendencias(), ['sem CPF', 'sem unidade produtiva'])
        self.assertEqual(self.ana.pendencias(), [])

        self.unidade.caf_validade = hoje + timedelta(days=10)
        self.unidade.save()
        self.assertEqual(self.ana.pendencias(), [f'CAF vence em {self.unidade.caf_validade:%d/%m/%Y}'])
        self.unidade.caf_validade = hoje - timedelta(days=1)
        self.unidade.save()
        self.assertIn('CAF vencida', self.ana.pendencias()[0])

        VinculoUnidade.objects.create(cooperado=self.beto, unidade=UnidadeProdutiva.objects.create(
            nome='Família Lima', caf_numero='CAF9', caf_validade=hoje + timedelta(days=400)))
        tela = self.client.get(reverse('cooperados_lista') + '?pendencias=1')
        self.assertContains(tela, 'Caio')
        self.assertContains(tela, 'Ana Souza')
        self.assertNotContains(tela, 'Beto Lima')

        caio.situacao, caio.desligamento = Cooperado.DESLIGADO, hoje
        caio.save()
        self.assertEqual(caio.pendencias(), [], 'desligado não tem pendências')


class ImportacaoTests(TestCase):
    def test_importa_xlsx_com_unidades(self):
        arquivo = xlsx([
            ['Nome completo', 'CPF', 'Matrícula', 'Telefone', 'Unidade', 'CAF', 'Validade da CAF', 'Admissão'],
            ['  Ana   Souza ', '529.982.247-25', '12', 51999990000, 'Família Souza', 'caf-1', '31/12/2027', date(2010, 3, 1)],
            ['João Souza', '', '13', '', 'Família Souza', '', '', ''],
            ['Beto Lima', 11144477735, '', '', '', '', '', ''],
            [None, None, None, None, None, None, None, None],
        ])
        criados, ignorados, unidades = importacao.importar(arquivo)
        self.assertEqual(len(criados), 3)
        self.assertEqual(len(unidades), 1)
        ana = Cooperado.objects.get(nome='Ana Souza')
        self.assertEqual((ana.cpf, ana.matricula, ana.telefone, ana.admissao), (CPF_A, '12', '51999990000', date(2010, 3, 1)))
        souza = UnidadeProdutiva.objects.get()
        self.assertEqual((souza.caf_numero, souza.caf_validade), ('CAF-1', date(2027, 12, 31)))
        self.assertEqual({v.cooperado.nome: v.papel for v in souza.vinculos.all()},
                         {'Ana Souza': 'titular', 'João Souza': 'membro'})
        self.assertEqual(Cooperado.objects.get(nome='Beto Lima').unidades.count(), 0)
        self.assertIsNone(ana.user, 'importar não cria acesso')

    def test_reimportar_nao_duplica(self):
        linhas = [['NOME', 'CPF'], ['Ana Souza', CPF_A], ['Caio']]
        importacao.importar(xlsx(linhas))
        criados, ignorados, _ = importacao.importar(xlsx(linhas + [['Dora']]))
        self.assertEqual([c.nome for c in criados], ['Dora'])
        self.assertEqual(ignorados, ['Ana Souza', 'Caio'])
        self.assertEqual(Cooperado.objects.count(), 3)

    def test_com_erro_nada_e_gravado(self):
        arquivo = xlsx([
            ['NOME', 'CPF', 'NASCIMENTO'],
            ['Ana', CPF_A, ''],
            ['Beto', '123', ''],
            ['Caio', CPF_A, ''],
            ['Dora', '', '31/02/1980'],
        ])
        with self.assertRaises(ValidationError) as erro:
            importacao.importar(arquivo)
        mensagens = ' '.join(erro.exception.messages)
        self.assertIn('Linha 3 (Beto): CPF inválido', mensagens)
        self.assertIn('Linha 4 (Caio): CPF repetido na linha 2', mensagens)
        self.assertIn('Linha 5 (Dora): data inválida', mensagens)
        self.assertFalse(Cooperado.objects.exists())

    def test_sem_coluna_nome(self):
        with self.assertRaisesMessage(ValidationError, 'coluna NOME'):
            importacao.importar(xlsx([['CPF'], [CPF_A]]))

    def test_csv_do_excel_em_portugues(self):
        arquivo = csv('Nome;Matrícula;E-mail\nJosé Araújo;7;JOSE@EXEMPLO.COM\n', codificacao='latin-1')
        criados, _, _ = importacao.importar(arquivo)
        self.assertEqual((criados[0].nome, criados[0].matricula, criados[0].email), ('José Araújo', '7', 'jose@exemplo.com'))

    def test_pela_tela(self):
        admin = User.objects.create_user('admin', is_staff=True, is_superuser=True)
        self.client.force_login(admin)
        resposta = self.client.post(reverse('cooperados_importar'), {'planilha': xlsx([['NOME'], ['Ana'], ['Beto']])})
        self.assertContains(resposta, '2 cooperado(s) novo(s)')
        resposta = self.client.post(reverse('cooperados_importar'), {'planilha': xlsx([['NOME', 'CPF'], ['Caio', '1']])})
        self.assertContains(resposta, 'nada foi gravado')
        self.assertEqual(Cooperado.objects.count(), 2)
        modelo = self.client.get(reverse('cooperados_modelo'))
        self.assertEqual(modelo.status_code, 200)
        self.assertEqual(Cooperado.objects.count(), 2)
