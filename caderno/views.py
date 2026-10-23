"""
Telas do caderno de campo.

Equipe e responsável técnico: 'caderno.ver' consulta, 'caderno.editar' lança compromissos e registros de qualquer
cooperado, 'caderno.configurar' cuida das culturas e dos responsáveis técnicos.
Cooperado: só o próprio caderno (request.user.cooperado); registra plantio, insumos, tratos, colheitas e
ocorrências. Mudar o plano (data, cancelar, encerrar) é com a equipe/responsável técnico.
"""

from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from cooperados.models import Cooperado
from cooperados.views import _erros
from fornecimentos.views import _cooperado_do_usuario, _mensagens
from pedidos.perfis import pode, requer
from pedidos.views import _arquivo

from . import servicos
from .forms import (AplicacaoForm, CicloForm, ColheitaForm, CulturaForm, NotaInsumoForm, OcorrenciaForm,
                    OperacaoForm, OperacaoModeloForm, PlantioForm, ResponsavelForm, ReuniaoForm)
from .models import (Aplicacao, Ciclo, Cultura, NotaInsumo, Ocorrencia, OperacaoModelo, ResponsavelTecnico,
                     Reuniao)

AREA = {'area': 'caderno'}
# Registros que o próprio cooperado também lança.
REGISTROS = {'plantio': PlantioForm, 'aplicacao': AplicacaoForm, 'operacao': OperacaoForm,
             'colheita': ColheitaForm, 'ocorrencia': OcorrenciaForm}
NOMES = {'plantio': 'Plantio registrado.', 'aplicacao': 'Aplicação registrada.', 'operacao': 'Trato registrado.',
         'colheita': 'Colheita registrada', 'ocorrencia': 'Ocorrência registrada.'}


def _avisos(request, avisos):
    for texto in avisos:
        messages.warning(request, texto)


def _validar(form):
    if not form.is_valid():
        raise ValidationError([f'{form.fields[c].label if c in form.fields else ""}: {e}'.lstrip(': ')
                               for c, erros in form.errors.items() for e in erros])
    return form.cleaned_data


def _linha_do_tempo(ciclo):
    eventos = [{'tipo': 'aplicacao', 'data': a.data, 'obj': a} for a in ciclo.aplicacaos.select_related('registrado_por')]
    eventos += [{'tipo': 'operacao', 'data': o.data, 'obj': o}
                for o in ciclo.operacaos.select_related('registrado_por', 'servico_trator')]
    eventos += [{'tipo': 'colheita', 'data': c.data, 'obj': c} for c in ciclo.colheitas.select_related('registrado_por')]
    eventos += [{'tipo': 'ocorrencia', 'data': o.data, 'obj': o} for o in ciclo.ocorrencias.select_related('registrado_por')]
    if ciclo.plantio:
        eventos.append({'tipo': 'plantio', 'data': ciclo.plantio, 'obj': ciclo})
    return sorted(eventos, key=lambda e: e['data'], reverse=True)


def _registrar(request, ciclo, acao):
    """Grava o registro `acao` do formulário enviado. Devolve o form (com erros, se houver) ou None se gravou."""
    form = REGISTROS[acao](request.POST, request.FILES, prefix=acao)
    try:
        if acao == 'plantio':
            d = _validar(form)
            servicos.registrar_plantio(ciclo, request.user, data=d['data'], forma=d['forma'],
                                       origem_material=d['origem_material'], material_organico=d['material_organico'],
                                       variedade=d['variedade'], area=d['area'])
        else:
            _validar(form)
            objeto = form.save(commit=False)
            registrar = {'aplicacao': servicos.registrar_aplicacao, 'operacao': servicos.registrar_operacao,
                         'colheita': servicos.registrar_colheita, 'ocorrencia': servicos.registrar_ocorrencia}[acao]
            objeto = registrar(ciclo, request.user, objeto)
            if acao == 'colheita':
                messages.success(request, f'Colheita registrada: lote {objeto.lote}.')
                return None
    except ValidationError as erro:
        _mensagens(request, erro)
        return form
    messages.success(request, NOMES[acao])
    return None


