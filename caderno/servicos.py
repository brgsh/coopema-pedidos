"""Regras do caderno de campo. As telas só chamam estas funções; cada passo fica no histórico."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from cooperados.models import Talhao
from trator import servicos as trator
from trator.models import Configuracao, Servico

from .models import Aplicacao, Ciclo, Colheita, Operacao, ResponsavelTecnico

ZERO = Decimal('0')


def _gravar(objeto, motivo):
    objeto._change_reason = motivo[:100]
    objeto.save()
    return objeto


def _conferir_talhao(cooperado, talhao):
    if not Talhao.objects.filter(pk=talhao.pk, propriedade__unidade__cooperados=cooperado).exists():
        raise ValidationError('Este talhão não é de uma unidade produtiva do cooperado.')


def _aberto(ciclo):
    if ciclo.status not in Ciclo.ATIVOS:
        raise ValidationError(f'O ciclo está "{ciclo.get_status_display().lower()}": não recebe mais registros.')


# ─── Ciclo: do compromisso da reunião ao encerramento ────────────────────────

def abrir_ciclo(*, cooperado, usuario, talhao, cultura, area, plantio_previsto, variedade='', reuniao=None,
                observacoes=''):
    """Compromisso de plantio: abre o ciclo e gera os pedidos de trator do modelo da cultura. Devolve (ciclo, avisos)."""
    _conferir_talhao(cooperado, talhao)
    if not cultura.ativa:
        raise ValidationError('Esta cultura não está mais ativa.')
    avisos = []
    if talhao.area_ha and area > talhao.area_ha:
        avisos.append(f'Área maior que a do talhão ({talhao.area_ha:g} ha). Confira.')
    ocupado = talhao.ciclos.filter(status__in=Ciclo.ATIVOS).select_related('cultura').first()
    if ocupado:
        avisos.append(f'O talhão já tem {ocupado.cultura} em andamento. Confira se cabe.')
    with transaction.atomic():
        ciclo = Ciclo(cooperado=cooperado, talhao=talhao, cultura=cultura, area=area, plantio_previsto=plantio_previsto,
                      variedade=(variedade or '').strip(), reuniao=reuniao, observacoes=(observacoes or '').strip(),
                      responsavel_tecnico=ResponsavelTecnico.de(cooperado), criado_por=usuario)
        _gravar(ciclo, f'compromisso{f" na reunião de {reuniao.data:%d/%m}" if reuniao else ""}')
        avisos += gerar_pedidos_trator(ciclo, usuario)
    return ciclo, avisos


def gerar_pedidos_trator(ciclo, usuario):
    """Uma solicitação de trator por operação do modelo da cultura, na janela de datas certa. Devolve avisos."""
    avisos, hoje = [], timezone.localdate()
    configuracao = Configuracao.atual()
    for operacao in ciclo.cultura.operacoes.select_related('servico'):
        desejada = ciclo.plantio_previsto - timedelta(days=operacao.dias_antes)
        limite = desejada + timedelta(days=operacao.folga)
        if limite < hoje:
            avisos.append(f'{operacao.servico}: a data já passou ({desejada:%d/%m}); peça o trator à mão se precisar.')
            continue
        if not operacao.servico.ativo:
            avisos.append(f'{operacao.servico}: serviço do trator desativado; não foi pedido.')
            continue
        servico = trator.solicitar(
            cooperado=ciclo.cooperado, usuario=usuario, tipo=operacao.servico, propriedade=ciclo.talhao.propriedade,
            talhao=ciclo.talhao, area_estimada=ciclo.area, data_desejada=max(desejada, hoje),
            hora_desejada=configuracao.horarios()[0], data_limite=limite,
            observacoes=f'Pedido pelo caderno de campo: {ciclo.cultura}, plantio previsto {ciclo.plantio_previsto:%d/%m}.')
        servico.ciclo = ciclo
        _gravar(servico, f'gerado pelo caderno ({ciclo.cultura})')
        avisos.append(f'Trator pedido: {operacao.servico} entre {servico.data_desejada:%d/%m} e {limite:%d/%m}.')
    return avisos


def reprogramar(ciclo, usuario, nova_data, motivo):
    """Muda o plantio previsto e leva junto os pedidos de trator ainda não agendados. Devolve avisos."""
    _aberto(ciclo)
    if ciclo.status != Ciclo.PLANEJADO:
        raise ValidationError('O ciclo já foi plantado.')
    motivo = (motivo or '').strip()
    if not motivo:
        raise ValidationError('Informe o motivo da mudança.')
    deslocamento = nova_data - ciclo.plantio_previsto
    avisos, hoje = [], timezone.localdate()
    with transaction.atomic():
        anterior = ciclo.plantio_previsto
        ciclo.plantio_previsto = nova_data
        _gravar(ciclo, f'plantio {anterior:%d/%m} → {nova_data:%d/%m}: {motivo}')
        for servico in ciclo.servicos_trator.filter(status__in=(Servico.SOLICITADO, Servico.AGENDADO)):
            if servico.status == Servico.AGENDADO:
                avisos.append(f'{servico} já está agendado para {servico.data_agendada:%d/%m}: combine a nova data '
                              'com a equipe do trator.')
                continue
            servico.data_desejada = max(servico.data_desejada + deslocamento, hoje)
            servico.data_limite = max(servico.data_limite + deslocamento, servico.data_desejada) \
                if servico.data_limite else None
            _gravar(servico, f'plantio reprogramado para {nova_data:%d/%m}')
            avisos.append(f'{servico.tipo}: agora entre {servico.data_desejada:%d/%m} e '
                          f'{(servico.data_limite or servico.data_desejada):%d/%m}.')
    return avisos


def cancelar_ciclo(ciclo, usuario, motivo):
    """Desistência do compromisso: cancela também os pedidos de trator que ainda não começaram."""
    _aberto(ciclo)
    motivo = (motivo or '').strip()
    if not motivo:
        raise ValidationError('Informe o motivo do cancelamento.')
    with transaction.atomic():
        ciclo.status = Ciclo.CANCELADO
        _gravar(ciclo, f'cancelado: {motivo}')
        for servico in ciclo.servicos_trator.filter(status__in=(Servico.SOLICITADO, Servico.AGENDADO)):
            trator.cancelar(servico, usuario, f'ciclo cancelado: {motivo}')
    return ciclo


def encerrar_ciclo(ciclo, usuario):
    _aberto(ciclo)
    ciclo.status = Ciclo.ENCERRADO
    return _gravar(ciclo, 'encerrado')


# ─── Registros do ciclo ──────────────────────────────────────────────────────

def _nao_no_futuro(data):
    if data > timezone.localdate():
        raise ValidationError('A data não pode ser no futuro.')


def registrar_plantio(ciclo, usuario, *, data, forma, origem_material, material_organico=False, variedade='',
                      area=None):
    _aberto(ciclo)
    _nao_no_futuro(data)
    if not (origem_material or '').strip():
        raise ValidationError('Informe a origem das sementes ou mudas (fornecedor ou produção própria).')
    ciclo.plantio, ciclo.forma_plantio = data, forma
    ciclo.origem_material, ciclo.material_organico = origem_material.strip(), material_organico
    ciclo.variedade = (variedade or '').strip() or ciclo.variedade
    ciclo.area = area or ciclo.area
    if ciclo.status == Ciclo.PLANEJADO:
        ciclo.status = Ciclo.PLANTADO
    return _gravar(ciclo, f'plantado em {data:%d/%m/%Y}')


def registrar_aplicacao(ciclo, usuario, aplicacao):
    """`aplicacao` vem do formulário, ainda não gravada. Agrotóxico exige o receituário (número ou arquivo)."""
    _aberto(ciclo)
    _nao_no_futuro(aplicacao.data)
    if aplicacao.tipo == Aplicacao.AGROTOXICO and not (aplicacao.receituario or aplicacao.receituario_arquivo):
        raise ValidationError('Agrotóxico: informe o número do receituário agronômico ou anexe a foto dele.')
    aplicacao.ciclo, aplicacao.registrado_por = ciclo, usuario
    aplicacao.save()
    return aplicacao


def registrar_operacao(ciclo, usuario, operacao):
    _aberto(ciclo)
    _nao_no_futuro(operacao.data)
    operacao.ciclo, operacao.registrado_por = ciclo, usuario
    operacao.save()
    return operacao


def registrar_ocorrencia(ciclo, usuario, ocorrencia):
    _aberto(ciclo)
    _nao_no_futuro(ocorrencia.data)
    ocorrencia.ciclo, ocorrencia.registrado_por = ciclo, usuario
    ocorrencia.save()
    return ocorrencia


def codigo_do_lote(ciclo, data):
    """Produtor + cultura + talhão + data (ex.: C0012-ALF-T5-261023); -2, -3… se colher mais de uma vez no dia."""
    produtor = ciclo.cooperado.matricula or f'C{ciclo.cooperado.pk:04d}'
    base = f'{produtor}-{ciclo.cultura.sigla.upper()}-T{ciclo.talhao.pk}-{data:%y%m%d}'
    codigo, n = base, 1
    while Colheita.objects.filter(lote=codigo).exists():
        n += 1
        codigo = f'{base}-{n}'
    return codigo


def registrar_colheita(ciclo, usuario, colheita):
    _aberto(ciclo)
    _nao_no_futuro(colheita.data)
    if ciclo.plantio is None:
        raise ValidationError('Registre o plantio antes da colheita.')
    if colheita.data < ciclo.plantio:
        raise ValidationError('A colheita não pode ser antes do plantio.')
    with transaction.atomic():
        colheita.ciclo, colheita.registrado_por = ciclo, usuario
        colheita.lote = codigo_do_lote(ciclo, colheita.data)
        colheita.save()
        if ciclo.status == Ciclo.PLANTADO:
            ciclo.status = Ciclo.COLHENDO
            _gravar(ciclo, f'início da colheita ({colheita.lote})')
    return colheita


def lancar_servico_trator(servico):
    """Serviço de trator executado entra no caderno do ciclo (o pedido pelo caderno ou o ciclo ativo do talhão)."""
    ciclo = servico.ciclo
    if ciclo is None and servico.talhao_id:
        ciclo = (Ciclo.objects.filter(talhao_id=servico.talhao_id, cooperado_id=servico.cooperado_id,
                                      status__in=Ciclo.ATIVOS).order_by('plantio_previsto').first())
    if ciclo is None or hasattr(servico, 'operacao_caderno'):
        return None
    return Operacao.objects.create(
        ciclo=ciclo, data=servico.executado_em, tipo='maquina', horas=servico.horas(), servico_trator=servico,
        descricao=f'{servico.tipo} — trator {servico.trator}, {servico.horas():g} h ({servico.protocolo()})',
        registrado_por=servico.registrado_por)


# ─── Previsão de colheita (planejamento e disponibilidade semanal) ───────────

def segunda(data):
    return data - timedelta(days=data.weekday())


def previsao_colheita(inicio, semanas=8):
    """
    Produção prevista por semana (segunda-feira) e por cultura, dos ciclos ativos com produtividade cadastrada.
    A produção do ciclo é dividida igualmente pelos dias de colheita. Devolve (semanas, linhas) para a tabela.
    """
    inicio = segunda(inicio)
    datas = [inicio + timedelta(weeks=i) for i in range(semanas)]
    fim = datas[-1] + timedelta(days=6)
    por_cultura = defaultdict(lambda: defaultdict(lambda: ZERO))
    produtores = defaultdict(set)
    ciclos = (Ciclo.objects.filter(status__in=Ciclo.ATIVOS, cultura__produtividade__isnull=False)
              .select_related('cultura__produto', 'cooperado'))
    for ciclo in ciclos:
        de, ate = ciclo.colheita_prevista()
        if ate < inicio or de > fim:
            continue
        dias = (ate - de).days + 1
        por_dia = ciclo.producao_prevista() / dias
        for i in range(dias):
            dia = de + timedelta(days=i)
            if inicio <= dia <= fim:
                por_cultura[ciclo.cultura][segunda(dia)] += por_dia
                produtores[ciclo.cultura].add(ciclo.cooperado)
    linhas = [{'cultura': cultura, 'semanas': [por_cultura[cultura][d].quantize(Decimal('1')) for d in datas],
               'produtores': sorted(produtores[cultura], key=lambda c: c.nome)}
              for cultura in sorted(por_cultura, key=lambda c: c.nome)]
    return datas, linhas

