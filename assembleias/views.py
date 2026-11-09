"""
Telas das reuniões e assembleias.

'assembleias.ver' consulta; 'assembleias.editar' cria, convoca, registra presença e escreve a ata;
'assembleias.configurar' muda os modelos e os dados da cooperativa. Ata assinada fica travada: só reabre com motivo.
"""

from datetime import date, time

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from pedidos.projecao_interface import render, escrita_atomica
from django.utils import timezone

from cooperados.views import _erros
from fornecimentos.views import _mensagens
from pedidos.perfis import pode, requer
from pedidos.views import _arquivo

from . import padroes, servicos
from .forms import (LivroForm, AtaAssinadaForm, CooperativaForm, EncontroForm, ItemPautaForm, ModeloForm, NovoEncontroForm)
from cooperados.models import Setor

from .models import Cooperativa, Encontro, ItemPauta, Livro, Modelo, ReuniaoPreparatoria

AREA = {'area': 'assembleias'}


@escrita_atomica
@requer('assembleias.ver')
def encontros(request):
    tipo = request.GET.get('tipo', '')
    ano = request.GET.get('ano', '')
    lista = Encontro.objects.annotate(n_presentes=Count('presencas', filter=Q(presencas__presente=True)))
    if tipo in dict(Encontro.TIPOS):
        lista = lista.filter(tipo=tipo)
    if ano.isdigit():
        lista = lista.filter(data__year=int(ano))
    hoje = timezone.localdate()
    return render(request, 'assembleias/lista.html', {
        **AREA, 'aba': 'encontros', 'encontros': lista[:200], 'tipo': tipo, 'ano': ano, 'tipos': Encontro.TIPOS,
        'hoje': hoje, 'proximos': Encontro.objects.filter(data__gte=hoje).exclude(status=Encontro.ASSINADA)[:5],
        'a_assinar': Encontro.objects.filter(status=Encontro.REALIZADA).count(),
        'anos': sorted({d.year for d in Encontro.objects.dates('data', 'year')} | {hoje.year}, reverse=True),
    })


@escrita_atomica
@requer('assembleias.editar')
def encontro_novo(request):
    form = NovoEncontroForm(request.POST or None, initial={'tipo': request.GET.get('tipo', Encontro.AGO)})
    if request.method == 'POST':
        if form.is_valid():
            d = form.cleaned_data
            try:
                encontro = servicos.criar_encontro(usuario=request.user, tipo=d['tipo'], data=d['data'],
                                                   hora=d['hora'], local=d['local'], titulo=d['titulo'],
                                                   planejamento=d['planejamento'], extraordinaria=d['extraordinaria'])
            except ValidationError as erro:
                _mensagens(request, erro)
            else:
                messages.success(request, f'{encontro} criada, com a pauta padrão e a lista de presença.')
                return redirect('encontro', encontro.pk)
        else:
            _erros(request, form)
    return render(request, 'assembleias/novo.html', {**AREA, 'aba': 'encontros', 'form': form})


