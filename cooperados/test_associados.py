from datetime import date, time, timedelta

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from assembleias import servicos as assembleias
from assembleias.models import Encontro, ReuniaoPreparatoria
from gerencial import servicos as gerencial

from . import associados
from .models import Admissao, Cooperado, Desligamento, Setor, UnidadeProdutiva

CPFS = ['52998224725', '11144477735', '39053344705', '16899535009', '08393180090']


class Base(TestCase):
    def setUp(self):
        self.hoje = timezone.localdate()
        self.admin = User.objects.create_user('admin', password='x', is_staff=True, is_superuser=True)
        self.coord = Cooperado.objects.create(nome='Coordenador Um', nascimento=date(1975, 1, 1))
        self.aux = Cooperado.objects.create(nome='Auxiliar Dois', nascimento=date(1980, 1, 1))
        self.setor = Setor.objects.create(nome='Hortaliças', coordenador=self.coord)
        self.setor.auxiliares.add(self.aux)
        self.client.force_login(self.admin)

    def assembleia(self, **extra):
        dados = dict(tipo=Encontro.AGO, data=self.hoje - timedelta(days=1), status=Encontro.REALIZADA,
                     criado_por=self.admin)
        dados.update(extra)
        return Encontro.objects.create(**dados)

    def proposta(self, **extra):
        dados = dict(nome='Joana Produtora', cpf=CPFS[0], nascimento=date(1990, 5, 5), municipio='Gravataí',
                     caf_numero='RS123', caf_validade=self.hoje + timedelta(days=300), setor=self.setor,
                     proposta_em=self.hoje - timedelta(days=20), criado_por=self.admin)
        dados.update(extra)
        return associados.proposta(Admissao(**dados), self.admin)


class AdmissaoTests(Base):
    def test_proposta_valida_fica_na_etapa_do_referendo(self):
        a = self.proposta()
        self.assertEqual(a.status, Admissao.PROPOSTA)

    def test_regras_do_art_3(self):
        with self.assertRaisesMessage(ValidationError, 'fora da área de ação'):
            self.proposta(municipio='Caxias do Sul')
        with self.assertRaisesMessage(ValidationError, 'CAF'):
            self.proposta(caf_numero=' ')
        with self.assertRaisesMessage(ValidationError, 'vencida'):
            self.proposta(caf_validade=self.hoje - timedelta(days=1))
        with self.assertRaisesMessage(ValidationError, 'idade mínima'):
            self.proposta(nascimento=self.hoje.replace(year=self.hoje.year - 15))
        with self.assertRaisesMessage(ValidationError, 'assistência'):
            self.proposta(nascimento=self.hoje.replace(year=self.hoje.year - 17))
        self.proposta(nascimento=self.hoje.replace(year=self.hoje.year - 17), assistido=True)

    def test_setor_inativo_e_proposta_repetida(self):
        outro = Setor.objects.create(nome='Leite', ativo=False)
        with self.assertRaisesMessage(ValidationError, 'setor ativo'):
            self.proposta(setor=outro)
        self.proposta()
        with self.assertRaisesMessage(ValidationError, 'em andamento'):
            self.proposta()

    def test_referendo_exige_dois_da_coordenacao_do_setor(self):
        a = self.proposta()
        estranho = Cooperado.objects.create(nome='De Fora', nascimento=date(1970, 1, 1))
        with self.assertRaisesMessage(ValidationError, 'duas pessoas diferentes'):
            associados.referendar(a, self.admin, coordenador_1=self.coord, coordenador_2=self.coord, data=self.hoje)
        with self.assertRaisesMessage(ValidationError, 'não é da Coordenação'):
            associados.referendar(a, self.admin, coordenador_1=self.coord, coordenador_2=estranho, data=self.hoje)
        associados.referendar(a, self.admin, coordenador_1=self.coord, coordenador_2=self.aux, data=self.hoje)
        self.assertEqual(a.status, Admissao.REFERENDADA)

    def test_assembleia_so_aprova_proposta_referendada_e_cria_o_associado(self):
        a = self.proposta()
        ago = self.assembleia(data=self.hoje)
        with self.assertRaisesMessage(ValidationError, 'referendada'):
            associados.aprovar(a, self.admin, ago)
        associados.referendar(a, self.admin, coordenador_1=self.coord, coordenador_2=self.aux,
                              data=self.hoje - timedelta(days=5))
        reuniao = self.assembleia(tipo=Encontro.ADMINISTRACAO, data=self.hoje)
        with self.assertRaisesMessage(ValidationError, 'assembleia geral'):
            associados.aprovar(a, self.admin, reuniao)
        cooperado = associados.aprovar(a, self.admin, ago)
        self.assertEqual((cooperado.situacao, cooperado.setor, cooperado.admissao), ('ativo', self.setor, ago.data))
        self.assertEqual(cooperado.matricula, '1')
        unidade = UnidadeProdutiva.objects.get(caf_numero='RS123')
        self.assertEqual(cooperado.vinculos.get().unidade, unidade)
        a.refresh_from_db()
        self.assertEqual((a.status, a.cooperado), (Admissao.APROVADA, cooperado))

    def test_mesma_caf_liga_o_novo_associado_como_membro_da_familia(self):
        ago = self.assembleia(data=self.hoje)
        primeiro = self.proposta()
        associados.referendar(primeiro, self.admin, coordenador_1=self.coord, coordenador_2=self.aux, data=self.hoje)
        associados.aprovar(primeiro, self.admin, ago)
        segundo = self.proposta(nome='Marido', cpf=CPFS[1])
        associados.referendar(segundo, self.admin, coordenador_1=self.coord, coordenador_2=self.aux, data=self.hoje)
        novo = associados.aprovar(segundo, self.admin, ago)
        self.assertEqual(UnidadeProdutiva.objects.count(), 1)
        self.assertEqual(novo.vinculos.get().papel, 'membro')
        self.assertEqual(novo.matricula, '2')

    def test_recusa_exige_motivo(self):
        a = self.proposta()
        with self.assertRaisesMessage(ValidationError, 'motivo'):
            associados.recusar(a, self.admin, ' ')
        associados.recusar(a, self.admin, 'Não produz na área')
        self.assertEqual(a.status, Admissao.RECUSADA)


