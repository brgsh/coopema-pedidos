"""Clientes fictícios de negócio obtêm a prova pelo endpoint, como o navegador."""
def login_offline(client,user):
    client.force_login(user)
    r=client.get('/_offline/contexto/')
    assert r.status_code==200
    d=r.json()
    client.defaults.update(HTTP_X_COOPEMA_OFFLINE_OWNER=d['owner'],HTTP_X_COOPEMA_OFFLINE_PROVA=d['prova'])
