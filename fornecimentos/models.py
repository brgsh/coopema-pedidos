"""
Fornecimento dos cooperados: o que a COOPEMA pede a cada produtor, a preço de tabela.

- Tabela de preços: preço de venda de cada produto e a taxa administrativa (%) da COOPEMA.
  A tabela geral vale para todos; um grupo de cooperados pode ter a sua (produto que não estiver
  nela usa o preço da geral).
- Fornecimento: um produto pedido a um cooperado para uma data, com quantidades separadas
  (solicitada, proposta, confirmada, entregue, aceita). Toda mudança fica no histórico, com motivo.
- Limites PNAE/PAA: valor por unidade produtiva (CAF), programa e exercício, todos configuráveis.
"""

from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q
from simple_history.models import HistoricalRecords

from cooperados.models import Cooperado, GrupoCooperado, UnidadeProdutiva
from pedidos.models import Produto

CENTAVO = Decimal('0.01')


def _validar_nf(arquivo):
    from django.core.exceptions import ValidationError
    if not arquivo.name.lower().endswith(('.pdf', '.xml', '.jpg', '.jpeg', '.png')):
        raise ValidationError('Envie o PDF, o XML ou uma foto (JPG/PNG) da nota.')
    if arquivo.size > 10 * 1024 * 1024:
        raise ValidationError('O arquivo passa de 10 MB.')


# ─── Programas e limites ─────────────────────────────────────────────────────

class Programa(models.Model):
    sigla = models.CharField(max_length=20, unique=True, help_text='Ex.: PNAE, PAA.')
    nome = models.CharField(max_length=200)
    tem_limite = models.BooleanField('tem limite por CAF', default=True,
                                     help_text='Desmarque para vendas sem limite (feira, mercado).')
    ativo = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Programa'
        verbose_name_plural = 'Programas'
        ordering = ['sigla']

    def __str__(self):
        return self.sigla


class RegraLimite(models.Model):
    """Limite de venda por unidade produtiva (CAF) num programa e exercício. Nada fixo no código."""

    programa = models.ForeignKey(Programa, on_delete=models.PROTECT, related_name='regras')
    exercicio = models.PositiveSmallIntegerField('exercício (ano)')
    modalidade = models.CharField(max_length=100, blank=True,
                                  help_text='Opcional. Ex.: Compra com Doação Simultânea.')
    limite = models.DecimalField('limite por CAF (R$)', max_digits=12, decimal_places=2,
                                 validators=[MinValueValidator(0)])
    alerta_1 = models.PositiveSmallIntegerField('primeiro alerta (%)', default=70, validators=[MaxValueValidator(100)])
    alerta_2 = models.PositiveSmallIntegerField('segundo alerta (%)', default=90, validators=[MaxValueValidator(100)])
    bloquear = models.BooleanField(
        'bloquear acima do limite', default=False,
        help_text='Marcado: não deixa pedir ao cooperado o que passaria do limite. Desmarcado: só avisa.')
    fundamento = models.TextField('norma aplicada', blank=True, help_text='Lei, resolução e artigo que fixam o valor.')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Limite por CAF'
        verbose_name_plural = 'Limites por CAF'
        ordering = ['-exercicio', 'programa__sigla', 'modalidade']
        constraints = [
            models.UniqueConstraint(fields=['programa', 'exercicio', 'modalidade'], name='regra_limite_unica'),
        ]

    def __str__(self):
        modalidade = f' — {self.modalidade}' if self.modalidade else ''
        return f'{self.programa} {self.exercicio}{modalidade}'


class Compromisso(models.Model):
    """Produto que o cooperado se comprometeu a entregar num programa. É a base do rateio."""

    cooperado = models.ForeignKey(Cooperado, on_delete=models.CASCADE, related_name='compromissos')
    programa = models.ForeignKey(Programa, on_delete=models.PROTECT, related_name='compromissos')
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT, related_name='compromissos')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Produto comprometido'
        verbose_name_plural = 'Produtos comprometidos'
        ordering = ['programa__sigla', 'produto__nome']
        constraints = [
            models.UniqueConstraint(fields=['cooperado', 'programa', 'produto'], name='compromisso_unico'),
        ]

    def __str__(self):
        return f'{self.cooperado} — {self.produto} ({self.programa})'


# ─── Compradores que não usam o sistema (SMED, GHC, CONAB) ──────────────────

