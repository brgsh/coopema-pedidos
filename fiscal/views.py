"""
Telas das notas fiscais. Ver: 'fiscal.ver'; preparar e assinar: 'fiscal.emitir'; configuração e regras fiscais:
'fiscal.configurar' (administrador e contadora).
"""

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from assembleias.models import Cooperativa
from cooperados.models import Cooperado
from cooperados.views import _erros
from fornecimentos.views import _mensagens
from pedidos.models import Cliente, Pedido, Produto
from pedidos.perfis import pode, requer

from . import conferencia, historico, nfe, sefaz, servicos
from .forms import (ConfiguracaoForm, ItemForm, NotaForm, NovaNotaForm, ParticipanteForm, ProdutoFiscalForm,
                    ReferenciaProdutorForm, RegraForm, agrupar)
from .models import (ENTRADA, SAIDA, Configuracao, Inutilizacao, ItemNota, Nota, NotaAnterior, Participante, ProdutoFiscal,
                     RegraFiscal)

AREA = {'area': 'fiscal'}


def _tela(request, template, aba, **contexto):
    return render(request, f'fiscal/{template}', {**AREA, 'aba': aba, 'configuracao': Configuracao.atual(), **contexto})


@requer('fiscal.ver')
def notas(request):
    situacao = request.GET.get('situacao', '')
    lista = Nota.objects.select_related('participante', 'regra')
    if situacao:
        lista = lista.filter(status=situacao)
    return _tela(request, 'notas.html', 'notas', notas=lista[:300], situacao=situacao, situacoes=Nota.STATUS,
                 pedidos=Pedido.objects.exclude(status='cancelado').filter(cliente__fiscal__isnull=False)
                 .exclude(notas_emitidas__status__in=servicos.ATIVAS).select_related('cliente').order_by('-data_entrega')[:50],
                 cooperados=Cooperado.objects.filter(fiscal__isnull=False).order_by('nome'),
                 regras_saida=RegraFiscal.objects.filter(ativa=True, tipo=SAIDA),
                 regras_entrada=RegraFiscal.objects.filter(ativa=True, tipo=ENTRADA))


@requer('fiscal.emitir')
def nota_nova(request):
    form = NovaNotaForm(request.POST or None)
    if request.method == 'POST':
        if form.is_valid():
            nota = form.save(commit=False)
            nota.tipo, nota.ambiente, nota.criado_por = nota.regra.tipo, Configuracao.atual().ambiente, request.user
            nota.save()
            return redirect('fiscal_nota', nota.pk)
        _erros(request, form)
    return _tela(request, 'form.html', 'notas', form=form, titulo='Nova nota fiscal', voltar='fiscal_notas')


@requer('fiscal.emitir')
@require_POST
def gerar(request, origem):
    regra = RegraFiscal.objects.filter(pk=request.POST.get('regra') or 0).first()
    try:
        if regra is None:
            raise ValidationError('Escolha a regra fiscal.')
        if origem == 'pedido':
            nota = servicos.nota_do_pedido(get_object_or_404(Pedido, pk=request.POST.get('pedido')), regra, request.user)
        elif origem == 'entrada':
            cooperado = get_object_or_404(Cooperado, pk=request.POST.get('cooperado'))
            entregas = servicos.entregas_sem_nota(cooperado).filter(pk__in=request.POST.getlist('entrega'))
            nota = servicos.nota_de_entrada(cooperado, entregas, regra, request.user)
        else:
            raise Http404
    except ValidationError as erro:
        _mensagens(request, erro)
        return redirect(request.POST.get('voltar') or 'fiscal_notas')
    messages.success(request, 'Nota criada. Confira os itens e prepare.')
    return redirect('fiscal_nota', nota.pk)


@requer('fiscal.emitir')
def entrada(request, cooperado_id):
    cooperado = get_object_or_404(Cooperado, pk=cooperado_id)
    return _tela(request, 'entrada.html', 'notas', cooperado=cooperado, entregas=servicos.entregas_sem_nota(cooperado),
                 regras=RegraFiscal.objects.filter(ativa=True, tipo=ENTRADA))


