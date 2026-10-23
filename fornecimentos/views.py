"""
Telas do fornecimento.

Equipe: 'fornecimentos.ver' para consultar, 'fornecimentos.editar' para qualquer gravação,
'configuracao' para tabelas, grupos, programas e limites.
Cooperado: tudo é buscado a partir de request.user.cooperado; nada de outro cooperado aparece.
"""

from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from cooperados.models import Cooperado, GrupoCooperado, UnidadeProdutiva
from cooperados.views import _erros
from pedidos import prazo
from pedidos.models import Produto
from pedidos.perfis import pode, requer
from pedidos.servicos import ler_quantidade
from pedidos.views import _arquivo

from . import servicos
from .forms import (AtribuirForm, GrupoForm, LancamentoForm, NotaFiscalForm, ProgramaForm, QuantidadeMotivoForm,
                    RegraForm, TabelaForm)
from .models import Fornecimento, Lancamento, NotaFiscal, PrecoProduto, Programa, RegraLimite, TabelaPreco

AREA = {'area': 'fornecimentos'}


def _data(texto, padrao=None):
    if not texto:
        return padrao
    try:
        return date.fromisoformat(texto)
    except ValueError:
        raise Http404


def _mensagens(request, erro):
    for texto in erro.messages:
        messages.error(request, texto)


def _cooperado_do_usuario(request):
    try:
        return request.user.cooperado
    except Cooperado.DoesNotExist:
        raise Http404('Usuário sem cadastro de cooperado.')


def _historico(objeto):
    """Linhas do histórico de um registro, com quem fez e o motivo."""
    return objeto.history.select_related('history_user').order_by('-history_date')


# ─── Equipe: distribuição da entrega ─────────────────────────────────────────

@requer('fornecimentos.ver')
def distribuir(request):
    entrega = _data(request.GET.get('entrega') or request.POST.get('data_entrega'), prazo.entrega_atual())
    form = AtribuirForm(request.POST or None, initial={
        'data_entrega': entrega, 'produto': request.GET.get('produto'), 'quantidade': request.GET.get('quantidade'),
        'origem': Fornecimento.COLEGIOS,
    })
    if request.method == 'POST':
        if not pode(request.user, 'fornecimentos.editar'):
            raise PermissionDenied
        if form.is_valid():
            dados = form.cleaned_data
            try:
                fornecimento, avisos = servicos.atribuir(usuario=request.user, **dados)
            except ValidationError as erro:
                _mensagens(request, erro)
            else:
                messages.success(request, f'Pedido de {fornecimento.quantidade_solicitada:g} {fornecimento.produto.unidade} '
                                          f'de {fornecimento.produto} feito a {fornecimento.cooperado}.')
                for aviso in avisos:
                    messages.warning(request, aviso)
                return redirect(f'{reverse("distribuir")}?entrega={dados["data_entrega"]:%Y-%m-%d}')
        else:
            _erros(request, form)

    fornecimentos = (Fornecimento.objects.filter(data_entrega=entrega)
                     .select_related('cooperado', 'produto', 'programa').order_by('produto__nome', 'cooperado__nome'))
    return render(request, 'fornecimentos/distribuir.html', {
        **AREA, 'aba': 'distribuir', 'entrega': entrega, 'form': form,
        'demanda': servicos.demanda_da_entrega(entrega), 'fornecimentos': fornecimentos,
        'anterior': entrega.fromordinal(entrega.toordinal() - 7), 'seguinte': entrega.fromordinal(entrega.toordinal() + 7),
    })


@requer('fornecimentos.ver')
def fornecimentos_lista(request):
    situacao = request.GET.get('situacao', 'andamento')
    busca = request.GET.get('q', '').strip()
    fornecimentos = Fornecimento.objects.select_related('cooperado', 'produto', 'programa').annotate(
        n_notas=Count('notas'))
    if situacao == 'andamento':
        fornecimentos = fornecimentos.filter(status__in=Fornecimento.EM_ANDAMENTO)
    elif situacao in dict(Fornecimento.STATUS):
        fornecimentos = fornecimentos.filter(status=situacao)
    if busca:
        fornecimentos = fornecimentos.filter(Q(cooperado__nome__icontains=busca) | Q(produto__nome__icontains=busca))
    return render(request, 'fornecimentos/lista.html', {
        **AREA, 'aba': 'fornecimentos', 'fornecimentos': fornecimentos[:300], 'situacao': situacao, 'busca': busca,
        'status': Fornecimento.STATUS,
        'n_ajustes': Fornecimento.objects.filter(status=Fornecimento.AJUSTE).count(),
    })