class DesligamentoTests(Base):
    def abrir(self, tipo, **extra):
        socio = extra.pop('cooperado', None) or Cooperado.objects.create(nome='Saindo', nascimento=date(1970, 1, 1))
        d = Desligamento(cooperado=socio, tipo=tipo, motivo='Motivo', pedido_em=self.hoje - timedelta(days=60),
                         criado_por=self.admin)
        return associados.abrir_desligamento(d, self.admin)

    def test_demissao_so_conclui_depois_do_conselho(self):
        d = self.abrir(Desligamento.DEMISSAO)
        with self.assertRaisesMessage(ValidationError, 'Conselho de Administração'):
            associados.concluir(d, self.admin, data=self.hoje)
        associados.levar_ao_conselho(d, self.admin, self.hoje)
        associados.concluir(d, self.admin, data=self.hoje)
        d.cooperado.refresh_from_db()
        self.assertEqual((d.cooperado.situacao, d.cooperado.desligamento), ('desligado', self.hoje))
        self.assertEqual((d.status, d.averbado_em), (Desligamento.CONCLUIDO, self.hoje))

    def test_nao_abre_dois_nem_para_quem_ja_saiu(self):
        d = self.abrir(Desligamento.DEMISSAO)
        with self.assertRaisesMessage(ValidationError, 'em andamento'):
            self.abrir(Desligamento.EXCLUSAO, cooperado=d.cooperado)

    def test_eliminacao_exige_notificacao_reiterada_prazo_do_recurso_e_assembleia(self):
        d = self.abrir(Desligamento.ELIMINACAO)
        ago = self.assembleia(data=self.hoje)
        with self.assertRaisesMessage(ValidationError, 'notificação reiterada'):
            associados.concluir(d, self.admin, data=None, encontro=ago)
        associados.registrar_notificacao(d, self.admin, self.hoje - timedelta(days=40))
        associados.registrar_notificacao(d, self.admin, self.hoje - timedelta(days=10))
        self.assertEqual(d.recurso_ate(), self.hoje + timedelta(days=20))
        with self.assertRaisesMessage(ValidationError, 'ainda pode recorrer'):
            associados.concluir(d, self.admin, data=None, encontro=ago)
        with self.assertRaisesMessage(ValidationError, 'assembleia geral'):
            associados.concluir(d, self.admin, data=None, encontro=None)
        associados.registrar_recurso(d, self.admin, self.hoje)
        associados.concluir(d, self.admin, data=None, encontro=ago)
        d.cooperado.refresh_from_db()
        self.assertEqual((d.cooperado.situacao, d.cooperado.desligamento), ('desligado', ago.data))

    def test_recurso_fora_do_prazo(self):
        d = self.abrir(Desligamento.ELIMINACAO)
        associados.registrar_notificacao(d, self.admin, self.hoje - timedelta(days=45))
        with self.assertRaisesMessage(ValidationError, 'prazo do recurso'):
            associados.registrar_recurso(d, self.admin, self.hoje)

    def test_demissao_nao_tem_notificacao_e_cancelamento_pede_motivo(self):
        d = self.abrir(Desligamento.DEMISSAO)
        with self.assertRaisesMessage(ValidationError, 'a pedido'):
            associados.registrar_notificacao(d, self.admin, self.hoje)
        with self.assertRaisesMessage(ValidationError, 'motivo'):
            associados.cancelar_desligamento(d, self.admin, '')
        associados.cancelar_desligamento(d, self.admin, 'Desistiu')
        self.assertEqual(d.status, Desligamento.CANCELADO)

    def test_avisos_lembram_do_capital_e_da_divida(self):
        socio = Cooperado.objects.create(nome='Devedor', nascimento=date(1970, 1, 1))
        self.assertTrue(any('restituição do capital' in a for a in associados.pendencias_do_desligado(socio)))


