"""
Telas do financeiro. Só administrador e direção ('financeiro.ver' consulta, 'financeiro.editar' lança e concilia).
"""

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q, Sum
from django.db.models.functions import Coalesce
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from pedidos.projecao_interface import render, escrita_atomica
from django.utils import timezone

from cooperados.views import _erros
from fornecimentos.views import _mensagens
from pedidos.perfis import pode, requer

from . import analise, extrato, servicos
from .forms import (BaixaForm, CategoriaForm, ContaForm, ImportarForm, MovimentoForm, ProjetoForm)
from assembleias.models import Encontro
from .models import Apuracao, Categoria, Conta, ItemOrcamento, LinhaExtrato, Movimento, Projeto

AREA = {'area': 'financeiro'}
MESES = ['', 'janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro',
         'novembro', 'dezembro']


def _data(texto, padrao):
    try:
        return date.fromisoformat(texto) if texto else padrao
    except ValueError:
        raise Http404


def _ano(request):
    try:
        ano = int(request.GET.get('ano') or timezone.localdate().year)
    except ValueError:
        raise Http404
    if not 2000 <= ano <= 2100:
        raise Http404
    return ano


# ─── Painel ──────────────────────────────────────────────────────────────────

@requer('financeiro.ver')
def painel(request):
    hoje = timezone.localdate()
    contas, total = servicos.saldos()
    inicio = date(hoje.year, hoje.month, 1)
    do_mes = servicos.resultado(inicio, servicos._mais_meses(inicio, 1) - timedelta(days=1))
    return render(request, 'financeiro/painel.html', {
        **AREA, 'aba': 'painel', 'contas': contas, 'total': total, 'aberto': servicos.totais_em_aberto(hoje),
        'do_mes': do_mes, 'mes_nome': MESES[hoje.month], 'hoje': hoje,
        'vencidos': servicos.em_aberto(Movimento.DESPESA, hoje, 7)[:8],
        'a_receber': servicos.em_aberto(Movimento.RECEITA, hoje, 7)[:8],
        'a_conciliar': LinhaExtrato.objects.filter(movimento__isnull=True, ignorada=False, excluida_em__isnull=True).count(),
        'repasses': servicos.repasses_nao_trazidos().count(),
        'sem_conta': not Conta.objects.filter(ativa=True).exists(),
        'projecao': analise.projetar(meses=4),
        'para_resolver': servicos.notas_canceladas_com_lancamento_ativo(),
    })


# ─── Lançamentos ─────────────────────────────────────────────────────────────

@requer('financeiro.ver')
def lancamentos(request):
    hoje = timezone.localdate()
    situacao = request.GET.get('situacao', 'abertos')
    lista = Movimento.objects.select_related('categoria', 'conta').annotate(vence=Coalesce('vencimento', 'data'))
    if situacao == 'abertos':
        lista = lista.filter(cancelado=False, data_pagamento__isnull=True)
    elif situacao == 'vencidos':
        lista = lista.filter(cancelado=False, data_pagamento__isnull=True, vence__lt=hoje)
    elif situacao == 'pagos':
        lista = lista.filter(cancelado=False, data_pagamento__isnull=False)
    elif situacao == 'cancelados':
        lista = lista.filter(cancelado=True)
    tipo = request.GET.get('tipo', '')
    if tipo in dict(Movimento.TIPOS):
        lista = lista.filter(tipo=tipo)
    categoria = request.GET.get('categoria', '')
    if categoria.isdigit():
        lista = lista.filter(categoria_id=int(categoria))
    conta = request.GET.get('conta', '')
    if conta.isdigit():
        lista = lista.filter(Q(conta_id=int(conta)) | Q(conta_destino_id=int(conta)))
    inicio, fim = request.GET.get('inicio', ''), request.GET.get('fim', '')
    if inicio:
        lista = lista.filter(vence__gte=_data(inicio, None))
    if fim:
        lista = lista.filter(vence__lte=_data(fim, None))
    busca = request.GET.get('q', '').strip()
    if busca:
        lista = lista.filter(Q(descricao__icontains=busca) | Q(contraparte__icontains=busca) | Q(documento__icontains=busca))
    lista = list(lista.order_by('vence', 'pk')[:500])
    ativos = [m for m in lista if not m.cancelado and m.tipo != Movimento.TRANSFERENCIA]
    return render(request, 'financeiro/lancamentos.html', {
        **AREA, 'aba': 'lancamentos', 'lancamentos': lista, 'situacao': situacao, 'tipo': tipo, 'categoria': categoria,
        'conta': conta, 'inicio': inicio, 'fim': fim, 'busca': busca, 'hoje': hoje, 'tipos': Movimento.TIPOS,
        'categorias': Categoria.objects.all(), 'contas': Conta.objects.all(),
        'situacoes': [('abertos', 'Em aberto (a pagar e a receber)'), ('vencidos', 'Vencidos'), ('pagos', 'Pagos e recebidos'),
                      ('cancelados', 'Cancelados'), ('todos', 'Todos')],
        'total_receitas': sum((m.valor for m in ativos if m.tipo == Movimento.RECEITA), Decimal('0')),
        'total_despesas': sum((m.valor for m in ativos if m.tipo == Movimento.DESPESA), Decimal('0')),
        'diferenca': sum((m.com_sinal() for m in ativos), Decimal('0')),
    })


