from django.db import migrations

CATEGORIA = dict(codigo='3.2.07', tipo='despesa', grupo='Patrimônio — saídas',
                 nome='Tributos retidos na fonte pelo comprador (a compensar)', operacao='', patrimonial=True,
                 autorizacao='')


def criar(apps, schema_editor):
    """Saída patrimonial para a retenção do GHC: o caixa fecha com o depósito e o resultado não muda."""
    Categoria = apps.get_model('financeiro', 'Categoria')
    if Categoria.objects.filter(chave='tributos_retidos').exists():
        return
    existente = Categoria.objects.filter(tipo='despesa', nome=CATEGORIA['nome']).first()
    dados = dict(CATEGORIA)
    if Categoria.objects.filter(codigo=dados['codigo']).exists():
        dados['codigo'] = ''
    if existente:
        for campo, valor in dados.items():
            setattr(existente, campo, valor)
        existente.chave = 'tributos_retidos'
        existente.save()
    else:
        Categoria.objects.create(chave='tributos_retidos', ativa=True, **dados)


class Migration(migrations.Migration):
    dependencies = [('ghc', '0001_initial'), ('financeiro', '0010_retirada_importacoes_e_classificacao')]
    operations = [migrations.RunPython(criar, migrations.RunPython.noop)]
