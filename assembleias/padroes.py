"""
Textos-modelo de edital e de ata, conforme o Estatuto Social da COOPEMA (registrado na Junta Comercial em 20/11/2024)
e a Lei 5.764/71. Os [[campos]] são trocados pelos dados do encontro (veja servicos.CAMPOS). São ponto de partida:
ficam editáveis, e o que o estatuto mandar para o Regimento Interno (que ainda não existe) deve ser conferido lá.

Referências do estatuto: edital e convocação, art. 18 a 20 e 26; mesa e ata, art. 22 a 25 e 27; assembleia ordinária,
art. 29; extraordinária, art. 31; Conselho de Administração, art. 35 a 37; Conselho Fiscal, art. 43 e 44.
"""

EDITAL_ASSEMBLEIA = """CONVOCAÇÃO DE [[tipo_maiusculo]]

[[cooperativa]]
CNPJ [[cnpj]] — [[sede]], [[municipio]]

A [[cooperativa]], por [[convocada_por]][[ca_texto]], convoca os associados para a [[tipo]], que se realizará no dia [[data]] ([[dia_semana]]), em [[local]], nas chamadas abaixo, com intervalo mínimo de uma hora entre uma e outra:

[[convocacoes]]

O número de associados existentes na data da expedição deste edital é de [[aptos]], para efeito do quórum de instalação.

ORDEM DO DIA:
[[pauta]]

[[preparatorias]]

[[municipio]], [[edital_data]].

[[convocada_por]]"""

EDITAL_REUNIAO = """CONVOCAÇÃO — [[tipo]]

[[cooperativa]]
CNPJ [[cnpj]] — [[sede]], [[municipio]]

Convoca-se a [[tipo]], reunião [[natureza]], no dia [[data]] ([[dia_semana]]), às [[hora]], em [[local]].

PAUTA:
[[pauta]]

[[municipio]], [[edital_data]].

[[convocada_por]]"""

EDITAL_CONSELHO = EDITAL_REUNIAO + """

Os balancetes, demonstrativos, planos, projetos e demais documentos a apreciar devem ser entregues aos membros com antecedência mínima de 3 (três) dias da reunião (art. 37 do Estatuto)."""

ATA_AGO = """ATA DA [[tipo_maiusculo]] DA [[cooperativa]]

CNPJ [[cnpj]]

Aos [[data]], às [[hora]], em [[local]], reuniram-se os associados da [[cooperativa]], em [[convocacao]] chamada, conforme edital de convocação datado de [[edital_data]], afixado nas dependências da cooperativa e [[jornal]] nos termos do art. 19 do Estatuto Social. Verificou-se, pela lista de presença, que fica arquivada e faz parte desta ata, a presença de [[presentes]] associados, de um total de [[aptos]] associados existentes na data do edital, atingindo o quórum de instalação de [[quorum]] associados exigido para a [[convocacao]] chamada (art. 20 do Estatuto). Foi declarada instalada a assembleia.

Os trabalhos foram dirigidos pelo Presidente, [[presidente_mesa]], auxiliado pelo Secretário, [[secretario_mesa]], a quem coube lavrar a ata (art. 22 do Estatuto). Foi lido o edital de convocação, e a ordem do dia consta dos itens abaixo, sobre os quais, e sobre os que com eles tiverem imediata relação, versaram as deliberações (art. 26 do Estatuto):
[[pauta]]

Para a apreciação da prestação de contas, o Presidente solicitou ao plenário que indicasse um associado para coordenar os debates e a votação (art. 25 do Estatuto), tendo sido indicado [[coordenador_contas]]. O Presidente e os demais integrantes dos Conselhos de Administração e Fiscal deixaram a mesa, permanecendo no recinto à disposição da assembleia para os esclarecimentos solicitados. O coordenador escolheu [[secretario_contas]] para auxiliá-lo na redação das decisões a serem incluídas nesta ata.

[[resultado_exercicio]]

[[deliberacoes]]

Os ocupantes de cargos sociais, como os demais associados, não votaram nas decisões sobre assuntos que lhes dissessem respeito direta ou indiretamente, entre os quais a prestação de contas, tomando parte apenas nos debates (art. 24 do Estatuto). Os membros dos Conselhos de Administração e Fiscal não participaram da votação da prestação de contas (art. 29, § 1º). A votação foi a descoberto, salvo nos itens em que a assembleia optou pelo voto secreto (art. 23, parágrafo único).

Nada mais havendo a tratar, o Presidente encerrou os trabalhos às [[hora_fim]]. A presente ata foi lavrada, lida, aprovada e assinada ao final dos trabalhos pelos integrantes dos Conselhos de Administração e Fiscal presentes, por comissão de associados designada pela assembleia e pelos demais associados que quiseram fazer uso desse direito (art. 27 do Estatuto).

[[municipio]], [[data]].

_______________________________
[[presidente_mesa]] — Presidente

_______________________________
[[secretario_mesa]] — Secretário(a)

Integrantes dos Conselhos de Administração e Fiscal presentes:
[[assinam_conselhos]]

Comissão de associados designada pela assembleia:
[[assinam_comissao]]

Demais associados que desejem assinar:
_______________________________
_______________________________"""

