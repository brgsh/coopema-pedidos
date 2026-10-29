from django.db import migrations, models


def categorias_do_capital(apps, schema_editor):
    """Capital social: entra e sai do caixa, mas não é receita nem despesa do exercício."""
    Categoria = apps.get_model('financeiro', 'Categoria')
    for tipo, nome, chave in (('receita', 'Capital social integralizado pelos associados', 'capital_social'),
                              ('despesa', 'Restituição de capital a associados desligados', 'restituicao_capital')):
        Categoria.objects.update_or_create(chave=chave, defaults={
            'tipo': tipo, 'nome': nome, 'grupo': 'Patrimônio', 'patrimonial': True})


class Migration(migrations.Migration):

    dependencies = [('financeiro', '0001_inicial')]

    operations = [
        migrations.AddField(model_name='categoria', name='patrimonial', field=models.BooleanField(
            default=False, help_text='Entra no caixa mas não é receita nem despesa do exercício (ex.: capital social).')),
        migrations.AddField(model_name='historicalcategoria', name='patrimonial', field=models.BooleanField(
            default=False, help_text='Entra no caixa mas não é receita nem despesa do exercício (ex.: capital social).')),
        migrations.RunPython(categorias_do_capital, migrations.RunPython.noop),
    ]
