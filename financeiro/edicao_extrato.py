"""Versioned correction of saved bank rows with immutable origin and explicit effects."""
from decimal import Decimal
import hashlib
import json
import uuid

from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from . import extrato, servicos
from .models import Conta, LinhaExtrato, Movimento

SALT = 'financeiro.edicao_linha.v1'


def publico(linha):
    original = extrato.dados_originais(linha)
    historico = []
    anterior = None
    for h in linha.history.select_related('history_user').order_by('history_id'):
        valores = {'data': str(h.data), 'descricao': h.descricao, 'valor': str(h.valor), 'movimento': h.movimento_id, 'ignorada': h.ignorada, 'excluida_em': str(h.excluida_em or ''), 'importacao': str(h.importacao_id or ''), 'reimportada_de': h.reimportada_de_id}
        alteracoes = {k: {'antes': anterior[k], 'depois': v} for k, v in valores.items() if anterior is not None and anterior[k] != v}
        historico.append({'id': h.history_id, 'operador': str(h.history_user) if h.history_user else 'Sistema',
                          'quando': h.history_date.isoformat(), 'acao': h.history_change_reason or 'Registro', 'alteracoes': alteracoes})
        anterior = valores
    return {'id': linha.pk, 'data': str(linha.data), 'descricao': linha.descricao, 'valor': str(linha.valor),
            'excluida_em': str(linha.excluida_em or ''), 'conta': str(linha.conta), 'movimento': linha.movimento_id, 'ignorada': linha.ignorada,
            'versao_linha': extrato.versao_linha(linha),
            'original': {**original, 'data': str(original['data']), 'valor': str(original['valor'])}, 'historico': historico}


def _valores(dados):
    try:
        data = extrato._data(str(dados.get('data', '')))
        valor = extrato._decimal(str(dados.get('valor', ''))).quantize(Decimal('0.01'))
    except (ValueError, TypeError):
        raise ValidationError('Informe data e valor válidos.')
    if not isinstance(dados.get('descricao'), str):
        raise ValidationError('Informe a descrição em texto.')
    descricao = dados['descricao'].strip()
    if not descricao or len(descricao) > 300:
        raise ValidationError('Informe uma descrição com até 300 caracteres.')
    if abs(valor) >= Decimal('1000000000000'):
        raise ValidationError('O valor ultrapassa a capacidade do campo financeiro.')
    return data, descricao, valor


def _compativel(linha, data, valor):
    m = linha.movimento
    return bool(m and m.pago() and not m.cancelado and m.data_pagamento == data and m.conta_id == linha.conta_id
                and m.valor == abs(valor) and (valor > 0) == (m.tipo == Movimento.RECEITA))


def _contribuicao(m, conta):
    if not m or m.cancelado or not m.data_pagamento or not conta.data_saldo < m.data_pagamento <= timezone.localdate():
        return Decimal('0')
    total = Decimal('0')
    if m.conta_id == conta.pk:
        total += m.valor if m.tipo == Movimento.RECEITA else -m.valor
    if m.tipo == Movimento.TRANSFERENCIA and m.conta_destino_id == conta.pk:
        total += m.valor
    return total


