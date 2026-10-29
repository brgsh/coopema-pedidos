"""
Reuniões e assembleias da cooperativa: convocação (edital), lista de presença, pauta, deliberações e ata.

Os modelos de edital e de ata vêm pré-preenchidos com os dados da cooperativa e do encontro e seguem a Lei 5.764/71
(edital: art. 38 e 40; quórum: art. 40; assembleia ordinária: art. 44; extraordinária: art. 46). O estatuto
da cooperativa pode pedir mais, então cada modelo é editável e a conferência final é com o estatuto e a assessoria
jurídica.
"""

from datetime import date, timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from simple_history.models import HistoricalRecords

from cooperados.models import Cooperado
from pedidos.models import _validar_arquivo

PRIMEIRA, SEGUNDA, TERCEIRA = 1, 2, 3
ORDINAIS = {PRIMEIRA: 'primeira', SEGUNDA: 'segunda', TERCEIRA: 'terceira'}
ANTECEDENCIA_EDITAL = 10  # dias corridos (Lei 5.764/71, art. 38, §1º)
MINIMO_TERCEIRA = 10  # associados (art. 40, III da Lei; art. 20 do Estatuto)
INTERVALO_CHAMADAS = timedelta(hours=1)  # intervalo mínimo entre as chamadas (Estatuto, art. 19, § 4º, c)
CONSELHEIROS_ADMINISTRACAO = 4  # Conselho de Administração (Estatuto, art. 33)
MINIMO_FISCAL = 3  # participação mínima nas reuniões do Conselho Fiscal (Estatuto, art. 43)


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
        (ADMINISTRACAO, 'Reunião do Conselho de Administração'),
        (FISCAL, 'Reunião do Conselho Fiscal'),
        (PLANEJAMENTO, 'Reunião de planejamento de plantio'),
        (INFORMATIVA, 'Reunião geral com os cooperados'),
    ]
    ASSEMBLEIAS = (AGO, AGE)
    COM_QUORUM = (AGO, AGE, ADMINISTRACAO, FISCAL)
    CONSELHOS = (ADMINISTRACAO, FISCAL)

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
    aptos = models.PositiveIntegerField('associados existentes na data do edital', null=True, blank=True,
                                        help_text='Base do quórum (Estatuto, art. 19 e 20). Em branco: os associados '
                                                  'cadastrados (ativos e afastados) hoje.')
    ca_deliberou_em = models.DateField('Conselho de Administração deliberou a convocação em', null=True, blank=True,
                                       help_text='A assembleia é convocada pelo presidente após deliberação do '
                                                 'Conselho de Administração (Estatuto, art. 18).')
    extraordinaria = models.BooleanField('reunião extraordinária', default=False,
                                         help_text='Conselhos: as ordinárias são mensais (art. 35 e 43).')
    coordenador_contas = models.CharField('coordenador da prestação de contas', max_length=150, blank=True,
                                          help_text='Indicado pelo plenário (art. 25).')
    secretario_contas = models.CharField('secretário do coordenador', max_length=150, blank=True)
    comissao_ata = models.TextField('comissão de associados que assina a ata', blank=True,
                                    help_text='Um nome por linha, designados pela assembleia (art. 27).')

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

    def exige_quorum(self):
        return self.tipo in self.COM_QUORUM

    def total_aptos(self):
        if self.aptos is not None:
            return self.aptos
        return Cooperado.objects.exclude(situacao=Cooperado.DESLIGADO).count()

    def quorum(self):
        if self.tipo == self.ADMINISTRACAO:
            return CONSELHEIROS_ADMINISTRACAO // 2 + 1  # maioria dos membros (art. 35, II)
        if self.tipo == self.FISCAL:
            return MINIMO_FISCAL
        return quorum_minimo(self.convocacao, self.total_aptos())

    def regra_do_quorum(self):
        if self.tipo == self.ADMINISTRACAO:
            return f'maioria dos {CONSELHEIROS_ADMINISTRACAO} membros do Conselho de Administração (art. 35, II)'
        if self.tipo == self.FISCAL:
            return f'participação mínima de {MINIMO_FISCAL} membros do Conselho Fiscal (art. 43)'
        return f'quórum de instalação da {ORDINAIS[self.convocacao]} chamada (art. 20)'

    def presentes(self):
        return self.presencas.filter(presente=True).count()

    def instalada(self):
        """Assembleias e conselhos só se instalam com o quórum do estatuto; as demais reuniões não têm quórum."""
        return not self.exige_quorum() or self.presentes() >= self.quorum()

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
    justificativa = models.CharField('justificativa da ausência', max_length=200, blank=True,
                                     help_text='Conselho de Administração: perde o cargo quem faltar sem justificativa a '
                                               '3 reuniões ordinárias seguidas ou a 6 intercaladas no ano (art. 35).')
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
    exclusiva = models.BooleanField('matéria do art. 31', default=False,
                                    help_text='Competência exclusiva da assembleia extraordinária: a validade exige os '
                                              'votos de 2/3 dos associados presentes.')
    secreta = models.BooleanField('votação secreta', default=False)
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