def _tela_ciclo(request, ciclo, como_equipe):
    forms = {acao: classe(prefix=acao, initial={'data': timezone.localdate(), 'area': ciclo.area})
             for acao, classe in REGISTROS.items()}
    forms['plantio'] = PlantioForm(prefix='plantio', initial={
        'data': timezone.localdate(), 'variedade': ciclo.variedade, 'area': ciclo.area,
        'forma': ciclo.forma_plantio or 'muda', 'origem_material': ciclo.origem_material})
    if request.method == 'POST':
        acao = request.POST.get('acao')
        if acao in REGISTROS:
            form = _registrar(request, ciclo, acao)
            if form is None:
                return redirect(request.path)
            forms[acao] = form
        elif como_equipe and acao in ('reprogramar', 'cancelar', 'encerrar'):
            try:
                if acao == 'reprogramar':
                    try:
                        nova = date.fromisoformat(request.POST.get('data', ''))
                    except ValueError:
                        raise ValidationError('Informe a nova data do plantio.')
                    _avisos(request, servicos.reprogramar(ciclo, request.user, nova, request.POST.get('motivo')))
                    messages.success(request, f'Plantio reprogramado para {nova:%d/%m/%Y}.')
                elif acao == 'cancelar':
                    servicos.cancelar_ciclo(ciclo, request.user, request.POST.get('motivo'))
                    messages.success(request, 'Ciclo cancelado. Os pedidos de trator que não começaram foram cancelados.')
                else:
                    servicos.encerrar_ciclo(ciclo, request.user)
                    messages.success(request, 'Ciclo encerrado.')
            except ValidationError as erro:
                _mensagens(request, erro)
            return redirect(request.path)
        else:
            raise PermissionDenied
    inicio, fim = ciclo.colheita_prevista()
    return render(request, 'caderno/ciclo.html', {
        **(AREA if como_equipe else {}), 'ciclo': ciclo, 'como_equipe': como_equipe, 'forms': forms,
        'eventos': _linha_do_tempo(ciclo), 'colheita_inicio': inicio, 'colheita_fim': fim,
        'servicos_trator': ciclo.servicos_trator.select_related('tipo'),
        'ativo': ciclo.status in Ciclo.ATIVOS,
        'pode_registrar': ciclo.status in Ciclo.ATIVOS and (not como_equipe or pode(request.user, 'caderno.editar')),
        'historico': ciclo.history.select_related('history_user').order_by('-history_date')[:30] if como_equipe else [],
    })


# ─── Equipe e responsável técnico ────────────────────────────────────────────

@requer('caderno.ver')
def caderno(request):
    situacao = request.GET.get('situacao', 'ativos')
    ciclos = Ciclo.objects.select_related('cooperado', 'cultura', 'talhao__propriedade')
    if situacao == 'ativos':
        ciclos = ciclos.filter(status__in=Ciclo.ATIVOS)
    elif situacao in dict(Ciclo.STATUS):
        ciclos = ciclos.filter(status=situacao)
    cultura = request.GET.get('cultura', '')
    if cultura.isdigit():
        ciclos = ciclos.filter(cultura_id=int(cultura))
    busca = request.GET.get('q', '').strip()
    if busca:
        ciclos = ciclos.filter(Q(cooperado__nome__icontains=busca) | Q(talhao__propriedade__nome__icontains=busca))
    hoje = timezone.localdate()
    ativos = Ciclo.objects.filter(status__in=Ciclo.ATIVOS)
    return render(request, 'caderno/ciclos.html', {
        **AREA, 'aba': 'ciclos', 'ciclos': ciclos.order_by('plantio_previsto')[:300], 'situacao': situacao,
        'cultura': cultura, 'busca': busca, 'culturas': Cultura.objects.all(), 'status': Ciclo.STATUS,
        'n_planejados': ativos.filter(status=Ciclo.PLANEJADO).count(),
        'n_atrasados': ativos.filter(status=Ciclo.PLANEJADO, plantio_previsto__lt=hoje).count(),
        'n_plantados': ativos.exclude(status=Ciclo.PLANEJADO).count(),
        'n_produtores': ativos.values('cooperado').distinct().count(), 'hoje': hoje,
    })