def _plano(linha, dados):
    extrato._conferir_versao(linha, None)
    data, descricao, valor = _valores(dados)
    desvincular = linha.movimento_id is not None and not _compativel(linha, data, valor)
    origens = Q(data=data, descricao=descricao, valor=valor) | Q(origem_preservada__data=data, origem_preservada__descricao=descricao, origem_preservada__valor=valor)
    duplicadas = list(LinhaExtrato.objects.filter(origens, conta=linha.conta, excluida_em__isnull=True).exclude(pk=linha.pk).order_by('pk').values('id', 'data', 'descricao', 'valor', 'movimento_id', 'ignorada'))
    for r in duplicadas:
        r['data'], r['valor'] = str(r['data']), str(r['valor'])
    soma = LinhaExtrato.objects.filter(conta=linha.conta, excluida_em__isnull=True).aggregate(s=Sum('valor'))['s'] or Decimal('0')
    contas = {linha.conta_id}
    movimento = linha.movimento
    if desvincular and movimento:
        contas.update(c for c in (movimento.conta_id, movimento.conta_destino_id) if c)
    saldos = []
    for conta in Conta.objects.filter(pk__in=contas).order_by('pk'):
        antes = servicos.saldo_da_conta(conta)
        depois = antes - (_contribuicao(movimento, conta) if desvincular else Decimal('0'))
        saldos.append({'conta': conta.nome, 'antes': str(antes), 'depois': str(depois)})
    return {
        'dados': {'data': str(data), 'descricao': descricao, 'valor': str(valor)},
        'mudancas': {k: {'antes': v, 'depois': novo} for k, v, novo in (
            ('data', str(linha.data), str(data)), ('descricao', linha.descricao, descricao), ('valor', str(linha.valor), str(valor))) if v != novo},
        'versao_linha': extrato.versao_linha(linha),
        'versao_movimento': servicos.versao(movimento) if movimento else '', 'movimento': linha.movimento_id,
        'desconciliar': desvincular, 'cancelar_origem_banco': bool(desvincular and movimento.origem == 'banco'),
        'duplicadas': duplicadas, 'soma_extrato_antes': str(soma), 'soma_extrato_depois': str(soma - linha.valor + valor),
        'saldos_contas': saldos,
    }


def _estado(plano):
    return hashlib.sha256(json.dumps(plano, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def prever(linha, dados, usuario):
    if str(dados.get('versao_linha')) != extrato.versao_linha(linha):
        raise ValidationError('A linha foi alterada. Atualize o histórico e confira novamente.')
    plano = _plano(linha, dados)
    token = signing.dumps({'linha': linha.pk, 'usuario': usuario.pk, 'operacao': str(uuid.uuid4()), 'dados': plano['dados'], 'estado': _estado(plano)}, salt=SALT, compress=True)
    return {**plano, 'token': token}


@transaction.atomic
def salvar(linha, dados, usuario):
    if not isinstance(dados.get('token'), str):
        raise ValidationError('Confira novamente a alteração antes de salvar.')
    try:
        assinado = signing.loads(dados['token'], salt=SALT)
    except (signing.BadSignature, TypeError):
        raise ValidationError('Confira novamente a alteração antes de salvar.')
    if assinado.get('linha') != linha.pk or assinado.get('usuario') != usuario.pk:
        raise ValidationError('Esta confirmação pertence a outra conferência.')
    atual = LinhaExtrato.objects.select_for_update().select_related('movimento', 'conta').get(pk=linha.pk)
    motivo = 'edição de linha bancária ' + assinado['operacao']
    anterior = atual.history.filter(history_change_reason=motivo, history_user=usuario).first()
    if anterior:
        return {'linha': publico(atual), 'repetida': True, 'edicao': anterior.history_id}
    plano = _plano(atual, assinado['dados'])
    if _estado(plano) != assinado['estado']:
        raise ValidationError('A linha, a conciliação ou as correspondências mudaram. Recalcule a alteração.')
    if plano['duplicadas'] and dados.get('duplicidade_conferida') is not True:
        raise ValidationError('Confira as linhas semelhantes antes de salvar.')
    if plano['desconciliar'] and dados.get('confirmar_desconciliacao') is not True:
        raise ValidationError('Confirme o efeito da desconciliação antes de salvar.')
    if not plano['mudancas']:
        return {'linha': publico(atual), 'repetida': False, 'sem_alteracao': True}
    extrato.preservar_origem(atual, usuario)
    if plano['desconciliar']:
        extrato.desfazer(atual, usuario, versao=plano['versao_linha'])
    atual.data, atual.descricao, atual.valor = _valores(plano['dados'])
    atual._history_user = usuario
    atual._change_reason = motivo
    atual.save()
    return {'linha': publico(atual), 'repetida': False, 'edicao': int(extrato.versao_linha(atual))}
