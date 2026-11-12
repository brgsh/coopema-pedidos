"""
Controle financeiro gerencial da cooperativa: contas, lançamentos (a pagar e a receber), categorias, extrato do
banco para conciliar, orçamento e projetos para análise de viabilidade.

É gerencial: ajuda a direção a decidir. A contabilidade oficial (balanço, escrituração fiscal) continua com o
contador, que recebe os lançamentos por planilha. Nada é apagado: lançamento errado é cancelado, e o histórico
guarda cada mudança.
"""

from decimal import Decimal
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone
from simple_history.models import HistoricalRecords

from pedidos.models import _validar_arquivo

ZERO = Decimal('0')


def _dinheiro(**extra):
    return models.DecimalField(max_digits=14, decimal_places=2, **extra)


class Conta(models.Model):
    """Onde o dinheiro está: conta no banco ou o caixa em dinheiro."""

    banco = models.CharField(max_length=100, blank=True, default='', db_default='')
    agencia = models.CharField(max_length=20, blank=True, default='', db_default='')
    numero = models.CharField(max_length=30, blank=True, default='', db_default='')
    digito = models.CharField(max_length=5, blank=True, default='', db_default='')

    BANCO, CAIXA = 'banco', 'caixa'
    TIPOS = [(BANCO, 'Conta no banco'), (CAIXA, 'Caixa (dinheiro)')]

    nome = models.CharField(max_length=100, unique=True, help_text='Ex.: Sicredi c/c 12345-6, Caixa da sede.')
    tipo = models.CharField(max_length=10, choices=TIPOS, default=BANCO)
    saldo_inicial = _dinheiro(default=ZERO, help_text='Saldo na data abaixo, antes dos lançamentos do sistema.')
    data_saldo = models.DateField('data do saldo inicial', default=timezone.localdate)
    ativa = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Conta'
        verbose_name_plural = 'Contas'
        ordering = ['-ativa', 'nome']

    def __str__(self):
        return self.nome


class Categoria(models.Model):
    """Plano de contas gerencial. `chave` marca as categorias que o sistema usa por conta própria."""

    RECEITA, DESPESA = 'receita', 'despesa'
    TIPOS = [(RECEITA, 'Receita'), (DESPESA, 'Despesa')]

    codigo = models.CharField('código', max_length=20, blank=True,
                              help_text='Posição no plano de contas, ex.: 2.4.01 (1 receitas, 2 despesas, 3 patrimoniais).')
    nome = models.CharField(max_length=120)
    tipo = models.CharField(max_length=10, choices=TIPOS)
    grupo = models.CharField(max_length=80, blank=True, help_text='Agrupa no resultado. Ex.: Pessoal, Máquinas.')
    chave = models.SlugField(max_length=40, blank=True, help_text='Uso interno do sistema; não mude.')
    ativa = models.BooleanField(default=True)
    COMERCIALIZACAO, TRATOR, OUTRAS, NAO_ASSOCIADOS = 'comercializacao', 'trator', 'outras', 'nao_associados'
    OPERACOES = [('', 'Administrativa (rateada entre as operações)'), (COMERCIALIZACAO, 'Comercialização da produção'),
                 (TRATOR, 'Serviços de trator'), (OUTRAS, 'Outras operações'),
                 (NAO_ASSOCIADOS, 'Operações com não associados (resultado vai ao FATES)')]
    operacao = models.CharField(
        'operação', max_length=20, choices=OPERACOES, blank=True,
        help_text='Para apurar as sobras por natureza da operação (art. 50 do estatuto). Despesa sem operação é '
                  'administrativa e é rateada; receita sem operação conta em "outras".')
    AG, AGE = 'assembleia', 'extraordinaria'
    AUTORIZACOES = [('', 'Não exige'), (AG, 'Exige autorização da assembleia geral (art. 36, § 1º, g e i)'),
                    (AGE, 'Exige autorização da assembleia geral extraordinária (art. 31, VI)')]
    autorizacao = models.CharField(
        'autorização', max_length=20, choices=AUTORIZACOES, blank=True,
        help_text='Lançamentos novos dessa categoria só são aceitos com a assembleia que autorizou.')
    patrimonial = models.BooleanField(
        default=False, help_text='Entra no caixa mas não é receita nem despesa do exercício (ex.: capital social).')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Categoria'
        verbose_name_plural = 'Categorias'
        ordering = ['codigo', 'tipo', 'grupo', 'nome']
        constraints = [models.UniqueConstraint(fields=['tipo', 'nome'], name='categoria_unica'),
                       models.UniqueConstraint(fields=['chave'], condition=~Q(chave=''), name='categoria_chave_unica'),
                       models.UniqueConstraint(fields=['codigo'], condition=~Q(codigo=''), name='categoria_codigo_unico')]

    def __str__(self):
        return f'{self.codigo} {self.nome}' if self.codigo else self.nome


