"""Telas da importação das planilhas originais da SMED e das alterações da semana."""

from datetime import date

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render

from pedidos.models import Produto
from pedidos.perfis import pode, requer

from . import alteracoes as alt
from . import importacao as imp
from . import smed_servicos as ss
from .models import AlteracaoItem, AlteracaoSemana, DecisaoColuna, Entrega, Escola, Importacao, LoteSmed, Modalidade, Rede

AREA = {'area': 'recibos'}


def _erro(request, erro):
    for texto in getattr(erro, 'messages', [str(erro)]):
        messages.error(request, texto)


def _rede(request):
    return get_object_or_404(Rede, codigo=request.POST.get('rede') or request.GET.get('rede') or Rede.MUNICIPAL_GRAVATAI)


@requer('recibos.importar')
def lotes(request):
    rede = _rede(request)
    if request.method == 'POST':
        arquivos = request.FILES.getlist('arquivos')
        try:
            ano, mes = (int(x) for x in request.POST.get('competencia', '').split('-')[:2])
            if not arquivos:
                raise ValidationError('Escolha as planilhas (.xlsx) ou um .zip.')
            lote, avisos = ss.receber_lote(rede, date(ano, mes, 1), [(a.name, a.read()) for a in arquivos[:200]],
                                           request.user, request.POST.get('descricao', ''))
        except (ValidationError, ValueError) as erro:
            _erro(request, erro)
        else:
            for a in avisos:
                messages.warning(request, a)
            return redirect('recibos_lote', lote_id=lote.pk)
    return render(request, 'recibos/lotes.html', {**AREA, 'aba': 'smed', 'rede': rede, 'redes': Rede.objects.filter(ativa=True),
                                                  'lotes': LoteSmed.objects.filter(rede=rede)[:40]})


@requer('recibos.importar')
def lote(request, lote_id):
    lote = get_object_or_404(LoteSmed, pk=lote_id)
    escopos = {int(k[7:]): v for k, v in request.POST.items() if k.startswith('escopo_') and v in ('datas', 'tudo')}
    if request.method == 'POST':
        acao = request.POST.get('acao')
        try:
            if acao == 'decidir':
                i = get_object_or_404(Importacao, pk=request.POST.get('importacao'), lote=lote)
                ss.decidir_coluna(i, date.fromisoformat(request.POST['data']), request.POST.get('multiplicador'),
                                  request.POST.get('arredondamento'), request.POST.get('motivo'), request.user)
                messages.success(request, 'Decisão registrada.')
            elif acao == 'nomes':
                plano = ss.planejar_lote(lote)
                n = 0
                for k, nome in enumerate(plano['nao_identificadas']):
                    escolha = request.POST.get(f'nome_{k}')
                    if escolha:
                        imp.confirmar_nome(lote.rede, nome['nome'], get_object_or_404(Escola, pk=escolha, rede=lote.rede),
                                           request.user)
                        n += 1
                for k, nome in enumerate(plano['produtos_faltando']):
                    escolha = request.POST.get(f'produto_{k}')
                    if escolha:
                        ss.confirmar_produto(lote.rede, nome, get_object_or_404(Produto, pk=escolha), request.user)
                        n += 1
                messages.success(request, f'{n} correspondência(s) confirmada(s).')
            elif acao == 'descartar':
                i = get_object_or_404(Importacao, pk=request.POST.get('importacao'), lote=lote)
                ss.descartar_arquivo(i, request.user, request.POST.get('motivo'))
                messages.info(request, f'{i.nome_original} descartada (o arquivo continua guardado).')
            elif acao == 'aplicar':
                if not pode(request.user, 'recibos.aprovar'):
                    raise Http404
                plano = ss.aplicar_lote(lote, request.user, escopos=escopos, motivo=request.POST.get('motivo', ''))
                messages.success(request, f'Programação atualizada: {plano["contagem"]}.')
            else:
                raise Http404
        except ValidationError as erro:
            _erro(request, erro)
        return redirect('recibos_lote', lote_id=lote.pk)
    plano = ss.planejar_lote(lote, escopos)
    for a in plano['arquivos']:
        for d in a['datas']:
            d['simulacao'] = None
            if d['situacao'] == 'pendente' and d.get('candidatos'):
                try:
                    d['simulacao'] = ss.simular_arredondamento(a['importacao'], date.fromisoformat(d['data']), d['candidatos'][0])
                except ValidationError:
                    pass
    revisoes = {a['importacao'].pk: ss.comparar_versoes(a['importacao']) for a in plano['arquivos'] if a['importacao'].substitui_id}
    return render(request, 'recibos/lote.html', {
        **AREA, 'aba': 'smed', 'lote': lote, 'plano': plano, 'revisoes': revisoes,
        'arredondamentos': DecisaoColuna.ARREDONDAMENTOS, 'escolas': lote.rede.escolas.order_by('nome'),
        'produtos': Produto.objects.order_by('nome'), 'pode_aprovar': pode(request.user, 'recibos.aprovar'),
        'diferencas': [d for d in plano['diferencas'] if d['situacao'] != 'inalterado'][:400]})


