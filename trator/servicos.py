"""Regras do serviço de trator. As telas só chamam estas funções; cada passo fica no histórico com o motivo."""

from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from cooperados.capital import _serializar
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from cooperados.models import Propriedade
from fornecimentos.models import Lancamento
from pedidos.perfis import OPERADOR, perfil, pode

from .models import (Configuracao, Equipamento, Manutencao, OrdemServico, PerguntaChecklist, Registro, Servico,
                     Vistoria)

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


def conferir_horario(hora, campo='horário'):
    """O horário tem que estar no expediente do trator e fora da pausa do almoço."""
    configuracao = Configuracao.atual()
    if hora is None:
        raise ValidationError(f'Escolha o {campo} de início.')
    if not (configuracao.expediente_inicio <= hora < configuracao.expediente_fim) or configuracao.na_pausa(hora):
        raise ValidationError(f'Horário {hora:%H:%M} fora do atendimento do trator '
                              f'({configuracao.descricao_expediente()}).')


def solicitar(*, cooperado, usuario, tipo, data_desejada, hora_desejada, propriedade=None, talhao=None,
              area_estimada=None, data_limite=None, observacoes='', prioridade='normal'):
    if not tipo.ativo:
        raise ValidationError('Este serviço não está mais disponível.')
    if data_desejada < timezone.localdate():
        raise ValidationError('A data desejada já passou.')
    if data_limite and data_limite < data_desejada:
        raise ValidationError('O "pode ser até" é antes da data desejada.')
    conferir_horario(hora_desejada)
    propriedade = _conferir_local(cooperado, propriedade, talhao)
    ano = timezone.localdate().year
    for _ in range(5):
        try:
            with transaction.atomic():
                numero = (Servico.objects.filter(ano=ano).aggregate(m=Max('numero'))['m'] or 0) + 1
                servico = Servico(ano=ano, numero=numero, cooperado=cooperado, tipo=tipo, propriedade=propriedade,
                                  talhao=talhao, area_estimada=area_estimada, data_desejada=data_desejada,
                                  hora_desejada=hora_desejada, data_limite=data_limite,
                                  observacoes=(observacoes or '').strip(),
                                  prioridade=prioridade, solicitado_por=usuario)
                return _gravar(servico, 'solicitado' if not usuario.is_staff else 'registrado pela equipe')
        except IntegrityError:
            continue
    raise ValidationError('Não foi possível gerar o protocolo. Tente de novo.')


@_serializar('servico','trator')
def agendar(servico, usuario, *, data, hora, trator, implemento=None, operador=None):
    """Agenda (ou reagenda). Devolve avisos de conflito, que não impedem o agendamento."""
    _exigir(servico, Servico.SOLICITADO, Servico.AGENDADO)
    conferir_horario(hora)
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
        horario = f' às {outro.hora_agendada:%H:%M}' if outro.hora_agendada else ''
        avisos.append(f'{trator} já tem {outro.tipo} para {outro.cooperado} nesse dia{horario} ({outro.protocolo()}).')
    if operador:
        for outro in (Servico.objects.filter(status=Servico.AGENDADO, data_agendada=data, operador=operador)
                      .exclude(pk=servico.pk).exclude(trator=trator)):
            avisos.append(f'O operador já está em outro trator nesse dia ({outro.protocolo()}).')
    reagendar = servico.status == Servico.AGENDADO
    if servico.data_desejada and (data < servico.data_desejada or data > (servico.data_limite or servico.data_desejada)):
        avisos.append(f'Fora do que o produtor pediu ({_pedido(servico)}). Combine com ele.')
    servico.status, servico.data_agendada, servico.hora_agendada = Servico.AGENDADO, data, hora
    servico.trator, servico.implemento, servico.operador = trator, implemento, operador
    # O preço vale a partir do agendamento: é o que o cooperado foi avisado.
    servico.valor_hora = servico.tipo.valor_hora
    servico.taxa_deslocamento = Configuracao.atual().taxa_deslocamento
    with transaction.atomic():
        _gravar(servico, f'{"reagendado" if reagendar else "agendado"} para {data:%d/%m/%Y} às {hora:%H:%M}')
        OrdemServico.objects.update_or_create(servico=servico, dia=1, defaults={'data': data})
    return avisos


