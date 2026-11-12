"""Reviewed statement removal and explained classification in the account's scope."""
from collections import Counter
from decimal import Decimal
import hashlib
import json
import uuid

from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import extrato, servicos
from .edicao_extrato import _contribuicao
from .leitura_extrato import normal
from .models import (Categoria, Conta, ExclusaoExtrato, LinhaExtrato, LoteExtrato,
                     Movimento, RegraClassificacaoExtrato)

SALT = 'financeiro.retirada_extrato.v1'
ZERO = Decimal('0')


def exigir(condicao, mensagem):
    if not condicao:
        raise ValidationError(mensagem)


def ativas():
    return LinhaExtrato.objects.filter(excluida_em__isnull=True)


def _escopo(lote, conta):
    return LinhaExtrato.objects.filter(importacao=lote, conta=conta)


def dependencia(linha):
    movimento = linha.movimento
    if movimento is None:
        movimento = Movimento.objects.filter(origem='banco', origem_id=linha.pk).filter(
            Q(cancelado=False) | Q(data_pagamento__isnull=False)).first()
    if movimento is None:
        return None
    return {'movimento': movimento.pk, 'descricao': movimento.descricao,
            'baixa': str(movimento.data_pagamento or ''), 'valor': str(movimento.valor),
            'origem': movimento.origem, 'versao': servicos.versao(movimento),
            'pode_desconciliar': linha.movimento_id == movimento.pk,
            'efeito': 'Estornar a baixa e cancelar o lançamento criado pelo extrato.'
                      if movimento.origem == 'banco' else 'Estornar a baixa e preservar o lançamento independente.'}


def linha_publica(linha):
    return {'id': linha.pk, 'data': str(linha.data), 'descricao': linha.descricao,
            'valor': str(linha.valor), 'versao_linha': extrato.versao_linha(linha),
            'excluida_em': linha.excluida_em.isoformat() if linha.excluida_em else None,
            'situacao': 'excluida' if linha.excluida_em else 'conciliada' if linha.movimento_id
                        else 'ignorada' if linha.ignorada else 'pendente',
            'dependencia': dependencia(linha)}


def resumo_lote(lote):
    linhas = list(lote.linhas_registradas.all())
    estados = Counter('excluida' if l.excluida_em else 'conciliada' if l.movimento_id
                      else 'ignorada' if l.ignorada else 'pendente' for l in linhas)
    datas = [r.get('data') for r in lote.linhas if r.get('classe') == 'movimento' and r.get('data')]
    retiradas = sum(len(e.resultado.get('retiradas', [])) for e in lote.exclusoes.all())
    return {'id': str(lote.pk), 'conta_id': lote.conta_id, 'conta': lote.conta.nome,
            'arquivo': lote.nome_arquivo, 'criado_em': lote.criado_em.isoformat(),
            'confirmado_em': lote.confirmado_em.isoformat() if lote.confirmado_em else None,
            'inicio': min(datas, default=''), 'fim': max(datas, default=''), 'contagens': dict(estados),
            'ativas': len(linhas) - estados['excluida'], 'retiradas_historicas': retiradas,
            'estado': 'Em conferência' if not lote.confirmado_em else 'Excluído' if retiradas and not any(l.excluida_em is None for l in linhas)
                      else 'Parcialmente excluído' if retiradas else 'Importado',
            'referencias_outros_lotes': sum(1 for r in lote.linhas if r.get('linha_id') and r['linha_id'] not in {l.pk for l in linhas})}


def _selecao(lote, conta, dados):
    linhas = _escopo(lote, conta).filter(excluida_em__isnull=True).select_related('conta', 'movimento').order_by('pk')
    modo = dados.get('modo')
    exigir(modo in ('todas', 'selecionadas'), 'Escolha a importação inteira ou linhas selecionadas.')
    if modo == 'selecionadas':
        ids = dados.get('linhas')
        exigir(isinstance(ids, list) and 0 < len(ids) <= 20000 and all(type(i) is int for i in ids), 'Selecione as linhas por seus números.')
        exigir(len(set(ids)) == len(ids), 'A seleção contém linhas repetidas.')
        linhas = linhas.filter(pk__in=ids)
        exigir(linhas.count() == len(ids), 'A seleção contém linhas retiradas ou de outra importação. Atualize a lista.')
    return list(linhas)


def _plano(lote, conta, dados):
    linhas = _selecao(lote, conta, dados)
    exigir(bool(linhas), 'Esta seleção não contém linhas ativas.')
    publicas = [linha_publica(l) for l in linhas]
    elegiveis = [l['id'] for l in publicas if not l['dependencia']]
    return {'lote': str(lote.pk) if lote else None, 'conta_id': conta.pk, 'conta': conta.nome,
            'arquivo': lote.nome_arquivo if lote else 'Linhas anteriores sem lote identificado',
            'quantidade': len(linhas), 'entradas': str(sum((l.valor for l in linhas if l.valor > 0), ZERO)),
            'saidas': str(-sum((l.valor for l in linhas if l.valor < 0), ZERO)),
            'elegiveis': elegiveis, 'bloqueadas': [l for l in publicas if l['dependencia']],
            'linhas': publicas, 'modo': dados['modo']}


