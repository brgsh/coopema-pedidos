"""
Telas do caderno de campo.

Equipe e responsável técnico: 'caderno.ver' consulta, 'caderno.editar' lança compromissos e registros de qualquer
cooperado, 'caderno.configurar' cuida das culturas e dos responsáveis técnicos.
Cooperado: só o próprio caderno (request.user.cooperado); registra plantio, insumos, tratos, colheitas e
ocorrências. Mudar o plano (data, cancelar, encerrar) é com a equipe/responsável técnico.
"""

import json
from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from pedidos.projecao_interface import render, escrita_atomica
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_POST

from cooperados.models import Cooperado
from cooperados.views import _erros
from fornecimentos.models import Fornecimento
from fornecimentos.views import _cooperado_do_usuario, _mensagens
from pedidos.perfis import pode, requer
from pedidos.views import _arquivo

from . import servicos
from .forms import (AplicacaoForm, ColheitaForm, CompromissoFormSet, CulturaForm, NotaInsumoForm, OcorrenciaForm,
                    OperacaoForm, OperacaoModeloForm, PlantioForm, ResponsavelForm, ReuniaoForm, locais_do_cooperado)
from .models import (Aplicacao, Ciclo, Colheita, Cultura, NotaInsumo, Ocorrencia, OperacaoModelo, ResponsavelTecnico,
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
    eventos += [{'tipo': 'colheita', 'data': c.data, 'obj': c} for c in ciclo.colheitas.select_related(
        'registrado_por').prefetch_related('entregas__fornecimento__programa', 'entregas__fornecimento__produto')]
    eventos += [{'tipo': 'ocorrencia', 'data': o.data, 'obj': o} for o in ciclo.ocorrencias.select_related('registrado_por')]
    if ciclo.plantio:
        eventos.append({'tipo': 'plantio', 'data': ciclo.plantio, 'obj': ciclo})
    return sorted(eventos, key=lambda e: e['data'], reverse=True)


def _form(acao, ciclo, *args, **kwargs):
    if acao == 'plantio':
        kwargs['ciclo'] = ciclo
    return REGISTROS[acao](*args, prefix=acao, **kwargs)


def _gravar_registro(request, ciclo, acao, chave=None, capturado_em=None):
    """Grava o registro `acao` do formulário enviado (prefixo = acao). Devolve o objeto; erro vira ValidationError."""
    if acao == 'colheita' and request.POST.get('colheita-unidade', ciclo.cultura.unidade()) != ciclo.cultura.unidade():
        raise ValidationError('A unidade da colheita vem do produto da cultura; confira a cultura e a quantidade.')
    form = _form(acao, ciclo, request.POST, request.FILES)
    d = _validar(form)
    if acao == 'plantio':
        return servicos.registrar_plantio(ciclo, request.user, data=d['data'], forma=d['forma'],
                                          origem_material=d['origem_material'],
                                          material_organico=d['material_organico'], variedade=d['variedade'],
                                          area=d['area'], talhao=d.get('talhao'))
    objeto = form.save(commit=False)
    objeto.chave, objeto.capturado_em = chave or None, capturado_em
    if acao == 'colheita':
        return servicos.registrar_colheita(ciclo, request.user, objeto, request.POST.get('lote', ''))
    registrar = {'aplicacao': servicos.registrar_aplicacao, 'operacao': servicos.registrar_operacao,
                 'ocorrencia': servicos.registrar_ocorrencia}[acao]
    return registrar(ciclo, request.user, objeto)


def _registrar(request, ciclo, acao):
    """Tela do ciclo: grava e avisa. Devolve o form com erros, ou None se gravou."""
    try:
        objeto = _gravar_registro(request, ciclo, acao)
    except ValidationError as erro:
        _mensagens(request, erro)
        return _form(acao, ciclo, request.POST, request.FILES)
    messages.success(request, f'Colheita registrada: lote {objeto.lote}.' if acao == 'colheita' else NOMES[acao])
    return None


def _tela_ciclo(request, ciclo, como_equipe):
    forms = {acao: classe(prefix=acao, initial={'data': timezone.localdate(), 'area': ciclo.area})
             for acao, classe in REGISTROS.items()}
    forms['plantio'] = PlantioForm(prefix='plantio', ciclo=ciclo, initial={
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

@escrita_atomica
@requer('caderno.ver')
def caderno(request):
    situacao = request.GET.get('situacao', 'ativos')
    ciclos = Ciclo.objects.select_related('cooperado', 'cultura', 'propriedade', 'talhao')
    if situacao == 'ativos':
        ciclos = ciclos.filter(status__in=Ciclo.ATIVOS)
    elif situacao in dict(Ciclo.STATUS):
        ciclos = ciclos.filter(status=situacao)
    cultura = request.GET.get('cultura', '')
    if cultura.isdigit():
        ciclos = ciclos.filter(cultura_id=int(cultura))
    busca = request.GET.get('q', '').strip()
    lote = Colheita.objects.filter(lote__iexact=busca).first() if busca else None
    if lote:
        # Rastreabilidade de trás para frente: do código na caixa ao ciclo, talhão e insumos.
        messages.info(request, f'Lote {lote.lote}: colhido em {lote.data:%d/%m/%Y} neste ciclo.')
        return redirect('ciclo', lote.ciclo_id)
    if busca:
        ciclos = ciclos.filter(Q(cooperado__nome__icontains=busca) | Q(propriedade__nome__icontains=busca))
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


@escrita_atomica
@requer('caderno.editar')
def ciclo_novo(request):
    """
    Compromissos de um produtor (normalmente na reunião): escolhe o produtor e lança várias linhas de uma vez —
    cultura, talhão ou propriedade toda, quantidade a entregar e/ou área, plantio previsto. Tudo ou nada.
    """
    reuniao = Reuniao.objects.filter(pk=request.GET.get('reuniao') or 0).first()
    cooperado = Cooperado.objects.filter(pk=request.GET.get('cooperado') or 0).first()
    contexto = {**AREA, 'aba': 'ciclos', 'reuniao': reuniao, 'cooperado': cooperado,
                'reunioes': Reuniao.objects.all()[:20],
                'cooperados': Cooperado.objects.filter(situacao=Cooperado.ATIVO)}
    if cooperado is None:
        return render(request, 'caderno/ciclo_novo.html', contexto)
    locais = locais_do_cooperado(cooperado)
    formset = CompromissoFormSet(request.POST or None, form_kwargs={'locais': locais})
    if request.method == 'POST':
        reuniao = Reuniao.objects.filter(pk=request.POST.get('reuniao') or 0).first()
        try:
            if not formset.is_valid():
                raise ValidationError([f'Linha {n}: {erro}' for n, form in enumerate(formset.forms, 1)
                                       for erros in form.errors.values() for erro in erros])
            linhas = [f for f in formset.forms if f.has_changed() and f.cleaned_data.get('cultura')]
            if not linhas:
                raise ValidationError('Preencha pelo menos uma linha.')
            avisos, abertos = [], []
            with transaction.atomic():
                for form in linhas:
                    d = form.cleaned_data
                    propriedade, talhao = form.local_escolhido()
                    ciclo, mais = servicos.abrir_ciclo(
                        cooperado=cooperado, usuario=request.user, cultura=d['cultura'], propriedade=propriedade,
                        talhao=talhao, area=d['area'], quantidade=d['quantidade'],
                        plantio_previsto=d['plantio_previsto'], variedade=d['variedade'], reuniao=reuniao)
                    abertos.append(ciclo)
                    avisos += [f'{ciclo.cultura}: {a}' for a in mais]
        except ValidationError as erro:
            _mensagens(request, erro)
        else:
            _avisos(request, avisos)
            messages.success(request, f'{cooperado}: {len(abertos)} compromisso(s) registrado(s) — '
                                      + ', '.join(str(c.cultura) for c in abertos) + '.')
            if request.POST.get('proximo'):
                return redirect(f'{request.path}?reuniao={reuniao.pk}' if reuniao else request.path)
            return redirect('caderno_cooperado', cooperado.pk)
    return render(request, 'caderno/ciclo_novo.html', {**contexto, 'formset': formset, 'tem_locais': bool(locais)})


@escrita_atomica
@requer('caderno.ver')
def ciclo(request, ciclo_id):
    ciclo = get_object_or_404(Ciclo.objects.select_related('cooperado', 'cultura', 'propriedade', 'talhao', 'reuniao',
                                                           'responsavel_tecnico'), pk=ciclo_id)
    if request.method == 'POST' and not pode(request.user, 'caderno.editar'):
        raise PermissionDenied
    return _tela_ciclo(request, ciclo, como_equipe=True)


@escrita_atomica
@requer('caderno.ver')
def reunioes(request):
    lista = Reuniao.objects.annotate(n=Count('ciclos'), produtores=Count('ciclos__cooperado', distinct=True))
    return render(request, 'caderno/reunioes.html', {**AREA, 'aba': 'reunioes', 'reunioes': lista})


@escrita_atomica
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


@escrita_atomica
@requer('caderno.ver')
def reuniao(request, reuniao_id):
    reuniao = get_object_or_404(Reuniao, pk=reuniao_id)
    ciclos = reuniao.ciclos.select_related('cooperado', 'cultura', 'propriedade', 'talhao').order_by('cooperado__nome')
    totais = {}
    for c in ciclos:
        t = totais.setdefault(c.cultura, {'area': 0, 'producao': 0, 'produtores': set()})
        t['area'] += c.area or 0
        t['producao'] += c.producao_prevista() or 0
        t['produtores'].add(c.cooperado_id)
    return render(request, 'caderno/reuniao.html', {
        **AREA, 'aba': 'reunioes', 'reuniao': reuniao, 'ciclos': ciclos,
        'totais': [{'cultura': k, 'area': v['area'], 'producao': v['producao'], 'produtores': len(v['produtores'])}
                   for k, v in sorted(totais.items(), key=lambda i: i[0].nome)],
    })


@escrita_atomica
@requer('caderno.ver')
def culturas(request):
    return render(request, 'caderno/culturas.html', {
        **AREA, 'aba': 'culturas', 'culturas': Cultura.objects.select_related('produto').prefetch_related(
            'operacoes__servico')})


@escrita_atomica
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


@escrita_atomica
@requer('caderno.ver')
def responsaveis(request):
    return render(request, 'caderno/responsaveis.html', {
        **AREA, 'aba': 'responsaveis',
        'responsaveis': ResponsavelTecnico.objects.select_related('user').prefetch_related('cooperados')})


@escrita_atomica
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


@escrita_atomica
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
        'ciclos': cooperado.ciclos.select_related('cultura', 'propriedade', 'talhao'),
        'notas': cooperado.notas_insumos.all()[:50], 'form': form,
        'responsavel': ResponsavelTecnico.de(cooperado), 'unidades': cooperado.unidades.prefetch_related('propriedades'),
    })


@escrita_atomica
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
              .distinct().select_related('cultura', 'propriedade', 'talhao', 'responsavel_tecnico'))
    return render(request, 'caderno/imprimir.html', {
        'cooperado': cooperado, 'inicio': inicio, 'fim': fim, 'agora': timezone.now(),
        'ciclos': [{'ciclo': c, 'eventos': sorted(_linha_do_tempo(c), key=lambda e: e['data'])} for c in ciclos],
        'notas': cooperado.notas_insumos.filter(data__range=(inicio, fim)),
        'responsavel': ResponsavelTecnico.de(cooperado), 'unidades': cooperado.unidades.prefetch_related('propriedades'),
    })