PAUTA_AGO = """Admissão, demissão e eliminação de associados
Prestação de contas dos órgãos da administração relativa ao exercício de [[exercicio]], acompanhada do parecer do Conselho Fiscal: relatório da gestão, balanço geral, demonstrativo das sobras ou perdas apuradas e plano de atividades para o exercício seguinte
Destinação das sobras apuradas ou rateio das perdas, deduzidas, no primeiro caso, as parcelas para as reservas obrigatórias (Fundo de Reserva e FATES)
Eleição e posse dos membros do Conselho de Administração e do Conselho Fiscal
Outros assuntos de interesse social, excluídos os de competência exclusiva da assembleia geral extraordinária"""

ATA_AGE = """ATA DA [[tipo_maiusculo]] DA [[cooperativa]]

CNPJ [[cnpj]]

Aos [[data]], às [[hora]], em [[local]], reuniram-se os associados da [[cooperativa]], em [[convocacao]] chamada, conforme edital de convocação datado de [[edital_data]], afixado nas dependências da cooperativa e [[jornal]] nos termos do art. 19 do Estatuto Social. Verificou-se, pela lista de presença, que fica arquivada e faz parte desta ata, a presença de [[presentes]] associados, de um total de [[aptos]] associados existentes na data do edital, atingindo o quórum de instalação de [[quorum]] associados exigido para a [[convocacao]] chamada (art. 20 do Estatuto). Foi declarada instalada a assembleia.

Os trabalhos foram dirigidos pelo Presidente, [[presidente_mesa]], auxiliado pelo Secretário, [[secretario_mesa]], a quem coube lavrar a ata (art. 22 do Estatuto). Foi lido o edital de convocação, e a ordem do dia consta dos itens abaixo, sobre os quais, e sobre os que com eles tiverem imediata relação, versaram as deliberações (art. 26 do Estatuto):
[[pauta]]

[[exclusivas_texto]]

[[deliberacoes]]

Os ocupantes de cargos sociais, como os demais associados, não votaram nas decisões sobre assuntos que lhes dissessem respeito direta ou indiretamente (art. 24 do Estatuto). A votação foi a descoberto, salvo nos itens em que a assembleia optou pelo voto secreto (art. 23, parágrafo único).

Nada mais havendo a tratar, o Presidente encerrou os trabalhos às [[hora_fim]]. A presente ata foi lavrada, lida, aprovada e assinada ao final dos trabalhos pelos integrantes dos Conselhos de Administração e Fiscal presentes, por comissão de associados designada pela assembleia e pelos demais associados que quiseram fazer uso desse direito (art. 27 do Estatuto).

[[municipio]], [[data]].

_______________________________
[[presidente_mesa]] — Presidente

_______________________________
[[secretario_mesa]] — Secretário(a)

Integrantes dos Conselhos de Administração e Fiscal presentes:
[[assinam_conselhos]]

Comissão de associados designada pela assembleia:
[[assinam_comissao]]

Demais associados que desejem assinar:
_______________________________
_______________________________"""

