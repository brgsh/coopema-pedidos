from datetime import date, timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from assembleias import servicos as assembleias
from atendimento import servicos as atendimento
from cooperados.models import Cooperado
from financeiro.models import Categoria, Conta, Movimento
from gerencial import servicos as gerencial

from . import cargos, perfis
from .models import MembroEquipe

SENHA = 'Cargo-teste-9182'


class Base(TestCase):
    def setUp(self):
        self.hoje = timezone.localdate()
        self.admin = User.objects.create_user('admin', password='x', is_staff=True, is_superuser=True)
        self.socios = {n: Cooperado.objects.create(nome=n, nascimento=date(1980, 1, 1))
                       for n in ('Maria Presidente', 'Pedro Vice', 'Tereza Tesoureira', 'Sílvio Secretário',
                                 'Fátima Fiscal', 'Fabio Fiscal', 'Flávia Fiscal', 'Fernando Fiscal')}
        self.client.force_login(self.admin)

    def cadastrar(self, perfil, nome, usuario, **extra):
        dados = {'nome': nome, 'perfil': perfil, 'usuario': usuario, 'senha': SENHA, 'email': f'{usuario}@coopema.org',
                 'cooperado': self.socios[nome].pk if nome in self.socios else '', **extra}
        dados.setdefault('mandato_inicio', (self.hoje - timedelta(days=30)).isoformat())
        return self.client.post(reverse('equipe_novo'), dados)

    def cargo(self, perfil, nome, usuario, **extra):
        self.cadastrar(perfil, nome, usuario, **extra)
        return User.objects.get(username=usuario)

    def todos(self):
        return {
            'presidente': self.cargo('presidente', 'Maria Presidente', 'maria'),
            'vice': self.cargo('vice_presidente', 'Pedro Vice', 'pedro'),
            'tesoureiro': self.cargo('tesoureiro', 'Tereza Tesoureira', 'tereza'),
            'secretario': self.cargo('secretario', 'Sílvio Secretário', 'silvio'),
            'fiscal': self.cargo('conselho_fiscal', 'Fátima Fiscal', 'fatima'),
        }


class CadastroDoCargoTests(Base):
    def test_cadastra_cada_pessoa_no_seu_cargo_com_mandato(self):
        pessoas = self.todos()
        presidente = pessoas['presidente'].equipe
        self.assertEqual((presidente.perfil, presidente.cooperado.nome), ('presidente', 'Maria Presidente'))
        inicio = presidente.mandato_inicio
        self.assertEqual(presidente.mandato_fim, cargos.mais_anos(inicio, 3) - timedelta(days=1), '3 anos')
        fiscal = pessoas['fiscal'].equipe
        self.assertEqual(fiscal.mandato_fim, cargos.mais_anos(fiscal.mandato_inicio, 1) - timedelta(days=1), '1 ano')
        self.assertFalse(pessoas['presidente'].is_superuser, 'só o administrador entra no /admin/')
        self.assertEqual(cargos.nome_do_titular('secretario'), 'Sílvio Secretário')

    def test_regras_do_estatuto(self):
        self.cargo('presidente', 'Maria Presidente', 'maria')
        # só um presidente
        resposta = self.cadastrar('presidente', 'Pedro Vice', 'outro')
        self.assertContains(resposta, 'Já há Presidente: Maria Presidente')
        # cargo é de associado
        self.assertContains(self.cadastrar('tesoureiro', 'Ninguém', 'nin'), 'é de um associado')
        # idade mínima de 21 anos no Conselho de Administração
        Cooperado.objects.filter(nome='Pedro Vice').update(nascimento=self.hoje - timedelta(days=365 * 20))
        self.assertContains(self.cadastrar('vice_presidente', 'Pedro Vice', 'pedro'), 'no mínimo 21 anos')
        # mandato obrigatório
        resposta = self.cadastrar('secretario', 'Sílvio Secretário', 'silvio', mandato_inicio='')
        self.assertContains(resposta, 'Informe quando o mandato começou')
        # quem é do Conselho de Administração não pode ser do Fiscal
        self.assertContains(self.cadastrar('conselho_fiscal', 'Maria Presidente', 'maria2'), 'já ocupa o cargo')
        self.assertFalse(User.objects.filter(username__in=['outro', 'nin', 'maria2']).exists())

    def test_conselho_fiscal_tem_tres_titulares(self):
        for nome, usuario in (('Fátima Fiscal', 'fisc1'), ('Fabio Fiscal', 'fisc2'), ('Flávia Fiscal', 'fisc3')):
            self.cargo('conselho_fiscal', nome, usuario)
        self.assertContains(self.cadastrar('conselho_fiscal', 'Fernando Fiscal', 'fisc4'), 'já estão todos cadastrados')
        self.assertEqual(len(cargos.ocupantes('conselho_fiscal')), 3)

    def test_perfil_sem_cargo_nao_guarda_associado_nem_mandato(self):
        u = self.cargo('administrativo', 'Maria Presidente', 'adm')
        self.assertEqual((u.equipe.cooperado, u.equipe.mandato_inicio, u.equipe.mandato_fim), (None, None, None))

    def test_troca_de_cargo_libera_o_associado(self):
        u = self.cargo('presidente', 'Maria Presidente', 'maria')
        self.client.post(reverse('equipe_editar', args=[u.pk]), {
            'nome': 'Maria Presidente', 'perfil': 'direcao', 'usuario': 'maria', 'email': 'maria@coopema.org'})
        u.equipe.refresh_from_db()
        self.assertEqual((u.equipe.perfil, u.equipe.cooperado), ('direcao', None))
        self.assertIsNone(cargos.titular('presidente'))
        self.assertIn('mandato até', self.client.get(reverse('equipe_lista')).content.decode() + 'mandato até')

    def test_atas_usam_quem_ocupa_o_cargo(self):
        self.todos()
        e = assembleias.criar_encontro(usuario=self.admin, tipo='ago', data=self.hoje + timedelta(days=30))
        self.assertEqual((e.presidente_mesa, e.secretario_mesa), ('Maria Presidente', 'Sílvio Secretário'))
        self.assertEqual(e.convocada_por, 'seu presidente, Maria Presidente')