@requer('fornecimentos.ver')
def fornecimento_detalhe(request, fornecimento_id):
    fornecimento = get_object_or_404(
        Fornecimento.objects.select_related('cooperado', 'unidade', 'produto', 'programa', 'tabela', 'criado_por'),
        pk=fornecimento_id)
    return render(request, 'fornecimentos/detalhe.html', {
        **AREA, 'aba': 'fornecimentos', 'f': fornecimento, 'historico': _historico(fornecimento),
        'notas': fornecimento.notas.all(),
    })


ACOES = {
    'aprovar_ajuste': lambda f, q, m: servicos.aprovar_ajuste(f),
    'alterar': lambda f, q, m: servicos.alterar_quantidade(f, q, m),
    'entrega': lambda f, q, m: servicos.registrar_entrega(f, q, m),
    'conferir': lambda f, q, m: servicos.conferir(f, q, m),
    'cancelar': lambda f, q, m: servicos.cancelar(f, m),
}


@requer('fornecimentos.editar')
@require_POST
def fornecimento_acao(request, fornecimento_id, acao):
    if acao not in ACOES:
        raise Http404
    with transaction.atomic():
        fornecimento = get_object_or_404(Fornecimento.objects.select_for_update(), pk=fornecimento_id)
        try:
            quantidade = ler_quantidade(request.POST.get('quantidade'))
            resultado = ACOES[acao](fornecimento, quantidade, request.POST.get('motivo', ''))
        except ValidationError as erro:
            _mensagens(request, erro)
        else:
            messages.success(request, 'Fornecimento atualizado.')
            for aviso in resultado if isinstance(resultado, list) else []:
                messages.warning(request, aviso)
    voltar = request.POST.get('voltar')
    if voltar == 'distribuir':
        return redirect(f'{reverse("distribuir")}?entrega={fornecimento.data_entrega:%Y-%m-%d}')
    return redirect('fornecimento_detalhe', fornecimento_id=fornecimento.pk)


# ─── Equipe: notas fiscais ───────────────────────────────────────────────────

@requer('fornecimentos.ver')
def notas_lista(request):
    situacao = request.GET.get('situacao', NotaFiscal.ENVIADA)
    notas = NotaFiscal.objects.select_related('cooperado').annotate(n_fornecimentos=Count('fornecimentos'))
    if situacao in dict(NotaFiscal.STATUS):
        notas = notas.filter(status=situacao)
    sem_nota = (Fornecimento.objects.filter(status__in=(Fornecimento.ENTREGUE, Fornecimento.CONFERIDO), notas__isnull=True)
                .select_related('cooperado', 'produto').order_by('cooperado__nome', 'data_entrega'))
    return render(request, 'fornecimentos/notas.html', {
        **AREA, 'aba': 'notas', 'notas': notas, 'situacao': situacao, 'status': NotaFiscal.STATUS,
        'sem_nota': sem_nota[:200],
    })


@requer('fornecimentos.ver')
def nota_detalhe(request, nota_id):
    nota = get_object_or_404(NotaFiscal.objects.select_related('cooperado', 'enviada_por', 'conferida_por'), pk=nota_id)
    if request.method == 'POST':
        if not pode(request.user, 'fornecimentos.editar'):
            raise PermissionDenied
        status = request.POST.get('status')
        parecer = request.POST.get('parecer', '').strip()
        if status not in (NotaFiscal.APROVADA, NotaFiscal.CORRIGIR, NotaFiscal.REJEITADA):
            messages.error(request, 'Escolha o resultado da conferência.')
        elif status != NotaFiscal.APROVADA and not parecer:
            messages.error(request, 'Explique ao cooperado o que corrigir ou por que a nota foi rejeitada.')
        else:
            nota.status, nota.parecer, nota.conferida_por = status, parecer, request.user
            nota._change_reason = parecer[:100] or nota.get_status_display()
            nota.save()
            messages.success(request, f'{nota}: {nota.get_status_display().lower()}.')
            return redirect('notas_lista')
    fornecimentos = nota.fornecimentos.select_related('produto')
    return render(request, 'fornecimentos/nota.html', {
        **AREA, 'aba': 'notas', 'nota': nota, 'fornecimentos': fornecimentos, 'historico': _historico(nota),
        'soma': sum((f.valor_bruto() for f in fornecimentos), 0),
    })


