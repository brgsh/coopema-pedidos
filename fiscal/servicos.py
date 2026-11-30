"""Gerar a nota a partir do que já está no sistema: pedido de um colégio (saída) ou entregas de um cooperado (entrada)."""

import re
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction

from fornecimentos.models import Fornecimento

from .models import ENTRADA, SAIDA, Configuracao, ItemNota, Nota, RegraFiscal

ATIVAS = (Nota.RASCUNHO, Nota.PRONTA, Nota.AUTORIZADA, Nota.REJEITADA)


def pendente():
    """A nota em rascunho, assinada sem transmitir ou rejeitada (só pode haver uma de cada vez)."""
    return Nota.objects.filter(status__in=Nota.PENDENTES).order_by('criado_em').first()


def exigir_nenhuma_pendente():
    nota = pendente()
    if nota:
        raise ValidationError(f'Termine ou exclua a nota pendente antes de começar outra: {nota} '
                              f'({nota.get_status_display().lower()}).')


def nova(*, regra, participante, usuario, **extra):
    exigir_nenhuma_pendente()
    return Nota.objects.create(tipo=regra.tipo, regra=regra, participante=participante,
                               ambiente=Configuracao.atual().ambiente, criado_por=usuario, **extra)


@transaction.atomic
def excluir(nota):
    """Apaga nota que nunca chegou à SEFAZ. Se era a última numerada, o número volta; senão, fica para inutilizar."""
    if not nota.excluivel():
        raise ValidationError('Esta nota já foi à SEFAZ e não pode ser excluída (consulte, cancele ou inutilize).')
    aviso = ''
    if nota.numero:
        cfg = Configuracao.objects.select_for_update().get(pk=1)
        if cfg.serie == nota.serie and cfg.proximo_numero == nota.numero + 1 and nota.ambiente == cfg.ambiente:
            cfg.proximo_numero = nota.numero
            cfg.save()
        else:
            aviso = f'O número {nota.numero} ficou sem nota: inutilize-o na SEFAZ (Cadastros → Inutilização).'
    nota.delete()
    return aviso


def regra_de_devolucao(original):
    """A operação de devolução do tipo contrário, de preferência a que cita a operação original."""
    candidatas = list(RegraFiscal.objects.filter(ativa=True, finalidade=4, tipo=1 - original.tipo))
    palavras = {p for p in original.regra.natureza.upper().replace('(', ' ').replace(')', ' ').split() if len(p) > 3}
    candidatas.sort(key=lambda r: -len(palavras & set(r.natureza.upper().replace('(', ' ').replace(')', ' ').split())))
    return candidatas[0] if candidatas else None


@transaction.atomic
def devolucao(original, usuario, regra=None):
    """Nota de devolução de uma nota autorizada: tipo contrário, mesmo destinatário, mesmos itens, referência à original."""
    if original.status != Nota.AUTORIZADA:
        raise ValidationError('Só se devolve nota autorizada (e não cancelada).')
    regra = regra or regra_de_devolucao(original)
    if regra is None:
        raise ValidationError('Não há operação de devolução cadastrada para este tipo de nota (Cadastros → Regras fiscais, '
                              'finalidade "Devolução de mercadoria").')
    nota = nova(regra=regra, participante=original.participante, usuario=usuario, referencias=original.chave,
                informacoes=f'Devolução da NF-e {original.numero} de {original.emissao:%d/%m/%Y}.')
    for item in original.itens.all():
        ItemNota.objects.create(nota=nota, produto=item.produto, codigo=item.codigo, ncm=item.ncm, unidade=item.unidade,
                                descricao=item.descricao, quantidade=item.quantidade, valor_unitario=item.valor_unitario)
    return nota


def _participante(dono, rotulo):
    participante = getattr(dono, 'fiscal', None)
    if participante is None:
        raise ValidationError(f'Cadastre o endereço fiscal de {dono} ({rotulo}) em Notas fiscais → Destinatários.')
    return participante


def itens_entregues(pedido):
    """
    [(produto, quantidade para a nota, preço, quantidade pedida)]. Se o entregador confirmou a entrega, vale o que
    ele confirmou (inclusive zero, que sai da nota); senão, o pedido.
    """
    from decimal import Decimal as _D
    registro = getattr(pedido, 'entrega_registrada', None)
    entregues = {}
    if registro is not None and registro.status != 'pendente' and not registro.aplicada_em:
        entregues = {int(i['produto_id']): _D(i['entregue']) for i in registro.itens}
    return [(i.produto, entregues.get(i.produto_id, i.quantidade), i.preco, i.quantidade)
            for i in pedido.itens.select_related('produto')]