class Comprador(models.Model):
    """Quem compra por empenho e não faz o pedido pelo sistema: a equipe lança o cronograma."""

    nome = models.CharField(max_length=200, help_text='Ex.: SMED Gravataí.')
    programa = models.ForeignKey(Programa, on_delete=models.PROTECT, related_name='compradores')
    documento = models.CharField('CNPJ', max_length=20, blank=True)
    contato = models.CharField(max_length=200, blank=True, help_text='Nome, telefone ou e-mail de quem faz os pedidos.')
    observacoes = models.TextField('observações', blank=True)
    ativo = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Comprador'
        verbose_name_plural = 'Compradores'
        ordering = ['nome']

    def __str__(self):
        return self.nome


class Empenho(models.Model):
    """Pedido de um período (mês, trimestre) com o cronograma semanal de cada item."""

    comprador = models.ForeignKey(Comprador, on_delete=models.PROTECT, related_name='empenhos')
    numero = models.CharField('nº do empenho / pedido', max_length=50)
    inicio = models.DateField('início do período')
    fim = models.DateField('fim do período')
    arquivo = models.FileField('documento do empenho', upload_to='empenhos/%Y/', blank=True, validators=[_validar_nf])
    observacoes = models.TextField('observações', blank=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Empenho'
        verbose_name_plural = 'Empenhos'
        ordering = ['-inicio', 'comprador__nome']
        constraints = [
            models.CheckConstraint(condition=Q(fim__gte=F('inicio')), name='empenho_fim_depois_do_inicio'),
        ]

    def __str__(self):
        return f'{self.comprador} — empenho {self.numero}'

    def entregas(self):
        """As segundas-feiras do período: as colunas do cronograma."""
        from pedidos.prazo import proxima_segunda
        dia = self.inicio if self.inicio.weekday() == 0 else proxima_segunda(self.inicio)
        datas = []
        while dia <= self.fim:
            datas.append(dia)
            dia = proxima_segunda(dia)
        return datas


class ItemProgramado(models.Model):
    """Quantidade de um produto para uma data do cronograma. Ajuste e cancelamento ficam no histórico."""

    empenho = models.ForeignKey(Empenho, on_delete=models.CASCADE, related_name='itens')
    data_entrega = models.DateField('entrega')
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT, related_name='itens_programados')
    quantidade = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)],
                                     help_text='Zero = cancelado.')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Item do cronograma'
        verbose_name_plural = 'Itens do cronograma'
        ordering = ['data_entrega', 'produto__nome']
        constraints = [
            models.UniqueConstraint(fields=['empenho', 'data_entrega', 'produto'], name='item_programado_unico'),
        ]

    def __str__(self):
        return f'{self.produto} {self.quantidade} em {self.data_entrega:%d/%m/%Y} ({self.empenho})'


# ─── Tabelas de preço ────────────────────────────────────────────────────────

