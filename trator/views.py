"""
Telas do trator.

Equipe: 'trator.ver' consulta, 'trator.operar' lança a execução, 'trator.gerir' aprova, agenda, confere e cuida
dos equipamentos; 'configuracao' muda os preços. Cooperado: só os serviços dele (request.user.cooperado).
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from cooperados.views import _erros
from fornecimentos.views import _cooperado_do_usuario, _mensagens
from pedidos.perfis import pode, requer
from pedidos.views import _arquivo

from . import servicos
from .forms import (AgendarForm, ConferirForm, ConfiguracaoForm, EquipamentoForm, ExecucaoForm, ManutencaoForm,
                    SolicitarForm, TipoServicoForm)
from .models import Configuracao, Equipamento, Servico, TipoServico

AREA = {'area': 'trator'}
# Ação do formulário da tela do serviço → permissão exigida.
ACOES = {'agendar': 'trator.gerir', 'recusar': 'trator.gerir', 'cancelar': 'trator.gerir',
         'execucao': 'trator.operar', 'conferir': 'trator.gerir', 'pago': 'trator.gerir'}


def _avisos(request, avisos):
    for texto in avisos:
        messages.warning(request, texto)


def _validar(form):
    """Erros do form viram ValidationError, para cair na mesma mensagem das regras."""
    if not form.is_valid():
        raise ValidationError([f'{form.fields[c].label if c in form.fields else c}: {e}'
                               for c, erros in form.errors.items() for e in erros])
    return form.cleaned_data


def _solicitar(request, form, cooperado):
    d = form.cleaned_data
    return servicos.solicitar(cooperado=cooperado, usuario=request.user, tipo=d['tipo'], propriedade=d['propriedade'],
                              talhao=d['talhao'], area_estimada=d['area_estimada'], periodo_inicio=d['periodo_inicio'],
                              periodo_fim=d['periodo_fim'], observacoes=d['observacoes'], prioridade=d['prioridade'])


# ─── Equipe: agenda e serviços ───────────────────────────────────────────────

@requer('trator.ver')
def agenda(request):
    base = Servico.objects.select_related('cooperado', 'tipo', 'trator', 'implemento', 'operador', 'propriedade',
                                          'talhao')
    agendados = base.filter(status=Servico.AGENDADO).order_by('data_agendada', 'trator__nome')
    so_meus = not pode(request.user, 'trator.gerir') and request.GET.get('todos') != '1'
    if so_meus:
        agendados = agendados.filter(operador=request.user)
    equipamentos = list(Equipamento.objects.filter(ativo=True))
    return render(request, 'trator/agenda.html', {
        **AREA, 'aba': 'agenda', 'hoje': timezone.localdate(), 'so_meus': so_meus,
        'solicitados': base.filter(status=Servico.SOLICITADO).order_by('-prioridade', 'solicitado_em'),
        'agendados': agendados,
        'a_conferir': base.filter(status__in=Servico.A_CONFERIR).order_by('executado_em'),
        'a_pagar': base.filter(cobranca=Servico.A_PARTE).order_by('conferido_em'),
        'parados': [e for e in equipamentos if e.manutencao_aberta()],
        'revisao': [e for e in equipamentos if e.revisao_vencida()],
    })


@requer('trator.ver')
def servicos_lista(request):
    lista = Servico.objects.select_related('cooperado', 'tipo', 'trator')
    situacao = request.GET.get('situacao', '')
    if situacao in dict(Servico.STATUS):
        lista = lista.filter(status=situacao)
    elif situacao in dict(Servico.COBRANCAS):
        lista = lista.filter(cobranca=situacao)
    busca = request.GET.get('q', '').strip()
    if busca:
        filtro = Q(cooperado__nome__icontains=busca) | Q(tipo__nome__icontains=busca)
        numero = busca.lstrip('Tt').split('/')[0]
        if numero.isdigit():
            filtro |= Q(numero=int(numero))
        lista = lista.filter(filtro)
    return render(request, 'trator/servicos.html', {
        **AREA, 'aba': 'servicos', 'servicos': lista[:300], 'situacao': situacao, 'busca': busca,
        'status': Servico.STATUS, 'cobrancas': Servico.COBRANCAS,
    })


@requer('trator.gerir')
def servico_novo_equipe(request):
    form = SolicitarForm(request.POST or None)
    if request.method == 'POST':
        if form.is_valid():
            try:
                servico = _solicitar(request, form, form.cleaned_data['cooperado'])
            except ValidationError as erro:
                _mensagens(request, erro)
            else:
                messages.success(request, f'{servico} registrado para {servico.cooperado}.')
                return redirect('servico_trator', servico.pk)
        else:
            _erros(request, form)
    return render(request, 'trator/solicitar.html', {**AREA, 'aba': 'agenda', 'form': form})


def _form_execucao(servico, dados=None, arquivos=None):
    if servico.horimetro_inicial is not None:
        inicial = {'executado_em': servico.executado_em, 'horimetro_inicial': servico.horimetro_inicial,
                   'horimetro_final': servico.horimetro_final, 'area_atendida': servico.area_atendida,
                   'dias': servico.dias, 'combustivel_litros': servico.combustivel_litros,
                   'combustivel_valor': servico.combustivel_valor, 'observacoes': servico.observacoes_execucao}
    else:
        hoje = timezone.localdate()
        inicial = {'executado_em': min(servico.data_agendada or hoje, hoje), 'dias': 1,
                   'horimetro_inicial': servico.trator.horimetro if servico.trator else None}
    return ExecucaoForm(dados, arquivos, initial=inicial, prefix='execucao')


def _executar_acao(request, servico, acao, forms):
    if acao == 'agendar':
        d = _validar(forms['agendar'])
        _avisos(request, servicos.agendar(servico, request.user, data=d['data'], trator=d['trator'],
                                          implemento=d['implemento'], operador=d['operador']))
        return f'agendado para {d["data"]:%d/%m/%Y}'
    if acao == 'recusar':
        servicos.recusar(servico, request.user, request.POST.get('motivo'))
        return 'recusado'
    if acao == 'cancelar':
        servicos.cancelar(servico, request.user, request.POST.get('motivo'))
        return 'cancelado'
    if acao == 'execucao':
        d = _validar(forms['execucao'])
        _avisos(request, servicos.registrar_execucao(
            servico, request.user, executado_em=d['executado_em'], horimetro_inicial=d['horimetro_inicial'],
            horimetro_final=d['horimetro_final'], area_atendida=d['area_atendida'], dias=d['dias'],
            combustivel_litros=d['combustivel_litros'], combustivel_valor=d['combustivel_valor'],
            observacoes=d['observacoes'], foto=d['foto']))
        return f'execução registrada ({servico.horas():g} h); o cooperado confirma pelo portal'
    if acao == 'conferir':
        d = _validar(forms['conferir'])
        servicos.conferir(servico, request.user, horas_cobradas=d['horas_cobradas'],
                          taxa_deslocamento=d['taxa_deslocamento'], cobranca=d['cobranca'], motivo=d['motivo'])
        return f'conferido — {servico.get_cobranca_display().lower()}'
    if acao == 'pago':
        servicos.marcar_pago(servico, request.user)
        return 'pago'
    raise Http404


@requer('trator.ver')
def servico_detalhe(request, servico_id):
    servico = get_object_or_404(Servico.objects.select_related(
        'cooperado', 'tipo', 'trator', 'implemento', 'operador', 'propriedade', 'talhao', 'lancamento'), pk=servico_id)
    acao = request.POST.get('acao') if request.method == 'POST' else None
    if acao and not pode(request.user, ACOES.get(acao, 'trator.gerir')):
        raise PermissionDenied

    forms = {
        'agendar': AgendarForm(request.POST if acao == 'agendar' else None, prefix='agenda', initial={
            'data': servico.data_agendada or servico.periodo_inicio, 'trator': servico.trator,
            'implemento': servico.implemento, 'operador': servico.operador}),
        'execucao': _form_execucao(servico, *((request.POST, request.FILES) if acao == 'execucao' else ())),
        'conferir': ConferirForm(request.POST if acao == 'conferir' else None, prefix='conferir', initial={
            'horas_cobradas': servico.horas(), 'taxa_deslocamento': servico.taxa_deslocamento}),
    }
    if acao:
        try:
            feito = _executar_acao(request, servico, acao, forms)
        except ValidationError as erro:
            _mensagens(request, erro)
            servico.refresh_from_db()
        else:
            messages.success(request, f'{servico}: {feito}.')
            return redirect('servico_trator', servico.pk)

    return render(request, 'trator/servico.html', {
        **AREA, 'aba': 'agenda', 'servico': servico, 'como_equipe': True,
        'agendar_form': forms['agendar'], 'execucao_form': forms['execucao'], 'conferir_form': forms['conferir'],
        'historico': servico.history.select_related('history_user').order_by('-history_date'),
    })


def _pode_ver(user, servico):
    return servico.cooperado.user_id == user.pk or pode(user, 'trator.ver')


@login_required
def servico_foto(request, servico_id):
    servico = get_object_or_404(Servico.objects.select_related('cooperado'), pk=servico_id)
    if not _pode_ver(request.user, servico):
        raise Http404
    return _arquivo(servico.foto, f'trator_{servico.numero:04d}-{servico.ano}')


@login_required
def comprovante(request, servico_id):
    servico = get_object_or_404(Servico.objects.select_related(
        'cooperado', 'tipo', 'trator', 'implemento', 'operador', 'propriedade', 'talhao', 'conferido_por'),
        pk=servico_id, status=Servico.CONFERIDO)
    if not _pode_ver(request.user, servico):
        raise Http404
    return render(request, 'trator/comprovante.html', {'servico': servico})


# ─── Equipe: equipamentos e preços ───────────────────────────────────────────

@requer('trator.ver')
def equipamentos(request):
    lista = list(Equipamento.objects.all())
    for e in lista:
        e.parado = e.manutencao_aberta()
    return render(request, 'trator/equipamentos.html', {**AREA, 'aba': 'equipamentos', 'equipamentos': lista})


@requer('trator.gerir')
def equipamento_form(request, equipamento_id=None):
    equipamento = get_object_or_404(Equipamento, pk=equipamento_id) if equipamento_id else None
    form = EquipamentoForm(request.POST or None, instance=equipamento)
    if request.method == 'POST':
        if form.is_valid():
            equipamento = form.save()
            messages.success(request, f'{equipamento} salvo.')
            return redirect('equipamento', equipamento.pk)
        _erros(request, form)
    return render(request, 'trator/equipamento_form.html', {
        **AREA, 'aba': 'equipamentos', 'form': form, 'equipamento': equipamento})


@requer('trator.ver')
def equipamento_detalhe(request, equipamento_id):
    equipamento = get_object_or_404(Equipamento, pk=equipamento_id)
    form = ManutencaoForm(request.POST or None,
                          initial={'inicio': timezone.localdate(), 'horimetro': equipamento.horimetro})
    if request.method == 'POST':
        if not pode(request.user, 'trator.gerir'):
            raise PermissionDenied
        if request.POST.get('liberar'):
            manutencao = get_object_or_404(equipamento.manutencoes, pk=request.POST['liberar'], fim__isnull=True)
            manutencao.fim = timezone.localdate()
            manutencao._change_reason = 'equipamento liberado'
            manutencao.save()
            messages.success(request, f'{equipamento} liberado.')
            return redirect('equipamento', equipamento.pk)
        if form.is_valid():
            manutencao = form.save(commit=False)
            manutencao.equipamento, manutencao.registrado_por = equipamento, request.user
            manutencao.save()
            messages.success(request, f'{manutencao} registrada.')
            return redirect('equipamento', equipamento.pk)
        _erros(request, form)
    try:
        ano = int(request.GET.get('ano') or timezone.localdate().year)
    except ValueError:
        raise Http404
    trator = equipamento.tipo == Equipamento.TRATOR
    usos = equipamento.servicos if trator else equipamento.servicos_implemento
    return render(request, 'trator/equipamento.html', {
        **AREA, 'aba': 'equipamentos', 'equipamento': equipamento, 'form': form, 'ano': ano,
        'custos': servicos.custos(equipamento, ano) if trator else None,
        'manutencoes': equipamento.manutencoes.select_related('registrado_por')[:100],
        'ultimos': usos.select_related('cooperado', 'tipo').exclude(status__in=(Servico.CANCELADO, Servico.RECUSADO))
                       .order_by('-data_agendada')[:30],
    })


@requer('configuracao')
def precos(request, tipo_id=None):
    tipo = get_object_or_404(TipoServico, pk=tipo_id) if tipo_id else None
    qual = request.POST.get('form')
    form = TipoServicoForm(request.POST if qual == 'tipo' else None, instance=tipo)
    taxa_form = ConfiguracaoForm(request.POST if qual == 'taxa' else None, instance=Configuracao.atual())
    if request.method == 'POST':
        alvo = form if qual == 'tipo' else taxa_form
        if alvo.is_valid():
            alvo.save()
            messages.success(request, 'Tabela do trator salva. Vale para os próximos agendamentos.')
            return redirect('trator_precos')
        _erros(request, alvo)
    return render(request, 'trator/precos.html', {
        **AREA, 'aba': 'precos', 'tipos': TipoServico.objects.all(), 'form': form, 'taxa_form': taxa_form,
        'tipo': tipo,
    })


# ─── Portal do Cooperado ─────────────────────────────────────────────────────

@login_required
def meus_servicos(request):
    cooperado = _cooperado_do_usuario(request)
    form = SolicitarForm(request.POST or None, cooperado=cooperado)
    if request.method == 'POST':
        if form.is_valid():
            try:
                servico = _solicitar(request, form, cooperado)
            except ValidationError as erro:
                _mensagens(request, erro)
            else:
                messages.success(request, f'Pedido enviado. Protocolo {servico.protocolo()}. '
                                          'A COOPEMA avisa quando agendar.')
                return redirect('meu_servico', servico.pk)
        else:
            _erros(request, form)
    lista = cooperado.servicos_trator.select_related('tipo', 'propriedade', 'talhao')
    return render(request, 'trator/meus.html', {
        'form': form, 'servicos': lista, 'taxa': Configuracao.atual().taxa_deslocamento,
        'abrir': request.method == 'POST' or request.GET.get('novo') == '1' or not lista.exists(),
    })


@login_required
def meu_servico(request, servico_id):
    cooperado = _cooperado_do_usuario(request)
    servico = get_object_or_404(Servico.objects.select_related('tipo', 'trator', 'implemento', 'operador',
                                                               'propriedade', 'talhao'),
                                pk=servico_id, cooperado=cooperado)
    if request.method == 'POST':
        acao = request.POST.get('acao')
        try:
            if acao == 'cancelar':
                servicos.cancelar(servico, request.user, request.POST.get('motivo'))
                messages.success(request, 'Pedido cancelado.')
            else:
                servicos.responder_cooperado(servico, acao, request.POST.get('texto'))
                messages.success(request, 'Obrigado! Serviço confirmado.' if acao == 'confirmar'
                                 else 'Divergência enviada. A COOPEMA vai verificar antes de cobrar.')
        except ValidationError as erro:
            _mensagens(request, erro)
        return redirect('meu_servico', servico.pk)
    return render(request, 'trator/servico.html', {'servico': servico, 'como_equipe': False})
