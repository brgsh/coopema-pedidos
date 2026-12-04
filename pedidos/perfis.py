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
# Cargos do estatuto: Conselho de Administração (art. 33) e Conselho Fiscal (art. 42).
PRESIDENTE = 'presidente'
VICE_PRESIDENTE = 'vice_presidente'
TESOUREIRO = 'tesoureiro'
SECRETARIO = 'secretario'
CONSELHO_FISCAL = 'conselho_fiscal'
# Contabilidade externa (art. 36, § 1º, e; art. 48): só consulta o que precisa para a escrituração.
CONTADOR = 'contador'
COOPERADO = 'cooperado'
CLIENTE = 'cliente'
# Entregador terceirizado (frete): só a rota dele e o extrato.
ENTREGADOR = 'entregador'

PERFIS_EQUIPE = [
    (ADMINISTRADOR, 'Administrador'),
    (DIRECAO, 'Direção'),
    (ADMINISTRATIVO, 'Administrativo'),
    (OPERADOR, 'Operador de máquinas'),
    (TECNICO, 'Responsável técnico'),
    (PRESIDENTE, 'Presidente'),
    (VICE_PRESIDENTE, 'Vice-Presidente'),
    (TESOUREIRO, 'Tesoureiro'),
    (SECRETARIO, 'Secretário'),
    (CONSELHO_FISCAL, 'Conselho Fiscal'),
    (CONTADOR, 'Contador(a)'),
]
NOMES = dict(PERFIS_EQUIPE, **{COOPERADO: 'Cooperado', CLIENTE: 'Cliente', ENTREGADOR: 'Entregador'})

# Quem ocupa estes cargos é associado, com mandato (veja cargos.py).
CARGOS_ADMINISTRACAO = (PRESIDENTE, VICE_PRESIDENTE, TESOUREIRO, SECRETARIO)
CARGOS = CARGOS_ADMINISTRACAO + (CONSELHO_FISCAL,)

# Quem gere a cooperativa: o administrador do sistema, a direção e o presidente e o vice (que supervisionam tudo e
# movimentam as contas, arts. 38 e 40 do estatuto).
GESTAO = {ADMINISTRADOR, DIRECAO, PRESIDENTE, VICE_PRESIDENTE}
# O Conselho Fiscal tem acesso a quaisquer livros, contas e documentos (art. 44, § 1º), mas só para consultar.
CONSULTA = {CONSELHO_FISCAL}
# O contador consulta o dinheiro e o que o comprova: financeiro (com a exportação), capital e Livro de Matrícula,
# vendas e repasses aos cooperados e as atas (aprovação de contas, sobras, autorizações). Não grava nada.
CONTABIL = {CONTADOR}

