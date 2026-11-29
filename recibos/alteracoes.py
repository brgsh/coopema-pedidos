"""
Alterações da semana enviadas pela SMED em documento (Word): o documento é guardado como veio (com hash) e cada
determinação vira PROPOSTA, com o trecho do documento: lançada à mão ou lida pelo assistente local
(recibos/assistente.py, sem OCR). Nada muda na programação até alguém aplicar; proposta não aplicada pode ser
descartada sem efeito. Entrega com recibo emitido não muda (anule o recibo antes). A determinação vale para as
entregas da escola na semana (segunda a domingo) ou no período "até", não só no dia do documento.
"""

import hashlib
from datetime import timedelta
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


COM_PRODUTO = (AlteracaoItem.CANCELAR_PRODUTO, AlteracaoItem.FIXAR, AlteracaoItem.AUMENTAR, AlteracaoItem.DIMINUIR)
COM_QUANTIDADE = (AlteracaoItem.FIXAR, AlteracaoItem.AUMENTAR, AlteracaoItem.DIMINUIR)


def validar(item):
    """Regras de cada tipo (as mesmas para o lançamento à mão e para a proposta do assistente)."""
    if item.tipo not in dict(AlteracaoItem.TIPOS):
        raise ValidationError('Tipo de determinação inválido.')
    if len((item.texto or '').strip()) < 5:
        raise ValidationError('Copie o trecho do documento que manda fazer isto.')
    if item.escola_id and item.escola.rede_id != item.alteracao.rede_id:
        raise ValidationError('A escola é de outra rede.')
    if item.tipo in COM_PRODUTO and item.produto_id is None:
        raise ValidationError('Informe o produto.')
    if item.tipo == AlteracaoItem.REDUZIR and (item.fator is None or not (Decimal('0') < Decimal(item.fator) < Decimal('1'))):
        raise ValidationError('Reduzir: informe o fator entre 0 e 1 (ex.: 0,5 = metade).')
    if item.tipo in COM_QUANTIDADE and (item.quantidade is None or Decimal(item.quantidade) <= 0):
        raise ValidationError(f'{item.get_tipo_display().split(" (")[0]}: informe a quantidade (maior que zero).')
    if item.ate and item.ate < (item.semana or item.alteracao.data):
        raise ValidationError('"Até a semana de" não pode ser antes da semana.')


def propor(alteracao, usuario, *, tipo, escola, texto, modalidade=None, produto=None, fator=None, quantidade=None,
           semana=None, ate=None):
    if escola is None:
        raise ValidationError('Informe a escola.')
    item = AlteracaoItem(alteracao=alteracao, tipo=tipo, escola=escola, produto=produto, fator=fator,
                         quantidade=quantidade, semana=semana, ate=ate, texto=(texto or '').strip()[:300],
                         criado_por=usuario)
    validar(item)
    item.modalidade = None if tipo == AlteracaoItem.OBSERVAR and modalidade is None else _modalidade(escola, modalidade)
    item.antes, item.depois = previa(item)
    item.save()
    return item


@transaction.atomic
def corrigir_produto(item, produto, usuario):
    """
    A pessoa escolhe o produto certo numa proposta do assistente. O nome como veio escrito fica confirmado para a
    rede (vale nas próximas leituras e planilhas). Se faltava o produto, volta ao tipo que o documento pedia.
    """
    from . import smed_servicos as ss
    if item.status != AlteracaoItem.PROPOSTA:
        raise ValidationError('Só dá para corrigir uma proposta ainda não aplicada.')
    if item.produto_lido:
        ss.confirmar_produto(item.alteracao.rede, item.produto_lido, produto, usuario, trocar=True)
    if item.escola_id is None:
        item.avisos = list(item.avisos or []) + [f'Nome "{item.produto_lido}" confirmado como {produto}. '
                                                 'Ordem sem escola: lance à mão.']
        item.save(update_fields=['avisos'])
        return item
    p = item.pretendido or {}
    if item.tipo == AlteracaoItem.OBSERVAR and p.get('tipo'):
        item.tipo = p['tipo']
        item.quantidade = Decimal(p['quantidade']) if p.get('quantidade') else None
        item.fator = Decimal(p['fator']) if p.get('fator') else None
    item.produto = produto
    validar(item)
    if item.modalidade_id is None:
        item.modalidade = _modalidade(item.escola, None)
    item.antes, item.depois = previa(item)
    item.avisos = [a for a in (item.avisos or []) if 'produto' not in a.lower() and 'Não deu para montar' not in a] + [
        f'Produto corrigido para {produto} por {usuario.get_full_name() or usuario.username}.']
    item._change_reason, item._history_user = 'produto corrigido', usuario
    item.save()
    return item


def intervalo(item):
    """Datas de entrega alcançadas: da semana (segunda) até o domingo da última semana."""
    inicio = item.semana or item.alteracao.data
    return inicio, (item.ate or inicio) + timedelta(days=6)


def entregas(item):
    """Entregas da escola no intervalo (na modalidade, quando informada), da primeira data para a última."""
    if item.escola_id is None:
        return Entrega.objects.none()
    filtro = {'rede': item.alteracao.rede, 'escola': item.escola, 'data__range': intervalo(item)}
    if item.modalidade_id:
        filtro['modalidade'] = item.modalidade
    return Entrega.objects.filter(**filtro).order_by('data', 'pk')


def _entrega(item):
    return entregas(item).first()


