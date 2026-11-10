"""
Telas do fornecimento.

Equipe: 'fornecimentos.ver' para consultar, 'fornecimentos.editar' para qualquer gravação,
'configuracao' para tabelas, grupos, programas e limites.
Cooperado: tudo é buscado a partir de request.user.cooperado; nada de outro cooperado aparece.
"""

from datetime import date
from decimal import Decimal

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

from atendimento import servicos as atendimento
from cooperados.models import Cooperado, GrupoCooperado, UnidadeProdutiva
from cooperados.views import _erros
from pedidos import prazo
from pedidos.models import Produto
from pedidos.perfis import pode, requer
from pedidos.servicos import ler_quantidade
from pedidos.views import _arquivo

from . import servicos, preparacao
from .forms import (AtribuirForm, CompradorForm, EmpenhoForm, GrupoForm, LancamentoForm, NotaFiscalForm, ProgramaForm,
                    RegraForm, TabelaForm)
from .models import (Comprador, Empenho, Fornecimento, ItemProgramado, Lancamento, NotaFiscal, PrecoProduto, Programa,
                     RegraLimite, TabelaPreco)

AREA = {'area': 'fornecimentos'}
ZERO_DECIMAL = Decimal('0')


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

def _programa_escolhido(request):
    programas = list(Programa.objects.filter(ativo=True))
    if not programas:
        raise Http404('Nenhum programa cadastrado.')
    escolhido = request.GET.get('programa') or request.POST.get('programa_pagina') or ''
    if escolhido and escolhido not in {str(p.pk) for p in programas}:raise Http404('Programa não encontrado neste contexto.')
    return next((p for p in programas if str(p.pk) == escolhido), programas[0]), programas


def _url_distribuir(entrega, programa):
    return f'{reverse("distribuir")}?entrega={entrega:%Y-%m-%d}&programa={programa.pk}'


