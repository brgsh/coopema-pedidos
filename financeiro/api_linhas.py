from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import path
from pedidos.api_interface import contrato, corpo
from . import edicao_extrato
from .models import LinhaExtrato


def linha(pk):
    return get_object_or_404(LinhaExtrato.objects.select_related('conta', 'movimento'), pk=pk)


@contrato(permissao='financeiro.ver')
def consultar(request, pk):
    return JsonResponse({'versao': 1, **edicao_extrato.publico(linha(pk))})


@contrato(metodo='POST', permissao='financeiro.editar')
def prever(request, pk):
    return JsonResponse({'versao': 1, **edicao_extrato.prever(linha(pk), corpo(request), request.user)})


@contrato(metodo='POST', permissao='financeiro.editar')
def salvar(request, pk):
    return JsonResponse({'versao': 1, **edicao_extrato.salvar(linha(pk), corpo(request), request.user)})


urlpatterns = [path('<int:pk>/', consultar), path('<int:pk>/prever/', prever), path('<int:pk>/salvar/', salvar)]
