"""
Trator e serviços da cooperativa: equipamentos, manutenção, tabela de serviços e o pedido de serviço.

Cobrança: horas do horímetro × valor por hora do serviço + taxa de deslocamento. Dia parado não é cobrado.
Combustível é custo da COOPEMA: fica registrado para o controle de custos, nunca entra no valor cobrado.
O valor por hora e a taxa são copiados para o serviço no agendamento; mudar a tabela não altera o que já foi feito.
"""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone
from simple_history.models import HistoricalRecords

from cooperados.models import Cooperado, Propriedade, Talhao
from fornecimentos.models import Lancamento
from pedidos.models import _validar_arquivo

ZERO = Decimal('0')


def _horas(max_digits=10):
    return dict(max_digits=max_digits, decimal_places=1, validators=[MinValueValidator(ZERO)])


def _dinheiro():
    return dict(max_digits=12, decimal_places=2, validators=[MinValueValidator(ZERO)])


class Equipamento(models.Model):
    TRATOR, IMPLEMENTO = 'trator', 'implemento'
    TIPOS = [(TRATOR, 'Trator'), (IMPLEMENTO, 'Implemento')]

    tipo = models.CharField(max_length=20, choices=TIPOS, default=TRATOR)
    nome = models.CharField(max_length=100, help_text='Ex.: Trator Massey 275, Grade aradora 14 discos.')
    identificacao = models.CharField('identificação', max_length=100, blank=True, help_text='Placa, nº de série ou patrimônio.')
    horimetro = models.DecimalField('horímetro atual', default=ZERO, **_horas(),
                                    help_text='Atualizado a cada serviço registrado.')
    revisao_a_cada = models.DecimalField('revisão a cada (horas)', null=True, blank=True, **_horas(),
                                         help_text='Para o alerta de revisão. Deixe em branco se não se aplica.')
    ativo = models.BooleanField(default=True)
    observacoes = models.TextField('observações', blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Equipamento'
        verbose_name_plural = 'Equipamentos'
        ordering = ['tipo', '-ativo', 'nome']

    def __str__(self):
        return self.nome

    def manutencao_aberta(self):
        return self.manutencoes.filter(fim__isnull=True).first()

    def parado_em(self, dia):
        """Manutenção que deixa o equipamento indisponível neste dia, se houver."""
        return self.manutencoes.filter(inicio__lte=dia).filter(Q(fim__isnull=True) | Q(fim__gte=dia)).first()

    def proxima_revisao(self):
        """
        Horímetro em que vence a próxima revisão. None sem intervalo definido ou sem nenhuma revisão registrada
        com horímetro (não dá para saber de onde contar).
        """
        if not self.revisao_a_cada:
            return None
        ultima = (self.manutencoes.filter(tipo__in=(Manutencao.REVISAO, Manutencao.PREVENTIVA), horimetro__isnull=False)
                  .order_by('-horimetro').first())
        return ultima.horimetro + self.revisao_a_cada if ultima else None

    def revisao_vencida(self):
        proxima = self.proxima_revisao()
        return proxima is not None and self.horimetro >= proxima


class Manutencao(models.Model):
    REVISAO, PREVENTIVA, CORRETIVA = 'revisao', 'preventiva', 'corretiva'
    TIPOS = [(REVISAO, 'Revisão'), (PREVENTIVA, 'Manutenção preventiva'), (CORRETIVA, 'Conserto')]

    equipamento = models.ForeignKey(Equipamento, on_delete=models.PROTECT, related_name='manutencoes')
    tipo = models.CharField(max_length=20, choices=TIPOS)
    inicio = models.DateField('início')
    fim = models.DateField(null=True, blank=True, help_text='Em branco: o equipamento continua parado.')
    horimetro = models.DecimalField('horímetro', null=True, blank=True, **_horas())
    descricao = models.TextField('o que foi feito')
    custo = models.DecimalField(null=True, blank=True, **_dinheiro())
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Manutenção'
        verbose_name_plural = 'Manutenções'
        ordering = ['-inicio', '-pk']

    def __str__(self):
        return f'{self.get_tipo_display()} — {self.equipamento} ({self.inicio:%d/%m/%Y})'


class TipoServico(models.Model):
    nome = models.CharField(max_length=100, unique=True, help_text='Ex.: Lavração, Gradagem, Roçada.')
    descricao = models.CharField('descrição', max_length=250, blank=True)
    valor_hora = models.DecimalField('valor por hora', **_dinheiro())
    ativo = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Tipo de serviço'
        verbose_name_plural = 'Tipos de serviço'
        ordering = ['-ativo', 'nome']

    def __str__(self):
        return self.nome


class Configuracao(models.Model):
    """Uma linha só: parâmetros gerais da cobrança do trator."""

    taxa_deslocamento = models.DecimalField('taxa de deslocamento', default=ZERO, **_dinheiro(),
                                            help_text='Cobrada uma vez por serviço.')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Configuração do trator'
        verbose_name_plural = 'Configuração do trator'

    def __str__(self):
        return 'Configuração do trator'

    @classmethod
    def atual(cls):
        return cls.objects.get_or_create(pk=1)[0]


class Servico(models.Model):
    SOLICITADO, AGENDADO, EXECUTADO = 'solicitado', 'agendado', 'executado'
    CONFIRMADO, DIVERGENCIA, CONFERIDO = 'confirmado', 'divergencia', 'conferido'
    RECUSADO, CANCELADO = 'recusado', 'cancelado'
    STATUS = [
        (SOLICITADO, 'Solicitado'),
        (AGENDADO, 'Agendado'),
        (EXECUTADO, 'Executado — aguardando o cooperado'),
        (CONFIRMADO, 'Confirmado pelo cooperado'),
        (DIVERGENCIA, 'Cooperado apontou divergência'),
        (CONFERIDO, 'Conferido'),
        (RECUSADO, 'Recusado'),
        (CANCELADO, 'Cancelado'),
    ]
    A_CONFERIR = (EXECUTADO, CONFIRMADO, DIVERGENCIA)
    ENCERRADOS = (CONFERIDO, RECUSADO, CANCELADO)

    PENDENTE, EXTRATO, A_PARTE, PAGO, ISENTO = 'pendente', 'extrato', 'a_parte', 'pago', 'isento'
    COBRANCAS = [
        (PENDENTE, 'Aguardando conferência'),
        (EXTRATO, 'Descontado no extrato'),
        (A_PARTE, 'A pagar à COOPEMA'),
        (PAGO, 'Pago'),
        (ISENTO, 'Sem cobrança'),
    ]
    PRIORIDADES = [('normal', 'Normal'), ('urgente', 'Urgente')]

    ano = models.PositiveSmallIntegerField(editable=False)
    numero = models.PositiveIntegerField(editable=False)
    cooperado = models.ForeignKey(Cooperado, on_delete=models.PROTECT, related_name='servicos_trator')
    tipo = models.ForeignKey(TipoServico, on_delete=models.PROTECT, related_name='servicos', verbose_name='serviço')
    propriedade = models.ForeignKey(Propriedade, on_delete=models.PROTECT, related_name='+', null=True, blank=True)
    talhao = models.ForeignKey(Talhao, on_delete=models.PROTECT, related_name='+', null=True, blank=True,
                               verbose_name='talhão')
    area_estimada = models.DecimalField('área estimada (ha)', max_digits=8, decimal_places=2, null=True, blank=True)
    prioridade = models.CharField(max_length=10, choices=PRIORIDADES, default='normal')
    periodo_inicio = models.DateField('a partir de', null=True, blank=True)
    periodo_fim = models.DateField('até', null=True, blank=True)
    observacoes = models.TextField('observações', blank=True)
    status = models.CharField('situação', max_length=20, choices=STATUS, default=SOLICITADO)
    motivo = models.CharField('motivo', max_length=500, blank=True, help_text='Da recusa ou do cancelamento.')
    solicitado_em = models.DateTimeField(auto_now_add=True)
    solicitado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')

    # Agenda
    data_agendada = models.DateField('data agendada', null=True, blank=True)
    trator = models.ForeignKey(Equipamento, on_delete=models.PROTECT, related_name='servicos', null=True, blank=True,
                               limit_choices_to={'tipo': Equipamento.TRATOR})
    implemento = models.ForeignKey(Equipamento, on_delete=models.PROTECT, related_name='servicos_implemento',
                                   null=True, blank=True, limit_choices_to={'tipo': Equipamento.IMPLEMENTO})
    operador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='servicos_operados',
                                 null=True, blank=True)

    # Execução (registrada pelo operador)
    executado_em = models.DateField('data do serviço', null=True, blank=True)
    horimetro_inicial = models.DecimalField('horímetro inicial', null=True, blank=True, **_horas())
    horimetro_final = models.DecimalField('horímetro final', null=True, blank=True, **_horas())
    area_atendida = models.DecimalField('área atendida (ha)', max_digits=8, decimal_places=2, null=True, blank=True)
    dias = models.PositiveSmallIntegerField('dias na propriedade', default=1, help_text='Só registro; dia parado não é cobrado.')
    combustivel_litros = models.DecimalField('combustível (litros)', null=True, blank=True, **_horas())
    combustivel_valor = models.DecimalField('combustível (R$)', null=True, blank=True, **_dinheiro(),
                                            help_text='Custo da COOPEMA; não é cobrado do cooperado.')
    observacoes_execucao = models.TextField('observações do operador', blank=True)
    foto = models.FileField(upload_to='trator/%Y/', blank=True, validators=[_validar_arquivo])
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+',
                                       null=True, blank=True)

    # Confirmação do cooperado
    respondido_em = models.DateTimeField(null=True, blank=True)
    divergencia = models.TextField('divergência apontada', blank=True)

    # Valores e conferência
    valor_hora = models.DecimalField('valor por hora', null=True, blank=True, **_dinheiro())
    taxa_deslocamento = models.DecimalField('taxa de deslocamento', null=True, blank=True, **_dinheiro())
    horas_cobradas = models.DecimalField('horas cobradas', null=True, blank=True, **_horas())
    cobranca = models.CharField('cobrança', max_length=20, choices=COBRANCAS, default=PENDENTE)
    conferido_em = models.DateTimeField(null=True, blank=True)
    conferido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+',
                                      null=True, blank=True)
    lancamento = models.OneToOneField(Lancamento, on_delete=models.PROTECT, related_name='servico_trator',
                                      null=True, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Serviço de trator'
        verbose_name_plural = 'Serviços de trator'
        ordering = ['-solicitado_em']
        constraints = [
            models.UniqueConstraint(fields=['ano', 'numero'], name='protocolo_trator_unico'),
        ]

    def __str__(self):
        return f'Serviço {self.protocolo()} — {self.tipo}'

    def protocolo(self):
        return f'T{self.numero:04d}/{self.ano}'

    def horas(self):
        if self.horimetro_inicial is None or self.horimetro_final is None:
            return None
        return self.horimetro_final - self.horimetro_inicial

    def horas_a_cobrar(self):
        return self.horas_cobradas if self.horas_cobradas is not None else self.horas()

    def valor_horas(self):
        horas = self.horas_a_cobrar()
        if horas is None:
            return None
        return (horas * (self.valor_hora if self.valor_hora is not None else self.tipo.valor_hora)).quantize(Decimal('0.01'))

    def taxa(self):
        return self.taxa_deslocamento if self.taxa_deslocamento is not None else Configuracao.atual().taxa_deslocamento

    def valor_total(self):
        valor = self.valor_horas()
        return None if valor is None else valor + self.taxa()

    def estimativa(self):
        """Valor por hora e taxa que valerão se o serviço for feito hoje (para o cooperado ter ideia)."""
        return {'valor_hora': self.valor_hora if self.valor_hora is not None else self.tipo.valor_hora,
                'taxa': self.taxa()}

    def local(self):
        partes = [str(p) for p in (self.propriedade, self.talhao and self.talhao.nome) if p]
        return ' — '.join(partes)

    def a_conferir(self):
        return self.status in self.A_CONFERIR

    def cancelavel_pelo_cooperado(self):
        return self.status in (self.SOLICITADO, self.AGENDADO)

    def mostra_comprovante(self):
        return self.status == self.CONFERIDO
