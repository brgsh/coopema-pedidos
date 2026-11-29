"""
Recibos de entrega às escolas (emissão). Gestão dos recibos assinados, escaneados e protocolados é outro módulo.

Separação de conceitos (nada disto é deduzido do nome da escola):
- Rede: quem compra e define o modelo do documento (SMED de Gravataí, escolas estaduais do RS...).
- Escola: o prédio que recebe. Pode receber em mais de uma modalidade; nomes usados nas planilhas ficam como
  nomes alternativos, que só valem depois de confirmados por uma pessoa.
- Modalidade: o programa/grupo de atendimento (EMEF, EJA, EMEI, Quilombolas, Filantrópicas...), com a coluna que marca
  no recibo e, se houver, o programa da NF-e em que é faturada.
- Rota: roteiro de entrega da rede. A escola tem rota-padrão; a entrega guarda a rota efetiva do dia.
- Entrega: o que uma escola recebe numa data, numa modalidade (quantidade original e ajustada, com motivo).
- Modelo de recibo: layout versionado por rede. Sem modelo publicado, a rede não emite (nunca usa o de outra rede).
- Recibo: número controlado, cópia congelada dos dados (snapshot + hash). Reimprimir usa a cópia, nunca recalcula.
"""

import unicodedata

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.db.models import Q
from simple_history.models import HistoricalRecords
from .regularizacao_models import ReferenciaNota, RegularizacaoFiscal, AlocacaoFiscal, HistoricoRegularizacao


def normalizar(texto):
    """Comparação de nomes: sem acento, sem diferença de maiúsculas e de espaços repetidos. NÃO é similaridade."""
    texto = unicodedata.normalize('NFKD', texto or '').encode('ascii', 'ignore').decode()
    return ' '.join(texto.lower().split())


class Rede(models.Model):
    MUNICIPAL_GRAVATAI, ESTADUAL_RS = 'MUNICIPAL_GRAVATAI', 'ESTADUAL_RS'

    codigo = models.CharField('código', max_length=40, unique=True)
    nome = models.CharField(max_length=120)
    comprador = models.ForeignKey('fornecimentos.Comprador', on_delete=models.PROTECT, null=True, blank=True,
                                  related_name='redes_de_recibo', help_text='Órgão que compra (ex.: Município de Gravataí).')
    programa = models.ForeignKey('fornecimentos.Programa', on_delete=models.PROTECT, null=True, blank=True,
                                 related_name='redes_de_recibo')
    ativa = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Rede'
        verbose_name_plural = 'Redes'
        ordering = ['nome']

    def __str__(self):
        return self.nome


class Rota(models.Model):
    rede = models.ForeignKey(Rede, on_delete=models.PROTECT, related_name='rotas')
    numero = models.PositiveSmallIntegerField('número')
    nome = models.CharField(max_length=80, blank=True)
    ativa = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Rota'
        verbose_name_plural = 'Rotas'
        ordering = ['rede', 'numero']
        constraints = [models.UniqueConstraint(fields=['rede', 'numero'], name='rota_unica_na_rede')]

    def __str__(self):
        return f'Rota {self.numero}' + (f' — {self.nome}' if self.nome else '')


class Modalidade(models.Model):
    """Programa/grupo de atendimento. A coluna marcada no recibo vem daqui, nunca do nome da escola."""

    EMEF, EJA, QUILOMBOLA, EMEI, FILANTROPICAS = 'EMEF', 'EJA', 'QUILOMBOLA', 'EMEI', 'FILANTROPICAS'
    COLUNAS = [(EMEF, 'EMEF'), (EJA, 'EJA'), (QUILOMBOLA, 'QUILOMBOLA'), (EMEI, 'EMEI'),
               (FILANTROPICAS, 'FILANTRÓPICAS I E II')]

    rede = models.ForeignKey(Rede, on_delete=models.PROTECT, related_name='modalidades')
    codigo = models.SlugField(max_length=40)
    nome = models.CharField(max_length=80)
    coluna_recibo = models.CharField('coluna marcada no recibo', max_length=20, choices=COLUNAS, blank=True,
                                     help_text='Em branco: a modalidade não tem coluna no modelo (o recibo fica pendente).')
    programa_entrega = models.ForeignKey('fiscal.ProgramaEntrega', on_delete=models.PROTECT, null=True, blank=True,
                                         related_name='modalidades', verbose_name='programa na NF-e',
                                         help_text='Consolidação para faturamento (pode juntar modalidades).')
    rotulos_planilha = models.JSONField(
        'rótulos nas planilhas', default=list, blank=True,
        help_text='Como a planilha chama este grupo (ex.: ["EMEF"]). Correspondência explícita: nada é adivinhado.')
    ordem = models.PositiveSmallIntegerField(default=0)
    ativa = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Modalidade de atendimento'
        verbose_name_plural = 'Modalidades de atendimento'
        ordering = ['rede', 'ordem', 'nome']
        constraints = [models.UniqueConstraint(fields=['rede', 'codigo'], name='modalidade_unica_na_rede')]

    def __str__(self):
        return self.nome


