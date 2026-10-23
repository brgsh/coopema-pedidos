"""Context processor: número no menu "Atendimento" (equipe) e "Solicitações"/"Avisos" (cooperado)."""

from pedidos.perfis import COOPERADO, perfil, pode

from . import servicos


def novidades(request):
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return {}
    if user.is_staff:
        return {'novidades_atendimento': servicos.pendencias_da_equipe()} if pode(user, 'atendimento.ver') else {}
    if perfil(user) == COOPERADO:
        cooperado = user.cooperado
        return {
            'novas_respostas': cooperado.solicitacoes.filter(novidade_cooperado=True).count(),
            'avisos_a_confirmar': servicos.avisos_pendentes(cooperado).count(),
        }
    return {}
