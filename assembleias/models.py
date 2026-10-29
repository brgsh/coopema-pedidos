"""
Reuniões e assembleias da cooperativa: convocação (edital), lista de presença, pauta, deliberações e ata.

Os modelos de edital e de ata vêm pré-preenchidos com os dados da cooperativa e do encontro e seguem a Lei 5.764/71
(edital: art. 38 e 40; quórum: art. 40; assembleia ordinária: art. 44; extraordinária: art. 46). O estatuto
da cooperativa pode pedir mais, então cada modelo é editável e a conferência final é com o estatuto e a assessoria
jurídica.
"""

from datetime import date, timedelta

from django.conf import settings
from django.db import models
from simple_history.models import HistoricalRecords

from cooperados.models import Cooperado
from pedidos.models import _validar_arquivo

PRIMEIRA, SEGUNDA, TERCEIRA = 1, 2, 3
ORDINAIS = {PRIMEIRA: 'primeira', SEGUNDA: 'segunda', TERCEIRA: 'terceira'}
ANTECEDENCIA_EDITAL = 10  # dias corridos (Lei 5.764/71, art. 38, §1º)
MINIMO_TERCEIRA = 10  # associados (art. 40, III)


def quorum_minimo(convocacao, aptos):
    """Associados que precisam estar presentes para instalar a assembleia (art. 40)."""
    if convocacao == PRIMEIRA:
        return -(-aptos * 2 // 3)  # 2/3, arredondado para cima
    if convocacao == SEGUNDA:
        return aptos // 2 + 1
    return min(MINIMO_TERCEIRA, aptos)


class Cooperativa(models.Model):
    """Dados da cooperativa usados nos editais e nas atas. Uma linha só."""

    razao_social = models.CharField('denominação', max_length=200,
                                    default='COOPEMA — Cooperativa dos Pequenos Produtores de Morungava')
    cnpj = models.CharField('CNPJ', max_length=20, blank=True)
    sede = models.CharField('endereço da sede', max_length=250, blank=True)
    municipio = models.CharField('município e estado', max_length=100, blank=True, help_text='Ex.: Gravataí/RS.')
    presidente = models.CharField('presidente', max_length=150, blank=True,
                                  help_text='Em branco ou sem uso: vale quem ocupa o cargo em Cadastros → Equipe.')
    secretario = models.CharField('secretário', max_length=150, blank=True,
                                  help_text='Em branco ou sem uso: vale quem ocupa o cargo em Cadastros → Equipe.')
    jornal_edital = models.CharField('jornal onde o edital é publicado', max_length=150, blank=True)
    fim_exercicio_mes = models.PositiveSmallIntegerField('mês de fechamento do exercício', default=12)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Dados da cooperativa'
        verbose_name_plural = 'Dados da cooperativa'

    def __str__(self):
        return self.razao_social

    @classmethod
    def atual(cls):
        return cls.objects.get_or_create(pk=1)[0]


class Modelo(models.Model):
    """Texto-modelo de edital ou ata. Os [[campos]] são trocados pelos dados do encontro."""

    EDITAL, ATA = 'edital', 'ata'
    FINALIDADES = [(EDITAL, 'Edital de convocação'), (ATA, 'Ata')]

    finalidade = models.CharField(max_length=10, choices=FINALIDADES)
    tipo = models.CharField(max_length=30, help_text='Tipo de encontro a que se aplica.')
    nome = models.CharField(max_length=150)
    corpo = models.TextField(help_text='Use os [[campos]] da lista ao lado. Linhas em branco separam parágrafos.')
    pauta_padrao = models.TextField('pauta padrão', blank=True,
                                    help_text='Um item por linha; vira a pauta de cada encontro novo deste tipo.')
    ativo = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Modelo de edital/ata'
        verbose_name_plural = 'Modelos de edital/ata'
        ordering = ['tipo', 'finalidade', 'nome']
        constraints = [models.UniqueConstraint(fields=['finalidade', 'tipo'], condition=models.Q(ativo=True),
                                               name='um_modelo_ativo_por_tipo')]

    def __str__(self):
        return f'{self.get_finalidade_display()} — {self.nome}'


class Encontro(models.Model):
    AGO, AGE, ADMINISTRACAO, FISCAL, PLANEJAMENTO, INFORMATIVA = (
        'ago', 'age', 'administracao', 'fiscal', 'planejamento', 'informativa')
    TIPOS = [
        (AGO, 'Assembleia Geral Ordinária'),
        (AGE, 'Assembleia Geral Extraordinária'),
        (ADMINISTRACAO, 'Reunião do Conselho de Administração / Diretoria'),
        (FISCAL, 'Reunião do Conselho Fiscal'),
        (PLANEJAMENTO, 'Reunião de planejamento de plantio'),
        (INFORMATIVA, 'Reunião geral com os cooperados'),
    ]
    ASSEMBLEIAS = (AGO, AGE)

    RASCUNHO, CONVOCADA, REALIZADA, ASSINADA = 'rascunho', 'convocada', 'realizada', 'assinada'
    STATUS = [(RASCUNHO, 'Em preparação'), (CONVOCADA, 'Convocada'), (REALIZADA, 'Realizada, ata a assinar'),
              (ASSINADA, 'Ata assinada e arquivada')]

    tipo = models.CharField(max_length=30, choices=TIPOS)
    titulo = models.CharField('título', max_length=200, blank=True)
    data = models.DateField()
    hora = models.TimeField('hora de início', null=True, blank=True)
    hora_fim = models.TimeField('hora de encerramento', null=True, blank=True)
    local = models.CharField(max_length=250, blank=True)
    status = models.CharField('situação', max_length=20, choices=STATUS, default=RASCUNHO)

    # Assembleias: convocação (art. 38 e 40)
    convocacao = models.PositiveSmallIntegerField(
        'instalada em', choices=[(1, '1ª convocação'), (2, '2ª convocação'), (3, '3ª convocação')], default=PRIMEIRA)
    hora_segunda = models.TimeField('hora da 2ª convocação', null=True, blank=True)
    hora_terceira = models.TimeField('hora da 3ª convocação', null=True, blank=True)
    convocada_por = models.CharField('convocada por', max_length=150, blank=True,
                                     help_text='Quem assina o edital (ex.: o presidente).')
    edital_em = models.DateField('data do edital', null=True, blank=True)
    aptos = models.PositiveIntegerField('associados em condições de votar', null=True, blank=True,
                                        help_text='Base do quórum. Em branco: os cooperados ativos.')

    presidente_mesa = models.CharField('presidente da mesa', max_length=150, blank=True)
    secretario_mesa = models.CharField('secretário', max_length=150, blank=True)
    planejamento = models.ForeignKey('caderno.Reuniao', on_delete=models.PROTECT, null=True, blank=True,
                                     related_name='encontros', verbose_name='reunião de planejamento (caderno)',
                                     help_text='Traz os compromissos de plantio para a ata.')
    texto = models.TextField('texto da ata', blank=True)
    arquivo = models.FileField('ata assinada (foto ou PDF)', upload_to='assembleias/%Y/', blank=True,
                               validators=[_validar_arquivo])
    aviso = models.OneToOneField('atendimento.Aviso', on_delete=models.PROTECT, null=True, blank=True,
                                 related_name='encontro')
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Reunião / assembleia'
        verbose_name_plural = 'Reuniões e assembleias'
        ordering = ['-data', '-pk']

    def __str__(self):
        return self.titulo or f'{self.get_tipo_display()} de {self.data:%d/%m/%Y}'

    def assembleia(self):
        return self.tipo in self.ASSEMBLEIAS

    def travada(self):
        return self.status == self.ASSINADA

    def total_aptos(self):
        return self.aptos if self.aptos is not None else Cooperado.objects.filter(situacao=Cooperado.ATIVO).count()

    def quorum(self):
        return quorum_minimo(self.convocacao, self.total_aptos())

    def presentes(self):
        return self.presencas.filter(presente=True).count()

    def instalada(self):
        """A assembleia só se instala com o quórum do art. 40; as demais reuniões não têm quórum legal."""
        return not self.assembleia() or self.presentes() >= self.quorum()

    def prazo_do_edital(self):
        """Data limite para publicar o edital (10 dias antes da 1ª convocação)."""
        return self.data - timedelta(days=ANTECEDENCIA_EDITAL)

    def edital_no_prazo(self):
        return self.edital_em is None or self.edital_em <= self.prazo_do_edital()


class Presenca(models.Model):
    encontro = models.ForeignKey(Encontro, on_delete=models.CASCADE, related_name='presencas')
    cooperado = models.ForeignKey(Cooperado, on_delete=models.PROTECT, null=True, blank=True,
                                  related_name='presencas')
    nome = models.CharField(max_length=200, help_text='Convidado ou quem não é cooperado.')
    presente = models.BooleanField(default=False)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Presença'
        verbose_name_plural = 'Presenças'
        ordering = ['nome']
        constraints = [models.UniqueConstraint(fields=['encontro', 'cooperado'], name='presenca_unica')]

    def __str__(self):
        return self.nome


class ItemPauta(models.Model):
    encontro = models.ForeignKey(Encontro, on_delete=models.CASCADE, related_name='pauta')
    ordem = models.PositiveSmallIntegerField(default=0)
    titulo = models.CharField('assunto', max_length=250)
    discussao = models.TextField('o que foi tratado', blank=True)
    deliberacao = models.TextField('deliberação', blank=True, help_text='O que foi decidido.')
    favor = models.PositiveIntegerField('votos a favor', null=True, blank=True)
    contra = models.PositiveIntegerField('votos contra', null=True, blank=True)
    abstencoes = models.PositiveIntegerField('abstenções', null=True, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Item da pauta'
        verbose_name_plural = 'Itens da pauta'
        ordering = ['ordem', 'pk']

    def __str__(self):
        return self.titulo
