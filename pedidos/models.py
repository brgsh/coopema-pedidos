from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import User
from django.db import models
from django.db.models import F, Q, Sum
from django.utils import timezone
from simple_history import register
from simple_history.models import HistoricalRecords

# Toda alteração nestes modelos fica registrada (quem, quando, o quê) nas
# tabelas históricas criadas pelo django-simple-history.

# Usuários também: quem criou, desativou ou virou admin. A senha fica de fora.
register(User, app='pedidos', excluded_fields=['password', 'last_login'])


class Cliente(models.Model):
    user = models.OneToOneField(User, on_delete=models.PROTECT, related_name='cliente')
    nome = models.CharField('nome ou razão social', max_length=200)
    documento = models.CharField('CPF/CNPJ', max_length=20, blank=True)
    telefone = models.CharField('telefone/WhatsApp', max_length=30, blank=True)
    endereco = models.TextField('endereço de entrega', blank=True)
    observacoes = models.TextField('observações', blank=True)
    trocar_senha = models.BooleanField(
        'precisa trocar a senha', default=False,
        help_text='Senha provisória: no próximo acesso o sistema exige uma senha nova.',
    )
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Cliente'
        verbose_name_plural = 'Clientes'
        ordering = ['nome']

    def __str__(self):
        return self.nome or self.user.username

    @property
    def ativo(self):
        return self.user.is_active

    def whatsapp(self):
        """Número no formato do wa.me (só dígitos, com 55), ou '' se não houver."""
        digitos = ''.join(c for c in self.telefone if c.isdigit())
        if len(digitos) in (10, 11):
            digitos = '55' + digitos
        return digitos if len(digitos) >= 12 else ''


UNIDADES = ['kg', 'un', 'maço', 'caixa', 'dúzia', 'bandeja', 'pacote', 'litro']


class Produto(models.Model):
    nome = models.CharField(max_length=200, unique=True)
    unidade = models.CharField(max_length=20, default='kg', help_text='Ex.: kg, un, maço, caixa.')
    preco_padrao = models.DecimalField(
        'preço padrão', max_digits=10, decimal_places=2, default=0,
        help_text='Sugerido ao vincular o produto a um cliente.',
    )
    ativo = models.BooleanField(default=True, help_text='Desativado não aparece para novos pedidos.')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Produto'
        verbose_name_plural = 'Produtos'
        ordering = ['nome']

    def __str__(self):
        return self.nome


class Contrato(models.Model):
    """Período de fornecimento (ex.: Chamada Pública 2026). As cotas pertencem a um contrato."""

    nome = models.CharField(max_length=200)
    inicio = models.DateField('início da vigência')
    fim = models.DateField('fim da vigência')
    observacoes = models.TextField('observações', blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Contrato'
        verbose_name_plural = 'Contratos'
        ordering = ['-inicio', 'nome']
        constraints = [
            models.CheckConstraint(condition=Q(fim__gte=F('inicio')), name='contrato_fim_depois_do_inicio'),
        ]

    def __str__(self):
        return self.nome

    def situacao(self, hoje=None):
        hoje = hoje or timezone.localdate()
        if hoje < self.inicio:
            return 'futuro'
        if hoje > self.fim:
            return 'encerrado'
        return 'vigente'

    def sobrepoe(self, outro):
        return self.inicio <= outro.fim and outro.inicio <= self.fim

    @classmethod
    def do_cliente(cls, cliente, dia):
        """O contrato em que o cliente tem cotas na data `dia` (há no máximo um)."""
        return cls.objects.filter(cotas__cliente=cliente, inicio__lte=dia, fim__gte=dia).distinct().first()


class ClienteProduto(models.Model):
    """Cota: quanto de cada produto o cliente pode pedir num contrato, e a que preço."""

    contrato = models.ForeignKey(Contrato, on_delete=models.PROTECT, related_name='cotas')
    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name='cotas')
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT, related_name='cotas')
    quantidade_total = models.DecimalField('quantidade contratada', max_digits=10, decimal_places=2)
    preco = models.DecimalField('preço unitário', max_digits=10, decimal_places=2, default=0)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Cota'
        verbose_name_plural = 'Cotas'
        ordering = ['contrato', 'cliente', 'produto__nome']
        constraints = [
            models.UniqueConstraint(fields=['contrato', 'cliente', 'produto'], name='cota_unica'),
        ]

    def __str__(self):
        return f'{self.cliente} — {self.produto} ({self.contrato})'

    def itens(self):
        """Itens de pedidos ativos deste cliente/produto com entrega dentro da vigência."""
        return ItemPedido.objects.filter(
            pedido__cliente_id=self.cliente_id,
            pedido__status=Pedido.ATIVO,
            pedido__data_entrega__range=(self.contrato.inicio, self.contrato.fim),
            produto_id=self.produto_id,
        )

    def consumido(self, ignorar_pedido=None):
        itens = self.itens()
        if ignorar_pedido is not None:
            itens = itens.exclude(pedido=ignorar_pedido)
        return itens.aggregate(total=Sum('quantidade'))['total'] or Decimal('0')

    def saldo(self, ignorar_pedido=None):
        return self.quantidade_total - self.consumido(ignorar_pedido)


class Pedido(models.Model):
    ATIVO = 'ativo'
    CANCELADO = 'cancelado'
    STATUS_CHOICES = [(ATIVO, 'Ativo'), (CANCELADO, 'Cancelado')]

    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name='pedidos')
    data = models.DateTimeField('feito em', auto_now_add=True)
    data_entrega = models.DateField('entrega')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=ATIVO)
    motivo_cancelamento = models.TextField(blank=True)
    cancelado_em = models.DateTimeField(null=True, blank=True)
    cancelado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.PROTECT, related_name='+',
    )
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Pedido'
        verbose_name_plural = 'Pedidos'
        ordering = ['-data']
        constraints = [
            models.UniqueConstraint(
                fields=['cliente', 'data_entrega'],
                condition=Q(status='ativo'),
                name='um_pedido_ativo_por_entrega',
            ),
        ]

    def __str__(self):
        return f'Pedido #{self.pk:04d} — {self.cliente}'

    @property
    def ativo(self):
        return self.status == self.ATIVO

    def total(self):
        return sum((item.subtotal() for item in self.itens.all()), Decimal('0'))


class ItemPedido(models.Model):
    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name='itens')
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT)
    quantidade = models.DecimalField(max_digits=10, decimal_places=2)
    preco = models.DecimalField('preço unitário', max_digits=10, decimal_places=2)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Item do pedido'
        verbose_name_plural = 'Itens do pedido'
        ordering = ['produto__nome']
        constraints = [
            models.UniqueConstraint(fields=['pedido', 'produto'], name='produto_unico_no_pedido'),
        ]

    def __str__(self):
        return f'{self.produto} × {self.quantidade}'

    def subtotal(self):
        return self.quantidade * self.preco