@requer('caderno.editar')
def ciclo_novo(request):
    reuniao = Reuniao.objects.filter(pk=request.GET.get('reuniao') or 0).first()
    form = CicloForm(request.POST or None, initial={'reuniao': reuniao, 'cooperado': request.GET.get('cooperado')})
    if request.method == 'POST':
        try:
            d = _validar(form)
            ciclo, avisos = servicos.abrir_ciclo(
                cooperado=d['cooperado'], usuario=request.user, talhao=d['talhao'], cultura=d['cultura'],
                area=d['area'], plantio_previsto=d['plantio_previsto'], variedade=d['variedade'],
                reuniao=d['reuniao'], observacoes=d['observacoes'])
        except ValidationError as erro:
            _mensagens(request, erro)
        else:
            _avisos(request, avisos)
            messages.success(request, f'Compromisso de {ciclo.cooperado}: {ciclo.cultura} registrado.')
            if request.POST.get('mais') and ciclo.reuniao:
                return redirect(f'{request.path}?reuniao={ciclo.reuniao.pk}')
            return redirect('ciclo', ciclo.pk)
    return render(request, 'caderno/ciclo_novo.html', {**AREA, 'aba': 'ciclos', 'form': form, 'reuniao': reuniao})


@requer('caderno.ver')
def ciclo(request, ciclo_id):
    ciclo = get_object_or_404(Ciclo.objects.select_related('cooperado', 'cultura', 'talhao__propriedade', 'reuniao',
                                                           'responsavel_tecnico'), pk=ciclo_id)
    if request.method == 'POST' and not pode(request.user, 'caderno.editar'):
        raise PermissionDenied
    return _tela_ciclo(request, ciclo, como_equipe=True)


@requer('caderno.ver')
def reunioes(request):
    lista = Reuniao.objects.annotate(n=Count('ciclos'), produtores=Count('ciclos__cooperado', distinct=True))
    return render(request, 'caderno/reunioes.html', {**AREA, 'aba': 'reunioes', 'reunioes': lista})


@requer('caderno.editar')
def reuniao_form(request, reuniao_id=None):
    reuniao = get_object_or_404(Reuniao, pk=reuniao_id) if reuniao_id else None
    form = ReuniaoForm(request.POST or None, request.FILES or None, instance=reuniao,
                       initial={'data': timezone.localdate()})
    if request.method == 'POST':
        if form.is_valid():
            reuniao = form.save()
            messages.success(request, f'{reuniao} salva.')
            return redirect('reuniao', reuniao.pk)
        _erros(request, form)
    return render(request, 'caderno/reuniao_form.html', {**AREA, 'aba': 'reunioes', 'form': form, 'reuniao': reuniao})


@requer('caderno.ver')
def reuniao(request, reuniao_id):
    reuniao = get_object_or_404(Reuniao, pk=reuniao_id)
    ciclos = reuniao.ciclos.select_related('cooperado', 'cultura', 'talhao__propriedade').order_by('cooperado__nome')
    totais = {}
    for c in ciclos:
        t = totais.setdefault(c.cultura, {'area': 0, 'producao': 0, 'produtores': set()})
        t['area'] += c.area
        t['producao'] += c.producao_prevista() or 0
        t['produtores'].add(c.cooperado_id)
    return render(request, 'caderno/reuniao.html', {
        **AREA, 'aba': 'reunioes', 'reuniao': reuniao, 'ciclos': ciclos,
        'totais': [{'cultura': k, 'area': v['area'], 'producao': v['producao'], 'produtores': len(v['produtores'])}
                   for k, v in sorted(totais.items(), key=lambda i: i[0].nome)],
    })


@requer('caderno.ver')
def culturas(request):
    return render(request, 'caderno/culturas.html', {
        **AREA, 'aba': 'culturas', 'culturas': Cultura.objects.select_related('produto').prefetch_related(
            'operacoes__servico')})


