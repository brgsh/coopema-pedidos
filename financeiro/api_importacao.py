"""Authenticated private statement review, immutable model versions and idempotent commits."""
import io

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils import timezone

from pedidos.api_interface import contrato, corpo
from pedidos.perfis import pode
from . import importacao_extrato as servico
from .models import Conta, LoteExtrato, ModeloExtrato

P = '/api/v1/financeiro/importacao/'
CAMPOS_MODELO = ('aba', 'cabecalho', 'colunas', 'separador', 'data_formato', 'decimal', 'leitor', 'identificador_confiavel')


def _lote(request, pk):
    lote = get_object_or_404(LoteExtrato.objects.select_related('conta', 'modelo'), pk=pk)
    return lote


def _publico(lote):
    meta = dict(lote.resumo.get('meta', {}))
    return {
        'id': str(lote.pk), 'arquivo': lote.nome_arquivo, 'sha256': lote.sha256, 'formato': lote.formato,
        'conta': {'id': lote.conta_id, 'nome': lote.conta.nome, 'banco': lote.conta.banco,
                  'agencia': lote.conta.agencia, 'numero': lote.conta.numero, 'digito': lote.conta.digito},
        'origem': lote.origem, 'modelo': lote.modelo_id, 'revisao': lote.revisao,
        'configuracao': lote.configuracao, 'linhas': lote.linhas, 'resumo': lote.resumo,
        'meta': meta, 'confirmado': lote.confirmado_em is not None,
        'arquivo_url': P + str(lote.pk) + '/arquivo/',
        'pdf_url': P + str(lote.pk) + '/pdf/' if lote.pdf_origem else None,
        'historico': [{'numero': r.numero, 'operador': str(r.operador), 'quando': r.criada_em.isoformat()}
                     for r in lote.revisoes.select_related('operador').order_by('numero')],
    }


@contrato(permissao='financeiro.editar')
def inicio(request):
    modelos = ModeloExtrato.objects.select_related('criado_por', 'ativado_por').order_by('nome', '-versao')
    lotes = LoteExtrato.objects.select_related('conta').defer('conteudo', 'pdf_origem', 'linhas', 'configuracao', 'resumo').order_by('-criado_em')
    return JsonResponse({
        'contas': list(Conta.objects.filter(ativa=True, tipo=Conta.BANCO).values('id', 'nome', 'banco', 'agencia', 'numero', 'digito')),
        'modelos': [{'id': m.pk, 'nome': m.nome, 'banco': m.banco, 'formato': m.formato, 'estrutura': m.estrutura,
                     'versao': m.versao, 'ativo': m.ativo, 'criado_por': str(m.criado_por),
                     'ativado_por': str(m.ativado_por) if m.ativado_por_id else None} for m in modelos],
        'lotes': [{'id': str(l.pk), 'arquivo': l.nome_arquivo, 'conta': l.conta.nome, 'confirmado': bool(l.confirmado_em),
                   'criado_em': l.criado_em.isoformat()} for l in lotes[:30]],
        'gestao_modelos': pode(request.user, 'financeiro.modelos'),
        'autorizar_duplicidade': pode(request.user, 'financeiro.autorizar'),
        'limite_mb': 10, 'pdf': 'Cresol com camada de texto, layout agrupado por dia', 'ocr': False,
    })


