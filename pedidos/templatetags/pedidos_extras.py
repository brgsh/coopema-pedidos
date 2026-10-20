from django import template

from ..formatos import numero, reais as _reais

register = template.Library()


@register.filter
def reais(valor):
    return _reais(valor or 0)


@register.filter
def qtd(valor):
    return numero(valor or 0)


@register.filter
def qtd_campo(valor):
    """Valor para preencher um campo de quantidade: vazio quando não há."""
    return numero(valor) if valor else ''
