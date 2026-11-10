"""Read-only source filters used by management drill-downs and both presentations."""
from datetime import date
import re
from django.core.exceptions import ValidationError

def data_iso(v):
 if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}',v):raise ValidationError('Informe data válida no filtro de origem.')
 try:return date.fromisoformat(v)
 except ValueError:raise ValidationError('Informe data válida no filtro de origem.')

def filtrar_periodo(request,qs,campo='data_entrega',prefixo=''):
 vals={k:data_iso(request.GET[prefixo+k]) for k in ('inicio','fim') if request.GET.get(prefixo+k)}
 if vals.get('inicio') and vals.get('fim') and vals['inicio']>vals['fim']:raise ValidationError('Intervalo inválido no filtro de origem.')
 for k,v in vals.items():qs=qs.filter(**{campo+('__gte' if k=='inicio' else '__lte'):v})
 return qs

def estados_selecionados(request):
 return list(dict.fromkeys(x for raw in request.GET.getlist('estados') for x in raw.split(',') if x))

def fornecimentos(request,qs):
 from fornecimentos.models import Fornecimento,Programa
 states=estados_selecionados(request)
 if states:
  if any(x not in dict(Fornecimento.STATUS) for x in states):raise ValidationError('Estado inválido no filtro de origem.')
  qs=qs.filter(status__in=states)
 if request.GET.get('entrega'):qs=qs.filter(data_entrega=data_iso(request.GET['entrega']))
 if request.GET.get('programa'):
  value=request.GET['programa']
  if not value.isascii() or not value.isdigit() or not Programa.objects.filter(pk=int(value)).exists():raise ValidationError('Programa inválido no filtro de origem.')
  qs=qs.filter(programa_id=int(value))
 return filtrar_periodo(request,qs)
