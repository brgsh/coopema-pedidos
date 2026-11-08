"""API boundary under real file SQLite and distinct connections/clients."""
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from django.db import connection,connections
from django.test import Client
from django.urls import reverse
from . import test_concorrencia_emissao as apoio
from .models import Entrega
from .tests import SEMANA

class APIEmissaoConcorrenciaTests(apoio.EmissaoConcorrenciaTests):
    def corrida(self):
        barreira=Barrier(2)
        ids=list(Entrega.objects.filter(rede=self.rede,data=SEMANA).values_list('pk',flat=True))
        url=reverse('api_recibos_emitir')+'?rede='+self.rede.codigo+'&data='+SEMANA.isoformat()
        clients=[Client(),Client()]
        for client in clients:client.force_login(self.adm)
        def emitir(client):
            try:
                connection.ensure_connection();raw=connection.connection
                barreira.wait(timeout=20)
                response=client.post(url,json.dumps({'entregas':ids}),content_type='application/json')
                self.assertEqual(response.status_code,200,response.content[:800])
                return len(response.json()['emitidos']),id(raw)
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            fs=[pool.submit(emitir,c) for c in clients];resultados=[f.result(timeout=45) for f in fs]
        self.assertEqual(len({conn for _,conn in resultados}),2)
        return sorted(n for n,_ in resultados)