@requer('fornecimentos.ver')
def distribuir(request):
    entrega = _data(request.GET.get('entrega') or request.POST.get('data_entrega'), prazo.entrega_atual())
    programa, programas = _programa_escolhido(request)
    form = AtribuirForm(request.POST or None, initial={
        'data_entrega': entrega, 'produto': request.GET.get('produto'), 'quantidade': request.GET.get('quantidade'),
        'origem': Fornecimento.PEDIDOS, 'programa': programa.pk,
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
                if not fornecimento.cooperado.compromissos.filter(programa=fornecimento.programa,
                                                                  produto=fornecimento.produto).exists():
                    avisos.append(f'{fornecimento.cooperado} não marcou {fornecimento.produto} no {fornecimento.programa}.')
                for aviso in avisos:
                    messages.warning(request, aviso)
                return redirect(_url_distribuir(dados['data_entrega'], dados['programa']))
        else:
            _erros(request, form)

    demanda = servicos.demanda_da_entrega(entrega, programa)
    abas = [{'programa': p, 'falta': sum(1 for l in servicos.demanda_da_entrega(entrega, p) if l['falta'] > 0)}
            for p in programas]
    fornecimentos = (Fornecimento.objects.filter(data_entrega=entrega, programa=programa)
                     .select_related('cooperado', 'produto', 'programa').order_by('produto__nome', 'cooperado__nome'))
    return render(request, 'fornecimentos/distribuir.html', {
        **AREA, 'aba': 'distribuir', 'entrega': entrega, 'form': form, 'programa': programa, 'abas_programa': abas,
        'demanda': demanda, 'falta_algo': any(l['falta'] > 0 for l in demanda), 'fornecimentos': fornecimentos,
        'anterior': entrega.fromordinal(entrega.toordinal() - 7), 'seguinte': entrega.fromordinal(entrega.toordinal() + 7),
    })


@requer('fornecimentos.ver')
def rateio(request):
    """Proposta de rateio, em partes iguais, de tudo o que falta na entrega do programa. A equipe revisa e envia."""
    entrega = _data(request.GET.get('entrega') or request.POST.get('data_entrega'), prazo.entrega_atual())
    programa, _ = _programa_escolhido(request)
    proposta = servicos.proposta_da_entrega(entrega, programa)

    if request.method == 'POST':
        if not pode(request.user, 'fornecimentos.editar'):
            raise PermissionDenied
        quantidades, erros = {}, []
        for linha in proposta:
            for r in linha['rateio']:
                texto = request.POST.get(f'q_{linha["produto_id"]}_{r["cooperado"].pk}', '')
                try:
                    quantidades[(linha['produto'], r['cooperado'])] = ler_quantidade(texto)
                except ValidationError:
                    erros.append(f'{r["cooperado"]}, {linha["nome"]}: quantidade inválida ({texto}).')
                r['digitado'] = texto
        if erros:
            for texto in erros:
                messages.error(request, texto)
        else:
            try:
                with transaction.atomic():
                    preparacao.conferir(request.POST.get('preparacao'),entrega,programa,request.user)
                    criados, avisos = servicos.aplicar_rateio(entrega, programa, quantidades, request.user)
            except ValidationError as erro:
                messages.error(request, 'Nada foi enviado. Resolva antes:')
                _mensagens(request, erro)
            else:
                messages.success(request, f'{len(criados)} pedido(s) enviado(s) aos cooperados.')
                for aviso in avisos:
                    messages.warning(request, aviso)
                return redirect(_url_distribuir(entrega, programa))

    for linha in proposta:
        for r in linha['rateio']:
            r.setdefault('digitado', None)
    return render(request, 'fornecimentos/rateio.html', {
        **AREA, 'aba': 'distribuir', 'entrega': entrega, 'programa': programa, 'proposta': proposta, 'preparacao':preparacao.emitir(entrega,programa,request.user),
    })


@requer('fornecimentos.ver')
def fornecimentos_lista(request):
    situacao = request.GET.get('situacao', 'andamento') if not request.GET.get('estados') else ''
    busca = request.GET.get('q', '').strip()
    fornecimentos = Fornecimento.objects.select_related('cooperado', 'produto', 'programa').annotate(
        n_notas=Count('notas'))
    if situacao == 'andamento':
        fornecimentos = fornecimentos.filter(status__in=Fornecimento.EM_ANDAMENTO)
    elif situacao in dict(Fornecimento.STATUS):
        fornecimentos = fornecimentos.filter(status=situacao)
    if busca:
        fornecimentos = fornecimentos.filter(Q(cooperado__nome__icontains=busca) | Q(produto__nome__icontains=busca))
    from pedidos.filtros_origem import fornecimentos as filtro_origem
    try:fornecimentos=filtro_origem(request,fornecimentos)
    except ValidationError:raise Http404
    return render(request, 'fornecimentos/lista.html', {
        **AREA, 'aba': 'fornecimentos', 'fornecimentos': fornecimentos[:300], 'situacao': situacao, 'busca': busca,
        'status': Fornecimento.STATUS,'inicio':request.GET.get('inicio',''),'fim':request.GET.get('fim',''),'entrega_filtro':request.GET.get('entrega',''),'programa_filtro':request.GET.get('programa',''),'programas':Programa.objects.all(),'estados_selecionados':__import__('pedidos.filtros_origem',fromlist=['estados_selecionados']).estados_selecionados(request),
        'n_ajustes': Fornecimento.objects.filter(status=Fornecimento.AJUSTE).count(),
    })


@requer('fornecimentos.ver')
def fornecimento_detalhe(request, fornecimento_id):
    fornecimento = get_object_or_404(
        Fornecimento.objects.select_related('cooperado', 'unidade', 'produto', 'programa', 'tabela', 'criado_por'),
        pk=fornecimento_id)
    from caderno.servicos import lotes_possiveis  # o caderno depende de fornecimentos; aqui só na hora de usar
    return render(request, 'fornecimentos/detalhe.html', {
        **AREA, 'aba': 'fornecimentos', 'f': fornecimento, 'historico': _historico(fornecimento),
        'notas': fornecimento.notas.all(),
        'lotes': fornecimento.lotes.select_related('colheita__ciclo__cultura', 'colheita__ciclo__talhao',
                                                 'colheita__ciclo__propriedade'),
        'lotes_possiveis': lotes_possiveis(fornecimento),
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
        return redirect(_url_distribuir(fornecimento.data_entrega, fornecimento.programa))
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


# ─── Produtos comprometidos de cada cooperado ───────────────────────────────

@requer('cooperados.ver')
def compromissos(request, cooperado_id):
    """Grade produto × programa com as caixas que o cooperado se comprometeu a entregar."""
    cooperado = get_object_or_404(Cooperado, pk=cooperado_id)
    programas = list(Programa.objects.filter(ativo=True))
    produtos = Produto.objects.filter(Q(ativo=True) | Q(compromissos__cooperado=cooperado)).distinct()
    if request.method == 'POST':
        if not pode(request.user, 'cooperados.editar'):
            raise PermissionDenied
        validos = {(p.pk, pr.pk) for p in programas for pr in produtos}
        marcados = set()
        for chave in request.POST.getlist('c'):
            programa_id, _, produto_id = chave.partition('_')
            if programa_id.isdigit() and produto_id.isdigit() and (int(programa_id), int(produto_id)) in validos:
                marcados.add((int(programa_id), int(produto_id)))
        # Programas inativos não aparecem na grade: os compromissos deles ficam como estão.
        marcados |= {(c.programa_id, c.produto_id) for c in cooperado.compromissos.exclude(programa__in=programas)}
        novos, retirados = servicos.salvar_compromissos(cooperado, marcados)
        messages.success(request, f'Produtos comprometidos salvos: {novos} incluído(s), {retirados} retirado(s).')
        return redirect('compromissos', cooperado_id=cooperado.pk)
    atuais = {f'{c.programa_id}_{c.produto_id}' for c in cooperado.compromissos.all()}
    linhas = [{'produto': p, 'caixas': [{'chave': f'{pr.pk}_{p.pk}', 'marcado': f'{pr.pk}_{p.pk}' in atuais,
                                          'programa': pr} for pr in programas]} for p in produtos]
    return render(request, 'fornecimentos/compromissos.html', {
        'area': 'cooperados', 'aba': 'cooperados', 'cooperado': cooperado, 'programas': programas, 'linhas': linhas,
        'pode_editar': pode(request.user, 'cooperados.editar'),
        'totais': {pr.pk: sum(1 for c in atuais if c.startswith(f'{pr.pk}_')) for pr in programas},
    })


# ─── Compradores e empenhos (SMED, GHC, CONAB) ──────────────────────────────

@requer('fornecimentos.ver')
def compradores(request):
    hoje = timezone.localdate()
    lista = Comprador.objects.select_related('programa').annotate(
        n_vigentes=Count('empenhos', filter=Q(empenhos__inicio__lte=hoje, empenhos__fim__gte=hoje)))
    empenhos = (Empenho.objects.select_related('comprador').filter(fim__gte=hoje)
                .annotate(n_itens=Count('itens', filter=Q(itens__quantidade__gt=0))).order_by('inicio'))
    return render(request, 'fornecimentos/compradores.html', {
        **AREA, 'aba': 'compradores', 'compradores': lista, 'empenhos': empenhos, 'form': CompradorForm(),
        'encerrados': Empenho.objects.filter(fim__lt=hoje).select_related('comprador')[:30],
    })


@requer('fornecimentos.ver')
def comprador_form(request, comprador_id=None):
    comprador = get_object_or_404(Comprador, pk=comprador_id) if comprador_id else None
    form = CompradorForm(request.POST or None, instance=comprador)
    if request.method == 'POST':
        if not pode(request.user, 'fornecimentos.editar'):
            raise PermissionDenied
        if form.is_valid():
            form.save()
            messages.success(request, f'Comprador "{form.instance}" salvo.')
            return redirect('compradores')
        if comprador is None:
            _erros(request, form)
            return redirect('compradores')
    return render(request, 'fornecimentos/comprador_form.html', {
        **AREA, 'aba': 'compradores', 'form': form, 'comprador': comprador,
        'empenhos': comprador.empenhos.all() if comprador else [],
    })


@requer('fornecimentos.editar')
def empenho_form(request, empenho_id=None):
    empenho = get_object_or_404(Empenho, pk=empenho_id) if empenho_id else None
    inicial = {'comprador': request.GET.get('comprador')} if request.GET.get('comprador', '').isdigit() else {}
    form = EmpenhoForm(request.POST or None, request.FILES or None, instance=empenho, initial=inicial)
    if request.method == 'POST' and form.is_valid():
        salvo = form.save(commit=False)
        if empenho is None:
            salvo.criado_por = request.user
        salvo.save()
        messages.success(request, f'{salvo} salvo.' + ('' if empenho else ' Agora preencha o cronograma.'))
        return redirect('empenho_detalhe', empenho_id=salvo.pk)
    return render(request, 'fornecimentos/empenho_form.html', {**AREA, 'aba': 'compradores', 'form': form,
                                                                'empenho': empenho})


@requer('fornecimentos.ver')
def empenho_detalhe(request, empenho_id):
    """Cronograma: uma linha por produto, uma coluna por segunda-feira do período. Zero cancela."""
    empenho = get_object_or_404(Empenho.objects.select_related('comprador__programa'), pk=empenho_id)
    datas = empenho.entregas()
    itens = {(i.data_entrega, i.produto_id): i for i in empenho.itens.all()}
    ids = {pk for _, pk in itens} | {int(pk) for pk in request.GET.getlist('produto') if pk.isdigit()}
    ids |= {int(pk) for pk in request.POST.getlist('produtos') if pk.isdigit()}
    produtos = list(Produto.objects.filter(pk__in=ids))

    if request.method == 'POST':
        if not pode(request.user, 'fornecimentos.editar'):
            raise PermissionDenied
        quantidades, erros = {}, []
        for produto in produtos:
            for dia in datas:
                texto = request.POST.get(f'q_{produto.pk}_{dia:%Y%m%d}', '')
                try:
                    quantidades[(dia, produto.pk)] = ler_quantidade(texto)
                except ValidationError:
                    erros.append(f'{produto}, {dia:%d/%m}: quantidade inválida ({texto}).')
        if erros:
            for texto in erros:
                messages.error(request, texto)
        else:
            try:
                novos, ajustados = servicos.salvar_cronograma(empenho, quantidades, request.POST.get('motivo', ''))
            except ValidationError as erro:
                messages.error(request, 'Nada foi alterado:')
                _mensagens(request, erro)
            else:
                messages.success(request, f'Cronograma salvo: {novos} item(ns) incluído(s), {ajustados} ajustado(s) ou cancelado(s).')
                return redirect('empenho_detalhe', empenho_id=empenho.pk)

    linhas = []
    for produto in sorted(produtos, key=lambda p: p.nome):
        celulas = []
        for dia in datas:
            item = itens.get((dia, produto.pk))
            digitado = request.POST.get(f'q_{produto.pk}_{dia:%Y%m%d}') if request.method == 'POST' else None
            celulas.append({'dia': dia, 'item': item, 'valor': digitado if digitado is not None else (item.quantidade if item else '')})
        total = sum((itens[(d, produto.pk)].quantidade for d in datas if (d, produto.pk) in itens), ZERO_DECIMAL)
        linhas.append({'produto': produto, 'celulas': celulas, 'total': total})
    historico = (ItemProgramado.history.filter(empenho_id=empenho.pk, history_type='~')
                 .select_related('history_user', 'produto').order_by('-history_date')[:50])
    return render(request, 'fornecimentos/empenho.html', {
        **AREA, 'aba': 'compradores', 'empenho': empenho, 'datas': datas, 'linhas': linhas, 'historico': historico,
        'outros_produtos': Produto.objects.filter(ativo=True).exclude(pk__in=ids),
        'pode_editar': pode(request.user, 'fornecimentos.editar'),
    })


@requer('fornecimentos.ver')
def empenho_arquivo(request, empenho_id):
    empenho = get_object_or_404(Empenho, pk=empenho_id)
    return _arquivo(empenho.arquivo, f'empenho_{empenho.numero}'.replace('/', '-'))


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
        'avisos_pendentes': atendimento.avisos_pendentes(cooperado),
        'respostas_novas': cooperado.solicitacoes.filter(novidade_cooperado=True),
        'trator_confirmar': cooperado.servicos_trator.filter(status='executado').select_related('tipo'),
    })


@login_required
def meus_fornecimentos(request):
    cooperado = _cooperado_do_usuario(request)
    fornecimentos = (cooperado.fornecimentos.select_related('produto', 'programa')
                     .annotate(n_notas=Count('notas', distinct=True), n_lotes=Count('lotes', distinct=True)))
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
