"""Leituras para a interface financeira, a partir dos mesmos recortes das telas nativas."""

from django.http import Http404
from django.utils import timezone

from . import analise, extrato, servicos
from .models import Movimento

LIMITE_MOVIMENTOS = 500


def _mes(request, padrao=None):
    valor = request.GET.get('mes')
    if not valor:
        return padrao
    if not valor.isascii() or not valor.isdecimal() or len(valor) > 2 or not 1 <= int(valor) <= 12:
        raise Http404
    return int(valor)


def _movimentos(qs, data):
    return qs.select_related('conta', 'categoria', 'conta_destino').order_by(data, 'pk')[:LIMITE_MOVIMENTOS]


def construir_apresentacao(request, nome, c):
    hoje = timezone.localdate()
    if nome == 'financeiro':
        agenda = {'vencidos': [], 'proximos': []}
        for tipo in (Movimento.DESPESA, Movimento.RECEITA):
            abertos = servicos.em_aberto(tipo, hoje, 7)
            agenda['vencidos'].extend(abertos.filter(vence__lt=hoje)[:8])
            agenda['proximos'].extend(abertos.filter(vence__gte=hoje)[:8])
        return {k: sorted(v, key=lambda m: (m.vence_em(), m.pk)) for k, v in agenda.items()}
    if nome == 'extrato_banco':
        return {'versoes_linhas': extrato.versoes_linhas([l for l, _ in c['linhas']])}
    if nome == 'lancamentos':
        return {'abertos': servicos.totais_em_aberto(hoje)}
    if nome == 'resultado':
        qs = servicos.movimentos_do_resultado(c['inicio_periodo'], c['fim_periodo'], c['so_pagos'])
        return {
            'movimentos': _movimentos(qs, 'data'),
            'meses': servicos.resultado_por_mes(c['ano'], so_pagos=True) if c['so_pagos'] else c['meses_ano'],
        }
    if nome == 'fluxo':
        mes = _mes(request, hoje.month)
        qs = servicos.movimentos_do_fluxo(c['ano']).filter(data_pagamento__month=mes)
        return {'mes': mes, 'movimentos': _movimentos(qs, 'data_pagamento')}
    if nome == 'orcamento':
        mes = _mes(request)
        if not mes:
            return {'mes': None, 'linhas': c['analise']}
        linhas = []
        for linha in c['analise']:
            valores = linha['meses'][mes - 1]
            if valores['orcado'] or valores['realizado']:
                linhas.append({
                    'categoria': linha['categoria'], **valores,
                    'diferenca': valores['realizado'] - valores['orcado'],
                })
        return {'mes': mes, 'linhas': linhas}
    if nome == 'exportar_financeiro':
        return {
            'colunas': analise.CABECALHO,
            'previa': list(analise.linhas_para_o_contador(c['inicio'], c['fim'], limite=20)),
        }
    return {}
