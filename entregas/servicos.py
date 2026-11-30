"""Regras das entregas do Estado. As telas só chamam daqui; tudo grava histórico."""
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from pedidos.models import Cliente, ItemPedido, Pedido

from . import qr
from .models import EntregaEscola, Entregador, Ocorrencia, PagamentoEntregador, Parada, Rota, Viagem

ZERO = Decimal('0')


def _dec(valor):
    try:
        d = Decimal(str(valor).replace(',', '.'))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return d if d >= 0 else None


# ─── Rotas ───────────────────────────────────────────────────────────────────

@transaction.atomic
def incluir_escola(rota, cliente, usuario):
    if Parada.objects.filter(cliente=cliente).exclude(rota=rota).exists():
        raise ValidationError(f'{cliente} já está em outra rota ({cliente.parada_entrega.rota}). Tire de lá antes.')
    ultima = rota.paradas.order_by('-ordem').first()
    p, _ = Parada.objects.get_or_create(rota=rota, cliente=cliente,
                                        defaults={'ordem': (ultima.ordem + 1) if ultima else 1})
    return p


@transaction.atomic
def mover(parada, delta):
    paradas = list(parada.rota.paradas.order_by('ordem', 'pk'))
    i = [p.pk for p in paradas].index(parada.pk)
    j = max(0, min(len(paradas) - 1, i + delta))
    paradas.insert(j, paradas.pop(i))
    for n, p in enumerate(paradas, 1):
        if p.ordem != n:
            p.ordem = n
            p.save(update_fields=['ordem'])


def renumerar(rota):
    for n, p in enumerate(rota.paradas.order_by('ordem', 'pk'), 1):
        if p.ordem != n:
            p.ordem = n
            p.save(update_fields=['ordem'])


# ─── Viagens ─────────────────────────────────────────────────────────────────

def pedidos_da_rota(rota, data):
    """Pedidos ativos das escolas da rota para a data, na ordem da rota (escola sem pedido fica de fora)."""
    ordem = {p.cliente_id: p.ordem for p in rota.paradas.all()}
    pedidos = (Pedido.objects.filter(cliente_id__in=ordem, data_entrega=data, status=Pedido.ATIVO)
               .select_related('cliente'))
    return sorted(pedidos, key=lambda p: (ordem[p.cliente_id], p.cliente.nome))


@transaction.atomic
def abrir_viagem(rota, data):
    """A viagem da rota na data, com as escolas que têm pedido. Pode ser chamada de novo: acrescenta pedido novo e
    tira pendente cujo pedido foi cancelado. Entrega já confirmada não muda."""
    viagem, criada = Viagem.objects.select_for_update().get_or_create(
        rota=rota, data=data, defaults={'entregador': rota.entregador, 'valor_frete': rota.valor_frete})
    if viagem.status == Viagem.ABERTA and viagem.entregador_id != rota.entregador_id:
        viagem.entregador = rota.entregador
        viagem.valor_frete = rota.valor_frete
        viagem.save()
    pedidos = pedidos_da_rota(rota, data)
    ids = {p.pk for p in pedidos}
    for e in viagem.entregas.filter(status=EntregaEscola.PENDENTE).exclude(pedido_id__in=ids):
        e.delete()
    existentes = {e.pedido_id: e for e in viagem.entregas.all()}
    for n, p in enumerate(pedidos, 1):
        e = existentes.get(p.pk)
        if e is None:
            if EntregaEscola.objects.filter(pedido=p).exists():
                continue  # pedido já está em outra viagem (escola mudou de rota depois)
            EntregaEscola.objects.create(viagem=viagem, pedido=p, ordem=n)
        elif e.status == EntregaEscola.PENDENTE and e.ordem != n:
            e.ordem = n
            e.save(update_fields=['ordem'])
    return viagem


def datas_em_aberto(hoje=None, antes=3, depois=7):
    hoje = hoje or timezone.localdate()
    return sorted(set(Pedido.objects.filter(status=Pedido.ATIVO, data_entrega__range=(hoje - timedelta(days=antes),
                                                                                    hoje + timedelta(days=depois)),
                                            cliente__parada_entrega__isnull=False)
                      .values_list('data_entrega', flat=True)))


