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
from financeiro.models import Conta
from pedidos.models import MembroEquipe, Produto

from . import padroes, servicos
from .models import Cooperativa, Encontro, ItemPauta, Modelo, Presenca, quorum_minimo


class DadosDoEstatutoTests(TestCase):
    def test_dados_da_cooperativa_vem_do_estatuto(self):
        c = Cooperativa.atual()
        self.assertEqual(c.cnpj, '18.028.147/0001-55')
        self.assertEqual(c.municipio, 'Gravataí/RS')
        self.assertIn('Rodovia Teixeirinha, nº 15.689', c.sede)
        self.assertEqual(c.razao_social, 'COOPERATIVA DOS PEQUENOS PRODUTORES DE MORUNGAVA — COOPEMA')
        self.assertEqual(c.fim_exercicio_mes, 12)

    def test_modelos_prontos_sao_os_corrigidos_para_todos_os_tipos(self):
        for tipo, _ in Encontro.TIPOS:
            for finalidade in ('edital', 'ata'):
                self.assertTrue(Modelo.objects.filter(finalidade=finalidade, tipo=tipo, ativo=True).exists())
        ago = Modelo.objects.get(finalidade='ata', tipo='ago', ativo=True)
        self.assertIn('art. 25 do Estatuto', ago.corpo)
        self.assertNotIn('honorários', ago.pauta_padrao)
        self.assertEqual(len(ago.pauta_padrao.splitlines()), 5)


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
        cooperativa.jornal_edital = ''
        cooperativa.save()

    def _equipe(self, nome, perfil, cooperado=None):
        user = User.objects.create_user(nome, password='x', is_staff=True)
        MembroEquipe.objects.create(user=user, perfil=perfil, cooperado=cooperado,
                                    mandato_inicio=self.hoje - timedelta(days=60) if cooperado else None)
        return user

    def _cooperado(self, nome):
        c = Cooperado.objects.create(user=User.objects.create_user(nome.lower().replace(' ', ''), password='x'),
                                     nome=nome)
        VinculoUnidade.objects.create(cooperado=c, unidade=UnidadeProdutiva.objects.create(nome=f'Fam {nome}'))
        Propriedade.objects.create(unidade=c.unidades.get(), nome=f'Sítio {nome}')
        return c

    def conselho(self, perfil, indice):
        """Dá o cargo a um dos cooperados de teste."""
        return self._equipe(f'cargo{perfil}{indice}', perfil, self.cooperados[indice])

    def conselho_de_administracao(self):
        for n, perfil in enumerate(('presidente', 'vice_presidente', 'tesoureiro', 'secretario')):
            self.conselho(perfil, n)

    def encontro(self, tipo=Encontro.AGO, dias=30, **extra):
        return servicos.criar_encontro(usuario=self.admin, tipo=tipo, data=self.hoje + timedelta(days=dias),
                                       hora=time(9, 0), **extra)

    def presentes(self, encontro, n):
        servicos.registrar_presencas(encontro, [p.pk for p in encontro.presencas.all()[:n]])