def diferencas_de_entrega(pedidos):
    """Textos das diferenças entre o pedido e o confirmado na entrega (para avisar na tela)."""
    saida = []
    for p in pedidos:
        for produto, q, _, pedida in itens_entregues(p):
            if q != pedida:
                saida.append(f'{p.data_entrega:%d/%m} {produto}: pedido {pedida:g}, entregue {q:g}')
    return saida


def tem_nota(pedido):
    """O pedido está numa NF-e ativa (só dele ou juntado com outros)."""
    return (pedido.notas_emitidas.filter(status__in=ATIVAS).exists()
            or pedido.notas_agrupadas.filter(status__in=ATIVAS).exists())


def pedidos_sem_nota(cliente=None):
    from pedidos.models import Pedido
    qs = (Pedido.objects.filter(status=Pedido.ATIVO).exclude(notas_emitidas__status__in=ATIVAS)
          .exclude(notas_agrupadas__status__in=ATIVAS))
    return qs.filter(cliente=cliente) if cliente is not None else qs


def notas_do_pedido(pedido, status=None):
    """NF-e em que o pedido está, sozinho ou juntado."""
    from django.db.models import Q
    qs = Nota.objects.filter(Q(pedido=pedido) | Q(pedidos=pedido)).distinct()
    return qs.filter(status__in=status) if status else qs


@transaction.atomic
def nota_dos_pedidos(pedidos, regra, usuario):
    """
    UMA nota de venda para várias entregas da mesma escola: itens somados por produto e preço; nas informações, os
    pedidos com a data de entrega e a AF de cada um. Pedido já em nota ativa não entra.
    """
    from pedidos.models import Pedido
    if regra.tipo != SAIDA:
        raise ValidationError('Escolha uma regra de saída (venda).')
    pedidos = sorted(pedidos, key=lambda p: (p.data_entrega, p.pk))
    if not pedidos:
        raise ValidationError('Escolha ao menos um pedido.')
    clientes = {p.cliente_id for p in pedidos}
    if len(clientes) != 1:
        raise ValidationError('Só dá para juntar pedidos da mesma escola.')
    for p in pedidos:
        if p.status != Pedido.ATIVO:
            raise ValidationError(f'O pedido {p.pk} está cancelado.')
        if tem_nota(p):
            raise ValidationError(f'O pedido {p.pk} (entrega {p.data_entrega:%d/%m/%Y}) já tem nota.')
    somas = {}
    for p in pedidos:
        for produto, quantidade, preco, _ in itens_entregues(p):
            chave = (produto.pk, preco)
            somas.setdefault(chave, [produto, 0])[1] += quantidade
    if not somas:
        raise ValidationError('Os pedidos não têm itens.')
    partes = [f'{p.pk} (entrega {p.data_entrega:%d/%m/%Y}' + (f', AF {p.af_numero}' if p.af_numero else '') + ')'
              for p in pedidos]
    texto = ('Pedido ' if len(pedidos) == 1 else 'Pedidos ') + '; '.join(partes) + '.'
    nota = nova(regra=regra, participante=_participante(pedidos[0].cliente, 'comprador'), usuario=usuario,
                pedido=pedidos[0] if len(pedidos) == 1 else None, entrega_em=pedidos[-1].data_entrega,
                informacoes=texto[:5000])
    for (_, preco), (produto, quantidade) in sorted(somas.items(), key=lambda kv: kv[1][0].nome):
        if quantidade:
            ItemNota.objects.create(nota=nota, produto=produto, quantidade=quantidade, valor_unitario=preco)
    nota.pedidos.set(pedidos)
    return nota


@transaction.atomic
def nota_do_pedido(pedido, regra, usuario):
    if regra.tipo != SAIDA:
        raise ValidationError('Escolha uma regra de saída (venda).')
    if pedido.status == 'cancelado':
        raise ValidationError('O pedido está cancelado.')
    if tem_nota(pedido):
        raise ValidationError('Este pedido já tem nota emitida ou em preparação.')
    itens = [i for i in itens_entregues(pedido) if i[1] > 0]
    if not itens:
        raise ValidationError('O pedido não tem itens (ou nada foi entregue).')
    nota = nova(
        regra=regra, participante=_participante(pedido.cliente, 'comprador'), pedido=pedido, usuario=usuario,
        informacoes=f'Pedido {pedido.pk}' + (f', AF {pedido.af_numero}' if pedido.af_numero else '') +
                    f', entrega em {pedido.data_entrega:%d/%m/%Y}.')
    for produto, quantidade, preco, _ in itens:
        ItemNota.objects.create(nota=nota, produto=produto, quantidade=quantidade, valor_unitario=preco)
    return nota


