from datetime import date

from django.http import Http404
from django.shortcuts import render
from django.utils import timezone

from pedidos.perfis import pode, requer

from . import servicos

AREA = {'area': 'gerencial'}
MESES = ['', 'janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro',
         'novembro', 'dezembro']


@requer('gerencial.ver')
def visao_geral(request):
    grupos = servicos.pendencias(request.user)
    total = sum(i['n'] for g in grupos for i in g['itens'])
    urgentes = sum(1 for g in grupos for i in g['itens'] if i['gravidade'] == 'urgente')
    hoje = timezone.localdate()
    contexto = {**AREA, 'aba': 'pendencias', 'grupos': grupos, 'itens_total': sum(len(g['itens']) for g in grupos),
                'total': total, 'urgentes': urgentes, 'hoje': hoje}
    if pode(request.user, 'gerencial.financeiro'):
        resumo = servicos.numeros(hoje.year, hoje.month)
        contexto.update(resumo=resumo, mes_nome=MESES[hoje.month], ano=hoje.year)
    return render(request, 'gerencial/visao_geral.html', contexto)


@requer('gerencial.financeiro')
def numeros(request):
    hoje = timezone.localdate()
    try:
        ano = int(request.GET.get('ano') or hoje.year)
        mes = int(request.GET['mes']) if request.GET.get('mes') else None
    except ValueError:
        raise Http404
    if not 2020 <= ano <= 2100 or (mes is not None and not 1 <= mes <= 12):
        raise Http404
    return render(request, 'gerencial/numeros.html', {
        **AREA, 'aba': 'numeros', 'ano': ano, 'mes': mes, 'meses': list(enumerate(MESES))[1:],
        'periodo': f'{MESES[mes]} de {ano}' if mes else f'ano de {ano}', 'n': servicos.numeros(ano, mes),
        'anos': range(hoje.year - 3, hoje.year + 1),
    })


@requer('gerencial.financeiro')
def a_receber(request):
    from . import a_receber as ar
    return render(request, 'gerencial/a_receber.html', {**AREA, 'aba': 'a_receber', 's': ar.situacao()})