@requer('fiscal.ver')
def nota(request, nota_id):
    n = get_object_or_404(Nota.objects.select_related('participante', 'regra', 'pedido'), pk=nota_id)
    if request.method == 'POST':
        if not pode(request.user, 'fiscal.emitir'):
            raise Http404
        acao = request.POST.get('acao')
        aba = request.POST.get('aba', '')
        try:
            if acao in ('dados', 'item', 'remover', 'nfp', 'nfp_remover', 'preparar', 'excluir') and not n.editavel():
                raise ValidationError('Esta nota não pode mais ser alterada.')
            if acao == 'dados':
                form = NotaForm(request.POST, instance=n)
                if not form.is_valid():
                    raise ValidationError([f'{form.fields[c].label}: {e}' for c, es in form.errors.items() for e in es])
                n = form.save(commit=False)
                n.tipo = n.regra.tipo
                n.save()
                messages.success(request, 'Dados da nota salvos.')
            elif acao == 'item':
                form = ItemForm(request.POST)
                if not form.is_valid():
                    raise ValidationError([f'{form.fields[c].label}: {e}' for c, es in form.errors.items() for e in es])
                item = form.save(commit=False)
                item.nota = n
                item.save()
                messages.success(request, 'Item incluído.')
            elif acao == 'remover':
                get_object_or_404(n.itens, pk=request.POST.get('item')).delete()
                messages.success(request, 'Item retirado.')
            elif acao == 'nfp':
                form = ReferenciaProdutorForm(request.POST)
                if not form.is_valid():
                    raise ValidationError([f'{form.fields[c].label}: {e}' for c, es in form.errors.items() for e in es])
                ref = form.save(commit=False)
                ref.nota = n
                ref.save()
                messages.success(request, 'Nota do produtor referenciada.')
            elif acao == 'nfp_remover':
                get_object_or_404(n.referencias_produtor, pk=request.POST.get('referencia')).delete()
                messages.success(request, 'Referência retirada.')
            elif acao == 'preparar':
                nfe.preparar(n, request.user)
                messages.success(request, f'Nota {n.numero} assinada e validada. Chave {n.chave}.')
            elif acao == 'transmitir':
                sefaz.transmitir(n, request.user)
                (messages.success if n.status == Nota.AUTORIZADA else messages.warning)(request, f'SEFAZ: {n.motivo}')
            elif acao == 'consultar':
                sefaz.consultar(n)
                messages.info(request, f'SEFAZ: {n.motivo}')
            elif acao == 'cancelar':
                sefaz.cancelar(n, request.POST.get('justificativa'), request.user)
                messages.success(request, n.motivo)
            elif acao == 'carta':
                carta = sefaz.carta_correcao(n, request.POST.get('texto'), request.user)
                messages.success(request, f'Carta de correção {carta.sequencia} registrada: protocolo {carta.protocolo}.')
            elif acao == 'excluir' and n.numero is None:
                n.delete()
                messages.success(request, 'Rascunho excluído.')
                return redirect('fiscal_notas')
            else:
                raise Http404
        except ValidationError as erro:
            _mensagens(request, erro)
        return redirect(f'{reverse("fiscal_nota", args=[n.pk])}#{aba}' if aba else reverse('fiscal_nota', args=[n.pk]))
    itens = list(n.itens.select_related('produto', 'produto__fiscal'))
    regra = n.regra
    resumo = conferencia.impostos(n)
    return _tela(request, 'nota.html', 'notas', nota=n, itens=itens, total=resumo['total'], item_form=ItemForm(),
                 cartas=n.cartas.all(), nota_form=NotaForm(instance=n), nfp_form=ReferenciaProdutorForm(),
                 referencias_produtor=n.referencias_produtor.all(), avisos=conferencia.da_nota(n), impostos=resumo,
                 funrural=nfe.texto_funrural(regra, resumo['total']))


@requer('fiscal.ver')
def danfe(request, nota_id):
    n = get_object_or_404(Nota, pk=nota_id)
    try:
        pdf = sefaz.danfe(n)
    except ValidationError:
        raise Http404
    resposta = HttpResponse(pdf, content_type='application/pdf')
    resposta['Content-Disposition'] = f'inline; filename="{n.chave}-danfe.pdf"'
    return resposta


