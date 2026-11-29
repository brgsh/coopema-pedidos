"""Regras do caderno de campo. As telas só chamam estas funções; cada passo fica no histórico."""

import re
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from cooperados.capital import _serializar
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from cooperados.models import Propriedade
from trator import servicos as trator
from trator.models import Configuracao, Servico

from .models import Aplicacao, Ciclo, Colheita, LoteEntregue, Ocorrencia, Operacao, ResponsavelTecnico

ZERO = Decimal('0')


def _gravar(objeto, motivo):
    objeto._change_reason = motivo[:100]
    objeto.save()
    return objeto


def _conferir_local(cooperado, propriedade, talhao):
    """Devolve a propriedade do compromisso (a do talhão, se houver), conferindo se é do cooperado."""
    if talhao is not None:
        if propriedade is not None and talhao.propriedade_id != propriedade.pk:
            raise ValidationError('O talhão não é desta propriedade.')
        propriedade = talhao.propriedade
    if propriedade is None:
        raise ValidationError('Escolha a propriedade ou o talhão.')
    if not Propriedade.objects.filter(pk=propriedade.pk, unidade__cooperados=cooperado).exists():
        raise ValidationError('Esta propriedade não é de uma unidade produtiva do cooperado.')
    return propriedade


def _aberto(ciclo):
    if ciclo.status not in Ciclo.ATIVOS:
        raise ValidationError(f'O ciclo está "{ciclo.get_status_display().lower()}": não recebe mais registros.')


# ─── Ciclo: do compromisso da reunião ao encerramento ────────────────────────

def abrir_ciclo(*, cooperado, usuario, cultura, plantio_previsto, talhao=None, propriedade=None, area=None,
                quantidade=None, variedade='', reuniao=None, observacoes=''):
    """
    Compromisso de plantio, num talhão ou na propriedade toda, com a área e/ou a quantidade a entregar. Abre o
    ciclo e gera os pedidos de trator do modelo da cultura. Devolve (ciclo, avisos).
    """
    propriedade = _conferir_local(cooperado, propriedade, talhao)
    if not cultura.ativa:
        raise ValidationError('Esta cultura não está mais ativa.')
    if not area and not quantidade:
        raise ValidationError(f'{cultura}: informe a área ou a quantidade que o produtor vai entregar.')
    avisos = []
    if talhao is not None:
        if area and talhao.area_ha and area > talhao.area_ha:
            avisos.append(f'Área maior que a do talhão ({talhao.area_ha:g} ha). Confira.')
        ocupado = talhao.ciclos.filter(status__in=Ciclo.ATIVOS).select_related('cultura').first()
        if ocupado:
            avisos.append(f'O {talhao.nome} já tem {ocupado.cultura} em andamento. Confira se cabe.')
    with transaction.atomic():
        ciclo = Ciclo(cooperado=cooperado, propriedade=propriedade, talhao=talhao, cultura=cultura, area=area,
                      quantidade_comprometida=quantidade, plantio_previsto=plantio_previsto,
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
            cooperado=ciclo.cooperado, usuario=usuario, tipo=operacao.servico, propriedade=ciclo.propriedade,
            talhao=ciclo.talhao, area_estimada=ciclo.area, data_desejada=max(desejada, hoje),
            hora_desejada=configuracao.horarios()[0], data_limite=limite,
            observacoes=f'Pedido pelo caderno de campo: {ciclo.cultura}, plantio previsto {ciclo.plantio_previsto:%d/%m}.')
        servico.ciclo = ciclo
        _gravar(servico, f'gerado pelo caderno ({ciclo.cultura})')
        avisos.append(f'Trator pedido: {operacao.servico} entre {servico.data_desejada:%d/%m} e {limite:%d/%m}.')
    return avisos


@_serializar('ciclo')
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


@_serializar('ciclo')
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


@_serializar('ciclo')
def encerrar_ciclo(ciclo, usuario):
    _aberto(ciclo)
    ciclo.status = Ciclo.ENCERRADO
    return _gravar(ciclo, 'encerrado')


# ─── Registros do ciclo ──────────────────────────────────────────────────────

def _nao_no_futuro(data):
    if data > timezone.localdate():
        raise ValidationError('A data não pode ser no futuro.')


@_serializar('ciclo')
def registrar_plantio(ciclo, usuario, *, data, forma, origem_material, material_organico=False, variedade='',
                      area=None, talhao=None):
    """Plantio. Compromisso feito na propriedade toda: é aqui que se diz em qual talhão foi."""
    _aberto(ciclo)
    _nao_no_futuro(data)
    if talhao is not None and ciclo.talhao_id is None:
        if talhao.propriedade_id != ciclo.propriedade_id:
            raise ValidationError('O talhão não é da propriedade do compromisso.')
        ciclo.talhao = talhao
    if not (origem_material or '').strip():
        raise ValidationError('Informe a origem das sementes ou mudas (fornecedor ou produção própria).')
    ciclo.plantio, ciclo.forma_plantio = data, forma
    ciclo.origem_material, ciclo.material_organico = origem_material.strip(), material_organico
    ciclo.variedade = (variedade or '').strip() or ciclo.variedade
    ciclo.area = area or ciclo.area
    if ciclo.status == Ciclo.PLANEJADO:
        ciclo.status = Ciclo.PLANTADO
    return _gravar(ciclo, f'plantado em {data:%d/%m/%Y}')