def viagens_do_entregador(entregador, hoje=None):
    """Viagens das rotas dele nos próximos dias (e as dos últimos dias ainda não concluídas)."""
    saida = []
    for data in datas_em_aberto(hoje):
        for rota in entregador.rotas.filter(ativa=True):
            if pedidos_da_rota(rota, data) or Viagem.objects.filter(rota=rota, data=data).exists():
                v = abrir_viagem(rota, data)
                if v.entregador_id == entregador.pk and (v.status != Viagem.CONCLUIDA or v.data >= (hoje or timezone.localdate())):
                    saida.append(v)
    return saida


def _do_entregador(entrega, usuario):
    entregador = getattr(usuario, 'entregador', None)
    if entregador is None or entrega.viagem.entregador_id != entregador.pk:
        raise ValidationError('Esta entrega não é de uma rota sua.')
    return entregador


# ─── Confirmação na escola ───────────────────────────────────────────────────

@transaction.atomic
def confirmar(entrega, usuario, *, codigo, entregue, quantidades, ocorrencias, recebedor='', foto=None, gps='',
              latitude=None, longitude=None, precisao=None, capturado_em=None, chave=None):
    """
    Confirma a entrega na escola. `codigo`: o QR lido da guia (tem de ser o deste pedido). `quantidades`
    {produto_id: entregue}: o que faltar em relação ao pedido vira ocorrência de falta. `ocorrencias`
    [{tipo, produto_id?, descricao?}]. Sem localização (não autorizada ou indisponível) também vira ocorrência.
    Mesma `chave` de novo (fila do celular) não duplica.
    """
    if chave and EntregaEscola.objects.filter(chave=chave).exclude(pk=entrega.pk).exists():
        raise ValidationError('A chave de envio pertence a outra entrega.')
    entrega = EntregaEscola.objects.select_for_update().select_related('viagem', 'pedido__cliente').get(pk=entrega.pk)
    if chave and entrega.chave == chave:
        return entrega  # reenvio da fila
    _do_entregador(entrega, usuario)
    if entrega.status != EntregaEscola.PENDENTE:
        raise ValidationError(f'A entrega em {entrega.pedido.cliente} já foi registrada.')
    if qr.ler(codigo) != entrega.pedido_id:
        raise ValidationError('O QR lido não é da guia desta escola. Leia o QR da guia de entrega certa.')
    pedido = entrega.pedido
    itens, faltas = [], []
    for item in pedido.itens.select_related('produto'):
        q = _dec(quantidades.get(str(item.produto_id), quantidades.get(item.produto_id))) if entregue else ZERO
        if q is None:
            q = item.quantidade
        itens.append({'produto_id': item.produto_id, 'produto': item.produto.nome, 'unidade': item.produto.unidade,
                      'pedido': str(item.quantidade), 'entregue': str(q)})
        if q < item.quantidade:
            faltas.append((item.produto, item.quantidade - q))
    marcadas = []
    validos = dict(Ocorrencia.DO_ENTREGADOR)
    for o in ocorrencias or []:
        tipo = o.get('tipo')
        if tipo not in validos:
            raise ValidationError('Tipo de ocorrência inválido.')
        marcadas.append(o)
    if not entregue and not marcadas:
        raise ValidationError('Se não entregou, marque o motivo (ocorrência).')
    agora = timezone.now()
    entrega.status = EntregaEscola.ENTREGUE if entregue else EntregaEscola.NAO_ENTREGUE
    entrega.itens, entrega.recebedor = itens, (recebedor or '').strip()[:120]
    entrega.confirmada_em, entrega.capturado_em, entrega.registrada_por, entrega.chave = agora, capturado_em, usuario, chave
    if gps == EntregaEscola.GPS_OK and latitude is not None and longitude is not None:
        entrega.gps, entrega.latitude, entrega.longitude = gps, Decimal(str(latitude)).quantize(Decimal('0.000001')), \
            Decimal(str(longitude)).quantize(Decimal('0.000001'))
        entrega.precisao = int(precisao) if precisao not in (None, '') else None
    else:
        entrega.gps = EntregaEscola.GPS_RECUSADO if gps == EntregaEscola.GPS_RECUSADO else EntregaEscola.GPS_INDISPONIVEL
    if foto:
        entrega.foto = foto
    entrega._history_user = usuario
    entrega.save()
    comuns = {'pedido': pedido, 'cliente': pedido.cliente, 'entrega': entrega, 'registrada_por': usuario}
    com_produto = set()
    for o in marcadas:
        produto_id = int(o['produto_id']) if str(o.get('produto_id') or '').isdigit() else None
        qtd = next((f[1] for f in faltas if f[0].pk == produto_id), None) if o['tipo'] == Ocorrencia.FALTA else None
        Ocorrencia.objects.create(tipo=o['tipo'], produto_id=produto_id, quantidade=qtd,
                                  descricao=str(o.get('descricao') or '')[:300], **comuns)
        if o['tipo'] == Ocorrencia.FALTA and produto_id:
            com_produto.add(produto_id)
    if entregue:
        for produto, falta in faltas:
            if produto.pk not in com_produto:
                Ocorrencia.objects.create(tipo=Ocorrencia.FALTA, produto=produto, quantidade=falta,
                                          descricao='Entregue menos que o pedido.', **comuns)
    if entrega.gps != EntregaEscola.GPS_OK:
        Ocorrencia.objects.create(tipo=Ocorrencia.SEM_GPS, descricao=entrega.get_gps_display(), **comuns)
    viagem = Viagem.objects.select_for_update().get(pk=entrega.viagem_id)
    if viagem.iniciada_em is None:
        viagem.iniciada_em = agora
    viagem.status = Viagem.EM_ROTA
    if not viagem.entregas.filter(status=EntregaEscola.PENDENTE).exists():
        viagem.status, viagem.concluida_em = Viagem.CONCLUIDA, agora
    viagem.save()
    if viagem.status == Viagem.CONCLUIDA:
        lancar_frete(viagem, usuario)
    return entrega


