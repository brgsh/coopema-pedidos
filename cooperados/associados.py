"""
Entrada e saída de associados conforme o Estatuto Social.

Admissão (art. 3º a 5º): CAF dentro da área de ação, ligado a um setor, proposta referendada pelo setor e assinada por
2 membros da Coordenação, aprovada em Assembleia Geral. Desligamento (art. 10 a 15): demissão a pedido, eliminação por
decisão da assembleia depois de notificação reiterada (recurso em 30 dias) e exclusão. Quem sai continua associado, para
os efeitos do exercício em que saiu, até a assembleia que aprovar as contas desse exercício (art. 15).
"""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .capital import _serializar

from .models import AREA_DE_ACAO, Admissao, Cooperado, Desligamento, UnidadeProdutiva, VinculoUnidade

IDADE_MINIMA = 16        # art. 3º, § 1º
IDADE_SEM_ASSISTENCIA = 18
MINIMO_DE_ASSOCIADOS = 20  # art. 3º, § 2º
NOTIFICACOES_PARA_ELIMINAR = 2  # "reiterada notificação" (art. 11)


def _idade(nascimento, hoje):
    return hoje.year - nascimento.year - ((hoje.month, hoje.day) < (nascimento.month, nascimento.day))


def _gravar(objeto, motivo):
    objeto._change_reason = motivo[:100]
    objeto.save()
    return objeto


def _assembleia(encontro):
    if encontro is None or not encontro.assembleia():
        raise ValidationError('Escolha uma assembleia geral (ordinária ou extraordinária).')
    if encontro.status not in ('realizada', 'assinada'):
        raise ValidationError('A assembleia ainda não foi realizada.')


# ─── Admissão ────────────────────────────────────────────────────────────────

def proposta(admissao, usuario):
    """Grava a proposta depois de conferir os requisitos do art. 3º. A idade e a CAF são conferidas aqui."""
    hoje = timezone.localdate()
    admissao.cpf = ''.join(c for c in admissao.cpf if c.isdigit())
    if admissao.municipio not in AREA_DE_ACAO:
        raise ValidationError(f'{admissao.municipio} está fora da área de ação (art. 1º, II): admite-se quem produz em '
                              + ', '.join(AREA_DE_ACAO) + '.')
    if not admissao.caf_numero.strip():
        raise ValidationError('Só entra quem tem CAF (art. 3º).')
    if admissao.caf_validade and admissao.caf_validade < hoje:
        raise ValidationError('A CAF está vencida.')
    idade = _idade(admissao.nascimento, hoje)
    if idade < IDADE_MINIMA:
        raise ValidationError(f'A idade mínima é {IDADE_MINIMA} anos (art. 3º, § 1º).')
    if idade < IDADE_SEM_ASSISTENCIA and not admissao.assistido:
        raise ValidationError('De 16 a 18 anos só com assistência do responsável legal ou emancipado: marque a opção.')
    if not admissao.setor.ativo:
        raise ValidationError('Escolha um setor ativo: o associado é ligado a um setor (art. 3º).')
    if Cooperado.objects.filter(cpf=admissao.cpf).exclude(situacao=Cooperado.DESLIGADO).exists():
        raise ValidationError('Já existe um associado com este CPF.')
    if Admissao.objects.filter(cpf=admissao.cpf, status__in=(Admissao.PROPOSTA, Admissao.REFERENDADA)).exclude(
            pk=admissao.pk).exists():
        raise ValidationError('Já há uma proposta em andamento para este CPF.')
    if not admissao.criado_por_id:
        admissao.criado_por = usuario
    return _gravar(admissao, 'proposta de admissão')


@_serializar('admissao')
def referendar(admissao, usuario, *, coordenador_1, coordenador_2, data):
    """O setor referenda e dois membros da Coordenação assinam (art. 4º)."""
    if admissao.status != Admissao.PROPOSTA:
        raise ValidationError('Esta proposta já foi referendada ou decidida.')
    if coordenador_1 is None or coordenador_2 is None or coordenador_1 == coordenador_2:
        raise ValidationError('A proposta é assinada por 2 membros da Coordenação do setor, duas pessoas diferentes.')
    coordenacao = set(p.pk for p in admissao.setor.coordenacao())
    for membro in (coordenador_1, coordenador_2):
        if membro.pk not in coordenacao:
            raise ValidationError(f'{membro} não é da Coordenação do setor {admissao.setor}. Cadastre o coordenador e os '
                                  'auxiliares no setor.')
    if data < admissao.proposta_em:
        raise ValidationError('O referendo não pode ser antes da proposta.')
    admissao.coordenador_1, admissao.coordenador_2 = coordenador_1, coordenador_2
    admissao.referendada_em, admissao.status = data, Admissao.REFERENDADA
    return _gravar(admissao, f'referendada pelo setor em {data:%d/%m/%Y}')