class Escola(models.Model):
    rede = models.ForeignKey(Rede, on_delete=models.PROTECT, related_name='escolas')
    nome = models.CharField('nome oficial', max_length=200)
    endereco = models.CharField('endereço e telefone (como sai no recibo)', max_length=300, blank=True)
    rota_padrao = models.ForeignKey(Rota, on_delete=models.PROTECT, null=True, blank=True, related_name='escolas',
                                    verbose_name='rota-padrão')
    cliente = models.OneToOneField('pedidos.Cliente', on_delete=models.PROTECT, null=True, blank=True,
                                   related_name='escola_de_recibo', help_text='Colégio que usa o sistema (rede estadual).')
    ativa = models.BooleanField(default=True)
    observacoes = models.TextField('observações', blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Escola'
        verbose_name_plural = 'Escolas'
        ordering = ['rede', 'nome']
        constraints = [models.UniqueConstraint(fields=['rede', 'nome'], name='escola_unica_na_rede')]

    def __str__(self):
        return self.nome


class NomeAlternativo(models.Model):
    """Nome usado numa planilha. Só identifica a escola depois de confirmado por alguém."""

    rede = models.ForeignKey(Rede, on_delete=models.PROTECT, related_name='nomes_alternativos')
    escola = models.ForeignKey(Escola, on_delete=models.PROTECT, related_name='nomes_alternativos')
    nome = models.CharField(max_length=200)
    nome_normalizado = models.CharField(max_length=200, editable=False)
    confirmado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    confirmado_em = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Nome alternativo'
        verbose_name_plural = 'Nomes alternativos'
        ordering = ['nome']
        constraints = [models.UniqueConstraint(fields=['rede', 'nome_normalizado'], name='nome_alternativo_unico')]

    def save(self, *args, **kwargs):
        self.nome_normalizado = normalizar(self.nome)
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.nome} → {self.escola}'


class VinculoModalidade(models.Model):
    """A escola recebe nesta modalidade (N:N com validade). `ordem` é a posição no roteiro/numeração."""

    escola = models.ForeignKey(Escola, on_delete=models.PROTECT, related_name='vinculos')
    modalidade = models.ForeignKey(Modalidade, on_delete=models.PROTECT, related_name='vinculos')
    inicio = models.DateField('desde', null=True, blank=True)
    fim = models.DateField('até', null=True, blank=True)
    ordem = models.PositiveIntegerField('ordem no roteiro', default=0)
    rota = models.ForeignKey(Rota, on_delete=models.PROTECT, null=True, blank=True, related_name='vinculos',
                             verbose_name='rota-padrão nesta modalidade',
                             help_text='A mesma escola pode estar em outra rota numa modalidade (ex.: EJA). Vazio: a da escola.')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Vínculo escola–modalidade'
        verbose_name_plural = 'Vínculos escola–modalidade'
        ordering = ['ordem', 'escola__nome']
        constraints = [models.UniqueConstraint(fields=['escola', 'modalidade'], name='vinculo_escola_modalidade_unico')]

    def __str__(self):
        return f'{self.escola} — {self.modalidade}'


