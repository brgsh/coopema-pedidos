"""
Telas das notas fiscais. Ver: 'fiscal.ver'; preparar e assinar: 'fiscal.emitir'; configuração e regras fiscais:
'fiscal.configurar' (administrador e contadora).
"""

from datetime import date
from urllib.parse import quote

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, F, Q, Sum
from django.db.models.functions import Coalesce
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from pedidos.projecao_interface import render, escrita_atomica
from django.urls import reverse
from django.views.decorators.http import require_POST

from assembleias.models import Cooperativa
from cooperados.models import Cooperado
from cooperados.views import _erros
from fornecimentos.views import _mensagens
from pedidos.models import Cliente, Pedido, Produto
from pedidos.perfis import pode, requer

from . import conferencia, historico, leitura, nfe, sefaz, servicos
from .forms import (ConfiguracaoForm, ItemForm, NotaForm, NovaNotaForm, ParticipanteForm, ProdutoFiscalForm, ProgramaEntregaForm,
                    ReferenciaProdutorForm, RegraForm, agrupar)
from .models import (ENTRADA, SAIDA, Configuracao, Inutilizacao, ItemNota, Nota, NotaAnterior, Participante, ProdutoFiscal,
                     ProgramaEntrega,
                     RegraFiscal)

AREA = {'area': 'fiscal'}


def _tela(request, template, aba, **contexto):
    return render(request, f'fiscal/{template}', {**AREA, 'aba': aba, 'configuracao': Configuracao.atual(), **contexto})


@requer('fiscal.ver')
def notas(request):
    """Consulta das notas, com filtros."""
    g = request.GET
    lista = Nota.objects.select_related('participante', 'regra')
    filtros = {'participante': g.get('participante', ''), 'tipo': g.get('tipo', ''), 'situacao': g.get('situacao', ''),
               'de': g.get('de', ''), 'ate': g.get('ate', ''), 'q': g.get('q', '').strip(), 'operacao': g.get('operacao', '')}
    if filtros['participante'].isdigit():
        lista = lista.filter(participante_id=filtros['participante'])
    if filtros['tipo'] in ('0', '1'):
        lista = lista.filter(tipo=filtros['tipo'])
    if filtros['situacao']:
        lista = lista.filter(status=filtros['situacao'])
    if filtros['operacao'].isdigit():
        lista = lista.filter(regra_id=filtros['operacao'])
    for campo, condicao in (('de', 'gte'), ('ate', 'lte')):
        try:
            if filtros[campo]:
                lista = lista.filter(**{f'emissao__date__{condicao}': date.fromisoformat(filtros[campo])})
        except ValueError:
            pass
    if filtros['q']:
        busca = filtros['q']
        lista = lista.filter(Q(numero=int(busca)) if busca.isdigit() and len(busca) < 10 else
                             Q(chave__icontains=busca) | Q(participante__nome__icontains=busca) |
                             Q(participante__documento__icontains=busca))
    lista = lista.order_by(F('emissao').desc(nulls_first=True), '-pk')
    pagina = Paginator(lista, 50).get_page(g.get('pagina'))
    total = lista.aggregate(t=Sum('valor_total'))['t'] or 0
    consulta = g.copy()
    consulta.pop('pagina', None)
    return _tela(request, 'notas.html', 'notas', pagina=pagina, filtros=filtros, situacoes=Nota.STATUS, total=total,
                 consulta=consulta.urlencode(), pendente=servicos.pendente(),
                 participantes=Participante.objects.order_by('nome'), operacoes=RegraFiscal.objects.order_by('tipo', 'nome'))