class RegrasTests(Base):
    def test_quorum_da_assembleia(self):
        self.assertEqual([quorum_minimo(c, 90) for c in (1, 2, 3)], [60, 46, 10])
        self.assertEqual([quorum_minimo(c, 100) for c in (1, 2, 3)], [67, 51, 10], '2/3 arredonda para cima')
        self.assertEqual(quorum_minimo(3, 8), 8, 'com menos de 10 associados, todos')

    def test_cria_com_a_pauta_do_estatuto_e_lista_de_presenca(self):
        Cooperado.objects.filter(pk=self.cooperados[0].pk).update(situacao='afastado')
        Cooperado.objects.filter(pk=self.cooperados[1].pk).update(situacao='desligado')
        e = self.encontro()
        self.assertEqual(e.pauta.count(), 5)
        self.assertTrue(e.pauta.first().titulo.startswith('Admissão, demissão e eliminação'))
        self.assertEqual(e.presencas.count(), 11, 'todos os associados, menos o desligado')
        self.assertEqual((e.aptos, e.presidente_mesa, e.local), (11, 'Maria Presidente', 'Estrada Geral, 100, Morungava'))

    def test_lista_das_reunioes_dos_conselhos_sao_os_conselheiros(self):
        self.conselho_de_administracao()
        self.conselho('conselho_fiscal', 5)
        self.conselho('conselho_fiscal', 6)
        ca, cf = self.encontro('administracao'), self.encontro('fiscal')
        self.assertEqual(sorted(p.nome for p in ca.presencas.all()),
                         ['Cooperado 01', 'Cooperado 02', 'Cooperado 03', 'Cooperado 04'])
        self.assertEqual(sorted(p.nome for p in cf.presencas.all()), ['Cooperado 06', 'Cooperado 07'])
        self.assertEqual((cf.presidente_mesa, cf.secretario_mesa), ('', ''), 'o relator é escolhido na 1ª reunião')

    def test_edital_vem_preenchido(self):
        e = self.encontro()
        e.hora_segunda, e.hora_terceira = time(10, 0), time(11, 0)
        e.edital_em, e.convocada_por = self.hoje, 'seu presidente, Maria Presidente'
        e.ca_deliberou_em = self.hoje - timedelta(days=3)
        e.save()
        edital = servicos.gerar_edital(e)
        for trecho in ('CONVOCAÇÃO DE ASSEMBLEIA GERAL ORDINÁRIA', 'CNPJ 12.345.678/0001-90',
                       'Estrada Geral, 100, Morungava', 'após deliberação do Conselho de Administração de ',
                       'com intervalo mínimo de uma hora', '1ª chamada: às 09h00', 'no mínimo 8',
                       '2ª chamada: às 10h00', 'no mínimo 7', '3ª chamada: às 11h00',
                       'existentes na data da expedição deste edital é de 12', 'ORDEM DO DIA:',
                       '1. Admissão, demissão e eliminação de associados',
                       '5. Outros assuntos de interesse social, excluídos os de competência exclusiva',
                       'seu presidente, Maria Presidente'):
            self.assertIn(trecho, edital)
        self.assertNotIn('[[', edital)
        self.assertNotIn('honorários', edital)

    def test_o_que_falta_vira_linha_para_escrever(self):
        Cooperativa.objects.update(cnpj='')
        edital = servicos.gerar_edital(self.encontro())
        self.assertIn('CNPJ ________________', edital)
        self.assertIn('às ________________', edital, 'hora da 2ª chamada não informada')

    def test_ata_da_ordinaria_segue_o_estatuto(self):
        self.conselho_de_administracao()
        e = self.encontro()
        self.presentes(e, 9)
        e.edital_em, e.hora_fim = self.hoje, time(11, 30)
        e.coordenador_contas, e.secretario_contas = 'Zélia Coordenadora', 'Hugo Auxiliar'
        e.comissao_ata = 'Ana Associada\nBeto Associado'
        e.save()
        Presenca.objects.filter(encontro=e, cooperado=self.cooperados[1]).update(presente=False)  # o vice não veio
        item = e.pauta.get(ordem=2)
        item.discussao, item.deliberacao, item.favor, item.contra, item.secreta = 'Foi lido o relatório.', 'Contas aprovadas.', 8, 1, True
        item.save()
        ata = servicos.gerar_ata(e)
        for trecho in ('ATA DA ASSEMBLEIA GERAL ORDINÁRIA DA COOPERATIVA', 'presença de 8 associados, de um total de 12 '
                       'associados existentes na data do edital', 'quórum de instalação de 8 associados',
                       'art. 20 do Estatuto', 'indicado Zélia Coordenadora', 'escolheu Hugo Auxiliar',
                       'deixaram a mesa', 'art. 24 do Estatuto', 'art. 29, § 1º', 'Votação secreta.',
                       'Item 2 — Prestação de contas', 'Deliberação: Contas aprovadas. (votos: 8 a favor, 1 contra.)',
                       'lavrada, lida, aprovada e assinada ao final dos trabalhos', 'art. 27 do Estatuto',
                       'Ana Associada', 'Beto Associado'):
            self.assertIn(trecho, ata, trecho)
        self.assertIn('Cooperado 01 — Presidente', ata, 'conselheiros presentes assinam com o cargo')
        self.assertNotIn('[[', ata)
        self.assertIn(f'relativa ao exercício de {servicos.exercicio_da(e.data)}', ata)
        self.assertNotIn('Cooperado 02 — Vice', ata, 'o vice não veio')
        self.assertIn('Deliberação: ________________', ata)
        self.assertNotIn('honorários', ata)

    def test_exercicio_da_ago_e_o_ano_anterior(self):
        e = servicos.criar_encontro(usuario=self.admin, tipo='ago', data=date(2027, 2, 20))
        self.assertIn('relativa ao exercício de 2026', servicos.gerar_edital(e))

    def test_avisos_de_prazo_chamadas_e_conselho(self):
        e = self.encontro(dias=30)
        avisos = ' '.join(servicos.avisos_da_convocacao(e))
        self.assertIn('Informe a data do edital', avisos)
        self.assertIn('após deliberação do Conselho de Administração', avisos)
        e.edital_em = e.data - timedelta(days=5)
        self.assertIn('fora do prazo', ' '.join(servicos.avisos_da_convocacao(e)))
        e.edital_em, e.ca_deliberou_em = e.data - timedelta(days=10), self.hoje
        self.assertFalse(any('prazo' in a or 'Conselho de Administração' in a for a in servicos.avisos_da_convocacao(e)))
        julho = servicos.criar_encontro(usuario=self.admin, tipo='ago', data=date(2027, 7, 10))
        self.assertTrue(any('três primeiros meses' in a for a in servicos.avisos_da_convocacao(julho)))
        self.assertEqual(servicos.avisos_da_convocacao(self.encontro('administracao')), [])

    def test_intervalo_minimo_de_uma_hora_entre_as_chamadas(self):
        e = self.encontro()
        e.hora_segunda, e.hora_terceira = time(9, 30), time(11, 0)
        self.assertFalse(servicos.intervalo_das_chamadas_ok(e))
        self.assertTrue(any('intervalo mínimo de uma hora' in a for a in servicos.avisos_da_convocacao(e)))
        with self.assertRaisesMessage(ValidationError, 'intervalo mínimo de uma hora'):
            servicos.convocar_no_portal(e, self.admin)
        e.hora_segunda = time(10, 0)
        self.assertTrue(servicos.intervalo_das_chamadas_ok(e))

    def test_extraordinaria_exige_dois_tercos_dos_presentes_nas_materias_do_art_31(self):
        e = self.encontro('age')
        self.presentes(e, 12)
        ok = ItemPauta.objects.create(encontro=e, titulo='Reforma do Estatuto', exclusiva=True, favor=8, contra=4,
                                      deliberacao='Aprovada.')
        ruim = ItemPauta.objects.create(encontro=e, titulo='Alienar o imóvel', exclusiva=True, favor=7, contra=5,
                                        deliberacao='Votada.')
        comum = ItemPauta.objects.create(encontro=e, titulo='Outro assunto', favor=1, deliberacao='Ok.')
        sem_votos = ItemPauta.objects.create(encontro=e, titulo='Fusão', exclusiva=True, deliberacao='Decidido.')
        avisos = servicos.avisos_da_ata(e)
        self.assertEqual(len(avisos), 2)
        self.assertTrue(any('Item 2' in a and 'não atingem os 2/3' in a for a in avisos))
        self.assertTrue(any('Item 4' in a and 'informe os votos' in a for a in avisos))
        ata = servicos.gerar_ata(e)
        self.assertIn('atingindo os 2/3 dos associados presentes (8 de 12)', ata)
        self.assertIn('DELIBERAÇÃO NÃO APROVADA', ata)
        self.assertIn('a validade da deliberação exige os votos de 2/3 dos associados presentes (8 de 12)', ata)
        self.assertNotIn('Alienar o imóvel.\nDeliberação: Votada. (votos: 7 a favor, 5 contra.)\nResultado: 7 votos a favor, atingindo', ata)

    def test_quorum_de_cada_orgao_para_encerrar(self):
        self.conselho_de_administracao()
        ca = self.encontro('administracao')
        self.assertEqual(ca.quorum(), 3)
        self.assertIn('maioria dos 4 membros do Conselho de Administração', ca.regra_do_quorum())
        self.presentes(ca, 2)
        with self.assertRaisesMessage(ValidationError, 'são necessários 3 (maioria dos 4 membros'):
            servicos.encerrar(ca, self.admin)
        self.presentes(ca, 3)
        servicos.encerrar(ca, self.admin)
        self.assertIn('ATA DA REUNIÃO ORDINÁRIA DO CONSELHO DE ADMINISTRAÇÃO', ca.texto)
        self.assertIn('Cooperado 01 — Presidente', ca.texto)
        self.assertIn('voto de desempate', ca.texto)
        self.assertIn('Ausentes: Cooperado 04 (sem justificativa).', ca.texto)

        for n in (5, 6, 7):
            self.conselho('conselho_fiscal', n)
        cf = self.encontro('fiscal')
        self.assertEqual(cf.quorum(), 3)
        self.presentes(cf, 2)
        with self.assertRaisesMessage(ValidationError, 'participação mínima de 3 membros do Conselho Fiscal'):
            servicos.encerrar(cf, self.admin)
        self.presentes(cf, 3)
        servicos.encerrar(cf, self.admin)
        self.assertIn('Dirigiu os trabalhos o relator', cf.texto)
        self.assertIn('art. 43, § 4º', cf.texto)

    def test_resumo_financeiro_nas_atas_dos_conselhos(self):
        Conta.objects.create(nome='Sicredi', saldo_inicial=D('1500.50'), data_saldo=self.hoje - timedelta(days=5))
        self.conselho_de_administracao()
        ca = self.encontro('administracao')
        self.presentes(ca, 3)
        ata = servicos.gerar_ata(ca)
        self.assertIn('Saldo em caixa e nos bancos: R$ 1.500,50 (Sicredi: R$ 1.500,50)', ata)
        self.assertIn('Linhas do extrato bancário ainda não conferidas com a escrituração: 0', ata)
        self.assertNotIn('Saldo em caixa', servicos.gerar_ata(self.encontro('ago')), 'só nas atas dos conselhos')

    def test_ata_assinada_trava(self):
        e = self.encontro('informativa')
        servicos.encerrar(e, self.admin)
        with self.assertRaisesMessage(ValidationError, 'Anexe'):
            servicos.arquivar_assinada(e, self.admin, None)
        servicos.arquivar_assinada(e, self.admin, SimpleUploadedFile('ata.pdf', b'%PDF-1.4'))
        self.assertTrue(e.travada())
        with self.assertRaisesMessage(ValidationError, 'Informe o motivo'):
            servicos.reabrir(e, self.admin, ' ')
        servicos.reabrir(e, self.admin, 'Corrigir data')
        self.assertEqual(e.status, Encontro.REALIZADA)

    def test_assembleia_sem_quorum_nao_encerra(self):
        e = self.encontro()
        self.presentes(e, 5)
        with self.assertRaisesMessage(ValidationError, 'Não há quórum: 5 presentes, são necessários 8'):
            servicos.encerrar(e, self.admin)
        e.convocacao = 3
        e.save()
        with self.assertRaisesMessage(ValidationError, 'necessários 10'):
            servicos.encerrar(e, self.admin)
        self.presentes(e, 10)
        servicos.encerrar(e, self.admin)
        self.assertEqual(e.status, Encontro.REALIZADA)

    def test_convocacao_no_portal_pede_ciencia(self):
        e = self.encontro()
        aviso = servicos.convocar_no_portal(e, self.admin)
        self.assertEqual((aviso.tipo, aviso.pede_ciencia, e.status), ('convocacao', True, Encontro.CONVOCADA))
        self.assertIn('CONVOCAÇÃO DE ASSEMBLEIA GERAL ORDINÁRIA', aviso.texto)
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
        ata = servicos.gerar_ata(self.encontro('planejamento', planejamento=plan))
        self.assertIn('Cooperado 01: Alface', ata)
        self.assertIn('entregar 600 maço', ata)


