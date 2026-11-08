"""Telas dos recibos de entrega: preparação da semana, prévia, emissão, reimpressão, anulação, importação e modelos."""

from datetime import date, timedelta

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from pedidos.perfis import pode, requer

from . import importacao as imp
from . import servicos
from .models import Entrega, Escola, Importacao, ItemEntrega, Modalidade, ModeloRecibo, Recibo, Rede, Rota

AREA = {'area': 'recibos'}


def _mensagens(request, erro):
    for texto in erro.messages:
        messages.error(request, texto)


def _rede(request):
    codigo = request.GET.get('rede') or request.POST.get('rede') or Rede.MUNICIPAL_GRAVATAI
    return get_object_or_404(Rede, codigo=codigo)


def _data(request, rede):
    texto = request.GET.get('data') or request.POST.get('data')
    if texto:
        try:
            return date.fromisoformat(texto)
        except ValueError:
            raise Http404
    ultima = Entrega.objects.filter(rede=rede).order_by('-data').values_list('data', flat=True).first()
    return ultima or timezone.localdate()


def _pdf(conteudo, nome):
    resposta = HttpResponse(conteudo, content_type='application/pdf')
    resposta['Content-Disposition'] = f'inline; filename="{nome}"'
    return resposta


def _filtrar(esperados, request):
    modalidade, rota, escola = request.GET.get('modalidade'), request.GET.get('rota'), request.GET.get('entrega')
    lista = esperados
    if modalidade:
        lista = [e for e in lista if str(e['entrega'].modalidade_id) == modalidade]
    if rota:
        lista = [e for e in lista if str(e['dados']['rota']) == rota]
    if escola:
        lista = [e for e in lista if str(e['entrega'].pk) == escola]
    return lista


@requer('recibos.ver')
def painel(request):
    rede = _rede(request)
    dia = _data(request, rede)
    esperado = servicos.recibos_esperados(rede, dia)
    itens = _filtrar(esperado['itens'], request)
    return render(request, 'recibos/painel.html', {
        **AREA, 'rede': rede, 'redes': Rede.objects.filter(ativa=True), 'data': dia, 'esperado': esperado,
        'itens': itens, 'consolidacao': servicos.consolidacoes(esperado['itens']) if esperado['itens'] else None,
        'modalidades': rede.modalidades.all(), 'rotas': rede.rotas.all(),
        'canceladas': Entrega.objects.filter(rede=rede, data=dia, status=Entrega.CANCELADA).select_related('escola'),
        'anulados': Recibo.objects.filter(rede=rede, data=dia, status=Recibo.ANULADO).select_related('escola'),
        'pode_emitir': pode(request.user, 'recibos.emitir'), 'pode_anular': pode(request.user, 'recibos.anular'),
        'pode_preparar': pode(request.user, 'recibos.preparar'), 'filtro': request.GET.urlencode()})


@requer('recibos.ver')
def previa(request):
    rede = _rede(request)
    dia = _data(request, rede)
    modelo = None
    if request.GET.get('modelo'):
        modelo = get_object_or_404(ModeloRecibo, pk=request.GET['modelo'])
    entregas = [e['entrega'] for e in _filtrar(servicos.recibos_esperados(rede, dia)['itens'], request)]
    try:
        return _pdf(servicos.pdf_previa(rede, dia, entregas=entregas, modelo=modelo), f'previa_recibos_{dia:%Y%m%d}.pdf')
    except (ValidationError, ValueError) as erro:
        messages.error(request, ' '.join(getattr(erro, 'messages', [str(erro)])))
        return redirect(f'{reverse("recibos")}?rede={rede.codigo}&data={dia.isoformat()}')


@requer('recibos.emitir')
def emitir(request):
    if request.method != 'POST':
        raise Http404
    rede = _rede(request)
    dia = _data(request, rede)
    ids = request.POST.getlist('entrega')
    entregas = list(Entrega.objects.filter(pk__in=ids, rede=rede, data=dia)) if ids else None
    try:
        emitidos, pulados = servicos.emitir(rede, dia, request.user, entregas=entregas,
                                            aceitar_variante_longa=bool(request.POST.get('variante_longa')))
    except ValidationError as erro:
        _mensagens(request, erro)
    else:
        if emitidos:
            messages.success(request, f'{len(emitidos)} recibo(s) emitido(s): nº {emitidos[0].numero} a {emitidos[-1].numero}.')
        for entrega, motivo in pulados:
            messages.warning(request, f'{entrega.escola} ({entrega.modalidade}): não emitido — {motivo}')
    return redirect(f'{reverse("recibos")}?rede={rede.codigo}&data={dia.isoformat()}')


