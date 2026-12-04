"""
Protocolos das NF-e da SMED na Prefeitura de Gravataí (portal de autoatendimento, processos digitais).

- Protocolo: a preparação de uma NF-e para protocolar (uma nota por processo): o texto do formulário, os recibos
  escaneados anexados e o número do processo que o portal devolveu. Quem confirma no portal é uma pessoa.
- Certidão: as certidões da COOPEMA (federal, FGTS, trabalhista, estadual, municipal) com validade; as vigentes
  vão no pacote do protocolo.
- Processo e trâmites: importados do portal (arquivo gerado no computador de quem está logado) — só leitura.
  "Encerrado" no portal NÃO quer dizer pago: o que vale é a movimentação.
"""
from django.conf import settings
from django.db import models
from simple_history.models import HistoricalRecords

EXTENSOES = ('.pdf', '.jpg', '.jpeg', '.png')


def validar_arquivo(arquivo):
    from django.core.exceptions import ValidationError
    if not arquivo.name.lower().endswith(EXTENSOES):
        raise ValidationError('Envie PDF ou imagem (JPG/PNG).')
    if arquivo.size > 15 * 1024 * 1024:
        raise ValidationError('O arquivo passa de 15 MB.')


class Certidao(models.Model):
    FEDERAL, FGTS, TRABALHISTA, ESTADUAL, MUNICIPAL, OUTRA = 'federal', 'fgts', 'trabalhista', 'estadual', 'municipal', 'outra'
    TIPOS = [(FEDERAL, 'CND Federal (Receita Federal e PGFN)'), (FGTS, 'CRF do FGTS'),
             (TRABALHISTA, 'CNDT (débitos trabalhistas)'), (ESTADUAL, 'CND Estadual (RS)'),
             (MUNICIPAL, 'CND Municipal (Gravataí)'), (OUTRA, 'Outra')]

    tipo = models.CharField(max_length=20, choices=TIPOS)
    descricao = models.CharField('descrição', max_length=150, blank=True, help_text='Para "Outra": qual certidão.')
    emissao = models.DateField('emitida em')
    validade = models.DateField('válida até')
    arquivo = models.FileField(upload_to='certidoes/%Y/', validators=[validar_arquivo])
    enviada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    enviada_em = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Certidão da COOPEMA'
        verbose_name_plural = 'Certidões da COOPEMA'
        ordering = ['tipo', '-validade']

    def __str__(self):
        nome = self.descricao if self.tipo == self.OUTRA and self.descricao else self.get_tipo_display()
        return f'{nome} (válida até {self.validade:%d/%m/%Y})'


class Protocolo(models.Model):
    nota = models.OneToOneField('fiscal.Nota', on_delete=models.PROTECT, related_name='protocolo_prefeitura')
    texto = models.TextField('texto do protocolo')
    processo = models.CharField('nº do processo', max_length=20, blank=True, help_text='Como o portal mostra: 179965/2026.')
    protocolado_em = models.DateField(null=True, blank=True)
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Protocolo na prefeitura'
        verbose_name_plural = 'Protocolos na prefeitura'
        ordering = ['-criado_em']

    def __str__(self):
        return f'Protocolo da NF-e {self.nota.numero}' + (f' — processo {self.processo}' if self.processo else '')


class AnexoProtocolo(models.Model):
    RECIBO, OUTRO = 'recibo', 'outro'
    TIPOS = [(RECIBO, 'Recibo assinado (escaneado)'), (OUTRO, 'Outro documento')]

    protocolo = models.ForeignKey(Protocolo, on_delete=models.CASCADE, related_name='anexos')
    tipo = models.CharField(max_length=10, choices=TIPOS, default=RECIBO)
    arquivo = models.FileField(upload_to='protocolos/%Y/', validators=[validar_arquivo])
    nome_original = models.CharField(max_length=200)
    enviado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    enviado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['tipo', 'enviado_em']

    def __str__(self):
        return self.nome_original


class Processo(models.Model):
    numero = models.CharField('processo', max_length=20, unique=True)
    procodigo = models.PositiveIntegerField('código interno no portal', null=True, blank=True)
    assunto = models.CharField(max_length=150, blank=True)
    subassunto = models.CharField(max_length=250, blank=True)
    situacao = models.CharField('situação no portal', max_length=40, blank=True)
    abertura = models.DateTimeField(null=True, blank=True)
    encerramento = models.DateTimeField(null=True, blank=True)
    pendente_requerente = models.BooleanField('pendente da COOPEMA', default=False)
    ultimo_tramite = models.TextField('último trâmite', blank=True)
    ultimo_tramite_em = models.DateTimeField(null=True, blank=True)
    nf_numero = models.PositiveBigIntegerField('NF informada', null=True, blank=True)
    nf_valor = models.DecimalField('valor informado', max_digits=14, decimal_places=2, null=True, blank=True)
    empenho = models.CharField(max_length=40, blank=True)
    contrato = models.CharField(max_length=60, blank=True)
    periodo = models.CharField('período', max_length=40, blank=True)
    nota = models.ForeignKey('fiscal.Nota', on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='processos_prefeitura')
    ligacao = models.CharField('como foi ligado à NF-e', max_length=20, blank=True)
    aviso = models.CharField(max_length=250, blank=True)
    dados = models.JSONField('como veio do portal', default=dict, blank=True)
    atualizado_em = models.DateTimeField(auto_now=True)
    history = HistoricalRecords(excluded_fields=['dados', 'atualizado_em'])

    class Meta:
        verbose_name = 'Processo na prefeitura'
        verbose_name_plural = 'Processos na prefeitura'
        ordering = ['-abertura']

    def __str__(self):
        return f'Processo {self.numero}'

    @property
    def ultima_movimentacao(self):
        return self.ultimo_tramite_em or self.abertura


class Tramite(models.Model):
    processo = models.ForeignKey(Processo, on_delete=models.CASCADE, related_name='tramites')
    sequencia = models.PositiveIntegerField()
    data_hora = models.DateTimeField(null=True, blank=True)
    tipo = models.CharField(max_length=120, blank=True)
    descricao = models.TextField(blank=True)
    dados = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['processo', 'sequencia']
        constraints = [models.UniqueConstraint(fields=['processo', 'sequencia'], name='tramite_unico')]


class Importacao(models.Model):
    """Cada atualização dos processos: leitura automática do portal (arquivo='portal') ou arquivo enviado."""
    ANDAMENTO, OK, ERRO = 'andamento', 'ok', 'erro'
    SITUACOES = [(ANDAMENTO, 'Em andamento'), (OK, 'Concluída'), (ERRO, 'Com erro')]

    quando = models.DateTimeField(auto_now_add=True)
    por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+',
                            help_text='Em branco: leitura automática.')
    arquivo = models.CharField(max_length=200)
    gerado_em = models.DateTimeField('arquivo gerado em', null=True, blank=True)
    situacao = models.CharField(max_length=10, choices=SITUACOES, default=OK)
    erro = models.TextField(blank=True)
    resumo = models.JSONField(default=dict)

    class Meta:
        ordering = ['-quando']
