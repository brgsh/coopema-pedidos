"""Nota de venda da SMED a partir dos recibos emitidos. Tela do Django (fora de /notas/, que a interface nova serve)."""
from datetime import date, timedelta

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from pedidos.perfis import requer
from recibos.models import Modalidade, Rede

from . import servicos
from .models import SAIDA, RegraFiscal


def _data(texto, padrao):
    try:
        return date.fromisoformat(texto) if texto else padrao
    except ValueError:
        return padrao


@requer('fiscal.emitir')
def nota_da_smed(request):
    fonte = request.POST if request.method == 'POST' else request.GET
    redes = Rede.objects.filter(ativa=True, comprador__isnull=False)
    rede = redes.filter(pk=fonte.get('rede') or 0).first() or redes.filter(codigo=Rede.MUNICIPAL_GRAVATAI).first()
    modalidades = Modalidade.objects.filter(rede=rede).order_by('ordem') if rede else Modalidade.objects.none()
    modalidade = modalidades.filter(pk=fonte.get('modalidade') or 0).first()
    hoje = timezone.localdate()
    inicio = _data(fonte.get('de'), hoje - timedelta(days=hoje.weekday() + 7))
    fim = _data(fonte.get('ate'), inicio + timedelta(days=6))
    recibos = servicos.recibos_sem_nota(rede, modalidade, inicio, fim) if rede and modalidade else []
    regras = RegraFiscal.objects.filter(ativa=True, tipo=SAIDA, finalidade=1)
    if request.method == 'POST' and modalidade:
        escolhidos = [r for r in recibos if str(r.pk) in request.POST.getlist('recibo')]
        try:
            regra = regras.filter(pk=request.POST.get('regra') or 0).first()
            if regra is None:
                raise ValidationError('Escolha a operação.')
            nota = servicos.nota_da_smed(rede, modalidade, regra, request.user, escolhidos)
        except ValidationError as erro:
            for m in erro.messages:
                messages.error(request, m)
        else:
            messages.success(request, f'Nota criada com {len(escolhidos)} recibo(s): confira os itens e prepare. '
                                      'Depois de autorizada, informe o número em "Empenhos e NFs da semana".')
            return redirect(reverse('fiscal_nota', args=[nota.pk]))
    somas, sem_preco = servicos.itens_dos_recibos(rede, recibos) if recibos else ({}, [])
    previa = [{'produto': p, 'preco': preco, 'quantidade': q, 'total': (q * preco).quantize(preco.__class__('0.01'))}
              for (p, preco), q in sorted(somas.items(), key=lambda kv: kv[0][0].nome)]
    return render(request, 'fiscal/nota_smed.html', {
        'redes': redes, 'rede': rede, 'modalidades': modalidades, 'modalidade': modalidade, 'inicio': inicio,
        'fim': fim, 'recibos': recibos, 'previa': previa, 'sem_preco': sem_preco,
        'total': sum((l['total'] for l in previa), 0), 'regras': regras,
        'sugerida': regras.exclude(modelo_observacoes='').first(), 'pendente': servicos.pendente()})


@requer('fiscal.emitir')
def nota_dos_pedidos(request):
    """Várias entregas da mesma escola numa nota só (fora de /notas/, que a interface nova serve)."""
    from decimal import Decimal
    from pedidos.models import Cliente
    fonte = request.POST if request.method == 'POST' else request.GET
    clientes = Cliente.objects.filter(fiscal__isnull=False).order_by('nome')
    cliente = clientes.filter(pk=fonte.get('cliente') or 0).first()
    pedidos = (list(servicos.pedidos_sem_nota(cliente).select_related('cliente').prefetch_related('itens__produto')
                    .order_by('data_entrega')) if cliente else [])
    regras = RegraFiscal.objects.filter(ativa=True, tipo=SAIDA, finalidade=1)
    if request.method == 'POST' and cliente:
        escolhidos = [p for p in pedidos if str(p.pk) in request.POST.getlist('pedido')]
        try:
            regra = regras.filter(pk=request.POST.get('regra') or 0).first()
            if regra is None:
                raise ValidationError('Escolha a operação.')
            nota = servicos.nota_dos_pedidos(escolhidos, regra, request.user)
            for d in servicos.diferencas_de_entrega(escolhidos):
                messages.warning(request, f'Pela entrega confirmada: {d}.')
        except ValidationError as erro:
            for m in erro.messages:
                messages.error(request, m)
        else:
            messages.success(request, f'Nota criada com {len(escolhidos)} entrega(s) de {cliente}: confira e prepare.')
            return redirect(reverse('fiscal_nota', args=[nota.pk]))
    somas = {}
    for p in pedidos:
        for produto, q, preco, _ in servicos.itens_entregues(p):
            somas.setdefault((produto, preco), Decimal('0'))
            somas[(produto, preco)] += q
    previa = [{'produto': pr, 'preco': preco, 'quantidade': q, 'total': (q * preco).quantize(Decimal('0.01'))}
              for (pr, preco), q in sorted(somas.items(), key=lambda kv: kv[0][0].nome)]
    sem_fiscal = Cliente.objects.filter(fiscal__isnull=True).exists()
    return render(request, 'fiscal/nota_pedidos.html', {
        'clientes': clientes, 'cliente': cliente, 'pedidos': pedidos, 'previa': previa,
        'total': sum((l['total'] for l in previa), Decimal('0')), 'regras': regras, 'sem_fiscal': sem_fiscal,
        'diferencas': servicos.diferencas_de_entrega(pedidos),
        'sugerida': regras.exclude(modelo_observacoes='').first(), 'pendente': servicos.pendente()})