def _acao(request, encontro):
    """Executa a ação do formulário enviado na tela do encontro. Devolve o texto de sucesso."""
    acao = request.POST.get('acao')
    if encontro.travada() and acao != 'reabrir':
        raise ValidationError('A ata está assinada e arquivada. Reabra com um motivo para mudar algo.')
    if acao == 'dados':
        form = EncontroForm(request.POST, instance=encontro)
        if not form.is_valid():
            raise ValidationError([f'{form.fields[c].label}: {e}' for c, erros in form.errors.items() for e in erros])
        form.save()
        return 'Dados salvos.'
    if acao == 'pauta_nova':
        titulo = request.POST.get('titulo', '').strip()
        if not titulo:
            raise ValidationError('Escreva o assunto.')
        ordem = (encontro.pauta.order_by('-ordem').values_list('ordem', flat=True).first() or 0) + 1
        ItemPauta.objects.create(encontro=encontro, titulo=titulo, ordem=ordem)
        return 'Item incluído na pauta.'
    if acao in ('pauta_item', 'pauta_remover'):
        item = get_object_or_404(encontro.pauta, pk=request.POST.get('item'))
        if acao == 'pauta_remover':
            item.delete()
            return 'Item retirado da pauta.'
        form = ItemPautaForm(request.POST, instance=item, prefix=f'i{item.pk}')
        if not form.is_valid():
            raise ValidationError([f'{form.fields[c].label}: {e}' for c, erros in form.errors.items() for e in erros])
        form.save()
        return 'Item da pauta salvo.'
    if acao == 'prep_nova':
        setor = get_object_or_404(Setor, pk=request.POST.get('setor'), ativo=True)
        try:
            data = date.fromisoformat(request.POST.get('data', ''))
            hora = time.fromisoformat(request.POST['hora']) if request.POST.get('hora') else None
        except ValueError:
            raise ValidationError('Informe a data (e a hora, se houver) da reunião preparatória.')
        ReuniaoPreparatoria.objects.update_or_create(encontro=encontro, setor=setor, defaults={
            'data': data, 'hora': hora, 'local': request.POST.get('local', '').strip()})
        return f'Reunião preparatória do setor {setor} registrada.'
    if acao in ('prep_remover', 'prep_realizada'):
        reuniao = get_object_or_404(encontro.preparatorias, pk=request.POST.get('reuniao'))
        if acao == 'prep_remover':
            reuniao.delete()
            return 'Reunião preparatória retirada.'
        reuniao.realizada = True
        reuniao.save()
        return 'Reunião preparatória marcada como realizada.'
    if acao == 'presenca':
        justificativas = {int(k[5:]): v for k, v in request.POST.items() if k.startswith('just_') and k[5:].isdigit()}
        servicos.registrar_presencas(encontro, request.POST.getlist('presente'),
                                     request.POST.get('convidados', '').splitlines(), justificativas)
        return f'Presença registrada: {encontro.presentes()} presentes.'
    if acao == 'convocar':
        servicos.convocar_no_portal(encontro, request.user)
        return 'Convocação publicada no portal dos cooperados.'
    if acao == 'gerar_ata':
        encontro.texto = servicos.gerar_ata(encontro)
        encontro._change_reason = 'texto da ata gerado do modelo'
        encontro.save()
        return 'Texto da ata gerado do modelo, com os dados atuais.'
    if acao == 'salvar_ata':
        encontro.texto = request.POST.get('texto', '')
        encontro._change_reason = 'texto da ata editado'
        encontro.save()
        return 'Ata salva.'
    if acao == 'encerrar':
        servicos.encerrar(encontro, request.user)
        return 'Encontro realizado. Imprima a ata para assinar.'
    if acao == 'assinar':
        form = AtaAssinadaForm(request.POST, request.FILES)
        if not form.is_valid():
            raise ValidationError(form.errors.get('arquivo', ['Anexe o arquivo.']))
        servicos.arquivar_assinada(encontro, request.user, form.cleaned_data['arquivo'])
        return 'Ata assinada e arquivada.'
    if acao == 'reabrir':
        servicos.reabrir(encontro, request.user, request.POST.get('motivo'))
        return 'Ata reaberta.'
    raise Http404


@escrita_atomica
@requer('assembleias.ver')
def encontro(request, encontro_id):
    encontro = get_object_or_404(Encontro.objects.select_related('planejamento', 'aviso'), pk=encontro_id)
    if request.method == 'POST':
        if not pode(request.user, 'assembleias.editar'):
            raise PermissionDenied
        try:
            texto = _acao(request, encontro)
        except ValidationError as erro:
            _mensagens(request, erro)
        else:
            messages.success(request, texto)
            return redirect(f'{request.path}#{request.POST.get("ancora", "")}' if request.POST.get('ancora')
                            else request.path)
    presencas = list(encontro.presencas.select_related('cooperado'))
    itens = [(item, ItemPautaForm(instance=item, prefix=f'i{item.pk}')) for item in encontro.pauta.all()]
    try:
        edital = servicos.gerar_edital(encontro)
    except ValidationError:
        edital = ''
    return render(request, 'assembleias/encontro.html', {
        **AREA, 'aba': 'encontros', 'encontro': encontro, 'form': EncontroForm(instance=encontro),
        'itens': itens, 'presencas': presencas, 'edital': edital,
        'avisos': servicos.avisos_da_convocacao(encontro), 'avisos_ata': servicos.avisos_da_ata(encontro),
        'orientacao_age': padroes.ORIENTACAO_AGE if encontro.tipo == Encontro.AGE else '',
        'regra_do_quorum': encontro.regra_do_quorum(),
        'texto_modelo': servicos.gerar_ata(encontro) if not encontro.texto.strip() else '',
        'quorum': encontro.quorum(), 'presentes': encontro.presentes(), 'aptos': encontro.total_aptos(),
        'assinar': AtaAssinadaForm(),
        'preparatorias': encontro.preparatorias.select_related('setor'),
        'setores': Setor.objects.filter(ativo=True),
    })