@requer('recibos.ver')
def imprimir(request):
    """PDF dos recibos EMITIDOS (cópia congelada): todos da data, por modalidade, por rota ou um só."""
    rede = _rede(request)
    dia = _data(request, rede)
    recibos = Recibo.objects.filter(rede=rede, data=dia, status=Recibo.EMITIDO).select_related('modelo')
    filtros = {}
    for campo in ('recibo', 'modalidade', 'rota'):
        texto = request.GET.get(campo)
        if not texto:     # Opções "todas" dos filtros do painel.
            continue
        if not texto.isascii() or not texto.isdigit() or len(texto) > 19:
            raise Http404('Filtro inválido.')
        valor = int(texto)
        if not 0 < valor <= 2**63 - 1:
            raise Http404('Filtro inválido.')
        filtros[campo] = valor
    if 'recibo' in filtros:
        # ID explícito precisa pertencer à rede, data e situação selecionadas.
        get_object_or_404(recibos, pk=filtros['recibo'])
        recibos = recibos.filter(pk=filtros['recibo'])
    if 'modalidade' in filtros:
        modalidade = get_object_or_404(Modalidade, pk=filtros['modalidade'], rede=rede)
        recibos = recibos.filter(modalidade=modalidade)
    if 'rota' in filtros:
        # O painel filtra pelo número histórico da rota, não pelo seu PK.
        get_object_or_404(Rota, rede=rede, numero=filtros['rota'])
        recibos = [r for r in recibos if str(r.dados.get('rota')) == str(filtros['rota'])]
    try:
        return _pdf(servicos.pdf_emitidos(sorted(recibos, key=lambda r: r.numero)), f'recibos_{dia:%Y%m%d}.pdf')
    except ValidationError as erro:
        _mensagens(request, erro)
        return redirect(f'{reverse("recibos")}?rede={rede.codigo}&data={dia.isoformat()}')


@requer('recibos.anular')
def anular(request, recibo_id):
    if request.method != 'POST':
        raise Http404
    recibo = get_object_or_404(Recibo, pk=recibo_id)
    try:
        servicos.anular(recibo, request.user, request.POST.get('motivo'))
        messages.success(request, f'Recibo {recibo.numero} anulado. A entrega pode receber um novo recibo.')
    except ValidationError as erro:
        _mensagens(request, erro)
    return redirect(f'{reverse("recibos")}?rede={recibo.rede.codigo}&data={recibo.data.isoformat()}')


@requer('recibos.ver')
def entrega(request, entrega_id):
    e = get_object_or_404(Entrega.objects.select_related('escola', 'modalidade', 'rota', 'rede'), pk=entrega_id)
    if request.method == 'POST':
        if not pode(request.user, 'recibos.preparar'):
            raise Http404
        acao, motivo = request.POST.get('acao'), request.POST.get('motivo')
        try:
            if acao == 'ajustar':
                item = get_object_or_404(ItemEntrega, pk=request.POST.get('item'), entrega=e)
                servicos.ajustar_item(item, request.POST.get('quantidade', '').replace(',', '.'), motivo, request.user)
            elif acao == 'cancelar':
                servicos.cancelar_entrega(e, motivo, request.user)
            elif acao == 'rota':
                servicos.trocar_rota(e, get_object_or_404(Rota, pk=request.POST.get('rota'), rede=e.rede), motivo,
                                     request.user)
            else:
                raise Http404
            messages.success(request, 'Entrega atualizada.')
        except (ValidationError, ValueError, ArithmeticError) as erro:
            _mensagens(request, erro if isinstance(erro, ValidationError) else ValidationError(str(erro)))
        return redirect('recibos_entrega', entrega_id=e.pk)
    return render(request, 'recibos/entrega.html', {
        **AREA, 'e': e, 'itens': e.itens.select_related('produto'), 'rotas': e.rede.rotas.filter(ativa=True),
        'recibos': e.recibos.all(), 'historico': e.history.all()[:20],
        'pode_preparar': pode(request.user, 'recibos.preparar')})