@transaction.atomic
def nota_de_entrada(cooperado, fornecimentos, regra, usuario):
    """Uma nota com as entregas conferidas do cooperado; referencia as notas de produtor que ele anexou."""
    if regra.tipo != ENTRADA:
        raise ValidationError('Escolha uma regra de entrada.')
    fornecimentos = list(fornecimentos)
    if not fornecimentos:
        raise ValidationError('Escolha ao menos uma entrega.')
    for f in fornecimentos:
        if f.cooperado_id != cooperado.pk:
            raise ValidationError('Todas as entregas precisam ser do mesmo cooperado.')
        if f.status != Fornecimento.CONFERIDO:
            raise ValidationError(f'A entrega de {f.produto} em {f.data_entrega:%d/%m/%Y} ainda não foi conferida.')
        if f.itens_de_nota.filter(nota__status__in=ATIVAS).exists():
            raise ValidationError(f'A entrega de {f.produto} em {f.data_entrega:%d/%m/%Y} já está em outra nota.')
    chaves = sorted({n.chave for f in fornecimentos for n in f.notas.all() if len(n.chave or '') == 44})
    participante = _participante(cooperado, 'cooperado')
    nota = nova(regra=regra, participante=participante, usuario=usuario, referencias='\n'.join(chaves))
    from fornecimentos.models import NotaFiscal
    taloes = {n.pk: n for f in fornecimentos for n in f.notas.all()
              if len(n.chave or '') != 44 and n.status == NotaFiscal.APROVADA}
    for n in taloes.values():
        _referenciar_talao(nota, participante, n)
    for f in sorted(fornecimentos, key=lambda f: (f.data_entrega, f.pk)):
        ItemNota.objects.create(nota=nota, produto=f.produto, quantidade=f.quantidade_aceita, valor_unitario=f.preco,
                                fornecimento=f)
    return nota


def _numero(texto):
    try:
        return int(str(texto or '0').strip() or 0)
    except ValueError:
        return None


def notas_do_produtor_sem_contranota(cooperado):
    """Notas que o produtor anexou, aprovadas na conferência, que ainda não estão numa contranota ativa."""
    from fornecimentos.models import NotaFiscal
    usadas_chave, usadas_talao = set(), set()
    for n in Nota.objects.filter(tipo=ENTRADA, status__in=ATIVAS, participante__cooperado=cooperado):
        usadas_chave |= set(n.lista_de_referencias())
        usadas_talao |= {(r.numero, r.serie) for r in n.referencias_produtor.all()}
    notas = (NotaFiscal.objects.filter(cooperado=cooperado, status=NotaFiscal.APROVADA)
             .prefetch_related('fornecimentos__produto').order_by('emissao', 'pk'))
    livres = []
    for n in notas:
        if len(n.chave or '') == 44:
            if n.chave not in usadas_chave:
                livres.append(n)
        elif (_numero(n.numero), _numero(n.serie)) not in usadas_talao:
            livres.append(n)
    return livres


def _referenciar_talao(nota, participante, nf_produtor):
    """Nota de talão (sem chave) do produtor vira refNFP: CPF e IE do cadastro fiscal, série e número da nota."""
    from .models import ReferenciaProdutor
    if not participante.ie:
        raise ValidationError(f'{participante.nome} sem inscrição estadual no cadastro fiscal: a nota de produtor '
                              f'{nf_produtor} precisa dela para ser referenciada.')
    try:
        numero, serie = int(str(nf_produtor.numero).strip()), int(str(nf_produtor.serie or '0').strip() or 0)
    except (ValueError, TypeError):
        raise ValidationError(f'Nota do produtor {nf_produtor}: número e série precisam ser só números.')
    ReferenciaProdutor.objects.create(nota=nota, uf='RS', emissao=nf_produtor.emissao, cpf=participante.documento[-11:],
                                      ie=participante.ie, modelo='04', serie=serie, numero=numero)