class Movimento(models.Model):
    """Receita, despesa ou transferência. Em aberto até ter `data_pagamento` (a pagar / a receber)."""

    RECEITA, DESPESA, TRANSFERENCIA = 'receita', 'despesa', 'transferencia'
    TIPOS = [(RECEITA, 'Receita (a receber)'), (DESPESA, 'Despesa (a pagar)'), (TRANSFERENCIA, 'Transferência entre contas')]

    tipo = models.CharField(max_length=15, choices=TIPOS)
    descricao = models.CharField('descrição', max_length=250)
    categoria = models.ForeignKey(Categoria, on_delete=models.PROTECT, null=True, blank=True, related_name='movimentos')
    valor = _dinheiro(validators=[MinValueValidator(Decimal('0.01'))])
    data = models.DateField('vencimento / competência', help_text='Data em que vence ou em que o fato ocorreu.')
    data_pagamento = models.DateField('pago/recebido em', null=True, blank=True)
    conta = models.ForeignKey(Conta, on_delete=models.PROTECT, null=True, blank=True, related_name='movimentos',
                              help_text='Conta de onde sai ou onde entra. Obrigatória quando pago.')
    conta_destino = models.ForeignKey(Conta, on_delete=models.PROTECT, null=True, blank=True, related_name='entradas',
                                      help_text='Só nas transferências.')
    contraparte = models.CharField('de/para quem', max_length=200, blank=True, help_text='Fornecedor, comprador, cooperado.')
    documento = models.CharField('nº do documento', max_length=60, blank=True, help_text='Nota fiscal, boleto, recibo.')
    anexo = models.FileField(upload_to='financeiro/%Y/', blank=True, validators=[_validar_arquivo])
    observacoes = models.TextField('observações', blank=True)
    autorizacao = models.ForeignKey('assembleias.Encontro', on_delete=models.PROTECT, null=True, blank=True,
                                    related_name='+', verbose_name='assembleia que autorizou',
                                    help_text='Financiamentos, imóveis e auditoria só com autorização da assembleia.')
    # `data` é a COMPETÊNCIA (resultado, orçamento, sobras, exercício aprovado). O que vence é `vencimento`; sem ele, vale `data`.
    emissao = models.DateField('emissão do documento', null=True, blank=True)
    vencimento = models.DateField(null=True, blank=True, help_text='Quando vence. Em branco, vence na data de competência.')
    # Só existe quando um lançamento foi gravado mesmo havendo candidato a duplicata: texto da direção (a observação do
    # histórico guarda só 100 caracteres) mais os números dos candidatos. Quem autorizou é o autor do registro no histórico.
    justificativa_duplicidade = models.TextField('justificativa de duplicidade autorizada', blank=True)
    cancelado = models.BooleanField(default=False)
    motivo_cancelamento = models.CharField(max_length=250, blank=True)
    # Quando o lançamento nasce de outro registro do sistema (ex.: repasse do extrato do cooperado).
    origem = models.CharField(max_length=40, blank=True)
    origem_id = models.PositiveIntegerField(null=True, blank=True)
    grupo_parcelas = models.CharField(max_length=40, blank=True, help_text='Liga as parcelas do mesmo lançamento.')
    criado_em = models.DateTimeField(auto_now_add=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Lançamento'
        verbose_name_plural = 'Lançamentos'
        ordering = ['data', 'pk']
        constraints = [models.UniqueConstraint(fields=['origem', 'origem_id'], condition=~Q(origem=''),
                                               name='movimento_origem_unica')]

    def __str__(self):
        return f'{self.descricao} — R$ {self.valor}'

    # ─── Proteção contra gravação direta ─────────────────────────────────────
    # O financeiro muda pelos serviços (financeiro/servicos.py), que aplicam as regras e marcam a gravação como
    # autorizada. Quem chamar `.save()` por fora (Admin, shell, código novo) não muda estado, origem nem, depois da
    # baixa, o que mexe no caixa ou na classificação.
    ESTADO_E_ORIGEM = ('origem', 'origem_id', 'grupo_parcelas', 'data_pagamento', 'cancelado', 'motivo_cancelamento',
                       'justificativa_duplicidade')
    CAIXA_E_CLASSIFICACAO = ('tipo', 'valor', 'conta_id', 'conta_destino_id', 'categoria_id', 'data', 'autorizacao_id', 'emissao',
                             'vencimento')

    @classmethod
    def from_db(cls, db, field_names, values):
        instancia = super().from_db(db, field_names, values)
        instancia._original = instancia._instantanea()
        return instancia

    def _instantanea(self):
        return {c: self.__dict__[c] for c in self.ESTADO_E_ORIGEM + self.CAIXA_E_CLASSIFICACAO if c in self.__dict__}

    def refresh_from_db(self, *args, **kwargs):
        super().refresh_from_db(*args, **kwargs)
        self._original = self._instantanea()

    def save(self, *args, **kwargs):
        if self.pk and not self._state.adding and not getattr(self, '_servico_autorizado', False):
            original = getattr(self, '_original', None)
            if original is None:  # instância montada à mão com pk: compara com o que está no banco
                do_banco = Movimento.objects.filter(pk=self.pk).first()
                original = do_banco._instantanea() if do_banco else {}
            mudou = [c for c, v in original.items() if c in self.__dict__ and self.__dict__[c] != v]
            travado = [c for c in mudou if c in self.ESTADO_E_ORIGEM]
            if original.get('data_pagamento') is not None or original.get('cancelado'):
                travado += [c for c in mudou if c in self.CAIXA_E_CLASSIFICACAO]
            if travado:
                raise ValidationError('Este lançamento só muda pelo serviço do financeiro (pagar/receber, desfazer baixa, '
                                      f'cancelar, editar): {", ".join(c.removesuffix("_id") for c in travado)}.')
        super().save(*args, **kwargs)
        self._original = self._instantanea()

    def delete(self, *args, **kwargs):
        raise ValidationError('Lançamentos financeiros não podem ser apagados: cancele com o motivo '
                              '(o histórico guarda tudo).')

    def pago(self):
        return self.data_pagamento is not None

    def vence_em(self):
        """Data em que vence: o vencimento, ou a data de competência quando não há vencimento."""
        return self.vencimento or self.data

    def situacao(self, hoje=None):
        hoje = hoje or timezone.localdate()
        if self.cancelado:
            return 'cancelado'
        if self.pago():
            return 'recebido' if self.tipo == self.RECEITA else 'pago'
        if self.tipo == self.TRANSFERENCIA:
            return 'aberto'
        return 'vencido' if self.vence_em() < hoje else 'aberto'

    def com_sinal(self):
        """Valor com sinal para o caixa: receita positiva, despesa negativa."""
        return self.valor if self.tipo == self.RECEITA else -self.valor


class LinhaExtrato(models.Model):
    """Linha do extrato do banco importado, para conciliar com os lançamentos."""

    conta = models.ForeignKey(Conta, on_delete=models.PROTECT, related_name='linhas')
    data = models.DateField()
    descricao = models.CharField('descrição', max_length=300)
    valor = _dinheiro(help_text='Positivo = entrou; negativo = saiu.')
    id_externo = models.CharField(max_length=80, help_text='Identificador no banco; evita importar duas vezes.')
    movimento = models.OneToOneField(Movimento, on_delete=models.PROTECT, null=True, blank=True,
                                     related_name='linha_extrato')
    ignorada = models.BooleanField(default=False)
    importacao = models.ForeignKey('LoteExtrato', null=True, blank=True, on_delete=models.PROTECT,
                                   related_name='linhas_registradas')
    excluida_em = models.DateTimeField(null=True, blank=True)
    excluida_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                     on_delete=models.PROTECT, related_name='+')
    reimportada_de = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT,
                                       related_name='reimportacoes')
    importada_em = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Linha do extrato'
        verbose_name_plural = 'Linhas do extrato'
        ordering = ['-data', '-pk']
        constraints = [models.UniqueConstraint(fields=['conta', 'id_externo'],
                                               condition=Q(excluida_em__isnull=True), name='linha_extrato_unica')]

    def __str__(self):
        return f'{self.data:%d/%m/%Y} {self.descricao} {self.valor}'

    def pendente(self):
        return self.excluida_em is None and self.movimento_id is None and not self.ignorada