@requer('caderno.configurar')
def cultura_form(request, cultura_id=None):
    cultura = get_object_or_404(Cultura, pk=cultura_id) if cultura_id else None
    form = CulturaForm(request.POST if request.POST.get('form') == 'cultura' else None, instance=cultura)
    operacao_form = OperacaoModeloForm(request.POST if request.POST.get('form') == 'operacao' else None,
                                       initial={'dias_antes': 15, 'folga': 5})
    if request.method == 'POST':
        if request.POST.get('form') == 'cultura':
            if form.is_valid():
                cultura = form.save()
                messages.success(request, f'{cultura} salva.')
                return redirect('cultura_editar', cultura.pk)
            _erros(request, form)
        elif cultura and request.POST.get('form') == 'operacao':
            if operacao_form.is_valid():
                operacao = operacao_form.save(commit=False)
                operacao.cultura = cultura
                operacao.save()
                messages.success(request, f'{operacao.servico} incluída no modelo. Vale para os próximos compromissos.')
                return redirect('cultura_editar', cultura.pk)
            _erros(request, operacao_form)
        elif cultura and request.POST.get('remover'):
            get_object_or_404(OperacaoModelo, pk=request.POST['remover'], cultura=cultura).delete()
            messages.success(request, 'Operação retirada do modelo.')
            return redirect('cultura_editar', cultura.pk)
    return render(request, 'caderno/cultura_form.html', {
        **AREA, 'aba': 'culturas', 'form': form, 'operacao_form': operacao_form, 'cultura': cultura,
        'operacoes': cultura.operacoes.select_related('servico') if cultura else []})


@requer('caderno.ver')
def responsaveis(request):
    return render(request, 'caderno/responsaveis.html', {
        **AREA, 'aba': 'responsaveis',
        'responsaveis': ResponsavelTecnico.objects.select_related('user').prefetch_related('cooperados')})


@requer('caderno.configurar')
def responsavel_form(request, responsavel_id=None):
    responsavel = get_object_or_404(ResponsavelTecnico, pk=responsavel_id) if responsavel_id else None
    form = ResponsavelForm(request.POST or None, instance=responsavel)
    if request.method == 'POST':
        if form.is_valid():
            responsavel = form.save()
            messages.success(request, f'{responsavel} salvo. Vale para os próximos ciclos.')
            return redirect('responsaveis')
        _erros(request, form)
    return render(request, 'caderno/responsavel_form.html', {
        **AREA, 'aba': 'responsaveis', 'form': form, 'responsavel': responsavel})


@requer('caderno.ver')
def previsao(request):
    try:
        inicio = date.fromisoformat(request.GET['inicio']) if request.GET.get('inicio') else timezone.localdate()
    except ValueError:
        raise Http404
    semanas, linhas = servicos.previsao_colheita(inicio, semanas=8)
    return render(request, 'caderno/previsao.html', {
        **AREA, 'aba': 'previsao', 'semanas': semanas, 'linhas': linhas,
        'anterior': semanas[0] - timedelta(weeks=8), 'proxima': semanas[0] + timedelta(weeks=8)})


def _caderno_do_cooperado(request, cooperado, como_equipe):
    form = NotaInsumoForm(request.POST or None, request.FILES or None, initial={'data': timezone.localdate()})
    if request.method == 'POST':
        if form.is_valid():
            nota = form.save(commit=False)
            nota.cooperado, nota.registrado_por = cooperado, request.user
            nota.save()
            messages.success(request, 'Nota de compra guardada no caderno.')
            return redirect(request.path)
        _erros(request, form)
    return render(request, 'caderno/cooperado.html', {
        **(AREA if como_equipe else {}), 'aba': 'ciclos', 'cooperado': cooperado, 'como_equipe': como_equipe,
        'ciclos': cooperado.ciclos.select_related('cultura', 'talhao__propriedade'),
        'notas': cooperado.notas_insumos.all()[:50], 'form': form,
        'responsavel': ResponsavelTecnico.de(cooperado), 'unidades': cooperado.unidades.prefetch_related('propriedades'),
    })


