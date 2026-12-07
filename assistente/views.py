from django.shortcuts import render

from pedidos.perfis import requer

from . import uso as uso_servico


@requer('gerencial.financeiro')
def uso(request):
    try:
        dias = min(max(int(request.GET.get('dias', 30)), 1), 365)
    except ValueError:
        dias = 30
    return render(request, 'assistente/uso.html', uso_servico.painel(dias))
