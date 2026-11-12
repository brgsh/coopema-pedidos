"""Authenticated import management, deletion review and queue classification."""
import json

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import path

from pedidos.api_interface import contrato
from pedidos.perfis import pode
from . import extrato, gestao_extrato as servico, servicos
from .forms import MovimentoForm
from .leitura_extrato import normal
from .models import Categoria, Conta, LinhaExtrato, LoteExtrato, Movimento, RegraClassificacaoExtrato


def corpo(request):
    if request.content_type != 'application/json' or len(request.body) > 1024 * 1024:
        raise ValidationError('Envie uma conferência JSON de até 1 MB.')
    try:
        dados = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        raise ValidationError('Conferência inválida.')
    servico.exigir(isinstance(dados, dict), 'Envie os campos da conferência.')
    return dados


def escopo(request):
    lote = get_object_or_404(LoteExtrato.objects.select_related('conta'), pk=request.GET['lote']) if request.GET.get('lote') else None
    conta = lote.conta if lote else get_object_or_404(Conta, pk=request.GET.get('conta'))
    return lote, conta


@contrato(permissao='financeiro.ver')
def inicio(request):
    lotes = LoteExtrato.objects.select_related('conta').defer('conteudo', 'pdf_origem').prefetch_related('linhas_registradas', 'exclusoes').order_by('-criado_em')
    pagina = request.GET.get('pagina', '1')
    servico.exigir(pagina.isdigit() and 0 < int(pagina) <= 100000, 'Página inválida.')
    pos = (int(pagina) - 1) * 30
    legado = Conta.objects.filter(linhas__importacao__isnull=True).distinct()
    return JsonResponse({'versao': 1, 'titulo': 'Importações do extrato', 'dados': {}, 'acoes': [], 'filtros': [],
                         'lotes': [servico.resumo_lote(l) for l in lotes[pos:pos + 30]],
                         'pagina': int(pagina), 'total': lotes.count(),
                         'legadas': [{'id': c.pk, 'nome': c.nome} for c in legado],
                         'editar': pode(request.user, 'financeiro.editar')})


@contrato(permissao='financeiro.ver')
def linhas(request):
    lote, conta = escopo(request)
    valores = servico._escopo(lote, conta).select_related('conta', 'movimento').order_by('pk')
    pagina = request.GET.get('pagina', '1')
    servico.exigir(pagina.isdigit() and 0 < int(pagina) <= 100000, 'Página inválida.')
    pos = (int(pagina) - 1) * 50
    return JsonResponse({'lote': servico.resumo_lote(lote) if lote else None, 'conta': conta.nome,
                         'linhas': [servico.linha_publica(l) for l in valores[pos:pos + 50]],
                         'total': valores.count(), 'pagina': int(pagina),
                         'historico': [{'id': str(e.pk), 'quando': e.criada_em.isoformat(), 'operador': str(e.operador),
                                        'retiradas': e.resultado.get('retiradas', [])} for e in conta.exclusaoextrato_set.filter(lote=lote).select_related('operador').order_by('-criada_em')]})


@contrato(metodo='POST', permissao='financeiro.editar')
def prever(request):
    lote, conta = escopo(request)
    return JsonResponse(servico.prever(lote, conta, corpo(request), request.user))


@contrato(metodo='POST', permissao='financeiro.editar')
def excluir(request):
    return JsonResponse(servico.excluir(corpo(request), request.user))


@contrato(metodo='POST', permissao='financeiro.editar')
def desconciliar(request, pk, operacao):
    linha = get_object_or_404(LinhaExtrato.objects.select_related('conta', 'movimento'), pk=pk)
    dados = corpo(request)
    return JsonResponse(servico.prever_desconciliacao(linha, request.user) if operacao == 'prever'
                        else servico.desconciliar(linha, dados, request.user))


@contrato(permissao='financeiro.ver')
def classificacao(request):
    ids = request.GET.getlist('linha')
    servico.exigir(len(ids) <= 300 and all(i.isdigit() for i in ids), 'Seleção de linhas inválida.')
    dados = {}
    for linha in servico.ativas().filter(pk__in=ids).select_related('conta', 'movimento'):
        candidatos = extrato.sugestoes(linha) if linha.pendente() else []
        dados[str(linha.pk)] = {**servico.classificacao(linha, candidatos),
                               'versoes_movimentos': {str(m.pk): servicos.versao(m) for m in candidatos}}
    return JsonResponse({'linhas': dados,
                         'autorizacoes': [{'id': a.pk, 'nome': str(a)} for a in MovimentoForm().fields['autorizacao'].queryset],
                         'categorias': [{'id': c.pk, 'nome': str(c), 'tipo': c.tipo, 'autorizacao': c.autorizacao}
                                        for c in Categoria.objects.filter(ativa=True)]})


@contrato(permissao='financeiro.ver')
def buscar(request, pk):
    linha = get_object_or_404(servico.ativas(), pk=pk)
    candidatos = Movimento.objects.filter(Q(conta=linha.conta) | Q(conta__isnull=True),
        cancelado=False, data_pagamento__isnull=True, linha_extrato__isnull=True,
        tipo=Movimento.RECEITA if linha.valor > 0 else Movimento.DESPESA, valor=abs(linha.valor))
    consulta = request.GET.get('q', '').strip()[:200]
    if consulta:
        candidatos = candidatos.filter(Q(descricao__icontains=consulta) | Q(contraparte__icontains=consulta) | Q(documento__icontains=consulta))
    return JsonResponse({'candidatos': [{'id': m.pk, 'descricao': m.descricao, 'data': str(m.vence_em()),
                                         'valor': str(m.valor), 'versao': servicos.versao(m),
                                         'contraparte': m.contraparte} for m in candidatos.order_by('data', 'pk')[:30]]})


@contrato(metodo=('GET', 'POST'), permissao='financeiro.editar')
def regras(request):
    if request.method == 'POST':
        dados = corpo(request)
        conta = get_object_or_404(Conta, pk=dados.get('conta'))
        if dados.get('id'):
            regra = get_object_or_404(RegraClassificacaoExtrato, pk=dados['id'], conta=conta)
            regra.ativa = False
            regra._history_user = request.user
            regra.save()
        else:
            categoria = get_object_or_404(Categoria, pk=dados.get('categoria'), ativa=True)
            padrao = normal(str(dados.get('padrao', '')).strip())
            servico.exigir(5 <= len(padrao) <= 200, 'Informe um padrão bancário com 5 a 200 caracteres.')
            regra = RegraClassificacaoExtrato(conta=conta, categoria=categoria, padrao=padrao, criada_por=request.user)
            regra._history_user = request.user
            regra.save()
    return JsonResponse({'regras': [{'id': r.pk, 'conta_id': r.conta_id, 'conta': r.conta.nome, 'padrao': r.padrao,
                                     'categoria': str(r.categoria), 'ativa': r.ativa}
                                    for r in RegraClassificacaoExtrato.objects.select_related('conta', 'categoria').order_by('-pk')],
                         'contas': [{'id': c.pk, 'nome': c.nome} for c in Conta.objects.filter(ativa=True)]})


urlpatterns = [path('', inicio), path('linhas/', linhas), path('prever/', prever), path('excluir/', excluir),
               path('classificacao/', classificacao), path('regras/', regras),
               path('buscar/<int:pk>/', buscar),
               path('desconciliar/<int:pk>/<str:operacao>/', desconciliar)]
