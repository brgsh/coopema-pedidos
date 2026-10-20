from decimal import Decimal


def reais(valor):
    """Decimal('1234.5') → 'R$ 1.234,50'."""
    texto = f'{Decimal(valor):,.2f}'
    return 'R$ ' + texto.replace(',', 'X').replace('.', ',').replace('X', '.')


def numero(valor):
    """Decimal('2.50') → '2,5'; Decimal('3.00') → '3'."""
    return f'{Decimal(valor).normalize():f}'.replace('.', ',')
