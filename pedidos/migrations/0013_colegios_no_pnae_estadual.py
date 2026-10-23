from django.db import migrations


def associar(apps, schema_editor):
    """Os clientes que já existem são os colégios estaduais."""
    Cliente = apps.get_model('pedidos', 'Cliente')
    Programa = apps.get_model('fornecimentos', 'Programa')
    estadual = Programa.objects.filter(sigla='PNAE Estadual').first()
    if estadual is not None:
        Cliente.objects.filter(programa__isnull=True).update(programa=estadual)


class Migration(migrations.Migration):
    dependencies = [
        ('pedidos', '0012_programa_do_cliente'),
        ('fornecimentos', '0004_programas_da_coopema'),
    ]
    operations = [migrations.RunPython(associar, migrations.RunPython.noop)]