@requer('financeiro.editar')
@escrita_atomica
def lancamento_form(request, movimento_id=None):
    movimento = get_object_or_404(Movimento, pk=movimento_id) if movimento_id else None
    if movimento and movimento.cancelado:
        raise Http404
    inicial = {'tipo': request.GET.get('tipo', Movimento.DESPESA), 'data': timezone.localdate(),
               'conta': (Conta.objects.filter(ativa=True).first() or None)}
    if movimento:
        inicial = {'versao': servicos.versao(movimento)}
    pode_autorizar = pode(request.user, 'financeiro.autorizar')
    form = MovimentoForm(request.POST or None, request.FILES or None, instance=movimento, initial=inicial)
    duplicados = []
    if request.method == 'POST':
        if form.is_valid():
            try:
                if movimento:
                    dados = {c: v for c, v in form.cleaned_data.items()
                             if c in servicos.DESCRITIVOS + servicos.FINANCEIROS and not form.fields[c].disabled}
                    servicos.editar(movimento, request.user, dados, versao=form.cleaned_data.get('versao'),
                                    justificativa_duplicidade=form.cleaned_data.get('justificativa_duplicidade', ''))
                    messages.success(request, 'Lançamento salvo.')
                else:
                    criados = servicos.lancar(
                        form.save(commit=False), request.user, parcelas=form.cleaned_data['parcelas'],
                        vencimentos=form.cleaned_data.get('parcelas_livres'),
                        justificativa_duplicidade=form.cleaned_data.get('justificativa_duplicidade', ''))
                    messages.success(request, f'{len(criados)} lançamento{"s" if len(criados) > 1 else ""} criado'
                                              f'{"s" if len(criados) > 1 else ""}.')
                if request.POST.get('outro'):
                    return redirect(request.path)
                return redirect('lancamentos')
            except servicos.DuplicidadeProvavel as erro:
                # Mostra os candidatos e o motivo; quem tem a autorização financeira vê o campo da justificativa.
                duplicados = erro.candidatos
                form = MovimentoForm(request.POST, request.FILES, instance=movimento, initial=inicial,
                                     mostrar_justificativa=pode_autorizar)
                form.is_valid()
            except ValidationError as erro:
                _mensagens(request, erro)
        else:
            _erros(request, form)
    return render(request, 'financeiro/lancamento_form.html', {
        **AREA, 'aba': 'lancamentos', 'form': form, 'movimento': movimento, 'duplicados': duplicados,
        'pode_autorizar': pode_autorizar, 'situacao': servicos.situacao(movimento) if movimento else ''})


