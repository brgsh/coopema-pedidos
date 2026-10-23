"""Regras do serviço de trator. As telas só chamam estas funções; cada passo fica no histórico com o motivo."""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from cooperados.models import Propriedade
from fornecimentos.models import Lancamento
from pedidos.perfis import pode

from .models import Configuracao, Equipamento, Servico

ZERO = Decimal('0')


def _gravar(servico, motivo):
    servico._change_reason = motivo[:100]
    servico.save()
    return servico


def _exigir(servico, *status):
    if servico.status not in status:
        raise ValidationError(f'O serviço está "{servico.get_status_display().lower()}"; esta ação não vale agora.')


def _conferir_local(cooperado, propriedade, talhao):
    if propriedade and not Propriedade.objects.filter(pk=propriedade.pk, unidade__cooperados=cooperado).exists():
        raise ValidationError('Esta propriedade não é de uma unidade produtiva do cooperado.')
    if talhao:
        if propriedade is None:
            propriedade = talhao.propriedade
        if talhao.propriedade_id != propriedade.pk:
            raise ValidationError('O talhão não é desta propriedade.')
        _conferir_local(cooperado, propriedade, None)
    return propriedade


def solicitar(*, cooperado, usuario, tipo, propriedade=None, talhao=None, area_estimada=None, periodo_inicio=None,
              periodo_fim=None, observacoes='', prioridade='normal'):
    if not tipo.ativo:
        raise ValidationError('Este serviço não está mais disponível.')
    if periodo_inicio and periodo_fim and periodo_fim < periodo_inicio:
        raise ValidationError('O fim do período é antes do início.')
    propriedade = _conferir_local(cooperado, propriedade, talhao)
    ano = timezone.localdate().year
    for _ in range(5):
        try:
            with transaction.atomic():
                numero = (Servico.objects.filter(ano=ano).aggregate(m=Max('numero'))['m'] or 0) + 1
                servico = Servico(ano=ano, numero=numero, cooperado=cooperado, tipo=tipo, propriedade=propriedade,
                                  talhao=talhao, area_estimada=area_estimada, periodo_inicio=periodo_inicio,
                                  periodo_fim=periodo_fim, observacoes=(observacoes or '').strip(),
                                  prioridade=prioridade, solicitado_por=usuario)
                return _gravar(servico, 'solicitado' if not usuario.is_staff else 'registrado pela equipe')
        except IntegrityError:
            continue
    raise ValidationError('Não foi possível gerar o protocolo. Tente de novo.')


def agendar(servico, usuario, *, data, trator, implemento=None, operador=None):
    """Agenda (ou reagenda). Devolve avisos de conflito, que não impedem o agendamento."""
    _exigir(servico, Servico.SOLICITADO, Servico.AGENDADO)
    if trator.tipo != Equipamento.TRATOR or (implemento and implemento.tipo != Equipamento.IMPLEMENTO):
        raise ValidationError('Escolha um trator e, se for o caso, um implemento.')
    for equipamento in filter(None, (trator, implemento)):
        parado = equipamento.parado_em(data)
        if parado:
            raise ValidationError(f'{equipamento} está em manutenção nesta data ({parado.get_tipo_display().lower()} '
                                  f'desde {parado.inicio:%d/%m/%Y}).')
    avisos = []
    for outro in (Servico.objects.filter(status=Servico.AGENDADO, data_agendada=data, trator=trator)
                  .exclude(pk=servico.pk).select_related('cooperado')):
        avisos.append(f'{trator} já tem {outro.tipo} para {outro.cooperado} nesse dia ({outro.protocolo()}).')
    if operador:
        for outro in (Servico.objects.filter(status=Servico.AGENDADO, data_agendada=data, operador=operador)
                      .exclude(pk=servico.pk).exclude(trator=trator)):
            avisos.append(f'O operador já está em outro trator nesse dia ({outro.protocolo()}).')
    reagendar = servico.status == Servico.AGENDADO
    servico.status, servico.data_agendada = Servico.AGENDADO, data
    servico.trator, servico.implemento, servico.operador = trator, implemento, operador
    # O preço vale a partir do agendamento: é o que o cooperado foi avisado.
    servico.valor_hora = servico.tipo.valor_hora
    servico.taxa_deslocamento = Configuracao.atual().taxa_deslocamento
    _gravar(servico, f'{"reagendado" if reagendar else "agendado"} para {data:%d/%m/%Y}')
    return avisos


