"""Context processor: números de novidades no menu (Atendimento, Trator, Solicitações, Avisos)."""

from pedidos.perfis import COOPERADO, perfil, pode

from trator import servicos as trator
from trator.models import Servico

from . import servicos


def novidades(request):
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return {}
    if user.is_staff:
        contexto = {}
        if pode(user, 'atendimento.ver'):
            contexto['novidades_atendimento'] = servicos.pendencias_da_equipe()
        if pode(user, 'trator.ver'):
            contexto['trator_novidades'] = trator.pendencias_da_equipe(user)
        return contexto
    if perfil(user) == COOPERADO:
        cooperado = user.cooperado
        return {
            'novas_respostas': cooperado.solicitacoes.filter(novidade_cooperado=True).count(),
            'avisos_a_confirmar': servicos.avisos_pendentes(cooperado).count(),
            'trator_novidades': cooperado.servicos_trator.filter(status=Servico.EXECUTADO).count(),
        }
    return {}