@requer('recibos.importar')
def alteracoes_lista(request):
    rede = _rede(request)
    if request.method == 'POST':
        documento = request.FILES.get('documento')
        try:
            if not documento:
                raise ValidationError('Envie o documento da SMED.')
            alteracao, nova = alt.registrar(rede, date.fromisoformat(request.POST.get('semana', '')), documento.name,
                                            documento.read(), request.POST.get('fonte', ''), request.user)
        except (ValidationError, ValueError) as erro:
            _erro(request, erro)
        else:
            if not nova:
                messages.info(request, 'Este documento já tinha sido recebido.')
            elif settings.ASSISTENTE_LER_ALTERACOES:
                from . import assistente
                assistente.ler(alteracao, request.user)
            return redirect('recibos_alteracao', alteracao_id=alteracao.pk)
    return render(request, 'recibos/alteracoes.html', {**AREA, 'aba': 'alteracoes', 'rede': rede,
                                                       'alteracoes': AlteracaoSemana.objects.filter(rede=rede)[:40]})


@requer('recibos.importar')
def alteracao(request, alteracao_id):
    a = get_object_or_404(AlteracaoSemana, pk=alteracao_id)
    from . import assistente
    assistente.atualizar(a)
    if request.method == 'POST':
        acao = request.POST.get('acao')
        try:
            if acao == 'propor':
                g = request.POST.get
                alt.propor(a, request.user, tipo=g('tipo'), escola=get_object_or_404(Escola, pk=g('escola'), rede=a.rede),
                           modalidade=Modalidade.objects.filter(pk=g('modalidade') or 0, rede=a.rede).first(),
                           produto=Produto.objects.filter(pk=g('produto') or 0).first(),
                           fator=(g('fator') or '').replace(',', '.') or None,
                           quantidade=(g('quantidade') or '').replace(',', '.') or None, texto=g('texto'))
                messages.success(request, 'Determinação proposta (ainda não aplicada).')
            elif acao == 'produto':
                alt.corrigir_produto(get_object_or_404(AlteracaoItem, pk=request.POST.get('item'), alteracao=a),
                                     get_object_or_404(Produto, pk=request.POST.get('produto')), request.user)
                messages.success(request, 'Produto corrigido; o nome fica confirmado para as próximas leituras.')
            elif acao in ('aplicar', 'descartar'):
                if not pode(request.user, 'recibos.aprovar'):
                    raise Http404
                item = get_object_or_404(AlteracaoItem, pk=request.POST.get('item'), alteracao=a)
                (alt.aplicar if acao == 'aplicar' else alt.descartar)(item, request.user)
                messages.success(request, 'Determinação aplicada.' if acao == 'aplicar' else 'Proposta descartada.')
            else:
                raise Http404
        except (ValidationError, ArithmeticError, ValueError) as erro:
            _erro(request, erro)
        return redirect('recibos_alteracao', alteracao_id=a.pk)
    return render(request, 'recibos/alteracao.html', {
        **AREA, 'aba': 'alteracoes', 'a': a, 'itens': a.itens.select_related('escola', 'modalidade', 'produto'),
        'tipos': AlteracaoItem.TIPOS, 'escolas': a.rede.escolas.order_by('nome'), 'modalidades': a.rede.modalidades.all(),
        'produtos': Produto.objects.order_by('nome'), 'pode_aprovar': pode(request.user, 'recibos.aprovar')})


