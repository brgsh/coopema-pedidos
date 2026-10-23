"""
Solicitações do cooperado à direção (chamados com protocolo) e avisos da COOPEMA com confirmação de ciência.

A conversa de uma solicitação é uma lista de mensagens. Mensagem interna é anotação da equipe e nunca aparece
para o cooperado. Toda mudança de situação vira uma mensagem, para a linha do tempo ficar num lugar só.
"""

from django.conf import settings
from django.db import models
from django.utils import timezone
from simple_history.models import HistoricalRecords

from cooperados.models import Cooperado, GrupoCooperado
from pedidos.models import _validar_arquivo


class Solicitacao(models.Model):
    CATEGORIAS = [
        ('assistencia', 'Assistência técnica'),
        ('equipamento', 'Equipamento'),
        ('trator', 'Trator'),
        ('documentacao', 'Documentação'),
        ('producao', 'Produção'),
        ('financeiro', 'Financeiro'),
        ('reclamacao', 'Reclamação'),
        ('sugestao', 'Sugestão'),
        ('outro', 'Outro assunto'),
    ]
    PRIORIDADES = [('baixa', 'Baixa'), ('normal', 'Normal'), ('alta', 'Alta'), ('urgente', 'Urgente')]

    ABERTA, ANALISE, AGUARDANDO = 'aberta', 'analise', 'aguardando'
    APROVADA, INDEFERIDA, EXECUTADA, ENCERRADA = 'aprovada', 'indeferida', 'executada', 'encerrada'
    STATUS = [
        (ABERTA, 'Aberta'),
        (ANALISE, 'Em análise'),
        (AGUARDANDO, 'Aguardando informações'),
        (APROVADA, 'Aprovada'),
        (INDEFERIDA, 'Indeferida'),
        (EXECUTADA, 'Executada'),
        (ENCERRADA, 'Encerrada'),
    ]
    # Ainda pedem alguma ação da COOPEMA.
    EM_ANDAMENTO = (ABERTA, ANALISE, AGUARDANDO, APROVADA)
    # Fechadas: o cooperado não escreve mais (abre uma nova); a equipe pode reabrir.
    FECHADAS = (INDEFERIDA, ENCERRADA)
    # Mudar para estas exige uma resposta que o cooperado veja.
    PEDEM_JUSTIFICATIVA = (AGUARDANDO, INDEFERIDA)

    ano = models.PositiveSmallIntegerField(editable=False)
    numero = models.PositiveIntegerField(editable=False)
    cooperado = models.ForeignKey(Cooperado, on_delete=models.PROTECT, related_name='solicitacoes')
    categoria = models.CharField(max_length=20, choices=CATEGORIAS)
    assunto = models.CharField(max_length=150)
    prioridade = models.CharField(max_length=10, choices=PRIORIDADES, default='normal')
    status = models.CharField('situação', max_length=20, choices=STATUS, default=ABERTA)
    responsavel = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+',
                                    null=True, blank=True, verbose_name='responsável',
                                    limit_choices_to={'is_staff': True, 'is_active': True})
    prazo = models.DateField('prazo interno', null=True, blank=True,
                             help_text='Data combinada na equipe para dar uma resposta. O cooperado não vê.')
    aberta_em = models.DateTimeField(auto_now_add=True)
    aberta_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    atualizada_em = models.DateTimeField(default=timezone.now)
    # Há algo novo que o outro lado ainda não abriu.
    novidade_cooperado = models.BooleanField(default=False)
    novidade_equipe = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Solicitação'
        verbose_name_plural = 'Solicitações'
        ordering = ['-atualizada_em']
        constraints = [
            models.UniqueConstraint(fields=['ano', 'numero'], name='protocolo_unico'),
        ]

    def __str__(self):
        return f'Protocolo {self.protocolo()}'

    def protocolo(self):
        return f'{self.numero:04d}/{self.ano}'

    def fechada(self):
        return self.status in self.FECHADAS

    def atrasada(self, hoje=None):
        return (self.prazo is not None and self.status in self.EM_ANDAMENTO
                and self.prazo < (hoje or timezone.localdate()))

    def mensagens_do_cooperado(self):
        return self.mensagens.filter(interna=False)


class Mensagem(models.Model):
    solicitacao = models.ForeignKey(Solicitacao, on_delete=models.CASCADE, related_name='mensagens')
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    texto = models.TextField(blank=True)
    anexo = models.FileField(upload_to='atendimento/%Y/', blank=True, validators=[_validar_arquivo])
    interna = models.BooleanField('nota interna', default=False,
                                  help_text='Só a equipe vê. Use para anotações e combinados internos.')
    status_anterior = models.CharField(max_length=20, choices=Solicitacao.STATUS, blank=True)
    status_novo = models.CharField(max_length=20, choices=Solicitacao.STATUS, blank=True)
    criada_em = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Mensagem da solicitação'
        verbose_name_plural = 'Mensagens das solicitações'
        ordering = ['criada_em', 'pk']

    def __str__(self):
        return f'{self.solicitacao} — {self.criada_em:%d/%m/%Y %H:%M}'

    def da_equipe(self):
        return self.autor.is_staff


class Aviso(models.Model):
    TIPOS = [('aviso', 'Aviso'), ('comunicado', 'Comunicado'), ('convocacao', 'Convocação')]

    tipo = models.CharField(max_length=20, choices=TIPOS, default='aviso')
    titulo = models.CharField('título', max_length=150)
    texto = models.TextField()
    evento_em = models.DateTimeField('data e hora', null=True, blank=True,
                                    help_text='Para convocações: quando será a reunião ou assembleia.')
    local = models.CharField(max_length=200, blank=True)
    anexo = models.FileField(upload_to='avisos/%Y/', blank=True, validators=[_validar_arquivo])
    grupo = models.ForeignKey(GrupoCooperado, on_delete=models.PROTECT, related_name='avisos', null=True, blank=True,
                              verbose_name='só para o grupo', help_text='Deixe em branco para todos os cooperados.')
    pede_ciencia = models.BooleanField('pedir confirmação de ciência', default=True,
                                       help_text='O cooperado precisa clicar em "Li e estou ciente".')
    publicado_em = models.DateTimeField(auto_now_add=True)
    publicado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    retirado_em = models.DateTimeField(null=True, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Aviso'
        verbose_name_plural = 'Avisos'
        ordering = ['-publicado_em']

    def __str__(self):
        return self.titulo

    def destinatarios(self):
        cooperados = Cooperado.objects.exclude(situacao=Cooperado.DESLIGADO)
        if self.grupo_id:
            cooperados = cooperados.filter(grupo_id=self.grupo_id)
        return cooperados

    @classmethod
    def para(cls, cooperado):
        """Avisos em vigor que chegam a este cooperado."""
        avisos = cls.objects.filter(retirado_em__isnull=True)
        return avisos.filter(models.Q(grupo__isnull=True) | models.Q(grupo_id=cooperado.grupo_id))


class Ciencia(models.Model):
    aviso = models.ForeignKey(Aviso, on_delete=models.CASCADE, related_name='ciencias')
    cooperado = models.ForeignKey(Cooperado, on_delete=models.PROTECT, related_name='ciencias')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    em = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Confirmação de ciência'
        verbose_name_plural = 'Confirmações de ciência'
        ordering = ['-em']
        constraints = [
            models.UniqueConstraint(fields=['aviso', 'cooperado'], name='ciencia_unica'),
        ]

    def __str__(self):
        return f'{self.cooperado} — {self.aviso}'
