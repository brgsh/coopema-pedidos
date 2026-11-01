"""
Alterações da semana enviadas pela SMED em documento (Word): o documento é guardado como veio (com hash) e cada
determinação é lançada À MÃO como proposta, com o trecho do documento. Nada muda na programação até alguém aplicar;
proposta não aplicada pode ser descartada sem efeito. Entrega com recibo emitido não muda (anule o recibo antes).
Não há leitura automática do .doc (nem OCR): quem lê o documento é a pessoa.
"""

import hashlib
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from .models import AlteracaoItem, AlteracaoSemana, Entrega, ItemEntrega, Recibo, VinculoModalidade

EXTENSOES = ('.doc', '.docx', '.pdf', '.odt', '.txt', '.eml', '.msg', '.png', '.jpg', '.jpeg')


def registrar(rede, semana, nome, conteudo, fonte, usuario):
    """Guarda o documento. O mesmo arquivo de novo devolve o registro existente (sem duplicar). (alteracao, nova)."""
    if not nome.lower().endswith(EXTENSOES):
        raise ValidationError('Envie o documento da SMED (.doc, .docx, .pdf, imagem ou e-mail salvo).')
    if len(conteudo) > 15 * 1024 * 1024:
        raise ValidationError('Documento grande demais (15 MB).')
    if len((fonte or '').strip()) < 5:
        raise ValidationError('Informe a fonte (ex.: e-mail da SMED de 21/10/2026).')
    sha = hashlib.sha256(conteudo).hexdigest()
    existente = AlteracaoSemana.objects.filter(rede=rede, sha256=sha).first()
    if existente:
        return existente, False
    alteracao = AlteracaoSemana(rede=rede, data=semana, nome_original=nome[:255], sha256=sha, fonte=fonte.strip()[:250],
                                criada_por=usuario)
    alteracao.documento.save(f'{sha[:16]}_{nome[-60:]}', ContentFile(conteudo), save=False)
    alteracao.save()
    return alteracao, True


def _modalidade(escola, modalidade):
    if modalidade is not None:
        return modalidade
    vinculos = list(VinculoModalidade.objects.filter(escola=escola).select_related('modalidade'))
    if len(vinculos) != 1:
        raise ValidationError(f'{escola} recebe em {len(vinculos)} modalidades: informe qual.')
    return vinculos[0].modalidade


def propor(alteracao, usuario, *, tipo, escola, texto, modalidade=None, produto=None, fator=None, quantidade=None):
    if tipo not in dict(AlteracaoItem.TIPOS):
        raise ValidationError('Tipo de determinação inválido.')
    if len((texto or '').strip()) < 5:
        raise ValidationError('Copie o trecho do documento que manda fazer isto.')
    if escola.rede_id != alteracao.rede_id:
        raise ValidationError('A escola é de outra rede.')
    if tipo in (AlteracaoItem.CANCELAR_PRODUTO, AlteracaoItem.REDUZIR, AlteracaoItem.FIXAR) and produto is None:
        raise ValidationError('Informe o produto.')
    if tipo == AlteracaoItem.REDUZIR and (fator is None or not (Decimal('0') < Decimal(fator) < Decimal('1'))):
        raise ValidationError('Reduzir: informe o fator entre 0 e 1 (ex.: 0,5 = metade).')
    if tipo == AlteracaoItem.FIXAR and (quantidade is None or Decimal(quantidade) <= 0):
        raise ValidationError('Fixar: informe a quantidade a entregar (maior que zero).')
    modalidade = None if tipo == AlteracaoItem.OBSERVAR and modalidade is None else _modalidade(escola, modalidade)
    item = AlteracaoItem(alteracao=alteracao, tipo=tipo, escola=escola, modalidade=modalidade, produto=produto,
                         fator=fator, quantidade=quantidade, texto=texto.strip()[:300], criado_por=usuario)
    item.antes, item.depois = previa(item)
    item.save()
    return item


def _entrega(item):
    return Entrega.objects.filter(rede=item.alteracao.rede, data=item.alteracao.data, escola=item.escola,
                                  modalidade=item.modalidade).first()