# ─── Configuração assistida e trilha ─────────────────────────────────────────

def _data_get(request, padrao=None):
    texto = request.GET.get('data') or request.POST.get('data')
    if not texto:
        return padrao
    try:
        return date.fromisoformat(texto)
    except ValueError:
        raise Http404('Data inválida.')


@requer('recibos.ver')
def configuracao(request):
    """Decisões de negócio pendentes: grupo → modalidade, modalidade → programa da NF-e, preços e unidades em falta."""
    from fiscal.models import ProgramaEntrega
    from . import relatorio
    from .models import PrecoRede
    rede = _rede(request)
    dia = _data_get(request, Entrega.objects.filter(rede=rede).order_by('-data').values_list('data', flat=True).first())
    if request.method == 'POST':
        if not pode(request.user, 'recibos.configurar'):
            raise Http404
        g, motivo = request.POST.get, request.POST.get('motivo')
        try:
            acao = g('acao')
            if acao == 'rotulo':
                ss.confirmar_rotulo(get_object_or_404(Modalidade, pk=g('modalidade'), rede=rede), g('grupo'), request.user, motivo)
            elif acao == 'programa':
                nome = (g('novo_programa') or '').strip()
                programa = (ProgramaEntrega.objects.get_or_create(nome=nome[:60])[0] if nome
                            else get_object_or_404(ProgramaEntrega, pk=g('programa')))
                ss.definir_programa_nfe(get_object_or_404(Modalidade, pk=g('modalidade'), rede=rede), programa, request.user, motivo)
            elif acao == 'unidade':
                ss.aceitar_unidade(get_object_or_404(PrecoRede, pk=g('preco'), rede=rede), g('unidade'), request.user, motivo)
            elif acao == 'preco':
                ss.cadastrar_preco(rede, get_object_or_404(Produto, pk=g('produto')),
                                   Modalidade.objects.filter(pk=g('modalidade') or 0, rede=rede).first(), g('unidade') or '',
                                   g('preco') or '0', date.fromisoformat(g('inicio')), request.user, motivo)
            else:
                raise Http404
            messages.success(request, 'Decisão registrada (com autor e motivo no histórico).')
        except (ValidationError, ValueError, ArithmeticError) as erro:
            _erro(request, erro)
        return redirect(f'{request.path}?rede={rede.codigo}&data={g("data") or ""}')
    sem_preco, sem_unidade = relatorio.faltas(rede, dia) if dia else ([], [])
    return render(request, 'recibos/configuracao.html', {
        **AREA, 'aba': 'configuracao', 'rede': rede, 'data': dia, 'grupos': ss.grupos_sem_modalidade(rede),
        'modalidades': rede.modalidades.select_related('programa_entrega'), 'programas': ProgramaEntrega.objects.all(),
        'sem_preco': sem_preco, 'sem_unidade': sem_unidade, 'rotas': ss.rotas_a_conferir(rede),
        'pode_configurar': pode(request.user, 'recibos.configurar')})


@requer('recibos.ver')
def trilha(request):
    from django.http import HttpResponse
    from . import relatorio
    rede = _rede(request)
    dia = _data_get(request, Entrega.objects.filter(rede=rede).order_by('-data').values_list('data', flat=True).first())
    linhas = relatorio.trilha(rede, dia) if dia else []
    if request.GET.get('formato') == 'csv':
        resposta = HttpResponse(relatorio.trilha_csv(linhas), content_type='text/csv; charset=utf-8')
        sufixo = dia.strftime('%Y%m%d') if dia else 'sem_data'
        resposta['Content-Disposition'] = f'attachment; filename="trilha_{sufixo}.csv"'
        return resposta
    return render(request, 'recibos/trilha.html', {**AREA, 'aba': 'trilha', 'rede': rede, 'data': dia, 'linhas': linhas})