def _documento(request, encontro_id, tipo):
    encontro = get_object_or_404(Encontro, pk=encontro_id)
    if tipo == 'edital':
        titulo, texto = 'Edital de convocação', servicos.gerar_edital(encontro)
    else:
        titulo, texto = 'Ata', encontro.texto or servicos.gerar_ata(encontro)
    return render(request, 'assembleias/documento.html', {
        'encontro': encontro, 'titulo': titulo, 'texto': texto, 'cooperativa': Cooperativa.atual(),
        'rascunho': tipo == 'ata' and encontro.status != Encontro.ASSINADA})


@escrita_atomica
@requer('assembleias.ver')
def imprimir_edital(request, encontro_id):
    return _documento(request, encontro_id, 'edital')


@escrita_atomica
@requer('assembleias.ver')
def imprimir_ata(request, encontro_id):
    return _documento(request, encontro_id, 'ata')


@escrita_atomica
@requer('assembleias.ver')
def imprimir_presenca(request, encontro_id):
    """Lista de presença para assinar: todos os cooperados em condições de votar, com campo de assinatura."""
    encontro = get_object_or_404(Encontro, pk=encontro_id)
    return render(request, 'assembleias/presenca_imprimir.html', {
        'encontro': encontro, 'cooperativa': Cooperativa.atual(),
        'presencas': encontro.presencas.select_related('cooperado').order_by('nome'),
        'linhas_extras': range(8)})


@escrita_atomica
@login_required
def ata_arquivo(request, encontro_id):
    if not pode(request.user, 'assembleias.ver'):
        raise Http404
    return _arquivo(get_object_or_404(Encontro, pk=encontro_id).arquivo, f'ata_{encontro_id}')


@escrita_atomica
@requer('assembleias.configurar')
def cooperativa(request):
    form = CooperativaForm(request.POST or None, instance=Cooperativa.atual())
    if request.method == 'POST':
        if form.is_valid():
            form.save()
            messages.success(request, 'Dados da cooperativa salvos. Valem para os próximos editais e atas.')
            return redirect('assembleias_cooperativa')
        _erros(request, form)
    return render(request, 'assembleias/cooperativa.html', {**AREA, 'aba': 'cooperativa', 'form': form})


@escrita_atomica
@requer('assembleias.ver')
def modelos(request):
    return render(request, 'assembleias/modelos.html', {
        **AREA, 'aba': 'modelos', 'modelos': Modelo.objects.filter(ativo=True), 'campos': servicos.CAMPOS})


@escrita_atomica
@requer('assembleias.configurar')
def modelo_form(request, modelo_id):
    modelo = get_object_or_404(Modelo, pk=modelo_id)
    form = ModeloForm(request.POST or None, instance=modelo)
    if request.method == 'POST':
        if form.is_valid():
            form.save()
            messages.success(request, f'{modelo.nome} salvo. Vale para os próximos encontros.')
            return redirect('assembleias_modelos')
        _erros(request, form)
    return render(request, 'assembleias/modelo_form.html', {
        **AREA, 'aba': 'modelos', 'form': form, 'modelo': modelo, 'campos': servicos.CAMPOS})


@escrita_atomica
@requer('assembleias.ver')
def livros(request):
    lista = list(Livro.objects.all())
    faltam = [nome for tipo, nome in Livro.TIPOS if not any(l.tipo == tipo and l.em_uso() for l in lista)]
    return render(request, 'assembleias/livros.html', {
        **AREA, 'aba': 'livros', 'livros': lista, 'faltam': faltam,
        'fonte_oficial': 'As atas, a lista de presença e o Livro de Matrícula podem ser impressos pelo sistema para colar ou '
                         'encadernar; o sistema controla os termos e o que falta.'})


@escrita_atomica
@requer('assembleias.editar')
def livro_form(request, livro_id=None):
    livro = get_object_or_404(Livro, pk=livro_id) if livro_id else None
    form = LivroForm(request.POST or None, instance=livro)
    if request.method == 'POST':
        if form.is_valid():
            form.save()
            messages.success(request, 'Livro salvo.')
            return redirect('assembleias_livros')
        _erros(request, form)
    return render(request, 'assembleias/livro_form.html', {**AREA, 'aba': 'livros', 'form': form, 'livro': livro})
