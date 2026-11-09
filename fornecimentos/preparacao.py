"""Signed optimistic preconditions; checked inside the write transaction."""
import hashlib,json
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from cooperados.models import Cooperado,VinculoUnidade
from pedidos.models import Produto,Pedido,ItemPedido
from .models import Fornecimento,PrecoProduto,TabelaPreco,Compromisso,RegraLimite,Programa,ItemProgramado

def estado(entrega,programa):
    dados={
        'programa':list(Programa.objects.filter(pk=programa.pk).values()),
        'pedidos':list(ItemPedido.objects.filter(pedido__data_entrega=entrega,pedido__cliente__programa=programa).values('id','quantidade','produto_id','pedido_id','pedido__status')),
        'cronograma':list(ItemProgramado.objects.filter(data_entrega=entrega,empenho__comprador__programa=programa).values()),
        'fornecimentos':list(Fornecimento.objects.filter(programa=programa,data_entrega__year=entrega.year).values()),
        'precos':list(PrecoProduto.objects.order_by('pk').values()),'tabelas':list(TabelaPreco.objects.order_by('pk').values()),
        'compromissos':list(Compromisso.objects.filter(programa=programa).values()),
        'cooperados':list(Cooperado.objects.order_by('pk').values('id','situacao','grupo_id')),
        'unidades':list(VinculoUnidade.objects.order_by('pk').values()),
        'produtos':list(Produto.objects.order_by('pk').values('id','ativo','unidade')),
        'limites':list(RegraLimite.objects.filter(programa=programa,exercicio=entrega.year).values())}
    # Values come from DB, never a client-maintained counter. Stable order within
    # each list is explicit even for models with business-order defaults.
    for v in dados.values():v.sort(key=lambda r:r.get('id',0))
    return hashlib.sha256(json.dumps(dados,sort_keys=True,cls=DjangoJSONEncoder).encode()).hexdigest()

def emitir(entrega,programa,user):return signing.dumps({'data':entrega.isoformat(),'programa':programa.pk,'autor':user.pk,'estado':estado(entrega,programa)},salt='fornecimentos-preparacao-v1')

def conferir(token,entrega,programa,user):
    try:d=signing.loads(token or '',salt='fornecimentos-preparacao-v1')
    except (signing.BadSignature,TypeError):raise ValidationError('Reabra a prévia: a identificação da preparação não é válida.')
    if (d.get('data'),d.get('programa'),d.get('autor'))!=(entrega.isoformat(),programa.pk,user.pk):raise ValidationError('A preparação pertence a outra data, programa ou sessão de usuário. Reabra a prévia.')
    if d.get('estado')!=estado(entrega,programa):raise ValidationError('Os dados mudaram desde a prévia. Nada foi aplicado. Atualize a demanda e revise as quantidades antes de confirmar novamente.')