# A pauta da extraordinária é escrita a cada convocação (só entra o que será deliberado, art. 26). A orientação abaixo
# aparece na tela do encontro, não no edital.
PAUTA_AGE = ""
ORIENTACAO_AGE = (
    "Escreva cada assunto de forma explícita: a assembleia só delibera sobre o que consta do edital e o que tiver "
    "imediata relação com ele (art. 26). São de competência exclusiva da assembleia extraordinária (art. 31): "
    "I - reforma do Estatuto; II - fusão, incorporação ou desmembramento; III - mudança de objetivo da cooperativa; "
    "IV - dissolução voluntária e nomeação de liquidantes; V - contas do liquidante; VI - autorização ao Conselho de "
    "Administração para alienar ou onerar bens imóveis. Nesses itens marque \"matéria do art. 31\": a validade exige "
    "os votos de 2/3 dos associados presentes.")

ATA_ADMINISTRACAO = """ATA DA REUNIÃO [[natureza_maiuscula]] DO CONSELHO DE ADMINISTRAÇÃO DA [[cooperativa]]

Aos [[data]], às [[hora]], em [[local]], reuniu-se o Conselho de Administração da [[cooperativa]], em reunião [[natureza]]. Compareceram os conselheiros: [[lista_presentes]], totalizando [[presentes]] dos [[membros]] membros, o que atinge o quórum da maioria dos membros (art. 35, II, do Estatuto), vedada a representação. Ausentes: [[ausentes]]

Presidiu a reunião [[presidente_mesa]] e secretariou [[secretario_mesa]].

Situação financeira apresentada em [[data_resumo]]:
[[resumo_financeiro]]

A pauta constou dos seguintes itens:
[[pauta]]

[[deliberacoes]]

As decisões foram tomadas por maioria simples dos votos dos presentes, reservado ao Presidente o voto de desempate (art. 35, II, do Estatuto).

Nada mais havendo a tratar, a reunião foi encerrada às [[hora_fim]]. A presente ata foi lavrada em livro próprio, lida, aprovada e assinada ao final dos trabalhos por todos os membros presentes (art. 35, III, do Estatuto).

[[municipio]], [[data]].

Assinaturas dos membros presentes:
[[assinam_todos]]"""

PAUTA_ADMINISTRACAO = """Resultado das vendas, dos pedidos em andamento e das operações e serviços (art. 36, § 1º, a)
Balancete e situação financeira: contas a pagar e a receber, saldo em caixa e nos bancos (art. 41)
Associados: propostas de admissão, pedidos de demissão e pendências de cadastro (art. 4º e 10)
Orçamento anual e plano de atividades (art. 36, § 1º, d, e art. 38, g)
Assuntos gerais"""

ATA_FISCAL = """ATA DA REUNIÃO [[natureza_maiuscula]] DO CONSELHO FISCAL DA [[cooperativa]]

Aos [[data]], às [[hora]], em [[local]], reuniu-se o Conselho Fiscal da [[cooperativa]], em reunião [[natureza]], com a participação de [[presentes]] dos seus membros ([[lista_presentes]]), atendido o mínimo de 3 (três) membros (art. 43 do Estatuto). Ausentes: [[ausentes]]

Dirigiu os trabalhos o relator [[presidente_mesa]].

Situação financeira examinada em [[data_resumo]]:
[[resumo_financeiro]]

A pauta constou dos seguintes itens:
[[pauta]]

[[deliberacoes]]

As deliberações foram tomadas por maioria simples dos votos (art. 43, § 4º, do Estatuto).

Nada mais havendo a tratar, a reunião foi encerrada às [[hora_fim]]. A presente ata foi lavrada em livro próprio, lida, aprovada e assinada ao final dos trabalhos pelos fiscais presentes (art. 43, § 4º, do Estatuto).

[[municipio]], [[data]].

Assinaturas dos fiscais presentes:
[[assinam_todos]]"""