@requer('fiscal.ver')
def xml(request, nota_id, qual='nfe', sequencia=None):
    n = get_object_or_404(Nota, pk=nota_id)
    if qual == 'cancelamento':
        conteudo, sufixo = n.xml_cancelamento, 'cancelamento'
    elif sequencia is not None:
        carta = get_object_or_404(n.cartas, sequencia=sequencia)
        conteudo, sufixo = carta.xml, f'cce{carta.sequencia}'
    else:
        conteudo, sufixo = n.xml_autorizado or n.xml, 'nfe'
    if not conteudo:
        raise Http404
    resposta = HttpResponse(conteudo, content_type='application/xml; charset=utf-8')
    resposta['Content-Disposition'] = f'attachment; filename="{n.chave or n.pk}-{sufixo}.xml"'
    return resposta


@requer('fiscal.emitir')
@require_POST
def testar_conexao(request):
    try:
        codigo, mensagem = sefaz.status_servico()
    except ValidationError as erro:
        _mensagens(request, erro)
    else:
        (messages.success if codigo == '107' else messages.warning)(request, f'SEFAZ-RS respondeu: {codigo} — {mensagem}')
    return redirect('fiscal_configuracao')


@requer('fiscal.ver')
def inutilizacoes(request):
    if request.method == 'POST':
        if not pode(request.user, 'fiscal.emitir'):
            raise Http404
        try:
            registro = sefaz.inutilizar(serie=int(request.POST.get('serie') or 0), inicio=int(request.POST.get('inicio') or 0),
                                        fim=int(request.POST.get('fim') or 0), justificativa=request.POST.get('justificativa'),
                                        usuario=request.user)
        except (ValidationError, ValueError) as erro:
            _mensagens(request, erro if isinstance(erro, ValidationError) else ValidationError('Números inválidos.'))
        else:
            messages.success(request, f'{registro} homologada: protocolo {registro.protocolo}.')
        return redirect('fiscal_inutilizacoes')
    return _tela(request, 'inutilizacoes.html', 'inutilizacoes', inutilizacoes=Inutilizacao.objects.all())


@requer('fiscal.ver')
def xml_inutilizacao(request, inutilizacao_id):
    registro = get_object_or_404(Inutilizacao, pk=inutilizacao_id)
    if not registro.xml:
        raise Http404
    resposta = HttpResponse(registro.xml, content_type='application/xml; charset=utf-8')
    resposta['Content-Disposition'] = f'attachment; filename="inutilizacao-{registro.serie}-{registro.inicio}-{registro.fim}.xml"'
    return resposta


@requer('fiscal.ver')
def configuracao(request):
    cfg = Configuracao.atual()
    editar = pode(request.user, 'fiscal.configurar')
    form = ConfiguracaoForm(request.POST or None, instance=cfg)
    if request.method == 'POST':
        if not editar:
            raise Http404
        if form.is_valid():
            form.save()
            messages.success(request, 'Configuração salva.')
            return redirect('fiscal_configuracao')
        _erros(request, form)
    if not editar:
        for campo in form.fields.values():
            campo.disabled = True
    cooperativa = Cooperativa.atual()
    try:
        certificado = nfe.carregar_certificado()
        situacao = {'titular': certificado.titular, 'cnpj': certificado.cnpj, 'validade': certificado.validade,
                    'problemas': nfe.conferir_certificado(certificado, cooperativa.cnpj)}
    except ValidationError as erro:
        situacao = {'erro': ' '.join(erro.messages)}
    return _tela(request, 'configuracao.html', 'configuracao', form=form, grupos=agrupar(form), editar=editar,
                 certificado=situacao, cooperativa=cooperativa, anteriores=NotaAnterior.objects.count())


@requer('fiscal.ver')
def regras(request):
    return _tela(request, 'regras.html', 'regras', regras=RegraFiscal.objects.annotate(n=Count('notas')))


@requer('fiscal.ver')
def regra_form(request, regra_id=None):
    regra = get_object_or_404(RegraFiscal, pk=regra_id) if regra_id else None
    editar = pode(request.user, 'fiscal.configurar')
    if regra is None and not editar:
        raise PermissionDenied
    form = RegraForm(request.POST or None, instance=regra)
    if request.method == 'POST':
        if not editar:
            raise Http404
        if form.is_valid():
            regra = form.save()
            messages.success(request, 'Regra fiscal salva.')
            return redirect('fiscal_regra', regra.pk)
        _erros(request, form)
    if not editar:
        for campo in form.fields.values():
            campo.disabled = True
    return _tela(request, 'regra_form.html', 'regras', form=form, regra=regra, grupos=agrupar(form), editar=editar,
                 avisos=conferencia.da_regra(regra) if regra else [],
                 distribuicao=conferencia.distribuicao(regra) if regra else [])


