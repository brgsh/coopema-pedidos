from django.db import migrations

PROGRAMAS = [
    # (sigla antiga, sigla nova, nome)
    ('PNAE', 'PNAE Estadual', 'PNAE — colégios estaduais'),
    (None, 'PNAE Municipal', 'PNAE — SMED Gravataí'),
    (None, 'GHC', 'GHC — Grupo Hospitalar Conceição'),
    ('PAA', 'CONAB PAA', 'PAA — CONAB'),
]


def criar(apps, schema_editor):
    """Os quatro programas da COOPEMA, cada um com os seus limites e produtos comprometidos."""
    Programa = apps.get_model('fornecimentos', 'Programa')
    for antiga, sigla, nome in PROGRAMAS:
        programa = Programa.objects.filter(sigla=antiga).first() if antiga else None
        if programa is not None and not Programa.objects.filter(sigla=sigla).exists():
            programa.sigla, programa.nome = sigla, nome
            programa.save()
        else:
            Programa.objects.get_or_create(sigla=sigla, defaults={'nome': nome})

    for nome in ('Fornecimento', 'HistoricalFornecimento'):
        apps.get_model('fornecimentos', nome).objects.filter(origem='colegios').update(origem='pedidos')


class Migration(migrations.Migration):
    dependencies = [('fornecimentos', '0003_compromissos_e_empenhos')]
    operations = [migrations.RunPython(criar, migrations.RunPython.noop)]
