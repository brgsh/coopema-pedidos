from django.db import migrations


def criar(apps, schema_editor):
    Categoria = apps.get_model('financeiro', 'Categoria')
    Categoria.objects.update_or_create(chave='devolucoes_vendas', defaults={
        'codigo': '2.1.10', 'tipo': 'despesa', 'grupo': 'Comercialização', 'operacao': 'comercializacao',
        'nome': 'Devoluções de vendas (notas de devolução dos compradores)', 'patrimonial': False, 'autorizacao': ''})


class Migration(migrations.Migration):

    dependencies = [('financeiro', '0005_plano_de_contas_completo')]

    operations = [migrations.RunPython(criar, migrations.RunPython.noop)]
