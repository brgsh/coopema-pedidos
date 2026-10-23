"""
Trator e serviços da cooperativa: equipamentos, manutenção, tabela de serviços e o pedido de serviço.

Cobrança: horas do horímetro × valor por hora do serviço + taxa de deslocamento. Dia parado não é cobrado.
Combustível é custo da COOPEMA: fica registrado para o controle de custos, nunca entra no valor cobrado.

Vistoria da manhã: todo dia, ao chegar no trator e em cada implemento, o operador faz a vistoria (foto, horímetro,
GPS e checklist do equipamento). Sem vistoria aprovada do dia, o equipamento não sai; reprovado, fica parado
(manutenção aberta) até a equipe liberar.

Execução: cada dia de serviço é uma ordem de serviço (OS). O operador registra a saída (antes de se deslocar),
o início no local e o fim, cada um com foto, horímetro, localização GPS e checklist. Se o serviço continua no
dia seguinte com o trator na propriedade, o fim do dia abre a OS do dia seguinte, que começa direto no início.
O valor por hora e a taxa são copiados para o serviço no agendamento; mudar a tabela não altera o que já foi feito.
"""

import os
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone
from simple_history.models import HistoricalRecords

from cooperados.models import Cooperado, Propriedade, Talhao
from fornecimentos.models import Lancamento
from pedidos.models import _validar_arquivo

ZERO = Decimal('0')
EXTENSOES_FOTO = ('.jpg', '.jpeg', '.png', '.heic', '.heif', '.webp')
TAMANHO_MAXIMO_FOTO = 15 * 1024 * 1024


