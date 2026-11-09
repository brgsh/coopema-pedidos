"""Parity and security at the presentation boundary. Entirely fabricated records."""
import json
from datetime import timedelta
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse
from recibos.tests import Base, SEMANA
from recibos import servicos
from recibos.models import Modalidade, NumeracaoSemana, Recibo, SequenciaRecibo


class InterfaceTests(Base):
    def setUp(self):
        super().setUp()
        self.publicar()
        self.e = self.entrega(self.alfa, self.m['emef'], {self.alface:'5'})
        self.query = {'rede':self.rede.codigo, 'data':SEMANA.isoformat()}
        from urllib.parse import urlencode
        self.q = '?' + urlencode(self.query)
        self.client.force_login(self.adm)

    def estado(self):
        return (Recibo.objects.count(),Recibo.history.count(), NumeracaoSemana.objects.count(),
                list(SequenciaRecibo.objects.values_list('proximo',flat=True)))

    def post(self, data, client=None):
        return (client or self.client).post(reverse('api_recibos_emitir')+self.q,
                    json.dumps(data),content_type='application/json')

    def test_consulta_repete_servico_sem_consumir_reserva(self):
        antes = self.estado()
        dado = self.client.get(reverse('api_recibos')+self.q).json()
        antigo = servicos.recibos_esperados(self.rede,SEMANA)['itens'][0]
        self.assertEqual(dado['itens'][0]['pendencias'], antigo['pendencias'])
        self.assertEqual(dado['itens'][0]['total_centavos'],1830)
        self.assertEqual(dado['itens'][0]['itens'][0]['quantidade'],'5.000')
        self.assertEqual(dado['itens'][0]['estado'],'pronto')
        self.assertEqual(dado['itens'][0]['conferencia'],{'cadastro_consistente':True,'documentacao_verificada':True})
        self.assertEqual(self.estado(),antes)

    def test_permissoes_equivalentes_no_menu_e_api(self):
        from pedidos.perfis import PERMISSOES,pode
        for p,_ in __import__('pedidos.perfis',fromlist=['PERFIS_EQUIPE']).PERFIS_EQUIPE:
            u = self._equipe('perfil_'+p,p)
            self.client.force_login(u)
            c = self.client.get(reverse('api_contexto')).json()
            links = [i['href'] for g in c['menu'] for i in g['itens']]
            esperado = pode(u,'recibos.ver')
            self.assertEqual('/app/recibos/' in links,esperado,p)
            self.assertEqual(self.client.get(reverse('api_recibos')+self.q).status_code,200 if esperado else 403,p)
            self.assertEqual(set(c['permissoes']),{k for k in PERMISSOES if pode(u,k)})

    def test_anonimo_inativo_e_papel_sem_permissao(self):
        for u in [None,self.operador,User.objects.create_user('sem_papel')]:
            if u:self.client.force_login(u)
            else:self.client.logout()
            r=self.client.get(reverse('api_recibos')+self.q)
            self.assertEqual(r.status_code,401 if u is None else 403)
            self.assertIn('no-store',r['Cache-Control'])
        self.adm.is_active=False;self.adm.save()
        self.client.force_login(self.adm)
        self.assertEqual(self.client.get(reverse('api_recibos')+self.q).status_code,401)

    def test_filtros_vazios_validos_sem_resultado_e_datas_invalidas(self):
        for extra in [{'modalidade':'','rota':'','escola':'','estado':''},{'estado':'emitido'},
                      {'data':(SEMANA+timedelta(days=1)).isoformat()}]:
            r=self.client.get(reverse('api_recibos'),{**self.query,**extra})
            self.assertEqual(r.status_code,200)
        for extra in [{'data':'errada'},{'data':'2026-02-30'},{'data':'20261026'},{'rota':'abc'},
                      {'pagina':'2'},{'pagina':'9'*10000},{'estado':'desconhecido'}]:
            self.assertEqual(self.client.get(reverse('api_recibos'),{**self.query,**extra}).status_code,422,extra)
        self.rede.ativa=False;self.rede.save()
        resultado=self.client.get(reverse('api_recibos'),self.query).json()
        self.assertIn(self.rede.codigo,[r['codigo'] for r in resultado['opcoes']['redes']])

    def test_objetos_de_outra_rede_nao_entram_no_filtro(self):
        m=Modalidade.objects.create(rede=self.estadual,codigo='teste',nome='Outra rede')
        for extra in [{'modalidade':m.pk},{'escola':9999999},{'entrega':99999}]:
            self.assertEqual(self.client.get(reverse('api_recibos'),{**self.query,**extra}).status_code,404)
        self.assertEqual(self.client.get(reverse('api_recibos'),{**self.query,'rede':'NAO_EXISTE'}).status_code,404)

    def test_paginacao_nao_perde_modalidades_mesma_escola(self):
        for i in range(21):
            from recibos.models import Escola
            e=Escola.objects.create(rede=self.rede,nome=f'Fictícia {i}',rota_padrao=self.r1)
            self.entrega(e,self.m['emef'],{self.alface:'1'})
        self.entrega(self.alfa,self.m['eja'],{self.alface:'2'})
        a=self.client.get(reverse('api_recibos'),self.query).json()
        b=self.client.get(reverse('api_recibos'),{**self.query,'pagina':'2'}).json()
        ids=[i['id'] for i in a['itens']+b['itens']]
        self.assertEqual(len(set(ids)),23)
        self.assertEqual(a['paginacao']['total'],23)

    def test_reserva_exige_selecao_explicita_e_contexto_correto(self):
        antes=self.estado()
        for data in [{},{'entregas':[]},{'entregas':[True]},{'entregas':[str(self.e.pk)]},
                     {'entregas':[self.e.pk,self.e.pk]},{'entregas':[self.e.pk],'aceitar_variante_longa':'sim'}]:
            self.assertEqual(self.post(data).status_code,422,data)
            self.assertEqual(self.estado(),antes)
        self.assertEqual(self.post({'entregas':[99999]}).status_code,404)
        self.client.force_login(self.tesoureiro)
        self.assertEqual(self.post({'entregas':[self.e.pk]}).status_code,403)
        self.assertEqual(self.estado(),antes)

    def test_bloqueio_documental_sem_reserva(self):
        from recibos.models import DocumentosSemana
        DocumentosSemana.objects.filter(rede=self.rede).update(notas='')
        antes=self.estado()
        r=self.post({'entregas':[self.e.pk]})
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json()['emitidos'],[])
        self.assertTrue(r.json()['pendentes'])
        self.assertEqual(self.estado(),antes)

    def test_emissao_reenvio_e_pdf_snapshot_mesmo_servico(self):
        r=self.post({'entregas':[self.e.pk]})
        self.assertEqual(r.status_code,200,r.content)
        recibo=Recibo.objects.get()
        antes=self.estado()
        self.assertEqual(self.post({'entregas':[self.e.pk]}).json()['emitidos'],[])
        self.assertEqual(self.estado(),antes)
        resposta=self.client.get(reverse('api_recibos_pdf',args=[recibo.pk])+self.q)
        self.assertEqual(resposta.content,servicos.pdf_emitidos([recibo]))
        self.assertIn('no-store',resposta['Cache-Control'])
        self.assertEqual(self.client.get(reverse('api_recibos_pdf',args=[recibo.pk]),
            {'rede':self.estadual.codigo,'data':SEMANA.isoformat()}).status_code,404)
        self.assertEqual(self.client.get(reverse('api_recibos_pdf',args=[recibo.pk]),
            {**self.query,'data':(SEMANA+timedelta(days=1)).isoformat()}).status_code,404)
        recibo.dados['total']='0.01';recibo.save()
        self.assertEqual(self.client.get(reverse('api_recibos_pdf',args=[recibo.pk])+self.q).status_code,422)

    def test_previa_nao_altera_estado_e_vazio_nao_imprime_todos(self):
        antes=self.estado()
        r=self.client.get(reverse('api_recibos_previa')+self.q)
        self.assertEqual(r.status_code,200)
        self.assertTrue(r.content.startswith(b'%PDF'))
        self.assertEqual(self.estado(),antes)
        self.assertEqual(self.client.get(reverse('api_recibos_previa'),{**self.query,'estado':'emitido'}).status_code,422)

    def test_sessao_csrf_login_logout_erros_e_sem_redirecionamento_externo(self):
        c=Client(enforce_csrf_checks=True)
        r=c.get(reverse('api_contexto'))
        self.assertEqual(r.status_code,401)
        token=r['X-CSRFToken']
        self.assertEqual(c.post(reverse('api_login'),json.dumps({'username':'adm','password':'x'}),content_type='application/json').status_code,403)
        self.assertEqual(c.post(reverse('api_login'),json.dumps({'username':'adm','password':'errada'}),
            content_type='application/json',HTTP_X_CSRFTOKEN=token).status_code,400)
        self.assertEqual(c.post(reverse('api_login'),json.dumps({'username':'adm','password':'x','next':'https://example.org'}),
            content_type='application/json',HTTP_X_CSRFTOKEN=token).status_code,200)
        ctx=c.get(reverse('api_contexto')).json()
        self.assertEqual(c.post(reverse('api_logout')).status_code,403)
        self.assertEqual(c.post(reverse('api_logout'),HTTP_X_CSRFTOKEN=ctx['csrf']).status_code,200)
        self.assertEqual(c.get(reverse('api_contexto')).status_code,401)
        self.assertEqual(self.client.get(reverse('api_recibos_emitir')+self.q).status_code,405)

    def test_senha_provisoria_mantem_bloqueio_e_formulario_django(self):
        from cooperados.models import Cooperado
        co=Cooperado.objects.create(user=self.adm,nome='FICTÍCIO',trocar_senha=True)
        c=self.client
        self.assertTrue(c.get(reverse('api_contexto')).json()['trocar_senha'])
        self.assertEqual(c.get(reverse('api_recibos')+self.q).json()['erro']['codigo'],'senha_provisoria')
        self.assertEqual(c.post(reverse('api_senha'),json.dumps({'old_password':'x','new_password1':'123','new_password2':'123'}),content_type='application/json').status_code,422)
        self.assertEqual(c.post(reverse('api_senha'),json.dumps({'old_password':'x','new_password1':'Ficticia-Longa-789!','new_password2':'Ficticia-Longa-789!'}),content_type='application/json').status_code,200)
        co.refresh_from_db();self.assertFalse(co.trocar_senha)
        self.assertEqual(c.get(reverse('api_recibos')+self.q).status_code,200)

    def test_contexto_de_duas_contas_sem_cache_ou_segredos(self):
        a=self.client.get(reverse('api_contexto'))
        self.client.force_login(self.operador)
        b=self.client.get(reverse('api_contexto'))
        self.assertNotEqual(a.json()['permissoes'],b.json()['permissoes'])
        for r in [a,b]:
            self.assertIn('no-store',r['Cache-Control'])
            self.assertEqual(r['Vary'],'Cookie')
            for segredo in ['segredo','xml_autorizado','password','certificado']:
                self.assertNotIn(segredo,r.json())

    def test_cooperado_e_cliente_preservam_portais_sem_acesso_a_recibos(self):
        from pedidos.models import Cliente
        from cooperados.models import Cooperado
        for model, name, link in [(Cliente,'cliente_ficticio','/app/pedidos/escola/'),(Cooperado,'cooperado_ficticio','/app/fornecimentos/portal/')]:
            u=User.objects.create_user(name,password='x')
            model.objects.create(user=u,nome='FICTÍCIO')
            self.client.force_login(u)
            c=self.client.get(reverse('api_contexto')).json()
            self.assertIn(link,[i['href'] for g in c['menu'] for i in g['itens']])
            if model is Cooperado:
                self.assertIn('/app/atendimento/minhas-solicitacoes/',[i['href'] for g in c['menu'] for i in g['itens']])
            self.assertEqual(self.client.get(reverse('api_recibos')+self.q).status_code,403)
