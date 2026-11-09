"""
Telas de solicitações e avisos.

Equipe: 'atendimento.ver' para consultar, 'atendimento.editar' para responder, mudar situação e publicar avisos.
Cooperado: tudo a partir de request.user.cooperado; mensagens internas da equipe nunca chegam a ele.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from pedidos.projecao_interface import render, escrita_atomica
from django.utils import timezone
from django.views.decorators.http import require_POST

from cooperados.models import Cooperado
from cooperados.views import _erros
from fornecimentos.views import _cooperado_do_usuario, _mensagens
from pedidos.perfis import pode, requer
from pedidos.views import _arquivo

from . import servicos
from .forms import AvisoForm, MensagemForm, NovaSolicitacaoForm, RespostaEquipeForm
from .models import Aviso, Mensagem, Solicitacao

AREA = {'area': 'atendimento'}


def _abrir(request, form, cooperado):
    dados = form.cleaned_data
    return servicos.abrir(cooperado=cooperado, usuario=request.user, categoria=dados['categoria'],
                          assunto=dados['assunto'], texto=dados['texto'], prioridade=dados['prioridade'],
                          anexo=dados.get('anexo'))


# ─── Equipe: solicitações ────────────────────────────────────────────────────

@escrita_atomica
@requer('atendimento.ver')
def solicitacoes(request):
    situacao = request.GET.get('situacao', 'andamento')
    categoria = request.GET.get('categoria', '')
    lista = Solicitacao.objects.select_related('cooperado', 'responsavel')
    if situacao == 'andamento':
        lista = lista.filter(status__in=Solicitacao.EM_ANDAMENTO)
    elif situacao == 'novidade':
        lista = lista.filter(novidade_equipe=True)
    elif situacao == 'minhas':
        lista = lista.filter(responsavel=request.user, status__in=Solicitacao.EM_ANDAMENTO)
    elif situacao in dict(Solicitacao.STATUS):
        lista = lista.filter(status=situacao)
    if categoria in dict(Solicitacao.CATEGORIAS):
        lista = lista.filter(categoria=categoria)
    busca = request.GET.get('q', '').strip()
    if busca:
        filtro = Q(cooperado__nome__icontains=busca) | Q(assunto__icontains=busca)
        numero = busca.split('/')[0]
        if numero.isdigit():
            filtro |= Q(numero=int(numero))
        lista = lista.filter(filtro)
    hoje = timezone.localdate()
    andamento = Solicitacao.objects.filter(status__in=Solicitacao.EM_ANDAMENTO)
    return render(request, 'atendimento/solicitacoes.html', {
        **AREA, 'aba': 'solicitacoes', 'solicitacoes': lista[:300], 'hoje': hoje,
        'situacao': situacao, 'categoria': categoria, 'busca': busca,
        'status': Solicitacao.STATUS, 'categorias': Solicitacao.CATEGORIAS,
        'n_andamento': andamento.count(), 'n_novidade': Solicitacao.objects.filter(novidade_equipe=True).count(),
        'n_atrasadas': andamento.filter(prazo__lt=hoje).count(),
        'n_sem_responsavel': andamento.filter(responsavel__isnull=True).count(),
    })


@escrita_atomica
@requer('atendimento.editar')
def solicitacao_nova_equipe(request):
    form = NovaSolicitacaoForm(request.POST or None, request.FILES or None, pela_equipe=True)
    if request.method == 'POST':
        if form.is_valid():
            try:
                solicitacao = _abrir(request, form, form.cleaned_data['cooperado'])
            except ValidationError as erro:
                _mensagens(request, erro)
            else:
                messages.success(request, f'{solicitacao} aberta para {solicitacao.cooperado}.')
                return redirect('solicitacao_detalhe', solicitacao.pk)
        else:
            _erros(request, form)
    return render(request, 'atendimento/solicitacao_nova.html', {
        **AREA, 'aba': 'solicitacoes', 'form': form, 'pela_equipe': True})


@escrita_atomica
@requer('atendimento.ver')
def solicitacao_detalhe(request, solicitacao_id):
    solicitacao = get_object_or_404(Solicitacao.objects.select_related('cooperado', 'responsavel', 'aberta_por'),
                                    pk=solicitacao_id)
    inicial = {'status': solicitacao.status, 'responsavel': solicitacao.responsavel, 'prazo': solicitacao.prazo,
               'prioridade': solicitacao.prioridade}
    form = RespostaEquipeForm(request.POST or None, request.FILES or None, initial=inicial)
    if request.method == 'POST':
        if not pode(request.user, 'atendimento.editar'):
            raise PermissionDenied
        if form.is_valid():
            dados = form.cleaned_data
            try:
                servicos.responder_equipe(solicitacao, request.user, texto=dados['texto'], anexo=dados.get('anexo'),
                                          interna=dados['interna'], status=dados['status'],
                                          responsavel=dados['responsavel'], prazo=dados['prazo'],
                                          prioridade=dados['prioridade'])
            except ValidationError as erro:
                _mensagens(request, erro)
            else:
                messages.success(request, f'{solicitacao}: gravado.')
                return redirect('solicitacao_detalhe', solicitacao.pk)
        else:
            _erros(request, form)
    elif pode(request.user, 'atendimento.editar'):
        # Quem só consulta (Conselho Fiscal) não tira a marca de "mensagem nova" de quem responde.
        servicos.marcar_vista(solicitacao, pela_equipe=True)
    outras = (solicitacao.cooperado.solicitacoes.exclude(pk=solicitacao.pk)
              .filter(status__in=Solicitacao.EM_ANDAMENTO))
    return render(request, 'atendimento/solicitacao.html', {
        **AREA, 'aba': 'solicitacoes', 'solicitacao': solicitacao, 'form': form, 'como_equipe': True,
        'mensagens': solicitacao.mensagens.select_related('autor'), 'outras': outras,
    })


@escrita_atomica
@login_required
def mensagem_anexo(request, mensagem_id):
    mensagem = get_object_or_404(Mensagem.objects.select_related('solicitacao__cooperado'), pk=mensagem_id)
    dono = mensagem.solicitacao.cooperado.user_id == request.user.pk and not mensagem.interna
    if not (dono or pode(request.user, 'atendimento.ver')):
        raise Http404
    return _arquivo(mensagem.anexo, f'protocolo_{mensagem.solicitacao.numero:04d}-{mensagem.solicitacao.ano}_anexo')


# ─── Equipe: avisos ──────────────────────────────────────────────────────────

@escrita_atomica
@requer('atendimento.ver')
def avisos(request):
    lista = Aviso.objects.select_related('grupo', 'publicado_por').annotate(n_ciencias=Count('ciencias'))
    vigentes, retirados = [], []
    for aviso in lista:
        aviso.n_destinatarios = aviso.destinatarios().count()
        (retirados if aviso.retirado_em else vigentes).append(aviso)
    return render(request, 'atendimento/avisos.html', {
        **AREA, 'aba': 'avisos', 'vigentes': vigentes, 'retirados': retirados[:50]})


@escrita_atomica
@requer('atendimento.editar')
def aviso_novo(request):
    form = AvisoForm(request.POST or None, request.FILES or None)
    if request.method == 'POST':
        if form.is_valid():
            aviso = form.save(commit=False)
            aviso.publicado_por = request.user
            aviso.save()
            messages.success(request, f'"{aviso}" publicado para {aviso.destinatarios().count()} cooperado(s).')
            return redirect('aviso_detalhe', aviso.pk)
        _erros(request, form)
    return render(request, 'atendimento/aviso_form.html', {**AREA, 'aba': 'avisos', 'form': form})


@escrita_atomica
@requer('atendimento.ver')
def aviso_detalhe(request, aviso_id):
    aviso = get_object_or_404(Aviso.objects.select_related('grupo', 'publicado_por'), pk=aviso_id)
    ciencias = {c.cooperado_id: c for c in aviso.ciencias.select_related('usuario')}
    confirmaram, faltam = [], []
    for cooperado in aviso.destinatarios().order_by('nome'):
        cooperado.ciencia = ciencias.get(cooperado.pk)
        (confirmaram if cooperado.ciencia else faltam).append(cooperado)
    return render(request, 'atendimento/aviso.html', {
        **AREA, 'aba': 'avisos', 'aviso': aviso, 'confirmaram': confirmaram, 'faltam': faltam,
    })


@escrita_atomica
@requer('atendimento.editar')
@require_POST
def aviso_acao(request, aviso_id):
    aviso = get_object_or_404(Aviso, pk=aviso_id)
    if request.POST.get('acao') == 'retirar':
        servicos.retirar(aviso)
        messages.success(request, f'"{aviso}" retirado. Ele sai do portal dos cooperados.')
    elif request.POST.get('acao') == 'ciencia':
        # Ciência dada por telefone ou pessoalmente, registrada pela equipe.
        cooperado = get_object_or_404(Cooperado, pk=request.POST.get('cooperado'))
        try:
            servicos.registrar_ciencia(aviso, cooperado, request.user)
        except ValidationError as erro:
            _mensagens(request, erro)
        else:
            messages.success(request, f'Ciência de {cooperado} registrada.')
    return redirect('aviso_detalhe', aviso.pk)


@escrita_atomica
@login_required
def aviso_anexo(request, aviso_id):
    aviso = get_object_or_404(Aviso, pk=aviso_id)
    if not pode(request.user, 'atendimento.ver'):
        cooperado = getattr(request.user, 'cooperado', None)
        if cooperado is None or not Aviso.para(cooperado).filter(pk=aviso.pk).exists():
            raise Http404
    return _arquivo(aviso.anexo, f'aviso_{aviso.pk}')


# ─── Portal do Cooperado ─────────────────────────────────────────────────────

@escrita_atomica
@login_required
def minhas_solicitacoes(request):
    cooperado = _cooperado_do_usuario(request)
    form = NovaSolicitacaoForm(request.POST or None, request.FILES or None)
    if request.method == 'POST':
        if form.is_valid():
            try:
                solicitacao = _abrir(request, form, cooperado)
            except ValidationError as erro:
                _mensagens(request, erro)
            else:
                messages.success(request, f'Solicitação enviada. Seu protocolo é {solicitacao.protocolo()}.')
                return redirect('minha_solicitacao', solicitacao.pk)
        else:
            _erros(request, form)
    return render(request, 'atendimento/minhas_solicitacoes.html', {
        'form': form, 'solicitacoes': cooperado.solicitacoes.all(), 'abrir': request.method == 'POST'
        or request.GET.get('nova') == '1' or not cooperado.solicitacoes.exists(),
    })


@escrita_atomica
@login_required
def minha_solicitacao(request, solicitacao_id):
    cooperado = _cooperado_do_usuario(request)
    solicitacao = get_object_or_404(Solicitacao, pk=solicitacao_id, cooperado=cooperado)
    form = MensagemForm(request.POST or None, request.FILES or None)
    if request.method == 'POST':
        if form.is_valid():
            try:
                servicos.responder_cooperado(solicitacao, request.user, texto=form.cleaned_data['texto'],
                                             anexo=form.cleaned_data.get('anexo'))
            except ValidationError as erro:
                _mensagens(request, erro)
            else:
                messages.success(request, 'Mensagem enviada à COOPEMA.')
                return redirect('minha_solicitacao', solicitacao.pk)
        else:
            _erros(request, form)
    else:
        servicos.marcar_vista(solicitacao, pela_equipe=False)
    return render(request, 'atendimento/solicitacao.html', {
        'solicitacao': solicitacao, 'form': form, 'como_equipe': False,
        'mensagens': solicitacao.mensagens_do_cooperado().select_related('autor'),
    })


@escrita_atomica
@login_required
def meus_avisos(request):
    cooperado = _cooperado_do_usuario(request)
    ciencias = {c.aviso_id: c for c in cooperado.ciencias.all()}
    lista = list(Aviso.para(cooperado))
    for aviso in lista:
        aviso.ciencia = ciencias.get(aviso.pk)
    return render(request, 'atendimento/meus_avisos.html', {'avisos': lista})


@login_required
@require_POST
def dar_ciencia(request, aviso_id):
    cooperado = _cooperado_do_usuario(request)
    aviso = get_object_or_404(Aviso.para(cooperado), pk=aviso_id)
    try:
        servicos.registrar_ciencia(aviso, cooperado, request.user)
    except ValidationError as erro:
        _mensagens(request, erro)
    else:
        messages.success(request, f'Ciência registrada: {aviso}.')
    return redirect('portal' if request.POST.get('voltar') == 'portal' else 'meus_avisos')