class TabelaPreco(models.Model):
    nome = models.CharField(max_length=200, help_text='Ex.: Tabela geral 2026.')
    grupo = models.ForeignKey(GrupoCooperado, on_delete=models.PROTECT, related_name='tabelas', null=True,
                              blank=True, help_text='Em branco: tabela geral, vale para todos os cooperados.')
    inicio = models.DateField('início da vigência')
    fim = models.DateField('fim da vigência')
    taxa = models.DecimalField('taxa administrativa (%)', max_digits=5, decimal_places=2, default=0,
                               validators=[MinValueValidator(0), MaxValueValidator(100)],
                               help_text='Descontada do preço de venda para chegar ao valor do cooperado.')
    aprovada_em = models.ForeignKey(
        'assembleias.Encontro', on_delete=models.PROTECT, null=True, blank=True, related_name='+',
        verbose_name='assembleia que aprovou a taxa',
        help_text='As taxas de serviços são estabelecidas em assembleia geral ou no Regimento Interno (art. 7º, a).')
    observacoes = models.TextField('observações', blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Tabela de preços'
        verbose_name_plural = 'Tabelas de preços'
        ordering = ['-inicio', 'grupo__nome']
        constraints = [
            models.CheckConstraint(condition=Q(fim__gte=F('inicio')), name='tabela_fim_depois_do_inicio'),
        ]

    def __str__(self):
        return self.nome

    def sobrepostas(self):
        """Outras tabelas do mesmo grupo (ou outras gerais) com vigência que cruza a desta."""
        return (TabelaPreco.objects.filter(grupo=self.grupo, inicio__lte=self.fim, fim__gte=self.inicio)
                .exclude(pk=self.pk))


class PrecoProduto(models.Model):
    tabela = models.ForeignKey(TabelaPreco, on_delete=models.CASCADE, related_name='precos')
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT, related_name='precos_tabela')
    preco = models.DecimalField('preço de venda', max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Preço de tabela'
        verbose_name_plural = 'Preços de tabela'
        ordering = ['produto__nome']
        constraints = [models.UniqueConstraint(fields=['tabela', 'produto'], name='preco_unico_na_tabela')]

    def __str__(self):
        return f'{self.produto} — {self.preco} ({self.tabela})'


# ─── Fornecimentos ───────────────────────────────────────────────────────────

class Fornecimento(models.Model):
    ATRIBUIDO = 'atribuido'
    AJUSTE = 'ajuste'
    CONFIRMADO = 'confirmado'
    RECUSADO = 'recusado'
    ENTREGUE = 'entregue'
    CONFERIDO = 'conferido'
    CANCELADO = 'cancelado'
    STATUS = [
        (ATRIBUIDO, 'Aguardando o cooperado'),
        (AJUSTE, 'Ajuste solicitado'),
        (CONFIRMADO, 'Confirmado'),
        (RECUSADO, 'Recusado'),
        (ENTREGUE, 'Entregue'),
        (CONFERIDO, 'Conferido'),
        (CANCELADO, 'Cancelado'),
    ]
    # Ainda vão virar venda: contam como "comprometido" no limite.
    EM_ANDAMENTO = (ATRIBUIDO, AJUSTE, CONFIRMADO, ENTREGUE)

    PEDIDOS, AVULSA = 'pedidos', 'avulsa'
    ORIGENS = [(PEDIDOS, 'Pedidos dos compradores'), (AVULSA, 'Demanda avulsa')]

    cooperado = models.ForeignKey(Cooperado, on_delete=models.PROTECT, related_name='fornecimentos')
    unidade = models.ForeignKey(UnidadeProdutiva, on_delete=models.PROTECT, related_name='fornecimentos',
                                null=True, blank=True, verbose_name='unidade produtiva (CAF)')
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT, related_name='fornecimentos')
    programa = models.ForeignKey(Programa, on_delete=models.PROTECT, related_name='fornecimentos')
    modalidade = models.CharField(max_length=100, blank=True)
    origem = models.CharField(max_length=20, choices=ORIGENS, default=PEDIDOS)
    data_entrega = models.DateField('entrega')
    destino = models.CharField(max_length=200, blank=True, help_text='Onde entregar, se não for na COOPEMA.')
    status = models.CharField(max_length=20, choices=STATUS, default=ATRIBUIDO)

    quantidade_solicitada = models.DecimalField('solicitada', max_digits=10, decimal_places=2)
    quantidade_proposta = models.DecimalField('proposta pelo cooperado', max_digits=10, decimal_places=2,
                                              null=True, blank=True)
    quantidade_confirmada = models.DecimalField('confirmada', max_digits=10, decimal_places=2, null=True, blank=True)
    quantidade_entregue = models.DecimalField('entregue', max_digits=10, decimal_places=2, null=True, blank=True)
    quantidade_aceita = models.DecimalField('aceita', max_digits=10, decimal_places=2, null=True, blank=True)

    preco = models.DecimalField('preço de venda', max_digits=10, decimal_places=2)
    taxa = models.DecimalField('taxa administrativa (%)', max_digits=5, decimal_places=2)
    tabela = models.ForeignKey(TabelaPreco, on_delete=models.PROTECT, related_name='fornecimentos', null=True,
                               blank=True)

    resposta = models.TextField('justificativa do cooperado', blank=True)
    observacoes = models.TextField('observações da COOPEMA', blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Fornecimento'
        verbose_name_plural = 'Fornecimentos'
        ordering = ['-data_entrega', 'cooperado__nome', 'produto__nome']

    def __str__(self):
        return f'#{self.pk:05d} {self.produto} — {self.cooperado}' if self.pk else f'{self.produto} — {self.cooperado}'

    def quantidade(self):
        """A quantidade que vale agora: a aceita, senão a entregue, a confirmada, a solicitada."""
        for valor in (self.quantidade_aceita, self.quantidade_entregue, self.quantidade_confirmada):
            if valor is not None:
                return valor
        return self.quantidade_solicitada

    def valor_bruto(self):
        return (self.quantidade() * self.preco).quantize(CENTAVO, ROUND_HALF_UP)

    def valor_taxa(self):
        return (self.valor_bruto() * self.taxa / 100).quantize(CENTAVO, ROUND_HALF_UP)

    def valor_liquido(self):
        return self.valor_bruto() - self.valor_taxa()

    def entrega_parcial(self):
        return (self.quantidade_entregue is not None and self.quantidade_confirmada is not None
                and self.quantidade_entregue < self.quantidade_confirmada)

    @property
    def aguardando_cooperado(self):
        return self.status == self.ATRIBUIDO


# ─── Notas fiscais do produtor ───────────────────────────────────────────────

class NotaFiscal(models.Model):
    ENVIADA, APROVADA, CORRIGIR, REJEITADA = 'enviada', 'aprovada', 'corrigir', 'rejeitada'
    STATUS = [(ENVIADA, 'Em conferência'), (APROVADA, 'Aprovada'), (CORRIGIR, 'Pendente de correção'),
              (REJEITADA, 'Rejeitada')]

    cooperado = models.ForeignKey(Cooperado, on_delete=models.PROTECT, related_name='notas')
    numero = models.CharField('número', max_length=20)
    serie = models.CharField('série', max_length=5, blank=True)
    emissao = models.DateField('data de emissão')
    valor = models.DecimalField('valor total', max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    chave = models.CharField('chave de acesso', max_length=44, blank=True, help_text='Os 44 números, se houver.')
    link = models.URLField('link da nota', max_length=500, blank=True)
    arquivo = models.FileField('arquivo da nota', upload_to='notas/%Y/', blank=True, validators=[_validar_nf])
    fornecimentos = models.ManyToManyField(Fornecimento, related_name='notas', blank=True)
    status = models.CharField(max_length=20, choices=STATUS, default=ENVIADA)
    parecer = models.TextField('observação da conferência', blank=True)
    enviada_em = models.DateTimeField(auto_now_add=True)
    enviada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    conferida_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+',
                                      null=True, blank=True)
    history = HistoricalRecords(m2m_fields=[fornecimentos])

    class Meta:
        verbose_name = 'Nota fiscal do produtor'
        verbose_name_plural = 'Notas fiscais dos produtores'
        ordering = ['-emissao', '-pk']
        constraints = [
            models.UniqueConstraint(fields=['chave'], condition=~Q(chave=''), name='chave_nf_unica'),
        ]

    def __str__(self):
        serie = f'-{self.serie}' if self.serie else ''
        return f'NF {self.numero}{serie}'


# ─── Extrato ─────────────────────────────────────────────────────────────────

class Lancamento(models.Model):
    """Movimento do extrato além das vendas: repasse pago, desconto, adiantamento ou ajuste."""

    REPASSE, ADIANTAMENTO, DESCONTO, AJUSTE = 'repasse', 'adiantamento', 'desconto', 'ajuste'
    TIPOS = [(REPASSE, 'Repasse pago'), (ADIANTAMENTO, 'Adiantamento pago'), (DESCONTO, 'Desconto'),
             (AJUSTE, 'Ajuste a favor do cooperado')]
    # Estes diminuem o que a COOPEMA ainda deve ao cooperado.
    SAIDAS = (REPASSE, ADIANTAMENTO, DESCONTO)

    cooperado = models.ForeignKey(Cooperado, on_delete=models.PROTECT, related_name='lancamentos')
    data = models.DateField()
    tipo = models.CharField(max_length=20, choices=TIPOS)
    valor = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    descricao = models.CharField('descrição', max_length=250, help_text='Motivo ou referência (ex.: PIX, período).')
    comprovante = models.FileField(upload_to='comprovantes/%Y/', blank=True, validators=[_validar_nf])
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Lançamento do extrato'
        verbose_name_plural = 'Lançamentos do extrato'
        ordering = ['-data', '-pk']

    def __str__(self):
        return f'{self.get_tipo_display()} {self.valor} — {self.cooperado}'

    def sinal(self):
        return -1 if self.tipo in self.SAIDAS else 1
