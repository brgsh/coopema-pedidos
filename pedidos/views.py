from datetime import date

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Sum
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import prazo, servicos
from .auditoria import descrever, eventos_recentes
from .forms import AFForm
from .models import Cliente, Contrato, ItemPedido, Pedido
from .guias import gerar_guias_pdf
from .middleware import cadastro_com_senha
from .perfis import pode, requer
from .recibo import gerar_recibo_pdf
from .relatorios import gerar_relatorio_xlsx

XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
# Telas dos pedidos dos colégios e dos cadastros: equipe, menos o operador de máquinas.
staff_required = requer('pedidos')


def _cliente_do_usuario(request):
    try:
        return request.user.cliente
    except Cliente.DoesNotExist:
        raise Http404('Usuário sem cadastro de cliente.')


def _mensagens_de_erro(request, erro):
    for texto in erro.messages:
        messages.error(request, texto)


# ─── Autenticação e conta ────────────────────────────────────────────────────

class LoginView(auth_views.LoginView):
    template_name = 'pedidos/login.html'
    redirect_authenticated_user = True


@require_POST
def logout_view(request):
    logout(request)
    return redirect('login')


class TrocarSenhaView(auth_views.PasswordChangeView):
    template_name = 'pedidos/trocar_senha.html'
    success_url = reverse_lazy('inicio')

    def form_valid(self, form):
        resposta = super().form_valid(form)
        cadastro = cadastro_com_senha(self.request.user)
        if cadastro is not None and cadastro.trocar_senha:
            cadastro.trocar_senha = False
            cadastro.save(update_fields=['trocar_senha'])
        messages.success(self.request, 'Senha alterada.')
        return resposta

    def get_context_data(self, **kwargs):
        cadastro = cadastro_com_senha(self.request.user)
        return super().get_context_data(obrigatoria=bool(cadastro and cadastro.trocar_senha), **kwargs)


@login_required
def inicio(request):
    if request.user.is_staff:
        if pode(request.user, 'pedidos'):
            return redirect('admin_painel')
        if pode(request.user, 'gerencial.ver'):
            return redirect('visao_geral')
        if pode(request.user, 'financeiro.ver'):
            return redirect('financeiro')
        return redirect('trator' if pode(request.user, 'trator.ver') else 'caderno')
    if hasattr(request.user, 'cooperado'):
        return redirect('portal')
    if hasattr(request.user, 'entregador'):
        return redirect('entregas_inicio')
    return redirect('painel')


# ─── Formulário de pedido (cliente e admin) ──────────────────────────────────

def _linhas_do_formulario(cotas, pedido):
    """Uma linha por cota (produto ativo), com saldo e a quantidade já pedida."""
    pedidas = {i.produto_id: i.quantidade for i in pedido.itens.all()} if pedido else {}
    linhas = []
    for cp in cotas:
        ja_pedida = pedidas.get(cp.produto_id)
        consumido = cp.consumido()
        linhas.append({
            'cp': cp,
            'consumido': consumido,
            'saldo': cp.quantidade_total - consumido,
            'disponivel': cp.quantidade_total - consumido + (ja_pedida or 0),
            'ja_pedida': ja_pedida,
        })
    return linhas


def _formulario_pedido(request, cliente, *, como_admin):
    pedido = servicos.pedido_da_semana(cliente)
    info = prazo.info_prazo()
    pode_enviar = como_admin or info['aberto']
    contrato, cotas = servicos.cotas_da_entrega(cliente, info['entrega'])

    if request.method == 'POST':
        if not pode_enviar:
            messages.error(request, 'O prazo para pedidos desta semana está encerrado.')
            return redirect(request.path)
        af = AFForm(request.POST, request.FILES, instance=pedido)
        if not af.is_valid():
            for erros in af.errors.values():
                for texto in erros:
                    messages.error(request, texto)
            return redirect(request.path)
        try:
            quantidades = {
                cp.produto_id: servicos.ler_quantidade(request.POST.get(f'quantidade_{cp.produto_id}'))
                for cp in cotas
            }
            pedido, criado = servicos.salvar_pedido(cliente, quantidades, ignorar_prazo=como_admin)
        except ValidationError as erro:
            _mensagens_de_erro(request, erro)
            return redirect(request.path)
        if af.cleaned_data.get('af_numero') or af.cleaned_data.get('af_arquivo'):
            pedido.af_numero = af.cleaned_data['af_numero'] or pedido.af_numero
            if af.cleaned_data.get('af_arquivo'):
                pedido.af_arquivo = af.cleaned_data['af_arquivo']
            pedido.save()
        acao = 'registrado' if criado else 'alterado'
        messages.success(request, f'Pedido #{pedido.pk:04d} {acao}. Entrega em {pedido.data_entrega:%d/%m/%Y}.')
        if como_admin:
            return redirect('admin_pedidos_cliente', cliente_id=cliente.pk)
        return redirect('historico')

    return render(request, 'pedidos/pedido.html', {
        'cliente': cliente,
        'pedido': pedido,
        'contrato': contrato,
        'linhas': _linhas_do_formulario(cotas, pedido),
        'prazo': info,
        'pode_enviar': pode_enviar,
        'como_admin': como_admin,
        'email_contato': settings.EMAIL_CONTATO_PEDIDOS,
        'ocorrencias_pendentes': __import__('entregas.servicos', fromlist=['x']).pendentes_de_ciencia(cliente).count(),
    })


