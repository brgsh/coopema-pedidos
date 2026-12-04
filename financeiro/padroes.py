"""
Plano de contas gerencial da COOPEMA, cooperativa de pequenos produtores que comercializa a produção dos associados e presta
serviços de trator.

Três blocos:
  1  Receitas (ingressos) do exercício
  2  Despesas (dispêndios) do exercício
  3  Movimentos patrimoniais: entram e saem do caixa, mas não são receita nem despesa (capital, financiamentos, imóveis,
     investimentos, uso do FATES)

Cada categoria diz a que **operação** pertence, para apurar o resultado por natureza das operações (Estatuto, art. 50):
comercialização, trator, outras, ou operações com não associados (Lei 5.764/71, arts. 85 a 87: o resultado delas vai para o
FATES). Despesa sem operação é administrativa e é rateada entre as operações.

Campos: (código, tipo, grupo, nome, chave, operação, patrimonial, autorização, nomes antigos que a categoria substitui).
A chave identifica a categoria para o sistema; nome, grupo e código podem ser mudados na tela.
"""

R, D = 'receita', 'despesa'
COM, TRA, OUT, NAO, ADM = 'comercializacao', 'trator', 'outras', 'nao_associados', ''
AG, AGE = 'assembleia', 'extraordinaria'

PLANO = [
    # ── 1 RECEITAS ───────────────────────────────────────────────────────────
    ('1.1.01', R, 'Comercialização da produção', 'Vendas — PNAE Estadual (escolas estaduais)', 'vendas_pnae_estadual', COM, False, '', []),
    ('1.1.02', R, 'Comercialização da produção', 'Vendas — PNAE Municipal (SMED)', 'vendas_pnae_municipal', COM, False, '', []),
    ('1.1.03', R, 'Comercialização da produção', 'Vendas — PAA (CONAB)', 'vendas_paa', COM, False, '', []),
    ('1.1.04', R, 'Comercialização da produção', 'Vendas — GHC e outros contratos institucionais', 'vendas_institucional', COM, False, '', []),
    ('1.1.05', R, 'Comercialização da produção', 'Vendas diretas, feiras e varejo', 'vendas_diretas', COM, False, '', []),
    ('1.1.06', R, 'Comercialização da produção', 'Outras vendas de produtos dos cooperados', 'vendas', COM, False, '',
     ['Vendas de produtos dos cooperados (valor bruto)']),
    ('1.1.07', R, 'Comercialização da produção', 'Taxa administrativa sobre vendas', 'taxa_vendas', COM, False, '', []),
    ('1.2.01', R, 'Serviços aos cooperados', 'Serviços de trator (horas)', 'trator', TRA, False, '', ['Serviços de trator']),
    ('1.2.02', R, 'Serviços aos cooperados', 'Taxa de deslocamento do trator', 'trator_deslocamento', TRA, False, '', []),
    ('1.2.03', R, 'Serviços aos cooperados', 'Aluguel de implementos e equipamentos', 'aluguel_equipamentos', TRA, False, '', []),
    ('1.2.04', R, 'Serviços aos cooperados', 'Outros serviços aos cooperados', 'servicos_outros', OUT, False, '', []),
    ('1.3.01', R, 'Contribuições dos associados', 'Contribuições e mensalidades dos cooperados', 'contribuicoes', OUT, False, '', []),
    ('1.4.01', R, 'Projetos, convênios e doações', 'Subvenções e convênios públicos', 'subvencoes', OUT, False, '',
     ['Subvenções, convênios e projetos']),
    ('1.4.02', R, 'Projetos, convênios e doações', 'Projetos com entidades privadas', 'projetos_privados', OUT, False, '', []),
    ('1.4.03', R, 'Projetos, convênios e doações', 'Doações recebidas', 'doacoes_recebidas', OUT, False, '', []),
    ('1.5.01', R, 'Receitas financeiras', 'Rendimentos de aplicações', 'rendimentos', OUT, False, '', []),
    ('1.5.02', R, 'Receitas financeiras', 'Juros e multas recebidos', 'juros_recebidos', OUT, False, '', []),
    ('1.6.01', R, 'Operações com não associados', 'Vendas de produtos de não associados', 'vendas_nao_associados', NAO, False, '', []),
    ('1.6.02', R, 'Operações com não associados', 'Serviços prestados a não associados', 'servicos_nao_associados', NAO, False, '', []),
    ('1.7.01', R, 'Outras receitas', 'Recuperação de despesas e reembolsos', 'reembolsos', OUT, False, '', []),
    ('1.7.02', R, 'Outras receitas', 'Outras receitas', 'outras_receitas', OUT, False, '', []),

    # ── 2 DESPESAS ───────────────────────────────────────────────────────────
    ('2.1.01', D, 'Comercialização', 'Repasses aos cooperados (pagamento da produção)', 'repasses', COM, False, '', []),
    ('2.1.02', D, 'Comercialização', 'Transporte e fretes', 'fretes', COM, False, '', []),
    ('2.1.03', D, 'Comercialização', 'Combustível dos veículos de entrega', 'combustivel_entregas', COM, False, '', []),
    ('2.1.04', D, 'Comercialização', 'Manutenção dos veículos de entrega', 'manutencao_veiculos', COM, False, '', []),
    ('2.1.05', D, 'Comercialização', 'Embalagens e caixas', 'embalagens', COM, False, '', []),
    ('2.1.06', D, 'Comercialização', 'Etiquetas, higienização e material de entrega', 'material_entrega', COM, False, '', []),
    ('2.1.07', D, 'Comercialização', 'Certificação, análises e vigilância sanitária', 'certificacao', COM, False, '', []),
    ('2.1.08', D, 'Comercialização', 'Funrural e impostos sobre as vendas', 'impostos_vendas', COM, False, '', []),
    ('2.1.09', D, 'Comercialização', 'Perdas e devoluções de produtos', 'perdas_produtos', COM, False, '', []),
    ('2.1.10', D, 'Comercialização', 'Devoluções de vendas (notas de devolução dos compradores)', 'devolucoes_vendas', COM,
     False, '', []),
    ('2.2.01', D, 'Máquinas e trator', 'Combustível do trator', 'combustivel', TRA, False, '', []),
    ('2.2.02', D, 'Máquinas e trator', 'Manutenção e peças do trator e implementos', 'manutencao', TRA, False, '', []),
    ('2.2.03', D, 'Máquinas e trator', 'Operador do trator (salário e encargos)', 'operador_trator', TRA, False, '', []),
    ('2.2.04', D, 'Máquinas e trator', 'Seguro, licenciamento e documentação das máquinas', 'seguro_maquinas', TRA, False, '', []),
    ('2.3.01', D, 'Pessoal', 'Salários e encargos', 'salarios', ADM, False, '', []),
    ('2.3.02', D, 'Pessoal', 'Benefícios (vale-transporte, alimentação)', 'beneficios', ADM, False, '', []),
    ('2.3.03', D, 'Pessoal', 'Pró-labore e honorários', 'prolabore', ADM, False, '', []),
    ('2.3.04', D, 'Pessoal', 'Diárias e ajuda de custo de conselheiros e representantes', 'diarias', ADM, False, '', []),
    ('2.4.01', D, 'Administração', 'Contador e assessoria jurídica', 'contador', ADM, False, '', []),
    ('2.4.02', D, 'Administração', 'Auditoria, relações públicas e consultoria contratadas', 'auditoria', ADM, False, AG, []),
    ('2.4.03', D, 'Administração', 'Aluguel e condomínio', 'aluguel', ADM, False, '', []),
    ('2.4.04', D, 'Administração', 'Energia, água, telefone e internet', 'energia', ADM, False, '', ['Energia, água e internet']),
    ('2.4.05', D, 'Administração', 'Material de escritório e limpeza', 'material_escritorio', ADM, False, '', []),
    ('2.4.06', D, 'Administração', 'Manutenção e conservação da sede', 'manutencao_sede', ADM, False, '', []),
    ('2.4.07', D, 'Administração', 'Sistemas, software e informática', 'sistemas', ADM, False, '', []),
    ('2.4.08', D, 'Administração', 'Tarifas bancárias', 'tarifas', ADM, False, '', []),
    ('2.4.09', D, 'Administração', 'Cartório, Junta Comercial e registro de atas', 'cartorio', ADM, False, '', []),
    ('2.4.10', D, 'Administração', 'Publicação de editais e comunicação', 'editais', ADM, False, '', []),
    ('2.4.11', D, 'Administração', 'Reuniões, assembleias e eventos', 'reunioes', ADM, False, '', []),
    ('2.4.12', D, 'Administração', 'Viagens e deslocamentos', 'viagens', ADM, False, '', []),
    ('2.4.13', D, 'Administração', 'Seguros da sede e de responsabilidade', 'seguros', ADM, False, '', []),
    ('2.4.14', D, 'Administração', 'Contribuição à OCB/OCERGS e entidades de representação', 'contribuicao_ocb', ADM, False, '', []),
    ('2.5.01', D, 'Impostos e taxas', 'Impostos e taxas (IPTU, alvarás, taxas)', 'impostos', ADM, False, '', ['Impostos e taxas']),
    ('2.5.02', D, 'Impostos e taxas', 'IRPJ e CSLL sobre operações com não associados', 'irpj_csll', NAO, False, '', []),
    ('2.6.01', D, 'Despesas financeiras', 'Juros e encargos de financiamentos', 'juros_financiamentos', ADM, False, '', []),
    ('2.6.02', D, 'Despesas financeiras', 'Juros, multas e IOF por atraso', 'juros_atraso', ADM, False, '', []),
    ('2.7.01', D, 'Operações com não associados', 'Compra de produtos de não associados', 'compras_nao_associados', NAO, False, '', []),
    ('2.8.01', D, 'Outras despesas', 'Créditos incobráveis (inadimplência)', 'inadimplencia', ADM, False, '', []),
    ('2.8.02', D, 'Outras despesas', 'Doações e patrocínios', 'doacoes_feitas', ADM, False, '', []),
    ('2.8.03', D, 'Outras despesas', 'Outras despesas', 'outras_despesas', ADM, False, '', []),

    # ── 3 MOVIMENTOS PATRIMONIAIS (fora do resultado) ───────────────────────
    ('3.1.01', R, 'Patrimônio — entradas', 'Capital social integralizado pelos associados', 'capital_social', ADM, True, '', []),
    ('3.1.02', R, 'Patrimônio — entradas', 'Financiamentos recebidos', 'financiamentos', ADM, True, AG, []),
    ('3.1.03', R, 'Patrimônio — entradas', 'Venda ou oneração de imóveis', 'venda_imoveis', ADM, True, AGE, []),
    ('3.1.04', R, 'Patrimônio — entradas', 'Venda de máquinas, veículos e equipamentos', 'venda_equipamentos', ADM, True, '', []),
    ('3.1.05', R, 'Patrimônio — entradas', 'Cauções e valores de terceiros a devolver', 'valores_terceiros', ADM, True, '', []),
    ('3.2.01', D, 'Patrimônio — saídas', 'Restituição de capital a associados desligados', 'restituicao_capital', ADM, True, '', []),
    ('3.2.02', D, 'Patrimônio — saídas', 'Pagamento de financiamentos (principal)', 'amortizacao', ADM, True, '', []),
    ('3.2.03', D, 'Patrimônio — saídas', 'Compra de imóveis', 'compra_imoveis', ADM, True, AG, []),
    ('3.2.04', D, 'Patrimônio — saídas', 'Compra de máquinas, veículos e equipamentos', 'investimentos', ADM, True, '',
     ['Compra de equipamentos e obras']),
    ('3.2.05', D, 'Patrimônio — saídas', 'Obras e benfeitorias', 'obras', ADM, True, '', []),
    ('3.2.06', D, 'Patrimônio — saídas', 'Devolução de cauções e valores de terceiros', 'devolucao_terceiros', ADM, True, '', []),
    ('3.2.07', D, 'Patrimônio — saídas', 'Tributos retidos na fonte pelo comprador (a compensar)', 'tributos_retidos', ADM, True, '', []),
    ('3.3.01', D, 'FATES (uso do fundo)', 'FATES — assistência técnica aos associados', 'fates', ADM, True, '',
     ['Assistência técnica e capacitação (FATES)']),
    ('3.3.02', D, 'FATES (uso do fundo)', 'FATES — educação e capacitação cooperativista', 'fates_educacao', ADM, True, '', []),
    ('3.3.03', D, 'FATES (uso do fundo)', 'FATES — assistência social a associados, familiares e empregados', 'fates_social', ADM, True, '', []),
]

CHAVES_FATES = ('fates', 'fates_educacao', 'fates_social')