def _pedido(servico):
    texto = f'{servico.data_desejada:%d/%m}'
    if servico.data_limite and servico.data_limite != servico.data_desejada:
        texto += f' a {servico.data_limite:%d/%m}'
    return texto + (f' às {servico.hora_desejada:%H:%M}' if servico.hora_desejada else '')


@_serializar('servico')
def recusar(servico, usuario, motivo):
    _exigir(servico, Servico.SOLICITADO, Servico.AGENDADO)
    motivo = (motivo or '').strip()
    if not motivo:
        raise ValidationError('Explique ao cooperado por que o serviço foi recusado.')
    servico.status, servico.motivo = Servico.RECUSADO, motivo
    return _gravar(servico, f'recusado: {motivo}')


@_serializar('servico')
def cancelar(servico, usuario, motivo):
    """Cancelamento pelo cooperado (ou pela equipe a pedido dele) antes da execução."""
    _exigir(servico, Servico.SOLICITADO, Servico.AGENDADO)
    motivo = (motivo or '').strip()
    if not motivo:
        raise ValidationError('Informe o motivo do cancelamento.')
    servico.status, servico.motivo = Servico.CANCELADO, motivo
    return _gravar(servico, f'cancelado: {motivo}')


# ─── Ordem de serviço do dia: saída, início e fim ────────────────────────────

def ordem_atual(servico):
    """A OS em aberto do serviço (cria a do 1º dia em serviços agendados antes das OS diárias)."""
    if servico.status not in (Servico.AGENDADO, Servico.ANDAMENTO):
        return None
    ordem = servico.ordens.order_by('-dia').first()
    if ordem is None:
        ordem = OrdemServico.objects.create(servico=servico, dia=1, data=servico.data_agendada or timezone.localdate())
    return ordem if ordem.status != OrdemServico.FINALIZADA else None


def _decimal(texto):
    try:
        return Decimal(str(texto).strip().replace(',', '.'))
    except InvalidOperation:
        raise ValidationError(f'"{texto}" não é um número.')


def avaliar_checklist(perguntas, respostas):
    """
    Confere as respostas (dict id da pergunta → texto). Devolve (cópia para gravar, houve alerta, perguntas que
    bloqueiam com resposta fora do esperado). Falta de resposta obrigatória é erro.
    """
    copia, alerta, bloqueios, faltam = [], False, [], []
    for p in perguntas:
        resposta = (respostas.get(str(p.pk)) or '').strip()
        if not resposta:
            if p.obrigatoria:
                faltam.append(p.texto)
            continue
        if p.tipo == PerguntaChecklist.SIM_NAO and resposta not in ('sim', 'nao'):
            raise ValidationError(f'Responda sim ou não: {p.texto}')
        if p.tipo == PerguntaChecklist.NUMERO:
            resposta = str(_decimal(resposta))
        fora = p.tipo == PerguntaChecklist.SIM_NAO and p.esperada and resposta != p.esperada
        if fora and p.bloqueia:
            bloqueios.append(p.texto)
        alerta = alerta or fora
        copia.append({'pergunta': p.texto, 'tipo': p.tipo, 'resposta': resposta, 'alerta': bool(fora)})
    if faltam:
        raise ValidationError(['Responda o checklist: ' + '; '.join(faltam)])
    return copia, alerta, bloqueios


def conferir_checklist(perguntas, respostas):
    """Checklist do serviço: resposta que bloqueia impede de seguir (nada é gravado)."""
    copia, alerta, bloqueios = avaliar_checklist(perguntas, respostas)
    if bloqueios:
        raise ValidationError([f'Não siga com o serviço: {texto}. Avise a COOPEMA.' for texto in bloqueios])
    return copia, alerta


def _dia(capturado_em):
    return timezone.localtime(capturado_em).date() if capturado_em else timezone.localdate()


def conferir_vistorias(equipamentos, dia):
    """Antes de sair ou começar: cada equipamento precisa da vistoria aprovada do dia e não pode estar parado."""
    for equipamento in filter(None, equipamentos):
        parado = equipamento.parado_em(dia)
        if parado:
            raise ValidationError(f'{equipamento} está parado ({parado.get_tipo_display().lower()} desde '
                                  f'{parado.inicio:%d/%m/%Y}). A COOPEMA precisa liberar.')
        vistoria = Vistoria.do_dia(equipamento, dia)
        if vistoria is None:
            raise ValidationError(f'Faça a vistoria da manhã do {equipamento} antes de começar.')
        if vistoria.reprovada:
            raise ValidationError(f'{equipamento} foi reprovado na vistoria de hoje. A COOPEMA precisa liberar.')


