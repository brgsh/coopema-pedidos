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
def chave(dicionario, chave):
    return dicionario.get(chave, 0) if dicionario else 0


@register.filter
def qtd_campo(valor):
    """Valor para preencher um campo de quantidade: vazio quando não há.
    Texto (o que a pessoa digitou e voltou com erro) é devolvido como está."""
    if isinstance(valor, str):
        return valor
    return numero(valor) if valor else ''


@register.filter
def absoluto(valor):
    return abs(valor or 0)
