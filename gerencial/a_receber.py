"""
Contas a receber dos compradores, juntando o que já existe: pedidos dos colégios (Estado), entregas com recibo da
SMED, notas fiscais de venda e o financeiro.

Três situações, nesta ordem do ciclo do dinheiro:
1. ENTREGUE E NÃO FATURADO: pedido do colégio já entregue sem NF-e ativa; semana/modalidade da SMED com recibo
   emitido e sem NF informada em "Empenhos e NFs da semana".
2. FATURADO E NÃO RECEBIDO: NF-e de venda autorizada (produção) cujo lançamento no financeiro está em aberto (ou que
   nem foi lançada no financeiro, o que também aparece).
3. O total por comprador, com faixas de atraso.

Só lê. Valores da SMED pelo preço vigente da rede na data (o mesmo do recibo); entrega sem preço aparece com aviso.
"""
from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Prefetch
from django.urls import reverse
from django.utils import timezone

ZERO = Decimal('0')
CENTAVO = Decimal('0.01')
FAIXAS = [('a_vencer', 'a vencer', None), ('ate30', '1 a 30 dias', 30), ('ate60', '31 a 60 dias', 60),
          ('ate90', '61 a 90 dias', 90), ('mais90', 'mais de 90 dias', None)]
JANELA_DIAS = 400  # quanto para trás olhar entregas sem nota


def _faixa(dias):
    if dias <= 0:
        return 'a_vencer'
    if dias <= 30:
        return 'ate30'
    if dias <= 60:
        return 'ate60'
    if dias <= 90:
        return 'ate90'
    return 'mais90'


def _q(valor):
    return (valor or ZERO).quantize(CENTAVO, ROUND_HALF_UP)


# ─── 1. Entregue e não faturado ──────────────────────────────────────────────

def _estado_sem_nota(hoje, desde):
    from fiscal.servicos import ATIVAS
    from pedidos.models import ItemPedido, Pedido
    pedidos = (Pedido.objects.filter(status=Pedido.ATIVO, data_entrega__lt=hoje, data_entrega__gte=desde)
               .exclude(notas_emitidas__status__in=ATIVAS).exclude(notas_agrupadas__status__in=ATIVAS)
               .select_related('cliente')
               .prefetch_related(Prefetch('itens', queryset=ItemPedido.objects.select_related('produto'))))
    linhas = []
    from fiscal.servicos import itens_entregues
    for p in pedidos:
        valor = _q(sum((q * preco for _, q, preco, _ in itens_entregues(p)), ZERO))
        if valor <= 0:
            continue
        avisos = [] if p.af_numero else ['sem AF anexada']
        linhas.append({'origem': 'Estado', 'comprador': p.cliente.nome, 'referencia': f'Pedido #{p.pk:04d}',
                       'detalhe': f'AF {p.af_numero}' if p.af_numero else '', 'data': p.data_entrega,
                       'dias': (hoje - p.data_entrega).days, 'valor': valor, 'avisos': avisos,
                       'url': reverse('fiscal_nota_pedidos') + f'?cliente={p.cliente_id}'})
    return linhas


def _smed_sem_nota(hoje, desde):
    from recibos.models import DocumentosSemana, Entrega, ItemEntrega, Recibo
    from recibos.servicos import preco_vigente
    entregas = (Entrega.objects.filter(status=Entrega.PROGRAMADA, data__lt=hoje, data__gte=desde,
                                       recibos__status=Recibo.EMITIDO)
                .select_related('rede', 'modalidade', 'rede__comprador').distinct().prefetch_related('recibos')
                .prefetch_related(Prefetch('itens', queryset=ItemEntrega.objects.filter(quantidade__gt=0)
                                           .select_related('produto'))))
    com_nota = {(d.rede_id, d.data, d.modalidade_id) for d in DocumentosSemana.objects.filter(data__gte=desde)
                if (d.notas or '').strip()}
    from fiscal.servicos import recibos_em_notas
    em_notas = {}
    grupos = defaultdict(lambda: {'valor': ZERO, 'escolas': set(), 'sem_preco': set()})
    precos = {}
    for e in entregas:
        chave = (e.rede_id, e.data, e.modalidade_id)
        if chave in com_nota:
            continue
        if e.rede_id not in em_notas:
            em_notas[e.rede_id] = recibos_em_notas(e.rede)
        if any(r.numero in em_notas[e.rede_id] for r in e.recibos.all() if r.status == Recibo.EMITIDO):
            continue
        g = grupos[chave]
        g['entrega'] = e
        g['escolas'].add(e.escola_id)
        for i in e.itens.all():
            k = (e.rede_id, i.produto_id, e.data, e.modalidade_id)
            if k not in precos:
                precos[k] = preco_vigente(e.rede, i.produto, e.data, e.modalidade)
            preco = precos[k]
            if preco is None:
                g['sem_preco'].add(i.produto.nome)
                continue
            g['valor'] += _q(i.quantidade * preco.preco)
    linhas = []
    for (rede_id, data, _), g in sorted(grupos.items(), key=lambda kv: kv[0][1]):
        e = g['entrega']
        comprador = e.rede.comprador.nome if e.rede.comprador_id else str(e.rede)
        avisos = [f'sem preço: {", ".join(sorted(g["sem_preco"]))}'] if g['sem_preco'] else []
        linhas.append({'origem': 'SMED', 'comprador': comprador, 'referencia': f'{e.modalidade} {data:%d/%m/%Y}',
                       'detalhe': f'{len(g["escolas"])} escola(s) com recibo', 'data': data,
                       'dias': (hoje - data).days, 'valor': _q(g['valor']), 'avisos': avisos,
                       'url': reverse('fiscal_nota_smed') + f'?rede={e.rede.pk}&modalidade={e.modalidade_id}'
                              f'&de={data:%Y-%m-%d}&ate={data:%Y-%m-%d}'})
    return linhas


