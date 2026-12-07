"""
Endpoint único do assistente para as telas do Next (JSON, só POST, com CSRF):

- {"tarefa", "texto", "params"} -> cria o pedido e devolve {"id", "status"};
- {"id"} -> andamento; pronta: a saída (campos a preencher ou prévia); erro: o motivo;
- {"id", "aplicar": true} -> grava a sugestão conferida (só tarefas com aplicar) e devolve a mensagem;
- {"id", "enviado": {campo: valor}} -> a pessoa enviou o formulário preenchido: guarda se mudou algum campo;
- {"id", "descartar": true} -> a pessoa descartou a sugestão.

Cada usuário só vê e aplica os próprios pedidos. A permissão de cada tarefa é conferida pelo módulo dono dela,
no pedir e de novo no aplicar.
"""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.urls import path
from django.utils import timezone

from pedidos.api_interface import contrato, corpo

from . import servico
from .models import Sugestao
from .tarefas import REGISTRO


def _json(dados, status=200):
    return JsonResponse(dados, status=status, json_dumps_params={'ensure_ascii': False})


@contrato(metodo='POST')
def assistente(request):
    dados = corpo(request)
    if dados.get('id') is not None:
        try:
            pk = int(dados['id'])
        except (TypeError, ValueError):
            raise ValidationError('Pedido inválido.')
        s = Sugestao.objects.filter(pk=pk, usuario=request.user, tarefa__in=REGISTRO).first()
        if s is None:
            return _json({'erro': {'codigo': 'nao_encontrado', 'mensagem': 'Pedido não encontrado.'}}, 404)
        tarefa = REGISTRO[s.tarefa]
        if dados.get('aplicar'):
            if tarefa.aplicar is None or servico.situacao(s) != Sugestao.PRONTA:
                raise ValidationError('Esta sugestão não pode ser aplicada.')
            if (s.saida or {}).get('aplicada_em'):
                raise ValidationError('Esta sugestão já foi aplicada.')
            with transaction.atomic():
                mensagem = tarefa.aplicar(request, s)
                s.saida = {**s.saida, 'aplicada_em': timezone.now().isoformat()}
                s.save(update_fields=['saida'])
                servico.marcar(s, Sugestao.ACEITA)
            return _json({'ok': True, 'mensagem': mensagem})
        if isinstance(dados.get('enviado'), dict):
            servico.marcar_enviado(s, dados['enviado'])
            return _json({'ok': True})
        if dados.get('descartar'):
            servico.marcar(s, Sugestao.DESCARTADA)
            return _json({'ok': True})
        status = servico.situacao(s)
        r = {'ok': True, 'id': s.pk, 'status': status}
        if status == Sugestao.PRONTA:
            r['saida'] = s.saida
        elif status == Sugestao.ERRO:
            r['erro'] = s.erro
        return _json(r)
    tarefa = REGISTRO.get(dados.get('tarefa'))
    if tarefa is None:
        raise ValidationError('Tarefa do assistente desconhecida.')
    texto = str(dados.get('texto') or '').strip()
    if len(texto) < tarefa.minimo:
        raise ValidationError('Escreva um pouco mais para o assistente entender.')
    texto = texto[:tarefa.maximo]
    params = dados.get('params') if isinstance(dados.get('params'), dict) else {}
    s = tarefa.pedir(request, texto, params)
    return _json({'ok': True, 'id': s.pk, 'status': s.status})


urlpatterns = [path('', assistente)]
