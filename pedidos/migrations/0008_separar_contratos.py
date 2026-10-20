from django.db import migrations


def separar_por_colegio(apps, schema_editor):
    """
    Antes, um contrato servia a vários colégios. Agora cada colégio tem o seu:
    cada contrato antigo vira uma chamada pública, e cada colégio que tinha cotas
    nele ganha um contrato próprio (mesmas datas), para onde vão as suas cotas.
    """
    Contrato = apps.get_model('pedidos', 'Contrato')
    Chamada = apps.get_model('pedidos', 'Chamada')
    ClienteProduto = apps.get_model('pedidos', 'ClienteProduto')

    for antigo in Contrato.objects.filter(cliente__isnull=True):
        clientes = sorted(set(ClienteProduto.objects.filter(contrato=antigo).values_list('cliente_id', flat=True)))
        if not clientes:
            antigo.delete()
            continue
        chamada = Chamada.objects.create(
            nome=antigo.nome or 'Chamada importada', inicio=antigo.inicio, fim=antigo.fim,
            observacoes=antigo.observacoes,
        )
        for n, cliente_id in enumerate(clientes):
            if n == 0:
                contrato = antigo
            else:
                contrato = Contrato.objects.create(inicio=antigo.inicio, fim=antigo.fim)
            contrato.cliente_id = cliente_id
            contrato.chamada = chamada
            contrato.save()
            ClienteProduto.objects.filter(contrato=antigo, cliente_id=cliente_id).update(contrato=contrato)


class Migration(migrations.Migration):
    dependencies = [('pedidos', '0007_contrato_por_colegio')]
    operations = [migrations.RunPython(separar_por_colegio, migrations.RunPython.noop)]
