"""Wait for encrypted storage writes by evaluating their real async result, not a promise's truthiness."""
def aguardar_fila(page,quantidade):
 for _ in range(200):
  itens=page.evaluate('CoopemaFila.itens()')
  if len(itens)==quantidade:return itens
  page.wait_for_timeout(50)
 raise AssertionError(f'Fila não chegou a {quantidade} itens; estado final: {len(itens)}')