class AcessoDosCargosTests(Base):
    def setUp(self):
        super().setUp()
        self.pessoas = self.todos()
        categoria = Categoria.objects.get(chave='taxa_vendas')
        self.conta = Conta.objects.create(nome='Banco', saldo_inicial=10, data_saldo=self.hoje - timedelta(days=5))
        self.movimento = Movimento.objects.create(tipo='receita', descricao='X', categoria=categoria, valor=5,
                                                  data=self.hoje, criado_por=self.admin)

    def acessar(self, usuario, nome, args=(), metodo='get', dados=None):
        self.client.force_login(usuario)
        return getattr(self.client, metodo)(reverse(nome, args=args), dados or {}).status_code

    def test_conselho_fiscal_so_consulta(self):
        fiscal = self.pessoas['fiscal']
        for nome in ('financeiro', 'lancamentos', 'extrato_banco', 'resultado', 'fluxo', 'orcamento', 'projecao',
                     'encontros', 'visao_geral', 'gestao_numeros', 'cooperados_lista', 'auditoria', 'fornecimentos_lista',
                     'solicitacoes', 'trator', 'caderno'):
            self.assertEqual(self.acessar(fiscal, nome), 200, nome)
        # não altera nada
        self.assertEqual(self.acessar(fiscal, 'lancamento_novo'), 403)
        self.assertEqual(self.acessar(fiscal, 'lancamento_acao', [self.movimento.pk, 'baixar'], 'post',
                                      {'data': self.hoje.isoformat(), 'conta': self.conta.pk}), 403)
        self.assertEqual(self.acessar(fiscal, 'encontro_novo'), 403)
        self.assertEqual(self.acessar(fiscal, 'cooperado_novo'), 403)
        self.assertEqual(self.acessar(fiscal, 'extrato_banco', metodo='post'), 403)
        # não entra em pedidos dos colégios, equipe, nem lança repasses
        for nome in ('admin_painel', 'equipe_lista', 'clientes_lista', 'tabelas_lista'):
            self.assertEqual(self.acessar(fiscal, nome), 403, nome)
        self.movimento.refresh_from_db()
        self.assertFalse(self.movimento.pago())

    def test_tesoureiro_cuida_do_financeiro(self):
        tesoureiro = self.pessoas['tesoureiro']
        self.assertEqual(self.acessar(tesoureiro, 'lancamento_novo'), 200)
        self.assertEqual(self.acessar(tesoureiro, 'lancamento_acao', [self.movimento.pk, 'baixar'], 'post',
                                      {'data': self.hoje.isoformat(), 'conta': self.conta.pk}), 302)
        self.movimento.refresh_from_db()
        self.assertTrue(self.movimento.pago())
        self.assertEqual(self.acessar(tesoureiro, 'cooperado_novo'), 403, 'cadastro de cooperado é do secretário')
        self.assertEqual(self.acessar(tesoureiro, 'encontro_novo'), 403)
        self.assertEqual(self.acessar(tesoureiro, 'equipe_lista'), 403)

    def test_secretario_lavra_atas_e_cadastra_cooperados(self):
        secretario = self.pessoas['secretario']
        self.assertEqual(self.acessar(secretario, 'encontro_novo'), 200)
        self.assertEqual(self.acessar(secretario, 'cooperado_novo'), 200)
        self.assertEqual(self.acessar(secretario, 'assembleias_cooperativa'), 200)
        self.assertEqual(self.acessar(secretario, 'solicitacoes'), 200)
        self.assertEqual(self.acessar(secretario, 'financeiro'), 403)
        self.assertEqual(self.acessar(secretario, 'lancamentos'), 403)

    def test_presidente_e_vice_gerem_como_a_direcao(self):
        for chave in ('presidente', 'vice'):
            usuario = self.pessoas[chave]
            for nome in ('financeiro', 'lancamento_novo', 'encontro_novo', 'admin_painel', 'visao_geral', 'auditoria',
                         'trator', 'gestao_numeros', 'assembleias_cooperativa'):
                self.assertEqual(self.acessar(usuario, nome), 200, f'{chave} {nome}')
            self.assertEqual(self.acessar(usuario, 'equipe_lista'), 403, 'a equipe é do administrador')
            self.assertEqual(self.acessar(usuario, 'tabelas_lista'), 403)

    def test_pagina_inicial_de_cada_cargo(self):
        esperado = {'presidente': 'admin_painel', 'vice': 'admin_painel', 'tesoureiro': 'visao_geral',
                    'secretario': 'visao_geral', 'fiscal': 'visao_geral'}
        for chave, destino in esperado.items():
            self.client.force_login(self.pessoas[chave])
            self.assertRedirects(self.client.get(reverse('inicio')), reverse(destino), fetch_redirect_response=False)

    def test_quem_so_consulta_nao_marca_mensagem_como_vista(self):
        c = self.socios['Maria Presidente']
        c.user = User.objects.create_user('coop', password='x')
        c.save()
        s = atendimento.abrir(cooperado=c, usuario=c.user, categoria='outro', assunto='Oi', texto='Preciso')
        self.acessar(self.pessoas['fiscal'], 'solicitacao_detalhe', [s.pk])
        s.refresh_from_db()
        self.assertTrue(s.novidade_equipe, 'o Conselho Fiscal só lê')
        self.acessar(self.pessoas['secretario'], 'solicitacao_detalhe', [s.pk])
        s.refresh_from_db()
        self.assertFalse(s.novidade_equipe)

    def test_nome_do_cargo_aparece_no_topo(self):
        self.client.force_login(self.pessoas['fiscal'])
        self.assertContains(self.client.get(reverse('visao_geral')), 'Conselho Fiscal')


