"""Frete da SMED (transportadora por kg): romaneio e pacote por data, apuração do período e cadastros. Django."""
from datetime import date, timedelta

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from pedidos.models import Produto
from pedidos.perfis import pode, requer
from recibos.models import Rede

from . import frete_smed as fs
from .models import AjusteFrete, ApuracaoFrete, PesoProduto, PrecoFrete, Transportadora

AREA = {'area': 'recibos'}


def _data(texto, padrao=None):
    try:
        return date.fromisoformat(texto) if texto else padrao
    except ValueError:
        return padrao


def _dec(texto):
    from decimal import Decimal, InvalidOperation
    try:
        return Decimal(str(texto).replace(',', '.')) if str(texto or '').strip() else None
    except InvalidOperation:
        raise ValidationError(f'Número inválido: {texto}')


def _transportadora(request):
    lista = Transportadora.objects.filter(ativa=True).select_related('rede')
    t = lista.filter(pk=request.GET.get('t') or request.POST.get('t') or 0).first() or lista.first()
    return t, lista


def _erros(request, erro):
    for m in getattr(erro, 'messages', [str(erro)]):
        messages.error(request, m)


@requer('recibos.ver')
def romaneio(request):
    t, lista = _transportadora(request)
    rede = t.rede if t else Rede.objects.filter(codigo=Rede.MUNICIPAL_GRAVATAI).first()
    dia = _data(request.GET.get('data') or request.POST.get('data'), timezone.localdate())
    if request.method == 'POST' and request.POST.get('acao') == 'email':
        if not pode(request.user, 'recibos.preparar') or t is None:
            raise Http404
        try:
            rotas = fs.enviar_pacote(t, dia, request.user)
            messages.success(request, f'Recibos e romaneio de {len(rotas)} rota(s) enviados para {t.email}.')
        except ValidationError as erro:
            _erros(request, erro)
        except Exception as erro:  # SMTP
            messages.error(request, f'O e-mail não saiu: {erro}')
        return redirect(f'{request.path}?data={dia}&t={t.pk}')
    if request.GET.get('formato') == 'zip':
        conteudo, _, _ = fs.pacote(rede, dia, t)
        r = HttpResponse(conteudo, content_type='application/zip')
        r['Content-Disposition'] = f'attachment; filename="coopema_entrega_{dia:%Y%m%d}.zip"'
        return r
    rotas, sem_peso = fs.romaneio(rede, dia)
    if request.GET.get('formato') == 'pdf':
        r = HttpResponse(fs.romaneio_pdf(rede, dia, rotas, t), content_type='application/pdf')
        r['Content-Disposition'] = f'inline; filename="romaneio_{dia:%Y%m%d}.pdf"'
        return r
    return render(request, 'entregas/frete_romaneio.html', {
        **AREA, 'aba': 'romaneio', 't': t, 'transportadoras': lista, 'dia': dia, 'rotas': rotas, 'sem_peso': sem_peso,
        'total': sum((r['kg'] for r in rotas), fs.ZERO), 'preparar': pode(request.user, 'recibos.preparar')})