def recusar(servico, usuario, motivo):
    _exigir(servico, Servico.SOLICITADO, Servico.AGENDADO)
    motivo = (motivo or '').strip()
    if not motivo:
        raise ValidationError('Explique ao cooperado por que o serviço foi recusado.')
    servico.status, servico.motivo = Servico.RECUSADO, motivo
    return _gravar(servico, f'recusado: {motivo}')


def cancelar(servico, usuario, motivo):
    """Cancelamento pelo cooperado (ou pela equipe a pedido dele) antes da execução."""
    _exigir(servico, Servico.SOLICITADO, Servico.AGENDADO)
    motivo = (motivo or '').strip()
    if not motivo:
        raise ValidationError('Informe o motivo do cancelamento.')
    servico.status, servico.motivo = Servico.CANCELADO, motivo
    return _gravar(servico, f'cancelado: {motivo}')


def registrar_execucao(servico, usuario, *, executado_em, horimetro_inicial, horimetro_final, area_atendida=None,
                       dias=1, combustivel_litros=None, combustivel_valor=None, observacoes='', foto=None):
    """Lançamento do operador. Pode ser corrigido enquanto não foi conferido. Devolve avisos."""
    _exigir(servico, Servico.AGENDADO, *Servico.A_CONFERIR)
    if horimetro_final <= horimetro_inicial:
        raise ValidationError('O horímetro final tem que ser maior que o inicial.')
    if executado_em > timezone.localdate():
        raise ValidationError('A data do serviço não pode ser no futuro.')
    avisos = []
    trator = servico.trator
    with transaction.atomic():
        trator = Equipamento.objects.select_for_update().get(pk=trator.pk)
        correcao = servico.status != Servico.AGENDADO
        if not correcao and horimetro_inicial < trator.horimetro:
            avisos.append(f'O horímetro inicial ({horimetro_inicial:g}) é menor que o último registrado no '
                          f'{trator} ({trator.horimetro:g}). Confira.')
        if horimetro_final - horimetro_inicial > 24 * (dias or 1):
            avisos.append('Mais de 24 horas por dia na propriedade. Confira o horímetro.')
        servico.executado_em = executado_em
        servico.horimetro_inicial, servico.horimetro_final = horimetro_inicial, horimetro_final
        servico.area_atendida, servico.dias = area_atendida, dias or 1
        servico.combustivel_litros, servico.combustivel_valor = combustivel_litros, combustivel_valor
        servico.observacoes_execucao = (observacoes or '').strip()
        if foto:
            servico.foto = foto
        servico.registrado_por = usuario
        servico.horas_cobradas = None  # recalcula a partir do horímetro
        if servico.valor_hora is None:
            servico.valor_hora = servico.tipo.valor_hora
        if servico.taxa_deslocamento is None:
            servico.taxa_deslocamento = Configuracao.atual().taxa_deslocamento
        # Corrigir o lançamento pede nova confirmação do cooperado.
        servico.status, servico.respondido_em, servico.divergencia = Servico.EXECUTADO, None, ''
        _gravar(servico, f'{"execução corrigida" if correcao else "executado"}: {servico.horas():g} h')
        if horimetro_final > trator.horimetro:
            trator.horimetro = horimetro_final
            trator._change_reason = f'serviço {servico.protocolo()}'
            trator.save()
    return avisos


def responder_cooperado(servico, acao, texto=''):
    _exigir(servico, Servico.EXECUTADO)
    texto = (texto or '').strip()
    if acao == 'confirmar':
        servico.status = Servico.CONFIRMADO
        motivo = 'confirmado pelo cooperado'
    elif acao == 'divergencia':
        if not texto:
            raise ValidationError('Conte o que está diferente (horas, área, serviço feito).')
        servico.status, servico.divergencia = Servico.DIVERGENCIA, texto
        motivo = f'divergência: {texto}'
    else:
        raise ValidationError('Ação inválida.')
    servico.respondido_em = timezone.now()
    return _gravar(servico, motivo)


