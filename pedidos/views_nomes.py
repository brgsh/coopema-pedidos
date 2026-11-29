"""Correspondências "como o comprador escreve" → produto do sistema: ver, trocar e remover. Tela do Django."""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render

from recibos.models import NomeProduto, Rede

from . import nomes_produto as np
from .models import NomeProdutoComprador, Produto
from .perfis import requer


@requer('pedidos')
def nomes_produto(request):
    if request.method == 'POST':
        acao, g = request.POST.get('acao'), request.POST.get
        try:
            if acao == 'novo':
                produto = get_object_or_404(Produto, pk=g('produto'))
                origem = g('origem') or ''
                if origem.startswith('rede:'):
                    from recibos import smed_servicos as ss
                    ss.confirmar_produto(get_object_or_404(Rede, pk=origem[5:]), g('nome'), produto, request.user,
                                         trocar=True)
                elif origem in dict(NomeProdutoComprador.ORIGENS):
                    np.confirmar(origem, g('nome'), produto, request.user)
                else:
                    raise ValidationError('Escolha de onde vem o nome.')
                messages.success(request, f'"{g("nome")}" → {produto}.')
            elif acao in ('trocar', 'remover'):
                modelo = NomeProduto if g('tabela') == 'smed' else NomeProdutoComprador
                n = get_object_or_404(modelo, pk=g('id'))
                n._history_user = request.user
                if acao == 'remover':
                    n.delete()
                    messages.success(request, f'Correspondência "{n.nome}" removida: o nome volta a pedir confirmação.')
                else:
                    n.produto, n.confirmado_por = get_object_or_404(Produto, pk=g('produto')), request.user
                    n.save()
                    messages.success(request, f'"{n.nome}" agora é {n.produto}.')
            else:
                raise Http404
        except ValidationError as erro:
            for m in erro.messages:
                messages.error(request, m)
        return redirect('nomes_produto')
    teste = request.GET.get('teste', '').strip()
    resultado = np.identificar(teste) if teste else None
    return render(request, 'pedidos/nomes_produto.html', {
        'smed': NomeProduto.objects.select_related('rede', 'produto', 'confirmado_por').order_by('rede', 'nome'),
        'outros': NomeProdutoComprador.objects.select_related('produto', 'confirmado_por'),
        'origens': NomeProdutoComprador.ORIGENS, 'redes': Rede.objects.all(),
        'produtos': Produto.objects.order_by('nome'), 'teste': teste, 'resultado': resultado})
