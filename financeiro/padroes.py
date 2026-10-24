"""
Plano de contas gerencial padrão de uma cooperativa de produtores que vende em nome dos cooperados.
(tipo, grupo, nome, chave). As categorias com chave são usadas pelo sistema; todas podem ser renomeadas ou
desativadas, e novas podem ser criadas.
"""

CATEGORIAS = [
    # Receitas
    ('receita', 'Vendas', 'Vendas de produtos dos cooperados (valor bruto)', 'vendas'),
    ('receita', 'Taxa e serviços', 'Taxa administrativa sobre vendas', 'taxa_vendas'),
    ('receita', 'Taxa e serviços', 'Serviços de trator', 'trator'),
    ('receita', 'Taxa e serviços', 'Contribuições e mensalidades dos cooperados', 'contribuicoes'),
    ('receita', 'Outras receitas', 'Subvenções, convênios e projetos', 'subvencoes'),
    ('receita', 'Outras receitas', 'Rendimentos de aplicações', 'rendimentos'),
    ('receita', 'Outras receitas', 'Outras receitas', ''),
    # Despesas
    ('despesa', 'Cooperados', 'Repasses aos cooperados (pagamento da produção)', 'repasses'),
    ('despesa', 'Pessoal', 'Salários e encargos', ''),
    ('despesa', 'Pessoal', 'Pró-labore e honorários', ''),
    ('despesa', 'Máquinas', 'Combustível do trator', 'combustivel'),
    ('despesa', 'Máquinas', 'Manutenção e peças do trator e implementos', 'manutencao'),
    ('despesa', 'Operação', 'Transporte e fretes', ''),
    ('despesa', 'Operação', 'Embalagens e caixas', ''),
    ('despesa', 'Operação', 'Energia, água e internet', ''),
    ('despesa', 'Operação', 'Material de escritório e limpeza', ''),
    ('despesa', 'Administração', 'Contador e assessoria jurídica', ''),
    ('despesa', 'Administração', 'Aluguel e condomínio', ''),
    ('despesa', 'Administração', 'Tarifas bancárias', ''),
    ('despesa', 'Administração', 'Reuniões, assembleias e eventos', ''),
    ('despesa', 'Impostos', 'Impostos e taxas', ''),
    ('despesa', 'Cooperados', 'Assistência técnica e capacitação (FATES)', 'fates'),
    ('despesa', 'Investimentos', 'Compra de equipamentos e obras', 'investimentos'),
    ('despesa', 'Outras despesas', 'Outras despesas', ''),
]
