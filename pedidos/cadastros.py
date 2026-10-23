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
from .forms import ChamadaForm, ClienteForm, ContratoForm, EquipeForm, ProdutoForm
from .models import UNIDADES, Chamada, Cliente, ClienteProduto, Contrato, Produto
from .perfis import requer
from .views import XLSX, staff_required


# ─── Credenciais (mostradas uma única vez, depois de criar ou trocar a senha) ──

def guardar_credenciais(request, *, nome, usuario, senha, telefone='', voltar, provisoria=False, portal=False):
    """`portal=True`: o acesso é de um cooperado (muda o texto da mensagem pronta)."""
    request.session['credenciais'] = {
        'nome': nome, 'usuario': usuario, 'senha': senha, 'telefone': telefone, 'voltar': voltar,
        'provisoria': provisoria, 'portal': portal,
    }


@staff_required
def credenciais(request):
    dados = request.session.pop('credenciais', None)
    if not dados:
        return redirect('clientes_lista')
    endereco = request.build_absolute_uri(reverse('login'))
    if dados.get('portal'):
        sistema = 'Portal do Cooperado da COOPEMA'
        uso = 'No portal você confere o seu cadastro, a sua unidade produtiva e os seus documentos. '
    else:
        sistema = 'sistema de pedidos da COOPEMA'
        uso = 'Os pedidos são feitos de segunda-feira até quarta-feira às 22h, para entrega na segunda seguinte. '
    texto = (
        f'Olá, {dados["nome"]}! Este é o seu acesso ao {sistema}.\n\n'
        f'Endereço: {endereco}\n'
        f'Usuário: {dados["usuario"]}\n'
        f'Senha: {dados["senha"]}\n\n'
        + uso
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


def _linhas_cotas(contrato, post=None):
    """Produtos ativos + os já vinculados ao contrato (mesmo se desativados), com o que foi digitado."""
    cotas = {}
    if contrato is not None and contrato.pk:
        cotas = {cp.produto_id: cp for cp in ClienteProduto.objects.filter(contrato=contrato).select_related('contrato')}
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


def _dados_cotas(linhas):
    return [{'produto': l['produto'], 'ativo': l['marcado'], 'quantidade': str(l['quantidade']),
             'preco': str(l['preco'])} for l in linhas]


@staff_required
def cliente_form(request, cliente_id=None):
    cliente = get_object_or_404(Cliente.objects.select_related('user'), pk=cliente_id) if cliente_id else None
    form = ClienteForm(request.POST or None, instance=cliente,
                       initial={} if cliente else {'senha': servicos.gerar_senha()})
    post = request.POST if request.method == 'POST' else None

    if cliente is None:
        # Colégio novo: o contrato pode nascer junto, numa chamada pública.
        chamadas = Chamada.objects.all()
        chamada_id = (post or {}).get('chamada') or request.GET.get('chamada') or ''
        chamada = chamadas.filter(pk=chamada_id).first() if chamada_id.isdigit() else None
        contrato, contratos = None, []
    else:
        chamadas, chamada = [], None
        contratos = list(cliente.contratos.select_related('chamada'))
        escolhido = (post or {}).get('contrato') or request.GET.get('contrato') or ''
        contrato = next((c for c in contratos if str(c.pk) == escolhido), None) \
            or Contrato.do_cliente(cliente, timezone.localdate()) or (contratos[0] if contratos else None)
    linhas = _linhas_cotas(contrato, post)

    if post is not None and form.is_valid():
        try:
            with transaction.atomic():
                salvo = form.save()
                if cliente is None and chamada is not None:
                    contrato = servicos.criar_contratos(chamada, [salvo])[0]
                    contrato.numero = post.get('numero_contrato', '').strip()[:50]
                    contrato.save()
                if contrato is not None:
                    servicos.atualizar_cotas(contrato, _dados_cotas(linhas))
                elif any(l['marcado'] for l in linhas):
                    raise ValidationError('Para definir as cotas, escolha a chamada pública do contrato.')
        except ValidationError as erro:
            for texto in erro.messages:
                messages.error(request, texto)
        else:
            if cliente is None:
                guardar_credenciais(
                    request, nome=salvo.nome, usuario=salvo.user.username, senha=form.cleaned_data['senha'],
                    telefone=salvo.whatsapp(), voltar=reverse('clientes_lista'), provisoria=True,
                )
                return redirect('credenciais')
            messages.success(request, f'Cadastro de {salvo} salvo.')
            return redirect('clientes_lista')

    return render(request, 'pedidos/cadastros/cliente_form.html', {
        'form': form, 'cliente': cliente, 'linhas': linhas, 'aba': 'clientes',
        'contrato': contrato, 'contratos': contratos, 'chamadas': chamadas, 'chamada': chamada,
        'numero_contrato': (post or {}).get('numero_contrato', ''),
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
    guardar_credenciais(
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


# ─── Equipe (administradores, direção, administrativo) ────────────────────────────────────────────────

@requer('equipe')
def equipe_lista(request):
    equipe = User.objects.filter(is_staff=True).select_related('equipe').order_by('-is_active', 'first_name', 'username')
    return render(request, 'pedidos/cadastros/equipe.html', {'equipe': equipe, 'aba': 'equipe'})


@requer('equipe')
def equipe_form(request, user_id=None):
    membro = get_object_or_404(User, pk=user_id, is_staff=True) if user_id else None
    form = EquipeForm(request.POST or None, instance=membro, editor=request.user,
                      initial={} if membro else {'senha': servicos.gerar_senha()})
    if request.method == 'POST' and form.is_valid():
        salvo = form.save()
        if membro is None:
            guardar_credenciais(
                request, nome=salvo.get_full_name() or salvo.username, usuario=salvo.username,
                senha=form.cleaned_data['senha'], voltar=reverse('equipe_lista'),
            )
            return redirect('credenciais')
        messages.success(request, f'Cadastro de {salvo.get_full_name() or salvo.username} salvo.')
        return redirect('equipe_lista')
    return render(request, 'pedidos/cadastros/equipe_form.html', {'form': form, 'membro': membro, 'aba': 'equipe'})


@requer('equipe')
@require_POST
def equipe_nova_senha(request, user_id):
    membro = get_object_or_404(User, pk=user_id, is_staff=True)
    senha = servicos.gerar_senha()
    membro.set_password(senha)
    membro.save()
    guardar_credenciais(
        request, nome=membro.get_full_name() or membro.username, usuario=membro.username,
        senha=senha, voltar=reverse('equipe_editar', args=[membro.pk]),
    )
    return redirect('credenciais')


@requer('equipe')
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


# ─── Chamadas públicas e contratos ───────────────────────────────────────────

@staff_required
def contratos_lista(request):
    busca = request.GET.get('q', '').strip()
    situacao = request.GET.get('situacao', 'vigentes')
    hoje = timezone.localdate()
    contratos = Contrato.objects.select_related('cliente', 'chamada').annotate(n_cotas=Count('cotas'))
    if busca:
        contratos = contratos.filter(Q(cliente__nome__icontains=busca) | Q(numero__icontains=busca))
    if situacao == 'vigentes':
        contratos = contratos.filter(inicio__lte=hoje, fim__gte=hoje)
    elif situacao == 'futuros':
        contratos = contratos.filter(inicio__gt=hoje)
    elif situacao == 'encerrados':
        contratos = contratos.filter(fim__lt=hoje)
    chamadas = Chamada.objects.annotate(n_contratos=Count('contratos'))
    colegios_sem_contrato = Cliente.objects.filter(user__is_active=True).exclude(
        contratos__inicio__lte=hoje, contratos__fim__gte=hoje).count()
    return render(request, 'pedidos/cadastros/contratos.html', {
        'contratos': contratos.order_by('cliente__nome', '-inicio'), 'chamadas': chamadas, 'busca': busca,
        'situacao': situacao, 'sem_contrato': colegios_sem_contrato, 'aba': 'contratos',
    })


@staff_required
def chamada_form(request, chamada_id=None):
    chamada = get_object_or_404(Chamada, pk=chamada_id) if chamada_id else None
    form = ChamadaForm(request.POST or None, instance=chamada)
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                salva = form.save()
                extra = ''
                if chamada is not None and request.POST.get('aplicar_datas'):
                    for contrato in salva.contratos.all():
                        contrato.inicio, contrato.fim = salva.inicio, salva.fim
                        conflito = contrato.sobrepostos().first()
                        if conflito:
                            raise ValidationError(f'{contrato.cliente}: as novas datas se sobrepõem ao {conflito}.')
                        contrato.save()
                    extra = ' As datas foram aplicadas aos contratos.'
                origem = form.cleaned_data.get('copiar_de')
                if origem:
                    extra = f' {servicos.renovar_chamada(origem, salva)} contrato(s) criados a partir de "{origem}".'
        except ValidationError as erro:
            for texto in erro.messages:
                messages.error(request, texto)
        else:
            messages.success(request, f'Chamada "{salva}" salva.{extra}')
            return redirect('chamada_detalhe', chamada_id=salva.pk)
    return render(request, 'pedidos/cadastros/chamada_form.html', {'form': form, 'chamada': chamada, 'aba': 'contratos'})


def _resumo_produtos(cotas):
    resumo = {}
    for cp in cotas:
        r = resumo.setdefault(cp.produto_id, {
            'produto': cp.produto, 'contratado': Decimal('0'), 'pedido': Decimal('0'),
            'valor': Decimal('0'), 'clientes': 0, 'precos': set(),
        })
        r['contratado'] += cp.quantidade_total
        r['pedido'] += cp.consumido()
        r['valor'] += cp.quantidade_total * cp.preco
        r['clientes'] += 1
        r['precos'].add(cp.preco)
    linhas = sorted(resumo.values(), key=lambda r: r['produto'].nome)
    for r in linhas:
        r['saldo'] = r['contratado'] - r['pedido']
        r['percentual'] = round(r['pedido'] * 100 / r['contratado']) if r['contratado'] else 0
        r['preco'] = next(iter(r['precos'])) if len(r['precos']) == 1 else None
    return linhas


@staff_required
def chamada_detalhe(request, chamada_id):
    chamada = get_object_or_404(Chamada, pk=chamada_id)
    contratos = list(chamada.contratos.select_related('cliente').annotate(n_cotas=Count('cotas'))
                     .order_by('cliente__nome'))
    linhas = _resumo_produtos(ClienteProduto.objects.filter(contrato__chamada=chamada)
                              .select_related('produto', 'contrato'))
    fora = (Cliente.objects.filter(user__is_active=True).exclude(contratos__chamada=chamada).order_by('nome'))
    return render(request, 'pedidos/cadastros/chamada_detalhe.html', {
        'chamada': chamada, 'contratos': contratos, 'linhas': linhas, 'fora': fora, 'aba': 'contratos',
        'valor_total': sum((r['valor'] for r in linhas), Decimal('0')),
    })


@staff_required
@require_POST
def chamada_adicionar(request, chamada_id):
    chamada = get_object_or_404(Chamada, pk=chamada_id)
    clientes = Cliente.objects.filter(pk__in=request.POST.getlist('clientes'))
    try:
        criados = servicos.criar_contratos(chamada, clientes)
    except ValidationError as erro:
        messages.error(request, 'Nenhum contrato foi criado. Resolva antes:')
        for texto in erro.messages:
            messages.error(request, texto)
    else:
        messages.success(request, f'{len(criados)} contrato(s) criado(s). Defina as cotas pela planilha.')
    return redirect('chamada_detalhe', chamada_id=chamada.pk)


@staff_required
@require_POST
def chamada_precos(request, chamada_id):
    chamada = get_object_or_404(Chamada, pk=chamada_id)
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
        alteradas = servicos.aplicar_precos(chamada.contratos.all(), precos)
        messages.success(request, f'Preços aplicados: {alteradas} cota(s) alterada(s). Valem para os próximos pedidos.')
    return redirect('chamada_detalhe', chamada_id=chamada.pk)


@staff_required
def chamada_planilha(request, chamada_id):
    chamada = get_object_or_404(Chamada, pk=chamada_id)
    resposta = HttpResponse(planilha_cotas.gerar_planilha(chamada), content_type=XLSX)
    resposta['Content-Disposition'] = f'attachment; filename="cotas_chamada_{chamada.pk}_{timezone.localtime():%Y%m%d_%H%M}.xlsx"'
    return resposta


@staff_required
@require_POST
def chamada_importar(request, chamada_id):
    chamada = get_object_or_404(Chamada, pk=chamada_id)
    arquivo = request.FILES.get('planilha')
    if not arquivo:
        messages.error(request, 'Escolha o arquivo da planilha.')
        return redirect('chamada_detalhe', chamada_id=chamada.pk)
    try:
        criadas, alteradas, removidas = planilha_cotas.importar_planilha(chamada, arquivo)
    except ValidationError as erro:
        messages.error(request, 'A planilha não foi aplicada (nada foi alterado). Corrija e envie de novo:')
        for texto in erro.messages[:30]:
            messages.error(request, texto)
    else:
        messages.success(request, f'Planilha aplicada: {criadas} cota(s) nova(s), {alteradas} alterada(s), '
                                  f'{removidas} retirada(s).')
    return redirect('chamada_detalhe', chamada_id=chamada.pk)


@staff_required
def contrato_form(request, contrato_id=None):
    contrato = get_object_or_404(Contrato, pk=contrato_id) if contrato_id else None
    inicial = {k: request.GET[k] for k in ('cliente', 'chamada') if request.GET.get(k, '').isdigit()}
    form = ContratoForm(request.POST or None, request.FILES or None, instance=contrato, initial=inicial)
    if request.method == 'POST' and form.is_valid():
        salvo = form.save()
        messages.success(request, f'{salvo} salvo.')
        return redirect('contrato_detalhe', contrato_id=salvo.pk)
    return render(request, 'pedidos/cadastros/contrato_form.html', {'form': form, 'contrato': contrato, 'aba': 'contratos'})


@staff_required
def contrato_detalhe(request, contrato_id):
    contrato = get_object_or_404(Contrato.objects.select_related('cliente', 'chamada'), pk=contrato_id)
    post = request.POST if request.method == 'POST' else None
    linhas = _linhas_cotas(contrato, post)
    if post is not None:
        try:
            criadas, alteradas, removidas = servicos.atualizar_cotas(contrato, _dados_cotas(linhas))
        except ValidationError as erro:
            for texto in erro.messages:
                messages.error(request, texto)
        else:
            messages.success(request, f'Cotas salvas: {criadas} nova(s), {alteradas} alterada(s), {removidas} retirada(s).')
            return redirect('contrato_detalhe', contrato_id=contrato.pk)
    resumo = _resumo_produtos(ClienteProduto.objects.filter(contrato=contrato).select_related('produto', 'contrato'))
    return render(request, 'pedidos/cadastros/contrato_detalhe.html', {
        'contrato': contrato, 'linhas': linhas, 'aba': 'contratos',
        'valor_total': sum((r['valor'] for r in resumo), Decimal('0')),
        'uso': {r['produto'].pk: r['percentual'] for r in resumo},
    })
