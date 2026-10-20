"""
Regras de calendário.

- Pedidos são aceitos de segunda 00h00 até quarta 21h59 (horário de Brasília).
- A entrega é sempre na segunda-feira seguinte ao dia do pedido.
- Admin não é bloqueado pelo prazo.
"""

from datetime import datetime, time, timedelta

from django.utils import timezone

SEGUNDA, TERCA, QUARTA = 0, 1, 2
HORA_FECHAMENTO = 22


def agora():
    return timezone.localtime()


def proxima_segunda(dia):
    """A segunda-feira seguinte a `dia` (se `dia` for segunda, a da semana que vem)."""
    return dia + timedelta(days=7 - dia.weekday())


def pedidos_abertos(momento=None):
    momento = momento or agora()
    dia = momento.weekday()
    if dia in (SEGUNDA, TERCA):
        return True
    return dia == QUARTA and momento.hour < HORA_FECHAMENTO


def entrega_atual(momento=None):
    """Data de entrega de um pedido feito agora."""
    momento = momento or agora()
    return proxima_segunda(momento.date())


def reabertura(momento=None):
    """Quando o prazo abre de novo (próxima segunda 00h00)."""
    momento = momento or agora()
    return timezone.make_aware(datetime.combine(proxima_segunda(momento.date()), time.min))


def info_prazo(momento=None):
    momento = momento or agora()
    return {
        'aberto': pedidos_abertos(momento),
        'entrega': entrega_atual(momento),
        'reabre_em': reabertura(momento),
    }
