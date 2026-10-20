"""Telas de cadastro do admin: clientes (com cotas e acesso), produtos e equipe."""

from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import servicos
from .forms import ClienteForm, EquipeForm, ProdutoForm
from .models import UNIDADES, Cliente, ClienteProduto, Produto
from .views import staff_required


# ─── Credenciais (mostradas uma única vez, depois de criar ou trocar a senha) ──

def _guardar_credenciais(request, *, nome, usuario, senha, telefone='', voltar, provisoria=False):
    request.session['credenciais'] = {
        'nome': nome, 'usuario': usuario, 'senha': senha, 'telefone': telefone, 'voltar': voltar,
        'provisoria': provisoria,
    }


@staff_required
def credenciais(request):
    dados = request.session.pop('credenciais', None)
    if not dados:
        return redirect('clientes_lista')
    endereco = request.build_absolute_uri(reverse('login'))
    texto = (
        f'Olá, {dados["nome"]}! Este é o seu acesso ao sistema de pedidos da COOPEMA.\n\n'
        f'Endereço: {endereco}\n'
        f'Usuário: {dados["usuario"]}\n'
        f'Senha: {dados["senha"]}\n\n'
        'Os pedidos são feitos de segunda-feira até quarta-feira às 22h, para entrega na segunda seguinte. '
        + ('No primeiro acesso, o sistema vai pedir para você criar uma senha nova.' if dados.get('provisoria')
           else 'Depois de entrar, você pode trocar a senha em "Minha senha".')
    )
    whatsapp = f'https://wa.me/{dados["telefone"]}?text={quote(texto)}' if dados['telefone'] else ''
    return render(request, 'pedidos/cadastros/credenciais.html', {**dados, 'texto': texto, 'whatsapp': whatsapp})


# ─── Clientes ────────────────────────────────────────────────────────────────

@staff_required
def clientes_lista(request):
    busca = request.GET.get('q', '').strip()
    situacao = request.GET.get('situacao', 'ativos')
    clientes = Cliente.objects.select_related('user').annotate(n_produtos=Count('contratos'))
    if busca:
        clientes = clientes.filter(
            Q(nome__icontains=busca) | Q(user__username__icontains=busca)
            | Q(telefone__icontains=busca) | Q(documento__icontains=busca)
        )
    if situacao == 'ativos':
        clientes = clientes.filter(user__is_active=True)
    elif situacao == 'bloqueados':
        clientes = clientes.filter(user__is_active=False)
    return render(request, 'pedidos/cadastros/clientes.html', {
        'clientes': clientes, 'busca': busca, 'situacao': situacao, 'aba': 'clientes',
    })


def _linhas_cotas(cliente, post=None):
    """Produtos ativos + os já vinculados (mesmo se desativados), com o que foi digitado."""
    contratos = {cp.produto_id: cp for cp in ClienteProduto.objects.filter(cliente=cliente)} if cliente else {}
    produtos = Produto.objects.filter(Q(ativo=True) | Q(pk__in=contratos.keys()))
    linhas = []
    for p in produtos:
        cp = contratos.get(p.pk)
        if post is not None:
            marcado = bool(post.get(f'ativo_{p.pk}'))
            quantidade = post.get(f'quantidade_{p.pk}', '')
            preco = post.get(f'preco_{p.pk}', '')
        else:
            marcado = cp is not None
            quantidade = cp.quantidade_total if cp else ''
            preco = cp.preco if cp else p.preco_padrao
        linhas.append({
            'produto': p, 'cp': cp, 'marcado': marcado, 'quantidade': quantidade, 'preco': preco,
            'consumido': cp.consumido() if cp else None,
        })
    return linhas


@staff_required
def cliente_form(request, cliente_id=None):
    cliente = get_object_or_404(Cliente.objects.select_related('user'), pk=cliente_id) if cliente_id else None
    form = ClienteForm(request.POST or None, instance=cliente,
                       initial={} if cliente else {'senha': servicos.gerar_senha()})
    linhas = _linhas_cotas(cliente, request.POST if request.method == 'POST' else None)

    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                salvo = form.save()
                servicos.atualizar_contratos(salvo, [{
                    'produto': l['produto'], 'ativo': l['marcado'],
                    'quantidade': str(l['quantidade']), 'preco': str(l['preco']),
                } for l in linhas])
        except ValidationError as erro:
            for texto in erro.messages:
                messages.error(request, texto)
        else:
            if cliente is None:
                _guardar_credenciais(
                    request, nome=salvo.nome, usuario=salvo.user.username, senha=form.cleaned_data['senha'],
                    telefone=salvo.whatsapp(), voltar=reverse('clientes_lista'), provisoria=True,
                )
                return redirect('credenciais')
            messages.success(request, f'Cadastro de {salvo} salvo.')
            return redirect('clientes_lista')

    return render(request, 'pedidos/cadastros/cliente_form.html', {
        'form': form, 'cliente': cliente, 'linhas': linhas, 'aba': 'clientes',
    })