@requer('fiscal.emitir')
@escrita_atomica
def nota_nova(request):
    """Nova nota: primeiro o tipo (saída ou entrada); a operação e o destinatário seguem o tipo."""
    pendente = servicos.pendente()
    tipo = request.GET.get('tipo') or request.POST.get('tipo') or ''
    tipo = int(tipo) if tipo in ('0', '1') else None
    form = NovaNotaForm(request.POST or None, tipo=tipo)
    if request.method == 'POST' and tipo is not None:
        if form.is_valid():
            try:
                nota = servicos.nova(regra=form.cleaned_data['regra'], participante=form.cleaned_data['participante'],
                                     usuario=request.user, informacoes=form.cleaned_data['informacoes'],
                                     referencias=form.cleaned_data['referencias'])
            except ValidationError as erro:
                _mensagens(request, erro)
            else:
                return redirect(f'{reverse("fiscal_nota", args=[nota.pk])}#itens')
        else:
            _erros(request, form)
    contexto = {'form': form, 'tipo': tipo, 'pendente': pendente}
    if tipo == SAIDA:
        contexto['pedidos'] = (Pedido.objects.exclude(status='cancelado').filter(cliente__fiscal__isnull=False)
                               .exclude(notas_emitidas__status__in=servicos.ATIVAS).exclude(notas_agrupadas__status__in=servicos.ATIVAS).select_related('cliente')
                               .order_by('-data_entrega')[:50])
    elif tipo == ENTRADA:
        contexto['cooperados'] = Cooperado.objects.filter(fiscal__isnull=False).order_by('nome')
    contexto['regras'] = RegraFiscal.objects.filter(ativa=True, tipo=tipo) if tipo is not None else []
    contexto['destinos'] = {str(r.pk): r.destinatario_tipo for r in contexto['regras']}
    return _tela(request, 'nova.html', 'nova', **contexto)


@requer('fiscal.emitir')
@require_POST
@escrita_atomica
def gerar(request, origem):
    regra = RegraFiscal.objects.filter(pk=request.POST.get('regra') or 0).first()
    try:
        if regra is None:
            raise ValidationError('Escolha a regra fiscal.')
        if origem == 'pedido':
            pedido = get_object_or_404(Pedido, pk=request.POST.get('pedido'))
            nota = servicos.nota_do_pedido(pedido, regra, request.user)
            for d in servicos.diferencas_de_entrega([pedido]):
                messages.warning(request, f'Pela entrega confirmada: {d}.')
        elif origem == 'entrada':
            cooperado = get_object_or_404(Cooperado, pk=request.POST.get('cooperado'))
            entregas = servicos.entregas_sem_nota(cooperado).filter(pk__in=request.POST.getlist('entrega'))
            nota = servicos.nota_de_entrada(cooperado, entregas, regra, request.user)
        elif origem == 'notas-produtor':
            from fornecimentos.models import NotaFiscal
            cooperado = get_object_or_404(Cooperado, pk=request.POST.get('cooperado'))
            escolhidas = NotaFiscal.objects.filter(cooperado=cooperado, pk__in=request.POST.getlist('nota_produtor'))
            nota, avisos = servicos.contranota_das_notas(cooperado, escolhidas, regra, request.user)
            for aviso in avisos:
                messages.warning(request, aviso)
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
                 notas_produtor=servicos.notas_do_produtor_sem_contranota(cooperado),
                 regras=RegraFiscal.objects.filter(ativa=True, tipo=ENTRADA))