def previa(item):
    """(antes, depois) da determinação sobre a programação atual. Só lê."""
    entrega = _entrega(item) if item.modalidade_id else None
    if item.tipo == AlteracaoItem.OBSERVAR:
        return {}, {}
    if item.tipo == AlteracaoItem.CANCELAR_ESCOLA:
        antes = {i.produto.nome: str(i.quantidade) for i in entrega.itens.all()} if entrega else {}
        return {'status': entrega.status if entrega else 'sem entrega', 'itens': antes}, {'status': Entrega.CANCELADA}
    atual = entrega.itens.filter(produto=item.produto).first() if entrega else None
    q = atual.quantidade if atual else None
    if item.tipo == AlteracaoItem.CANCELAR_PRODUTO:
        depois = Decimal('0')
    elif item.tipo == AlteracaoItem.REDUZIR:
        depois = None if q is None else (q * Decimal(item.fator)).quantize(Decimal('0.001'), ROUND_HALF_UP)
    else:
        depois = Decimal(item.quantidade)
    return ({'quantidade': str(q) if q is not None else None},
            {'quantidade': str(depois) if depois is not None else None})


def aplicar(item, usuario):
    with transaction.atomic():
        item = AlteracaoItem.objects.select_for_update().get(pk=item.pk)
        if item.status != AlteracaoItem.PROPOSTA:
            raise ValidationError(f'Esta determinação já está {item.get_status_display().lower()}.')
        motivo = f'{item.get_tipo_display()}: {item.texto} ({item.alteracao.fonte})'[:250]
        if item.tipo != AlteracaoItem.OBSERVAR:
            entrega = _entrega(item)
            if entrega and entrega.recibos.filter(status=Recibo.EMITIDO).exists():
                raise ValidationError(f'{entrega}: tem recibo emitido. Anule o recibo antes de aplicar a alteração.')
            if item.tipo == AlteracaoItem.CANCELAR_ESCOLA:
                if entrega is None:
                    raise ValidationError(f'{item.escola} não tem entrega em {item.alteracao.data:%d/%m/%Y}.')
                entrega.status, entrega.motivo = Entrega.CANCELADA, motivo
                entrega._change_reason, entrega._history_user = motivo[:100], usuario
                entrega.save()
            else:
                atual = entrega.itens.filter(produto=item.produto).first() if entrega else None
                if atual is None and item.tipo != AlteracaoItem.FIXAR:
                    raise ValidationError(f'{item.escola} não tem {item.produto} em {item.alteracao.data:%d/%m/%Y}: '
                                          'nada a cancelar ou reduzir (confira o documento).')
                if atual is None:   # fixar uma quantidade que a planilha não tinha
                    if entrega is None:
                        vinculo = VinculoModalidade.objects.filter(escola=item.escola, modalidade=item.modalidade).first()
                        if vinculo is None:
                            raise ValidationError(f'{item.escola} não tem vínculo com {item.modalidade}.')
                        entrega = Entrega.objects.create(
                            rede=item.alteracao.rede, data=item.alteracao.data, escola=item.escola,
                            modalidade=item.modalidade, rota=vinculo.rota or item.escola.rota_padrao, motivo=motivo)
                    atual = ItemEntrega(entrega=entrega, produto=item.produto, quantidade_original=Decimal('0'),
                                        fonte=f'{item.alteracao.nome_original} (lançado à mão)'[:200])
                _, depois = previa(item)
                atual.quantidade = Decimal(depois['quantidade'])
                atual.motivo = motivo
                atual._change_reason, atual._history_user = motivo[:100], usuario
                atual.save()
        item.antes = item.antes or {}
        item.status, item.decidido_por, item.decidido_em = AlteracaoItem.APLICADA, usuario, timezone.now()
        item._change_reason, item._history_user = 'aplicada', usuario
        item.save()
    return item


def descartar(item, usuario):
    with transaction.atomic():
        item = AlteracaoItem.objects.select_for_update().get(pk=item.pk)
        if item.status != AlteracaoItem.PROPOSTA:
            raise ValidationError('Só uma proposta ainda não aplicada pode ser descartada.')
        item.status, item.decidido_por, item.decidido_em = AlteracaoItem.DESCARTADA, usuario, timezone.now()
        item._change_reason, item._history_user = 'descartada', usuario
        item.save()
    return item