class PrecoRede(models.Model):
    """Preço contratado com a rede, com vigência (preço histórico: o recibo guarda o que valia na data)."""

    rede = models.ForeignKey(Rede, on_delete=models.PROTECT, related_name='precos')
    produto = models.ForeignKey('pedidos.Produto', on_delete=models.PROTECT, related_name='precos_de_rede')
    modalidade = models.ForeignKey('Modalidade', on_delete=models.PROTECT, null=True, blank=True, related_name='precos',
                                   help_text='Em branco: vale para todas as modalidades da rede. Preenchido: só para esta '
                                             '(e tem prioridade). Preço de uma modalidade nunca é usado em outra.')
    unidade = models.CharField('unidade no recibo', max_length=10, help_text='Como sai no recibo: KG, UN...')
    unidades_aceitas = models.JSONField(
        'unidades aceitas das planilhas', default=list, blank=True,
        help_text='Unidades da SMED que valem este preço além da do recibo (ex.: ["MOLHO"] para um preço em UN). '
                  'Equivalência explícita: sem ela, unidade diferente fica pendente.')
    preco = models.DecimalField('preço unitário', max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    inicio = models.DateField('vale a partir de')
    fim = models.DateField('até', null=True, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Preço contratado'
        verbose_name_plural = 'Preços contratados'
        ordering = ['rede', 'produto__nome', '-inicio']
        constraints = [models.UniqueConstraint(fields=['rede', 'produto', 'modalidade', 'inicio'], name='preco_de_rede_unico'),
                       models.UniqueConstraint(fields=['rede', 'produto', 'inicio'], condition=Q(modalidade__isnull=True),
                                               name='preco_geral_de_rede_unico')]

    def __str__(self):
        return f'{self.produto} {self.unidade} R$ {self.preco} desde {self.inicio:%d/%m/%Y}'


class Importacao(models.Model):
    """Arquivo recebido (guardado como veio, com hash). Reenviar o mesmo arquivo não importa de novo."""

    SEMANA, CADASTROS, SMED = 'semana', 'cadastros', 'smed'
    TIPOS = [(SEMANA, 'Pedidos da semana (planilha consolidada)'), (CADASTROS, 'Cadastro de escolas'),
             (SMED, 'Planilha original da SMED (grupo × produto)')]
    PENDENTE, APLICADA, DESCARTADA = 'pendente', 'aplicada', 'descartada'
    STATUS = [(PENDENTE, 'Aguardando conferência'), (APLICADA, 'Aplicada'), (DESCARTADA, 'Descartada')]

    rede = models.ForeignKey(Rede, on_delete=models.PROTECT, related_name='importacoes')
    tipo = models.CharField(max_length=20, choices=TIPOS)
    arquivo = models.FileField(upload_to='recibos/importacoes/%Y/')
    nome_original = models.CharField(max_length=255)
    sha256 = models.CharField(max_length=64)
    semana = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS, default=PENDENTE)
    resumo = models.JSONField(default=dict, blank=True)
    motivo = models.CharField(max_length=250, blank=True, help_text='Por que esta versão substitui a anterior.')
    criada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    criada_em = models.DateTimeField(auto_now_add=True)
    # Planilhas originais da SMED: lote de recebimento, grupo e produto lidos, e a versão que esta substitui.
    lote = models.ForeignKey('LoteSmed', on_delete=models.PROTECT, null=True, blank=True, related_name='arquivos')
    grupo = models.CharField(max_length=80, blank=True)
    produto = models.CharField(max_length=120, blank=True)
    substitui = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='revisoes',
                                  help_text='Versão anterior da mesma planilha (grupo × produto × competência).')
    revisao = models.PositiveSmallIntegerField('versão', default=1)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Importação'
        verbose_name_plural = 'Importações'
        ordering = ['-criada_em']
        constraints = [models.UniqueConstraint(fields=['rede', 'sha256'], name='importacao_unica_por_arquivo')]

    def __str__(self):
        return f'{self.nome_original} ({self.get_status_display()})'