@requer('fiscal.ver')
@escrita_atomica
def nota(request, nota_id):
    n = get_object_or_404(Nota.objects.select_related('participante', 'regra', 'pedido', 'movimento'), pk=nota_id)
    if request.method == 'POST':
        if not pode(request.user, 'fiscal.emitir'):
            raise Http404
        acao = request.POST.get('acao')
        aba = request.POST.get('aba', '')
        try:
            if acao in ('dados', 'item', 'remover', 'nfp', 'nfp_remover', 'preparar') and not n.editavel():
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
            elif acao == 'reassinar':
                n = sefaz.reabrir_para_assinar(n, request.user)
                nfe.preparar(n, request.user)
                messages.success(request, f'Nota {n.numero} assinada de novo ({n.get_tipo_emissao_display()}). '
                                          f'Chave {n.chave}.')
            elif acao == 'email':
                from . import envio
                r = envio.enviar(n, request.user, request.POST.get('para'))
                messages.success(request, f'XML e DANFE enviados para {r.para}.')
            elif acao == 'devolucao':
                regra = RegraFiscal.objects.filter(pk=request.POST.get('regra') or 0).first()
                devolvida = servicos.devolucao(n, request.user, regra)
                messages.success(request, 'Nota de devolução criada com os itens da original: confira e assine.')
                return redirect(f'{reverse("fiscal_nota", args=[devolvida.pk])}#itens')
            elif acao == 'excluir':
                aviso = servicos.excluir(n)
                messages.success(request, 'Nota excluída.' + (f' {aviso}' if aviso else ''))
                return redirect('fiscal_notas')
            else:
                raise Http404
        except ValidationError as erro:
            _mensagens(request, erro)
        return redirect(f'{reverse("fiscal_nota", args=[n.pk])}#{aba}' if aba else reverse('fiscal_nota', args=[n.pk]))
    regra = n.regra
    autorizada = bool(n.xml_autorizado)
    if autorizada:
        itens_xml, resumo = leitura.itens(n.xml_autorizado), leitura.impostos(n.xml_autorizado)
        obs_icms, obs_demais = leitura.observacoes(n.xml_autorizado)
    else:
        itens_xml, resumo = None, conferencia.impostos(n)
        obs_icms = regra.observacao_icms
        obs_demais = nfe.informacoes_complementares(n, resumo['total'])
    ordem = Nota.objects.annotate(quando=Coalesce('emissao', 'criado_em'))
    quando = n.emissao or n.criado_em
    anterior = (ordem.filter(Q(quando__lt=quando) | Q(quando=quando, pk__lt=n.pk)).order_by('-quando', '-pk')
                .values_list('pk', flat=True).first())
    proxima = (ordem.filter(Q(quando__gt=quando) | Q(quando=quando, pk__gt=n.pk)).order_by('quando', 'pk')
               .values_list('pk', flat=True).first())
    pendencias = [a for a in conferencia.da_nota(n) if a['nivel'] == 'erro'] if n.editavel() else []
    return _tela(request, 'nota.html', 'notas', nota=n, itens=list(n.itens.select_related('produto', 'produto__fiscal')),
                 itens_xml=itens_xml, total=resumo['total'], item_form=ItemForm(), cartas=n.cartas.all(),
                 nota_form=NotaForm(instance=n), nfp_form=ReferenciaProdutorForm(),
                 referencias_produtor=n.referencias_produtor.all(), pendencias=pendencias, impostos=resumo,
                 obs_icms=obs_icms, obs_demais=obs_demais, anterior=anterior, proxima=proxima,
                 devolucoes=RegraFiscal.objects.filter(ativa=True, finalidade=4, tipo=1 - n.tipo),
                 devolucao_sugerida=servicos.regra_de_devolucao(n) if n.status == Nota.AUTORIZADA else None)


@requer('fiscal.ver')
def danfe(request, nota_id):
    """DANFE em PDF: "imprimir" abre no navegador; "?salvar=1" baixa com o nome padrão."""
    n = get_object_or_404(Nota.objects.select_related('participante'), pk=nota_id)
    try:
        pdf = sefaz.danfe(n)
    except ValidationError:
        raise Http404
    resposta = HttpResponse(pdf, content_type='application/pdf')
    modo = 'attachment' if request.GET.get('salvar') else 'inline'
    nome = leitura.nome_do_arquivo(n, 'pdf')
    resposta['Content-Disposition'] = f"{modo}; filename=\"{nome.encode('ascii', 'ignore').decode()}\"; filename*=UTF-8''{quote(nome)}"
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
    nome = leitura.nome_do_arquivo(n, 'xml' if sufixo == 'nfe' else f'{sufixo}.xml')
    resposta['Content-Disposition'] = f"attachment; filename=\"{nome}\"; filename*=UTF-8''{quote(nome)}"
    return resposta


@requer('fiscal.emitir')
@require_POST
def testar_conexao(request):
    autorizador = sefaz.SVC_AN if request.POST.get('autorizador') == sefaz.SVC_AN else sefaz.RS
    nome = 'SEFAZ-RS' if autorizador == sefaz.RS else 'Contingência SVC-AN'
    try:
        codigo, mensagem = sefaz.status_servico(autorizador=autorizador)
    except ValidationError as erro:
        _mensagens(request, erro)
    else:
        (messages.success if codigo == '107' else messages.warning)(request, f'{nome} respondeu: {codigo} — {mensagem}')
    return redirect('fiscal_configuracao')