@requer('financeiro.editar')
@escrita_atomica
def lancamento_acao(request, movimento_id, acao):
    if request.method != 'POST':
        raise Http404
    movimento = get_object_or_404(Movimento, pk=movimento_id)
    try:
        if acao == 'baixar':
            form = BaixaForm(request.POST)
            if not form.is_valid():
                raise ValidationError('Informe a data e a conta.')
            servicos.baixar(movimento, request.user, data=form.cleaned_data['data'], conta=form.cleaned_data['conta'])
            messages.success(request, f'"{movimento.descricao}": pago.' if movimento.tipo == Movimento.DESPESA
                             else f'"{movimento.descricao}": recebido.')
        elif acao == 'estornar':
            servicos.estornar(movimento, request.user, request.POST.get('motivo'))
            messages.success(request, 'Baixa desfeita: voltou a ficar em aberto.')
        elif acao == 'cancelar':
            servicos.cancelar(movimento, request.user, request.POST.get('motivo'))
            messages.success(request, 'Lançamento cancelado.')
        else:
            raise Http404
    except ValidationError as erro:
        _mensagens(request, erro)
    return redirect(request.POST.get('voltar') or 'lancamentos')


# ─── Contas e categorias ─────────────────────────────────────────────────────

@requer('financeiro.ver')
def contas(request):
    return render(request, 'financeiro/contas.html', {
        **AREA, 'aba': 'contas', 'contas': [(c, servicos.saldo_da_conta(c)) for c in Conta.objects.all()],
        'categorias': sorted(Categoria.objects.all(), key=lambda c: (c.codigo == '', c.codigo, c.tipo, c.nome)),
        'fora_do_plano': Categoria.objects.filter(codigo='', ativa=True).count()})


def _form_simples(request, modelo, formulario, instancia_id, destino, titulo, aba):
    objeto = get_object_or_404(modelo, pk=instancia_id) if instancia_id else None
    form = formulario(request.POST or None, instance=objeto)
    if request.method == 'POST':
        if form.is_valid():
            form.save()
            messages.success(request, 'Salvo.')
            return redirect(destino)
        _erros(request, form)
    return render(request, 'financeiro/form_simples.html', {
        **AREA, 'aba': aba, 'form': form, 'titulo': titulo if not objeto else str(objeto), 'voltar': destino})


@requer('financeiro.editar')
@escrita_atomica
def conta_form(request, conta_id=None):
    return _form_simples(request, Conta, ContaForm, conta_id, 'contas_financeiras', 'Nova conta', 'contas')


@requer('financeiro.editar')
@escrita_atomica
def categoria_form(request, categoria_id=None):
    return _form_simples(request, Categoria, CategoriaForm, categoria_id, 'contas_financeiras', 'Nova categoria', 'contas')


# ─── Extrato do banco e conciliação ──────────────────────────────────────────

@requer('financeiro.ver')
@escrita_atomica
def extrato_banco(request):
    form = ImportarForm(request.POST or None, request.FILES or None)
    if request.method == 'POST':
        if not pode(request.user, 'financeiro.editar'):
            raise PermissionDenied
        if form.is_valid():
            try:
                novas, repetidas = extrato.importar(form.cleaned_data['conta'], form.cleaned_data['arquivo'].name,
                                                    form.cleaned_data['arquivo'].read())
            except ValidationError as erro:
                _mensagens(request, erro)
            else:
                messages.success(request, f'{novas} linha{"s" if novas != 1 else ""} nova{"s" if novas != 1 else ""} '
                                          f'importada{"s" if novas != 1 else ""}'
                                          + (f' ({repetidas} já estavam no sistema)' if repetidas else '') + '.')
                return redirect('extrato_banco')
        else:
            _erros(request, form)
    mostrar = request.GET.get('ver', 'pendentes')
    linhas = LinhaExtrato.objects.filter(excluida_em__isnull=True).select_related('conta', 'movimento')
    linhas = linhas.filter(movimento__isnull=True, ignorada=False) if mostrar == 'pendentes' else (
        linhas.filter(ignorada=True) if mostrar == 'ignoradas' else linhas.filter(movimento__isnull=False)
        if mostrar == 'conciliadas' else linhas)
    linhas = list(linhas.order_by('data', 'pk')[:300])
    return render(request, 'financeiro/extrato.html', {
        **AREA, 'aba': 'extrato', 'form': form, 'mostrar': mostrar,
        'linhas': [(l, extrato.sugestoes(l) if l.pendente() else []) for l in linhas],
        'categorias': Categoria.objects.filter(ativa=True),
        'opcoes': [('pendentes', 'Para conciliar'), ('conciliadas', 'Conciliadas'), ('ignoradas', 'Ignoradas'), ('todas', 'Todas')],
        'n_pendentes': LinhaExtrato.objects.filter(movimento__isnull=True, ignorada=False, excluida_em__isnull=True).count()})