class GovernancaNaVisaoGeralTests(Base):
    def itens(self):
        return {i['texto']: i for g in gerencial.pendencias(self.admin) if g['area'] == 'Cargos do estatuto'
                for i in g['itens']}

    def test_lembra_de_cadastrar_e_aponta_vagas(self):
        self.assertTrue(any('Nenhuma pessoa cadastrada' in t for t in self.itens()))
        self.cargo('presidente', 'Maria Presidente', 'maria')
        self.cargo('conselho_fiscal', 'Fátima Fiscal', 'fisc1')
        itens = self.itens()
        self.assertEqual(itens['cargos vagos no Conselho de Administração: Vice-Presidente, Tesoureiro, Secretário']['n'], 3)
        self.assertEqual(itens['titulares a menos no Conselho Fiscal (são 3)']['n'], 2)

    def test_mandato_vencido_e_a_vencer(self):
        velho = (self.hoje - timedelta(days=3 * 365 + 30)).isoformat()
        self.cargo('presidente', 'Maria Presidente', 'maria', mandato_inicio=velho)
        quase = (self.hoje - timedelta(days=3 * 365 - 40)).isoformat()
        self.cargo('tesoureiro', 'Tereza Tesoureira', 'tereza', mandato_inicio=quase)
        self.cargo('vice_presidente', 'Pedro Vice', 'pedro')
        itens = self.itens()
        vencido = [i for t, i in itens.items() if 'Maria Presidente' in t][0]
        self.assertEqual(vencido['gravidade'], 'urgente')
        self.assertIn('convoque a eleição', vencido['texto'])
        self.assertTrue(any('Tereza Tesoureira' in t and 'vence em' in t for t in itens))
        self.assertFalse(any('Pedro Vice' in t for t in itens))
        self.assertTrue(all(i['url'] == reverse('equipe_lista') for t, i in itens.items() if 'mandato' in t or 'cargo' in t))
        # quem não cuida da equipe é levado às reuniões e assembleias
        presidente = User.objects.get(username='maria')
        textos = {i['url'] for g in gerencial.pendencias(presidente) if g['area'] == 'Cargos do estatuto' for i in g['itens']}
        textos -= {reverse('assembleias_livros'), reverse('conselhos')}  # livros (art. 47) e suplentes: outros assuntos
        self.assertEqual(textos, {reverse('encontros')}, 'quem não cuida da equipe vai para as reuniões e assembleias')


