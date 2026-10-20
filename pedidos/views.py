from datetime import date

from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import prazo, servicos
from .auditoria import descrever, eventos_recentes
from .models import Cliente, ClienteProduto, Pedido, Produto
from .recibo import gerar_recibo_pdf
from .relatorios import gerar_relatorio_xlsx

XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
staff_required = staff_member_required(login_url='login')


def _cliente_do_usuario(request):
    try:
        return request.user.cliente
    except Cliente.DoesNotExist:
        raise Http404('Usuário sem cadastro de cliente.')


def _mensagens_de_erro(request, erro):
    for texto in erro.messages:
        messages.error(request, texto)


# ─── Autenticação ────────────────────────────────────────────────────────────

class LoginView(auth_views.LoginView):
    template_name = 'pedidos/login.html'
    redirect_authenticated_user = True


@require_POST
def logout_view(request):
    auth_views.logout(request)
    return redirect('login')


@login_required
def inicio(request):
    if request.user.is_staff:
        return redirect('admin_painel')
    return redirect('painel')


# ─── Formulário de pedido (cliente e admin) ──────────────────────────────────

def _linhas_do_formulario(cliente, pedido):
    """Uma linha por produto contratado, com saldo e a quantidade já pedida (se houver)."""
    pedidas = {i.produto_id: i.quantidade for i in pedido.itens.all()} if pedido else {}
    linhas = []
    for cp in ClienteProduto.objects.filter(cliente=cliente).select_related('produto'):
        ja_pedida = pedidas.get(cp.produto_id)
        consumido = cp.consumido()
        disponivel = cp.quantidade_total - consumido + (ja_pedida or 0)
        linhas.append({
            'cp': cp,
            'consumido': consumido,
            'saldo': cp.quantidade_total - consumido,
            'disponivel': disponivel,
            'ja_pedida': ja_pedida,
        })
    return linhas


def _formulario_pedido(request, cliente, *, como_admin):
    pedido = servicos.pedido_da_semana(cliente)
    info = prazo.info_prazo()
    pode_enviar = como_admin or info['aberto']

    if request.method == 'POST':
        if not pode_enviar:
            messages.error(request, 'O prazo para pedidos desta semana está encerrado.')
            return redirect(request.path)
        try:
            quantidades = {
                cp.produto_id: servicos.ler_quantidade(request.POST.get(f'quantidade_{cp.produto_id}'))
                for cp in ClienteProduto.objects.filter(cliente=cliente)
            }
            pedido, criado = servicos.salvar_pedido(cliente, quantidades, ignorar_prazo=como_admin)
        except ValidationError as erro:
            _mensagens_de_erro(request, erro)
            return redirect(request.path)
        acao = 'registrado' if criado else 'alterado'
        messages.success(request, f'Pedido #{pedido.pk:04d} {acao}. Entrega em {pedido.data_entrega:%d/%m/%Y}.')
        if como_admin:
            return redirect('admin_pedidos_cliente', cliente_id=cliente.pk)
        return redirect('historico')

    return render(request, 'pedidos/pedido.html', {
        'cliente': cliente,
        'pedido': pedido,
        'linhas': _linhas_do_formulario(cliente, pedido),
        'prazo': info,
        'pode_enviar': pode_enviar,
        'como_admin': como_admin,
        'email_contato': settings.EMAIL_CONTATO_PEDIDOS,
    })


@login_required
def painel(request):
    if request.user.is_staff and not hasattr(request.user, 'cliente'):
        return redirect('admin_painel')
    return _formulario_pedido(request, _cliente_do_usuario(request), como_admin=False)


@staff_required
def admin_novo_pedido(request, cliente_id):
    cliente = get_object_or_404(Cliente, pk=cliente_id)
    return _formulario_pedido(request, cliente, como_admin=True)


# ─── Histórico e cancelamento (cliente) ──────────────────────────────────────

@login_required
def historico(request):
    cliente = _cliente_do_usuario(request)
    pedidos = Pedido.objects.filter(cliente=cliente).prefetch_related('itens__produto')
    for p in pedidos:
        p.pode_mexer = servicos.cliente_pode_mexer(p)
    return render(request, 'pedidos/historico.html', {'pedidos': pedidos})


def _tela_cancelamento(request, pedido, voltar, depois):
    if request.method == 'POST':
        try:
            servicos.cancelar_pedido(pedido, request.POST.get('motivo'), request.user)
        except ValidationError as erro:
            _mensagens_de_erro(request, erro)
            return render(request, 'pedidos/cancelar.html', {
                'pedido': pedido, 'voltar': voltar, 'motivo': request.POST.get('motivo', ''),
            })
        messages.success(request, f'Pedido #{pedido.pk:04d} cancelado. O saldo foi devolvido.')
        return redirect(depois)
    return render(request, 'pedidos/cancelar.html', {'pedido': pedido, 'voltar': voltar})


@login_required
def cancelar_pedido(request, pedido_id):
    cliente = _cliente_do_usuario(request)
    pedido = get_object_or_404(Pedido, pk=pedido_id, cliente=cliente, status=Pedido.ATIVO)
    if not servicos.cliente_pode_mexer(pedido):
        messages.error(
            request,
            'Este pedido não pode mais ser cancelado pelo sistema. '
            f'Entre em contato pelo e-mail {settings.EMAIL_CONTATO_PEDIDOS} com o assunto PEDIDOS.',
        )
        return redirect('historico')
    destino = reverse('historico')
    return _tela_cancelamento(request, pedido, voltar=destino, depois=destino)