@requer('financeiro.editar')
@escrita_atomica
def extrato_acao(request, linha_id, acao):
    if request.method != 'POST':
        raise Http404
    linha = get_object_or_404(LinhaExtrato, pk=linha_id)
    versao = request.POST.get('versao_linha')
    try:
        if acao == 'conciliar':
            extrato.conciliar(linha, get_object_or_404(Movimento, pk=request.POST.get('movimento')), request.user, versao=versao, versao_movimento=request.POST.get('versao_movimento'))
            messages.success(request, 'Conciliado.')
        elif acao == 'criar':
            categoria = get_object_or_404(Categoria, pk=request.POST.get('categoria'))
            extrato.criar_lancamento(linha, request.user, categoria, request.POST.get('descricao', ''),
                                     request.POST.get('contraparte', ''), versao=versao,
                                     autorizacao=get_object_or_404(Encontro, pk=request.POST['autorizacao']) if request.POST.get('autorizacao') else None)
            messages.success(request, 'Lançamento criado e conciliado.')
        elif acao == 'ignorar':
            extrato.ignorar(linha, True, request.user, versao=versao)
            messages.success(request, 'Linha ignorada.')
        elif acao == 'restaurar':
            extrato.ignorar(linha, False, request.user, versao=versao)
        elif acao == 'desfazer':
            extrato.desfazer(linha, request.user, versao=versao)
            messages.success(request, 'Conciliação desfeita.')
        else:
            raise Http404
    except ValidationError as erro:
        _mensagens(request, erro)
    return redirect(request.POST.get('voltar') or 'extrato_banco')


@requer('financeiro.editar')
@escrita_atomica
def trazer_repasses(request):
    if request.method != 'POST':
        raise Http404
    conta = get_object_or_404(Conta, pk=request.POST.get('conta'), ativa=True)
    try:
        n = servicos.trazer_repasses(conta, request.user)
    except ValidationError as erro:
        _mensagens(request, erro)
    else:
        messages.success(request, f'{n} repasse{"s" if n != 1 else ""} dos cooperados trazido{"s" if n != 1 else ""} '
                                  f'para o financeiro.')
        fora = servicos.repasses_em_exercicio_encerrado().count()
        if fora:
            messages.warning(request, f'{fora} repasse{"s" if fora != 1 else ""} ficou de fora: a data cai em exercício já '
                                      'aprovado pela assembleia (procedimento de retificação).')
    return redirect('financeiro')


# ─── Resultado, caixa, orçamento e projeção ──────────────────────────────────

@requer('financeiro.ver')
def resultado(request):
    ano = _ano(request)
    try:
        mes = int(request.GET['mes']) if request.GET.get('mes') else None
    except ValueError:
        raise Http404
    if mes is not None and not 1 <= mes <= 12:
        raise Http404
    inicio = date(ano, mes or 1, 1)
    fim = servicos._mais_meses(inicio, 1 if mes else 12) - timedelta(days=1)
    so_pagos = request.GET.get('base') == 'caixa'
    r = servicos.resultado(inicio, fim, so_pagos)
    return render(request, 'financeiro/resultado.html', {
        **AREA, 'aba': 'resultado', 'ano': ano, 'mes': mes, 'r': r,
        'meses_ano': servicos.resultado_por_mes(ano), 'inicio_periodo': inicio, 'fim_periodo': fim, 'so_pagos': so_pagos, 'anos': range(date.today().year - 4,
                                                                                     date.today().year + 2),
        'nomes_meses': list(enumerate(MESES))[1:], 'periodo': f'{MESES[mes]} de {ano}' if mes else f'ano de {ano}',
        'blocos': [('Receitas', r['receitas'], r['total_receitas']), ('Despesas', r['despesas'], r['total_despesas'])]})


