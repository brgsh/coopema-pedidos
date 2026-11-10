"""Read-only source filters used by management drill-downs and both presentations."""
from datetime import date
from django.core.exceptions import ValidationError

def filtrar_periodo(request,qs,campo='data_entrega',prefixo=''):
 vals={k:request.GET.get(prefixo+k,'') for k in ('inicio','fim')}
 for k,v in vals.items():
  if v:
   try:d=date.fromisoformat(v)
   except ValueError:raise ValidationError('Informe data válida no filtro de origem.')
   qs=qs.filter(**{campo+('__gte' if k=='inicio' else '__lte'):d})
 if vals['inicio'] and vals['fim'] and vals['inicio']>vals['fim']:raise ValidationError('Intervalo inválido no filtro de origem.')
 return qs

def fornecimentos(request,qs):
 from fornecimentos.models import Fornecimento
 raw=request.GET.get('estados','')
 if raw:
  states=raw.split(',')
  if any(x not in dict(Fornecimento.STATUS) for x in states):raise ValidationError('Estado inválido no filtro de origem.')
  qs=qs.filter(status__in=states)
 return filtrar_periodo(request,qs)
