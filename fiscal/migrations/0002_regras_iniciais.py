from django.db import migrations

# Ponto de partida para a contadora conferir. Nenhuma vale em produção antes de marcada como conferida.
REGRAS = [
    dict(nome='Venda da produção dos associados a órgão público (PNAE, PAA)', tipo=1,
         natureza='Venda de producao de associados', cfop='5102', cfop_interestadual='6102', consumidor_final=True,
         cst_icms='40', cst_pis='06', cst_cofins='06', pagamento='99', descricao_pagamento='Ordem bancaria do orgao comprador',
         informacoes='Produtos da agricultura familiar entregues por associados da cooperativa.'),
    dict(nome='Entrada da produção do associado', tipo=0, natureza='Entrada de producao de associado', cfop='1102',
         consumidor_final=False, cst_icms='40', cst_pis='73', cst_cofins='73', pagamento='90',
         informacoes='Producao entregue pelo associado para comercializacao pela cooperativa (ato cooperativo).'),
]


def criar(apps, schema_editor):
    RegraFiscal = apps.get_model('fiscal', 'RegraFiscal')
    for dados in REGRAS:
        RegraFiscal.objects.get_or_create(nome=dados['nome'], defaults=dados)


class Migration(migrations.Migration):

    dependencies = [('fiscal', '0001_inicial')]

    operations = [migrations.RunPython(criar, migrations.RunPython.noop)]