@requer('recibos.ver')
def documentos(request):
    """Empenhos e NFs por semana e modalidade, com a fonte e a conferência contra as notas do sistema."""
    from .models import DocumentosSemana
    rede = _rede(request)
    dia = _data_get(request, Entrega.objects.filter(rede=rede).order_by('-data').values_list('data', flat=True).first())
    if request.method == 'POST':
        if not pode(request.user, 'recibos.preparar'):
            raise Http404
        try:
            ss.registrar_documentos(rede, dia, get_object_or_404(Modalidade, pk=request.POST.get('modalidade'), rede=rede),
                                    request.POST.get('empenhos'), request.POST.get('notas'), request.POST.get('fonte'),
                                    request.user)
            messages.success(request, 'Empenhos e NFs registrados (com fonte).')
        except ValidationError as erro:
            _erro(request, erro)
        return redirect(f'{request.path}?rede={rede.codigo}&data={dia.isoformat()}')
    usadas = set(Entrega.objects.filter(rede=rede, data=dia).values_list('modalidade_id', flat=True)) if dia else set()
    linhas = []
    for m in rede.modalidades.filter(pk__in=usadas):
        doc = DocumentosSemana.objects.filter(rede=rede, data=dia, modalidade=m).first()
        linhas.append({'modalidade': m, 'doc': doc, 'conferencia': ss.conferir_documentos(doc) if doc else []})
    return render(request, 'recibos/documentos.html', {**AREA, 'aba': 'documentos', 'rede': rede, 'data': dia,
                                                       'linhas': linhas, 'pode_preparar': pode(request.user, 'recibos.preparar')})


# ─── Empenhos da SMED e saldo ────────────────────────────────────────────────
# Fora de /recibos/ de propósito: o gateway passa os GET de /recibos/ para a tela nova (Next); esta tela é do Django.

@requer('recibos.ver')
def empenhos(request):
    from . import empenhos as emp
    from .models import EmpenhoSmed
    rede = _rede(request)
    if request.method == 'POST':
        if not pode(request.user, 'recibos.importar'):
            raise Http404
        acao = request.POST.get('acao', 'receber')
        try:
            if acao == 'receber':
                arquivos = request.FILES.getlist('arquivos')
                if not arquivos:
                    raise ValidationError('Envie os PDFs das notas de empenho.')
                novos = repetidos = 0
                for f in arquivos:
                    try:
                        _, novo = emp.registrar(rede, f.name, f.read(), request.user)
                    except ValidationError as erro:
                        messages.error(request, f'{f.name}: {" ".join(erro.messages)}')
                        continue
                    novos += novo
                    repetidos += not novo
                if novos or repetidos:
                    messages.success(request, f'{novos} empenho(s) novo(s); {repetidos} já estavam no sistema.')
            elif acao == 'corrigir':
                e = get_object_or_404(EmpenhoSmed, pk=request.POST.get('empenho'), rede=rede)
                g = request.POST.get
                emp.corrigir(e, request.user,
                             modalidade=Modalidade.objects.filter(pk=g('modalidade') or 0, rede=rede).first(),
                             inicio=date.fromisoformat(g('inicio')) if g('inicio') else None,
                             fim=date.fromisoformat(g('fim')) if g('fim') else None)
                messages.success(request, f'{e}: corrigido.')
            else:
                raise Http404
        except (ValidationError, ValueError) as erro:
            _erro(request, erro)
        return redirect(f"{request.path}?rede={rede.codigo}")
    ano = request.GET.get('ano')
    ano = int(ano) if ano and ano.isdigit() else None
    linhas, pendentes = emp.saldo(rede, ano)
    lista = EmpenhoSmed.objects.filter(rede=rede).select_related('modalidade').prefetch_related('itens__produto')
    return render(request, 'recibos/empenhos.html', {
        **AREA, 'rede': rede, 'linhas': linhas, 'pendentes': pendentes, 'empenhos': lista,
        'modalidades': rede.modalidades.all(), 'pode_importar': pode(request.user, 'recibos.importar'),
        'alertas': [l for l in linhas if l['situacao'] != 'ok']})