class TelasTests(Base):
    def test_telas_abrem_e_fluxo_pela_interface(self):
        for nome in ('setores_lista', 'setor_novo', 'admissoes_lista', 'admissao_nova', 'desligamentos_lista',
                     'desligamento_novo'):
            self.assertEqual(self.client.get(reverse(nome)).status_code, 200, nome)
        r = self.client.post(reverse('admissao_nova'), {
            'nome': 'Joana', 'cpf': '529.982.247-25', 'nascimento': '1990-05-05', 'municipio': 'Viamão',
            'caf_numero': 'RS9', 'setor': self.setor.pk, 'proposta_em': self.hoje.isoformat()})
        self.assertRedirects(r, reverse('admissoes_lista'))
        a = Admissao.objects.get()
        self.assertEqual(a.cpf, '52998224725')
        self.client.post(reverse('admissao_acao', args=[a.pk, 'referendar']), {
            'coordenador_1': self.coord.pk, 'coordenador_2': self.aux.pk, 'data': self.hoje.isoformat()})
        ago = self.assembleia(data=self.hoje)
        self.client.post(reverse('admissao_acao', args=[a.pk, 'aprovar']), {'encontro': ago.pk})
        a.refresh_from_db()
        self.assertEqual(a.status, Admissao.APROVADA)
        self.assertContains(self.client.get(reverse('admissoes_lista')), 'Aprovada em assembleia')

    def test_desligamento_pela_interface_e_acao_desconhecida(self):
        socio = Cooperado.objects.create(nome='Saindo', nascimento=date(1970, 1, 1))
        self.client.post(reverse('desligamento_novo'), {
            'cooperado': socio.pk, 'tipo': 'demissao', 'motivo': 'Mudou', 'pedido_em': self.hoje.isoformat()})
        d = Desligamento.objects.get()
        self.assertEqual(self.client.post(reverse('desligamento_acao', args=[d.pk, 'xyz'])).status_code, 404)
        self.client.post(reverse('desligamento_acao', args=[d.pk, 'levar-ao-ca']), {'data': self.hoje.isoformat()})
        self.client.post(reverse('desligamento_acao', args=[d.pk, 'concluir']), {'data': self.hoje.isoformat()})
        socio.refresh_from_db()
        self.assertEqual(socio.situacao, 'desligado')

    def test_so_quem_edita_grava(self):
        leitor = User.objects.create_user('fiscal', password='x', is_staff=True)
        from pedidos.models import MembroEquipe
        MembroEquipe.objects.create(user=leitor, perfil='conselho_fiscal')
        self.client.force_login(leitor)
        self.assertEqual(self.client.get(reverse('admissoes_lista')).status_code, 200)
        self.assertEqual(self.client.post(reverse('desligamento_novo'), {}).status_code, 403)
        self.assertEqual(self.client.get(reverse('setor_novo')).status_code, 403)

    def test_alertas_na_visao_geral(self):
        a = self.proposta()
        associados.referendar(a, self.admin, coordenador_1=self.coord, coordenador_2=self.aux, data=self.hoje)
        textos = [i['texto'] for g in gerencial.pendencias(self.admin) for i in g['itens']]
        self.assertTrue(any('aguarda aprovação da assembleia' in t for t in textos), textos)
        self.assertTrue(any('sem setor' in t for t in textos), textos)