class Entrega(models.Model):
    """O que uma escola recebe numa data, numa modalidade. A rota é a efetiva do dia (cópia, não referência à padrão)."""

    PROGRAMADA, CANCELADA = 'programada', 'cancelada'
    STATUS = [(PROGRAMADA, 'Programada'), (CANCELADA, 'Cancelada')]

    rede = models.ForeignKey(Rede, on_delete=models.PROTECT, related_name='entregas')
    data = models.DateField()
    escola = models.ForeignKey(Escola, on_delete=models.PROTECT, related_name='entregas')
    modalidade = models.ForeignKey(Modalidade, on_delete=models.PROTECT, related_name='entregas')
    rota = models.ForeignKey(Rota, on_delete=models.PROTECT, null=True, blank=True, related_name='entregas',
                             verbose_name='rota efetiva')
    status = models.CharField(max_length=20, choices=STATUS, default=PROGRAMADA)
    importacao = models.ForeignKey(Importacao, on_delete=models.PROTECT, null=True, blank=True, related_name='entregas')
    motivo = models.CharField('motivo da última alteração', max_length=250, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Entrega'
        verbose_name_plural = 'Entregas'
        ordering = ['data', 'rota__numero', 'escola__nome']
        constraints = [models.UniqueConstraint(fields=['rede', 'data', 'escola', 'modalidade'], name='entrega_unica')]

    def __str__(self):
        return f'{self.escola} — {self.modalidade} — {self.data:%d/%m/%Y}'


class ItemEntrega(models.Model):
    entrega = models.ForeignKey(Entrega, on_delete=models.CASCADE, related_name='itens')
    produto = models.ForeignKey('pedidos.Produto', on_delete=models.PROTECT, related_name='+')
    ordem = models.PositiveSmallIntegerField('ordem na planilha', default=0)
    quantidade_original = models.DecimalField(max_digits=10, decimal_places=3, validators=[MinValueValidator(0)])
    quantidade = models.DecimalField('quantidade ajustada', max_digits=10, decimal_places=3,
                                     validators=[MinValueValidator(0)])
    fonte = models.CharField(max_length=200, blank=True, help_text='Arquivo e célula de onde veio.')
    motivo = models.CharField('motivo do ajuste', max_length=250, blank=True)
    importacao = models.ForeignKey(Importacao, on_delete=models.PROTECT, null=True, blank=True, related_name='itens',
                                   help_text='Planilha (e versão) de onde veio a quantidade original.')
    multiplicador = models.CharField(max_length=10, blank=True, help_text='Coluna da planilha da SMED (ex.: 2 = "2 X").')
    unidade_fonte = models.CharField('unidade na planilha', max_length=20, blank=True)
    quantidade_fonte = models.CharField('valor armazenado na planilha', max_length=40, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Item da entrega'
        verbose_name_plural = 'Itens da entrega'
        ordering = ['ordem', 'produto__nome']
        constraints = [models.UniqueConstraint(fields=['entrega', 'produto'], name='item_de_entrega_unico')]

    def __str__(self):
        return f'{self.produto} {self.quantidade}'


class LoteSmed(models.Model):
    """Planilhas da SMED recebidas juntas para uma competência (ex.: e-mail "Planilhas de entrega Outubro")."""

    PENDENTE, APLICADO, DESCARTADO = 'pendente', 'aplicado', 'descartado'
    STATUS = [(PENDENTE, 'Em conferência'), (APLICADO, 'Aplicado à programação'), (DESCARTADO, 'Descartado')]

    rede = models.ForeignKey(Rede, on_delete=models.PROTECT, related_name='lotes_smed')
    competencia = models.DateField('competência', help_text='Primeiro dia do mês.')
    descricao = models.CharField('fonte', max_length=250, blank=True, help_text='Ex.: e-mail de 24/09/2026.')
    status = models.CharField(max_length=20, choices=STATUS, default=PENDENTE)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)
    aplicado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                     related_name='+')
    aplicado_em = models.DateTimeField(null=True, blank=True)
    resumo = models.JSONField(default=dict, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Lote de planilhas da SMED'
        verbose_name_plural = 'Lotes de planilhas da SMED'
        ordering = ['-criado_em']

    def __str__(self):
        return f'{self.competencia:%m/%Y} — {self.descricao or "lote " + str(self.pk)}'


class DecisaoColuna(models.Model):
    """Coluna (multiplicador) e arredondamento escolhidos por uma pessoa para uma data PENDENTE de uma planilha."""

    ARMAZENADO, INTEIRO = 'armazenado', 'inteiro_mais_proximo'
    ARREDONDAMENTOS = [(ARMAZENADO, 'Valor armazenado na planilha, sem arredondar'),
                       (INTEIRO, 'Inteiro mais próximo por escola (meio para cima)')]

    importacao = models.ForeignKey(Importacao, on_delete=models.PROTECT, related_name='decisoes')
    data = models.DateField()
    multiplicador = models.CharField(max_length=10)
    arredondamento = models.CharField(max_length=30, choices=ARREDONDAMENTOS, default=ARMAZENADO)
    motivo = models.CharField(max_length=250)
    decidido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    decidido_em = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Decisão de coluna'
        verbose_name_plural = 'Decisões de coluna'
        constraints = [models.UniqueConstraint(fields=['importacao', 'data'], name='uma_decisao_por_data')]

    def __str__(self):
        return f'{self.importacao} {self.data:%d/%m}: {self.multiplicador} X'


class NomeProduto(models.Model):
    """Nome do produto numa planilha (ex.: "TEMPERO") ligado ao cadastro, confirmado por uma pessoa."""

    rede = models.ForeignKey(Rede, on_delete=models.PROTECT, related_name='nomes_de_produto')
    nome = models.CharField(max_length=120)
    nome_normalizado = models.CharField(max_length=120, editable=False)
    produto = models.ForeignKey('pedidos.Produto', on_delete=models.PROTECT, related_name='+')
    confirmado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    confirmado_em = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Nome de produto nas planilhas'
        verbose_name_plural = 'Nomes de produto nas planilhas'
        constraints = [models.UniqueConstraint(fields=['rede', 'nome_normalizado'], name='nome_de_produto_unico')]

    def save(self, *args, **kwargs):
        self.nome_normalizado = normalizar(self.nome)
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.nome} → {self.produto}'