@staff_required
@require_POST
def cliente_nova_senha(request, cliente_id):
    cliente = get_object_or_404(Cliente.objects.select_related('user'), pk=cliente_id)
    senha = servicos.gerar_senha()
    cliente.user.set_password(senha)
    cliente.user.save()
    cliente.trocar_senha = True
    cliente.save(update_fields=['trocar_senha'])
    _guardar_credenciais(
        request, nome=cliente.nome, usuario=cliente.user.username, senha=senha,
        telefone=cliente.whatsapp(), voltar=reverse('cliente_editar', args=[cliente.pk]), provisoria=True,
    )
    return redirect('credenciais')


@staff_required
@require_POST
def cliente_acesso(request, cliente_id):
    cliente = get_object_or_404(Cliente.objects.select_related('user'), pk=cliente_id)
    cliente.user.is_active = not cliente.user.is_active
    cliente.user.save()
    if cliente.user.is_active:
        messages.success(request, f'Acesso de {cliente} liberado.')
    else:
        messages.success(request, f'Acesso de {cliente} bloqueado. Os pedidos e o histórico continuam guardados.')
    return redirect('cliente_editar', cliente_id=cliente.pk)


# ─── Produtos ────────────────────────────────────────────────────────────────

@staff_required
def produtos_lista(request):
    busca = request.GET.get('q', '').strip()
    situacao = request.GET.get('situacao', 'ativos')
    produtos = Produto.objects.annotate(n_clientes=Count('contratos'))
    if busca:
        produtos = produtos.filter(nome__icontains=busca)
    if situacao == 'ativos':
        produtos = produtos.filter(ativo=True)
    elif situacao == 'inativos':
        produtos = produtos.filter(ativo=False)
    return render(request, 'pedidos/cadastros/produtos.html', {
        'produtos': produtos, 'busca': busca, 'situacao': situacao, 'aba': 'produtos',
    })


@staff_required
def produto_form(request, produto_id=None):
    produto = get_object_or_404(Produto, pk=produto_id) if produto_id else None
    form = ProdutoForm(request.POST or None, instance=produto)
    if request.method == 'POST' and form.is_valid():
        salvo = form.save()
        messages.success(request, f'Produto "{salvo}" salvo.')
        if request.POST.get('outro'):
            return redirect('produto_novo')
        return redirect('produtos_lista')
    return render(request, 'pedidos/cadastros/produto_form.html', {
        'form': form, 'produto': produto, 'unidades': UNIDADES, 'aba': 'produtos',
    })


# ─── Equipe (administradores) ────────────────────────────────────────────────

@staff_required
def equipe_lista(request):
    equipe = User.objects.filter(is_staff=True).order_by('-is_active', 'first_name', 'username')
    return render(request, 'pedidos/cadastros/equipe.html', {'equipe': equipe, 'aba': 'equipe'})


@staff_required
def equipe_form(request, user_id=None):
    membro = get_object_or_404(User, pk=user_id, is_staff=True) if user_id else None
    form = EquipeForm(request.POST or None, instance=membro,
                      initial={} if membro else {'senha': servicos.gerar_senha()})
    if request.method == 'POST' and form.is_valid():
        salvo = form.save()
        if membro is None:
            _guardar_credenciais(
                request, nome=salvo.get_full_name() or salvo.username, usuario=salvo.username,
                senha=form.cleaned_data['senha'], voltar=reverse('equipe_lista'),
            )
            return redirect('credenciais')
        messages.success(request, f'Cadastro de {salvo.get_full_name() or salvo.username} salvo.')
        return redirect('equipe_lista')
    return render(request, 'pedidos/cadastros/equipe_form.html', {'form': form, 'membro': membro, 'aba': 'equipe'})


@staff_required
@require_POST
def equipe_nova_senha(request, user_id):
    membro = get_object_or_404(User, pk=user_id, is_staff=True)
    senha = servicos.gerar_senha()
    membro.set_password(senha)
    membro.save()
    _guardar_credenciais(
        request, nome=membro.get_full_name() or membro.username, usuario=membro.username,
        senha=senha, voltar=reverse('equipe_editar', args=[membro.pk]),
    )
    return redirect('credenciais')


@staff_required
@require_POST
def equipe_acesso(request, user_id):
    membro = get_object_or_404(User, pk=user_id, is_staff=True)
    if membro == request.user:
        messages.error(request, 'Você não pode bloquear o próprio acesso.')
    else:
        membro.is_active = not membro.is_active
        membro.save()
        estado = 'liberado' if membro.is_active else 'bloqueado'
        messages.success(request, f'Acesso de {membro.get_full_name() or membro.username} {estado}.')
    return redirect('equipe_editar', user_id=membro.pk)