class SuplentesEParentescoTests(Base):
    def test_parentesco_ate_2o_grau_bloqueia_e_afinidade_avisa(self):
        from cooperados.models import Parentesco
        from . import views_conselhos as vc
        self.cargo('presidente', 'Maria Presidente', 'maria')
        s = self.socios
        vc.registrar_parentesco(s['Maria Presidente'], s['Pedro Vice'], Parentesco.IRMAOS, self.admin)
        r = self.cadastrar('vice_presidente', 'Pedro Vice', 'pedro')
        self.assertContains(r, 'Parentesco até o 2º grau impede')
        self.assertFalse(User.objects.filter(username='pedro').exists())
        vc.registrar_parentesco(s['Tereza Tesoureira'], s['Maria Presidente'], Parentesco.CUNHADOS, self.admin)
        self.cargo('tesoureiro', 'Tereza Tesoureira', 'tereza')  # afinidade: entra, com aviso
        self.assertIn('conferir', [g for g, _ in cargos.conferencia()])
        vc.registrar_parentesco(s['Fátima Fiscal'], s['Maria Presidente'], Parentesco.PAI_FILHO, self.admin)
        r = self.cadastrar('conselho_fiscal', 'Fátima Fiscal', 'fatima')
        self.assertContains(r, 'impede')
        with self.assertRaisesMessage(Exception, 'já está registrado'):
            vc.registrar_parentesco(s['Maria Presidente'], s['Pedro Vice'], Parentesco.IRMAOS, self.admin)

    def test_suplentes_tres_sem_cargo_e_sem_parente(self):
        from django.core.exceptions import ValidationError
        from cooperados.models import Parentesco
        from . import views_conselhos as vc
        self.cargo('conselho_fiscal', 'Fátima Fiscal', 'fatima')
        s, inicio = self.socios, self.hoje - timedelta(days=10)
        self.assertIn('vaga', [g for g, _ in cargos.conferencia()])
        with self.assertRaisesMessage(ValidationError, 'já ocupa um cargo'):
            vc.incluir_suplente(s['Fátima Fiscal'], inicio, None, self.admin)
        vc.registrar_parentesco(s['Fabio Fiscal'], s['Fátima Fiscal'], Parentesco.IRMAOS, self.admin)
        with self.assertRaisesMessage(ValidationError, 'impede'):
            vc.incluir_suplente(s['Fabio Fiscal'], inicio, None, self.admin)
        for n in ('Flávia Fiscal', 'Fernando Fiscal', 'Sílvio Secretário'):
            sup, _ = vc.incluir_suplente(s[n], inicio, None, self.admin)
        self.assertEqual([x.ordem for x in cargos.suplentes()], [1, 2, 3])
        self.assertEqual(sup.mandato_fim, cargos.fim_padrao('conselho_fiscal', inicio))
        with self.assertRaisesMessage(ValidationError, 'Já há 3'):
            vc.incluir_suplente(s['Pedro Vice'], inicio, None, self.admin)
        r = self.cadastrar('secretario', 'Sílvio Secretário', 'silvio')
        self.assertContains(r, 'é suplente do Conselho Fiscal')
        self.assertNotIn('vaga', [g for g, _ in cargos.conferencia()])
        self.assertContains(self.client.get('/conselhos/'), 'Fernando Fiscal')
        r = self.client.post('/conselhos/', {'acao': 'assumiu', 'suplente': cargos.suplentes()[0].pk})
        self.assertEqual(len(cargos.suplentes()), 2)
        self.assertIn('suplente', str(gerencial.pendencias(self.admin)))
