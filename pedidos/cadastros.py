"""Telas de cadastro do admin: clientes (com cotas e acesso), produtos e equipe."""

from decimal import Decimal
from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import planilha_cotas, servicos
from .forms import ClienteForm, ContratoForm, EquipeForm, ProdutoForm
from .models import UNIDADES, Cliente, ClienteProduto, Contrato, Produto
from .views import XLSX, staff_required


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
    hoje = timezone.localdate()
    vigentes = Q(cotas__contrato__inicio__lte=hoje, cotas__contrato__fim__gte=hoje)
    clientes = Cliente.objects.select_related('user').annotate(n_produtos=Count('cotas', filter=vigentes))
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


def _contrato_padrao(cliente):
    """Contrato mostrado no cadastro do cliente: o vigente dele, senão o vigente geral, senão o mais recente."""
    hoje = timezone.localdate()
    if cliente is not None:
        do_cliente = Contrato.do_cliente(cliente, hoje)
        if do_cliente:
            return do_cliente
    return Contrato.objects.filter(inicio__lte=hoje, fim__gte=hoje).first() or Contrato.objects.first()


def _linhas_cotas(contrato, cliente, post=None):
    """Produtos ativos + os já vinculados (mesmo se desativados), com o que foi digitado."""
    cotas = {}
    if cliente is not None and contrato is not None:
        cotas = {cp.produto_id: cp for cp in
                 ClienteProduto.objects.filter(contrato=contrato, cliente=cliente).select_related('contrato')}
    produtos = Produto.objects.filter(Q(ativo=True) | Q(pk__in=cotas.keys()))
    linhas = []
    for p in produtos:
        cp = cotas.get(p.pk)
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
    contratos = Contrato.objects.all()
    escolhido = request.POST.get('contrato') or request.GET.get('contrato')
    contrato = contratos.filter(pk=escolhido).first() if escolhido and escolhido.isdigit() else _contrato_padrao(cliente)
    linhas = _linhas_cotas(contrato, cliente, request.POST if request.method == 'POST' else None)

    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                salvo = form.save()
                if contrato is not None:
                    servicos.atualizar_cotas(contrato, salvo, [{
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
        'contrato': contrato, 'contratos': contratos,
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
    produtos = Produto.objects.annotate(n_clientes=Count('cotas__cliente', distinct=True))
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


# ─── Contratos ───────────────────────────────────────────────────────────────

@staff_required
def contratos_lista(request):
    contratos = Contrato.objects.annotate(
        n_clientes=Count('cotas__cliente', distinct=True), n_cotas=Count('cotas'),
    )
    return render(request, 'pedidos/cadastros/contratos.html', {'contratos': contratos, 'aba': 'contratos'})


@staff_required
def contrato_form(request, contrato_id=None):
    contrato = get_object_or_404(Contrato, pk=contrato_id) if contrato_id else None
    form = ContratoForm(request.POST or None, instance=contrato)
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                salvo = form.save()
                # Mudou as datas? Nenhum cliente pode ficar com dois contratos no mesmo período.
                for cliente in Cliente.objects.filter(cotas__contrato=salvo).distinct():
                    servicos.verificar_sobreposicao(salvo, cliente)
                origem = form.cleaned_data.get('copiar_de')
                copiadas = servicos.copiar_cotas(origem, salvo) if origem else 0
        except ValidationError as erro:
            for texto in erro.messages:
                messages.error(request, texto)
        else:
            extra = f' {copiadas} cotas copiadas de "{origem}".' if copiadas else ''
            messages.success(request, f'Contrato "{salvo}" salvo.{extra}')
            return redirect('contrato_detalhe', contrato_id=salvo.pk)
    return render(request, 'pedidos/cadastros/contrato_form.html', {
        'form': form, 'contrato': contrato, 'aba': 'contratos',
    })


@staff_required
def contrato_detalhe(request, contrato_id):
    contrato = get_object_or_404(Contrato, pk=contrato_id)
    cotas = list(ClienteProduto.objects.filter(contrato=contrato).select_related('produto', 'contrato'))
    resumo = {}
    for cp in cotas:
        r = resumo.setdefault(cp.produto_id, {
            'produto': cp.produto, 'contratado': Decimal('0'), 'pedido': Decimal('0'),
            'valor': Decimal('0'), 'clientes': 0, 'precos': set(),
        })
        consumido = cp.consumido()
        r['contratado'] += cp.quantidade_total
        r['pedido'] += consumido
        r['valor'] += cp.quantidade_total * cp.preco
        r['clientes'] += 1
        r['precos'].add(cp.preco)
    linhas = sorted(resumo.values(), key=lambda r: r['produto'].nome)
    for r in linhas:
        r['saldo'] = r['contratado'] - r['pedido']
        r['percentual'] = round(r['pedido'] * 100 / r['contratado']) if r['contratado'] else 0
        r['preco'] = next(iter(r['precos'])) if len(r['precos']) == 1 else None
    return render(request, 'pedidos/cadastros/contrato_detalhe.html', {
        'contrato': contrato, 'linhas': linhas, 'aba': 'contratos',
        'n_clientes': len({cp.cliente_id for cp in cotas}),
        'valor_total': sum((r['valor'] for r in linhas), Decimal('0')),
    })


@staff_required
@require_POST
def contrato_precos(request, contrato_id):
    contrato = get_object_or_404(Contrato, pk=contrato_id)
    precos, erros = {}, []
    for chave, valor in request.POST.items():
        if not chave.startswith('preco_') or not valor.strip():
            continue
        try:
            precos[int(chave[6:])] = servicos.ler_quantidade(valor)
        except (ValueError, ValidationError):
            erros.append(f'Preço inválido: {valor}')
    if erros:
        for texto in erros:
            messages.error(request, texto)
    else:
        alteradas = servicos.aplicar_precos(contrato, precos)
        messages.success(request, f'Preços aplicados: {alteradas} cota(s) alterada(s). Valem para os próximos pedidos.')
    return redirect('contrato_detalhe', contrato_id=contrato.pk)


@staff_required
def contrato_planilha(request, contrato_id):
    contrato = get_object_or_404(Contrato, pk=contrato_id)
    resposta = HttpResponse(planilha_cotas.gerar_planilha(contrato), content_type=XLSX)
    nome = f'cotas_{contrato.pk}_{timezone.localtime():%Y%m%d_%H%M}.xlsx'
    resposta['Content-Disposition'] = f'attachment; filename="{nome}"'
    return resposta


@staff_required
@require_POST
def contrato_importar(request, contrato_id):
    contrato = get_object_or_404(Contrato, pk=contrato_id)
    arquivo = request.FILES.get('planilha')
    if not arquivo:
        messages.error(request, 'Escolha o arquivo da planilha.')
        return redirect('contrato_detalhe', contrato_id=contrato.pk)
    try:
        criadas, alteradas, removidas = planilha_cotas.importar_planilha(contrato, arquivo)
    except ValidationError as erro:
        messages.error(request, 'A planilha não foi aplicada (nada foi alterado). Corrija e envie de novo:')
        for texto in erro.messages[:30]:
            messages.error(request, texto)
    else:
        messages.success(request, f'Planilha aplicada: {criadas} cota(s) nova(s), {alteradas} alterada(s), '
                                  f'{removidas} retirada(s).')
    return redirect('contrato_detalhe', contrato_id=contrato.pk)
