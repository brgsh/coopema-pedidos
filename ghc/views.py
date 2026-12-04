"""Telas do GHC (Django): painel do portal, conferência da AFM, configuração e comprovante de retenção."""
from datetime import date

from django import forms
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from financeiro.models import Conta
from fornecimentos.models import Comprador
from pedidos.models import Produto
from pedidos.perfis import pode, requer

from . import servicos
from .models import AFM, Comprovante, Configuracao, NotaPortal, Sincronizacao

AREA = {'area': 'fornecimentos'}


def _erros(request, erro):
    for m in getattr(erro, 'messages', [str(erro)]):
        messages.error(request, m)


def _gerir(request):
    if not pode(request.user, 'ghc.gerir'):
        raise Http404


@requer('ghc.ver')
def painel(request):
    if request.method == 'POST':
        _gerir(request)
        acao = request.POST.get('acao')
        try:
            if acao == 'atualizar':
                servicos.sincronizar_em_segundo_plano(request.user)
                messages.success(request, 'Lendo o portal do GHC. Leva alguns minutos; recarregue a página depois.')
            elif acao == 'conciliar':
                r = servicos.conciliar(request.user)
                messages.success(request, f'{r["ligadas"]} nota(s) ligada(s) às NF-e, {r["baixadas"]} baixa(s) dada(s).')
            elif acao == 'baixar':
                np = get_object_or_404(NotaPortal, pk=request.POST.get('nota') or 0)
                servicos.baixar(np, request.user)
                messages.success(request, f'Baixa dada na NF-e {np.nota.numero}.')
        except ValidationError as erro:
            _erros(request, erro)
        return redirect('ghc_painel')
    hoje = timezone.localdate()
    pend = servicos.pendencias(hoje)
    filtro = request.GET.get('ver', 'conferir')
    afms = AFM.objects.prefetch_related('itens')
    if filtro == 'conferir':
        afms = afms.filter(situacao=AFM.NOVA)
    contexto = {
        **AREA, 'pend': pend, 'filtro': filtro, 'afms': afms[:60], 'hoje': hoje,
        'andamento': servicos.em_andamento(),
        'a_pagar': NotaPortal.objects.filter(situacao=NotaPortal.A_PAGAR).select_related('nota').order_by('vencimento'),
        'pagas': NotaPortal.objects.filter(situacao=NotaPortal.PAGA).select_related('nota', 'nota__movimento')
                                    .order_by('-pagamento')[:40],
        'comprovantes': Comprovante.objects.all()[:12],
        'sincronizacoes': Sincronizacao.objects.all()[:8],
        'configurado': bool(getattr(settings, 'GHC_SENHA', '')),
        'config': Configuracao.atual(),
        'gerir': pode(request.user, 'ghc.gerir'),
    }
    return render(request, 'ghc/painel.html', contexto)


@requer('ghc.ver')
def afm(request, pk):
    afm = get_object_or_404(AFM, pk=pk)
    if request.method == 'POST':
        _gerir(request)
        acao = request.POST.get('acao')
        try:
            if acao == 'importar':
                semana = date.fromisoformat(request.POST.get('semana') or '')
                escolhas = {}
                for item in afm.itens.all():
                    valor = request.POST.get(f'produto_{item.pk}')
                    if valor:
                        escolhas[item.pk] = get_object_or_404(Produto, pk=valor)
                empenho = servicos.importar(afm, request.user, semana=semana, produtos=escolhas)
                messages.success(request, f'AFM {afm.numero} virou o empenho "{empenho.numero}" com entrega na semana de '
                                          f'{semana:%d/%m/%Y}. Agora é distribuir entre os cooperados.')
                return redirect('ghc_painel')
            if acao == 'ignorar':
                servicos.ignorar(afm, request.user, request.POST.get('motivo'))
                messages.success(request, f'AFM {afm.numero} ignorada.')
                return redirect('ghc_painel')
            if acao == 'reabrir':
                servicos.reabrir(afm, request.user)
                messages.success(request, f'AFM {afm.numero} voltou para conferência.')
        except ValueError:
            messages.error(request, 'Escolha a semana de entrega.')
        except ValidationError as erro:
            _erros(request, erro)
        return redirect('ghc_afm', pk=afm.pk)
    config = Configuracao.atual()
    return render(request, 'ghc/afm.html', {
        **AREA, 'afm': afm, 'linhas': servicos.conferencia(afm), 'semana': servicos.semana_sugerida(afm),
        'produtos': Produto.objects.filter(ativo=True), 'comprador': config.comprador_da_unidade(afm.unidade),
        'gerir': pode(request.user, 'ghc.gerir'),
        'distribuir': reverse('distribuir') if afm.empenho_id else '',
    })


class ConfiguracaoForm(forms.ModelForm):
    class Meta:
        model = Configuracao
        fields = ['comprador_hnsc', 'comprador_hcr', 'comprador_femina', 'comprador_bonsucesso', 'conta',
                  'baixa_automatica', 'desde']
        widgets = {'desde': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for campo in ('comprador_hnsc', 'comprador_hcr', 'comprador_femina', 'comprador_bonsucesso'):
            self.fields[campo].queryset = Comprador.objects.filter(ativo=True)
        self.fields['conta'].queryset = Conta.objects.filter(ativa=True)


@requer('ghc.ver')
def configuracao(request):
    config = Configuracao.atual()
    form = ConfiguracaoForm(request.POST or None, instance=config)
    if request.method == 'POST':
        _gerir(request)
        if form.is_valid():
            config = form.save(commit=False)
            config.responsavel = request.user
            config._history_user = request.user
            config.save()
            messages.success(request, 'Configuração do GHC salva. As baixas automáticas ficam em seu nome.')
            return redirect('ghc_painel')
    return render(request, 'ghc/configuracao.html', {
        **AREA, 'form': form, 'config': config, 'gerir': pode(request.user, 'ghc.gerir'),
        'configurado': bool(getattr(settings, 'GHC_SENHA', '')), 'cnpj': getattr(settings, 'GHC_CNPJ', ''),
    })


@requer('ghc.ver')
def comprovante(request, pk):
    c = get_object_or_404(Comprovante, pk=pk)
    return render(request, 'ghc/comprovante.html', {**AREA, 'c': c})