PAUTA_FISCAL = """Conferência do saldo em caixa e dos extratos das contas bancárias com a escrituração (art. 44, a e b)
Despesas, operações e serviços em conformidade com os planos e as decisões do Conselho de Administração (art. 44, c e d)
Reuniões do Conselho de Administração, cargos vagos e reclamações de associados (art. 44, e e f)
Recebimento de créditos, compromissos sociais, obrigações junto a autoridades e estoques (art. 44, g, i e j)
Balancetes e demonstrativos do mês (art. 44, k)
Irregularidades constatadas e providências (art. 44, l)
Assuntos gerais"""

ATA_PLANEJAMENTO = """ATA DA REUNIÃO DE PLANEJAMENTO DE PLANTIO DA [[cooperativa]]

Aos [[data]], às [[hora]], em [[local]], reuniram-se os associados presentes ([[presentes]] pessoas, conforme lista de presença anexa e que faz parte desta ata), para realizar com os associados o planejamento e a programação da produção de acordo com o interesse coletivo (art. 2º, § 1º, h, do Estatuto). Presidiu os trabalhos [[presidente_mesa]] e secretariou [[secretario_mesa]].

Pauta:
[[pauta]]

Cada produtor assumiu, na reunião, os compromissos de plantio e de entrega abaixo:
[[compromissos]]

[[deliberacoes]]

Nada mais havendo a tratar, a reunião foi encerrada às [[hora_fim]], da qual eu, [[secretario_mesa]], lavrei a presente ata, que, lida e achada conforme, vai assinada por mim e pelo presidente dos trabalhos. Reunião sem caráter deliberativo da assembleia geral.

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

ATA_INFORMATIVA = """ATA DA [[tipo_maiusculo]] DA [[cooperativa]]

Aos [[data]], às [[hora]], em [[local]], reuniram-se [[presentes]] associados, conforme lista de presença anexa e que faz parte desta ata, para reunião sem caráter deliberativo da assembleia geral. Presidiu os trabalhos [[presidente_mesa]] e secretariou [[secretario_mesa]].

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

PAUTA_INFORMATIVA = """Informes do Conselho de Administração
Assuntos de interesse dos associados
Assuntos gerais"""

# (finalidade, tipo, nome, corpo, pauta padrão)
MODELOS = [
    ('edital', 'ago', 'Convocação — Assembleia Geral Ordinária', EDITAL_ASSEMBLEIA, ''),
    ('edital', 'age', 'Convocação — Assembleia Geral Extraordinária', EDITAL_ASSEMBLEIA, ''),
    ('edital', 'administracao', 'Convocação — Conselho de Administração', EDITAL_CONSELHO, ''),
    ('edital', 'fiscal', 'Convocação — Conselho Fiscal', EDITAL_REUNIAO, ''),
    ('edital', 'planejamento', 'Convocação — Planejamento de plantio', EDITAL_REUNIAO, ''),
    ('edital', 'informativa', 'Convocação — Reunião geral', EDITAL_REUNIAO, ''),
    ('ata', 'ago', 'Ata — Assembleia Geral Ordinária', ATA_AGO, PAUTA_AGO),
    ('ata', 'age', 'Ata — Assembleia Geral Extraordinária', ATA_AGE, PAUTA_AGE),
    ('ata', 'administracao', 'Ata — Conselho de Administração', ATA_ADMINISTRACAO, PAUTA_ADMINISTRACAO),
    ('ata', 'fiscal', 'Ata — Conselho Fiscal', ATA_FISCAL, PAUTA_FISCAL),
    ('ata', 'planejamento', 'Ata — Planejamento de plantio', ATA_PLANEJAMENTO, PAUTA_PLANEJAMENTO),
    ('ata', 'informativa', 'Ata — Reunião geral', ATA_INFORMATIVA, PAUTA_INFORMATIVA),
]
