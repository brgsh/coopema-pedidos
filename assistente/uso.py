"""
Uso do assistente local: quanto cada tarefa é pedida, quanto demora, quanto falha e o que as pessoas fazem com a
sugestão (usada como veio, corrigida ou descartada). É a régua para saber se a IA ajuda e onde melhorar.
"""
import json
import urllib.request
from collections import Counter
from datetime import timedelta

from django.db.models import Count
from django.utils import timezone

from . import servico
from .models import Sugestao

NOMES = {
    'caderno.registro': 'Caderno de campo — "descreva o que você fez"',
    'atendimento.abrir': 'Atendimento — abrir solicitação',
    'atendimento.responder': 'Atendimento — rascunho de resposta',
    'atendimento.aviso': 'Atendimento — aviso aos cooperados',
    'assembleias.anotacoes': 'Assembleias — anotações → ata',
    'gerencial.resumo_diario': 'Resumo do dia (automático)',
    'gerencial.resumo_semanal': 'Resumo da semana (automático)',
    'recibos.alteracao': 'SMED — alterações da semana',
    'estado.contrato': 'Estado — leitura de contrato',
    'estado.af': 'Estado — leitura de AF',
}
AUTOMATICAS = {'gerencial.resumo_diario', 'gerencial.resumo_semanal'}


def nome(tarefa):
    return NOMES.get(tarefa, tarefa)


def modelo():
    """O que o servidor do modelo diz de si (arquivo do modelo e versão do llama.cpp); vazio se fora do ar."""
    try:
        with urllib.request.urlopen(servico.url_base() + '/props', timeout=3) as r:
            p = json.load(r)
        return {'arquivo': str(p.get('model_path', '')).rsplit('/', 1)[-1], 'versao': p.get('build_info', '')}
    except Exception:
        return {}


def _pct(parte, todo):
    return round(100 * parte / todo) if todo else None


def tarefas(desde):
    linhas = []
    q = Sugestao.objects.filter(criado_em__gte=desde)
    for tarefa in q.values_list('tarefa', flat=True).distinct().order_by('tarefa'):
        t = q.filter(tarefa=tarefa)
        status = dict(t.values_list('status').annotate(n=Count('pk')))
        desfecho = dict(t.exclude(desfecho='').values_list('desfecho').annotate(n=Count('pk')))
        tempos = sorted(x for x in t.filter(status=Sugestao.PRONTA).values_list('segundos', flat=True) if x)
        prontas = status.get(Sugestao.PRONTA, 0)
        usadas = desfecho.get(Sugestao.ACEITA, 0) + desfecho.get(Sugestao.CORRIGIDA, 0)
        campos = Counter(c for lista in t.exclude(alterados=[]).values_list('alterados', flat=True) for c in lista)
        linhas.append({
            'tarefa': tarefa, 'nome': nome(tarefa), 'automatica': tarefa in AUTOMATICAS, 'total': t.count(),
            'prontas': prontas, 'erros': status.get(Sugestao.ERRO, 0), 'pct_erro': _pct(status.get(Sugestao.ERRO, 0), t.count()),
            'mediana': tempos[len(tempos) // 2] if tempos else None, 'maximo': tempos[-1] if tempos else None,
            'aceitas': desfecho.get(Sugestao.ACEITA, 0), 'corrigidas': desfecho.get(Sugestao.CORRIGIDA, 0),
            'descartadas': desfecho.get(Sugestao.DESCARTADA, 0),
            'sem_desfecho': 0 if tarefa in AUTOMATICAS else max(prontas - sum(desfecho.values()), 0),
            'pct_como_veio': _pct(desfecho.get(Sugestao.ACEITA, 0), usadas),
            'mais_corrigidos': campos.most_common(3),
        })
    return linhas


def propostas_smed(desde):
    """Propostas lidas pelo assistente nas alterações da SMED: aplicadas, descartadas, ainda abertas."""
    from recibos.models import AlteracaoItem
    q = AlteracaoItem.objects.filter(origem=AlteracaoItem.ASSISTENTE, alteracao__criada_em__gte=desde)
    st = dict(q.values_list('status').annotate(n=Count('pk')))
    return {'total': q.count(), 'aplicadas': st.get(AlteracaoItem.APLICADA, 0),
            'descartadas': st.get(AlteracaoItem.DESCARTADA, 0), 'abertas': st.get(AlteracaoItem.PROPOSTA, 0)}


def painel(dias=30):
    desde = timezone.now() - timedelta(days=dias)
    recentes = list(Sugestao.objects.select_related('usuario').order_by('-criado_em')[:30])
    for s in recentes:
        s.nome_tarefa = nome(s.tarefa)
    return {
        'dias': dias, 'no_ar': servico.disponivel(), 'modelo': modelo(), 'tarefas': tarefas(desde),
        'smed': propostas_smed(desde),
        'erros': Sugestao.objects.filter(status=Sugestao.ERRO, criado_em__gte=desde).order_by('-criado_em')[:10],
        'recentes': recentes,
    }
