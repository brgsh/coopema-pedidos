"""
Trilha de cada número da semana: valor bruto da planilha da SMED → opção humana (coluna/arredondamento) → alterações
da semana → programado final → recibo. E o que falta (preço, equivalência de unidade) para o operador resolver.
Só lê.
"""

import csv
import io
from decimal import Decimal

from django.db.models import Q

from . import servicos
from .models import AlteracaoItem, DecisaoColuna, Entrega, ItemEntrega, Recibo


def trilha(rede, data):
    linhas = []
    alteracoes = list(AlteracaoItem.objects.filter(alteracao__rede=rede, alteracao__data=data,
                                                   status=AlteracaoItem.APLICADA).select_related('decidido_por', 'alteracao'))
    recibos = {r.entrega_id: r for r in Recibo.objects.filter(rede=rede, data=data, status=Recibo.EMITIDO)}
    itens = (ItemEntrega.objects.filter(entrega__rede=rede, entrega__data=data)
             .select_related('entrega__escola', 'entrega__modalidade', 'entrega__rota', 'produto', 'importacao')
             .order_by('entrega__escola__nome', 'entrega__modalidade__ordem', 'produto__nome'))
    for item in itens:
        e = item.entrega
        decisao = (DecisaoColuna.objects.filter(importacao=item.importacao, data=data).select_related('decidido_por').first()
                   if item.importacao_id else None)
        mudancas = [a for a in alteracoes if a.escola_id == e.escola_id and (a.modalidade_id in (None, e.modalidade_id))
                    and (a.produto_id == item.produto_id or a.tipo == AlteracaoItem.CANCELAR_ESCOLA)]
        recibo = recibos.get(e.pk)
        no_recibo = None
        if recibo:
            no_recibo = next((i['quantidade'] for i in recibo.dados['itens'] if i['produto'] == item.produto.nome.upper()), None)
        final = item.quantidade if e.status == Entrega.PROGRAMADA else Decimal('0')
        linhas.append({
            'data': data, 'escola': e.escola.nome, 'modalidade': e.modalidade.nome, 'rota': e.rota.numero if e.rota_id else None,
            'produto': item.produto.nome, 'unidade_smed': item.unidade_fonte, 'arquivo': item.importacao.nome_original if item.importacao_id else item.fonte,
            'versao': item.importacao.revisao if item.importacao_id else None, 'celula': item.fonte,
            'smed_bruto': item.quantidade_fonte or None,
            'opcao': (f'{decisao.multiplicador} X, {decisao.get_arredondamento_display().lower()} — {decisao.decidido_por} '
                      f'em {decisao.decidido_em:%d/%m/%Y}: {decisao.motivo}') if decisao else
                     (f'automática ({item.multiplicador} X)' if item.multiplicador else 'manual'),
            'apos_opcao': item.quantidade_original,
            'alteracoes': '; '.join(f'{a.get_tipo_display()} ({a.alteracao.nome_original}; {a.decidido_por})' for a in mudancas),
            'final': final, 'entrega': e.get_status_display(),
            'recibo': recibo.numero if recibo else None, 'no_recibo': Decimal(no_recibo) if no_recibo else None,
        })
    return linhas


def faltas(rede, data):
    """Preços que faltam (por produto × modalidade) e unidades da planilha sem equivalência no preço, para a data."""
    sem_preco, sem_unidade = {}, {}
    for item in (ItemEntrega.objects.filter(entrega__rede=rede, entrega__data=data, entrega__status=Entrega.PROGRAMADA,
                                            quantidade__gt=0).select_related('entrega__modalidade', 'entrega__escola', 'produto')):
        modalidade = item.entrega.modalidade
        preco = servicos.preco_vigente(rede, item.produto, data, modalidade)
        if preco is None:
            sem_preco.setdefault((item.produto, modalidade), []).append(item.entrega.escola.nome)
        elif item.unidade_fonte and item.unidade_fonte != preco.unidade.upper() and \
                item.unidade_fonte not in [u.upper() for u in preco.unidades_aceitas or []]:
            sem_unidade.setdefault((preco, item.unidade_fonte), []).append(item.entrega.escola.nome)
    return ([{'produto': p, 'modalidade': m, 'escolas': sorted(set(e))} for (p, m), e in sem_preco.items()],
            [{'preco': p, 'unidade': u, 'escolas': sorted(set(e))} for (p, u), e in sem_unidade.items()])


COLUNAS = [('data', 'Data'), ('escola', 'Escola'), ('modalidade', 'Modalidade'), ('rota', 'Rota'), ('produto', 'Produto'),
           ('unidade_smed', 'Unidade SMED'), ('arquivo', 'Planilha'), ('versao', 'Versão'), ('celula', 'Origem'),
           ('smed_bruto', 'SMED bruto'), ('opcao', 'Opção'), ('apos_opcao', 'Após a opção'), ('alteracoes', 'Alterações'),
           ('final', 'Programado final'), ('entrega', 'Entrega'), ('recibo', 'Recibo'), ('no_recibo', 'No recibo')]


def trilha_csv(linhas):
    saida = io.StringIO()
    escritor = csv.writer(saida, delimiter=';')
    escritor.writerow([t for _, t in COLUNAS])
    for l in linhas:
        escritor.writerow([str(l[c]).replace('.', ',') if isinstance(l[c], Decimal) else ('' if l[c] is None else l[c])
                           for c, _ in COLUNAS])
    return saida.getvalue().encode('utf-8-sig')