@transaction.atomic
def responder_termo(entregador, aceito):
    entregador.gps_aceito, entregador.gps_respondido_em = bool(aceito), timezone.now()
    entregador._change_reason = 'aceitou registrar a localização' if aceito else 'não aceitou registrar a localização'
    entregador.save()
    return entregador


@transaction.atomic
def aplicar_quantidades(entrega, usuario):
    """A equipe aceita o que o entregador confirmou: as quantidades do pedido passam a ser as entregues."""
    entrega = EntregaEscola.objects.select_for_update().get(pk=entrega.pk)
    if entrega.status == EntregaEscola.PENDENTE:
        raise ValidationError('A entrega ainda não foi confirmada.')
    if entrega.aplicada_em:
        raise ValidationError('As quantidades já foram levadas ao pedido.')
    from fiscal.servicos import tem_nota
    if tem_nota(entrega.pedido):
        raise ValidationError('O pedido já tem nota fiscal: ajuste pela nota (devolução/carta), não pelo pedido.')
    entregues = {int(i['produto_id']): Decimal(i['entregue']) for i in entrega.itens}
    for item in ItemPedido.objects.filter(pedido=entrega.pedido):
        q = entregues.get(item.produto_id)
        if q is not None and q != item.quantidade:
            item.quantidade = q
            item._change_reason, item._history_user = 'quantidade entregue (confirmação do entregador)', usuario
            item.save()
    entrega.aplicada_em, entrega.aplicada_por = timezone.now(), usuario
    entrega.save(update_fields=['aplicada_em', 'aplicada_por'])
    return entrega


# ─── Escola: ciência das ocorrências ─────────────────────────────────────────

def pendentes_de_ciencia(cliente):
    return Ocorrencia.objects.filter(cliente=cliente, ciencia_em__isnull=True).select_related('produto', 'pedido')


