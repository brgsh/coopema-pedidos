"""
Perfis de acesso e o que cada um pode fazer.

Quem é da equipe da COOPEMA (is_staff) tem um perfil gravado em MembroEquipe.
Colégios (Cliente) e cooperados (Cooperado) são identificados pelo próprio cadastro
e só enxergam os seus dados: essa checagem fica em cada view, filtrando pelo dono.
"""

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

ADMINISTRADOR = 'administrador'
DIRECAO = 'direcao'
ADMINISTRATIVO = 'administrativo'
OPERADOR = 'operador'
TECNICO = 'tecnico'
COOPERADO = 'cooperado'
CLIENTE = 'cliente'

PERFIS_EQUIPE = [
    (ADMINISTRADOR, 'Administrador'),
    (DIRECAO, 'Direção'),
    (ADMINISTRATIVO, 'Administrativo'),
    (OPERADOR, 'Operador de máquinas'),
    (TECNICO, 'Responsável técnico'),
]
NOMES = dict(PERFIS_EQUIPE, **{COOPERADO: 'Cooperado', CLIENTE: 'Cliente'})

# Ação → perfis que podem. Ações novas entram aqui, nunca espalhadas pelas views.
PERMISSOES = {
    'equipe': {ADMINISTRADOR},
    # Pedidos dos colégios, clientes, produtos, contratos: toda a equipe, menos o operador de máquinas.
    'pedidos': {ADMINISTRADOR, DIRECAO, ADMINISTRATIVO},
    'auditoria': {ADMINISTRADOR, DIRECAO},
    'cooperados.ver': {ADMINISTRADOR, DIRECAO, ADMINISTRATIVO},
    'cooperados.editar': {ADMINISTRADOR, ADMINISTRATIVO},
    # Pedidos aos cooperados, conferência de entregas e de NFs, lançamentos do extrato.
    'fornecimentos.ver': {ADMINISTRADOR, DIRECAO, ADMINISTRATIVO},
    'fornecimentos.editar': {ADMINISTRADOR, ADMINISTRATIVO},
    # Solicitações dos cooperados à direção e avisos/convocações.
    'atendimento.ver': {ADMINISTRADOR, DIRECAO, ADMINISTRATIVO},
    'atendimento.editar': {ADMINISTRADOR, DIRECAO, ADMINISTRATIVO},
    # Trator: agenda e serviços (ver), lançar horímetro e execução (operar), aprovar, agendar, conferir valores
    # e cuidar dos equipamentos (gerir). Preço dos serviços e taxa de deslocamento ficam em 'configuracao'.
    'trator.ver': {ADMINISTRADOR, DIRECAO, ADMINISTRATIVO, OPERADOR},
    'trator.operar': {ADMINISTRADOR, ADMINISTRATIVO, OPERADOR},
    'trator.gerir': {ADMINISTRADOR, DIRECAO, ADMINISTRATIVO},
    # Visão geral da gestão: o que está parado esperando a equipe. Os números do dinheiro só a direção vê.
    'gerencial.ver': {ADMINISTRADOR, DIRECAO, ADMINISTRATIVO},
    'gerencial.financeiro': {ADMINISTRADOR, DIRECAO},
    # Reuniões, assembleias e atas: a equipe prepara e escreve; modelos e dados da cooperativa são da direção.
    'assembleias.ver': {ADMINISTRADOR, DIRECAO, ADMINISTRATIVO},
    'assembleias.editar': {ADMINISTRADOR, DIRECAO, ADMINISTRATIVO},
    'assembleias.configurar': {ADMINISTRADOR, DIRECAO},
    # Financeiro (caixa, contas a pagar e receber, orçamento): só administrador e direção.
    'financeiro.ver': {ADMINISTRADOR, DIRECAO},
    'financeiro.editar': {ADMINISTRADOR, DIRECAO},
    # Caderno de campo: o responsável técnico só enxerga o caderno, onde é administrador (culturas, reuniões de
    # planejamento, ciclos e registros de todos os cooperados).
    'caderno.ver': {ADMINISTRADOR, DIRECAO, ADMINISTRATIVO, TECNICO},
    'caderno.editar': {ADMINISTRADOR, ADMINISTRATIVO, TECNICO},
    'caderno.configurar': {ADMINISTRADOR, TECNICO},
    # Tabelas de preços, grupos de cooperados, programas e limites PNAE/PAA.
    'configuracao': {ADMINISTRADOR},
}


def perfil(user):
    if not user.is_authenticated or not user.is_active:
        return None
    if user.is_staff:
        membro = getattr(user, 'equipe', None)
        if membro is not None:
            return membro.perfil
        # Sem perfil gravado: superusuário é administrador; o resto fica com o perfil mais restrito.
        return ADMINISTRADOR if user.is_superuser else ADMINISTRATIVO
    if hasattr(user, 'cooperado'):
        return COOPERADO
    if hasattr(user, 'cliente'):
        return CLIENTE
    return None


def pode(user, acao):
    return perfil(user) in PERMISSOES[acao]


def requer(acao):
    """Decorator de view: exige login e a permissão `acao` (senão, 403)."""
    PERMISSOES[acao]  # erro já na importação se a ação não existir

    def decorador(view):
        @wraps(view)
        def _view(request, *args, **kwargs):
            if not pode(request.user, acao):
                raise PermissionDenied
            return view(request, *args, **kwargs)
        return login_required(_view)
    return decorador


def contexto(request):
    """Context processor: `perfil_usuario`, `nome_perfil` e `permissoes` nos templates."""
    atual = perfil(request.user) if hasattr(request, 'user') else None
    return {
        'perfil_usuario': atual,
        'nome_perfil': NOMES.get(atual, ''),
        'permissoes': {acao for acao, perfis in PERMISSOES.items() if atual in perfis},
    }