@requer('financeiro.ver')
def fluxo(request):
    ano = _ano(request)
    inicial, linhas = servicos.fluxo_de_caixa(ano)
    return render(request, 'financeiro/fluxo.html', {
        **AREA, 'aba': 'fluxo', 'ano': ano, 'inicial': inicial, 'linhas': linhas, 'nomes': MESES,
        'anos': range(date.today().year - 4, date.today().year + 2)})


def _decimal(texto):
    try:
        return Decimal(str(texto).strip().replace('.', '').replace(',', '.') if ',' in str(texto) else str(texto).strip() or '0')
    except InvalidOperation:
        raise ValidationError(f'"{texto}" não é um valor.')


@requer('financeiro.ver')
@escrita_atomica
def orcamento(request):
    ano = _ano(request)
    if request.method == 'POST':
        if not pode(request.user, 'financeiro.editar'):
            raise PermissionDenied
        try:
            if request.POST.get('copiar'):
                n = servicos.copiar_orcamento(int(request.POST['copiar']), ano)
                messages.success(request, f'Orçamento de {request.POST["copiar"]} copiado ({n} itens).')
            else:
                valores = {}
                for chave, valor in request.POST.items():
                    if chave.startswith('o_'):
                        _, categoria, mes = chave.split('_')
                        if not Categoria.objects.filter(pk=int(categoria)).exists() or not 1<=int(mes)<=12:
                            raise ValidationError('Categoria ou mês inválido no orçamento.')
                        parsed=_decimal(valor)
                        if not parsed.is_finite():raise ValidationError('Use valores finitos no orçamento.')
                        valores[(int(categoria), int(mes))] = parsed
                servicos.salvar_orcamento(ano, valores)
                messages.success(request, f'Orçamento de {ano} salvo.')
        except (ValidationError, ValueError) as erro:
            _mensagens(request, erro if isinstance(erro, ValidationError) else ValidationError('Valor inválido.'))
        return redirect(f'{request.path}?ano={ano}')
    itens = {(i.categoria_id, i.mes): i.valor for i in ItemOrcamento.objects.filter(ano=ano)}
    tabela = []
    for categoria in Categoria.objects.filter(ativa=True):
        tabela.append({'categoria': categoria, 'meses': [{'mes': m, 'valor': itens.get((categoria.pk, m), '')}
                                                         for m in range(1, 13)]})
    return render(request, 'financeiro/orcamento.html', {
        **AREA, 'aba': 'orcamento', 'ano': ano, 'tabela': tabela, 'analise': servicos.orcamento(ano),
        'anos': range(date.today().year - 1, date.today().year + 3), 'meses': MESES[1:], 'tem_anterior': ItemOrcamento.objects.filter(
            ano=ano - 1).exists() and not ItemOrcamento.objects.filter(ano=ano).exists()})


@requer('financeiro.ver')
def projecao(request):
    try:
        meses = max(1, min(24, int(request.GET.get('meses') or 6)))
        pess_r, pess_d = (Decimal(request.GET.get('pess_r') or '-15'), Decimal(request.GET.get('pess_d') or '10'))
        otim_r, otim_d = (Decimal(request.GET.get('otim_r') or '10'), Decimal(request.GET.get('otim_d') or '-5'))
    except (ValueError, InvalidOperation):
        raise Http404
    cenarios = [(nome, r, d, analise.projetar(meses, r, d)) for nome, r, d in
                (('Pessimista', pess_r, pess_d), ('Base', Decimal('0'), Decimal('0')), ('Otimista', otim_r, otim_d))]
    return render(request, 'financeiro/projecao.html', {
        **AREA, 'aba': 'projecao', 'meses': meses, 'cenarios': cenarios, 'saldo_hoje': servicos.saldos()[1],
        'pess_r': pess_r, 'pess_d': pess_d, 'otim_r': otim_r, 'otim_d': otim_d, 'nomes': MESES})


# ─── Viabilidade ─────────────────────────────────────────────────────────────

@requer('financeiro.ver')
def projetos(request):
    return render(request, 'financeiro/projetos.html', {
        **AREA, 'aba': 'viabilidade', 'projetos': [(p, analise.analisar(p)) for p in Projeto.objects.all()]})