class ItemOrcamento(models.Model):
    ano = models.PositiveSmallIntegerField()
    categoria = models.ForeignKey(Categoria, on_delete=models.PROTECT, related_name='orcamentos')
    mes = models.PositiveSmallIntegerField()
    valor = _dinheiro(default=ZERO)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Item do orçamento'
        verbose_name_plural = 'Itens do orçamento'
        constraints = [models.UniqueConstraint(fields=['ano', 'categoria', 'mes'], name='orcamento_unico')]

    def __str__(self):
        return f'{self.categoria} {self.mes:02d}/{self.ano}'


class Projeto(models.Model):
    """Projeto para analisar a viabilidade: compra de equipamento, nova linha de produto, obra."""

    nome = models.CharField(max_length=150)
    descricao = models.TextField('descrição', blank=True)
    investimento = _dinheiro(validators=[MinValueValidator(ZERO)], help_text='O que se paga no começo.')
    anos = models.PositiveSmallIntegerField('horizonte (anos)', default=5)
    receita_anual = _dinheiro(default=ZERO, help_text='Receita extra por ano, no primeiro ano.')
    custo_anual = _dinheiro(default=ZERO, help_text='Custo extra por ano (operação, manutenção, pessoal).')
    crescimento = models.DecimalField('crescimento anual da receita (%)', max_digits=6, decimal_places=2, default=ZERO)
    inflacao_custos = models.DecimalField('reajuste anual dos custos (%)', max_digits=6, decimal_places=2, default=ZERO)
    valor_residual = _dinheiro(default=ZERO, help_text='Quanto vale o bem no fim do horizonte.')
    taxa_desconto = models.DecimalField('taxa de desconto ao ano (%)', max_digits=6, decimal_places=2, default=Decimal('10'),
                                        help_text='O retorno mínimo que se espera (custo do dinheiro).')
    criado_em = models.DateTimeField(auto_now_add=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Projeto (viabilidade)'
        verbose_name_plural = 'Projetos (viabilidade)'
        ordering = ['-criado_em']

    def __str__(self):
        return self.nome


class Apuracao(models.Model):
    """
    Resultado do exercício apurado por natureza das operações (Estatuto, art. 49 e 50): receitas e despesas diretas de cada
    operação, despesas administrativas rateadas pela proporção das operações, Fundo de Reserva (mínimo 10%), FATES (mínimo 5%)
    e o restante à disposição da Assembleia Geral. Perdas: cobertas pela Reserva e, se não bastar, rateadas entre os associados.
    """

    RASCUNHO, APROVADA = 'rascunho', 'aprovada'
    STATUS = [(RASCUNHO, 'Apurada (aguarda a assembleia)'), (APROVADA, 'Aprovada pela assembleia')]
    MINIMO_RESERVA, MINIMO_FATES = Decimal('10'), Decimal('5')

    ano = models.PositiveSmallIntegerField('exercício', unique=True)
    status = models.CharField('situação', max_length=20, choices=STATUS, default=RASCUNHO)
    perc_reserva = models.DecimalField('% para o Fundo de Reserva', max_digits=5, decimal_places=2, default=10)
    perc_fates = models.DecimalField('% para o FATES', max_digits=5, decimal_places=2, default=5)
    detalhe = models.JSONField('resultado por operação', default=list, blank=True)
    sobras = _dinheiro(default=0)
    perdas = _dinheiro(default=0)
    reserva = _dinheiro(default=0)
    fates = _dinheiro(default=0)
    restante = _dinheiro(default=0)
    perda_coberta = _dinheiro(default=0)
    perda_rateada = _dinheiro(default=0)
    # Decisão da assembleia sobre o restante (a soma deve fechar com o restante)
    a_distribuir = _dinheiro(default=0)
    a_reserva = _dinheiro(default=0)
    retido = _dinheiro(default=0)
    encontro = models.ForeignKey('assembleias.Encontro', on_delete=models.PROTECT, null=True, blank=True,
                                 related_name='apuracoes', verbose_name='assembleia que aprovou')
    apurada_em = models.DateTimeField(auto_now=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Apuração do exercício'
        verbose_name_plural = 'Apurações dos exercícios'
        ordering = ['-ano']

    def __str__(self):
        return f'Exercício {self.ano}'

    def resultado(self):
        return self.sobras - self.perdas


class RateioSobra(models.Model):
    """Parte de cada associado nas sobras (ou perdas) do exercício, proporcional ao seu movimento (art. 50, § 2º, d)."""

    apuracao = models.ForeignKey(Apuracao, on_delete=models.CASCADE, related_name='rateios')
    cooperado = models.ForeignKey('cooperados.Cooperado', on_delete=models.PROTECT, related_name='rateios_de_sobras')
    movimento = _dinheiro(default=0)
    sobra = _dinheiro(default=0)
    perda = _dinheiro(default=0)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Rateio de sobra'
        verbose_name_plural = 'Rateios de sobras'
        ordering = ['cooperado__nome']
        constraints = [models.UniqueConstraint(fields=['apuracao', 'cooperado'], name='rateio_unico')]


class ModeloExtrato(models.Model):
    """Versioned parsing configuration. Used versions remain immutable."""
    familia = models.UUIDField(default=uuid.uuid4, editable=False)
    versao = models.PositiveIntegerField(default=1)
    nome = models.CharField(max_length=120)
    banco = models.CharField(max_length=100, blank=True)
    formato = models.CharField(max_length=10)
    estrutura = models.CharField(max_length=64)
    configuracao = models.JSONField(default=dict)
    ativo = models.BooleanField(default=False)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)
    ativado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+')
    ativado_em = models.DateTimeField(null=True)
    history = HistoricalRecords()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['familia', 'versao'], name='modelo_extrato_versao_unica')]


