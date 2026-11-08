from django.contrib.auth.models import User
from django.test import TestCase,Client
from django.urls import reverse
from .offline import identidade

class IsolamentoOfflineTests(TestCase):
    def setUp(self):
        self.a=User.objects.create_user('ficticio-A',password='fixture')
        self.b=User.objects.create_user('ficticio-B',password='fixture')
    def test_anonimo_nao_obtem_chave(self):
        r=self.client.get('/_offline/contexto/')
        self.assertEqual(r.status_code,401);self.assertNotIn('segredo',r.json())
        self.assertIn('no-store',r['Cache-Control'])
    def test_contextos_distintos_estaveis_sem_cache(self):
        self.client.force_login(self.a);a=self.client.get('/_offline/contexto/')
        self.assertEqual(a.json()['owner'],identidade(self.a)['owner'])
        self.assertIn('no-store',a['Cache-Control'])
        self.client.force_login(self.b);b=self.client.get('/_offline/contexto/')
        self.assertNotEqual(a.json()['segredo'],b.json()['segredo'])
        self.assertNotEqual(a.json()['owner'],b.json()['owner'])
    def test_prova_A_na_sessao_B_recusada_em_todos_caminhos(self):
        self.client.force_login(self.b);d=identidade(self.a)
        for url in ['/portal/caderno/campo/enviar/','/trator/servicos/1/executar/enviar/','/trator/vistoria/1/enviar/']:
            r=self.client.post(url,{'chave':'ficticia'},HTTP_X_COOPEMA_OFFLINE_OWNER=d['owner'],HTTP_X_COOPEMA_OFFLINE_PROVA=d['prova'])
            self.assertEqual(r.status_code,403);self.assertEqual(r.json()['erro'],'offline_identidade')
    def test_ausencia_ou_adulteracao_de_prova_recusada(self):
        self.client.force_login(self.a)
        self.assertEqual(self.client.post('/portal/caderno/campo/enviar/',{}).status_code,403)
        d=identidade(self.a)
        self.assertEqual(self.client.post('/portal/caderno/campo/enviar/',{},HTTP_X_COOPEMA_OFFLINE_OWNER=d['owner'],HTTP_X_COOPEMA_OFFLINE_PROVA=d['prova']+'alterada').status_code,403)
    def test_logout_remove_identidade_do_cookie(self):
        self.client.force_login(self.a);self.client.get('/_offline/contexto/')
        r=self.client.post(reverse('logout'))
        self.assertEqual(r.cookies['coopema_offline_owner']['max-age'],0)
    def test_prova_nao_substitui_CSRF(self):
        c=Client(enforce_csrf_checks=True);c.force_login(self.a);d=identidade(self.a)
        r=c.post('/portal/caderno/campo/enviar/',{},HTTP_X_COOPEMA_OFFLINE_OWNER=d['owner'],HTTP_X_COOPEMA_OFFLINE_PROVA=d['prova'])
        self.assertEqual(r.status_code,403)