class ControlesDoEstatutoTests(Base):
    def reuniao(self, dias_atras, ausente=None, justificativa='', **extra):
        e = servicos.criar_encontro(usuario=self.admin, tipo='administracao', data=self.hoje - timedelta(days=dias_atras),
                                    **extra)
        presentes = [p.pk for p in e.presencas.all() if p.cooperado_id != (ausente.pk if ausente else None)]
        justificativas = {p.pk: justificativa for p in e.presencas.all() if ausente and p.cooperado_id == ausente.pk}
        servicos.registrar_presencas(e, presentes, justificativas=justificativas)
        e.status = Encontro.REALIZADA
        e.save()
        return e

    def test_faltas_sem_justificativa_perdem_o_cargo(self):
        self.conselho_de_administracao()
        faltoso = self.cooperados[3]
        self.reuniao(90, faltoso)
        self.reuniao(60, faltoso, justificativa='Doença na família')
        self.reuniao(45, faltoso, extraordinaria=True)   # extraordinária não conta
        self.reuniao(30, faltoso)
        self.reuniao(10, faltoso)
        faltas = {f['cooperado']: f for f in servicos.controle_de_faltas()}
        self.assertEqual((faltas[faltoso]['seguidas'], faltas[faltoso]['perde_o_cargo']), (2, False))
        self.reuniao(2, faltoso)
        f = {f['cooperado']: f for f in servicos.controle_de_faltas()}[faltoso]
        self.assertEqual((f['seguidas'], f['perde_o_cargo']), (3, True))
        self.assertNotIn(self.cooperados[0], {f['cooperado'] for f in servicos.controle_de_faltas()})

    def test_seis_faltas_intercaladas_no_ano(self):
        self.conselho_de_administracao()
        faltoso = self.cooperados[2]
        ano = self.hoje.year
        # Doze reuniões ordinárias em datas do ano corrente; o conselheiro falta em seis, alternadas.
        for n in range(12):
            e = servicos.criar_encontro(usuario=self.admin, tipo='administracao', data=date(ano, 1, 1) + timedelta(days=n * 10))
            ausente = n % 2 == 0
            servicos.registrar_presencas(e, [p.pk for p in e.presencas.all() if not (ausente and p.cooperado_id == faltoso.pk)])
            e.status = Encontro.ASSINADA
            e.save()
        f = {f['cooperado']: f for f in servicos.controle_de_faltas(date(ano, 12, 31))}[faltoso]
        self.assertEqual((f['seguidas'], f['no_ano'], f['perde_o_cargo']), (0, 6, True))

    def test_reuniao_mensal_dos_conselhos(self):
        situacao = {c['tipo']: c for c in servicos.reunioes_dos_conselhos()}
        self.assertTrue(situacao['administracao']['atrasada'])
        self.assertIsNone(situacao['administracao']['ultima'])
        self.conselho_de_administracao()
        self.reuniao(10)
        situacao = {c['tipo']: c for c in servicos.reunioes_dos_conselhos()}
        self.assertEqual((situacao['administracao']['dias'], situacao['administracao']['atrasada']), (10, False))
        self.assertTrue(situacao['fiscal']['atrasada'])
        self.reuniao(60, extraordinaria=True)
        self.assertEqual({c['tipo']: c for c in servicos.reunioes_dos_conselhos()}['administracao']['dias'], 10)

    def test_visao_geral_avisa(self):
        from gerencial import servicos as gerencial
        self.conselho_de_administracao()
        faltoso = self.cooperados[3]
        for dias in (70, 50, 5):
            self.reuniao(dias, faltoso)
        itens = {i['texto']: i for g in gerencial.pendencias(self.admin) if g['area'] == 'Cargos do estatuto'
                 for i in g['itens']}
        self.assertTrue(any('Cooperado 04 atingiu o limite de faltas' in t and i['gravidade'] == 'urgente'
                            for t, i in itens.items()))
        self.assertTrue(any('reunião mensal do Conselho Fiscal sem registro (nenhuma registrada)' in t for t in itens))
        self.assertFalse(any('Conselho de Administração sem registro' in t for t in itens))