# Ação → perfis que podem. Ações novas entram aqui, nunca espalhadas pelas views.
PERMISSOES = {
    'layout.editar': {ADMINISTRADOR},
    'layout.publicar': {ADMINISTRADOR},
    'equipe': {ADMINISTRADOR},
    # Pedidos dos colégios, clientes, produtos, contratos: gestão e administrativo (consulta e edição juntas).
    'pedidos': GESTAO | {ADMINISTRATIVO},
    'auditoria': GESTAO | CONSULTA,
    'cooperados.ver': GESTAO | CONSULTA | CONTABIL | {ADMINISTRATIVO, SECRETARIO, TESOUREIRO},
    # Cadastro dos cooperados e Livro de Matrícula: administrativo e secretário.
    'cooperados.editar': {ADMINISTRADOR, ADMINISTRATIVO, SECRETARIO},
    # Capital social e Livro de Matrícula (art. 16 e 47): tesoureiro recebe as parcelas, secretário escritura o livro.
    'capital.editar': GESTAO | {TESOUREIRO, SECRETARIO},
    # Pedidos aos cooperados, conferência de entregas e de NFs, lançamentos do extrato. O tesoureiro efetua os
    # pagamentos aos associados (art. 41), então lança repasses.
    'fornecimentos.ver': GESTAO | CONSULTA | CONTABIL | {ADMINISTRATIVO, TESOUREIRO},
    'fornecimentos.editar': {ADMINISTRADOR, ADMINISTRATIVO, TESOUREIRO},
    # Solicitações dos cooperados à direção e avisos/convocações.
    'atendimento.ver': GESTAO | CONSULTA | {ADMINISTRATIVO, SECRETARIO},
    'atendimento.editar': GESTAO | {ADMINISTRATIVO, SECRETARIO},
    # Trator: agenda e serviços (ver), lançar horímetro e execução (operar), aprovar, agendar, conferir valores
    # e cuidar dos equipamentos (gerir). Preço dos serviços e taxa de deslocamento ficam em 'configuracao'.
    'trator.ver': GESTAO | CONSULTA | {ADMINISTRATIVO, OPERADOR},
    'trator.operar': {ADMINISTRADOR, ADMINISTRATIVO, OPERADOR},
    'trator.gerir': GESTAO | {ADMINISTRATIVO},
    # Visão geral da gestão: o que está parado esperando a equipe. Os números do dinheiro só quem cuida do caixa.
    'gerencial.ver': GESTAO | CONSULTA | {ADMINISTRATIVO, SECRETARIO, TESOUREIRO},
    'gerencial.financeiro': GESTAO | CONSULTA | {TESOUREIRO},
    # Reuniões, assembleias e atas: o secretário lavra as atas e guarda os livros (art. 39).
    'assembleias.ver': GESTAO | CONSULTA | CONTABIL | {ADMINISTRATIVO, SECRETARIO, TESOUREIRO},
    'assembleias.editar': GESTAO | {ADMINISTRATIVO, SECRETARIO},
    'assembleias.configurar': GESTAO | {SECRETARIO},
    # Financeiro (caixa, contas a pagar e receber, orçamento): gestão e tesoureiro; Conselho Fiscal só consulta.
    'financeiro.ver': GESTAO | CONSULTA | CONTABIL | {TESOUREIRO},
    'financeiro.editar': GESTAO | {TESOUREIRO},
    # Lançar mesmo havendo candidato a duplicata (com justificativa registrada): só a gestão. O tesoureiro lança, mas não autoriza.
    'financeiro.autorizar': GESTAO,
    'financeiro.modelos': GESTAO,
    # Notas fiscais (NF-e): ver, preparar e assinar (emitir) e as regras fiscais, que a contadora confere.
    'fiscal.ver': GESTAO | CONSULTA | CONTABIL | {ADMINISTRATIVO, TESOUREIRO},
    'fiscal.emitir': GESTAO | {ADMINISTRATIVO, TESOUREIRO},
    'fiscal.configurar': {ADMINISTRADOR, CONTADOR},
    # Caderno de campo: o responsável técnico só enxerga o caderno, onde é administrador (culturas, reuniões de
    # planejamento, ciclos e registros de todos os cooperados).
    'caderno.ver': GESTAO | CONSULTA | {ADMINISTRATIVO, TECNICO},
    'caderno.editar': {ADMINISTRADOR, ADMINISTRATIVO, TECNICO},
    'caderno.configurar': {ADMINISTRADOR, TECNICO},
    # Recibos de entrega às escolas: o administrativo prepara e emite; a gestão anula e publica modelos.
    'recibos.ver': GESTAO | CONSULTA | {ADMINISTRATIVO, TESOUREIRO},
    'recibos.fiscal.fornecer': GESTAO | {ADMINISTRATIVO, TESOUREIRO},
    'recibos.fiscal.conferir': GESTAO | {TESOUREIRO},
    'recibos.fiscal.aprovar': GESTAO,
    'recibos.importar': {ADMINISTRADOR, ADMINISTRATIVO},
    # Aprovar a programação vinda das planilhas da SMED e as alterações da semana (muda o que será entregue).
    'recibos.aprovar': GESTAO | {ADMINISTRATIVO},
    # Decisões de negócio dos recibos: grupo → modalidade, programa da NF-e, preço contratado, equivalência de unidade.
    'recibos.configurar': GESTAO,
    'recibos.preparar': {ADMINISTRADOR, ADMINISTRATIVO},
    'recibos.emitir': {ADMINISTRADOR, ADMINISTRATIVO},
    'recibos.anular': GESTAO,
    'recibos.modelos': {ADMINISTRADOR},
    # Tabelas de preços, grupos de cooperados, programas e limites PNAE/PAA.
    'configuracao': {ADMINISTRADOR},
    # Entregas às escolas estaduais: rotas, entregadores, acompanhamento (equipe); a rota do dia (entregador).
    'entregas.ver': GESTAO | CONSULTA | {ADMINISTRATIVO, TESOUREIRO},
    'entregas.gerir': GESTAO | {ADMINISTRATIVO},
    'entregas.pagar': GESTAO | {TESOUREIRO},
    'entregas.rota': {ENTREGADOR},
    # GHC: portal do fornecedor (AFMs, notas a pagar/pagas, retenções). Ver: quem acompanha vendas e dinheiro;
    # gerir (ler o portal, transformar AFM em empenho, dar baixa, configurar): gestão, administrativo e tesoureiro.
    'ghc.ver': GESTAO | CONSULTA | CONTABIL | {ADMINISTRATIVO, TESOUREIRO},
    'ghc.gerir': GESTAO | {ADMINISTRATIVO, TESOUREIRO},
    # Protocolos das NF-e da SMED na prefeitura (preparar, anexar recibos e certidões, importar processos).
    'protocolos.ver': GESTAO | CONSULTA | CONTABIL | {ADMINISTRATIVO, TESOUREIRO},
    'protocolos.gerir': GESTAO | {ADMINISTRATIVO, TESOUREIRO},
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
    entregador = getattr(user, 'entregador', None)
    if entregador is not None and entregador.ativo:
        return ENTREGADOR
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
