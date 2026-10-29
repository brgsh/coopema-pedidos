from django.db import migrations

ANTES = "\n\n[[deliberacoes]]\n\nOs ocupantes"
DEPOIS = "\n\n[[resultado_exercicio]]\n\n[[deliberacoes]]\n\nOs ocupantes"


def inserir(apps, schema_editor):
    """Acrescenta o resultado do exercício (art. 50) ao modelo de ata da AGO, mesmo editado, sem tirar mais nada."""
    Modelo = apps.get_model('assembleias', 'Modelo')
    for m in Modelo.objects.filter(finalidade='ata', tipo='ago'):
        if '[[resultado_exercicio]]' not in m.corpo and ANTES in m.corpo:
            m.corpo = m.corpo.replace(ANTES, DEPOIS, 1)
            m.save()


class Migration(migrations.Migration):

    dependencies = [('assembleias', '0005_preparatoria_do_setor')]

    operations = [migrations.RunPython(inserir, migrations.RunPython.noop)]