@requer('financeiro.editar')
@escrita_atomica
def projeto_form(request, projeto_id=None):
    projeto = get_object_or_404(Projeto, pk=projeto_id) if projeto_id else None
    form = ProjetoForm(request.POST or None, instance=projeto)
    if request.method == 'POST':
        if form.is_valid():
            objeto = form.save(commit=False)
            if not objeto.pk:
                objeto.criado_por = request.user
            objeto.save()
            return redirect('projeto', objeto.pk)
        _erros(request, form)
    return render(request, 'financeiro/projeto_form.html', {**AREA, 'aba': 'viabilidade', 'form': form, 'projeto': projeto})


@requer('financeiro.ver')
def projeto(request, projeto_id):
    projeto = get_object_or_404(Projeto, pk=projeto_id)
    return render(request, 'financeiro/projeto.html', {
        **AREA, 'aba': 'viabilidade', 'projeto': projeto, 'a': analise.analisar(projeto)})


# ─── Exportação para o contador ──────────────────────────────────────────────

@requer('financeiro.ver')
def exportar(request):
    hoje = timezone.localdate()
    inicio = _data(request.GET.get('inicio'), date(hoje.year, 1, 1))
    fim = _data(request.GET.get('fim'), hoje)
    formato = request.GET.get('formato')
    if formato in ('xlsx', 'csv'):
        nome = f'lancamentos_{inicio:%Y%m%d}_{fim:%Y%m%d}.{formato}'
        if formato == 'xlsx':
            resposta = HttpResponse(analise.exportar_xlsx(inicio, fim), content_type=(
                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'))
        else:
            resposta = HttpResponse(analise.exportar_csv(inicio, fim), content_type='text/csv; charset=utf-8')
        resposta['Content-Disposition'] = f'attachment; filename="{nome}"'
        return resposta
    return render(request, 'financeiro/exportar.html', {
        **AREA, 'aba': 'exportar', 'inicio': inicio, 'fim': fim,
        'n': Movimento.objects.filter(data__range=(inicio, fim)).count()})


# ─── Sobras e fundos (art. 49 a 52 do estatuto) ──────────────────────────────

def _numero(texto):
    try:
        return Decimal((texto or '0').replace(',', '.'))
    except InvalidOperation:
        raise ValidationError('Informe um número válido.')


@requer('financeiro.ver')
def sobras(request):
    from assembleias.models import Encontro
    from . import sobras as servico
    ano = _ano(request)
    apuracao = Apuracao.objects.filter(ano=ano).first()
    linhas, indiretas = servico.resultado_por_operacao(ano)
    return render(request, 'financeiro/sobras.html', {
        **AREA, 'aba': 'sobras', 'ano': ano, 'apuracao': apuracao, 'linhas': linhas, 'indiretas': indiretas,
        'apuracoes': Apuracao.objects.all(), 'reserva': servico.saldo_da_reserva(), 'fates': servico.saldo_do_fates(),
        'assembleias': Encontro.objects.filter(tipo=Encontro.AGO, status__in=(Encontro.REALIZADA, Encontro.ASSINADA))
        .order_by('-data'),
    })


@requer('financeiro.editar')
@escrita_atomica
def sobras_acao(request, ano, acao):
    from assembleias.models import Encontro
    from . import sobras as servico
    if request.method != 'POST':
        raise Http404
    try:
        if acao == 'apurar':
            servico.apurar(ano, perc_reserva=_numero(request.POST.get('perc_reserva') or '10'),
                           perc_fates=_numero(request.POST.get('perc_fates') or '5'))
            messages.success(request, f'Exercício {ano} apurado.')
        elif acao == 'aprovar':
            apuracao = get_object_or_404(Apuracao, ano=ano)
            servico.aprovar(apuracao, request.user, Encontro.objects.filter(pk=request.POST.get('encontro') or 0).first(),
                            a_distribuir=_numero(request.POST.get('a_distribuir')),
                            a_reserva=_numero(request.POST.get('a_reserva')), retido=_numero(request.POST.get('retido')))
            messages.success(request, 'Decisão da assembleia registrada; sobras e perdas lançadas nos extratos.')
        else:
            raise Http404
    except ValidationError as erro:
        _mensagens(request, erro)
    return redirect(f'{reverse_sobras()}?ano={ano}')


def reverse_sobras():
    from django.urls import reverse
    return reverse('sobras')