@_serializar('ciclo')
def registrar_aplicacao(ciclo, usuario, aplicacao):
    """`aplicacao` vem do formulário, ainda não gravada. Agrotóxico exige o receituário (número ou arquivo)."""
    _aberto(ciclo)
    _nao_no_futuro(aplicacao.data)
    if aplicacao.tipo == Aplicacao.AGROTOXICO and not (aplicacao.receituario or aplicacao.receituario_arquivo):
        raise ValidationError('Agrotóxico: informe o número do receituário agronômico ou anexe a foto dele.')
    aplicacao.ciclo, aplicacao.registrado_por = ciclo, usuario
    aplicacao.save()
    return aplicacao


@_serializar('ciclo')
def registrar_operacao(ciclo, usuario, operacao):
    _aberto(ciclo)
    _nao_no_futuro(operacao.data)
    operacao.ciclo, operacao.registrado_por = ciclo, usuario
    operacao.save()
    return operacao


@_serializar('ciclo')
def registrar_ocorrencia(ciclo, usuario, ocorrencia):
    _aberto(ciclo)
    _nao_no_futuro(ocorrencia.data)
    ocorrencia.ciclo, ocorrencia.registrado_por = ciclo, usuario
    ocorrencia.save()
    return ocorrencia


def codigo_do_lote(ciclo, data):
    """Produtor + cultura + talhão + data (ex.: C0012-ALF-T5-261023); -2, -3… se colher mais de uma vez no dia."""
    base = f'{prefixo_do_lote(ciclo)}-{data:%y%m%d}'
    codigo, n = base, 1
    while Colheita.objects.filter(lote=codigo).exists():
        n += 1
        codigo = f'{base}-{n}'
    return codigo


@_serializar('ciclo')
def registrar_colheita(ciclo, usuario, colheita, lote_sugerido=''):
    """
    Grava a colheita com o código do lote. Sem internet, o celular já mostrou um código ao produtor (para anotar
    na caixa): ele vale se seguir a regra e estiver livre; senão o sistema gera outro.
    """
    _aberto(ciclo)
    _nao_no_futuro(colheita.data)
    if ciclo.plantio is None:
        raise ValidationError('Registre o plantio antes da colheita.')
    if colheita.data < ciclo.plantio:
        raise ValidationError('A colheita não pode ser antes do plantio.')
    with transaction.atomic():
        colheita.ciclo, colheita.registrado_por = ciclo, usuario
        base = f'{prefixo_do_lote(ciclo)}-{colheita.data:%y%m%d}'
        sugerido = (lote_sugerido or '').strip().upper()
        base = base.upper()
        valido = sugerido == base or re.fullmatch(re.escape(base) + r'-\d+', sugerido)
        colheita.lote = sugerido if valido and not Colheita.objects.filter(lote=sugerido).exists() \
            else codigo_do_lote(ciclo, colheita.data)
        colheita.save()
        if ciclo.status == Ciclo.PLANTADO:
            ciclo.status = Ciclo.COLHENDO
            _gravar(ciclo, f'início da colheita ({colheita.lote})')
    return colheita


