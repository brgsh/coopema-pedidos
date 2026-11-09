"""
Setores, admissão e desligamento de associados (Estatuto, art. 3º a 15).

Ver precisa de 'cooperados.ver'; qualquer gravação precisa de 'cooperados.editar'.
"""

from datetime import date

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from pedidos.projecao_interface import render, escrita_atomica
from django.utils import timezone
from django.views.decorators.http import require_POST

from assembleias.models import Encontro
from pedidos.perfis import requer

from . import associados
from .forms import AdmissaoForm, DesligamentoForm, SetorForm
from .models import Admissao, Cooperado, Desligamento, Setor
from .views import _erros


def _data(request, campo='data'):
    try:
        return date.fromisoformat(request.POST.get(campo, ''))
    except ValueError:
        raise ValidationError('Informe a data.')


def _assembleia(request):
    try:
        return Encontro.objects.get(pk=request.POST.get('encontro'))
    except (Encontro.DoesNotExist, ValueError):
        raise ValidationError('Escolha a assembleia.')


def _executar(request, acao):
    try:
        acao()
    except ValidationError as erro:
        for mensagem in erro.messages:
            messages.error(request, mensagem)
        return False
    return True


def _assembleias():
    return Encontro.objects.filter(tipo__in=Encontro.ASSEMBLEIAS, status__in=('realizada', 'assinada')).order_by('-data')


# ─── Setores ─────────────────────────────────────────────────────────────────

@escrita_atomica
@requer('cooperados.ver')
def setores_lista(request):
    setores = Setor.objects.select_related('coordenador').prefetch_related('auxiliares')
    return render(request, 'cooperados/setores.html', {
        'setores': setores, 'aba': 'setores', 'area': 'cooperados',
        'total': associados.total_de_associados(), 'minimo': associados.MINIMO_DE_ASSOCIADOS,
        'sem_setor': Cooperado.objects.exclude(situacao=Cooperado.DESLIGADO).filter(setor__isnull=True).count(),
    })


@escrita_atomica
@requer('cooperados.editar')
def setor_form(request, setor_id=None):
    setor = get_object_or_404(Setor, pk=setor_id) if setor_id else None
    form = SetorForm(request.POST or None, instance=setor)
    if request.method == 'POST':
        if form.is_valid():
            setor = form.save()
            messages.success(request, f'Setor {setor} salvo.')
            return redirect('setores_lista')
        _erros(request, form)
    return render(request, 'cooperados/setor_form.html', {'form': form, 'setor': setor, 'aba': 'setores',
                                                           'area': 'cooperados'})


# ─── Admissões ───────────────────────────────────────────────────────────────

@escrita_atomica
@requer('cooperados.ver')
def admissoes_lista(request):
    return render(request, 'cooperados/admissoes.html', {
        'admissoes': Admissao.objects.select_related('setor', 'encontro'), 'aba': 'admissoes', 'area': 'cooperados',
        'assembleias': _assembleias(), 'hoje': timezone.localdate(),
        'sem_setor': not Setor.objects.filter(ativo=True).exists(),
    })


@escrita_atomica
@requer('cooperados.editar')
def admissao_nova(request):
    form = AdmissaoForm(request.POST or None, initial={'proposta_em': timezone.localdate()})
    if request.method == 'POST':
        if form.is_valid():
            if _executar(request, lambda: associados.proposta(form.instance, request.user)):
                messages.success(request, 'Proposta registrada. Falta o referendo do setor.')
                return redirect('admissoes_lista')
        else:
            _erros(request, form)
    return render(request, 'cooperados/admissao_form.html', {'form': form, 'aba': 'admissoes', 'area': 'cooperados'})


@escrita_atomica
@requer('cooperados.editar')
@require_POST
def admissao_acao(request, admissao_id, acao):
    admissao = get_object_or_404(Admissao, pk=admissao_id)

    def referendar():
        c1 = Cooperado.objects.filter(pk=request.POST.get('coordenador_1') or 0).first()
        c2 = Cooperado.objects.filter(pk=request.POST.get('coordenador_2') or 0).first()
        associados.referendar(admissao, request.user, coordenador_1=c1, coordenador_2=c2, data=_data(request))

    def aprovar():
        cooperado = associados.aprovar(admissao, request.user, _assembleia(request))
        messages.success(request, f'{cooperado} é associado, matrícula {cooperado.matricula}, ligado à unidade '
                                  'produtiva da CAF informada. Falta cadastrar as propriedades.')

    def recusar():
        encontro = Encontro.objects.filter(pk=request.POST.get('encontro') or 0).first()
        associados.recusar(admissao, request.user, request.POST.get('motivo'), encontro)

    acoes = {'referendar': referendar, 'aprovar': aprovar, 'recusar': recusar}
    if acao not in acoes:
        raise Http404
    if _executar(request, acoes[acao]) and acao != 'aprovar':
        messages.success(request, 'Registrado.')
    return redirect('admissoes_lista')


# ─── Desligamentos ───────────────────────────────────────────────────────────

@escrita_atomica
@requer('cooperados.ver')
def desligamentos_lista(request):
    return render(request, 'cooperados/desligamentos.html', {
        'desligamentos': Desligamento.objects.select_related('cooperado', 'encontro'), 'aba': 'desligamentos',
        'area': 'cooperados', 'assembleias': _assembleias(), 'hoje': timezone.localdate(),
    })


@escrita_atomica
@requer('cooperados.editar')
def desligamento_novo(request):
    inicial = {'pedido_em': timezone.localdate(), 'cooperado': request.GET.get('cooperado')}
    form = DesligamentoForm(request.POST or None, initial=inicial)
    if request.method == 'POST':
        if form.is_valid():
            if _executar(request, lambda: associados.abrir_desligamento(form.instance, request.user)):
                for aviso in associados.pendencias_do_desligado(form.instance.cooperado):
                    messages.warning(request, aviso)
                return redirect('desligamentos_lista')
        else:
            _erros(request, form)
    return render(request, 'cooperados/desligamento_form.html', {'form': form, 'aba': 'desligamentos',
                                                                  'area': 'cooperados'})


@escrita_atomica
@requer('cooperados.editar')
@require_POST
def desligamento_acao(request, desligamento_id, acao):
    desligamento = get_object_or_404(Desligamento, pk=desligamento_id)
    usuario = request.user
    acoes = {
        'levar-ao-ca': lambda: associados.levar_ao_conselho(desligamento, usuario, _data(request)),
        'notificar': lambda: associados.registrar_notificacao(desligamento, usuario, _data(request)),
        'recurso': lambda: associados.registrar_recurso(desligamento, usuario, _data(request)),
        'concluir': lambda: associados.concluir(
            desligamento, usuario, data=_data(request) if desligamento.tipo == Desligamento.DEMISSAO else None,
            encontro=None if desligamento.tipo == Desligamento.DEMISSAO else _assembleia(request)),
        'cancelar': lambda: associados.cancelar_desligamento(desligamento, usuario, request.POST.get('motivo')),
    }
    if acao not in acoes:
        raise Http404
    if _executar(request, acoes[acao]):
        messages.success(request, 'Registrado.')
    return redirect('desligamentos_lista')