@transaction.atomic
def contranota_das_notas(cooperado, notas_produtor, regra, usuario):
    """
    UMA nota de entrada (contranota) para várias notas do mesmo produtor: os itens são as entregas conferidas ligadas
    a essas notas; cada nota entra como referência (chave de 44 números → NF-e; talão → nota de produtor modelo 04).
    Devolve (nota, avisos).
    """
    if regra.tipo != ENTRADA:
        raise ValidationError('Escolha uma regra de entrada.')
    notas_produtor = list(notas_produtor)
    if not notas_produtor:
        raise ValidationError('Escolha ao menos uma nota do produtor.')
    disponiveis = {n.pk for n in notas_do_produtor_sem_contranota(cooperado)}
    for n in notas_produtor:
        if n.cooperado_id != cooperado.pk:
            raise ValidationError('Todas as notas precisam ser do mesmo produtor.')
        if n.pk not in disponiveis:
            raise ValidationError(f'A nota {n} não está aprovada ou já está em outra contranota.')
    entregas, sem_entrega = {}, []
    for n in notas_produtor:
        ligadas = list(n.fornecimentos.all())
        if not ligadas:
            sem_entrega.append(str(n))
        for f in ligadas:
            entregas[f.pk] = f
    if sem_entrega:
        raise ValidationError(f'Nota(s) sem entrega ligada: {", ".join(sem_entrega)}. Ligue a nota às entregas '
                              '(Fornecimentos → notas do produtor) antes.')
    for f in entregas.values():
        if f.status != Fornecimento.CONFERIDO:
            raise ValidationError(f'A entrega de {f.produto} em {f.data_entrega:%d/%m/%Y} ainda não foi conferida.')
        if f.itens_de_nota.filter(nota__status__in=ATIVAS).exists():
            raise ValidationError(f'A entrega de {f.produto} em {f.data_entrega:%d/%m/%Y} já está em outra nota.')
    participante = _participante(cooperado, 'cooperado')
    chaves = sorted({n.chave for n in notas_produtor if len(n.chave or '') == 44})
    nota = nova(regra=regra, participante=participante, usuario=usuario, referencias='\n'.join(chaves),
                informacoes='Contranota das notas do produtor: ' + ', '.join(str(n) for n in notas_produtor) + '.')
    for n in notas_produtor:
        if len(n.chave or '') != 44:
            _referenciar_talao(nota, participante, n)
    total = Decimal('0')
    for f in sorted(entregas.values(), key=lambda f: (f.data_entrega, f.pk)):
        ItemNota.objects.create(nota=nota, produto=f.produto, quantidade=f.quantidade_aceita, valor_unitario=f.preco,
                                fornecimento=f)
        total += (f.quantidade_aceita or 0) * f.preco
    avisos = []
    soma_notas = sum((n.valor for n in notas_produtor), Decimal('0'))
    if abs(soma_notas - total) > Decimal('0.05'):
        avisos.append(f'As notas do produtor somam R$ {soma_notas:.2f} e as entregas conferidas R$ {total:.2f}: '
                      'confira antes de assinar.')
    return nota, avisos


def entregas_sem_nota(cooperado):
    return (Fornecimento.objects.filter(cooperado=cooperado, status=Fornecimento.CONFERIDO)
            .exclude(itens_de_nota__nota__status__in=ATIVAS).select_related('produto', 'programa')
            .order_by('data_entrega'))


def entregas_do_empenho(empenho, inicio, fim):
    """Entregas dos cooperados no programa do comprador, no período, recebidas e ainda sem nota de venda."""
    return (Fornecimento.objects.filter(programa=empenho.comprador.programa, data_entrega__range=(inicio, fim),
                                        status__in=(Fornecimento.ENTREGUE, Fornecimento.CONFERIDO))
            .exclude(notas_de_venda__status__in=ATIVAS).select_related('produto', 'cooperado', 'unidade')
            .order_by('data_entrega', 'produto__nome', 'cooperado__nome'))


@transaction.atomic
def nota_do_empenho(empenho, regra, usuario, entregas, *, entrega_em=None, programa=None, recibos=''):
    """Nota de venda do empenho: soma as entregas por produto e preço e guarda quais foram (para listar os produtores)."""
    if regra.tipo != SAIDA:
        raise ValidationError('Escolha uma operação de saída (venda).')
    entregas = list(entregas)
    if not entregas:
        raise ValidationError('Escolha ao menos uma entrega.')
    nota = nova(regra=regra, participante=_participante(empenho.comprador, 'comprador'), usuario=usuario,
                empenho=empenho, empenho_numero=empenho.numero, programa_entrega=programa, recibos=recibos,
                entrega_em=entrega_em or max(f.data_entrega for f in entregas))
    somas = {}
    for f in entregas:
        quantidade = f.quantidade_aceita if f.quantidade_aceita is not None else (f.quantidade_entregue or 0)
        chave = (f.produto_id, f.preco)
        somas.setdefault(chave, [f.produto, 0])[1] += quantidade
    for (_, preco), (produto, quantidade) in sorted(somas.items(), key=lambda kv: kv[1][0].nome):
        if quantidade:
            ItemNota.objects.create(nota=nota, produto=produto, quantidade=quantidade, valor_unitario=preco)
    nota.fornecimentos.set(entregas)
    return nota