@escrita_atomica
@requer('caderno.ver')
def imprimir(request, cooperado_id):
    return _imprimir(request, get_object_or_404(Cooperado, pk=cooperado_id))


# ─── Arquivos (equipe e o próprio cooperado) ─────────────────────────────────

def _pode_ver(user, cooperado):
    return cooperado.user_id == user.pk or pode(user, 'caderno.ver')


@escrita_atomica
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

@escrita_atomica
@login_required
def meu_caderno(request):
    return _caderno_do_cooperado(request, _cooperado_do_usuario(request), como_equipe=False)


@escrita_atomica
@login_required
def meu_ciclo(request, ciclo_id):
    cooperado = _cooperado_do_usuario(request)
    ciclo = get_object_or_404(Ciclo.objects.select_related('cultura', 'propriedade', 'talhao', 'responsavel_tecnico'),
                              pk=ciclo_id, cooperado=cooperado)
    return _tela_ciclo(request, ciclo, como_equipe=False)


@escrita_atomica
@login_required
def meu_caderno_imprimir(request):
    return _imprimir(request, _cooperado_do_usuario(request))


# ─── Lotes das entregas ──────────────────────────────────────────────────────

def _ler_lotes(request, fornecimento):
    entrada=request.POST.getlist('lotes')
    if any(not i.isascii() or not i.isdigit() for i in entrada):raise ValidationError('Seleção de lote inválida.')
    ids=set(int(i) for i in entrada)
    colheitas = list(Colheita.objects.filter(pk__in=ids))
    if len(colheitas)!=len(ids):raise ValidationError('Há lote não encontrado na seleção; nenhum vínculo foi alterado.')
    servicos.informar_lotes(fornecimento, colheitas, request.user)
    return colheitas


