"""
Entregas às escolas estaduais: rotas fixas montadas pela equipe, entregadores terceirizados (frete), a viagem de cada
data de entrega, a confirmação em cada escola (QR único da guia de entrega, quantidades, foto, quem recebeu, GPS só no
momento da confirmação) e as ocorrências, que a escola precisa dar ciência antes do próximo pedido.

A estrutura serve para outras redes depois (SMED): a parada aponta para o cliente que faz pedido.
"""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from simple_history.models import HistoricalRecords

ZERO = Decimal('0')


class Entregador(models.Model):
    """Entregador terceirizado (frete). Entra no sistema e vê só a rota dele; recebe por viagem (extrato)."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='entregador')
    nome = models.CharField(max_length=120)
    documento = models.CharField('CPF/CNPJ', max_length=20, blank=True)
    telefone = models.CharField(max_length=30, blank=True)
    chave_pix = models.CharField('chave PIX', max_length=120, blank=True)
    dados_bancarios = models.CharField('dados bancários', max_length=200, blank=True)
    ativo = models.BooleanField(default=True)
    observacoes = models.TextField('observações', blank=True)
    # Termo de uso da localização (LGPD): só no momento de cada confirmação, só a equipe vê.
    gps_aceito = models.BooleanField('aceitou registrar a localização nas confirmações', null=True, blank=True)
    gps_respondido_em = models.DateTimeField(null=True, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Entregador'
        verbose_name_plural = 'Entregadores'
        ordering = ['nome']

    def __str__(self):
        return self.nome


class Rota(models.Model):
    """Rota fixa (escolas e ordem). Vale até a equipe mudar. Escola sem pedido na semana sai só daquela viagem."""

    nome = models.CharField(max_length=80, unique=True)
    entregador = models.ForeignKey(Entregador, on_delete=models.PROTECT, null=True, blank=True, related_name='rotas')
    valor_frete = models.DecimalField('valor do frete por viagem', max_digits=10, decimal_places=2, default=ZERO,
                                      validators=[MinValueValidator(ZERO)])
    ativa = models.BooleanField(default=True)
    observacoes = models.TextField('observações', blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Rota de entrega'
        verbose_name_plural = 'Rotas de entrega'
        ordering = ['nome']

    def __str__(self):
        return self.nome


class Parada(models.Model):
    rota = models.ForeignKey(Rota, on_delete=models.CASCADE, related_name='paradas')
    cliente = models.OneToOneField('pedidos.Cliente', on_delete=models.PROTECT, related_name='parada_entrega',
                                   verbose_name='escola')
    ordem = models.PositiveSmallIntegerField(default=0)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Escola da rota'
        verbose_name_plural = 'Escolas da rota'
        ordering = ['rota', 'ordem', 'pk']

    def __str__(self):
        return f'{self.rota}: {self.ordem}. {self.cliente}'


class Viagem(models.Model):
    """A rota numa data de entrega. Só entram as escolas da rota com pedido ativo naquela data."""

    ABERTA, EM_ROTA, CONCLUIDA = 'aberta', 'em_rota', 'concluida'
    STATUS = [(ABERTA, 'Aberta'), (EM_ROTA, 'Em rota'), (CONCLUIDA, 'Concluída')]

    rota = models.ForeignKey(Rota, on_delete=models.PROTECT, related_name='viagens')
    data = models.DateField('data de entrega')
    entregador = models.ForeignKey(Entregador, on_delete=models.PROTECT, null=True, blank=True, related_name='viagens')
    valor_frete = models.DecimalField(max_digits=10, decimal_places=2, default=ZERO)
    status = models.CharField(max_length=12, choices=STATUS, default=ABERTA)
    iniciada_em = models.DateTimeField(null=True, blank=True)
    concluida_em = models.DateTimeField(null=True, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Viagem'
        verbose_name_plural = 'Viagens'
        ordering = ['-data', 'rota__nome']
        constraints = [models.UniqueConstraint(fields=['rota', 'data'], name='uma_viagem_por_rota_e_data')]

    def __str__(self):
        return f'{self.rota} — {self.data:%d/%m/%Y}'


class EntregaEscola(models.Model):
    """O que aconteceu em cada escola: confirmada pelo entregador ao ler o QR da guia de entrega."""

    PENDENTE, ENTREGUE, NAO_ENTREGUE = 'pendente', 'entregue', 'nao_entregue'
    STATUS = [(PENDENTE, 'Pendente'), (ENTREGUE, 'Entregue'), (NAO_ENTREGUE, 'Não entregue')]
    GPS_OK, GPS_RECUSADO, GPS_INDISPONIVEL = 'ok', 'recusado', 'indisponivel'
    GPS = [(GPS_OK, 'Registrada'), (GPS_RECUSADO, 'Entregador não autorizou'),
           (GPS_INDISPONIVEL, 'Indisponível no aparelho')]

    viagem = models.ForeignKey(Viagem, on_delete=models.PROTECT, related_name='entregas')
    pedido = models.OneToOneField('pedidos.Pedido', on_delete=models.PROTECT, related_name='entrega_registrada')
    ordem = models.PositiveSmallIntegerField(default=0)
    status = models.CharField(max_length=14, choices=STATUS, default=PENDENTE)
    itens = models.JSONField('quantidades entregues', default=list, blank=True)
    recebedor = models.CharField('recebido por', max_length=120, blank=True)
    foto = models.FileField(upload_to='entregas/%Y/%m/', blank=True)
    confirmada_em = models.DateTimeField(null=True, blank=True)
    capturado_em = models.DateTimeField('feito no celular em', null=True, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    precisao = models.PositiveIntegerField('precisão (m)', null=True, blank=True)
    gps = models.CharField('localização', max_length=14, choices=GPS, blank=True)
    registrada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                       related_name='+')
    chave = models.CharField(max_length=40, unique=True, null=True, blank=True, editable=False)
    aplicada_em = models.DateTimeField('quantidades levadas ao pedido em', null=True, blank=True)
    aplicada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                     related_name='+')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Entrega na escola'
        verbose_name_plural = 'Entregas nas escolas'
        ordering = ['viagem', 'ordem', 'pk']

    def __str__(self):
        return f'{self.pedido.cliente} — {self.viagem.data:%d/%m/%Y}'


class Ocorrencia(models.Model):
    """Fato da entrega que a escola precisa saber. Sem ciência da escola, ela não faz o próximo pedido."""

    FALTA, AVARIADO, RECUSADO, FECHADA, SEM_RECEBEDOR, ATRASO, SEM_GPS, OUTRO = (
        'falta', 'avariado', 'recusado', 'fechada', 'sem_recebedor', 'atraso', 'sem_gps', 'outro')
    TIPOS = [(FALTA, 'Falta de produto'), (AVARIADO, 'Produto avariado'), (RECUSADO, 'Produto recusado pela escola'),
             (FECHADA, 'Escola fechada'), (SEM_RECEBEDOR, 'Ninguém para receber'), (ATRASO, 'Atraso'),
             (SEM_GPS, 'Confirmação sem localização'), (OUTRO, 'Outra')]

    pedido = models.ForeignKey('pedidos.Pedido', on_delete=models.PROTECT, related_name='ocorrencias')
    cliente = models.ForeignKey('pedidos.Cliente', on_delete=models.PROTECT, related_name='ocorrencias')
    entrega = models.ForeignKey(EntregaEscola, on_delete=models.PROTECT, null=True, blank=True,
                                related_name='ocorrencias')
    tipo = models.CharField(max_length=14, choices=TIPOS)
    produto = models.ForeignKey('pedidos.Produto', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    quantidade = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    descricao = models.CharField('descrição', max_length=300, blank=True)
    registrada_em = models.DateTimeField(auto_now_add=True)
    registrada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    ciencia_em = models.DateTimeField('ciência da escola em', null=True, blank=True)
    ciencia_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name='+')
    resposta = models.CharField('observação da escola', max_length=300, blank=True)
    # A escola deu ciência, mas não concorda: a equipe responde (fica no extrato da escola).
    contestada = models.BooleanField('a escola não concorda', default=False)
    resposta_equipe = models.CharField('resposta da COOPEMA', max_length=500, blank=True)
    respondida_em = models.DateTimeField(null=True, blank=True)
    respondida_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                       related_name='+')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Ocorrência da entrega'
        verbose_name_plural = 'Ocorrências das entregas'
        ordering = ['-registrada_em']

    def __str__(self):
        extra = (f' — {self.produto} {self.quantidade.normalize():f}'.replace('.', ',')
                 if self.produto_id and self.quantidade is not None else '')
        return f'{self.get_tipo_display()}{extra}'


# Tipos que o entregador marca na tela (sem localização é automática).
Ocorrencia.DO_ENTREGADOR = [t for t in Ocorrencia.TIPOS if t[0] != Ocorrencia.SEM_GPS]


class PagamentoEntregador(models.Model):
    entregador = models.ForeignKey(Entregador, on_delete=models.PROTECT, related_name='pagamentos')
    data = models.DateField()
    valor = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    descricao = models.CharField('descrição', max_length=200, blank=True)
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    registrado_em = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Pagamento ao entregador'
        verbose_name_plural = 'Pagamentos aos entregadores'
        ordering = ['-data', '-pk']

    def __str__(self):
        return f'{self.entregador} {self.data:%d/%m/%Y} R$ {self.valor}'


class LoteRecibos(models.Model):
    """PDF do scanner (ou fotos do celular) com guias de entrega assinadas. O original fica guardado como veio."""

    arquivo = models.FileField(upload_to='recibos_assinados/lotes/%Y/%m/')
    nome_original = models.CharField(max_length=200)
    hash = models.CharField('SHA-256', max_length=64, unique=True)
    paginas = models.PositiveIntegerField(default=0)
    enviado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    enviado_em = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Lote de recibos escaneados'
        verbose_name_plural = 'Lotes de recibos escaneados'
        ordering = ['-enviado_em']

    def __str__(self):
        return f'{self.nome_original} ({self.paginas} pág.)'


class PaginaRecibo(models.Model):
    """Uma página (guia assinada) do lote. Anexada ao pedido pelo QR lido ou escolhida à mão; o papel fica arquivado."""

    PENDENTE, ANEXADA, DESCARTADA = 'pendente', 'anexada', 'descartada'
    STATUS = [(PENDENTE, 'A identificar'), (ANEXADA, 'Anexada ao pedido'), (DESCARTADA, 'Descartada')]
    QR, MANUAL = 'qr', 'manual'

    lote = models.ForeignKey(LoteRecibos, on_delete=models.PROTECT, related_name='paginas_do_lote')
    numero = models.PositiveIntegerField('página')
    arquivo = models.FileField('página (PDF ou imagem)', upload_to='recibos_assinados/paginas/%Y/%m/')
    imagem = models.FileField('imagem para leitura', upload_to='recibos_assinados/imagens/%Y/%m/', blank=True)
    pedido = models.ForeignKey('pedidos.Pedido', on_delete=models.PROTECT, null=True, blank=True,
                               related_name='recibos_assinados')
    codigo = models.CharField('QR lido', max_length=40, blank=True)
    como = models.CharField(max_length=8, choices=[(QR, 'Pelo QR'), (MANUAL, 'Escolhido à mão')], blank=True)
    status = models.CharField(max_length=12, choices=STATUS, default=PENDENTE)
    decidido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                     related_name='+')
    decidido_em = models.DateTimeField(null=True, blank=True)
    observacao = models.CharField('observação', max_length=200, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Recibo assinado (página)'
        verbose_name_plural = 'Recibos assinados (páginas)'
        ordering = ['lote', 'numero']
        constraints = [models.UniqueConstraint(fields=['lote', 'numero'], name='pagina_unica_no_lote')]

    def __str__(self):
        return f'{self.lote.nome_original} p.{self.numero}'


# ─── Frete da SMED: transportadora terceirizada, cobrada por kg entregue ─────

class Transportadora(models.Model):
    """Empresa que faz as rotas da SMED (frete terceirizado, cobrado por kg entregue)."""

    nome = models.CharField(max_length=150)
    documento = models.CharField('CNPJ/CPF', max_length=20, blank=True)
    email = models.EmailField('e-mail (recebe recibos e romaneios)', blank=True)
    telefone = models.CharField(max_length=30, blank=True)
    rede = models.ForeignKey('recibos.Rede', on_delete=models.PROTECT, related_name='transportadoras')
    ativa = models.BooleanField(default=True)
    observacoes = models.TextField('observações', blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Transportadora'
        verbose_name_plural = 'Transportadoras'
        ordering = ['nome']

    def __str__(self):
        return self.nome


class PrecoFrete(models.Model):
    transportadora = models.ForeignKey(Transportadora, on_delete=models.PROTECT, related_name='precos')
    preco_kg = models.DecimalField('R$ por kg entregue', max_digits=10, decimal_places=4,
                                   validators=[MinValueValidator(ZERO)])
    inicio = models.DateField('vale a partir de')
    fim = models.DateField('até', null=True, blank=True)
    fonte = models.CharField('contrato/proposta', max_length=200, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Preço do frete por kg'
        verbose_name_plural = 'Preços do frete por kg'
        ordering = ['-inicio']

    def __str__(self):
        return f'{self.transportadora}: R$ {self.preco_kg}/kg desde {self.inicio:%d/%m/%Y}'


class PesoProduto(models.Model):
    """Peso de uma unidade do produto (maço, unidade, dúzia...) segundo o termo de referência da SMED."""

    rede = models.ForeignKey('recibos.Rede', on_delete=models.PROTECT, related_name='pesos_de_produto')
    produto = models.ForeignKey('pedidos.Produto', on_delete=models.PROTECT, related_name='+')
    unidade = models.CharField('unidade (como no recibo)', max_length=10, help_text='Ex.: UN, MC, DZ.')
    kg_por_unidade = models.DecimalField('kg por unidade', max_digits=10, decimal_places=4,
                                         validators=[MinValueValidator(Decimal('0.0001'))])
    fonte = models.CharField('item do termo de referência', max_length=200, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Peso do produto (termo de referência)'
        verbose_name_plural = 'Pesos dos produtos (termo de referência)'
        ordering = ['produto__nome']
        constraints = [models.UniqueConstraint(fields=['rede', 'produto', 'unidade'], name='peso_unico')]

    def __str__(self):
        return f'{self.produto} ({self.unidade}) = {self.kg_por_unidade} kg'


class ApuracaoFrete(models.Model):
    """Fechamento do frete de um período: kg entregues por rota × R$/kg, mais os ajustes acertados com a empresa."""

    transportadora = models.ForeignKey(Transportadora, on_delete=models.PROTECT, related_name='apuracoes')
    inicio = models.DateField()
    fim = models.DateField()
    kg = models.DecimalField(max_digits=12, decimal_places=3)
    preco_kg = models.DecimalField(max_digits=10, decimal_places=4)
    valor_kg = models.DecimalField('valor pelos kg', max_digits=12, decimal_places=2)
    ajustes = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    valor = models.DecimalField('valor a pagar', max_digits=12, decimal_places=2)
    detalhe = models.JSONField(default=dict)
    fechada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    fechada_em = models.DateTimeField(auto_now_add=True)
    cancelada_em = models.DateTimeField(null=True, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Apuração do frete'
        verbose_name_plural = 'Apurações do frete'
        ordering = ['-inicio']

    def __str__(self):
        return f'{self.transportadora} {self.inicio:%d/%m} a {self.fim:%d/%m/%Y}: R$ {self.valor}'


class AjusteFrete(models.Model):
    """Ocorrência da SMED acertada entre a cooperativa e a transportadora: kg ou valor a mais (+) ou a menos (−)."""

    transportadora = models.ForeignKey(Transportadora, on_delete=models.PROTECT, related_name='ajustes')
    data = models.DateField('data da entrega')
    rota = models.PositiveSmallIntegerField('rota', null=True, blank=True)
    kg = models.DecimalField('kg (+/−)', max_digits=10, decimal_places=3, null=True, blank=True)
    valor = models.DecimalField('R$ (+/−)', max_digits=10, decimal_places=2, null=True, blank=True)
    motivo = models.CharField(max_length=300)
    apuracao = models.ForeignKey(ApuracaoFrete, on_delete=models.PROTECT, null=True, blank=True,
                                 related_name='ajustes_incluidos')
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    registrado_em = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Ajuste do frete'
        verbose_name_plural = 'Ajustes do frete'
        ordering = ['data', 'pk']

    def __str__(self):
        return f'{self.data:%d/%m} rota {self.rota or "—"}: {self.motivo}'