class ReuniaoPreparatoria(models.Model):
    """
    Reunião preparatória de um setor antes da assembleia (Estatuto, art. 19): mesma ordem do dia, no mesmo edital, sem
    caráter deliberativo, convocada com 10 dias de antecedência e até 1 mês antes da assembleia.
    """

    encontro = models.ForeignKey(Encontro, on_delete=models.CASCADE, related_name='preparatorias')
    setor = models.ForeignKey('cooperados.Setor', on_delete=models.PROTECT, related_name='preparatorias')
    data = models.DateField()
    hora = models.TimeField(null=True, blank=True)
    local = models.CharField(max_length=250, blank=True)
    realizada = models.BooleanField(default=False)
    observacoes = models.CharField('observações', max_length=300, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Reunião preparatória'
        verbose_name_plural = 'Reuniões preparatórias'
        ordering = ['data', 'hora', 'setor__nome']
        constraints = [models.UniqueConstraint(fields=['encontro', 'setor'], name='preparatoria_unica_por_setor')]

    def __str__(self):
        return f'{self.setor} — {self.data:%d/%m/%Y}'


class Livro(models.Model):
    """
    Livros da cooperativa (Estatuto, art. 47). Os do inciso I levam termos de abertura e encerramento subscritos pelo
    Presidente; os fiscais e contábeis, autenticação pela autoridade competente. Pode ser livro de folhas soltas, fichas ou
    sistema informatizado (parágrafo único).
    """

    MATRICULA, PRESENCA, ATAS_AG, ATAS_CA, ATAS_CF, FISCAIS, CONTABEIS = (
        'matricula', 'presenca', 'atas_ag', 'atas_ca', 'atas_cf', 'fiscais', 'contabeis')
    TIPOS = [(MATRICULA, 'Matrícula'), (PRESENCA, 'Presença de associados às Assembleias Gerais'),
             (ATAS_AG, 'Atas das Assembleias Gerais'), (ATAS_CA, 'Atas do Conselho de Administração'),
             (ATAS_CF, 'Atas do Conselho Fiscal'), (FISCAIS, 'Livros fiscais'), (CONTABEIS, 'Livros contábeis')]
    COM_TERMOS = (MATRICULA, PRESENCA, ATAS_AG, ATAS_CA, ATAS_CF)
    A_AUTENTICAR = (FISCAIS, CONTABEIS)
    FORMATOS = [('encadernado', 'Encadernado'), ('folhas_soltas', 'Folhas soltas'), ('fichas', 'Fichas'),
                ('informatizado', 'Sistema informatizado')]

    tipo = models.CharField(max_length=20, choices=TIPOS)
    numero = models.PositiveSmallIntegerField('nº do livro', default=1)
    formato = models.CharField(max_length=20, choices=FORMATOS, default='encadernado')
    aberto_em = models.DateField('termo de abertura em', null=True, blank=True)
    encerrado_em = models.DateField('termo de encerramento em', null=True, blank=True)
    autenticado_em = models.DateField('autenticado em', null=True, blank=True)
    folhas = models.PositiveIntegerField('nº de folhas', null=True, blank=True)
    observacoes = models.CharField('observações', max_length=250, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Livro'
        verbose_name_plural = 'Livros'
        ordering = ['tipo', 'numero']
        constraints = [models.UniqueConstraint(fields=['tipo', 'numero'], name='livro_unico')]

    def __str__(self):
        return f'{self.get_tipo_display()} — livro {self.numero}'

    def em_uso(self):
        return self.encerrado_em is None

    def regular(self):
        """Termo de abertura (incisos I) ou autenticação (II) feitos."""
        if self.tipo in self.COM_TERMOS:
            return self.aberto_em is not None
        return self.autenticado_em is not None

    def clean(self):
        if self.encerrado_em and not self.aberto_em and self.tipo in self.COM_TERMOS:
            raise ValidationError('Não há termo de encerramento sem termo de abertura.')
        if self.aberto_em and self.encerrado_em and self.encerrado_em < self.aberto_em:
            raise ValidationError('O encerramento é anterior à abertura.')
