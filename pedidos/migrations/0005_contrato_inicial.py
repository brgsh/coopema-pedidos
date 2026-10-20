from datetime import date

from django.db import migrations


def criar_contrato_inicial(apps, schema_editor):
    """Cotas que já existiam vão para um contrato de 2026 (as datas podem ser ajustadas na tela)."""
    ClienteProduto = apps.get_model('pedidos', 'ClienteProduto')
    Contrato = apps.get_model('pedidos', 'Contrato')
    if not ClienteProduto.objects.filter(contrato__isnull=True).exists():
        return
    contrato = Contrato.objects.create(
        nome='Contrato 2026', inicio=date(2026, 1, 1), fim=date(2026, 12, 31),
        observacoes='Criado automaticamente com as cotas que já existiam. Confira as datas.',
    )
    ClienteProduto.objects.filter(contrato__isnull=True).update(contrato=contrato)


class Migration(migrations.Migration):
    dependencies = [('pedidos', '0004_contratos')]
    operations = [migrations.RunPython(criar_contrato_inicial, migrations.RunPython.noop)]