def conferir(servico, usuario, *, horas_cobradas, taxa_deslocamento, cobranca, motivo=''):
    """
    Fecha o valor. Exige motivo se mudar horas ou taxa, se houver divergência ou se o cooperado não confirmou.
    Cobrança no extrato vira um desconto no extrato do cooperado.
    """
    _exigir(servico, *Servico.A_CONFERIR)
    motivo = (motivo or '').strip()
    if cobranca not in (Servico.EXTRATO, Servico.A_PARTE, Servico.ISENTO):
        raise ValidationError('Escolha como será cobrado.')
    mudou = horas_cobradas != servico.horas() or taxa_deslocamento != servico.taxa_deslocamento
    if not motivo:
        if servico.status == Servico.DIVERGENCIA:
            raise ValidationError('O cooperado apontou divergência: explique como foi resolvida.')
        if servico.status == Servico.EXECUTADO:
            raise ValidationError('O cooperado ainda não confirmou: informe por que está conferindo assim mesmo.')
        if mudou:
            raise ValidationError('Informe o motivo da mudança nas horas ou na taxa.')
        if cobranca == Servico.ISENTO:
            raise ValidationError('Informe o motivo de não cobrar.')
    servico.horas_cobradas, servico.taxa_deslocamento = horas_cobradas, taxa_deslocamento
    total = servico.valor_total()
    if total <= ZERO:
        cobranca = Servico.ISENTO
    with transaction.atomic():
        if cobranca == Servico.EXTRATO:
            servico.lancamento = Lancamento.objects.create(
                cooperado=servico.cooperado, data=timezone.localdate(), tipo=Lancamento.DESCONTO, valor=total,
                criado_por=usuario,
                descricao=f'Trator {servico.protocolo()}: {servico.tipo} {servico.horas_a_cobrar():g} h'
                          f' em {servico.executado_em:%d/%m/%Y}'[:250])
        servico.status, servico.cobranca = Servico.CONFERIDO, cobranca
        servico.conferido_em, servico.conferido_por = timezone.now(), usuario
        _gravar(servico, f'conferido: {servico.get_cobranca_display().lower()}' + (f' — {motivo}' if motivo else ''))
    return servico


def marcar_pago(servico, usuario):
    if servico.cobranca != Servico.A_PARTE:
        raise ValidationError('Só serviço "a pagar à COOPEMA" pode ser marcado como pago.')
    servico.cobranca = Servico.PAGO
    return _gravar(servico, 'pago')


def custos(trator, ano):
    """Resumo do ano para um trator: horas, combustível, manutenção e o que foi cobrado."""
    servicos = trator.servicos.filter(executado_em__year=ano).exclude(status__in=(Servico.CANCELADO, Servico.RECUSADO))
    resumo = {'servicos': 0, 'horas': ZERO, 'litros': ZERO, 'combustivel': ZERO, 'cobrado': ZERO, 'a_conferir': 0}
    for s in servicos.select_related('tipo'):
        resumo['servicos'] += 1
        resumo['horas'] += s.horas() or ZERO
        resumo['litros'] += s.combustivel_litros or ZERO
        resumo['combustivel'] += s.combustivel_valor or ZERO
        if s.status == Servico.CONFERIDO:
            if s.cobranca != Servico.ISENTO:
                resumo['cobrado'] += s.valor_total() or ZERO
        else:
            resumo['a_conferir'] += 1
    resumo['manutencao'] = sum((m.custo or ZERO for m in trator.manutencoes.filter(inicio__year=ano)), ZERO)
    resumo['custo_total'] = resumo['combustivel'] + resumo['manutencao']
    resumo['custo_hora'] = (resumo['custo_total'] / resumo['horas']).quantize(Decimal('0.01')) if resumo['horas'] else None
    return resumo


def pendencias_da_equipe(user):
    """Número no menu: o operador vê os serviços dele por fazer; quem gere, o que pede ação."""
    if pode(user, 'trator.gerir'):
        return Servico.objects.filter(status__in=(Servico.SOLICITADO, Servico.CONFIRMADO, Servico.DIVERGENCIA)).count()
    return Servico.objects.filter(status=Servico.AGENDADO, operador=user,
                                  data_agendada__lte=timezone.localdate()).count()