@_serializar('equipamento')
def registrar_vistoria(equipamento, usuario, *, latitude, longitude, foto, horimetro=None, precisao=None,
                       foto_horimetro=None, respostas=None, observacoes='', chave=None, capturado_em=None):
    """
    Vistoria da manhã. Resposta que bloqueia não impede de gravar (fica a prova): reprova o equipamento e abre
    uma manutenção, que o deixa parado até a equipe liberar. Devolve (vistoria, avisos).
    """
    ja = Vistoria.objects.filter(chave=chave).first() if chave else None
    if ja is not None:
        if ja.usuario_id!=usuario.pk or ja.equipamento_id!=equipamento.pk:raise ValidationError('A chave de envio não pertence a este registro.')
        return ja, []
    capturado_em = _momento(capturado_em)
    dia = _dia(capturado_em)
    if not equipamento.ativo:
        raise ValidationError(f'{equipamento} está inativo.')
    parado = equipamento.parado_em(dia)
    if parado:
        raise ValidationError(f'{equipamento} está parado ({parado.get_tipo_display().lower()} desde '
                              f'{parado.inicio:%d/%m/%Y}). Depois que a COOPEMA liberar, faça a vistoria.')
    feita = Vistoria.do_dia(equipamento, dia)
    if feita is not None and not feita.reprovada:
        return feita, [f'{equipamento} já tinha vistoria hoje ({feita.quando():%H:%M}); valeu a primeira.']
    if latitude is None or longitude is None:
        raise ValidationError('Sem a localização do GPS. Ative a localização do celular e tente de novo.')
    if not foto:
        raise ValidationError(f'Tire a foto do {equipamento}.')
    trator = equipamento.tipo == Equipamento.TRATOR
    if trator and (horimetro is None or not foto_horimetro):
        raise ValidationError('Informe o horímetro e tire a foto dele.')
    checklist, alerta, bloqueios = avaliar_checklist(PerguntaChecklist.da_vistoria(equipamento), respostas or {})

    avisos = []
    with transaction.atomic():
        equipamento = Equipamento.objects.select_for_update().get(pk=equipamento.pk)
        vistoria = Vistoria(equipamento=equipamento, data=dia, capturado_em=capturado_em, chave=chave or None,
                            usuario=usuario, horimetro=horimetro if trator else None, latitude=latitude,
                            longitude=longitude, precisao=precisao, foto=foto,
                            foto_horimetro=(foto_horimetro or '') if trator else '', checklist=checklist,
                            alerta=alerta, reprovada=bool(bloqueios), observacoes=(observacoes or '').strip())
        if trator and horimetro is not None:
            if horimetro < equipamento.horimetro:
                avisos.append(f'Horímetro menor que o último registrado no {equipamento} '
                              f'({equipamento.horimetro:g}). Confira.')
            else:
                equipamento.horimetro = horimetro
                equipamento._change_reason = f'vistoria de {dia:%d/%m}'
                equipamento.save()
        if bloqueios:
            vistoria.manutencao = Manutencao.objects.create(
                equipamento=equipamento, tipo=Manutencao.CORRETIVA, inicio=dia,
                horimetro=horimetro if trator else None, registrado_por=usuario,
                descricao='Reprovado na vistoria da manhã: ' + '; '.join(bloqueios)
                          + (f'. {vistoria.observacoes}' if vistoria.observacoes else ''))
            avisos.append(f'{equipamento} REPROVADO: não use. Fica parado até a COOPEMA liberar. Avise a COOPEMA.')
        elif alerta:
            avisos.append('Vistoria com resposta fora do esperado: a COOPEMA foi avisada.')
        vistoria.save()
    return vistoria, avisos


