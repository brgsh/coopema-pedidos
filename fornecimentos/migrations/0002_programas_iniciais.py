from django.db import migrations


def criar(apps, schema_editor):
    """PNAE e PAA já cadastrados. Os limites (valores) ficam para a COOPEMA preencher."""
    Programa = apps.get_model('fornecimentos', 'Programa')
    for sigla, nome in [('PNAE', 'Programa Nacional de Alimentação Escolar'),
                        ('PAA', 'Programa de Aquisição de Alimentos')]:
        Programa.objects.get_or_create(sigla=sigla, defaults={'nome': nome})


class Migration(migrations.Migration):
    dependencies = [('fornecimentos', '0001_initial')]
    operations = [migrations.RunPython(criar, migrations.RunPython.noop)]