@login_required
def painel(request):
    if request.user.is_staff and not hasattr(request.user, 'cliente'):
        return redirect('inicio')
    if hasattr(request.user, 'cooperado'):
        return redirect('portal')
    if hasattr(request.user, 'entregador'):
        return redirect('entregas_inicio')
    return _formulario_pedido(request, _cliente_do_usuario(request), como_admin=False)


@staff_required
def admin_novo_pedido(request, cliente_id):
    cliente = get_object_or_404(Cliente, pk=cliente_id)
    return _formulario_pedido(request, cliente, como_admin=True)


# ─── Histórico e cancelamento ────────────────────────────────────────────────

@login_required
def historico(request):
    cliente = _cliente_do_usuario(request)
    pedidos = Pedido.objects.filter(cliente=cliente).prefetch_related('itens__produto')
    for p in pedidos:
        p.pode_mexer = servicos.cliente_pode_mexer(p)
    return render(request, 'pedidos/historico.html', {'pedidos': pedidos})


def _tela_cancelamento(request, pedido, destino):
    if request.method == 'POST':
        try:
            servicos.cancelar_pedido(pedido, request.POST.get('motivo'), request.user)
        except ValidationError as erro:
            _mensagens_de_erro(request, erro)
            return render(request, 'pedidos/cancelar.html', {
                'pedido': pedido, 'voltar': destino, 'motivo': request.POST.get('motivo', ''),
            })
        messages.success(request, f'Pedido #{pedido.pk:04d} cancelado. O saldo foi devolvido.')
        return redirect(destino)
    return render(request, 'pedidos/cancelar.html', {'pedido': pedido, 'voltar': destino})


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
    return _tela_cancelamento(request, pedido, reverse('historico'))


@staff_required
def admin_cancelar_pedido(request, pedido_id):
    pedido = get_object_or_404(Pedido, pk=pedido_id, status=Pedido.ATIVO)
    return _tela_cancelamento(request, pedido, reverse('admin_pedidos_cliente', args=[pedido.cliente_id]))


@login_required
def recibo_pdf(request, pedido_id):
    if pode(request.user, 'pedidos'):
        pedido = get_object_or_404(Pedido, pk=pedido_id)
    else:
        pedido = get_object_or_404(Pedido, pk=pedido_id, cliente=_cliente_do_usuario(request))
    resposta = HttpResponse(gerar_recibo_pdf(pedido), content_type='application/pdf')
    resposta['Content-Disposition'] = f'inline; filename="recibo_pedido_{pedido.pk:04d}.pdf"'
    return resposta


# ─── Painel do admin ─────────────────────────────────────────────────────────

SUBTOTAL = ExpressionWrapper(F('quantidade') * F('preco'), output_field=DecimalField(max_digits=14, decimal_places=2))