def vistorias_do_dia(dia=None):
    """Situação de cada equipamento ativo no dia: 'ok', 'reprovada', 'parado' ou 'pendente'."""
    dia = dia or timezone.localdate()
    situacao = []
    for equipamento in Equipamento.objects.filter(ativo=True):
        vistoria = Vistoria.do_dia(equipamento, dia)
        if equipamento.parado_em(dia):
            estado = 'parado'
        elif vistoria is None:
            estado = 'pendente'
        else:
            estado = 'reprovada' if vistoria.reprovada else 'ok'
        situacao.append({'equipamento': equipamento, 'vistoria': vistoria, 'estado': estado})
    return situacao


def registro_ja_recebido(chave):
    return Registro.objects.filter(chave=chave).first() if chave else None


def _momento(capturado_em):
    """Hora informada pelo celular; relógio adiantado vale como agora."""
    agora = timezone.now()
    if capturado_em is None or capturado_em > agora:
        return None if capturado_em is None else agora
    return capturado_em


@_serializar('ordem')
def registrar_etapa(ordem, usuario, *, horimetro, latitude, longitude, foto_trator, precisao=None,
                    foto_horimetro=None, respostas=None, observacoes='', combustivel_litros=None,
                    combustivel_valor=None, continua=False, area_atendida=None, etapa=None, chave=None,
                    capturado_em=None):
    """
    Grava a próxima etapa da OS (saída, início ou fim). Devolve (registro, avisos).
    No fim: `continua` abre a OS do dia seguinte (trator fica na propriedade); senão o serviço vai para o
    cooperado confirmar. `etapa` (a que o celular registrou) tem que ser a esperada; `chave` torna o envio
    repetível sem duplicar.
    """
    ja = registro_ja_recebido(chave)
    if ja is not None:
        if ja.usuario_id!=usuario.pk or ja.ordem_id!=ordem.pk:raise ValidationError('A chave de envio não pertence a este registro.')
        return ja, []
    servico = Servico.objects.get(pk=ordem.servico_id)
    _exigir(servico, Servico.AGENDADO, Servico.ANDAMENTO)
    if etapa is not None and etapa != ordem.proxima_etapa():
        esperada = dict(Registro.ETAPAS).get(ordem.proxima_etapa(), 'nenhuma')
        raise ValidationError(f'Registro fora de ordem: o sistema esperava "{esperada}" no dia {ordem.dia}.')
    capturado_em = _momento(capturado_em)
    if perfil(usuario) == OPERADOR and servico.operador_id != usuario.pk:
        raise ValidationError('Este serviço está com outro operador.')
    if ordem.status == OrdemServico.FINALIZADA or servico.ordens.filter(dia__gt=ordem.dia).exists():
        raise ValidationError('Esta ordem de serviço já foi finalizada.')
    etapa = ordem.proxima_etapa()
    if latitude is None or longitude is None:
        raise ValidationError('Sem a localização do GPS. Ative a localização do celular e tente de novo.')
    if etapa in (Registro.SAIDA, Registro.INICIO):
        conferir_vistorias((servico.trator, servico.implemento), _dia(capturado_em))
    if not foto_trator:
        raise ValidationError('Tire a foto do trator.')
    if etapa in (Registro.INICIO, Registro.FIM) and not foto_horimetro:
        raise ValidationError('Tire a foto do horímetro.')
    checklist, alerta = conferir_checklist(PerguntaChecklist.para(etapa, servico.tipo), respostas or {})

    avisos = []
    with transaction.atomic():
        trator = Equipamento.objects.select_for_update().get(pk=servico.trator_id)
        anterior = (Registro.objects.filter(ordem__servico=servico).order_by('-ordem__dia', '-em').first())
        if etapa == Registro.FIM:
            inicio = ordem.registro(Registro.INICIO)
            if horimetro <= inicio.horimetro:
                raise ValidationError(f'O horímetro do fim tem que ser maior que o do início ({inicio.horimetro:g}).')
            if horimetro - inicio.horimetro > 16:
                avisos.append(f'{horimetro - inicio.horimetro:g} horas num dia. Confira o horímetro.')
        elif anterior is not None and horimetro < anterior.horimetro:
            raise ValidationError(f'O horímetro não pode ser menor que o último registrado neste serviço '
                                  f'({anterior.horimetro:g}).')
        elif anterior is None and horimetro < trator.horimetro:
            avisos.append(f'Horímetro menor que o último registrado no {trator} ({trator.horimetro:g}). Confira.')

        registro = Registro.objects.create(
            ordem=ordem, etapa=etapa, usuario=usuario, horimetro=horimetro, latitude=latitude, longitude=longitude,
            precisao=precisao, foto_trator=foto_trator, foto_horimetro=foto_horimetro or '', checklist=checklist,
            chave=chave or None, capturado_em=capturado_em,
            alerta=alerta, observacoes=(observacoes or '').strip(),
            combustivel_litros=combustivel_litros if etapa == Registro.FIM else None,
            combustivel_valor=combustivel_valor if etapa == Registro.FIM else None)
        if alerta:
            avisos.append('Checklist com resposta fora do esperado: a COOPEMA foi avisada.')

        propriedade = servico.propriedade
        if etapa == Registro.INICIO and propriedade and propriedade.latitude is None:
            # Primeira vez no local: a propriedade passa a ter localização (base para rotas no futuro).
            propriedade.latitude, propriedade.longitude = latitude, longitude
            propriedade._change_reason = f'localização pelo GPS da OS {ordem.numero()}'
            propriedade.save()
        if ordem.status == OrdemServico.ABERTA:
            # Vale o dia em que de fato aconteceu (pela hora do celular, se veio de um envio atrasado).
            ordem.data = _dia(capturado_em)
        ordem.status = {Registro.SAIDA: OrdemServico.DESLOCAMENTO, Registro.INICIO: OrdemServico.EXECUCAO,
                        Registro.FIM: OrdemServico.FINALIZADA}[etapa]
        ordem._change_reason = registro.get_etapa_display().lower()
        ordem.save()
        if horimetro > trator.horimetro:
            trator.horimetro = horimetro
            trator._change_reason = f'OS {ordem.numero()}'
            trator.save()

        if etapa != Registro.FIM:
            if servico.status == Servico.AGENDADO:
                servico.status = Servico.ANDAMENTO
                _gravar(servico, f'em andamento: {registro.get_etapa_display().lower()}')
        elif continua:
            OrdemServico.objects.create(servico=servico, dia=ordem.dia + 1, data=ordem.data + timedelta(days=1),
                                        precisa_saida=False)
            _gravar(servico, f'dia {ordem.dia} finalizado ({ordem.horas():g} h); continua no dia seguinte')
        else:
            _concluir(servico, usuario, area_atendida)
    return registro, avisos