def validar_foto(arquivo):
    if os.path.splitext(arquivo.name.lower())[1] not in EXTENSOES_FOTO:
        raise ValidationError('Envie uma foto (JPG, PNG ou HEIC).')
    if arquivo.size > TAMANHO_MAXIMO_FOTO:
        raise ValidationError('A foto passa de 15 MB.')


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
    """Uma linha só: cobrança e expediente do trator."""

    INTERVALO_MINUTOS = 30  # de quanto em quanto o produtor escolhe o horário

    taxa_deslocamento = models.DecimalField('taxa de deslocamento', default=ZERO, **_dinheiro(),
                                            help_text='Cobrada uma vez por serviço.')
    expediente_inicio = models.TimeField('expediente começa às', default=time(8, 0))
    expediente_fim = models.TimeField('expediente termina às', default=time(19, 0))
    pausa_inicio = models.TimeField('sem atendimento das', default=time(12, 0), null=True, blank=True,
                                    help_text='Intervalo do almoço. Deixe em branco se não houver.')
    pausa_fim = models.TimeField('até as', default=time(14, 0), null=True, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Configuração do trator'
        verbose_name_plural = 'Configuração do trator'

    def __str__(self):
        return 'Configuração do trator'

    @classmethod
    def atual(cls):
        return cls.objects.get_or_create(pk=1)[0]

    def na_pausa(self, hora):
        return bool(self.pausa_inicio and self.pausa_fim and self.pausa_inicio <= hora < self.pausa_fim)

    def horarios(self):
        """Horários de início que o produtor pode escolher (de 30 em 30 minutos, fora da pausa)."""
        lista, atual = [], datetime.combine(datetime.min, self.expediente_inicio)
        fim = datetime.combine(datetime.min, self.expediente_fim)
        while atual < fim:
            if not self.na_pausa(atual.time()):
                lista.append(atual.time())
            atual += timedelta(minutes=self.INTERVALO_MINUTOS)
        return lista

    def descricao_expediente(self):
        texto = f'das {self.expediente_inicio:%H:%M} às {self.expediente_fim:%H:%M}'
        if self.pausa_inicio and self.pausa_fim:
            texto += f', sem atendimento das {self.pausa_inicio:%H:%M} às {self.pausa_fim:%H:%M}'
        return texto


class Servico(models.Model):
    SOLICITADO, AGENDADO, ANDAMENTO, EXECUTADO = 'solicitado', 'agendado', 'andamento', 'executado'
    CONFIRMADO, DIVERGENCIA, CONFERIDO = 'confirmado', 'divergencia', 'conferido'
    RECUSADO, CANCELADO = 'recusado', 'cancelado'
    STATUS = [
        (SOLICITADO, 'Solicitado'),
        (AGENDADO, 'Agendado'),
        (ANDAMENTO, 'Em andamento'),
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
    # O que o produtor pediu. Data limite = até quando ele aceita (folga para a COOPEMA montar a agenda e,
    # no futuro, organizar rotas juntando pedidos próximos).
    data_desejada = models.DateField('data desejada', null=True, blank=True)
    hora_desejada = models.TimeField('horário de início desejado', null=True, blank=True)
    data_limite = models.DateField('pode ser até', null=True, blank=True)
    observacoes = models.TextField('observações', blank=True)
    # Pedido gerado pelo caderno de campo (operação do modelo da cultura para este ciclo).
    ciclo = models.ForeignKey('caderno.Ciclo', on_delete=models.PROTECT, null=True, blank=True,
                              related_name='servicos_trator')
    status = models.CharField('situação', max_length=20, choices=STATUS, default=SOLICITADO)
    motivo = models.CharField('motivo', max_length=500, blank=True, help_text='Da recusa ou do cancelamento.')
    solicitado_em = models.DateTimeField(auto_now_add=True)
    solicitado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')

    # Agenda
    data_agendada = models.DateField('data agendada', null=True, blank=True)
    hora_agendada = models.TimeField('horário agendado', null=True, blank=True)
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
    # Soma das horas de cada dia (do início ao fim do dia). Vazio nos serviços lançados antes das OS diárias.
    horas_trabalhadas = models.DecimalField('horas trabalhadas', null=True, blank=True, **_horas())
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
        if self.horas_trabalhadas is not None:
            return self.horas_trabalhadas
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


# ─── Ordem de serviço diária e checklist ─────────────────────────────────────

class PerguntaChecklist(models.Model):
    """Pergunta que o operador responde. A COOPEMA define o texto e em que momento ela aparece."""

    TIPOS_EQUIPAMENTO = [('', 'Todos os equipamentos'), ('trator', 'Só tratores'), ('implemento', 'Só implementos')]

    SIM_NAO, TEXTO, NUMERO = 'sim_nao', 'texto', 'numero'
    TIPOS = [(SIM_NAO, 'Sim ou não'), (TEXTO, 'Texto curto'), (NUMERO, 'Número')]

    texto = models.CharField('pergunta', max_length=250)
    tipo = models.CharField('tipo de resposta', max_length=10, choices=TIPOS, default=SIM_NAO)
    na_vistoria = models.BooleanField('vistoria da manhã', default=False,
                                      help_text='Todo dia, ao chegar no trator e em cada implemento.')
    tipo_equipamento = models.CharField('na vistoria, vale para', max_length=20, choices=TIPOS_EQUIPAMENTO,
                                        blank=True)
    equipamentos = models.ManyToManyField('Equipamento', blank=True, related_name='perguntas',
                                          verbose_name='na vistoria, só para os equipamentos',
                                          help_text='Deixe sem marcar para valer conforme o campo acima.')
    na_saida = models.BooleanField('antes de sair', default=True)
    no_inicio = models.BooleanField('ao começar', default=True)
    no_fim = models.BooleanField('ao terminar', default=False)
    servicos = models.ManyToManyField(TipoServico, blank=True, related_name='perguntas',
                                      verbose_name='só para os serviços',
                                      help_text='Deixe sem marcar para valer em todos os serviços.')
    obrigatoria = models.BooleanField('obrigatória', default=True)
    esperada = models.CharField('resposta esperada', max_length=3, blank=True,
                                choices=[('', '—'), ('sim', 'Sim'), ('nao', 'Não')],
                                help_text='Para sim/não: resposta diferente desta gera alerta para a equipe.')
    bloqueia = models.BooleanField('impede de continuar', default=False,
                                   help_text='Resposta diferente da esperada não deixa o operador seguir.')
    ordem = models.PositiveSmallIntegerField(default=0)
    ativa = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Pergunta do checklist'
        verbose_name_plural = 'Perguntas do checklist'
        ordering = ['-ativa', 'ordem', 'pk']

    def __str__(self):
        return self.texto

    @classmethod
    def para(cls, etapa, tipo_servico):
        campo = {Registro.SAIDA: 'na_saida', Registro.INICIO: 'no_inicio', Registro.FIM: 'no_fim'}[etapa]
        perguntas = cls.objects.filter(ativa=True, **{campo: True})
        return perguntas.filter(Q(servicos__isnull=True) | Q(servicos=tipo_servico)).distinct()

    @classmethod
    def da_vistoria(cls, equipamento):
        perguntas = cls.objects.filter(ativa=True, na_vistoria=True, tipo_equipamento__in=('', equipamento.tipo))
        return perguntas.filter(Q(equipamentos__isnull=True) | Q(equipamentos=equipamento)).distinct()


class OrdemServico(models.Model):
    ABERTA, DESLOCAMENTO, EXECUCAO, FINALIZADA = 'aberta', 'deslocamento', 'execucao', 'finalizada'
    STATUS = [(ABERTA, 'Aguardando o operador'), (DESLOCAMENTO, 'Em deslocamento'), (EXECUCAO, 'Em execução'),
              (FINALIZADA, 'Finalizada')]

    servico = models.ForeignKey(Servico, on_delete=models.PROTECT, related_name='ordens')
    dia = models.PositiveSmallIntegerField()
    data = models.DateField()
    precisa_saida = models.BooleanField(default=True, help_text='Falso quando o trator dormiu na propriedade.')
    status = models.CharField('situação', max_length=20, choices=STATUS, default=ABERTA)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Ordem de serviço'
        verbose_name_plural = 'Ordens de serviço'
        ordering = ['servico', 'dia']
        constraints = [models.UniqueConstraint(fields=['servico', 'dia'], name='os_unica_por_dia')]

    def __str__(self):
        return f'OS {self.numero()}'

    def numero(self):
        return f'{self.servico.protocolo()}-{self.dia}'

    def registro(self, etapa):
        return next((r for r in self.registros.all() if r.etapa == etapa), None)

    def proxima_etapa(self):
        feitas = {r.etapa for r in self.registros.all()}
        if self.precisa_saida and Registro.SAIDA not in feitas:
            return Registro.SAIDA
        if Registro.INICIO not in feitas:
            return Registro.INICIO
        if Registro.FIM not in feitas:
            return Registro.FIM
        return None

    def horas(self):
        inicio, fim = self.registro(Registro.INICIO), self.registro(Registro.FIM)
        return fim.horimetro - inicio.horimetro if inicio and fim else None

    def alertas(self):
        return any(r.alerta for r in self.registros.all())


class Registro(models.Model):
    SAIDA, INICIO, FIM = 'saida', 'inicio', 'fim'
    ETAPAS = [(SAIDA, 'Saída'), (INICIO, 'Início no local'), (FIM, 'Fim do dia')]

    ordem = models.ForeignKey(OrdemServico, on_delete=models.PROTECT, related_name='registros')
    etapa = models.CharField(max_length=10, choices=ETAPAS)
    em = models.DateTimeField('recebido em', auto_now_add=True)
    # Hora do celular no momento do registro. Sem internet no campo, o envio pode chegar bem depois.
    capturado_em = models.DateTimeField('registrado no celular em', null=True, blank=True)
    # Identificador gerado no celular: reenviar o mesmo registro não duplica.
    chave = models.CharField(max_length=40, unique=True, null=True, blank=True, editable=False)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    horimetro = models.DecimalField('horímetro', **_horas())
    latitude = models.DecimalField(max_digits=9, decimal_places=6,
                                   validators=[MinValueValidator(-90), MaxValueValidator(90)])
    longitude = models.DecimalField(max_digits=9, decimal_places=6,
                                    validators=[MinValueValidator(-180), MaxValueValidator(180)])
    precisao = models.PositiveIntegerField('precisão do GPS (m)', null=True, blank=True)
    foto_trator = models.FileField('foto do trator', upload_to='trator/os/%Y/%m/', validators=[validar_foto])
    foto_horimetro = models.FileField('foto do horímetro', upload_to='trator/os/%Y/%m/', blank=True,
                                      validators=[validar_foto])
    # Cópia das perguntas e respostas: mudar o checklist depois não altera o que foi respondido.
    checklist = models.JSONField(default=list, blank=True)
    alerta = models.BooleanField(default=False, help_text='Alguma resposta diferente da esperada.')
    observacoes = models.TextField('observações', blank=True)
    combustivel_litros = models.DecimalField('combustível abastecido (litros)', null=True, blank=True, **_horas())
    combustivel_valor = models.DecimalField('combustível (R$)', null=True, blank=True, **_dinheiro())
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Registro da ordem de serviço'
        verbose_name_plural = 'Registros das ordens de serviço'
        ordering = ['ordem', 'em']
        constraints = [models.UniqueConstraint(fields=['ordem', 'etapa'], name='registro_unico_por_etapa')]

    def __str__(self):
        return f'{self.ordem} — {self.get_etapa_display()}'

    def quando(self):
        return self.capturado_em or self.em

    def enviado_depois(self):
        """Chegou ao servidor mais de 10 minutos depois de registrado (sem internet no local)."""
        return self.capturado_em is not None and (self.em - self.capturado_em).total_seconds() > 600

    def mapa(self):
        return f'https://www.google.com/maps?q={self.latitude},{self.longitude}'


class Vistoria(models.Model):
    """Vistoria da manhã de um equipamento. Vale a mais recente do dia (refeita depois que a equipe libera)."""

    equipamento = models.ForeignKey(Equipamento, on_delete=models.PROTECT, related_name='vistorias')
    data = models.DateField()
    em = models.DateTimeField('recebida em', auto_now_add=True)
    capturado_em = models.DateTimeField('feita no celular em', null=True, blank=True)
    chave = models.CharField(max_length=40, unique=True, null=True, blank=True, editable=False)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    horimetro = models.DecimalField('horímetro', null=True, blank=True, **_horas())
    latitude = models.DecimalField(max_digits=9, decimal_places=6,
                                   validators=[MinValueValidator(-90), MaxValueValidator(90)])
    longitude = models.DecimalField(max_digits=9, decimal_places=6,
                                    validators=[MinValueValidator(-180), MaxValueValidator(180)])
    precisao = models.PositiveIntegerField('precisão do GPS (m)', null=True, blank=True)
    foto = models.FileField('foto do equipamento', upload_to='trator/vistorias/%Y/%m/', validators=[validar_foto])
    foto_horimetro = models.FileField('foto do horímetro', upload_to='trator/vistorias/%Y/%m/', blank=True,
                                      validators=[validar_foto])
    checklist = models.JSONField(default=list, blank=True)
    alerta = models.BooleanField(default=False, help_text='Alguma resposta diferente da esperada.')
    reprovada = models.BooleanField(default=False, help_text='Resposta que impede o uso: equipamento parado.')
    manutencao = models.OneToOneField(Manutencao, on_delete=models.PROTECT, null=True, blank=True,
                                      related_name='vistoria', help_text='Aberta pela reprovação.')
    observacoes = models.TextField('observações', blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Vistoria da manhã'
        verbose_name_plural = 'Vistorias da manhã'
        ordering = ['-data', '-em']

    def __str__(self):
        return f'Vistoria {self.equipamento} {self.data:%d/%m/%Y}'

    def quando(self):
        return self.capturado_em or self.em

    def enviado_depois(self):
        return self.capturado_em is not None and (self.em - self.capturado_em).total_seconds() > 600

    def mapa(self):
        return f'https://www.google.com/maps?q={self.latitude},{self.longitude}'

    @classmethod
    def do_dia(cls, equipamento, dia):
        """A vistoria que vale no dia (a mais recente), ou None."""
        return cls.objects.filter(equipamento=equipamento, data=dia).order_by('-em').first()
