"""
Caderno de campo: o que é feito em cada talhão, ciclo a ciclo.

Atende o mínimo da rastreabilidade de vegetais frescos (INC MAPA/Anvisa 02/2018, alterada pela INC 01/2019):
produtor e propriedade, talhão, cultura/cultivar, área e data de plantio, tratos culturais e insumos aplicados
(com receituário, quando agrotóxico), colheita com lote e destino. Para orgânicos (Portaria MAPA 52/2021), também
a origem de sementes e mudas. Nada é apagado: o histórico guarda cada alteração (prazos de 18 meses e 3 anos).

O plantio vem da reunião de planejamento: cada produtor se compromete com cultura, talhão, área e data. O
compromisso abre o ciclo e, pelo modelo da cultura (feito pela COOPEMA), gera os pedidos de trator.
"""

from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from simple_history.models import HistoricalRecords

from cooperados.models import Cooperado, Propriedade, Talhao
from fornecimentos.models import Fornecimento
from pedidos.models import Produto, _validar_arquivo

ZERO = Decimal('0')


def _area():
    return dict(max_digits=8, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])


class ResponsavelTecnico(models.Model):
    """Profissional que responde tecnicamente pelos cadernos. Usuário com o perfil "Responsável técnico"."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='responsavel_tecnico',
                                verbose_name='usuário', limit_choices_to={'is_staff': True})
    nome = models.CharField(max_length=200)
    conselho = models.CharField(max_length=20, default='CREA', help_text='Ex.: CREA, CFTA.')
    registro = models.CharField('nº do registro', max_length=40)
    telefone = models.CharField(max_length=30, blank=True)
    email = models.EmailField('e-mail', blank=True)
    padrao = models.BooleanField('responde por todos os cooperados', default=False,
                                 help_text='Vale para quem não tiver um responsável próprio marcado abaixo.')
    cooperados = models.ManyToManyField(Cooperado, blank=True, related_name='responsaveis_tecnicos',
                                        verbose_name='cooperados atendidos')
    ativo = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Responsável técnico'
        verbose_name_plural = 'Responsáveis técnicos'
        ordering = ['-ativo', 'nome']

    def __str__(self):
        return f'{self.nome} ({self.conselho} {self.registro})'

    @classmethod
    def de(cls, cooperado):
        ativos = cls.objects.filter(ativo=True)
        return ativos.filter(cooperados=cooperado).first() or ativos.filter(padrao=True).first()


class Cultura(models.Model):
    """Modelo da cultura, feito pela COOPEMA: ciclo, colheita, produtividade e operações de máquina."""

    nome = models.CharField(max_length=100, unique=True, help_text='Ex.: Alface crespa, Aipim.')
    sigla = models.CharField(max_length=6, help_text='Usada no código do lote. Ex.: ALF.')
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT, null=True, blank=True, related_name='culturas',
                                help_text='Produto vendido (liga a previsão de colheita aos pedidos).')
    dias_ate_colheita = models.PositiveSmallIntegerField('dias do plantio ao início da colheita')
    dias_de_colheita = models.PositiveSmallIntegerField('dias de colheita', default=7,
                                                        help_text='Por quantos dias a colheita se estende.')
    produtividade = models.DecimalField('produtividade esperada (por ha)', max_digits=12, decimal_places=2,
                                        null=True, blank=True, help_text='Na unidade do produto (kg, maço, un...).')
    observacoes = models.TextField('observações', blank=True)
    ativa = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Cultura'
        verbose_name_plural = 'Culturas'
        ordering = ['-ativa', 'nome']

    def __str__(self):
        return self.nome

    def unidade(self):
        return self.produto.unidade if self.produto else 'kg'


class OperacaoModelo(models.Model):
    """Operação de máquina do modelo da cultura: vira pedido de trator quando o ciclo é planejado."""

    cultura = models.ForeignKey(Cultura, on_delete=models.CASCADE, related_name='operacoes')
    servico = models.ForeignKey('trator.TipoServico', on_delete=models.PROTECT, related_name='+',
                                verbose_name='serviço do trator')
    dias_antes = models.SmallIntegerField('dias antes do plantio',
                                          help_text='Ex.: 15 = quinze dias antes. Negativo = depois do plantio.')
    folga = models.PositiveSmallIntegerField('folga (dias)', default=5,
                                             help_text='Quantos dias depois ainda serve (vira o "pode ser até").')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Operação do modelo da cultura'
        verbose_name_plural = 'Operações do modelo da cultura'
        ordering = ['cultura', '-dias_antes']

    def __str__(self):
        return f'{self.servico} {self.dias_antes} dia(s) antes'


class Reuniao(models.Model):
    """Reunião de planejamento em que os produtores se comprometem com o plantio."""

    data = models.DateField()
    titulo = models.CharField('título', max_length=150, help_text='Ex.: Planejamento de plantio — dezembro.')
    ata = models.FileField(upload_to='caderno/atas/%Y/', blank=True, validators=[_validar_arquivo])
    observacoes = models.TextField('observações', blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Reunião de planejamento'
        verbose_name_plural = 'Reuniões de planejamento'
        ordering = ['-data']

    def __str__(self):
        return f'{self.titulo} ({self.data:%d/%m/%Y})'


class Ciclo(models.Model):
    """
    Um cultivo, do compromisso (planejado) ao fim da colheita. O compromisso pode ser num talhão ou na propriedade
    inteira (o talhão é escolhido depois, no plantio), com a área e/ou a quantidade que o produtor vai entregar.
    """

    PLANEJADO, PLANTADO, COLHENDO, ENCERRADO, CANCELADO = 'planejado', 'plantado', 'colhendo', 'encerrado', 'cancelado'
    STATUS = [(PLANEJADO, 'Planejado'), (PLANTADO, 'Plantado'), (COLHENDO, 'Em colheita'), (ENCERRADO, 'Encerrado'),
              (CANCELADO, 'Cancelado')]
    ATIVOS = (PLANEJADO, PLANTADO, COLHENDO)
    SEMENTE, MUDA = 'semente', 'muda'

    cooperado = models.ForeignKey(Cooperado, on_delete=models.PROTECT, related_name='ciclos')
    propriedade = models.ForeignKey(Propriedade, on_delete=models.PROTECT, related_name='ciclos', null=True)
    talhao = models.ForeignKey(Talhao, on_delete=models.PROTECT, related_name='ciclos', verbose_name='talhão',
                               null=True, blank=True)
    cultura = models.ForeignKey(Cultura, on_delete=models.PROTECT, related_name='ciclos')
    variedade = models.CharField('variedade/cultivar', max_length=100, blank=True)
    area = models.DecimalField('área (ha)', null=True, blank=True, **_area())
    quantidade_comprometida = models.DecimalField('quantidade a entregar', max_digits=12, decimal_places=2,
                                                  null=True, blank=True, validators=[MinValueValidator(Decimal('0.01'))],
                                                  help_text='O que o produtor se comprometeu a entregar, na unidade do produto.')
    reuniao = models.ForeignKey(Reuniao, on_delete=models.PROTECT, related_name='ciclos', null=True, blank=True,
                                verbose_name='compromisso assumido na reunião')
    plantio_previsto = models.DateField('plantio previsto')
    status = models.CharField('situação', max_length=20, choices=STATUS, default=PLANEJADO)
    # Plantio (quando acontece)
    plantio = models.DateField('data do plantio', null=True, blank=True)
    forma_plantio = models.CharField('forma', max_length=10, blank=True,
                                     choices=[(SEMENTE, 'Semeadura'), (MUDA, 'Transplante de mudas')])
    origem_material = models.CharField('origem das sementes/mudas', max_length=200, blank=True,
                                       help_text='Fornecedor ou produção própria.')
    material_organico = models.BooleanField('sementes/mudas orgânicas', default=False)
    responsavel_tecnico = models.ForeignKey(ResponsavelTecnico, on_delete=models.PROTECT, null=True, blank=True,
                                            related_name='ciclos')
    observacoes = models.TextField('observações', blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Ciclo de cultivo'
        verbose_name_plural = 'Ciclos de cultivo'
        ordering = ['-plantio_previsto']

    def __str__(self):
        return f'{self.cultura} — {self.local()} ({self.data_plantio():%d/%m/%Y})'

    def local(self):
        if self.talhao_id:
            return f'{self.propriedade} · {self.talhao.nome}'
        return f'{self.propriedade} (propriedade toda)'

    def codigo_local(self):
        """Parte do código do lote: T<talhão> ou, sem talhão, P<propriedade>."""
        return f'T{self.talhao_id}' if self.talhao_id else f'P{self.propriedade_id}'

    def data_plantio(self):
        return self.plantio or self.plantio_previsto

    def colheita_prevista(self):
        inicio = self.data_plantio() + timedelta(days=self.cultura.dias_ate_colheita)
        return inicio, inicio + timedelta(days=max(self.cultura.dias_de_colheita - 1, 0))

    def producao_prevista(self):
        """A quantidade comprometida; sem ela, área × produtividade do modelo da cultura."""
        if self.quantidade_comprometida:
            return self.quantidade_comprometida
        if self.area and self.cultura.produtividade:
            return (self.area * self.cultura.produtividade).quantize(Decimal('0.01'))
        return None

    def colhido(self):
        return sum((c.quantidade for c in self.colheitas.all()), ZERO)


class _RegistroDeCampo(models.Model):
    ciclo = models.ForeignKey(Ciclo, on_delete=models.PROTECT, related_name='%(class)ss')
    data = models.DateField()
    observacoes = models.TextField('observações', blank=True)
    registrado_em = models.DateTimeField(auto_now_add=True)
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    # Registro feito sem internet no celular do produtor: a chave evita gravar duas vezes; a hora é a do celular.
    chave = models.CharField(max_length=40, unique=True, null=True, blank=True, editable=False)
    capturado_em = models.DateTimeField('feito no celular em', null=True, blank=True)

    class Meta:
        abstract = True
        ordering = ['-data', '-registrado_em']


class Aplicacao(_RegistroDeCampo):
    """Insumo aplicado: agrotóxico, biológico, produto permitido em orgânico, fertilizante ou corretivo."""

    AGROTOXICO = 'agrotoxico'
    TIPOS = [(AGROTOXICO, 'Agrotóxico'), ('biologico', 'Biológico'), ('alternativo', 'Alternativo / permitido em orgânico'),
             ('fertilizante', 'Fertilizante / adubo'), ('corretivo', 'Corretivo (calcário etc.)')]

    tipo = models.CharField(max_length=20, choices=TIPOS)
    produto = models.CharField('produto (nome comercial)', max_length=150)
    principio_ativo = models.CharField('princípio ativo', max_length=150, blank=True)
    dose = models.CharField(max_length=60, help_text='Com a unidade. Ex.: 2 L/ha, 300 mL/100 L, 4 sacos.')
    area = models.DecimalField('área tratada (ha)', **_area())
    alvo = models.CharField('alvo (praga, doença, planta daninha)', max_length=150, blank=True)
    carencia = models.PositiveSmallIntegerField('carência (dias)', null=True, blank=True,
                                                help_text='Só registro, conforme a bula.')
    receituario = models.CharField('nº do receituário agronômico', max_length=60, blank=True)
    receituario_arquivo = models.FileField('receituário (foto ou PDF)', upload_to='caderno/receituarios/%Y/',
                                           blank=True, validators=[_validar_arquivo])
    aplicador = models.CharField('quem aplicou', max_length=150, blank=True)
    history = HistoricalRecords()

    class Meta(_RegistroDeCampo.Meta):
        verbose_name = 'Aplicação de insumo'
        verbose_name_plural = 'Aplicações de insumos'

    def __str__(self):
        return f'{self.produto} {self.dose} ({self.data:%d/%m/%Y})'


class Operacao(_RegistroDeCampo):
    """Trato cultural ou operação: preparo do solo, capina, irrigação... Os serviços do trator entram sozinhos."""

    TIPOS = [('preparo', 'Preparo do solo'), ('maquina', 'Serviço de trator'), ('capina', 'Capina / roçada'),
             ('irrigacao', 'Irrigação'), ('conducao', 'Condução (tutoramento, desbrota, poda)'), ('outro', 'Outro')]

    tipo = models.CharField(max_length=20, choices=TIPOS)
    descricao = models.CharField('descrição', max_length=250)
    horas = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    servico_trator = models.OneToOneField('trator.Servico', on_delete=models.PROTECT, null=True, blank=True,
                                          related_name='operacao_caderno')
    history = HistoricalRecords()

    class Meta(_RegistroDeCampo.Meta):
        verbose_name = 'Operação / trato cultural'
        verbose_name_plural = 'Operações / tratos culturais'

    def __str__(self):
        return f'{self.get_tipo_display()} ({self.data:%d/%m/%Y})'


class Colheita(_RegistroDeCampo):
    """Colheita = lote. A ligação com as entregas à COOPEMA fecha a rastreabilidade até o comprador."""

    quantidade = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    lote = models.CharField(max_length=60, unique=True, editable=False)
    destino = models.CharField(max_length=200, default='COOPEMA', help_text='Quem recebeu este lote.')
    history = HistoricalRecords()

    class Meta(_RegistroDeCampo.Meta):
        verbose_name = 'Colheita'
        verbose_name_plural = 'Colheitas'

    def __str__(self):
        return f'Lote {self.lote}'


class LoteEntregue(models.Model):
    """De qual lote saiu cada entrega (pedido da COOPEMA ao cooperado)."""

    colheita = models.ForeignKey(Colheita, on_delete=models.PROTECT, related_name='entregas')
    fornecimento = models.ForeignKey(Fornecimento, on_delete=models.PROTECT, related_name='lotes')
    informado_em = models.DateTimeField(auto_now_add=True)
    informado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Lote da entrega'
        verbose_name_plural = 'Lotes das entregas'
        constraints = [models.UniqueConstraint(fields=['colheita', 'fornecimento'], name='lote_entrega_unico')]

    def __str__(self):
        return f'{self.colheita} → {self.fornecimento}'


class Ocorrencia(_RegistroDeCampo):
    """Praga, doença, clima ou outro fato do ciclo (recomendado, não obrigatório)."""

    TIPOS = [('praga', 'Praga'), ('doenca', 'Doença'), ('clima', 'Clima (geada, granizo, seca, chuva)'),
             ('outro', 'Outro')]
    INTENSIDADES = [('baixa', 'Baixa'), ('media', 'Média'), ('alta', 'Alta')]

    tipo = models.CharField(max_length=20, choices=TIPOS)
    descricao = models.CharField('o que foi visto', max_length=250)
    intensidade = models.CharField(max_length=10, choices=INTENSIDADES, blank=True)
    foto = models.FileField(upload_to='caderno/ocorrencias/%Y/', blank=True, validators=[_validar_arquivo])
    history = HistoricalRecords()

    class Meta(_RegistroDeCampo.Meta):
        verbose_name = 'Ocorrência'
        verbose_name_plural = 'Ocorrências'

    def __str__(self):
        return f'{self.get_tipo_display()}: {self.descricao}'


class NotaInsumo(models.Model):
    """Nota fiscal de compra de insumos do cooperado (guardada com o caderno)."""

    cooperado = models.ForeignKey(Cooperado, on_delete=models.PROTECT, related_name='notas_insumos')
    data = models.DateField('data da compra')
    fornecedor = models.CharField(max_length=150)
    numero = models.CharField('nº da nota', max_length=40, blank=True)
    descricao = models.CharField('o que foi comprado', max_length=250, blank=True)
    arquivo = models.FileField(upload_to='caderno/notas/%Y/', validators=[_validar_arquivo])
    registrado_em = models.DateTimeField(auto_now_add=True)
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Nota de compra de insumo'
        verbose_name_plural = 'Notas de compra de insumos'
        ordering = ['-data']

    def __str__(self):
        return f'{self.fornecedor} {self.numero} ({self.data:%d/%m/%Y})'