def _concluir(servico, usuario, area_atendida):
    ordens = list(servico.ordens.prefetch_related('registros').order_by('dia'))
    registros = [r for o in ordens for r in o.registros.all()]
    servico.horas_trabalhadas = sum((o.horas() for o in ordens), ZERO)
    servico.horimetro_inicial = ordens[0].registro(Registro.INICIO).horimetro
    servico.horimetro_final = ordens[-1].registro(Registro.FIM).horimetro
    servico.executado_em, servico.dias = ordens[0].data, len(ordens)
    servico.area_atendida = area_atendida
    litros = [r.combustivel_litros for r in registros if r.combustivel_litros is not None]
    valores = [r.combustivel_valor for r in registros if r.combustivel_valor is not None]
    servico.combustivel_litros = sum(litros, ZERO) if litros else None
    servico.combustivel_valor = sum(valores, ZERO) if valores else None
    servico.observacoes_execucao = '\n'.join(f'{r.ordem.data:%d/%m} {r.get_etapa_display()}: {r.observacoes}'
                                              for r in registros if r.observacoes)
    servico.registrado_por = usuario
    servico.horas_cobradas = None
    if servico.valor_hora is None:
        servico.valor_hora = servico.tipo.valor_hora
    if servico.taxa_deslocamento is None:
        servico.taxa_deslocamento = Configuracao.atual().taxa_deslocamento
    servico.status, servico.respondido_em, servico.divergencia = Servico.EXECUTADO, None, ''
    _gravar(servico, f'executado: {servico.horas_trabalhadas:g} h em {servico.dias} dia(s)')
    from caderno.servicos import lancar_servico_trator  # o caderno depende do trator; aqui só na hora de usar
    lancar_servico_trator(servico)


@_serializar('servico')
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


@_serializar('servico')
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


@_serializar('servico')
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
    return Servico.objects.filter(status__in=(Servico.AGENDADO, Servico.ANDAMENTO), operador=user,
                                  data_agendada__lte=timezone.localdate()).count()