@staff_required
def admin_painel(request):
    info = prazo.info_prazo()
    da_semana = Pedido.objects.filter(data_entrega=info['entrega'], status=Pedido.ATIVO)

    separar = (
        ItemPedido.objects.filter(pedido__in=da_semana)
        .values('produto__nome', 'produto__unidade')
        .annotate(qtd_total=Sum('quantidade'), valor=Sum(SUBTOTAL), clientes=Count('pedido__cliente', distinct=True))
        .order_by('produto__nome')
    )
    pedidos_semana = da_semana.select_related('cliente').prefetch_related('itens').order_by('cliente__nome')
    sem_pedido = (
        Cliente.objects.filter(
            user__is_active=True,
            cotas__contrato__inicio__lte=info['entrega'], cotas__contrato__fim__gte=info['entrega'],
        )
        .exclude(pedidos__in=da_semana).distinct()
    )

    return render(request, 'pedidos/admin_painel.html', {
        'prazo': info,
        'separar': separar,
        'total_semana': sum((s['valor'] for s in separar), 0),
        'pedidos_semana': pedidos_semana,
        'sem_pedido': sem_pedido,
    })


@staff_required
def admin_pedidos_cliente(request, cliente_id):
    cliente = get_object_or_404(Cliente, pk=cliente_id)
    pedidos = Pedido.objects.filter(cliente=cliente).prefetch_related('itens__produto').select_related('cancelado_por')
    return render(request, 'pedidos/admin_pedidos_cliente.html', {'cliente': cliente, 'pedidos': pedidos})


@requer('auditoria')
def auditoria(request):
    from .views_auditoria import lista
    return lista(request)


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


# ─── Guias de entrega ────────────────────────────────────────────────────────

def _pdf(conteudo, nome):
    resposta = HttpResponse(conteudo, content_type='application/pdf')
    resposta['Content-Disposition'] = f'inline; filename="{nome}"'
    return resposta


@staff_required
def guias_entrega(request):
    try:
        entrega = date.fromisoformat(request.GET['entrega']) if request.GET.get('entrega') else prazo.entrega_atual()
    except ValueError:
        raise Http404
    vias = 2 if request.GET.get('vias') == '2' else 1
    pedidos = (Pedido.objects.filter(data_entrega=entrega, status=Pedido.ATIVO)
               .select_related('cliente').order_by('cliente__nome'))
    return _pdf(gerar_guias_pdf(pedidos, vias), f'guias_entrega_{entrega:%Y%m%d}.pdf')


@staff_required
def guia_pedido(request, pedido_id):
    pedido = get_object_or_404(Pedido.objects.select_related('cliente'), pk=pedido_id)
    vias = 2 if request.GET.get('vias') == '2' else 1
    return _pdf(gerar_guias_pdf([pedido], vias), f'guia_pedido_{pedido.pk:04d}.pdf')


# ─── Arquivos (contrato assinado e AF) ───────────────────────────────────────
# Não ficam em pasta pública: só a COOPEMA e o próprio colégio conseguem abrir.

def _pode_ver(user, cliente):
    return pode(user, 'pedidos') or getattr(user, 'cliente', None) == cliente


def _arquivo(campo, nome):
    if not campo:
        raise Http404
    try:
        arquivo = campo.open('rb')
    except FileNotFoundError:
        raise Http404
    extensao = campo.name.rsplit('.', 1)[-1].lower()
    return FileResponse(arquivo, filename=f'{nome}.{extensao}', as_attachment=False)


@login_required
def contrato_arquivo(request, contrato_id):
    contrato = get_object_or_404(Contrato, pk=contrato_id)
    if not _pode_ver(request.user, contrato.cliente):
        raise Http404
    return _arquivo(contrato.arquivo, f'contrato_{contrato.numero or contrato.pk}'.replace('/', '-'))


@login_required
def af_arquivo(request, pedido_id):
    pedido = get_object_or_404(Pedido, pk=pedido_id)
    if not _pode_ver(request.user, pedido.cliente):
        raise Http404
    return _arquivo(pedido.af_arquivo, f'AF_pedido_{pedido.pk:04d}')


@login_required
@require_POST
def pedido_af(request, pedido_id):
    """Anexa ou troca a AF de um pedido ativo (colégio dono ou COOPEMA)."""
    pedido = get_object_or_404(Pedido, pk=pedido_id, status=Pedido.ATIVO)
    if not _pode_ver(request.user, pedido.cliente):
        raise Http404
    form = AFForm(request.POST, request.FILES, instance=pedido)
    if form.is_valid():
        form.save()
        messages.success(request, f'AF do pedido #{pedido.pk:04d} salva.')
    else:
        for erros in form.errors.values():
            for texto in erros:
                messages.error(request, texto)
    if request.user.is_staff:
        return redirect('admin_pedidos_cliente', cliente_id=pedido.cliente_id)
    return redirect('historico')