# ─── Nota da SMED a partir dos recibos ───────────────────────────────────────

def recibos_em_notas(rede):
    """Números dos recibos da rede já listados numa NF-e ativa (em preparação ou autorizada) para o comprador."""
    if not rede.comprador_id:
        return set()
    numeros = set()
    for texto in Nota.objects.filter(participante__comprador_id=rede.comprador_id, status__in=ATIVAS,
                                     tipo=SAIDA).values_list('recibos', flat=True):
        numeros |= {int(n) for n in re.findall(r'\d+', texto or '')}
    return numeros


def recibos_sem_nota(rede, modalidade, inicio, fim):
    """
    Recibos emitidos da modalidade no período ainda sem nota: a data não tem NF em "Empenhos e NFs da semana" e o
    número não está em nenhuma NF-e ativa do comprador.
    """
    from recibos.models import DocumentosSemana, Recibo
    com_nota = {d.data for d in DocumentosSemana.objects.filter(rede=rede, modalidade=modalidade,
                                                                  data__range=(inicio, fim)) if (d.notas or '').strip()}
    recibos = (Recibo.objects.filter(rede=rede, modalidade=modalidade, status=Recibo.EMITIDO, data__range=(inicio, fim))
               .select_related('entrega', 'escola').order_by('data', 'numero'))
    ja = recibos_em_notas(rede)
    return [r for r in recibos if r.data not in com_nota and r.numero not in ja]


def itens_dos_recibos(rede, recibos):
    """{(produto, preço): quantidade} das entregas dos recibos, pelo preço vigente da rede; e os produtos sem preço."""
    from recibos.servicos import preco_vigente
    somas, sem_preco = {}, set()
    for r in recibos:
        for i in r.entrega.itens.filter(quantidade__gt=0).select_related('produto'):
            preco = preco_vigente(rede, i.produto, r.data, r.modalidade)
            if preco is None:
                sem_preco.add(i.produto.nome)
                continue
            chave = (i.produto, preco.preco)
            somas[chave] = somas.get(chave, 0) + i.quantidade
    return somas, sorted(sem_preco)


@transaction.atomic
def nota_da_smed(rede, modalidade, regra, usuario, recibos):
    """
    Rascunho da NF-e de venda da SMED: soma as entregas dos recibos por produto e preço, com os números dos recibos,
    o programa da modalidade e os empenhos informados na semana. A pessoa confere e prepara como qualquer nota.
    """
    from recibos.models import DocumentosSemana
    if regra.tipo != SAIDA:
        raise ValidationError('Escolha uma operação de saída (venda).')
    recibos = list(recibos)
    if not recibos:
        raise ValidationError('Escolha ao menos um recibo.')
    if any(r.rede_id != rede.pk or r.modalidade_id != modalidade.pk for r in recibos):
        raise ValidationError('Os recibos precisam ser da mesma rede e modalidade.')
    if not rede.comprador_id:
        raise ValidationError(f'A rede {rede} não tem comprador vinculado (Recibos → configuração).')
    repetidos = sorted(r.numero for r in recibos if r.numero in recibos_em_notas(rede))
    if repetidos:
        raise ValidationError(f'Recibo(s) já em outra NF-e: {", ".join(map(str, repetidos))}.')
    somas, sem_preco = itens_dos_recibos(rede, recibos)
    if sem_preco:
        raise ValidationError(f'Sem preço vigente na rede para: {", ".join(sem_preco)}. Cadastre o preço antes.')
    datas = sorted({r.data for r in recibos})
    empenhos = []
    for d in DocumentosSemana.objects.filter(rede=rede, modalidade=modalidade, data__in=datas):
        empenhos += [e for e in re.split(r'[;,\s]+', d.empenhos or '') if e and e not in empenhos]
    nota = nova(regra=regra, participante=_participante(rede.comprador, 'comprador'), usuario=usuario,
                empenho_numero='; '.join(empenhos)[:50], programa_entrega=modalidade.programa_entrega,
                recibos=' '.join(str(r.numero) for r in recibos), entrega_em=datas[-1],
                informacoes=f'{modalidade} — entregas de {datas[0]:%d/%m/%Y}'
                            + (f' a {datas[-1]:%d/%m/%Y}' if len(datas) > 1 else '') + '.')
    for (produto, preco), quantidade in sorted(somas.items(), key=lambda kv: kv[0][0].nome):
        if quantidade:
            ItemNota.objects.create(nota=nota, produto=produto, quantidade=quantidade, valor_unitario=preco)
    return nota
