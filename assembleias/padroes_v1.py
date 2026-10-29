"""
PRIMEIRA VERSÃO dos textos-modelo (congelada). Só a migração 0003 usa, para saber se o modelo gravado no banco
ainda é o original (e pode ser trocado pelo corrigido) ou se alguém o editou (e deve ser deixado como está).

Textos-modelo de edital e de ata. Os [[campos]] são trocados pelos dados do encontro (veja servicos.CAMPOS).
Seguem a Lei 5.764/71; o estatuto da cooperativa pode exigir mais, então são só ponto de partida: ficam editáveis.
"""

EDITAL_ASSEMBLEIA = """EDITAL DE CONVOCAÇÃO — [[tipo]]

[[cooperativa]], CNPJ [[cnpj]], com sede em [[sede]], [[municipio]], por meio de [[convocada_por]], convoca os associados em condições de votar para a [[tipo]], que se realizará no dia [[data]] ([[dia_semana]]), em [[local]], conforme a sequência abaixo:

[[convocacoes]]

O número de associados existentes na data de expedição deste edital é de [[aptos]], para efeito de cálculo do quórum de instalação.

ORDEM DO DIA:
[[pauta]]

[[municipio]], [[edital_data]].

[[convocada_por]]"""

EDITAL_REUNIAO = """CONVOCAÇÃO — [[tipo]]

[[cooperativa]] convoca para a [[tipo]], no dia [[data]] ([[dia_semana]]), às [[hora]], em [[local]].

PAUTA:
[[pauta]]

[[municipio]], [[edital_data]].

[[convocada_por]]"""

ATA_AGO = """ATA DA [[tipo]] DA [[cooperativa]]

CNPJ [[cnpj]]

Aos [[data]], às [[hora]], na [[local]], reuniram-se os associados da [[cooperativa]], em [[convocacao]] convocação, conforme edital publicado em [[edital_data]] [[jornal]], afixado nas dependências da cooperativa e comunicado aos associados por circular, nos termos do art. 38 da Lei nº 5.764/71. Verificou-se, pela lista de presença que fica arquivada e faz parte desta ata, a presença de [[presentes]] associados, de um total de [[aptos]] em condições de votar, atingindo o quórum de instalação de [[quorum]] associados exigido para a [[convocacao]] convocação (art. 40 da Lei nº 5.764/71). Foi declarada instalada a assembleia.

Assumiu a presidência dos trabalhos [[presidente_mesa]], que convidou [[secretario_mesa]] para secretariar e lavrar a ata. O presidente da mesa leu o edital de convocação e a ordem do dia, que consta dos seguintes itens:
[[pauta]]

Passou-se à ordem do dia. Os membros dos órgãos de administração e de fiscalização não votaram nas matérias de prestação de contas e de fixação de honorários, gratificações e cédula de presença, conforme o art. 44, § 1º, da Lei nº 5.764/71.

[[deliberacoes]]

Nada mais havendo a tratar, o presidente da mesa agradeceu a presença de todos e encerrou a assembleia às [[hora_fim]], da qual eu, [[secretario_mesa]], lavrei a presente ata, que, lida e achada conforme, vai assinada por mim e pelo presidente da mesa.

[[municipio]], [[data]].

_______________________________
[[presidente_mesa]]
Presidente da mesa

_______________________________
[[secretario_mesa]]
Secretário(a)"""

PAUTA_AGO = """Prestação de contas do exercício de [[exercicio]], compreendendo: relatório da gestão, balanço, demonstrativo das sobras ou perdas e parecer do Conselho Fiscal
Destinação das sobras apuradas ou rateio das perdas, deduzidas as parcelas destinadas aos fundos obrigatórios (Fundo de Reserva e FATES)
Eleição dos membros dos órgãos de administração, do Conselho Fiscal e de outros órgãos, quando for o caso
Fixação de honorários, gratificações e cédula de presença, quando prevista no estatuto
Assuntos gerais de interesse social"""

ATA_AGE = """ATA DA [[tipo]] DA [[cooperativa]]

CNPJ [[cnpj]]

Aos [[data]], às [[hora]], na [[local]], reuniram-se os associados da [[cooperativa]], em [[convocacao]] convocação, conforme edital publicado em [[edital_data]] [[jornal]], afixado nas dependências da cooperativa e comunicado aos associados por circular, nos termos do art. 38 da Lei nº 5.764/71. Verificou-se, pela lista de presença que fica arquivada e faz parte desta ata, a presença de [[presentes]] associados, de um total de [[aptos]] em condições de votar, atingindo o quórum de instalação de [[quorum]] associados exigido para a [[convocacao]] convocação (art. 40 da Lei nº 5.764/71). Foi declarada instalada a assembleia.

Assumiu a presidência dos trabalhos [[presidente_mesa]], que convidou [[secretario_mesa]] para secretariar e lavrar a ata. O presidente da mesa leu o edital de convocação e a ordem do dia, que consta dos seguintes itens:
[[pauta]]

Passou-se à ordem do dia.

[[deliberacoes]]

Nada mais havendo a tratar, o presidente da mesa encerrou a assembleia às [[hora_fim]], da qual eu, [[secretario_mesa]], lavrei a presente ata, que, lida e achada conforme, vai assinada por mim e pelo presidente da mesa.

[[municipio]], [[data]].

_______________________________
[[presidente_mesa]]
Presidente da mesa

_______________________________
[[secretario_mesa]]
Secretário(a)"""

