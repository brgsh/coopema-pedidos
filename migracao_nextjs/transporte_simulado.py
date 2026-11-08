"""Explicit staging-only transport. All validation/persistence stays native."""
def instalar(runtime):
    import json
    from django.conf import settings
    from fiscal import consultas
    from fiscal.models import Nota
    from recibos.test_controle_integrado import conexao_simulada
    assert str(settings.DATABASES['default']['NAME']).startswith(str(runtime/'temp'))
    assert not settings.COOPEMA_CONSULTAS_OFICIAIS
    nativo=consultas.consultar
    def consultar_ficticio(nota_id,**kwargs):
        nota=Nota.objects.get(pk=nota_id)
        conexao=conexao_simulada(nota)
        r=nativo(nota_id,conexao=conexao,**kwargs)
        with (runtime/'consultas-simuladas.jsonl').open('a') as f:
            f.write(json.dumps({'nota_ficticia_id':nota_id,'transporte':'Session.post simulado','chamadas_reais':0})+'\n')
        return r
    consultas.consultar=consultar_ficticio
    settings.COOPEMA_TRANSPORTE_SIMULADO=True