def _novo_valor(item, q):
    """Quantidade depois da determinação, para um produto com quantidade atual q (None = não programado)."""
    t = item.tipo
    if t == AlteracaoItem.CANCELAR_PRODUTO:
        return Decimal('0')
    if t == AlteracaoItem.REDUZIR:
        return None if q is None else (q * Decimal(item.fator)).quantize(Decimal('0.001'), ROUND_HALF_UP)
    if t == AlteracaoItem.FIXAR:
        return Decimal(item.quantidade)
    if t == AlteracaoItem.AUMENTAR:
        return (q or Decimal('0')) + Decimal(item.quantidade)
    if t == AlteracaoItem.DIMINUIR:
        return None if q is None else max(Decimal('0'), q - Decimal(item.quantidade))
    return q


def _alvos(item):
    """[(entrega, ItemEntrega|None)] que a determinação muda. Produto não programado: (primeira entrega, None)."""
    lista = list(entregas(item).prefetch_related('itens__produto'))
    if item.produto_id is None:  # reduzir todos os produtos da escola
        return [(e, i) for e in lista for i in e.itens.all()]
    achados = [(e, i) for e in lista for i in e.itens.all() if i.produto_id == item.produto_id]
    return achados or [(lista[0] if lista else None, None)]


def previa(item):
    """(antes, depois) da determinação sobre a programação atual. Só lê."""
    if item.tipo == AlteracaoItem.OBSERVAR or item.escola_id is None:
        return {}, {}
    if item.tipo == AlteracaoItem.CANCELAR_ESCOLA:
        lista = list(entregas(item).prefetch_related('itens__produto'))
        if len(lista) <= 1:
            entrega = lista[0] if lista else None
            antes = {i.produto.nome: str(i.quantidade) for i in entrega.itens.all()} if entrega else {}
            return {'status': entrega.status if entrega else 'sem entrega', 'itens': antes}, {'status': Entrega.CANCELADA}
        return ({'entregas': {f'{e.data:%d/%m} {e.modalidade}': e.status for e in lista}},
                {'entregas': {f'{e.data:%d/%m} {e.modalidade}': Entrega.CANCELADA for e in lista}})
    alvos = _alvos(item)
    if item.produto_id is not None and len(alvos) == 1:
        q = alvos[0][1].quantidade if alvos[0][1] else None
        depois = _novo_valor(item, q)
        return ({'quantidade': str(q) if q is not None else None},
                {'quantidade': str(depois) if depois is not None else None})
    antes, depois = {}, {}
    for e, i in alvos:
        if i is None:
            continue
        chave = f'{e.data:%d/%m} {i.produto.nome}'
        antes[chave], depois[chave] = str(i.quantidade), str(_novo_valor(item, i.quantidade))
    return {'itens': antes}, {'itens': depois}


def aplicar(item, usuario):
    with transaction.atomic():
        item = AlteracaoItem.objects.select_for_update().get(pk=item.pk)
        if item.status != AlteracaoItem.PROPOSTA:
            raise ValidationError(f'Esta determinação já está {item.get_status_display().lower()}.')
        if item.escola_id is None and item.tipo != AlteracaoItem.OBSERVAR:
            raise ValidationError('O assistente não identificou a escola desta proposta: descarte e lance corrigida.')
        validar(item)
        motivo = f'{item.get_tipo_display().split(" (")[0]}: {item.texto} ({item.alteracao.fonte})'[:250]
        inicio, fim = intervalo(item)
        if item.tipo != AlteracaoItem.OBSERVAR:
            for entrega in entregas(item):
                if entrega.recibos.filter(status=Recibo.EMITIDO).exists():
                    raise ValidationError(f'{entrega}: tem recibo emitido. Anule o recibo antes de aplicar a alteração.')
            if item.tipo == AlteracaoItem.CANCELAR_ESCOLA:
                lista = list(entregas(item))
                if not lista:
                    raise ValidationError(f'{item.escola} não tem entrega na semana de {inicio:%d/%m/%Y}.')
                for entrega in lista:
                    entrega.status, entrega.motivo = Entrega.CANCELADA, motivo
                    entrega._change_reason, entrega._history_user = motivo[:100], usuario
                    entrega.save()
            else:
                for entrega, atual in _alvos(item):
                    if atual is None and item.tipo not in (AlteracaoItem.FIXAR, AlteracaoItem.AUMENTAR):
                        alvo = item.produto or 'produtos'
                        raise ValidationError(f'{item.escola} não tem {alvo} na semana de {inicio:%d/%m/%Y}: '
                                              'nada a cancelar ou reduzir (confira o documento).')
                    if atual is None:   # entregar/aumentar um produto que a planilha não tinha: acrescenta
                        if entrega is None:
                            modalidade = item.modalidade or _modalidade(item.escola, None)
                            vinculo = VinculoModalidade.objects.filter(escola=item.escola, modalidade=modalidade).first()
                            if vinculo is None:
                                raise ValidationError(f'{item.escola} não tem vínculo com {modalidade}.')
                            entrega = Entrega.objects.create(
                                rede=item.alteracao.rede, data=inicio, escola=item.escola, modalidade=modalidade,
                                rota=vinculo.rota or item.escola.rota_padrao, motivo=motivo)
                        atual = ItemEntrega(entrega=entrega, produto=item.produto, quantidade_original=Decimal('0'),
                                            fonte=f'{item.alteracao.nome_original} (alteração da semana)'[:200])
                        atual.quantidade = None
                    atual.quantidade = _novo_valor(item, atual.quantidade)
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