@requer('fiscal.configurar')
@require_POST
def contingencia(request):
    """Liga/desliga a emissão pela SVC-AN. Cada mudança fica no histórico da configuração."""
    try:
        if request.POST.get('acao') == 'entrar':
            sefaz.entrar_em_contingencia(request.POST.get('justificativa'), request.user)
            messages.warning(request, 'Contingência SVC-AN ligada: as próximas notas assinadas saem pela SVC-AN. '
                                      'Notas já assinadas e não transmitidas: "Assinar de novo".')
        else:
            sefaz.sair_da_contingencia(request.user)
            messages.success(request, 'Contingência encerrada: as notas voltam a sair pela SEFAZ-RS.')
    except ValidationError as erro:
        _mensagens(request, erro)
    return redirect('fiscal_configuracao')


@requer('fiscal.ver')
@escrita_atomica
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
@escrita_atomica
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
                 certificado=situacao, cooperativa=cooperativa)


@requer('fiscal.ver')
def regras(request):
    return _tela(request, 'regras.html', 'regras', regras=RegraFiscal.objects.annotate(n=Count('notas')))


@requer('fiscal.ver')
@escrita_atomica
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
    return _tela(request, 'regra_form.html', 'regras', form=form, regra=regra, grupos=agrupar(form), editar=editar)


@requer('fiscal.ver')
@escrita_atomica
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
@escrita_atomica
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
def cadastros(request):
    return _tela(request, 'cadastros.html', 'cadastros', regras=RegraFiscal.objects.filter(ativa=True).count(),
                 sem_conferir=RegraFiscal.objects.filter(ativa=True, conferida=False).count(),
                 participantes=Participante.objects.count(), produtos_sem_ncm=Produto.objects.filter(
                     ativo=True, fiscal__isnull=True).count(), inutilizacoes=Inutilizacao.objects.count())


@requer('fiscal.emitir')
@escrita_atomica
def nota_do_empenho(request):
    """Nota de venda de um empenho (SMED, GHC, CONAB): as entregas do período, o programa e os recibos."""
    from fornecimentos.models import Empenho
    pendente = servicos.pendente()
    fonte = request.POST if request.method == 'POST' else request.GET
    empenho = Empenho.objects.select_related('comprador').filter(pk=fonte.get('empenho') or 0).first()
    try:
        inicio = date.fromisoformat(fonte.get('de')) if fonte.get('de') else (empenho.inicio if empenho else None)
        fim = date.fromisoformat(fonte.get('ate')) if fonte.get('ate') else (empenho.fim if empenho else None)
    except ValueError:
        inicio = fim = None
    entregas = servicos.entregas_do_empenho(empenho, inicio, fim) if empenho and inicio and fim else []
    if request.method == 'POST' and empenho:
        try:
            regra = RegraFiscal.objects.filter(pk=request.POST.get('regra') or 0, tipo=SAIDA).first()
            if regra is None:
                raise ValidationError('Escolha a operação.')
            entrega_em = date.fromisoformat(request.POST['entrega_em']) if request.POST.get('entrega_em') else None
            nota = servicos.nota_do_empenho(
                empenho, regra, request.user, entregas.filter(pk__in=request.POST.getlist('entrega')), entrega_em=entrega_em,
                programa=ProgramaEntrega.objects.filter(pk=request.POST.get('programa') or 0).first(),
                recibos=request.POST.get('recibos', ''))
        except ValidationError as erro:
            _mensagens(request, erro)
        else:
            messages.success(request, 'Nota do empenho criada: confira os itens e as observações.')
            return redirect(f'{reverse("fiscal_nota", args=[nota.pk])}#observacoes')
    regras = RegraFiscal.objects.filter(ativa=True, tipo=SAIDA, finalidade=1)
    sugerida = regras.exclude(modelo_observacoes='').first()
    return _tela(request, 'nota_empenho.html', 'nova', pendente=pendente, empenho=empenho, inicio=inicio, fim=fim,
                 entregas=entregas, empenhos=Empenho.objects.select_related('comprador').order_by('-inicio')[:100],
                 regras=regras, sugerida=sugerida, programas=ProgramaEntrega.objects.filter(ativo=True))


@requer('fiscal.ver')
@escrita_atomica
def programas(request):
    form = ProgramaEntregaForm(request.POST or None)
    if request.method == 'POST':
        if not pode(request.user, 'fiscal.configurar'):
            raise Http404
        if form.is_valid():
            form.save()
            messages.success(request, 'Programa cadastrado.')
            return redirect('fiscal_programas')
        _erros(request, form)
    return _tela(request, 'programas.html', 'programas', form=form, programas=ProgramaEntrega.objects.annotate(n=Count('notas')))