@requer('recibos.importar')
def importar(request):
    rede = _rede(request)
    if request.method == 'POST':
        arquivo = request.FILES.get('arquivo')
        tipo = request.POST.get('tipo')
        if not arquivo or tipo not in dict(Importacao.TIPOS) or not arquivo.name.lower().endswith('.xlsx'):
            messages.error(request, 'Envie a planilha .xlsx e escolha o tipo.')
        elif arquivo.size > 30 * 1024 * 1024:
            messages.error(request, 'A planilha passa de 30 MB.')
        else:
            importacao, nova = imp.receber_arquivo(rede, tipo, arquivo.name, arquivo.read(), request.user)
            if not nova:
                messages.info(request, 'Este mesmo arquivo já tinha sido recebido: nada foi importado de novo.')
            return redirect('recibos_importacao', importacao_id=importacao.pk)
    return render(request, 'recibos/importar.html', {
        **AREA, 'rede': rede, 'redes': Rede.objects.filter(ativa=True),
        'importacoes': Importacao.objects.filter(rede=rede)[:30]})


@requer('recibos.importar')
def importacao(request, importacao_id):
    i = get_object_or_404(Importacao, pk=importacao_id)
    conteudo = i.arquivo.open('rb').read()
    plano, erro = None, ''
    try:
        if i.tipo == Importacao.SEMANA:
            plano = imp.planejar_semana(i.rede, imp.ler_semana(conteudo))
        else:
            plano = imp.planejar_cadastros(i.rede, imp.ler_cadastros(conteudo))
    except ValidationError as e:
        erro = ' '.join(e.messages)
    if request.method == 'POST' and plano is not None:
        try:
            if request.POST.get('acao') == 'nomes':
                n = 0
                for k, nome in enumerate(plano.get('nao_identificadas', [])):
                    escolha = request.POST.get(f'nome_{k}')
                    if escolha:
                        imp.confirmar_nome(i.rede, nome['nome'], get_object_or_404(Escola, pk=escolha, rede=i.rede),
                                           request.user)
                        n += 1
                messages.success(request, f'{n} nome(s) confirmado(s).')
            elif request.POST.get('acao') == 'descartar':
                i.status = Importacao.DESCARTADA
                i.save()
                messages.info(request, 'Importação descartada (o arquivo continua guardado).')
            elif i.tipo == Importacao.SEMANA:
                imp.aplicar_semana(i, request.user, request.POST.get('motivo', ''))
                messages.success(request, 'Semana importada.')
                return redirect(f'{reverse("recibos")}?rede={i.rede.codigo}&data={plano["semana"].isoformat()}')
            else:
                decisoes = {l['escola']: request.POST.get(f'decisao_{n}') for n, l in enumerate(plano['confirmar'])
                            if request.POST.get(f'decisao_{n}')}
                resumo = imp.aplicar_cadastros(i, request.user, decisoes)
                messages.success(request, f'Cadastro aplicado: {resumo}.')
        except ValidationError as e:
            _mensagens(request, e)
        return redirect('recibos_importacao', importacao_id=i.pk)
    return render(request, 'recibos/importacao.html', {**AREA, 'i': i, 'plano': plano, 'erro': erro,
                                                       'escolas': i.rede.escolas.order_by('nome')})


@requer('recibos.ver')
def modelos(request):
    if request.method == 'POST':
        if not pode(request.user, 'recibos.modelos'):
            raise Http404
        modelo = get_object_or_404(ModeloRecibo, pk=request.POST.get('modelo'))
        try:
            servicos.publicar_modelo(modelo, request.user)
            messages.success(request, f'{modelo}: publicado.')
        except ValidationError as erro:
            _mensagens(request, erro)
        return redirect('recibos_modelos')
    return render(request, 'recibos/modelos.html', {
        **AREA, 'modelos': ModeloRecibo.objects.select_related('rede', 'publicado_por'),
        'pode_publicar': pode(request.user, 'recibos.modelos'), 'hoje': timezone.localdate() - timedelta(days=0)})