@login_required
def nota_arquivo(request, nota_id):
    nota = get_object_or_404(NotaFiscal.objects.select_related('cooperado'), pk=nota_id)
    if not (nota.cooperado.user_id == request.user.pk or pode(request.user, 'fornecimentos.ver')):
        raise Http404
    return _arquivo(nota.arquivo, f'NF_{nota.numero}_{nota.cooperado}'.replace('/', '-'))


# ─── Equipe: extrato e lançamentos ───────────────────────────────────────────

def _periodo(request):
    hoje = timezone.localdate()
    inicio = _data(request.GET.get('inicio'), date(hoje.year, 1, 1))
    fim = _data(request.GET.get('fim'), hoje.replace(month=12, day=31))
    return inicio, fim


@requer('fornecimentos.ver')
def extrato_cooperado(request, cooperado_id):
    cooperado = get_object_or_404(Cooperado, pk=cooperado_id)
    inicio, fim = _periodo(request)
    linhas, resumo = servicos.extrato(cooperado, inicio, fim)
    return render(request, 'fornecimentos/extrato.html', {
        **AREA, 'aba': 'fornecimentos', 'cooperado': cooperado, 'linhas': linhas, 'resumo': resumo,
        'inicio': inicio, 'fim': fim, 'como_equipe': True,
        'form': LancamentoForm(initial={'data': timezone.localdate()}),
    })


@requer('fornecimentos.editar')
@require_POST
def lancamento_novo(request, cooperado_id):
    cooperado = get_object_or_404(Cooperado, pk=cooperado_id)
    form = LancamentoForm(request.POST, request.FILES, instance=Lancamento(cooperado=cooperado, criado_por=request.user))
    if form.is_valid():
        form.save()
        messages.success(request, f'{form.instance.get_tipo_display()} de R$ {form.instance.valor:.2f} lançado.')
    else:
        _erros(request, form)
    return redirect('extrato_cooperado', cooperado_id=cooperado.pk)


@login_required
def comprovante_arquivo(request, lancamento_id):
    lancamento = get_object_or_404(Lancamento.objects.select_related('cooperado'), pk=lancamento_id)
    if not (lancamento.cooperado.user_id == request.user.pk or pode(request.user, 'fornecimentos.ver')):
        raise Http404
    return _arquivo(lancamento.comprovante, f'comprovante_{lancamento.pk}')


# ─── Equipe: configuração (tabelas, grupos, programas, limites) ──────────────

@requer('configuracao')
def tabelas_lista(request):
    tabelas = TabelaPreco.objects.select_related('grupo').annotate(n_precos=Count('precos'))
    return render(request, 'fornecimentos/tabelas.html', {
        **AREA, 'aba': 'configuracao', 'tabelas': tabelas, 'hoje': timezone.localdate(),
        'grupos': GrupoCooperado.objects.annotate(n_cooperados=Count('cooperados')),
        'grupo_form': GrupoForm(),
    })


@requer('configuracao')
def tabela_form(request, tabela_id=None):
    tabela = get_object_or_404(TabelaPreco, pk=tabela_id) if tabela_id else None
    form = TabelaForm(request.POST or None, instance=tabela)
    if request.method == 'POST' and form.is_valid():
        salva = form.save()
        messages.success(request, f'Tabela "{salva}" salva.' + ('' if tabela else ' Agora preencha os preços.'))
        return redirect('tabela_precos', tabela_id=salva.pk)
    return render(request, 'fornecimentos/tabela_form.html', {**AREA, 'aba': 'configuracao', 'form': form, 'tabela': tabela})