@escrita_atomica
@requer('fornecimentos.editar')
def lotes_entrega(request, fornecimento_id):
    """Equipe: de quais lotes saiu a entrega (formulário na tela da entrega)."""
    fornecimento = get_object_or_404(Fornecimento, pk=fornecimento_id)
    if request.method != 'POST':
        raise Http404
    try:
        colheitas = _ler_lotes(request, fornecimento)
    except ValidationError as erro:
        _mensagens(request, erro)
    else:
        messages.success(request, f'Lotes da entrega: {", ".join(c.lote for c in colheitas) or "nenhum"}.')
    return redirect('fornecimento_detalhe', fornecimento.pk)


@escrita_atomica
@login_required
def meus_lotes(request, fornecimento_id):
    """Cooperado: informa de quais colheitas (lotes) saiu o que entregou."""
    cooperado = _cooperado_do_usuario(request)
    fornecimento = get_object_or_404(Fornecimento.objects.select_related('produto', 'programa'), pk=fornecimento_id,
                                     cooperado=cooperado,
                                     status__in=(Fornecimento.CONFIRMADO, Fornecimento.ENTREGUE, Fornecimento.CONFERIDO))
    if request.method == 'POST':
        try:
            colheitas = _ler_lotes(request, fornecimento)
        except ValidationError as erro:
            _mensagens(request, erro)
        else:
            messages.success(request, f'Lotes informados: {", ".join(c.lote for c in colheitas) or "nenhum"}.')
            return redirect('meus_fornecimentos')
    return render(request, 'caderno/meus_lotes.html', {
        'f': fornecimento, 'possiveis': servicos.lotes_possiveis(fornecimento),
        'marcados': set(fornecimento.lotes.values_list('colheita_id', flat=True)),
    })