# ─── 2. Faturado e não recebido ──────────────────────────────────────────────

def _notas_em_aberto(hoje):
    from fiscal import nfe
    from fiscal.models import PRODUCAO, SAIDA, Nota
    notas = (Nota.objects.filter(tipo=SAIDA, status=Nota.AUTORIZADA, ambiente=PRODUCAO, regra__finalidade=1)
             .select_related('participante', 'movimento', 'pedido', 'regra'))
    from ghc.models import NotaPortal
    from protocolos.models import Processo
    from protocolos.servicos import compradores_smed as _smed
    compradores_smed = set(_smed())
    processos_pref = {}
    for proc in Processo.objects.filter(nota__isnull=False).order_by('abertura'):
        processos_pref[proc.nota_id] = proc  # o mais recente fica
    vencimentos_ghc = dict(NotaPortal.objects.filter(situacao=NotaPortal.A_PAGAR, nota__isnull=False,
                                                     vencimento__isnull=False).values_list('nota_id', 'vencimento'))
    linhas = []
    for n in notas:
        m = n.movimento
        if m is not None and (m.cancelado or m.data_pagamento):
            continue
        if m is None and n.importada:
            continue  # do sistema anterior: o financeiro de antes é que dizia se foi pago
        vencimento = (m.vencimento or m.data) if m else (nfe.vencimento_da_fatura(n) or nfe.dia_da_emissao(n))
        avisos = [] if m else ['NF-e sem lançamento no financeiro (regra fiscal sem categoria?)']
        proc = processos_pref.get(n.pk)
        if proc:
            quando = proc.ultima_movimentacao
            avisos.append(f'prefeitura: processo {proc.numero} — {proc.situacao or "sem situação"}'
                          + (f', último trâmite em {timezone.localtime(quando):%d/%m/%Y}' if quando else '')
                          + (' — PENDENTE DA COOPEMA' if proc.pendente_requerente else ''))
        elif n.participante.comprador_id in compradores_smed:
            avisos.append('SMED: ainda sem protocolo na prefeitura')
        no_portal = vencimentos_ghc.get(n.pk)
        if no_portal and no_portal != vencimento:
            avisos.append(f'GHC informa vencimento em {no_portal:%d/%m/%Y} (portal do fornecedor)')
            vencimento = no_portal
        dias = (hoje - vencimento).days
        linhas.append({'comprador': n.participante.nome, 'nota': n, 'numero': n.numero, 'emissao': nfe.dia_da_emissao(n),
                       'vencimento': vencimento, 'dias': dias, 'faixa': _faixa(dias), 'valor': _q(n.valor_total),
                       'avisos': avisos, 'url': reverse('fiscal_nota', args=[n.pk]),
                       'baixa': reverse('lancamento_editar', args=[m.pk]) if m else ''})
    return sorted(linhas, key=lambda l: -l['dias'])


# ─── Junta tudo ──────────────────────────────────────────────────────────────

def situacao(hoje=None):
    hoje = hoje or timezone.localdate()
    desde = hoje - timedelta(days=JANELA_DIAS)
    nao_faturado = sorted(_estado_sem_nota(hoje, desde) + _smed_sem_nota(hoje, desde), key=lambda l: -l['dias'])
    em_aberto = _notas_em_aberto(hoje)
    por_comprador = defaultdict(lambda: {'nao_faturado': ZERO, 'faturado': ZERO, **{f[0]: ZERO for f in FAIXAS}})
    for l in nao_faturado:
        por_comprador[l['comprador']]['nao_faturado'] += l['valor']
    for l in em_aberto:
        c = por_comprador[l['comprador']]
        c['faturado'] += l['valor']
        c[l['faixa']] += l['valor']
    compradores = sorted(({'comprador': k, **v, 'total': v['nao_faturado'] + v['faturado']}
                          for k, v in por_comprador.items()), key=lambda c: -c['total'])
    totais = {'nao_faturado': sum((l['valor'] for l in nao_faturado), ZERO),
              'faturado': sum((l['valor'] for l in em_aberto), ZERO),
              'vencido': sum((l['valor'] for l in em_aberto if l['dias'] > 0), ZERO),
              'nao_faturado_15': sum((l['valor'] for l in nao_faturado if l['dias'] > 15), ZERO),
              'n_nao_faturado_15': sum(1 for l in nao_faturado if l['dias'] > 15),
              **{f[0]: sum((l['valor'] for l in em_aberto if l['faixa'] == f[0]), ZERO) for f in FAIXAS}}
    return {'hoje': hoje, 'nao_faturado': nao_faturado, 'em_aberto': em_aberto, 'compradores': compradores,
            'totais': totais, 'faixas': FAIXAS}