@requer('recibos.ver')
def apuracao(request):
    t, lista = _transportadora(request)
    hoje = timezone.localdate()
    inicio_padrao = (hoje.replace(day=1) - timedelta(days=1)).replace(day=1)
    inicio = _data(request.GET.get('de') or request.POST.get('de'), inicio_padrao)
    fim = _data(request.GET.get('ate') or request.POST.get('ate'), hoje.replace(day=1) - timedelta(days=1))
    if request.method == 'POST' and t is not None:
        acao = request.POST.get('acao')
        try:
            if acao == 'ajuste':
                if not pode(request.user, 'recibos.preparar'):
                    raise Http404
                kg, valor = _dec(request.POST.get('kg')), _dec(request.POST.get('valor'))
                motivo = (request.POST.get('motivo') or '').strip()
                if not (kg or valor) or len(motivo) < 5:
                    raise ValidationError('Informe kg ou valor (+ ou −) e o motivo acertado com a transportadora.')
                rota = request.POST.get('rota')
                AjusteFrete.objects.create(transportadora=t, data=_data(request.POST.get('data_ajuste'), fim),
                                           rota=int(rota) if (rota or '').isdigit() else None, kg=kg, valor=valor,
                                           motivo=motivo[:300], registrado_por=request.user)
                messages.success(request, 'Ajuste registrado (entra na apuração do período).')
            elif acao == 'tirar_ajuste':
                if not pode(request.user, 'recibos.preparar'):
                    raise Http404
                a = get_object_or_404(AjusteFrete, pk=request.POST.get('ajuste'), apuracao__isnull=True)
                a.delete()
                messages.success(request, 'Ajuste removido.')
            elif acao == 'fechar':
                if not pode(request.user, 'entregas.pagar'):
                    raise Http404
                ap = fs.fechar(t, inicio, fim, request.user)
                messages.success(request, f'Apuração fechada: R$ {ap.valor}. A conta a pagar está no financeiro.')
            elif acao == 'cancelar':
                if not pode(request.user, 'entregas.pagar'):
                    raise Http404
                fs.cancelar(get_object_or_404(ApuracaoFrete, pk=request.POST.get('apuracao')), request.user,
                            request.POST.get('motivo'))
                messages.success(request, 'Apuração cancelada; os ajustes voltaram a ficar abertos.')
            else:
                raise Http404
        except ValidationError as erro:
            _erros(request, erro)
        return redirect(f'{request.path}?t={t.pk}&de={inicio}&ate={fim}')
    a = fs.apurar(t, inicio, fim) if t else None
    fechadas = list(ApuracaoFrete.objects.filter(transportadora=t).order_by('-inicio')[:24]) if t else []
    for ap in fechadas:
        ap.mov = fs.movimento(ap)
    return render(request, 'entregas/frete_apuracao.html', {
        **AREA, 'aba': 'apuracao', 't': t, 'transportadoras': lista, 'a': a, 'inicio': inicio, 'fim': fim,
        'fechadas': fechadas, 'preparar': pode(request.user, 'recibos.preparar'),
        'pagar': pode(request.user, 'entregas.pagar')})


@requer('recibos.ver')
def cadastros(request):
    t, lista = _transportadora(request)
    pode_editar = pode(request.user, 'recibos.configurar')
    if request.method == 'POST':
        if not pode_editar:
            raise Http404
        g, acao = request.POST.get, request.POST.get('acao')
        try:
            if acao == 'transportadora':
                obj = Transportadora.objects.filter(pk=g('id') or 0).first() or Transportadora(
                    rede=Rede.objects.get(codigo=Rede.MUNICIPAL_GRAVATAI))
                for campo in ('nome', 'documento', 'email', 'telefone', 'observacoes'):
                    setattr(obj, campo, (g(campo) or '').strip())
                if not obj.nome:
                    raise ValidationError('Informe o nome da transportadora.')
                obj.ativa = g('ativa', 'on') == 'on'
                obj._history_user = request.user
                obj.full_clean()
                obj.save()
                t = obj
                messages.success(request, 'Transportadora salva.')
            elif acao == 'preco' and t:
                preco = _dec(g('preco_kg'))
                inicio = _data(g('inicio'))
                if not preco or not inicio:
                    raise ValidationError('Informe o R$ por kg e a data de início.')
                anterior = fs.preco_vigente(t, inicio)
                if anterior and anterior.inicio < inicio and anterior.fim is None:
                    anterior.fim = inicio - timedelta(days=1)
                    anterior.save()
                PrecoFrete.objects.create(transportadora=t, preco_kg=preco, inicio=inicio, fonte=(g('fonte') or '')[:200])
                messages.success(request, 'Preço por kg cadastrado.')
            elif acao == 'peso' and t:
                fator = _dec(g('kg'))
                unidade = (g('unidade') or '').strip().upper()
                if not fator or not unidade:
                    raise ValidationError('Informe a unidade e o kg por unidade.')
                PesoProduto.objects.update_or_create(
                    rede=t.rede, produto=get_object_or_404(Produto, pk=g('produto')), unidade=unidade,
                    defaults={'kg_por_unidade': fator, 'fonte': (g('fonte') or '')[:200]})
                messages.success(request, 'Peso salvo.')
            elif acao == 'tirar_peso':
                get_object_or_404(PesoProduto, pk=g('peso')).delete()
                messages.success(request, 'Peso removido.')
            else:
                raise Http404
        except ValidationError as erro:
            _erros(request, erro)
        return redirect(f'{request.path}?t={t.pk}' if t else request.path)
    return render(request, 'entregas/frete_cadastros.html', {
        **AREA, 'aba': 'cadastros', 't': t, 'transportadoras': lista, 'editar': pode_editar,
        'precos': t.precos.all() if t else [], 'produtos': Produto.objects.filter(ativo=True).order_by('nome'),
        'pesos': PesoProduto.objects.filter(rede=t.rede).select_related('produto') if t else []})
