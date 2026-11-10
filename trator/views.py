"""
Telas do trator.

Equipe: 'trator.ver' consulta, 'trator.operar' lança a execução, 'trator.gerir' aprova, agenda, confere e cuida
dos equipamentos; 'configuracao' muda os preços. Cooperado: só os serviços dele (request.user.cooperado).
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from pedidos.projecao_interface import render, escrita_atomica
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_POST

from cooperados.views import _erros
from fornecimentos.views import _cooperado_do_usuario, _mensagens
from pedidos.perfis import pode, requer
from pedidos.views import _arquivo

from . import servicos
from .forms import (AgendarForm, ConferirForm, ConfiguracaoForm, EquipamentoForm, EtapaForm, ManutencaoForm,
                    PerguntaForm, SolicitarForm, TipoServicoForm, VistoriaForm)
from .models import (Configuracao, Equipamento, OrdemServico, PerguntaChecklist, Registro, Servico, TipoServico,
                     Vistoria)

AREA = {'area': 'trator'}
# Ação do formulário da tela do serviço → permissão exigida.
ACOES = {'agendar': 'trator.gerir', 'recusar': 'trator.gerir', 'cancelar': 'trator.gerir',
         'conferir': 'trator.gerir', 'pago': 'trator.gerir'}


def _avisos(request, avisos):
    for texto in avisos:
        messages.warning(request, texto)


def _hhmm(hora):
    return hora.strftime('%H:%M') if hora else ''


def _validar(form):
    """Erros do form viram ValidationError, para cair na mesma mensagem das regras."""
    if not form.is_valid():
        raise ValidationError([f'{form.fields[c].label if c in form.fields else c}: {e}'
                               for c, erros in form.errors.items() for e in erros])
    return form.cleaned_data


def _solicitar(request, form, cooperado):
    d = form.cleaned_data
    return servicos.solicitar(cooperado=cooperado, usuario=request.user, tipo=d['tipo'], propriedade=d['propriedade'],
                              talhao=d['talhao'], area_estimada=d['area_estimada'], data_desejada=d['data_desejada'],
                              hora_desejada=d['hora_desejada'], data_limite=d['data_limite'],
                              observacoes=d['observacoes'], prioridade=d['prioridade'])


# ─── Equipe: agenda e serviços ───────────────────────────────────────────────

@escrita_atomica
@requer('trator.ver')
def agenda(request):
    base = Servico.objects.select_related('cooperado', 'tipo', 'trator', 'implemento', 'operador', 'propriedade',
                                          'talhao')
    agendados = base.filter(status__in=(Servico.AGENDADO, Servico.ANDAMENTO)).order_by('data_agendada', 'hora_agendada',
                                                                                      'trator__nome')
    so_meus = not pode(request.user, 'trator.gerir') and request.GET.get('todos') != '1'
    if so_meus:
        agendados = agendados.filter(operador=request.user)
    equipamentos = list(Equipamento.objects.filter(ativo=True))
    return render(request, 'trator/agenda.html', {
        **AREA, 'aba': 'agenda', 'hoje': timezone.localdate(), 'so_meus': so_meus,
        'solicitados': base.filter(status=Servico.SOLICITADO).order_by('-prioridade', 'data_desejada', 'hora_desejada'),
        'agendados': agendados,
        'a_conferir': base.filter(status__in=Servico.A_CONFERIR).order_by('executado_em'),
        'a_pagar': base.filter(cobranca=Servico.A_PARTE).order_by('conferido_em'),
        'parados': [e for e in equipamentos if e.manutencao_aberta()],
        'vistorias': servicos.vistorias_do_dia(),
        'revisao': [e for e in equipamentos if e.revisao_vencida()],
    })


@escrita_atomica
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
    from pedidos.filtros_origem import filtrar_periodo
    try:lista=filtrar_periodo(request,lista,'conferido_em__date','conferido_')
    except ValidationError:raise Http404
    return render(request, 'trator/servicos.html', {
        **AREA, 'aba': 'servicos', 'servicos': lista[:300], 'situacao': situacao, 'busca': busca,
        'status': Servico.STATUS, 'cobrancas': Servico.COBRANCAS,'conferido_inicio':request.GET.get('conferido_inicio',''),'conferido_fim':request.GET.get('conferido_fim',''),
    })


@escrita_atomica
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


def _executar_acao(request, servico, acao, forms):
    if acao == 'agendar':
        d = _validar(forms['agendar'])
        _avisos(request, servicos.agendar(servico, request.user, data=d['data'], hora=d['hora'],
                                          trator=d['trator'], implemento=d['implemento'], operador=d['operador']))
        return f'agendado para {d["data"]:%d/%m/%Y}'
    if acao == 'recusar':
        servicos.recusar(servico, request.user, request.POST.get('motivo'))
        return 'recusado'
    if acao == 'cancelar':
        servicos.cancelar(servico, request.user, request.POST.get('motivo'))
        return 'cancelado'
    if acao == 'conferir':
        d = _validar(forms['conferir'])
        servicos.conferir(servico, request.user, horas_cobradas=d['horas_cobradas'],
                          taxa_deslocamento=d['taxa_deslocamento'], cobranca=d['cobranca'], motivo=d['motivo'])
        return f'conferido — {servico.get_cobranca_display().lower()}'
    if acao == 'pago':
        servicos.marcar_pago(servico, request.user)
        return 'pago'
    raise Http404


@escrita_atomica
@requer('trator.ver')
def servico_detalhe(request, servico_id):
    servico = get_object_or_404(Servico.objects.select_related(
        'cooperado', 'tipo', 'trator', 'implemento', 'operador', 'propriedade', 'talhao', 'lancamento'), pk=servico_id)
    acao = request.POST.get('acao') if request.method == 'POST' else None
    if acao and not pode(request.user, ACOES.get(acao, 'trator.gerir')):
        raise PermissionDenied

    forms = {
        'agendar': AgendarForm(request.POST if acao == 'agendar' else None, prefix='agenda', initial={
            'data': servico.data_agendada or servico.data_desejada,
            'hora': _hhmm(servico.hora_agendada or servico.hora_desejada), 'trator': servico.trator,
            'implemento': servico.implemento, 'operador': servico.operador}),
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
        'agendar_form': forms['agendar'], 'conferir_form': forms['conferir'], 'ordens': _ordens(servico),
        'historico': servico.history.select_related('history_user').order_by('-history_date'),
    })


def _ordens(servico):
    return servico.ordens.prefetch_related('registros').order_by('dia')


def _estado_vistorias():
    hoje = timezone.localdate()
    return {'data': hoje.isoformat(),
            'estados': {str(v['equipamento'].pk): v['estado'] for v in servicos.vistorias_do_dia(hoje)}}


@escrita_atomica
@requer('trator.operar')
def vistoria(request):
    """Vistoria da manhã no celular: um bloco por equipamento ativo. Funciona sem internet (trator/vistoria.js)."""
    blocos = []
    for item in servicos.vistorias_do_dia():
        equipamento = item['equipamento']
        item['form'] = VistoriaForm(equipamento=equipamento, perguntas=PerguntaChecklist.da_vistoria(equipamento),
                                    auto_id=f'e{equipamento.pk}_%s')
        blocos.append(item)
    blocos.sort(key=lambda b: (b['equipamento'].tipo != Equipamento.TRATOR, b['equipamento'].nome))
    return render(request, 'trator/vistoria.html', {
        **AREA, 'aba': 'vistoria', 'blocos': blocos, 'estado': _estado_vistorias(),
    })


@escrita_atomica
@requer('trator.operar')
@require_POST
def vistoria_enviar(request, equipamento_id):
    """Recebe uma vistoria da fila do celular (JSON). Mesma chave não duplica."""
    equipamento = get_object_or_404(Equipamento, pk=equipamento_id)
    chave = request.POST.get('chave', '')[:40]
    try:
        form = VistoriaForm(request.POST, request.FILES, equipamento=equipamento,
                            perguntas=PerguntaChecklist.da_vistoria(equipamento))
        anterior=Vistoria.objects.filter(chave=chave).first() if chave else None
        if anterior and (anterior.usuario_id!=request.user.pk or anterior.equipamento_id!=equipamento.pk):raise ValidationError('A chave de envio não pertence a este registro.')
        if anterior:
            return JsonResponse({'ok': True, 'mensagens': ['Já tinha sido recebida.'], 'avisos': []})
        d = _validar(form)
        feita, avisos = servicos.registrar_vistoria(
            equipamento, request.user, chave=chave, capturado_em=parse_datetime(request.POST.get('capturado_em', '')),
            horimetro=d.get('horimetro'), latitude=d['latitude'], longitude=d['longitude'], precisao=d['precisao'],
            foto=d['foto'], foto_horimetro=d.get('foto_horimetro'), respostas=form.respostas(),
            observacoes=d['observacoes'])
    except ValidationError as erro:
        return JsonResponse({'ok': False, 'erros': erro.messages}, status=400)
    return JsonResponse({'ok': True, 'mensagens': [f'Vistoria do {equipamento} recebida.'], 'avisos': avisos})


@escrita_atomica
@requer('trator.ver')
def vistoria_foto(request, vistoria_id, qual):
    feita = get_object_or_404(Vistoria, pk=vistoria_id)
    if qual not in ('equipamento', 'horimetro'):
        raise Http404
    return _arquivo(feita.foto if qual == 'equipamento' else feita.foto_horimetro,
                    f'vistoria_{feita.equipamento.pk}_{feita.data:%Y%m%d}_{qual}')


def _pode_registrar(user, servico):
    return pode(user, 'trator.operar') and (pode(user, 'trator.gerir') or servico.operador_id == user.pk)


@escrita_atomica
@requer('trator.operar')
def ordem_do_dia(request, servico_id):
    """Botão "Iniciar/Continuar" da agenda."""
    return redirect('executar', servico_id)


@escrita_atomica
@requer('trator.operar')
def executar(request, servico_id):
    """
    Tela do operador no celular. Funciona sem internet: cada registro fica guardado no aparelho e é enviado
    depois (static/trator/execucao.js e pedidos/fila.js). O servidor confere tudo de novo ao receber.
    """
    servico = get_object_or_404(Servico.objects.select_related(
        'cooperado', 'tipo', 'trator', 'implemento', 'operador', 'propriedade', 'talhao'), pk=servico_id)
    if not _pode_registrar(request.user, servico):
        raise PermissionDenied
    ordem = servicos.ordem_atual(servico)
    ultimo = Registro.objects.filter(ordem__servico=servico).order_by('-ordem__dia', '-em').first()
    inicio = ordem.registro(Registro.INICIO) if ordem else None
    estado = {
        'servico': servico.pk,
        'enviar': reverse('executar_enviar', args=[servico.pk]),
        'dia': ordem.dia if ordem else None,
        'proxima': ordem.proxima_etapa() if ordem else None,
        'horimetro': str(ultimo.horimetro if ultimo else (servico.trator.horimetro if servico.trator else '')),
        'horimetro_inicio': str(inicio.horimetro) if inicio else None,
        # Quantos registros o servidor já tem: o celular compara com o que registrou sem internet.
        'n': Registro.objects.filter(ordem__servico=servico).count(),
        # Vistoria da manhã dos equipamentos do serviço (o celular soma as que fez sem internet).
        'equipamentos': [{'id': str(e.pk), 'nome': e.nome} for e in (servico.trator, servico.implemento) if e],
        'vistorias': _estado_vistorias(),
    }
    formularios = [(etapa, nome, EtapaForm(etapa=etapa, perguntas=PerguntaChecklist.para(etapa, servico.tipo),
                                           auto_id=f'{etapa}_%s', initial={'continua': 'nao'}))
                   for etapa, nome in Registro.ETAPAS]
    return render(request, 'trator/executar.html', {
        **AREA, 'aba': 'agenda', 'servico': servico, 'ordem': ordem, 'estado': estado, 'formularios': formularios,
    })


@escrita_atomica
@requer('trator.operar')
@require_POST
def executar_enviar(request, servico_id):
    """Recebe um registro da fila do celular. Responde JSON; reenviar o mesmo registro (mesma chave) não duplica."""
    servico = get_object_or_404(Servico, pk=servico_id)
    chave = request.POST.get('chave', '')[:40]
    anterior=servicos.registro_ja_recebido(chave)
    if not _pode_registrar(request.user,servico):
        return JsonResponse({'ok':False,'erros':['Este serviço está com outro operador.']},status=403)
    if anterior and (anterior.usuario_id!=request.user.pk or anterior.ordem.servico_id!=servico.pk):
        return JsonResponse({'ok':False,'erros':['A chave de envio não pertence a este registro.']},status=400)
    if anterior:
        return JsonResponse({'ok': True, 'mensagens': ['Já tinha sido recebido.'], 'avisos': []})
    etapa = request.POST.get('etapa')
    ordem = servicos.ordem_atual(servico)
    try:
        if not _pode_registrar(request.user, servico):
            raise ValidationError('Este serviço está com outro operador.')
        if etapa not in dict(Registro.ETAPAS) or ordem is None:
            raise ValidationError('Este serviço não tem etapa para registrar agora.')
        if str(ordem.dia) != request.POST.get('dia'):
            raise ValidationError(f'Registro fora de ordem: o sistema está no dia {ordem.dia}.')
        form = EtapaForm(request.POST, request.FILES, etapa=etapa,
                         perguntas=PerguntaChecklist.para(etapa, servico.tipo))
        d = _validar(form)
        registro, avisos = servicos.registrar_etapa(
            ordem, request.user, etapa=etapa, chave=chave,
            capturado_em=parse_datetime(request.POST.get('capturado_em', '')),
            horimetro=d['horimetro'], latitude=d['latitude'], longitude=d['longitude'], precisao=d['precisao'],
            foto_trator=d['foto_trator'], foto_horimetro=d['foto_horimetro'], respostas=form.respostas(),
            observacoes=d['observacoes'], combustivel_litros=d.get('combustivel_litros'),
            combustivel_valor=d.get('combustivel_valor'), continua=d.get('continua') == 'sim',
            area_atendida=d.get('area_atendida'))
    except ValidationError as erro:
        return JsonResponse({'ok': False, 'erros': erro.messages}, status=400)
    return JsonResponse({'ok': True, 'mensagens': [f'OS {ordem.numero()}: {registro.get_etapa_display()} recebida.'],
                         'avisos': avisos})


# ─── App instalável (PWA) ────────────────────────────────────────────────────
# Servidos na raiz para valerem no site todo. Sem login: não têm dado de ninguém.

def service_worker(request):
    """Tela de execução sem internet, aviso de "sem internet" e envio da fila em segundo plano (Android)."""
    resposta = HttpResponse(render_to_string('trator/sw.js'), content_type='application/javascript')
    resposta['Cache-Control'] = 'no-cache'
    return resposta


def manifesto(request):
    resposta = HttpResponse(render_to_string('trator/manifest.webmanifest'), content_type='application/manifest+json')
    resposta['Cache-Control'] = 'no-cache'
    return resposta


def offline(request):
    return render(request, 'trator/offline.html')


@escrita_atomica
@requer('trator.ver')
def ordem_servico(request, ordem_id):
    ordem = get_object_or_404(OrdemServico.objects.select_related(
        'servico__cooperado', 'servico__tipo', 'servico__trator', 'servico__implemento', 'servico__operador',
        'servico__propriedade', 'servico__talhao'), pk=ordem_id)
    servico = ordem.servico
    aberta = ordem.status != OrdemServico.FINALIZADA and servico.status in (Servico.AGENDADO, Servico.ANDAMENTO)
    return render(request, 'trator/ordem.html', {
        **AREA, 'aba': 'agenda', 'ordem': ordem, 'servico': servico,
        'pode_registrar': aberta and _pode_registrar(request.user, servico),
        'registros': ordem.registros.select_related('usuario'),
    })


@escrita_atomica
@login_required
def ordem_imprimir(request, ordem_id):
    ordem = get_object_or_404(OrdemServico.objects.select_related(
        'servico__cooperado', 'servico__tipo', 'servico__trator', 'servico__implemento', 'servico__operador',
        'servico__propriedade', 'servico__talhao'), pk=ordem_id)
    if not _pode_ver(request.user, ordem.servico):
        raise Http404
    return render(request, 'trator/ordem_imprimir.html', {
        'ordem': ordem, 'servico': ordem.servico, 'registros': ordem.registros.select_related('usuario')})


@escrita_atomica
@login_required
def registro_foto(request, registro_id, qual):
    registro = get_object_or_404(Registro.objects.select_related('ordem__servico__cooperado'), pk=registro_id)
    if qual not in ('trator', 'horimetro') or not _pode_ver(request.user, registro.ordem.servico):
        raise Http404
    campo = registro.foto_trator if qual == 'trator' else registro.foto_horimetro
    return _arquivo(campo, f'OS_{registro.ordem.numero().replace("/", "-")}_{registro.etapa}_{qual}')


@escrita_atomica
@requer('trator.gerir')
def checklist(request, pergunta_id=None):
    pergunta = get_object_or_404(PerguntaChecklist, pk=pergunta_id) if pergunta_id else None
    form = PerguntaForm(request.POST or None, instance=pergunta)
    if request.method == 'POST':
        if form.is_valid():
            form.save()
            messages.success(request, 'Pergunta salva. Vale a partir do próximo registro.')
            return redirect('trator_checklist')
        _erros(request, form)
    return render(request, 'trator/checklist.html', {
        **AREA, 'aba': 'checklist', 'form': form, 'pergunta': pergunta,
        'perguntas': PerguntaChecklist.objects.prefetch_related('servicos', 'equipamentos'),
    })


def _pode_ver(user, servico):
    return servico.cooperado.user_id == user.pk or pode(user, 'trator.ver')


@escrita_atomica
@login_required
def servico_foto(request, servico_id):
    servico = get_object_or_404(Servico.objects.select_related('cooperado'), pk=servico_id)
    if not _pode_ver(request.user, servico):
        raise Http404
    return _arquivo(servico.foto, f'trator_{servico.numero:04d}-{servico.ano}')


@escrita_atomica
@login_required
def comprovante(request, servico_id):
    servico = get_object_or_404(Servico.objects.select_related(
        'cooperado', 'tipo', 'trator', 'implemento', 'operador', 'propriedade', 'talhao', 'conferido_por'),
        pk=servico_id, status=Servico.CONFERIDO)
    if not _pode_ver(request.user, servico):
        raise Http404
    return render(request, 'trator/comprovante.html', {'servico': servico})


# ─── Equipe: equipamentos e preços ───────────────────────────────────────────

@escrita_atomica
@requer('trator.ver')
def equipamentos(request):
    lista = list(Equipamento.objects.all())
    for e in lista:
        e.parado = e.manutencao_aberta()
    return render(request, 'trator/equipamentos.html', {**AREA, 'aba': 'equipamentos', 'equipamentos': lista})


@escrita_atomica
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


@escrita_atomica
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
        'vistorias': equipamento.vistorias.select_related('usuario')[:30],
        'ultimos': usos.select_related('cooperado', 'tipo').exclude(status__in=(Servico.CANCELADO, Servico.RECUSADO))
                       .order_by('-data_agendada')[:30],
    })


@escrita_atomica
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

@escrita_atomica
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
        'expediente': Configuracao.atual().descricao_expediente(),
        'abrir': request.method == 'POST' or request.GET.get('novo') == '1' or not lista.exists(),
    })


@escrita_atomica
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
    return render(request, 'trator/servico.html', {'servico': servico, 'como_equipe': False,
                                                   'ordens': _ordens(servico)})