@requer('fiscal.ver')
def produtos(request):
    if request.method == 'POST':
        if not pode(request.user, 'fiscal.emitir'):
            raise Http404
        produto = get_object_or_404(Produto, pk=request.POST.get('produto'))
        form = ProdutoFiscalForm(request.POST, instance=getattr(produto, 'fiscal', None) or ProdutoFiscal(produto=produto))
        if form.is_valid():
            form.save()
            messages.success(request, f'{produto}: dados fiscais salvos.')
        else:
            _erros(request, form)
        return redirect(f'{request.path}#p{produto.pk}')
    tabela = Configuracao.atual().ncm_historico
    lista = list(Produto.objects.select_related('fiscal').order_by('-ativo', 'nome'))
    for p in lista:
        p.sugestao = None if hasattr(p, 'fiscal') else historico.sugestao_de_ncm(p.nome, tabela)
    return _tela(request, 'produtos.html', 'produtos', produtos=lista,
                 unidades=['KG', 'UN', 'MC', 'CX', 'DZ', 'BDJ', 'L', 'PC', 'PCT'])


@requer('fiscal.ver')
def participantes(request):
    return _tela(request, 'participantes.html', 'participantes', participantes=Participante.objects.all(),
                 cooperados_sem=Cooperado.objects.filter(fiscal__isnull=True).exclude(situacao='desligado').order_by('nome'),
                 clientes_sem=Cliente.objects.filter(fiscal__isnull=True).order_by('nome'))


@requer('fiscal.emitir')
def participante_form(request, participante_id=None):
    participante = get_object_or_404(Participante, pk=participante_id) if participante_id else None
    inicial, dono = {}, {}
    if participante is None:
        if request.GET.get('cooperado'):
            c = get_object_or_404(Cooperado, pk=request.GET['cooperado'])
            dono = {'cooperado': c}
            inicial = {'nome': c.nome, 'documento': c.cpf, 'email': c.email, 'telefone': ''.join(x for x in c.telefone if x.isdigit())[:14]}
        elif request.GET.get('cliente'):
            c = get_object_or_404(Cliente, pk=request.GET['cliente'])
            dono = {'cliente': c}
            inicial = {'nome': c.nome, 'documento': ''.join(x for x in c.documento if x.isdigit())}
    form = ParticipanteForm(request.POST or None, instance=participante, initial=inicial)
    if request.method == 'POST':
        if form.is_valid():
            novo = form.save(commit=False)
            for campo, valor in dono.items():
                setattr(novo, campo, valor)
            novo.save()
            messages.success(request, f'{novo} salvo.')
            return redirect('fiscal_participantes')
        _erros(request, form)
    return _tela(request, 'form.html', 'participantes', form=form, voltar='fiscal_participantes',
                 titulo=str(participante or (f'Endereço fiscal de {next(iter(dono.values()))}' if dono else 'Novo destinatário')))


@requer('fiscal.ver')
def anteriores(request):
    lista = NotaAnterior.objects.all()
    busca, natureza = request.GET.get('q', '').strip(), request.GET.get('natureza', '')
    if busca:
        lista = lista.filter(Q(nome__icontains=busca) | Q(documento__icontains=busca) | Q(numero__icontains=busca) |
                             Q(chave__icontains=busca))
    if natureza:
        lista = lista.filter(natureza=natureza)
    naturezas = NotaAnterior.objects.order_by('natureza').values_list('natureza', flat=True).distinct()
    return _tela(request, 'anteriores.html', 'anteriores', notas=lista[:200], total=lista.count(), busca=busca,
                 natureza=natureza, naturezas=naturezas)


@requer('fiscal.ver')
def xml_anterior(request, nota_id):
    nota = get_object_or_404(NotaAnterior, pk=nota_id)
    resposta = HttpResponse(nota.xml, content_type='application/xml; charset=utf-8')
    resposta['Content-Disposition'] = f'attachment; filename="{nota.chave}-nfe.xml"'
    return resposta
