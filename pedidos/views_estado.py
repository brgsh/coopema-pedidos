"""Tela dos documentos do Estado (contratos e AFs) lidos pelo assistente. Fora das rotas do Next: tela do Django."""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render

from assistente.models import Documento, Sugestao

from . import documentos_estado as de
from .models import Chamada, Cliente, Contrato, Pedido, Produto
from .perfis import requer


@requer('pedidos')
def documentos_estado(request):
    if request.method == 'POST':
        acao = request.POST.get('acao')
        try:
            if acao == 'receber':
                arquivos = request.FILES.getlist('arquivos')
                if not arquivos:
                    raise ValidationError('Envie o PDF.')
                for f in arquivos:
                    de.receber(request.POST.get('tipo'), f.name, f.read(), request.user)
                messages.success(request, f'{len(arquivos)} documento(s) recebido(s). A leitura leva alguns minutos; '
                                          'esta tela se atualiza sozinha.')
            elif acao in ('cotas', 'af'):
                doc = get_object_or_404(Documento, pk=request.POST.get('documento'), tipo__in=list(de.TIPOS))
                g = request.POST.get
                if acao == 'cotas':
                    escolhas = {int(k[8:]): Produto.objects.filter(pk=v).first() for k, v in request.POST.items()
                                if k.startswith('produto_') and k[8:].isdigit() and v.isdigit()}
                    contrato, feitos = de.gravar_cotas(
                        doc, request.user, contrato=Contrato.objects.filter(pk=g('contrato') or 0).first(),
                        cliente=Cliente.objects.filter(pk=g('cliente') or 0).first(),
                        chamada=Chamada.objects.filter(pk=g('chamada') or 0).first(), escolhas=escolhas)
                    messages.success(request, f'{feitos} cota(s) gravada(s) em {contrato}.')
                else:
                    pedido = get_object_or_404(Pedido, pk=g('pedido'))
                    de.anexar_af(doc, request.user, pedido)
                    messages.success(request, f'AF anexada ao pedido de {pedido.data_entrega:%d/%m/%Y}.')
            else:
                raise Http404
        except ValidationError as erro:
            for m in erro.messages:
                messages.error(request, m)
        return redirect('documentos_estado')
    docs = list(Documento.objects.filter(tipo__in=list(de.TIPOS)).select_related('sugestao', 'enviado_por')[:30])
    if request.GET.get('situacao'):
        # Atualização ao vivo da tela (sem recarregar a página nem apagar formulários): só o estado de cada documento.
        return JsonResponse({'docs': {str(d.pk): de.situacao(d) for d in docs}})
    pendente = False
    for d in docs:
        d.estado = de.situacao(d)
        d.tipo_nome = de.TIPOS.get(d.tipo, d.tipo)
        d.rascunho = de.reidentificar(d.sugestao.saida) if d.estado == Sugestao.PRONTA else None
        pendente |= d.estado == Sugestao.PENDENTE
        if d.rascunho and d.rascunho.get('cliente_id'):
            d.contratos = Contrato.objects.filter(cliente_id=d.rascunho['cliente_id']).select_related('chamada')
            d.pedidos = Pedido.objects.filter(cliente_id=d.rascunho['cliente_id'],
                                              status=Pedido.ATIVO).order_by('-data_entrega')[:12]
    return render(request, 'pedidos/documentos_estado.html', {
        'docs': docs, 'tipos': de.TIPOS, 'pendente': pendente,
        'clientes': Cliente.objects.order_by('nome'),
        'chamadas': Chamada.objects.order_by('-inicio'), 'produtos': Produto.objects.filter(ativo=True).order_by('nome')})