# ─── Sem internet (produtor no campo) ────────────────────────────────────────

@escrita_atomica
@login_required
def caderno_campo(request):
    """
    Tela do produtor para registrar no campo sem internet (static/caderno/campo.js): fica guardada no celular,
    e cada registro entra na fila (pedidos/fila.js), enviada quando houver sinal.
    """
    cooperado = _cooperado_do_usuario(request)
    ciclos = cooperado.ciclos.filter(status__in=Ciclo.ATIVOS).select_related('cultura', 'propriedade', 'talhao')
    forms = {acao: classe(prefix=acao, initial={'data': timezone.localdate()}) for acao, classe in REGISTROS.items()}
    recentes = Colheita.objects.filter(ciclo__cooperado=cooperado, data__gte=timezone.localdate() - timedelta(days=7))
    estado = {
        'enviar': reverse('caderno_enviar'),
        'interpretar': reverse('caderno_interpretar'),
        'ciclos': [{'id': c.pk, 'rotulo': f'{c.cultura}{f" {c.variedade}" if c.variedade else ""} — {c.local()}',
                    'status': c.status, 'area': str(c.area or ''), 'lote': servicos.prefixo_do_lote(c),
                    'unidade': c.cultura.unidade()} for c in ciclos],
        'lotes': list(recentes.values_list('lote', flat=True)),
    }
    return render(request, 'caderno/campo.html', {'forms': forms, 'estado': estado, 'tem_ciclos': bool(estado['ciclos'])})