class TelasTests(Base):
    def test_fluxo_pela_tela(self):
        self.client.force_login(self.administrativo)
        resposta = self.client.post(reverse('encontro_novo'), {'tipo': 'ago', 'data': (self.hoje + timedelta(days=40)).isoformat(),
                                                               'hora': '09:00'})
        e = Encontro.objects.get()
        self.assertRedirects(resposta, reverse('encontro', args=[e.pk]))
        pagina = self.client.get(reverse('encontro', args=[e.pk]))
        self.assertContains(pagina, 'CONVOCAÇÃO DE ASSEMBLEIA GERAL ORDINÁRIA')
        self.assertContains(pagina, 'Informe a data do edital')
        self.assertContains(pagina, 'quórum exigido')

        presentes = [p.pk for p in e.presencas.all()[:9]]
        self.client.post(reverse('encontro', args=[e.pk]), {'acao': 'presenca', 'presente': presentes,
                                                            'convidados': 'Dra. Assessora\nSr. Contador'})
        self.assertEqual((e.presentes(), e.presencas.filter(cooperado__isnull=True).count()), (11, 2))

        self.client.post(reverse('encontro', args=[e.pk]), {'acao': 'pauta_nova', 'titulo': 'Compra de equipamento'})
        item = e.pauta.get(titulo='Compra de equipamento')
        self.client.post(reverse('encontro', args=[e.pk]), {
            'acao': 'pauta_item', 'item': item.pk, f'i{item.pk}-titulo': item.titulo, f'i{item.pk}-discussao': 'Debatido.',
            f'i{item.pk}-deliberacao': 'Aprovada a compra.', f'i{item.pk}-favor': '10', f'i{item.pk}-secreta': 'on'})
        item.refresh_from_db()
        self.assertTrue(item.secreta)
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

    def test_dados_do_encontro_por_tipo(self):
        self.client.force_login(self.direcao)
        ago, ca = self.encontro('ago'), self.encontro('administracao')
        campos = lambda e: set(self.client.get(reverse('encontro', args=[e.pk])).context['form'].fields)
        self.assertTrue({'ca_deliberou_em', 'coordenador_contas', 'comissao_ata', 'edital_em'} <= campos(ago))
        self.assertFalse({'ca_deliberou_em', 'coordenador_contas', 'comissao_ata', 'convocacao', 'aptos'} & campos(ca))
        self.assertIn('extraordinaria', campos(ca))
        resposta = self.client.post(reverse('encontro', args=[ago.pk]), {
            'acao': 'dados', 'data': ago.data.isoformat(), 'convocacao': '1', 'hora': '09:00', 'hora_segunda': '10:00',
            'coordenador_contas': 'Zélia', 'ca_deliberou_em': self.hoje.isoformat(), 'aptos': '40',
            'edital_em': self.hoje.isoformat(), 'presidente_mesa': 'M', 'secretario_mesa': 'J'})
        ago.refresh_from_db()
        self.assertEqual((ago.coordenador_contas, ago.aptos), ('Zélia', 40))

    def test_presenca_com_justificativa_no_conselho(self):
        self.conselho_de_administracao()
        ca = self.encontro('administracao')
        self.client.force_login(self.direcao)
        ausente = ca.presencas.get(nome='Cooperado 02')
        self.client.post(reverse('encontro', args=[ca.pk]), {
            'acao': 'presenca', 'presente': [p.pk for p in ca.presencas.exclude(pk=ausente.pk)],
            f'just_{ausente.pk}': 'Viagem a trabalho'})
        ausente.refresh_from_db()
        self.assertEqual((ausente.presente, ausente.justificativa), (False, 'Viagem a trabalho'))
        self.assertContains(self.client.get(reverse('encontro', args=[ca.pk])), 'Justificativa de ausência')

    def test_impressos_abrem(self):
        e = self.encontro()
        self.client.force_login(self.direcao)
        for nome in ('encontros', 'encontro_novo', 'assembleias_cooperativa', 'assembleias_modelos'):
            self.assertEqual(self.client.get(reverse(nome)).status_code, 200, nome)
        for nome in ('encontro', 'encontro_edital', 'encontro_ata', 'encontro_presenca'):
            self.assertEqual(self.client.get(reverse(nome, args=[e.pk])).status_code, 200, nome)
        self.assertContains(self.client.get(reverse('encontro_presenca', args=[e.pk])), 'Cooperado 01')
        self.assertContains(self.client.get(reverse('encontro_ata', args=[e.pk])), 'Rascunho para revisão')
        age = self.encontro('age')
        self.assertContains(self.client.get(reverse('encontro', args=[age.pk])), 'competência exclusiva da assembleia extraordinária')
        self.assertNotIn('competência exclusiva da assembleia extraordinária (art. 31)', servicos.gerar_edital(age))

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