class PreparatoriasTests(Base):
    def setUp(self):
        super().setUp()
        self.ago = self.assembleia(data=self.hoje + timedelta(days=40), status=Encontro.RASCUNHO,
                                   edital_em=self.hoje + timedelta(days=5))

    def test_edital_lista_as_reunioes_dos_setores(self):
        self.assertNotIn('PREPARATÓRIAS', assembleias.gerar_edital(self.ago))
        ReuniaoPreparatoria.objects.create(encontro=self.ago, setor=self.setor, data=self.ago.data - timedelta(days=15),
                                           hora=time(19, 0), local='Salão')
        edital = assembleias.gerar_edital(self.ago)
        self.assertIn('REUNIÕES PREPARATÓRIAS', edital)
        self.assertIn('Setor Hortaliças', edital)
        self.assertIn('Salão', edital)
        self.assertNotIn('[[', edital)

    def test_avisos_de_prazo_e_de_setor_sem_reuniao(self):
        avisos = assembleias.avisos_da_convocacao(self.ago)
        self.assertTrue(any('Sem reunião preparatória marcada para: Hortaliças' in a for a in avisos), avisos)
        r = ReuniaoPreparatoria.objects.create(encontro=self.ago, setor=self.setor, data=self.ago.edital_em + timedelta(days=3))
        avisos = assembleias.avisos_das_preparatorias(self.ago)
        self.assertTrue(any('10 dias de antecedência' in a for a in avisos), avisos)
        r.data = self.ago.data - timedelta(days=45)
        r.save()
        self.assertTrue(any('mais de um mês' in a for a in assembleias.avisos_das_preparatorias(self.ago)))
        r.data = self.ago.data - timedelta(days=15)
        r.save()
        self.assertEqual(assembleias.avisos_das_preparatorias(self.ago), [])

    def test_marcar_pela_tela_do_encontro(self):
        url = reverse('encontro', args=[self.ago.pk])
        self.client.post(url, {'acao': 'prep_nova', 'setor': self.setor.pk,
                               'data': (self.ago.data - timedelta(days=12)).isoformat(), 'hora': '19:00'})
        r = ReuniaoPreparatoria.objects.get()
        self.assertContains(self.client.get(url), 'Reuniões preparatórias dos setores')
        self.client.post(url, {'acao': 'prep_realizada', 'reuniao': r.pk})
        r.refresh_from_db()
        self.assertTrue(r.realizada)
        self.client.post(url, {'acao': 'prep_remover', 'reuniao': r.pk})
        self.assertFalse(ReuniaoPreparatoria.objects.exists())

    def test_sem_setores_nada_a_avisar(self):
        Setor.objects.all().update(ativo=False)
        self.assertEqual(assembleias.avisos_das_preparatorias(self.ago), [])