PAUTA_AGE = """(Escreva aqui cada assunto de forma explícita. Matérias como reforma do estatuto, fusão, incorporação, mudança do objeto e dissolução são de competência exclusiva da assembleia extraordinária.)"""

ATA_REUNIAO = """ATA DA [[tipo]] DA [[cooperativa]]

Aos [[data]], às [[hora]], em [[local]], reuniram-se [[presentes]] pessoas, conforme lista de presença anexa e que faz parte desta ata, para a [[tipo]]. Presidiu os trabalhos [[presidente_mesa]] e secretariou [[secretario_mesa]].

Foi tratada a seguinte pauta:
[[pauta]]

[[deliberacoes]]

Nada mais havendo a tratar, a reunião foi encerrada às [[hora_fim]], da qual eu, [[secretario_mesa]], lavrei a presente ata, que, lida e achada conforme, vai assinada por mim e pelo presidente dos trabalhos.

[[municipio]], [[data]].

_______________________________
[[presidente_mesa]]
Presidente

_______________________________
[[secretario_mesa]]
Secretário(a)"""

PAUTA_ADMINISTRACAO = """Resultado das vendas e dos pedidos em andamento
Situação financeira e contas a pagar e a receber
Cooperados: admissões, desligamentos e pendências de cadastro
Assuntos gerais"""

PAUTA_FISCAL = """Exame dos livros e documentos e da situação financeira
Parecer sobre o balanço e as contas do exercício
Assuntos gerais"""

ATA_PLANEJAMENTO = """ATA DA REUNIÃO DE PLANEJAMENTO DE PLANTIO DA [[cooperativa]]

Aos [[data]], às [[hora]], em [[local]], reuniram-se os cooperados presentes ([[presentes]] pessoas, conforme lista de presença anexa e que faz parte desta ata), para planejar o plantio e a entrega de produtos aos programas e compradores atendidos pela cooperativa. Presidiu os trabalhos [[presidente_mesa]] e secretariou [[secretario_mesa]].

Pauta:
[[pauta]]

Cada produtor assumiu, na reunião, os compromissos de plantio e de entrega abaixo:
[[compromissos]]

[[deliberacoes]]

Nada mais havendo a tratar, a reunião foi encerrada às [[hora_fim]], da qual eu, [[secretario_mesa]], lavrei a presente ata, que, lida e achada conforme, vai assinada por mim e pelo presidente dos trabalhos.

[[municipio]], [[data]].

_______________________________
[[presidente_mesa]]
Presidente

_______________________________
[[secretario_mesa]]
Secretário(a)"""

PAUTA_PLANEJAMENTO = """Demanda dos compradores e programas para o período (colégios, empenhos, PNAE, PAA)
Compromisso de plantio e de entrega de cada produtor
Datas de plantio e uso do trator
Assuntos gerais"""

PAUTA_INFORMATIVA = """Informes da diretoria
Assuntos de interesse dos cooperados
Assuntos gerais"""

# (finalidade, tipo, nome, corpo, pauta padrão)
MODELOS = [
    ('edital', 'ago', 'Edital — Assembleia Geral Ordinária', EDITAL_ASSEMBLEIA, ''),
    ('edital', 'age', 'Edital — Assembleia Geral Extraordinária', EDITAL_ASSEMBLEIA, ''),
    ('edital', 'administracao', 'Convocação — Conselho de Administração', EDITAL_REUNIAO, ''),
    ('edital', 'fiscal', 'Convocação — Conselho Fiscal', EDITAL_REUNIAO, ''),
    ('edital', 'planejamento', 'Convocação — Planejamento de plantio', EDITAL_REUNIAO, ''),
    ('edital', 'informativa', 'Convocação — Reunião geral', EDITAL_REUNIAO, ''),
    ('ata', 'ago', 'Ata — Assembleia Geral Ordinária', ATA_AGO, PAUTA_AGO),
    ('ata', 'age', 'Ata — Assembleia Geral Extraordinária', ATA_AGE, PAUTA_AGE),
    ('ata', 'administracao', 'Ata — Conselho de Administração', ATA_REUNIAO, PAUTA_ADMINISTRACAO),
    ('ata', 'fiscal', 'Ata — Conselho Fiscal', ATA_REUNIAO, PAUTA_FISCAL),
    ('ata', 'planejamento', 'Ata — Planejamento de plantio', ATA_PLANEJAMENTO, PAUTA_PLANEJAMENTO),
    ('ata', 'informativa', 'Ata — Reunião geral', ATA_REUNIAO, PAUTA_INFORMATIVA),
]