class AlteracaoSemana(models.Model):
    """Documento da SMED que muda uma semana (ex.: o .doc de 21/10 para 26/10). Guardado como veio, com hash."""

    rede = models.ForeignKey(Rede, on_delete=models.PROTECT, related_name='alteracoes')
    data = models.DateField('semana')
    documento = models.FileField(upload_to='recibos/alteracoes/%Y/')
    nome_original = models.CharField(max_length=255)
    sha256 = models.CharField(max_length=64)
    fonte = models.CharField(max_length=250, help_text='Ex.: e-mail da SMED de 21/10/2026.')
    criada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    criada_em = models.DateTimeField(auto_now_add=True)
    # Leitura pelo assistente local (recibos/assistente.py): propostas para a pessoa conferir; nada é aplicado sozinho.
    leitura = models.CharField('leitura automática', max_length=300, blank=True,
                               help_text='Situação da leitura do documento pelo assistente.')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Alteração da semana'
        verbose_name_plural = 'Alterações das semanas'
        ordering = ['-data', '-criada_em']
        constraints = [models.UniqueConstraint(fields=['rede', 'sha256'], name='alteracao_unica_por_documento')]

    def __str__(self):
        return f'{self.data:%d/%m/%Y} — {self.nome_original}'


class AlteracaoItem(models.Model):
    """Uma determinação do documento, lançada à mão. Proposta até alguém aplicar (ou descartar)."""

    CANCELAR_PRODUTO, REDUZIR, FIXAR, CANCELAR_ESCOLA, OBSERVAR = (
        'cancelar_produto', 'reduzir', 'fixar', 'cancelar_escola', 'observar')
    AUMENTAR, DIMINUIR = 'aumentar', 'diminuir'
    TIPOS = [(CANCELAR_PRODUTO, 'Cancelar um produto na escola'), (REDUZIR, 'Reduzir proporcionalmente'),
             (FIXAR, 'Entregar uma quantidade (substitui a programada; sem programação, acrescenta)'),
             (AUMENTAR, 'Aumentar uma quantidade (soma à programada)'),
             (DIMINUIR, 'Diminuir uma quantidade (subtrai da programada)'),
             (CANCELAR_ESCOLA, 'Cancelar a entrega da escola'),
             (OBSERVAR, 'Só registrar (divergência/observação)')]
    MANUAL, ASSISTENTE = 'manual', 'assistente'
    ORIGENS = [(MANUAL, 'Lançada à mão'), (ASSISTENTE, 'Lida pelo assistente (conferir)')]
    PROPOSTA, APLICADA, DESCARTADA = 'proposta', 'aplicada', 'descartada'
    STATUS = [(PROPOSTA, 'Proposta'), (APLICADA, 'Aplicada'), (DESCARTADA, 'Descartada')]

    alteracao = models.ForeignKey(AlteracaoSemana, on_delete=models.PROTECT, related_name='itens')
    tipo = models.CharField(max_length=20, choices=TIPOS)
    escola = models.ForeignKey(Escola, on_delete=models.PROTECT, null=True, blank=True, related_name='+',
                               help_text='Vazio só em proposta do assistente que não achou a escola (não se aplica).')
    modalidade = models.ForeignKey(Modalidade, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    produto = models.ForeignKey('pedidos.Produto', on_delete=models.PROTECT, null=True, blank=True, related_name='+',
                                help_text='Vazio em "reduzir" = todos os produtos da escola na semana.')
    fator = models.DecimalField('fator (reduzir)', max_digits=6, decimal_places=4, null=True, blank=True,
                                help_text='Ex.: 0,5 = metade.')
    quantidade = models.DecimalField('quantidade (fixar, aumentar, diminuir)', max_digits=10, decimal_places=3,
                                     null=True, blank=True)
    semana = models.DateField('semana', null=True, blank=True,
                              help_text='Vazio = a semana do documento. Diferente dela, aparece em aviso.')
    ate = models.DateField('até a semana de', null=True, blank=True,
                           help_text='Para determinação que vale por várias semanas (ex.: "fevereiro e março").')
    texto = models.CharField('trecho do documento', max_length=300)
    produto_lido = models.CharField('produto como veio escrito', max_length=120, blank=True,
                                    help_text='Lido pelo assistente; corrigir o produto confirma este nome para a rede.')
    pretendido = models.JSONField('o que o documento pedia', default=dict, blank=True,
                                  help_text='Tipo/quantidade/fator lidos, guardados quando faltou o produto.')
    origem = models.CharField(max_length=12, choices=ORIGENS, default=MANUAL)
    avisos = models.JSONField('pontos a conferir', default=list, blank=True)
    status = models.CharField(max_length=20, choices=STATUS, default=PROPOSTA)
    antes = models.JSONField(default=dict, blank=True)
    depois = models.JSONField(default=dict, blank=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    decidido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                     related_name='+')
    decidido_em = models.DateTimeField(null=True, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Determinação da alteração'
        verbose_name_plural = 'Determinações das alterações'
        ordering = ['alteracao', 'pk']

    def __str__(self):
        return (f'{self.get_tipo_display()}: {self.escola or "escola não identificada"}'
                + (f' — {self.produto}' if self.produto_id else ''))


class EmpenhoSmed(models.Model):
    """
    Nota de empenho da SMED (PDF do sistema da prefeitura), lida por regra (recibos/empenhos.py): o valor reservado,
    por produto, para um grupo de escolas e um período (trimestre). Base do controle de saldo: empenhado × programado.
    """

    rede = models.ForeignKey(Rede, on_delete=models.PROTECT, related_name='empenhos_smed')
    numero = models.CharField('nº do empenho', max_length=20)
    emissao = models.DateField('emissão')
    contrato = models.CharField(max_length=60, blank=True)
    pedido = models.CharField(max_length=60, blank=True)
    ordem_compra = models.CharField('ordem de compra', max_length=60, blank=True)
    valor = models.DecimalField(max_digits=12, decimal_places=2)
    historico = models.TextField('histórico', blank=True)
    modalidade = models.ForeignKey(Modalidade, on_delete=models.PROTECT, null=True, blank=True, related_name='+',
                                   help_text='Grupo de escolas do histórico (EMEFS, EMEIS...).')
    inicio = models.DateField('início do período', null=True, blank=True)
    fim = models.DateField('fim do período', null=True, blank=True)
    complemento = models.BooleanField(default=False, help_text='O histórico diz "complemento" ou "reforço".')
    avisos = models.JSONField('pontos a conferir', default=list, blank=True)
    arquivo = models.FileField(upload_to='recibos/empenhos/%Y/')
    nome_original = models.CharField(max_length=255)
    sha256 = models.CharField(max_length=64)
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    registrado_em = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'empenho da SMED'
        verbose_name_plural = 'empenhos da SMED'
        ordering = ['-emissao', 'numero']
        constraints = [models.UniqueConstraint(fields=['rede', 'numero'], name='empenho_smed_unico')]

    def __str__(self):
        return f'Empenho {self.numero}'


class ItemEmpenhoSmed(models.Model):
    empenho = models.ForeignKey(EmpenhoSmed, on_delete=models.CASCADE, related_name='itens')
    ordem = models.PositiveSmallIntegerField()
    descricao = models.CharField('especificação', max_length=300)
    produto = models.ForeignKey('pedidos.Produto', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    quantidade = models.DecimalField(max_digits=12, decimal_places=3)
    unidade = models.CharField(max_length=20)
    preco = models.DecimalField('preço unitário', max_digits=12, decimal_places=4)
    total = models.DecimalField(max_digits=12, decimal_places=2)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'item do empenho da SMED'
        verbose_name_plural = 'itens dos empenhos da SMED'
        ordering = ['empenho', 'ordem']

    def __str__(self):
        return f'{self.empenho} #{self.ordem} {self.produto or self.descricao[:30]}'


class DocumentosSemana(models.Model):
    """Empenho(s) e NF(s) de uma modalidade numa semana, como vão no cabeçalho do recibo (texto conferido)."""

    rede = models.ForeignKey(Rede, on_delete=models.PROTECT, related_name='documentos')
    data = models.DateField()
    modalidade = models.ForeignKey(Modalidade, on_delete=models.PROTECT, related_name='documentos')
    empenhos = models.CharField(max_length=200, blank=True)
    notas = models.CharField('NF(s)', max_length=200, blank=True)
    fonte = models.CharField(max_length=250, blank=True, help_text='De onde vieram os números (planilha, e-mail, NF-e emitida).')
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                       related_name='+')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Empenhos e NFs da semana'
        verbose_name_plural = 'Empenhos e NFs da semana'
        ordering = ['-data', 'modalidade__ordem']
        constraints = [models.UniqueConstraint(fields=['rede', 'data', 'modalidade'], name='documentos_da_semana_unicos')]

    def __str__(self):
        return f'{self.modalidade} {self.data:%d/%m/%Y}'


class ModeloRecibo(models.Model):
    """Layout versionado por rede. Só um modelo PUBLICADO vale para emitir; versões antigas ficam para reimpressão."""

    RASCUNHO, PUBLICADO, AGUARDANDO, INATIVO = 'rascunho', 'publicado', 'aguardando_modelo', 'inativo'
    STATUS = [(RASCUNHO, 'Rascunho (prévia, não emite)'), (PUBLICADO, 'Publicado'),
              (AGUARDANDO, 'Aguardando o modelo oficial'), (INATIVO, 'Inativo')]
    RENDERIZADORES = [('municipal_gravatai_v1', 'SMED Gravataí — três vias numa folha A4')]

    codigo = models.CharField('código', max_length=40)
    versao = models.PositiveSmallIntegerField('versão', default=1)
    nome = models.CharField(max_length=120)
    rede = models.ForeignKey(Rede, on_delete=models.PROTECT, related_name='modelos')
    status = models.CharField(max_length=20, choices=STATUS, default=RASCUNHO)
    renderizador = models.CharField(max_length=40, choices=RENDERIZADORES, blank=True,
                                    help_text='Layout em código, revisado e testado. Vazio enquanto não há modelo.')
    configuracao = models.JSONField('configuração', default=dict, blank=True,
                                    help_text='Vias, títulos, linhas por via, papel (só chaves conhecidas).')
    vigencia_inicio = models.DateField('vale a partir de', null=True, blank=True)
    vigencia_fim = models.DateField('até', null=True, blank=True)
    publicado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                      related_name='+')
    publicado_em = models.DateTimeField(null=True, blank=True)
    observacoes = models.TextField('observações', blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Modelo de recibo'
        verbose_name_plural = 'Modelos de recibo'
        ordering = ['rede', 'codigo', '-versao']
        constraints = [models.UniqueConstraint(fields=['codigo', 'versao'], name='modelo_versao_unica')]

    def __str__(self):
        return f'{self.nome} v{self.versao} ({self.get_status_display()})'

    def _preservar_versao_usada(self):
        if not self.pk or not Recibo.objects.filter(modelo_id=self.pk).exists():
            return
        anterior=type(self).objects.get(pk=self.pk)
        if any(getattr(anterior,c)!=getattr(self,c) for c in ('codigo','versao','rede_id','renderizador','configuracao')):
            raise ValidationError('Esta versão já foi usada em recibos. Crie uma nova versão para alterar identidade, layout ou configuração; os PDFs originais devem permanecer preservados.')

    def clean(self):
        super().clean()
        self._preservar_versao_usada()

    def save(self,*args,**kwargs):
        with transaction.atomic():
            self._preservar_versao_usada()
            return super().save(*args,**kwargs)


class SequenciaRecibo(models.Model):
    """
    Numeração da rede. ROTEIRO (o que a planilha da COOPEMA faz): cada semana reserva um bloco do tamanho do roteiro e o
    número de cada linha escola–modalidade é o início do bloco + a posição dela; quem não recebe deixa o número vago.
    SEQUENCIAL: só os recibos emitidos, em seguida.
    """

    ROTEIRO, SEQUENCIAL = 'roteiro', 'sequencial'
    MODOS = [(ROTEIRO, 'Bloco por semana, pela posição no roteiro (como a planilha)'),
             (SEQUENCIAL, 'Sequencial, só os emitidos')]

    rede = models.OneToOneField(Rede, on_delete=models.PROTECT, related_name='sequencia')
    proximo = models.PositiveIntegerField('próximo número livre')
    modo = models.CharField(max_length=20, choices=MODOS, default=ROTEIRO)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Numeração de recibos'
        verbose_name_plural = 'Numeração de recibos'

    def __str__(self):
        return f'{self.rede}: próximo {self.proximo}'

    def numero_mais_alto_ocupado(self):
        """Maior número já usado (recibo, emitido ou anulado) ou reservado (bloco de semana) nesta rede."""
        ocupados = list(Recibo.objects.filter(rede_id=self.rede_id).values_list('numero', flat=True).order_by('-numero')[:1])
        ocupados += [b.inicio + b.quantidade - 1 for b in NumeracaoSemana.objects.filter(rede_id=self.rede_id)
                     if b.quantidade]
        return max(ocupados, default=None)

    def save(self, *args, **kwargs):
        # Sem volta: o próximo número nunca cai sobre número já emitido ou reservado (nem por Admin).
        ocupado = self.numero_mais_alto_ocupado()
        if ocupado is not None and self.proximo <= ocupado:
            raise ValidationError(f'O próximo número ({self.proximo}) cairia sobre números já usados ou reservados '
                                  f'(até {ocupado}). Use {ocupado + 1} ou mais.')
        super().save(*args, **kwargs)


class NumeracaoSemana(models.Model):
    """Bloco reservado para a semana (modo roteiro): posição de cada vínculo congelada no momento da reserva."""

    rede = models.ForeignKey(Rede, on_delete=models.PROTECT, related_name='numeracoes')
    data = models.DateField()
    inicio = models.PositiveIntegerField('primeiro número')
    quantidade = models.PositiveIntegerField()
    posicoes = models.JSONField('posição de cada vínculo', default=dict)
    criada_em = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Bloco de numeração da semana'
        verbose_name_plural = 'Blocos de numeração das semanas'
        ordering = ['-data']
        constraints = [models.UniqueConstraint(fields=['rede', 'data'], name='um_bloco_por_semana')]

    def __str__(self):
        return f'{self.data:%d/%m/%Y}: {self.inicio} a {self.inicio + self.quantidade - 1}'


class Recibo(models.Model):
    EMITIDO, ANULADO = 'emitido', 'anulado'
    STATUS = [(EMITIDO, 'Emitido'), (ANULADO, 'Anulado')]

    rede = models.ForeignKey(Rede, on_delete=models.PROTECT, related_name='recibos')
    numero = models.PositiveIntegerField('número')
    entrega = models.ForeignKey(Entrega, on_delete=models.PROTECT, related_name='recibos')
    data = models.DateField()
    escola = models.ForeignKey(Escola, on_delete=models.PROTECT, related_name='recibos')
    modalidade = models.ForeignKey(Modalidade, on_delete=models.PROTECT, related_name='recibos')
    modelo = models.ForeignKey(ModeloRecibo, on_delete=models.PROTECT, related_name='recibos')
    status = models.CharField(max_length=20, choices=STATUS, default=EMITIDO)
    dados = models.JSONField('cópia congelada do recibo')
    hash = models.CharField(max_length=64)
    emitido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    emitido_em = models.DateTimeField(auto_now_add=True)
    anulado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name='+')
    anulado_em = models.DateTimeField(null=True, blank=True)
    motivo_anulacao = models.CharField(max_length=250, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Recibo'
        verbose_name_plural = 'Recibos'
        ordering = ['-data', 'numero']
        constraints = [
            models.UniqueConstraint(fields=['rede', 'numero'], name='numero_de_recibo_unico'),
            models.UniqueConstraint(fields=['entrega'], condition=Q(status='emitido'), name='um_recibo_valido_por_entrega'),
        ]

    def __str__(self):
        return f'Recibo {self.numero} — {self.escola}'