@requer('configuracao')
def tabela_precos(request, tabela_id):
    """Grade de preços: um campo por produto ativo (vazio = sem preço nesta tabela)."""
    tabela = get_object_or_404(TabelaPreco.objects.select_related('grupo'), pk=tabela_id)
    atuais = {p.produto_id: p for p in tabela.precos.all()}
    produtos = Produto.objects.filter(Q(ativo=True) | Q(pk__in=atuais.keys()))
    if request.method == 'POST':
        erros, gravar, remover = [], [], []
        for produto in produtos:
            texto = request.POST.get(f'preco_{produto.pk}', '').strip()
            atual = atuais.get(produto.pk)
            if not texto:
                if atual is not None:
                    remover.append(atual)
                continue
            try:
                valor = ler_quantidade(texto)
            except ValidationError:
                erros.append(f'"{produto}": preço inválido ({texto}).')
                continue
            if atual is None:
                gravar.append(PrecoProduto(tabela=tabela, produto=produto, preco=valor))
            elif atual.preco != valor:
                atual.preco = valor
                gravar.append(atual)
        if erros:
            for texto in erros:
                messages.error(request, texto)
        else:
            with transaction.atomic():
                for p in remover:
                    p.delete()
                for p in gravar:  # um a um, para ficar na auditoria
                    p.save()
            messages.success(request, f'Preços salvos: {len(gravar)} alterado(s), {len(remover)} retirado(s). '
                                      'Valem para os próximos pedidos aos cooperados.')
            return redirect('tabela_precos', tabela_id=tabela.pk)
    geral = None
    if tabela.grupo_id:
        geral = {p.produto_id: p.preco for p in PrecoProduto.objects.filter(
            tabela__grupo__isnull=True, tabela__inicio__lte=tabela.fim, tabela__fim__gte=tabela.inicio)}
    linhas = [{'produto': p, 'preco': request.POST.get(f'preco_{p.pk}') if request.method == 'POST'
               else (atuais[p.pk].preco if p.pk in atuais else ''), 'geral': (geral or {}).get(p.pk)} for p in produtos]
    return render(request, 'fornecimentos/tabela_precos.html', {
        **AREA, 'aba': 'configuracao', 'tabela': tabela, 'linhas': linhas, 'mostra_geral': geral is not None,
    })


@requer('configuracao')
def grupo_form(request, grupo_id=None):
    grupo = get_object_or_404(GrupoCooperado, pk=grupo_id) if grupo_id else None
    form = GrupoForm(request.POST or None, instance=grupo)
    if request.method == 'POST':
        if form.is_valid():
            form.save()
            messages.success(request, f'Grupo "{form.instance}" salvo.')
            return redirect('tabelas_lista')
        _erros(request, form)
        if grupo is None:
            return redirect('tabelas_lista')
    return render(request, 'fornecimentos/grupo_form.html', {
        **AREA, 'aba': 'configuracao', 'form': form, 'grupo': grupo,
        'cooperados': grupo.cooperados.all() if grupo else [],
    })


@requer('configuracao')
def limites(request):
    return render(request, 'fornecimentos/limites.html', {
        **AREA, 'aba': 'limites', 'programas': Programa.objects.annotate(n_regras=Count('regras')),
        'regras': RegraLimite.objects.select_related('programa'), 'programa_form': ProgramaForm(),
    })


@requer('configuracao')
@require_POST
def programa_novo(request):
    form = ProgramaForm(request.POST)
    if form.is_valid():
        form.save()
        messages.success(request, f'Programa {form.instance} cadastrado.')
    else:
        _erros(request, form)
    return redirect('limites')


@requer('configuracao')
def regra_form(request, regra_id=None):
    regra = get_object_or_404(RegraLimite, pk=regra_id) if regra_id else None
    form = RegraForm(request.POST or None, instance=regra,
                     initial={} if regra else {'exercicio': timezone.localdate().year})
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, f'Limite {form.instance} salvo.')
        return redirect('limites')
    return render(request, 'fornecimentos/regra_form.html', {**AREA, 'aba': 'limites', 'form': form, 'regra': regra})


@requer('fornecimentos.ver')
def cotas(request):
    """Consumo dos limites por unidade produtiva no exercício."""
    ano = request.GET.get('ano', '')
    ano = int(ano) if ano.isdigit() else timezone.localdate().year
    linhas = []
    regras = list(RegraLimite.objects.filter(exercicio=ano).select_related('programa'))
    for unidade in UnidadeProdutiva.objects.prefetch_related('cooperados'):
        apuracoes = [servicos.apurar(unidade, r) for r in regras]
        if any(a['realizado'] or a['comprometido'] for a in apuracoes) or request.GET.get('todas'):
            linhas.append({'unidade': unidade, 'apuracoes': apuracoes})
    linhas.sort(key=lambda l: -max((a['percentual'] for a in l['apuracoes']), default=0))
    return render(request, 'fornecimentos/cotas.html', {
        **AREA, 'aba': 'cotas', 'ano': ano, 'regras': regras, 'linhas': linhas, 'todas': bool(request.GET.get('todas')),
    })