def proxima_matricula():
    numeros = [int(m) for m in Cooperado.objects.values_list('matricula', flat=True) if m.isdigit()]
    return str(max(numeros, default=0) + 1)


@_serializar('admissao','encontro')
def aprovar(admissao, usuario, encontro):
    """A assembleia aprovou: a proposta vira associado (ativo, no setor, com a matrícula seguinte)."""
    if admissao.status != Admissao.REFERENDADA:
        raise ValidationError('A assembleia só aprova proposta já referendada pelo setor.')
    _assembleia(encontro)
    if encontro.data < admissao.referendada_em:
        raise ValidationError('A assembleia é anterior ao referendo do setor.')
    with transaction.atomic():
        cooperado = Cooperado.objects.create(
            nome=admissao.nome, cpf=admissao.cpf, nascimento=admissao.nascimento, telefone=admissao.telefone,
            email=admissao.email, situacao=Cooperado.ATIVO, setor=admissao.setor, admissao=encontro.data,
            matricula=proxima_matricula(), observacoes=f'Admissão aprovada na assembleia de {encontro.data:%d/%m/%Y}. '
            f'CAF {admissao.caf_numero}.')
        # A CAF é da unidade familiar: se já existe, o novo associado entra como membro da família.
        unidade, criada = UnidadeProdutiva.objects.get_or_create(caf_numero=admissao.caf_numero.strip(), defaults={
            'nome': f'{admissao.nome} — {admissao.municipio}', 'caf_validade': admissao.caf_validade,
            'municipio': admissao.municipio})
        VinculoUnidade.objects.create(cooperado=cooperado, unidade=unidade,
                                      papel=VinculoUnidade.TITULAR if criada else VinculoUnidade.MEMBRO)
        from . import capital
        capital.subscrever(cooperado, usuario, data=encontro.data, encontro=encontro)
        admissao.cooperado, admissao.encontro, admissao.decidida_em = cooperado, encontro, encontro.data
        admissao.status = Admissao.APROVADA
        _gravar(admissao, f'aprovada na assembleia de {encontro.data:%d/%m/%Y}')
    return cooperado


def recusar(admissao, usuario, motivo, encontro=None):
    motivo = (motivo or '').strip()
    if not motivo:
        raise ValidationError('Informe o motivo da recusa.')
    if admissao.status in (Admissao.APROVADA, Admissao.RECUSADA):
        raise ValidationError('Esta proposta já foi decidida.')
    admissao.status, admissao.motivo, admissao.encontro = Admissao.RECUSADA, motivo, encontro
    admissao.decidida_em = encontro.data if encontro else timezone.localdate()
    return _gravar(admissao, f'recusada: {motivo}')


# ─── Desligamento ────────────────────────────────────────────────────────────

def abrir_desligamento(desligamento, usuario):
    cooperado = desligamento.cooperado
    if cooperado.situacao == Cooperado.DESLIGADO:
        raise ValidationError('Este associado já está desligado.')
    if Desligamento.objects.filter(cooperado=cooperado, status=Desligamento.ABERTO).exists():
        raise ValidationError('Já há um desligamento em andamento para este associado.')
    if not (desligamento.motivo or '').strip():
        raise ValidationError('Informe o motivo.')
    desligamento.criado_por = usuario
    return _gravar(desligamento, f'aberto: {desligamento.get_tipo_display().split(" (")[0].lower()}')


def levar_ao_conselho(desligamento, usuario, data):
    """Demissão: o presidente leva o pedido ao Conselho de Administração na primeira reunião (art. 10)."""
    if desligamento.tipo != Desligamento.DEMISSAO:
        raise ValidationError('Só o pedido de demissão é levado ao Conselho de Administração.')
    if data < desligamento.pedido_em:
        raise ValidationError('A data é anterior ao pedido.')
    desligamento.levado_ao_ca_em = data
    return _gravar(desligamento, f'levado ao Conselho de Administração em {data:%d/%m/%Y}')


def registrar_notificacao(desligamento, usuario, data):
    """Eliminação e exclusão por requisito: a decisão vai por processo que comprove as datas de remessa e recebimento
    (art. 11, § 2º); do recebimento correm os 30 dias do recurso (§ 3º)."""
    if desligamento.tipo == Desligamento.DEMISSAO:
        raise ValidationError('Demissão não tem notificação: é a pedido do associado.')
    desligamento.notificacoes += 1
    desligamento.notificado_em = data
    return _gravar(desligamento, f'notificação {desligamento.notificacoes} recebida em {data:%d/%m/%Y}')