def _hash(plano):
    return hashlib.sha256(json.dumps(plano, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def prever(lote, conta, dados, usuario):
    plano = _plano(lote, conta, dados)
    token = signing.dumps({'operacao': str(uuid.uuid4()), 'usuario': usuario.pk,
                           'lote': str(lote.pk) if lote else None, 'conta': conta.pk,
                           'selecao': {'modo': dados['modo'], 'linhas': [l['id'] for l in plano['linhas']]},
                           'estado': _hash(plano)}, salt=SALT, compress=True)
    return {**plano, 'token': token}


@transaction.atomic
def excluir(dados, usuario):
    try:
        assinado = signing.loads(dados.get('token', ''), salt=SALT)
    except (signing.BadSignature, TypeError):
        raise ValidationError('Confira a seleção antes de confirmar a exclusão.')
    exigir(assinado['usuario'] == usuario.pk, 'Esta conferência pertence a outro operador.')
    # The receipt insert obtains the SQLite writer lock before reading the reviewed state.
    registro, novo = ExclusaoExtrato.objects.get_or_create(pk=assinado['operacao'], defaults={
        'lote_id': assinado['lote'], 'conta_id': assinado['conta'], 'operador': usuario})
    if not novo:
        return {**registro.resultado, 'repetida': True}
    lote = LoteExtrato.objects.get(pk=assinado['lote']) if assinado['lote'] else None
    conta = Conta.objects.get(pk=assinado['conta'])
    plano = _plano(lote, conta, assinado['selecao'])
    exigir(_hash(plano) == assinado['estado'], 'A seleção ou suas dependências mudaram. Confira novamente antes de excluir.')
    exigir(bool(plano['elegiveis']), 'Resolva as dependências antes de excluir estas linhas.')
    exigir(not plano['bloqueadas'] or dados.get('somente_elegiveis') is True,
           'Confirme explicitamente a exclusão somente das linhas elegíveis.')
    agora = timezone.now()
    for linha in _escopo(lote, conta).select_for_update().filter(pk__in=plano['elegiveis']):
        extrato.preservar_origem(linha, usuario)
        linha.excluida_em, linha.excluida_por = agora, usuario
        linha._history_user = usuario
        linha._change_reason = 'retirada da importação ' + str(registro.pk)
        linha.save()
    registro.resultado = {'operacao': str(registro.pk), 'retiradas': plano['elegiveis'],
                          'quantidade': len(plano['elegiveis']), 'quando': agora.isoformat(),
                          'operador': str(usuario), 'conferencia': plano}
    registro.save(update_fields=['resultado'])
    return {**registro.resultado, 'repetida': False}


def prever_desconciliacao(linha, usuario):
    dep = dependencia(linha)
    exigir(dep and dep['pode_desconciliar'], 'Esta dependência exige tratamento na origem financeira.')
    contas = Conta.objects.filter(pk__in={linha.conta_id, linha.movimento.conta_destino_id} - {None})
    saldos = [{'conta': c.nome, 'antes': str(servicos.saldo_da_conta(c)),
               'depois': str(servicos.saldo_da_conta(c) - _contribuicao(linha.movimento, c))} for c in contas]
    plano = {'linha': linha.pk, 'versao_linha': extrato.versao_linha(linha), 'dependencia': dep, 'saldos': saldos}
    return {**plano, 'token': signing.dumps({'usuario': usuario.pk, 'plano': plano}, salt=SALT + '.desconciliar')}


@transaction.atomic
def desconciliar(linha, dados, usuario):
    try:
        assinado = signing.loads(dados.get('token', ''), salt=SALT + '.desconciliar')
    except (signing.BadSignature, TypeError):
        raise ValidationError('Confira os efeitos da desconciliação.')
    atual = LinhaExtrato.objects.select_for_update().select_related('movimento', 'conta').get(pk=linha.pk)
    exigir(assinado['usuario'] == usuario.pk and assinado['plano']['linha'] == atual.pk, 'Conferência de outro operador ou linha.')
    novo = prever_desconciliacao(atual, usuario)
    exigir({k: v for k, v in novo.items() if k != 'token'} == assinado['plano'], 'A conciliação mudou. Confira seus efeitos novamente.')
    extrato.desfazer(atual, usuario, versao=assinado['plano']['versao_linha'])
    return {'mensagem': 'Conciliação desfeita. A linha está disponível para nova conferência.'}


def classificacao(linha, candidatos):
    if not linha.pendente() or candidatos:
        return {'categorias': [], 'explicacao': ''}
    descricao = normal(linha.descricao)
    tipo = Movimento.RECEITA if linha.valor > 0 else Movimento.DESPESA
    regras = RegraClassificacaoExtrato.objects.filter(conta=linha.conta, ativa=True, categoria__ativa=True,
                                                      categoria__tipo=tipo).select_related('categoria')
    categorias = {r.categoria_id: r.categoria for r in regras if normal(r.padrao) in descricao}
    explicacao = 'Regra cadastrada para este padrão bancário.'
    if not categorias:
        historico = ativas().filter(conta=linha.conta, movimento__cancelado=False, movimento__data_pagamento__isnull=False,
                                    movimento__categoria__ativa=True, movimento__tipo=tipo).exclude(pk=linha.pk).select_related('movimento__categoria')
        contagem = Counter()
        genericas = {'pagamento de titulos', 'pagamento de titulo', 'debito', 'credito', 'pix', 'transferencia', 'pagamento'}
        for anterior in historico:
            favorecido = normal(anterior.movimento.contraparte)
            mesmo_favorecido = len(favorecido) >= 5 and favorecido not in genericas and favorecido in descricao
            mesmo_padrao = descricao not in genericas and len(descricao) >= 8 and descricao == normal(anterior.descricao)
            if mesmo_favorecido or mesmo_padrao:
                cat = anterior.movimento.categoria
                categorias[cat.pk] = cat
                contagem[cat.pk] += 1
        categorias = {pk: cat for pk, cat in categorias.items() if contagem[pk] >= 2}
        explicacao = 'Usada em conciliações confirmadas deste favorecido ou histórico bancário.'
    return {'categorias': [{'id': c.pk, 'nome': str(c)} for c in categorias.values()],
            'explicacao': explicacao if categorias else ''}