@contrato(permissao='financeiro.editar')
def planilha(request):
    return FileResponse(io.BytesIO(servico.modelo_excel()), as_attachment=True, filename='COOPEMA_MODELO_EXTRATO.xlsx',
                        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@contrato(metodo='POST', permissao='financeiro.editar')
def criar(request):
    if len(request.FILES.getlist('arquivo')) != 1 or sum(len(request.FILES.getlist(k)) for k in request.FILES) != 1:
        raise ValidationError('Envie um único extrato por vez pelo campo Enviar extrato.')
    conta = get_object_or_404(Conta, pk=request.POST.get('conta'), ativa=True, tipo=Conta.BANCO)
    lote = servico.criar(conta, request.FILES['arquivo'], request.user, referencia_origem=request.POST.get('referencia_origem', ''))
    # A receipt for a previous import is still subject to current access.
    lote = _lote(request, lote.pk)
    return JsonResponse(_publico(lote))


@contrato(permissao='financeiro.editar')
def consultar(request, pk):
    return JsonResponse(_publico(_lote(request, pk)))


@contrato(metodo='POST', permissao='financeiro.editar')
@transaction.atomic
def revisar(request, pk):
    lote = _lote(request, pk)
    dados = corpo(request)
    if lote.revisao != dados.get('revisao'):
        raise ValidationError('A prévia foi atualizada. Abra a revisão atual.')
    config = dados.get('configuracao')
    if not isinstance(config, dict):
        raise ValidationError('Informe a configuração revisada.')
    if dados.get('modelo'):
        modelo = get_object_or_404(ModeloExtrato, pk=dados['modelo'], formato=lote.formato,
                                  estrutura=lote.resumo['meta']['estrutura'])
        if lote.modelo_id != modelo.pk:
            config = {k: v for k, v in config.items() if k not in CAMPOS_MODELO and k != 'decisoes'}
            config = {**modelo.configuracao, **config}
        lote.modelo = modelo
    elif 'modelo' in dados:
        lote.modelo = None
    config.pop('modelos_ambiguos', None)
    return JsonResponse(_publico(servico.revisar(lote, config, request.user)))


@contrato(metodo='POST', permissao='financeiro.editar')
def confirmar(request, pk):
    dados = corpo(request)
    lote, alterado = servico.confirmar(_lote(request, pk), dados.get('revisao'), request.user)
    lote = _lote(request, lote.pk)
    return JsonResponse({**_publico(lote), 'precisa_reconferir': alterado})


@contrato(permissao='financeiro.editar')
def arquivo(request, pk, tipo):
    lote = _lote(request, pk)
    conteudo = lote.conteudo if tipo == 'arquivo' else lote.pdf_origem
    nome = lote.nome_arquivo if tipo == 'arquivo' else lote.nome_pdf
    if not conteudo:
        from django.http import Http404
        raise Http404
    return FileResponse(io.BytesIO(bytes(conteudo)), as_attachment=True, filename=nome)


@contrato(metodo='POST', permissao='financeiro.modelos')
@transaction.atomic
def salvar_modelo(request, pk):
    lote = _lote(request, pk)
    dados = corpo(request)
    nome = str(dados.get('nome', '')).strip()
    banco = str(dados.get('banco', '')).strip()
    if not nome or len(nome) > 120 or len(banco) > 100:
        raise ValidationError('Informe nome e banco com até 120 e 100 caracteres, respectivamente.')
    if not lote.resumo.get('pode_confirmar'):
        raise ValidationError('Resolva as pendências da prévia antes de salvar o modelo conferido.')
    config = {k: lote.configuracao[k] for k in CAMPOS_MODELO if k in lote.configuracao}
    args = {}
    if dados.get('anterior'):
        anterior = get_object_or_404(ModeloExtrato, pk=dados['anterior'])
        if anterior.formato != lote.formato or anterior.banco != banco:
            raise ValidationError('A nova versão deve manter banco e formato da família de modelos.')
        args['familia'] = anterior.familia
        args['versao'] = (ModeloExtrato.objects.filter(familia=anterior.familia).aggregate(n=Max('versao'))['n'] or 0) + 1
    modelo = ModeloExtrato(nome=nome, banco=banco, formato=lote.formato, estrutura=lote.resumo['meta']['estrutura'],
                           configuracao=config, criado_por=request.user, **args)
    modelo._history_user = request.user
    modelo.save()
    return JsonResponse({'id': modelo.pk, 'versao': modelo.versao, 'ativo': False})


@contrato(metodo='POST', permissao='financeiro.modelos')
@transaction.atomic
def ativar_modelo(request, pk):
    modelo = get_object_or_404(ModeloExtrato, pk=pk)
    for anterior in ModeloExtrato.objects.filter(familia=modelo.familia, ativo=True).exclude(pk=pk):
        anterior.ativo = False
        anterior._history_user = request.user
        anterior.save(update_fields=['ativo'])
    modelo.ativo, modelo.ativado_por, modelo.ativado_em = True, request.user, timezone.now()
    modelo._history_user = request.user
    modelo.save(update_fields=['ativo', 'ativado_por', 'ativado_em'])
    return JsonResponse({'id': modelo.pk, 'ativo': True})


urlpatterns = [
    path('', inicio), path('planilha.xlsx', planilha), path('criar/', criar),
    path('modelos/<int:pk>/ativar/', ativar_modelo),
    path('<uuid:pk>/', consultar), path('<uuid:pk>/revisar/', revisar), path('<uuid:pk>/confirmar/', confirmar),
    path('<uuid:pk>/modelo/', salvar_modelo),
    path('<uuid:pk>/<str:tipo>/', arquivo),
]