def registrar_recurso(desligamento, usuario, data):
    if desligamento.tipo == Desligamento.DEMISSAO or desligamento.notificado_em is None:
        raise ValidationError('Só há recurso depois de uma notificação.')
    if data > desligamento.recurso_ate():
        raise ValidationError(f'O prazo do recurso terminou em {desligamento.recurso_ate():%d/%m/%Y} (30 dias).')
    desligamento.recurso_em = data
    return _gravar(desligamento, f'recurso em {data:%d/%m/%Y}: suspende o efeito até a assembleia')


@_serializar('desligamento')
def concluir(desligamento, usuario, *, data, encontro=None):
    """
    Efetiva o desligamento. Demissão: depois de levada ao Conselho de Administração, com a averbação no Livro de
    Matrícula. Eliminação e exclusão: decisão da assembleia (eliminação, só após notificação reiterada e vencido o prazo
    do recurso, salvo recurso decidido pela própria assembleia).
    """
    if desligamento.status != Desligamento.ABERTO:
        raise ValidationError('Este desligamento já foi concluído ou cancelado.')
    if desligamento.tipo == Desligamento.DEMISSAO:
        if desligamento.levado_ao_ca_em is None:
            raise ValidationError('Leve o pedido ao Conselho de Administração antes (art. 10).')
    else:
        _assembleia(encontro)
        data = encontro.data
        if desligamento.tipo == Desligamento.ELIMINACAO:
            if desligamento.notificacoes < NOTIFICACOES_PARA_ELIMINAR:
                raise ValidationError(f'A eliminação exige notificação reiterada ao infrator (pelo menos '
                                      f'{NOTIFICACOES_PARA_ELIMINAR}); há {desligamento.notificacoes} registrada(s) (art. 11).')
        if desligamento.notificado_em is None:
            raise ValidationError('Registre a notificação ao associado antes da decisão da assembleia.')
        if desligamento.recurso_em is None and desligamento.recurso_ate() >= data:
            raise ValidationError(f'O associado ainda pode recorrer até {desligamento.recurso_ate():%d/%m/%Y} '
                                  '(30 dias da notificação, art. 11, § 3º).')
    with transaction.atomic():
        cooperado = desligamento.cooperado
        cooperado.situacao, cooperado.desligamento = Cooperado.DESLIGADO, data
        cooperado._change_reason = f'desligamento: {desligamento.get_tipo_display().split(" (")[0].lower()}'
        cooperado.save()
        desligamento.efetivado_em, desligamento.averbado_em = data, data
        desligamento.encontro = encontro
        desligamento.status = Desligamento.CONCLUIDO
        _gravar(desligamento, f'concluído em {data:%d/%m/%Y}')
    return desligamento


def cancelar_desligamento(desligamento, usuario, motivo):
    if desligamento.status != Desligamento.ABERTO:
        raise ValidationError('Só se cancela desligamento em andamento.')
    if not (motivo or '').strip():
        raise ValidationError('Informe o motivo.')
    desligamento.status = Desligamento.CANCELADO
    return _gravar(desligamento, f'cancelado: {motivo.strip()}')


def pendencias_do_desligado(cooperado):
    """O que olhar ao desligar (art. 13 e 14): dívida com a cooperativa e pedidos em andamento."""
    from fornecimentos import servicos as fornecimentos
    from fornecimentos.models import Fornecimento
    avisos = []
    saldo = fornecimentos.extrato(cooperado)[1]['a_receber']
    if saldo < 0:
        avisos.append(f'Saldo devedor no extrato: R$ {-saldo:.2f}. A saída torna a dívida exigível na hora (art. 14); '
                      'o Conselho de Administração propõe como liquidar e a assembleia aprova.')
    abertos = Fornecimento.objects.filter(cooperado=cooperado, status__in=Fornecimento.EM_ANDAMENTO).count()
    if abertos:
        avisos.append(f'{abertos} pedido(s) em andamento com este associado.')
    avisos.append('A restituição do capital integralizado só pode ser exigida depois que a assembleia aprovar o balanço '
                  'do exercício em que ele saiu (art. 13, § 1º); até lá ele segue associado para os efeitos desse '
                  'exercício, e pode debater sem votar (art. 15).')
    return avisos


def total_de_associados():
    """Associados existentes (não desligados), para conferir o mínimo do estatuto (art. 3º, § 2º)."""
    return Cooperado.objects.exclude(situacao=Cooperado.DESLIGADO).count()