@escrita_atomica
@login_required
@require_POST
def caderno_enviar(request):
    """Recebe um registro da fila do celular do produtor (JSON). Mesma chave não grava de novo."""
    cooperado = _cooperado_do_usuario(request)
    chave = request.POST.get('chave', '')[:40]
    acao = request.POST.get('acao')
    ciclo = Ciclo.objects.filter(pk=request.POST.get('ciclo') or 0, cooperado=cooperado).select_related(
        'cultura', 'talhao').first()
    try:
        if acao not in REGISTROS or ciclo is None:
            raise ValidationError('Registro sem ciclo válido.')
        anterior=servicos.registro_ja_recebido(chave)
        tipos={'aplicacao':Aplicacao,'operacao':__import__('caderno.models',fromlist=['Operacao']).Operacao,'colheita':Colheita,'ocorrencia':Ocorrencia}
        if anterior:
            if acao not in tipos or not isinstance(anterior,tipos[acao]) or anterior.ciclo_id!=ciclo.pk or anterior.registrado_por_id!=request.user.pk:raise ValidationError('A chave de envio não pertence a este registro.')
            return JsonResponse({'ok':True,'mensagens':['Já tinha sido recebido.'],'avisos':[]})
        if acao == 'plantio' and ciclo.plantio:
            return JsonResponse({'ok': True, 'mensagens': [f'Plantio de {ciclo.cultura} já estava registrado.'],
                                 'avisos': []})
        objeto = _gravar_registro(request, ciclo, acao, chave=chave,
                                  capturado_em=parse_datetime(request.POST.get('capturado_em', '')))
    except ValidationError as erro:
        return JsonResponse({'ok': False, 'erros': erro.messages}, status=400)
    avisos = []
    if acao == 'colheita' and request.POST.get('lote') and objeto.lote != request.POST.get('lote', '').upper():
        avisos.append(f'O lote anotado ({request.POST["lote"]}) já existia: o código certo é {objeto.lote}.')
    texto = f'Lote {objeto.lote} recebido.' if acao == 'colheita' else f'{ciclo.cultura}: {NOMES[acao].lower()}'
    return JsonResponse({'ok': True, 'mensagens': [texto], 'avisos': avisos})


@login_required
@require_POST
def caderno_interpretar(request):
    """
    "Descreva o que você fez": sem `id`, cria o pedido ao assistente local e devolve o número; com `id`, devolve o
    andamento e, quando pronto, o formulário a abrir e os campos preenchidos. Só POST: a tela nova (/app/) passa
    os GET do caderno para o Next. Nada é gravado no caderno aqui; o produtor confere e registra pela fila.
    """
    from assistente import servico as assistente
    from assistente.models import Sugestao
    from . import assistente as assistente_caderno

    cooperado = _cooperado_do_usuario(request)
    if request.POST.get('id'):
        s = Sugestao.objects.filter(pk=request.POST.get('id') if request.POST['id'].isdigit() else 0,
                                    usuario=request.user, tarefa=assistente_caderno.TAREFA).first()
        if s is None:
            return JsonResponse({'ok': False, 'erros': ['Pedido não encontrado.']}, status=404)
        if request.POST.get('enviado'):
            try:
                enviado = json.loads(request.POST['enviado'])
            except ValueError:
                enviado = None
            if isinstance(enviado, dict):
                assistente.marcar_enviado(s, enviado)
            return JsonResponse({'ok': True})
        status = assistente.situacao(s)
        resposta = {'ok': True, 'status': status}
        if status == Sugestao.PRONTA:
            resposta.update(s.saida)
        elif status == Sugestao.ERRO:
            resposta['erro'] = s.erro
        return JsonResponse(resposta)
    ciclo = Ciclo.objects.filter(pk=request.POST.get('ciclo') or 0, cooperado=cooperado,
                                 status__in=Ciclo.ATIVOS).select_related('cultura', 'propriedade', 'talhao').first()
    texto = ' '.join(request.POST.get('texto', '').split())[:1000]
    if ciclo is None:
        return JsonResponse({'ok': False, 'erros': ['Escolha a lavoura.']}, status=400)
    if len(texto) < 5:
        return JsonResponse({'ok': False, 'erros': ['Escreva um pouco mais sobre o que você fez.']}, status=400)
    s = assistente_caderno.pedir(request.user, cooperado, ciclo, texto)
    return JsonResponse({'ok': True, 'id': s.pk, 'status': s.status})
