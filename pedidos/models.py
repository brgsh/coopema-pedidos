from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import User
from django.db import models
from django.db.models import F, Q, Sum
from django.utils import timezone
from simple_history import register
from simple_history.models import HistoricalRecords

from . import perfis

# Toda alteração nestes modelos fica registrada (quem, quando, o quê) nas
# tabelas históricas criadas pelo django-simple-history.

# Usuários também: quem criou, desativou ou virou admin. A senha fica de fora.
register(User, app='pedidos', excluded_fields=['password', 'last_login'])


class MembroEquipe(models.Model):
    """Perfil de quem é da equipe da COOPEMA (veja perfis.py)."""

    user = models.OneToOneField(User, on_delete=models.PROTECT, related_name='equipe')
    perfil = models.CharField(max_length=20, choices=perfis.PERFIS_EQUIPE, default=perfis.ADMINISTRADOR)
    # Cargos do estatuto (presidente, vice, tesoureiro, secretário, conselho fiscal): quem ocupa é associado, com mandato.
    cooperado = models.OneToOneField('cooperados.Cooperado', on_delete=models.PROTECT, null=True, blank=True,
                                     related_name='cargo', verbose_name='associado que ocupa o cargo')
    mandato_inicio = models.DateField('início do mandato', null=True, blank=True)
    mandato_fim = models.DateField('fim do mandato', null=True, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Membro da equipe'
        verbose_name_plural = 'Equipe'

    def __str__(self):
        return f'{self.user.get_full_name() or self.user.username} ({self.get_perfil_display()})'


class SuplenteFiscal(models.Model):
    """
    Suplente do Conselho Fiscal (Lei 5.764/71, art. 56: 3 efetivos e 3 suplentes, eleitos pela assembleia). Não tem
    acesso ao sistema: quando assume no lugar de um titular, é cadastrado em Equipe como Conselho Fiscal.
    """

    cooperado = models.ForeignKey('cooperados.Cooperado', on_delete=models.PROTECT, related_name='suplencias')
    ordem = models.PositiveSmallIntegerField('ordem de convocação', default=1)
    mandato_inicio = models.DateField('início do mandato')
    mandato_fim = models.DateField('fim do mandato')
    assumiu_em = models.DateField('assumiu como titular em', null=True, blank=True)
    encerrado_em = models.DateField('saiu em', null=True, blank=True)
    observacao = models.CharField('observação', max_length=200, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Suplente do Conselho Fiscal'
        verbose_name_plural = 'Suplentes do Conselho Fiscal'
        ordering = ['ordem', 'mandato_inicio']

    def __str__(self):
        return f'{self.ordem}º suplente: {self.cooperado}'

    @property
    def ativo(self):
        return self.assumiu_em is None and self.encerrado_em is None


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
    programa = models.ForeignKey(
        'fornecimentos.Programa', on_delete=models.PROTECT, related_name='clientes', null=True, blank=True,
        help_text='Programa em que os pedidos deste cliente são rateados entre os cooperados.',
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


class NomeProdutoComprador(models.Model):
    """
    Como um comprador escreve o produto nos documentos dele (ex.: "Aipim desc. kg" no contrato do Estado) → produto
    do sistema. Confirmado por uma pessoa; vale para os próximos documentos daquela origem. (A SMED usa a tabela
    "Nomes de produto nas planilhas", por rede.)
    """

    ESTADO, GHC, OUTRO = 'estado', 'ghc', 'outro'
    ORIGENS = [(ESTADO, 'Estado: contratos e AFs dos colégios'), (GHC, 'GHC: AFMs dos hospitais'),
               (OUTRO, 'Outros compradores')]

    origem = models.CharField(max_length=20, choices=ORIGENS)
    nome = models.CharField('como vem escrito', max_length=120)
    nome_normalizado = models.CharField(max_length=120, editable=False)
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT, related_name='+')
    confirmado_por = models.ForeignKey(User, on_delete=models.PROTECT, related_name='+')
    confirmado_em = models.DateTimeField(auto_now=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Nome de produto do comprador'
        verbose_name_plural = 'Nomes de produto dos compradores'
        ordering = ['origem', 'nome']
        constraints = [models.UniqueConstraint(fields=['origem', 'nome_normalizado'], name='nome_comprador_unico')]

    def save(self, *args, **kwargs):
        from .nomes_produto import normalizar
        self.nome_normalizado = normalizar(self.nome)
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.nome} → {self.produto}'


def _validar_arquivo(arquivo):
    from django.core.exceptions import ValidationError
    nome = arquivo.name.lower()
    if not nome.endswith(EXTENSOES_ARQUIVO):
        raise ValidationError('Envie um PDF ou uma imagem (JPG/PNG).')
    if arquivo.size > TAMANHO_MAXIMO_ARQUIVO:
        raise ValidationError('O arquivo passa de 10 MB.')


EXTENSOES_ARQUIVO = ('.pdf', '.jpg', '.jpeg', '.png')
TAMANHO_MAXIMO_ARQUIVO = 10 * 1024 * 1024


class Chamada(models.Model):
    """Chamada pública / edital: agrupa os contratos dos colégios e define a vigência padrão."""

    nome = models.CharField(max_length=200, help_text='Ex.: Chamada Pública 01/2026')
    inicio = models.DateField('início da vigência')
    fim = models.DateField('fim da vigência')
    observacoes = models.TextField('observações', blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Chamada pública'
        verbose_name_plural = 'Chamadas públicas'
        ordering = ['-inicio', 'nome']

    def __str__(self):
        return self.nome


class Contrato(models.Model):
    """Contrato de um colégio: número, vigência, arquivo assinado e as cotas de cada produto."""

    cliente = models.ForeignKey('Cliente', on_delete=models.PROTECT, related_name='contratos', verbose_name='colégio')
    chamada = models.ForeignKey(Chamada, on_delete=models.PROTECT, related_name='contratos', null=True, blank=True,
                                verbose_name='chamada pública')
    numero = models.CharField('número do contrato', max_length=50, blank=True)
    inicio = models.DateField('início da vigência')
    fim = models.DateField('fim da vigência')
    arquivo = models.FileField('contrato assinado (PDF)', upload_to='contratos/%Y/', blank=True,
                               validators=[_validar_arquivo])
    observacoes = models.TextField('observações', blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Contrato'
        verbose_name_plural = 'Contratos'
        ordering = ['-inicio', 'cliente__nome']
        constraints = [
            models.CheckConstraint(condition=Q(fim__gte=F('inicio')), name='contrato_fim_depois_do_inicio'),
            models.UniqueConstraint(fields=['chamada', 'cliente'], name='um_contrato_por_colegio_na_chamada'),
        ]

    def __str__(self):
        numero = f'Contrato {self.numero}' if self.numero else 'Contrato sem número'
        return f'{numero} — {self.cliente}' if self.cliente_id else numero

    def situacao(self, hoje=None):
        hoje = hoje or timezone.localdate()
        if hoje < self.inicio:
            return 'futuro'
        if hoje > self.fim:
            return 'encerrado'
        return 'vigente'

    def sobrepostos(self):
        """Outros contratos do mesmo colégio com vigência que cruza a deste."""
        return (Contrato.objects.filter(cliente_id=self.cliente_id, inicio__lte=self.fim, fim__gte=self.inicio)
                .exclude(pk=self.pk))

    @classmethod
    def do_cliente(cls, cliente, dia):
        """O contrato do colégio vigente na data `dia` (há no máximo um)."""
        return cls.objects.filter(cliente=cliente, inicio__lte=dia, fim__gte=dia).first()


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
    af_numero = models.CharField('nº da AF', max_length=50, blank=True,
                                 help_text='Autorização de Fornecimento (opcional).')
    af_arquivo = models.FileField('arquivo da AF', upload_to='af/%Y/', blank=True, validators=[_validar_arquivo])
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