# ─── Portal do Cooperado ─────────────────────────────────────────────────────

@login_required
def portal(request):
    """Painel do cooperado: o que responder, próximas entregas, valores, limites e pendências."""
    cooperado = _cooperado_do_usuario(request)
    hoje = timezone.localdate()
    meus = cooperado.fornecimentos.select_related('produto', 'programa')
    _, resumo = servicos.extrato(cooperado)
    vendido_ano = sum((f.valor_bruto() for f in meus.filter(status=Fornecimento.CONFERIDO, data_entrega__year=hoje.year)), 0)
    return render(request, 'fornecimentos/portal.html', {
        'cooperado': cooperado,
        'aguardando': meus.filter(status=Fornecimento.ATRIBUIDO).order_by('data_entrega'),
        'em_ajuste': meus.filter(status=Fornecimento.AJUSTE).order_by('data_entrega'),
        'proximas': meus.filter(status=Fornecimento.CONFIRMADO, data_entrega__gte=hoje).order_by('data_entrega')[:10],
        'sem_nota': meus.filter(status__in=(Fornecimento.ENTREGUE, Fornecimento.CONFERIDO), notas__isnull=True).count(),
        'notas_corrigir': cooperado.notas.filter(status=NotaFiscal.CORRIGIR),
        'resumo': resumo, 'vendido_ano': vendido_ano, 'ano': hoje.year,
        'cotas': servicos.cotas_da_unidade(cooperado.unidade_principal(), hoje.year),
        'pendencias': cooperado.pendencias(),
    })


@login_required
def meus_fornecimentos(request):
    cooperado = _cooperado_do_usuario(request)
    fornecimentos = cooperado.fornecimentos.select_related('produto', 'programa').annotate(n_notas=Count('notas'))
    return render(request, 'fornecimentos/meus.html', {'fornecimentos': fornecimentos[:200]})


@login_required
@require_POST
def responder(request, fornecimento_id):
    cooperado = _cooperado_do_usuario(request)
    with transaction.atomic():
        fornecimento = get_object_or_404(Fornecimento.objects.select_for_update(), pk=fornecimento_id, cooperado=cooperado)
        acao = request.POST.get('acao')
        try:
            quantidade = ler_quantidade(request.POST.get('quantidade')) if acao == 'ajuste' else None
            servicos.responder(fornecimento, acao, quantidade=quantidade, justificativa=request.POST.get('justificativa'))
        except ValidationError as erro:
            _mensagens(request, erro)
        else:
            textos = {'confirmar': 'Confirmado. Obrigado!', 'ajuste': 'Pedido de ajuste enviado à COOPEMA.',
                      'recusar': 'Recusa enviada à COOPEMA.'}
            messages.success(request, f'{fornecimento.produto}: {textos[acao]}')
    return redirect('meus_fornecimentos' if request.POST.get('voltar') == 'lista' else 'portal')


@login_required
def minhas_notas(request):
    cooperado = _cooperado_do_usuario(request)
    form = NotaFiscalForm(request.POST or None, request.FILES or None, cooperado=cooperado,
                          initial={'fornecimentos': request.GET.getlist('f')})
    if request.method == 'POST' and form.is_valid():
        nota = form.save(commit=False)
        nota.cooperado, nota.enviada_por = cooperado, request.user
        with transaction.atomic():
            nota.save()
            form.save_m2m()
        messages.success(request, f'{nota} enviada. A COOPEMA vai conferir.')
        return redirect('minhas_notas')
    return render(request, 'fornecimentos/minhas_notas.html', {
        'form': form, 'notas': cooperado.notas.prefetch_related('fornecimentos__produto'),
    })


@login_required
def meu_extrato(request):
    cooperado = _cooperado_do_usuario(request)
    inicio, fim = _periodo(request)
    linhas, resumo = servicos.extrato(cooperado, inicio, fim)
    return render(request, 'fornecimentos/extrato.html', {
        'cooperado': cooperado, 'linhas': linhas, 'resumo': resumo, 'inicio': inicio, 'fim': fim, 'como_equipe': False,
    })