def lancar_servico_trator(servico):
    """Serviço de trator executado entra no caderno do ciclo (o pedido pelo caderno ou o ciclo ativo do talhão)."""
    ciclo = servico.ciclo
    if ciclo is None and servico.propriedade_id:
        no_local = Q(talhao_id=servico.talhao_id) if servico.talhao_id else Q(talhao__isnull=True)
        ciclo = (Ciclo.objects.filter(no_local, propriedade_id=servico.propriedade_id,
                                      cooperado_id=servico.cooperado_id, status__in=Ciclo.ATIVOS)
                 .order_by('plantio_previsto').first())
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
    Produção prevista por semana (segunda-feira) e por cultura, dos ciclos ativos: a quantidade comprometida ou,
    sem ela, área × produtividade. A produção do ciclo é dividida igualmente pelos dias de colheita. Devolve (semanas, linhas) para a tabela.
    """
    inicio = segunda(inicio)
    datas = [inicio + timedelta(weeks=i) for i in range(semanas)]
    fim = datas[-1] + timedelta(days=6)
    por_cultura = defaultdict(lambda: defaultdict(lambda: ZERO))
    produtores = defaultdict(set)
    ciclos = Ciclo.objects.filter(status__in=Ciclo.ATIVOS).select_related('cultura__produto', 'cooperado')
    for ciclo in ciclos:
        if ciclo.producao_prevista() is None:
            continue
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



# ─── Lote ↔ entrega (rastreabilidade até o comprador) ────────────────────────

DIAS_LOTE = 30  # lotes colhidos até tantos dias antes da entrega aparecem para escolher


def lotes_possiveis(fornecimento):
    """Colheitas do mesmo cooperado e produto, até a data da entrega (as já ligadas sempre aparecem)."""
    inicio = fornecimento.data_entrega - timedelta(days=DIAS_LOTE)
    produto = Q(ciclo__cultura__produto=fornecimento.produto) | Q(ciclo__cultura__produto__isnull=True)
    janela = Q(data__range=(inicio, fornecimento.data_entrega)) | Q(entregas__fornecimento=fornecimento)
    return (Colheita.objects.filter(produto, janela, ciclo__cooperado=fornecimento.cooperado)
            .select_related('ciclo__cultura', 'ciclo__talhao', 'ciclo__propriedade').distinct().order_by('-data'))


@_serializar('fornecimento')
def informar_lotes(fornecimento, colheitas, usuario):
    """Define de quais lotes saiu a entrega (substitui a escolha anterior; o histórico guarda tudo)."""
    possiveis = set(lotes_possiveis(fornecimento).values_list('pk', flat=True))
    escolhidas = {c.pk: c for c in colheitas}
    fora = [c.lote for pk, c in escolhidas.items() if pk not in possiveis]
    if fora:
        raise ValidationError(f'Lote que não serve para esta entrega (outro produtor, produto ou data): {", ".join(fora)}.')
    with transaction.atomic():
        atuais = {l.colheita_id: l for l in fornecimento.lotes.all()}
        for pk, ligacao in atuais.items():
            if pk not in escolhidas:
                ligacao.delete()
        for pk, colheita in escolhidas.items():
            if pk not in atuais:
                LoteEntregue.objects.create(colheita=colheita, fornecimento=fornecimento, informado_por=usuario)
    return list(escolhidas.values())


def prefixo_do_lote(ciclo):
    """Começo do código do lote deste ciclo (o celular completa com a data, sem internet)."""
    produtor = ciclo.cooperado.matricula or f'C{ciclo.cooperado.pk:04d}'
    return f'{produtor}-{ciclo.cultura.sigla.upper()}-{ciclo.codigo_local()}'


def registro_ja_recebido(chave):
    if not chave:
        return None
    for modelo in (Aplicacao, Operacao, Colheita, Ocorrencia):
        achado = modelo.objects.filter(chave=chave).first()
        if achado:
            return achado
    return None


# ─── Previsão por produtor (para o rateio dos pedidos) ───────────────────────

JANELA_ENTREGA = 7  # dias de colheita que servem a uma entrega: os 7 dias que terminam no dia da entrega


def previsto_por_cooperado(produto, data, cooperados, janela=JANELA_ENTREGA):
    """
    {cooperado_id: quantidade prevista ou None}. Quanto cada um deve colher de `produto` nos dias que servem à entrega
    de `data` (a produção do ciclo dividida igualmente pelos dias de colheita, como na previsão semanal), menos o que
    ele já tem para entregar desse produto nesses dias. None = o cooperado não tem ciclo ativo desse produto com
    previsão (não usa o caderno para ele); 0 = tem, mas nada a colher nesses dias.
    """
    from fornecimentos.models import Fornecimento
    de_janela, ate_janela = data - timedelta(days=janela - 1), data
    ids = [c.pk for c in cooperados]
    previsto = {pk: None for pk in ids}
    ciclos = (Ciclo.objects.filter(cooperado_id__in=ids, status__in=Ciclo.ATIVOS, cultura__produto=produto)
              .select_related('cultura'))
    for ciclo in ciclos:
        producao = ciclo.producao_prevista()
        if producao is None:
            continue
        de, ate = ciclo.colheita_prevista()
        dias = (ate - de).days + 1
        cobertos = max(0, (min(ate, ate_janela) - max(de, de_janela)).days + 1)
        previsto[ciclo.cooperado_id] = (previsto[ciclo.cooperado_id] or ZERO) + producao * cobertos / dias
    comprometido = defaultdict(lambda: ZERO)
    for f in (Fornecimento.objects.filter(cooperado_id__in=ids, produto=produto,
                                          data_entrega__range=(de_janela, ate_janela))
              .exclude(status__in=(Fornecimento.RECUSADO, Fornecimento.CANCELADO))):
        comprometido[f.cooperado_id] += f.quantidade() or ZERO
    return {pk: (None if v is None else max(ZERO, (v - comprometido[pk]).quantize(Decimal('0.01'))))
            for pk, v in previsto.items()}