def exigir_ciencia(cliente):
    """Trava do novo pedido: a escola precisa dar ciência das ocorrências das entregas anteriores."""
    n = pendentes_de_ciencia(cliente).count()
    if n:
        raise ValidationError(f'Antes do novo pedido, dê ciência {"da ocorrência" if n == 1 else f"das {n} ocorrências"} '
                              'da entrega anterior (em "Ocorrências das entregas").')


@transaction.atomic
def dar_ciencia(cliente, usuario, ocorrencias, resposta='', contestar=False):
    """Ciência = a escola viu (libera o próximo pedido). `contestar`: viu, mas não concorda; precisa dizer por quê, e
    a contestação vai para a equipe responder."""
    resposta = (resposta or '').strip()[:300]
    if contestar and len(resposta) < 10:
        raise ValidationError('Para contestar, explique o que não está certo (ao menos uma frase).')
    feitas = 0
    for o in Ocorrencia.objects.select_for_update().filter(cliente=cliente, ciencia_em__isnull=True,
                                                          pk__in=[x.pk for x in ocorrencias]):
        o.ciencia_em, o.ciencia_por, o.resposta, o.contestada = timezone.now(), usuario, resposta, bool(contestar)
        o._history_user = usuario
        o.save()
        feitas += 1
    return feitas


def contestacoes_sem_resposta():
    return Ocorrencia.objects.filter(contestada=True, respondida_em__isnull=True)


@transaction.atomic
def responder_contestacao(ocorrencia, usuario, texto):
    texto = (texto or '').strip()
    if len(texto) < 5:
        raise ValidationError('Escreva a resposta para a escola.')
    o = Ocorrencia.objects.select_for_update().get(pk=ocorrencia.pk)
    if not o.contestada:
        raise ValidationError('Esta ocorrência não foi contestada.')
    o.resposta_equipe, o.respondida_em, o.respondida_por = texto[:500], timezone.now(), usuario
    o._history_user = usuario
    o.save()
    return o


# ─── Extrato do entregador ───────────────────────────────────────────────────

def extrato(entregador, inicio, fim):
    viagens = list(Viagem.objects.filter(entregador=entregador, status=Viagem.CONCLUIDA, data__range=(inicio, fim))
                   .select_related('rota').order_by('data'))
    pagamentos = list(entregador.pagamentos.filter(data__range=(inicio, fim)).order_by('data'))
    linhas = ([{'data': v.data, 'descricao': f'Viagem {v.rota} ({v.entregas.count()} escola(s))', 'credito': v.valor_frete,
                'debito': None} for v in viagens]
              + [{'data': p.data, 'descricao': f'Pagamento{": " + p.descricao if p.descricao else ""}', 'credito': None,
                  'debito': p.valor} for p in pagamentos])
    linhas.sort(key=lambda l: (l['data'], l['debito'] is not None))
    anteriores = (sum((v.valor_frete for v in Viagem.objects.filter(entregador=entregador, status=Viagem.CONCLUIDA,
                                                                    data__lt=inicio)), ZERO)
                  - sum((p.valor for p in entregador.pagamentos.filter(data__lt=inicio)), ZERO))
    saldo = anteriores
    for l in linhas:
        saldo += (l['credito'] or ZERO) - (l['debito'] or ZERO)
        l['saldo'] = saldo
    return {'entregador': entregador, 'inicio': inicio, 'fim': fim, 'anterior': anteriores, 'linhas': linhas,
            'saldo': saldo, 'viagens': len(viagens), 'creditos': sum((v.valor_frete for v in viagens), ZERO),
            'pagos': sum((p.valor for p in pagamentos), ZERO)}


# ─── Frete no financeiro ─────────────────────────────────────────────────────

ORIGEM_FRETE = 'frete'


def movimento_da_viagem(viagem):
    from financeiro.models import Movimento
    return Movimento.objects.filter(origem=ORIGEM_FRETE, origem_id=viagem.pk).first()