class LoteExtrato(models.Model):
    """Private source documents, review revisions and committed import receipt."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conta = models.ForeignKey(Conta, on_delete=models.PROTECT, related_name='lotes_extrato')
    operador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    nome_arquivo = models.CharField(max_length=255)
    conteudo = models.BinaryField(editable=False)
    sha256 = models.CharField(max_length=64)
    pdf_origem = models.BinaryField(null=True, editable=False)
    nome_pdf = models.CharField(max_length=255, blank=True)
    formato = models.CharField(max_length=10)
    origem = models.CharField(max_length=20, default='banco')
    modelo = models.ForeignKey(ModeloExtrato, null=True, on_delete=models.PROTECT)
    configuracao = models.JSONField(default=dict)
    linhas = models.JSONField(default=list)
    resumo = models.JSONField(default=dict)
    revisao = models.PositiveIntegerField(default=0)
    confirmado_em = models.DateTimeField(null=True)
    confirmado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)
    history = HistoricalRecords(excluded_fields=['conteudo', 'pdf_origem', 'linhas'])


class RevisaoExtrato(models.Model):
    lote = models.ForeignKey(LoteExtrato, on_delete=models.PROTECT, related_name='revisoes')
    numero = models.PositiveIntegerField()
    operador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    criada_em = models.DateTimeField(auto_now_add=True)
    configuracao = models.JSONField()
    linhas = models.JSONField()
    resumo = models.JSONField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['lote', 'numero'], name='revisao_extrato_unica')]


class IdentidadeExtrato(models.Model):
    conta = models.ForeignKey(Conta, on_delete=models.PROTECT)
    identificador = models.CharField(max_length=200)
    confiavel = models.BooleanField(default=False)
    linha = models.ForeignKey(LinhaExtrato, on_delete=models.PROTECT)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['conta', 'identificador'], name='identidade_bancaria_por_conta')]


class OrigemLinhaExtrato(models.Model):
    """Immutable first imported values, preserved before a later correction."""
    linha = models.OneToOneField(LinhaExtrato, primary_key=True, on_delete=models.PROTECT, related_name='origem_preservada')
    data = models.DateField()
    descricao = models.CharField(max_length=300)
    valor = _dinheiro()
    id_externo = models.CharField(max_length=80)
    capturada_em = models.DateTimeField(auto_now_add=True)
    capturada_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+')


class ExclusaoExtrato(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lote = models.ForeignKey(LoteExtrato, null=True, on_delete=models.PROTECT, related_name='exclusoes')
    conta = models.ForeignKey(Conta, on_delete=models.PROTECT)
    operador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    criada_em = models.DateTimeField(auto_now_add=True)
    resultado = models.JSONField(default=dict)


class RegraClassificacaoExtrato(models.Model):
    conta = models.ForeignKey(Conta, on_delete=models.PROTECT)
    padrao = models.CharField(max_length=200)
    categoria = models.ForeignKey(Categoria, on_delete=models.PROTECT)
    ativa = models.BooleanField(default=True)
    criada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    criada_em = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()
