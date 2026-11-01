"""Estrutura mínima vinda do cadastro real (aba CADASTROS de 26/10/2026) e dos dois modelos de recibo.

- Modalidades municipais com a coluna que o PRÓPRIO recibo usa: EMEF, EJA, EMEI, QUILOMBOLA (é a coluna que a aba
  RECIBOS marca para as escolas quilombolas) e "FILANTRÓPICAS I E II". Nenhum rótulo de planilha além do próprio nome:
  ABEMGRA, "FILANTÓPICAS II", EMEIS etc. ficam para a COOPEMA confirmar (docs/RECIBOS.md).
- Modelo municipal v1 em RASCUNHO (só prévia) até a validação visual pela COOPEMA; estadual AGUARDANDO o modelo oficial.
- Sem escolas, preços, numeração ou documentos: vêm das planilhas, conferidos.
"""

from django.db import migrations

MODALIDADES = [('emei', 'EMEI', 'EMEI', 1), ('emef', 'EMEF', 'EMEF', 2), ('filantropica-i', 'Filantrópica I', 'FILANTROPICAS', 3),
               ('filantropica-ii', 'Filantrópica II', 'FILANTROPICAS', 4), ('quilombolas', 'Quilombolas', 'QUILOMBOLA', 5),
               ('eja', 'EJA', 'EJA', 6)]
CABECALHO = 'COOPEMA - Cooperativa dos Pequenos Produtores de Morungava - 18.028.147/0001-55'


def criar(apps, schema_editor):
    Rede = apps.get_model('recibos', 'Rede')
    Modalidade = apps.get_model('recibos', 'Modalidade')
    ModeloRecibo = apps.get_model('recibos', 'ModeloRecibo')
    municipal, _ = Rede.objects.get_or_create(codigo='MUNICIPAL_GRAVATAI',
                                              defaults={'nome': 'SMED Gravataí — escolas municipais'})
    estadual, _ = Rede.objects.get_or_create(codigo='ESTADUAL_RS', defaults={'nome': 'Escolas estaduais (RS)'})
    for codigo, nome, coluna, ordem in MODALIDADES:
        Modalidade.objects.get_or_create(rede=municipal, codigo=codigo,
                                         defaults={'nome': nome, 'coluna_recibo': coluna, 'ordem': ordem})
    ModeloRecibo.objects.get_or_create(
        codigo='MUNICIPAL_GRAVATAI', versao=1,
        defaults={'nome': 'Recibo SMED Gravataí (três vias numa folha A4)', 'rede': municipal, 'status': 'rascunho',
                  'renderizador': 'municipal_gravatai_v1',
                  'configuracao': {'cabecalho': CABECALHO, 'vias': ['VIA ESCOLA', 'VIA SMED', 'VIA EMPRESA'],
                                   'linhas_por_via': 7, 'titulo_unidade': '(KG)', 'papel': 'A4 retrato'},
                  'observacoes': 'Reprodução do PDF da semana 05/10/2026. Publicar só depois da validação visual.'})
    ModeloRecibo.objects.get_or_create(
        codigo='ESTADUAL_RS', versao=1,
        defaults={'nome': 'Recibo das escolas estaduais', 'rede': estadual, 'status': 'aguardando_modelo',
                  'renderizador': '', 'configuracao': {},
                  'observacoes': 'Aguardando o PDF/XLSX oficial do recibo estadual. Não usa o modelo municipal.'})


class Migration(migrations.Migration):
    dependencies = [('recibos', '0001_inicial')]
    operations = [migrations.RunPython(criar, migrations.RunPython.noop)]