@requer('caderno.ver')
def caderno_cooperado(request, cooperado_id):
    cooperado = get_object_or_404(Cooperado, pk=cooperado_id)
    if request.method == 'POST' and not pode(request.user, 'caderno.editar'):
        raise PermissionDenied
    return _caderno_do_cooperado(request, cooperado, como_equipe=True)


def _imprimir(request, cooperado):
    hoje = timezone.localdate()
    try:
        inicio = date.fromisoformat(request.GET['inicio']) if request.GET.get('inicio') else hoje - timedelta(days=548)
        fim = date.fromisoformat(request.GET['fim']) if request.GET.get('fim') else hoje
    except ValueError:
        raise Http404
    ciclos = (cooperado.ciclos.exclude(status=Ciclo.CANCELADO)
              .filter(Q(plantio__range=(inicio, fim)) | Q(plantio__isnull=True, plantio_previsto__range=(inicio, fim))
                      | Q(colheitas__data__range=(inicio, fim)) | Q(aplicacaos__data__range=(inicio, fim)))
              .distinct().select_related('cultura', 'talhao__propriedade', 'responsavel_tecnico'))
    return render(request, 'caderno/imprimir.html', {
        'cooperado': cooperado, 'inicio': inicio, 'fim': fim, 'agora': timezone.now(),
        'ciclos': [{'ciclo': c, 'eventos': sorted(_linha_do_tempo(c), key=lambda e: e['data'])} for c in ciclos],
        'notas': cooperado.notas_insumos.filter(data__range=(inicio, fim)),
        'responsavel': ResponsavelTecnico.de(cooperado), 'unidades': cooperado.unidades.prefetch_related('propriedades'),
    })


@requer('caderno.ver')
def imprimir(request, cooperado_id):
    return _imprimir(request, get_object_or_404(Cooperado, pk=cooperado_id))


# ─── Arquivos (equipe e o próprio cooperado) ─────────────────────────────────

def _pode_ver(user, cooperado):
    return cooperado.user_id == user.pk or pode(user, 'caderno.ver')


@login_required
def arquivo(request, tipo, objeto_id):
    if tipo == 'receituario':
        obj = get_object_or_404(Aplicacao.objects.select_related('ciclo__cooperado'), pk=objeto_id)
        dono, campo = obj.ciclo.cooperado, obj.receituario_arquivo
    elif tipo == 'ocorrencia':
        obj = get_object_or_404(Ocorrencia.objects.select_related('ciclo__cooperado'), pk=objeto_id)
        dono, campo = obj.ciclo.cooperado, obj.foto
    elif tipo == 'nota':
        obj = get_object_or_404(NotaInsumo.objects.select_related('cooperado'), pk=objeto_id)
        dono, campo = obj.cooperado, obj.arquivo
    elif tipo == 'ata':
        obj = get_object_or_404(Reuniao, pk=objeto_id)
        if not pode(request.user, 'caderno.ver'):
            raise Http404
        return _arquivo(obj.ata, f'ata_{obj.data:%Y%m%d}')
    else:
        raise Http404
    if not _pode_ver(request.user, dono):
        raise Http404
    return _arquivo(campo, f'caderno_{tipo}_{objeto_id}')


# ─── Portal do Cooperado ─────────────────────────────────────────────────────

@login_required
def meu_caderno(request):
    return _caderno_do_cooperado(request, _cooperado_do_usuario(request), como_equipe=False)


@login_required
def meu_ciclo(request, ciclo_id):
    cooperado = _cooperado_do_usuario(request)
    ciclo = get_object_or_404(Ciclo.objects.select_related('cultura', 'talhao__propriedade', 'responsavel_tecnico'),
                              pk=ciclo_id, cooperado=cooperado)
    return _tela_ciclo(request, ciclo, como_equipe=False)


@login_required
def meu_caderno_imprimir(request):
    return _imprimir(request, _cooperado_do_usuario(request))