def lancar_frete(viagem, usuario):
    """Viagem concluída vira conta a pagar ao entregador (categoria "Transporte e fretes"). Idempotente. Devolve o
    lançamento, ou None se não houver valor/categoria (o motivo vai no log)."""
    import logging
    from financeiro import servicos as financeiro
    from financeiro.models import Categoria, Movimento
    if viagem.status != Viagem.CONCLUIDA or not viagem.entregador_id or not viagem.valor_frete:
        return None
    existente = movimento_da_viagem(viagem)
    if existente:
        return existente
    categoria = Categoria.objects.filter(chave='fretes', ativa=True).first()
    if categoria is None:
        logging.getLogger(__name__).warning('Sem a categoria "fretes": viagem %s não foi ao financeiro.', viagem.pk)
        return None
    m = Movimento(tipo=Movimento.DESPESA, categoria=categoria, valor=viagem.valor_frete, data=viagem.data,
                  emissao=viagem.data, vencimento=viagem.data, contraparte=viagem.entregador.nome[:200],
                  descricao=f'Frete {viagem.rota} — entrega de {viagem.data:%d/%m/%Y}'[:250],
                  documento=f'Viagem {viagem.pk}', origem=ORIGEM_FRETE, origem_id=viagem.pk)
    try:
        return financeiro.lancar_de_origem(m, usuario, 'frete da viagem concluída')
    except ValidationError as erro:  # exercício fechado, etc.: a viagem vale; o financeiro se acerta à mão
        logging.getLogger(__name__).warning('Frete da viagem %s não lançado: %s', viagem.pk, erro.messages)
        return None


def viagens_a_pagar(entregador):
    """Viagens concluídas cujo frete ainda não foi pago (com ou sem lançamento no financeiro)."""
    saida = []
    for v in Viagem.objects.filter(entregador=entregador, status=Viagem.CONCLUIDA).select_related('rota').order_by('data'):
        m = movimento_da_viagem(v)
        if v.valor_frete and (m is None or (not m.data_pagamento and not m.cancelado)):
            saida.append((v, m))
    return saida


@transaction.atomic
def pagar(entregador, usuario, data, viagens, conta, descricao=''):
    """Paga as viagens escolhidas: baixa cada conta a pagar no financeiro (lança antes, se faltar) e registra um
    pagamento no extrato do entregador com o total."""
    from financeiro import servicos as financeiro
    viagens = list(viagens)
    if not viagens:
        raise ValidationError('Marque as viagens que estão sendo pagas.')
    if conta is None:
        raise ValidationError('Escolha a conta de onde saiu o pagamento.')
    a_pagar = {v.pk for v, _ in viagens_a_pagar(entregador)}
    total = ZERO
    for v in viagens:
        if v.entregador_id != entregador.pk or v.pk not in a_pagar:
            raise ValidationError(f'A viagem de {v.data:%d/%m/%Y} não está em aberto para este entregador.')
        m = lancar_frete(v, usuario)
        if m is None:
            raise ValidationError('Não foi possível lançar o frete no financeiro (veja a categoria "Transporte e '
                                  'fretes" e se o exercício está aberto).')
        financeiro.baixar(m, usuario, data=data, conta=conta)
        total += v.valor_frete
    texto = ', '.join(f'{v.rota} {v.data:%d/%m}' for v in viagens)
    return PagamentoEntregador.objects.create(
        entregador=entregador, data=data, valor=total, registrado_por=usuario,
        descricao=(((descricao or '').strip() + ' — ' if descricao else '') + f'viagens: {texto}')[:200])


@transaction.atomic
def cadastrar_entregador(*, nome, usuario_login, senha, documento='', telefone='', chave_pix=''):
    from django.contrib.auth.models import User
    if User.objects.filter(username=usuario_login).exists():
        raise ValidationError('Já existe um usuário com esse nome de acesso.')
    if len(senha or '') < 8:
        raise ValidationError('A senha inicial precisa ter ao menos 8 caracteres.')
    u = User.objects.create_user(usuario_login, password=senha, first_name=nome[:150])
    return Entregador.objects.create(user=u, nome=nome, documento=documento, telefone=telefone, chave_pix=chave_pix)


def escolas_sem_rota():
    return Cliente.objects.filter(parada_entrega__isnull=True).order_by('nome')
