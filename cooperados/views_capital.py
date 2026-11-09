"""
Capital social e Livro de Matrícula (Estatuto, art. 16 e 47).

Ver precisa de 'cooperados.ver'; gravar precisa de 'capital.editar'.
"""

from datetime import date
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from pedidos.projecao_interface import render, escrita_atomica
from django.utils import timezone
from django.views.decorators.http import require_POST

from assembleias.models import Cooperativa, Encontro
from financeiro.models import Conta
from pedidos.perfis import requer

from . import capital
from .models import Cooperado, ParcelaCapital
from .views_associados import _executar


def _data(request, campo='data'):
    try:
        return date.fromisoformat(request.POST.get(campo, ''))
    except ValueError:
        raise ValidationError('Informe a data.')


def _numero(request, campo, tipo=int):
    try:
        return tipo(request.POST.get(campo, '').replace(',', '.'))
    except (ValueError, InvalidOperation):
        raise ValidationError('Informe um número válido.')


def _conta(request):
    return Conta.objects.filter(pk=request.POST.get('conta') or 0, ativa=True).first()


def _assembleia(request, campo='encontro'):
    return Encontro.objects.filter(pk=request.POST.get(campo) or 0).first()


def _assembleias(*tipos):
    return Encontro.objects.filter(tipo__in=tipos or Encontro.ASSEMBLEIAS,
                                   status__in=(Encontro.REALIZADA, Encontro.ASSINADA)).order_by('-data')


@escrita_atomica
@requer('cooperados.ver')
def painel(request):
    return render(request, 'cooperados/capital.html', {
        'aba': 'capital', 'area': 'cooperados', 'r': capital.resumo(), 'valor_da_quota': capital.VALOR_DA_QUOTA,
        'minimo': capital.CAPITAL_MINIMO, 'assembleias': _assembleias(), 'hoje': timezone.localdate(),
    })


@escrita_atomica
@requer('cooperados.ver')
def socio(request, cooperado_id):
    cooperado = get_object_or_404(Cooperado, pk=cooperado_id)
    quotas = capital.quotas_do_associado(cooperado)
    return render(request, 'cooperados/capital_socio.html', {
        'aba': 'capital', 'area': 'cooperados', 'c': cooperado, 'quotas': quotas,
        'integralizado': capital.integralizado(cooperado), 'a_integralizar': capital.a_integralizar(cooperado),
        'livro': cooperado.capital.select_related('contraparte', 'encontro'),
        'parcelas': cooperado.parcelas_capital.all(), 'hoje': timezone.localdate(),
        'contas': Conta.objects.filter(ativa=True),
        'colegas': Cooperado.objects.exclude(situacao=Cooperado.DESLIGADO).exclude(pk=cooperado.pk),
        'ordinarias': _assembleias(Encontro.AGO),
    })


@escrita_atomica
@requer('capital.editar')
@require_POST
def receber(request, parcela_id):
    parcela = get_object_or_404(ParcelaCapital, pk=parcela_id)
    if _executar(request, lambda: capital.receber_parcela(parcela, request.user, data=_data(request),
                                                          conta=_conta(request))):
        messages.success(request, 'Pagamento registrado no livro e no caixa.')
    return redirect('capital_socio', parcela.cooperado_id)


@escrita_atomica
@requer('capital.editar')
@require_POST
def subscrever(request, cooperado_id):
    cooperado = get_object_or_404(Cooperado, pk=cooperado_id)

    def acao():
        if cooperado.situacao == Cooperado.DESLIGADO:
            raise ValidationError('Associado desligado não subscreve quotas.')
        capital.subscrever(cooperado, request.user, data=_data(request), quotas=_numero(request, 'quotas'))

    if _executar(request, acao):
        messages.success(request, 'Quotas subscritas; a entrada e as parcelas foram geradas.')
    return redirect('capital_socio', cooperado.pk)


@escrita_atomica
@requer('capital.editar')
@require_POST
def transferir(request, cooperado_id):
    cedente = get_object_or_404(Cooperado, pk=cooperado_id)
    cessionario = Cooperado.objects.filter(pk=request.POST.get('para') or 0).first()

    def acao():
        if cessionario is None:
            raise ValidationError('Escolha o associado que recebe as quotas.')
        capital.transferir(cedente, cessionario, request.user, quotas=_numero(request, 'quotas'), data=_data(request),
                           termo=request.POST.get('termo', ''))

    if _executar(request, acao):
        messages.success(request, 'Transferência escriturada no Livro de Matrícula.')
    return redirect('capital_socio', cedente.pk)


@escrita_atomica
@requer('capital.editar')
@require_POST
def restituir(request, cooperado_id):
    cooperado = get_object_or_404(Cooperado, pk=cooperado_id)
    if _executar(request, lambda: capital.restituir(
            cooperado, request.user, valor=_numero(request, 'valor', Decimal), data=_data(request),
            encontro=_assembleia(request), conta=_conta(request))):
        messages.success(request, 'Restituição registrada no livro e no caixa.')
    return redirect('capital_socio', cooperado.pk)


@escrita_atomica
@requer('capital.editar')
@require_POST
def programar(request, cooperado_id):
    cooperado = get_object_or_404(Cooperado, pk=cooperado_id)
    if _executar(request, lambda: capital.programar_restituicao(
            cooperado, request.user, encontro=_assembleia(request), parcelas=_numero(request, 'parcelas'),
            primeiro_vencimento=_data(request, 'vencimento'))):
        messages.success(request, 'Restituição programada em parcelas.')
    return redirect('capital_socio', cooperado.pk)


@escrita_atomica
@requer('capital.editar')
@require_POST
def pagar_restituicao(request, parcela_id):
    parcela = get_object_or_404(ParcelaCapital, pk=parcela_id)
    if _executar(request, lambda: capital.pagar_restituicao(parcela, request.user, data=_data(request),
                                                            conta=_conta(request))):
        messages.success(request, 'Restituição paga e registrada no livro e no caixa.')
    return redirect('capital_socio', parcela.cooperado_id)


@escrita_atomica
@requer('capital.editar')
@require_POST
def chamada(request):
    def acao():
        encontro = _assembleia(request)
        if encontro is None:
            raise ValidationError('Escolha a assembleia que deliberou o aumento.')
        n = capital.chamada_extraordinaria(
            encontro, request.user, quotas=_numero(request, 'quotas'), parcelas=_numero(request, 'parcelas'),
            primeiro_vencimento=_data(request, 'vencimento'))
        messages.success(request, f'Aumento de capital lançado para {n} associados.')

    _executar(request, acao)
    return redirect('capital_painel')


@escrita_atomica
@requer('cooperados.ver')
def livro(request):
    cooperados = Cooperado.objects.exclude(matricula='').order_by('nome')
    linhas = [{'c': c, 'quotas': capital.quotas_do_associado(c), 'integralizado': capital.integralizado(c)}
              for c in cooperados]
    return render(request, 'cooperados/livro_de_matricula.html', {
        'linhas': linhas, 'cooperativa': Cooperativa.atual(), 'hoje': timezone.localdate(), 'area': 'cooperados',
        'sem_matricula': Cooperado.objects.filter(matricula='').exclude(situacao=Cooperado.DESLIGADO).count()})