@staff_required
def admin_cancelar_pedido(request, pedido_id):
    pedido = get_object_or_404(Pedido, pk=pedido_id, status=Pedido.ATIVO)
    destino = reverse('admin_pedidos_cliente', args=[pedido.cliente_id])
    return _tela_cancelamento(request, pedido, voltar=destino, depois=destino)


@login_required
def recibo_pdf(request, pedido_id):
    if request.user.is_staff:
        pedido = get_object_or_404(Pedido, pk=pedido_id)
    else:
        pedido = get_object_or_404(Pedido, pk=pedido_id, cliente=_cliente_do_usuario(request))
    resposta = HttpResponse(gerar_recibo_pdf(pedido), content_type='application/pdf')
    resposta['Content-Disposition'] = f'inline; filename="recibo_pedido_{pedido.pk:04d}.pdf"'
    return resposta


# ─── Administração ───────────────────────────────────────────────────────────

@staff_required
def admin_painel(request):
    info = prazo.info_prazo()
    da_semana = Pedido.objects.filter(data_entrega=info['entrega'], status=Pedido.ATIVO)
    return render(request, 'pedidos/admin_painel.html', {
        'prazo': info,
        'total_clientes': Cliente.objects.count(),
        'total_produtos': Produto.objects.count(),
        'pedidos_semana': da_semana.count(),
        'clientes_sem_pedido': Cliente.objects.exclude(pedidos__in=da_semana).count(),
        'pedidos_recentes': Pedido.objects.select_related('cliente__user').prefetch_related('itens')[:15],
    })


@staff_required
def listar_clientes(request):
    clientes = Cliente.objects.select_related('user').prefetch_related('contratos')
    return render(request, 'pedidos/clientes.html', {'clientes': clientes})


@staff_required
def gerenciar_produtos_cliente(request, cliente_id):
    cliente = get_object_or_404(Cliente, pk=cliente_id)
    produtos = list(Produto.objects.all())

    if request.method == 'POST':
        linhas = [{
            'produto': p,
            'ativo': bool(request.POST.get(f'ativo_{p.pk}')),
            'quantidade': request.POST.get(f'quantidade_{p.pk}', ''),
            'preco': request.POST.get(f'preco_{p.pk}', ''),
        } for p in produtos]
        try:
            alterados = servicos.atualizar_contratos(cliente, linhas)
        except ValidationError as erro:
            _mensagens_de_erro(request, erro)
            return redirect('gerenciar_produtos_cliente', cliente_id=cliente.pk)
        messages.success(request, f'Produtos de {cliente} salvos ({alterados} alteração(ões)).')
        return redirect('listar_clientes')

    contratos = {cp.produto_id: cp for cp in ClienteProduto.objects.filter(cliente=cliente)}
    linhas = []
    for p in produtos:
        cp = contratos.get(p.pk)
        linhas.append({
            'produto': p,
            'cp': cp,
            'consumido': cp.consumido() if cp else None,
            'saldo': cp.saldo() if cp else None,
        })
    return render(request, 'pedidos/gerenciar_produtos_cliente.html', {'cliente': cliente, 'linhas': linhas})


@staff_required
def admin_pedidos_cliente(request, cliente_id):
    cliente = get_object_or_404(Cliente, pk=cliente_id)
    pedidos = Pedido.objects.filter(cliente=cliente).prefetch_related('itens__produto')
    return render(request, 'pedidos/admin_pedidos_cliente.html', {'cliente': cliente, 'pedidos': pedidos})


@staff_required
def auditoria(request):
    pagina = Paginator(eventos_recentes(), 50).get_page(request.GET.get('pagina'))
    eventos = [descrever(r) for r in pagina]
    return render(request, 'pedidos/auditoria.html', {'pagina': pagina, 'eventos': eventos})


# ─── Relatórios ──────────────────────────────────────────────────────────────

def _xlsx(conteudo, nome):
    resposta = HttpResponse(conteudo, content_type=XLSX)
    resposta['Content-Disposition'] = f'attachment; filename="{nome}"'
    return resposta


@staff_required
def relatorio_geral_xlsx(request):
    pedidos = Pedido.objects.all()
    titulo = 'Relatório geral de pedidos'
    entrega = request.GET.get('entrega')
    if entrega:
        try:
            entrega = date.fromisoformat(entrega)
        except ValueError:
            raise Http404
        pedidos = pedidos.filter(data_entrega=entrega)
        titulo = f'Pedidos para entrega em {entrega:%d/%m/%Y}'
    carimbo = timezone.localtime().strftime('%Y%m%d_%H%M')
    return _xlsx(gerar_relatorio_xlsx(pedidos, titulo), f'relatorio_geral_{carimbo}.xlsx')


@staff_required
def relatorio_cliente_xlsx(request, cliente_id):
    cliente = get_object_or_404(Cliente, pk=cliente_id)
    carimbo = timezone.localtime().strftime('%Y%m%d_%H%M')
    conteudo = gerar_relatorio_xlsx(Pedido.objects.filter(cliente=cliente), f'Pedidos — {cliente}')
    return _xlsx(conteudo, f'relatorio_{cliente.user.username}_{carimbo}.xlsx')
