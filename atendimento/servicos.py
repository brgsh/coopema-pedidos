"""Regras das solicitações e dos avisos. As telas só chamam estas funções."""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from .models import Aviso, Ciencia, Mensagem, Solicitacao


def _proximo_numero(ano):
    return (Solicitacao.objects.filter(ano=ano).aggregate(m=Max('numero'))['m'] or 0) + 1


def abrir(*, cooperado, usuario, categoria, assunto, texto, prioridade='normal', anexo=None):
    """Abre a solicitação com o protocolo seguinte do ano. A primeira mensagem é a descrição."""
    texto = (texto or '').strip()
    if not texto:
        raise ValidationError('Descreva o que você precisa.')
    ano = timezone.localdate().year
    for _ in range(5):
        try:
            with transaction.atomic():
                solicitacao = Solicitacao.objects.create(
                    ano=ano, numero=_proximo_numero(ano), cooperado=cooperado, categoria=categoria,
                    assunto=assunto.strip(), prioridade=prioridade, aberta_por=usuario,
                    # Aberta pela equipe em nome do cooperado (ex.: por telefone): ele é avisado.
                    novidade_cooperado=usuario.is_staff, novidade_equipe=not usuario.is_staff,
                )
                Mensagem.objects.create(solicitacao=solicitacao, autor=usuario, texto=texto, anexo=anexo or '')
            return solicitacao
        except IntegrityError:
            continue  # duas abertas ao mesmo tempo pegaram o mesmo número: tenta o próximo
    raise ValidationError('Não foi possível gerar o protocolo. Tente de novo.')


def responder_equipe(solicitacao, usuario, *, texto='', anexo=None, interna=False, status=None,
                     responsavel=None, prazo=None, prioridade=None):
    """Resposta da equipe e/ou mudança de situação, responsável, prazo e prioridade."""
    texto = (texto or '').strip()
    status = status or solicitacao.status
    if status not in dict(Solicitacao.STATUS):
        raise ValidationError('Situação inválida.')
    mudou_status = status != solicitacao.status
    if mudou_status and status in Solicitacao.PEDEM_JUSTIFICATIVA and (not texto or interna):
        rotulo = dict(Solicitacao.STATUS)[status].lower()
        raise ValidationError(f'Para marcar como "{rotulo}", escreva ao cooperado o motivo ou o que falta '
                              '(em mensagem que ele vê, não como nota interna).')

    mudancas = []
    if responsavel != solicitacao.responsavel:
        mudancas.append(f'responsável: {responsavel.get_full_name() or responsavel.username}' if responsavel
                        else 'sem responsável')
    if prazo != solicitacao.prazo:
        mudancas.append(f'prazo: {prazo:%d/%m/%Y}' if prazo else 'sem prazo')
    if prioridade and prioridade != solicitacao.prioridade:
        mudancas.append(f'prioridade: {dict(Solicitacao.PRIORIDADES)[prioridade].lower()}')
    if not (texto or anexo or mudou_status or mudancas):
        raise ValidationError('Nada para gravar: escreva uma mensagem ou mude algum campo.')

    with transaction.atomic():
        if texto or anexo or mudou_status:
            Mensagem.objects.create(
                solicitacao=solicitacao, autor=usuario, texto=texto, anexo=anexo or '',
                # Mudança de situação o cooperado sempre vê, mesmo que o texto venha marcado como interno.
                interna=interna and not mudou_status,
                status_anterior=solicitacao.status if mudou_status else '',
                status_novo=status if mudou_status else '',
            )
        visivel = mudou_status or ((texto or anexo) and not interna)
        solicitacao.status = status
        solicitacao.responsavel = responsavel
        solicitacao.prazo = prazo
        solicitacao.prioridade = prioridade or solicitacao.prioridade
        solicitacao.atualizada_em = timezone.now()
        solicitacao.novidade_equipe = False
        if visivel:
            solicitacao.novidade_cooperado = True
        partes = ([dict(Solicitacao.STATUS)[status]] if mudou_status else []) + mudancas
        solicitacao._change_reason = ('; '.join(partes) or 'mensagem')[:100]
        solicitacao.save()
    return solicitacao


def responder_cooperado(solicitacao, usuario, *, texto='', anexo=None):
    """Mensagem do cooperado. Se a COOPEMA esperava informações, volta para análise."""
    texto = (texto or '').strip()
    if solicitacao.fechada():
        raise ValidationError('Esta solicitação foi encerrada. Se precisar, abra uma nova.')
    if not (texto or anexo):
        raise ValidationError('Escreva a mensagem ou anexe um arquivo.')
    with transaction.atomic():
        voltar = solicitacao.status == Solicitacao.AGUARDANDO
        Mensagem.objects.create(
            solicitacao=solicitacao, autor=usuario, texto=texto, anexo=anexo or '',
            status_anterior=solicitacao.status if voltar else '',
            status_novo=Solicitacao.ANALISE if voltar else '',
        )
        if voltar:
            solicitacao.status = Solicitacao.ANALISE
        solicitacao.atualizada_em = timezone.now()
        solicitacao.novidade_equipe = True
        solicitacao._change_reason = 'resposta do cooperado'
        solicitacao.save()
    return solicitacao


def marcar_vista(solicitacao, pela_equipe):
    campo = 'novidade_equipe' if pela_equipe else 'novidade_cooperado'
    if getattr(solicitacao, campo):
        # update() não grava histórico: abrir a tela não é uma alteração.
        Solicitacao.objects.filter(pk=solicitacao.pk).update(**{campo: False})
        setattr(solicitacao, campo, False)


# ─── Avisos ──────────────────────────────────────────────────────────────────

def registrar_ciencia(aviso, cooperado, usuario):
    """Grava a ciência (uma por cooperado; repetir não faz nada). Devolve a confirmação."""
    if aviso.retirado_em is not None:
        raise ValidationError('Este aviso foi retirado.')
    if not aviso.destinatarios().filter(pk=cooperado.pk).exists():
        raise ValidationError('Este aviso não é para este cooperado.')
    ciencia, _ = Ciencia.objects.get_or_create(aviso=aviso, cooperado=cooperado, defaults={'usuario': usuario})
    return ciencia


def avisos_pendentes(cooperado):
    """Avisos em vigor que pedem ciência e o cooperado ainda não confirmou."""
    return (Aviso.para(cooperado).filter(pede_ciencia=True)
            .exclude(ciencias__cooperado=cooperado).order_by('publicado_em'))


def retirar(aviso):
    aviso.retirado_em = timezone.now()
    aviso._change_reason = 'retirado'
    aviso.save()


def pendencias_da_equipe():
    """Contagem para o menu da equipe: solicitações com novidade do cooperado."""
    return Solicitacao.objects.filter(novidade_equipe=True).count()

