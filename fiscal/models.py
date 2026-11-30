"""
Emissão de NF-e (modelo 55) pela própria COOPEMA, direto na SEFAZ-RS: nota de saída (venda aos compradores) e nota de
entrada (produção recebida dos associados).

Os parâmetros fiscais (CFOP, CST, alíquotas, natureza da operação) ficam nas **regras fiscais**, que a contadora confere;
o sistema só emite em produção com regra conferida. Nada aqui inventa tributação: os valores iniciais são um ponto de
partida marcado "a conferir".
"""

import re
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from simple_history.models import HistoricalRecords
from .controle_models import CapturaConsulta, ProgramacaoConsulta, RecepcaoOficial, PendenciaFiscal, AjusteMetadados

SO_DIGITOS = RegexValidator(r'^\d*$', 'Só números.')
PRODUCAO, HOMOLOGACAO = 1, 2
AMBIENTES = [(HOMOLOGACAO, 'Homologação (teste, sem valor fiscal)'), (PRODUCAO, 'Produção (nota com valor fiscal)')]
ENTRADA, SAIDA = 0, 1
PRAZO_CANCELAMENTO = timedelta(hours=24)
TIPOS = [(SAIDA, 'Saída (venda)'), (ENTRADA, 'Entrada (recebimento da produção)')]


class Configuracao(models.Model):
    """Dados do emitente (a COOPEMA) e da numeração. Um registro só."""

    CRTS = [(3, 'Regime normal'), (1, 'Simples Nacional'), (2, 'Simples Nacional, excesso de sublimite'), (4, 'MEI')]

    ambiente = models.PositiveSmallIntegerField(choices=AMBIENTES, default=HOMOLOGACAO)
    razao_social = models.CharField('razão social na nota', max_length=60, blank=True,
                                    help_text='Como no cadastro da SEFAZ. Em branco, usa a dos Dados da cooperativa.')
    nome_fantasia = models.CharField(max_length=60, blank=True, default='COOPEMA')
    dados_bancarios = models.CharField(
        'conta para depósito', max_length=120, blank=True,
        help_text='Ex.: BANCO CRESSOL No 133 - AG 5751, CONTA 75467-6. Entra no texto das notas que pedem depósito.')
    ie = models.CharField('inscrição estadual', max_length=14, blank=True, validators=[SO_DIGITOS],
                          help_text='Só números. Sem ela e sem o credenciamento na SEFAZ-RS não se emite.')
    crt = models.PositiveSmallIntegerField('regime tributário (CRT)', choices=CRTS, default=3,
                                           help_text='Cooperativa de produtores não pode optar pelo Simples: em geral, 3.')
    cnae = models.CharField('CNAE principal', max_length=7, blank=True, validators=[SO_DIGITOS])
    im = models.CharField('inscrição municipal', max_length=15, blank=True)
    serie = models.PositiveSmallIntegerField('série', default=1)
    proximo_numero = models.PositiveIntegerField('próximo número', default=1)
    logradouro = models.CharField(max_length=60, default='Rodovia Teixeirinha')
    numero = models.CharField('número', max_length=60, default='15689')
    complemento = models.CharField(max_length=60, blank=True)
    bairro = models.CharField(max_length=60, default='Morungava II')
    codigo_municipio = models.CharField('código IBGE do município', max_length=7, default='4309209',
                                        validators=[SO_DIGITOS])
    municipio = models.CharField('município', max_length=60, default='Gravataí')
    uf = models.CharField('UF', max_length=2, default='RS')
    cep = models.CharField('CEP', max_length=8, default='94251010', validators=[SO_DIGITOS])
    telefone = models.CharField(max_length=14, blank=True, validators=[SO_DIGITOS])
    # Reforma tributária (EC 132/2023, LC 214/2025): alíquotas de IBS e CBS do ano, iguais para todas as operações.
    # Em 2026, ano de teste: IBS 0,1% e CBS 0,9%. Atualize a cada ano conforme a legislação.
    reforma_ano = models.PositiveSmallIntegerField('ano das alíquotas da reforma', default=2026)
    aliquota_ibs_uf = models.DecimalField('IBS estadual (%)', max_digits=6, decimal_places=4, default=Decimal('0.10'))
    aliquota_ibs_mun = models.DecimalField('IBS municipal (%)', max_digits=6, decimal_places=4, default=Decimal('0'))
    aliquota_cbs = models.DecimalField('CBS (%)', max_digits=6, decimal_places=4, default=Decimal('0.90'))
    informar_ibscbs = models.BooleanField('informar IBS/CBS nas notas', default=True)
    ncm_historico = models.JSONField('NCM usado no sistema anterior, por nome de produto', default=dict, blank=True)
    # Responsável técnico pelo sistema emissor (grupo infRespTec): sendo sistema próprio, a própria cooperativa.
    resp_cnpj = models.CharField('CNPJ do responsável técnico', max_length=14, blank=True, validators=[SO_DIGITOS])
    resp_contato = models.CharField('contato do responsável técnico', max_length=60, blank=True)
    resp_email = models.EmailField('e-mail do responsável técnico', blank=True)
    resp_fone = models.CharField('telefone do responsável técnico', max_length=14, blank=True, validators=[SO_DIGITOS])
    contingencia_inicio = models.DateTimeField(
        'contingência SVC-AN desde', null=True, blank=True,
        help_text='Preenchido enquanto a SEFAZ-RS está fora e as notas saem pela SVC-AN (tpEmis 6).')
    contingencia_justificativa = models.CharField('motivo da contingência', max_length=256, blank=True)
    avisar_escola_por_email = models.BooleanField(
        'enviar XML e DANFE à escola quando a nota for autorizada', default=True,
        help_text='Só em produção, para escolas com e-mail no cadastro, e se o e-mail do servidor estiver configurado.')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Configuração da NF-e'

    def __str__(self):
        return 'Configuração da NF-e'

    @classmethod
    def atual(cls):
        return cls.objects.get_or_create(pk=1)[0]


class RegraFiscal(models.Model):
    """Como tributar uma operação (CFOP, ICMS, PIS e COFINS). A contadora confere antes de valer em produção."""

    CSTS_ICMS = [('00', '00 — tributada integralmente'), ('40', '40 — isenta'), ('41', '41 — não tributada'),
                 ('50', '50 — suspensão'), ('51', '51 — diferimento'), ('90', '90 — outras')]
    CSTS_PIS = [('01', '01 — alíquota básica'), ('04', '04 — monofásica, alíquota zero'), ('06', '06 — alíquota zero'),
                ('07', '07 — isenta'), ('08', '08 — sem incidência'), ('09', '09 — suspensão'),
                ('49', '49 — outras de saída'), ('70', '70 — aquisição sem crédito'), ('73', '73 — aquisição a alíquota zero'),
                ('98', '98 — outras de entrada'), ('99', '99 — outras')]
    PAGAMENTOS = [('90', 'Sem pagamento'), ('01', 'Dinheiro'), ('02', 'Cheque'), ('03', 'Cartão de crédito'),
                  ('04', 'Cartão de débito'), ('15', 'Boleto'), ('16', 'Depósito bancário'), ('17', 'PIX'),
                  ('18', 'Transferência, TED, DOC'), ('99', 'Outros')]

    FINALIDADES = [(1, 'Normal'), (4, 'Devolução de mercadoria')]
    ENTES = [('', 'Não é compra governamental'), ('1', 'União'), ('2', 'Estado'), ('3', 'Distrito Federal'), ('4', 'Município')]
    INDICADORES_IE = [('1', 'contribuinte (com IE)'), ('2', 'isento de IE'), ('9', 'não contribuinte')]

    nome = models.CharField(max_length=100, help_text='Ex.: Venda ao PNAE estadual, Entrada da produção do associado.')
    tipo = models.PositiveSmallIntegerField(choices=TIPOS)
    finalidade = models.PositiveSmallIntegerField(choices=FINALIDADES, default=1)
    natureza = models.CharField('natureza da operação', max_length=60)
    cfop = models.CharField('CFOP dentro do estado', max_length=4, validators=[SO_DIGITOS])
    cfop_interestadual = models.CharField('CFOP para outro estado', max_length=4, blank=True, validators=[SO_DIGITOS])
    consumidor_final = models.BooleanField('destinatário é consumidor final', default=True,
                                           help_text='Órgão público que compra para merenda é consumidor final.')
    destinatario_tipo = models.CharField('destinatário esperado', max_length=4, blank=True,
                                         choices=[('', 'CPF ou CNPJ'), ('cnpj', 'CNPJ (órgão, empresa)'), ('cpf', 'CPF (produtor)')])
    destinatario_ie = models.CharField(
        'situação do destinatário perante o ICMS', max_length=10, blank=True,
        help_text='Códigos aceitos, separados por vírgula: 1 contribuinte, 2 isento de IE, 9 não contribuinte. '
                  'A nota avisa se o destinatário não bater.')
    cst_icms = models.CharField('CST do ICMS', max_length=2, choices=CSTS_ICMS)
    aliquota_icms = models.DecimalField('alíquota do ICMS (%)', max_digits=5, decimal_places=2, default=0)
    cbenef = models.CharField('código de benefício fiscal (cBenef)', max_length=10, blank=True,
                              help_text='Quando exigido. As notas anteriores da COOPEMA usam "SEM CBENEF" no CST 90.')
    observacao_icms = models.TextField('observação do ICMS (texto legal)', blank=True,
                                       help_text='Vai no campo de interesse do fisco. Ex.: o inciso do RICMS da isenção.')
    cst_pis = models.CharField('CST do PIS', max_length=2, choices=CSTS_PIS)
    aliquota_pis = models.DecimalField('alíquota do PIS (%)', max_digits=5, decimal_places=2, default=0)
    cst_cofins = models.CharField('CST da COFINS', max_length=2, choices=CSTS_PIS)
    aliquota_cofins = models.DecimalField('alíquota da COFINS (%)', max_digits=5, decimal_places=2, default=0)
    cst_ibscbs = models.CharField('CST do IBS/CBS', max_length=3, default='200')
    classificacao_tributaria = models.CharField('classificação tributária (cClassTrib)', max_length=6, default='200020')
    reducao_ibscbs = models.DecimalField('redução da alíquota do IBS/CBS (%)', max_digits=6, decimal_places=2,
                                         default=Decimal('100'),
                                         help_text='100 = alíquota efetiva zero (como nas notas da COOPEMA em 2026).')
    ente_governamental = models.CharField('compra governamental', max_length=1, choices=ENTES, blank=True,
                                          help_text='Preenche o grupo de compra governamental (ex.: prefeitura).')
    redutor_compra_governamental = models.DecimalField('redutor da compra governamental (%)', max_digits=6,
                                                       decimal_places=2, default=Decimal('100'))
    pagamento = models.CharField('forma de pagamento', max_length=2, choices=PAGAMENTOS, default='90')
    a_prazo = models.BooleanField('pagamento a prazo', default=True)
    descricao_pagamento = models.CharField('descrição do pagamento', max_length=60, blank=True,
                                           help_text='Obrigatória quando a forma é "Outros". Ex.: ordem bancária.')
    informacoes = models.TextField('demais observações (informações complementares)', blank=True,
                                   help_text='Ex.: Lei 5.764/71, isenções de IRPJ e CSLL, programa.')
    modelo_observacoes = models.TextField(
        'bloco preenchido pela nota', blank=True,
        help_text='Vem logo depois das demais observações. Campos: [[banco]], [[empenho]], [[entrega]], [[programa]]. '
                  'Ex.: DEPOSITO EM FAVOR DESTE EMITENTE: [[banco]]. ... EMPENHO No [[empenho]]. Entrega em: [[entrega]]. '
                  'Programa: [[programa]].')
    irpj = models.DecimalField('IRPJ retido pelo comprador (%)', max_digits=5, decimal_places=2, default=Decimal('0'),
                               help_text='Ex.: 1,20 nas vendas a órgão público (IN RFB 1.234/2012). Zero = não informa.')
    listar_recibos = models.BooleanField('informar os recibos de entrega', default=False)
    listar_produtores = models.BooleanField('informar os produtores e a CAF no fim', default=False)
    prazo_pagamento = models.PositiveSmallIntegerField('vencimento da fatura (dias após a emissão)', default=0)
    exige_referencia = models.BooleanField('exige nota referenciada', default=False,
                                           help_text='Entrada da produção: a nota do produtor (talão ou NF-e).')
    funrural = models.DecimalField('FUNRURAL recolhido (%)', max_digits=5, decimal_places=2, default=Decimal('0'),
                                   help_text='Na entrada do produtor pessoa física. Zero = não informa.')
    categoria_financeira = models.ForeignKey(
        'financeiro.Categoria', on_delete=models.PROTECT, null=True, blank=True, related_name='regras_fiscais',
        verbose_name='lançar no financeiro como',
        help_text='Ao autorizar, a nota vira lançamento em aberto (a receber ou a pagar) nesta categoria. Em branco, não lança.')
    historico = models.JSONField('como foi emitida', default=dict, blank=True)
    conferida = models.BooleanField('conferida pela contadora', default=False,
                                    help_text='Sem esta marca a regra só serve em homologação (teste).')
    ativa = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Regra fiscal'
        verbose_name_plural = 'Regras fiscais'
        ordering = ['tipo', 'nome']

    def __str__(self):
        return f'{self.nome} (CFOP {self.cfop})'


class ProgramaEntrega(models.Model):
    """Programa da entrega que aparece na nota (ex.: EMEF). Base, no futuro, dos recibos de entrega."""

    nome = models.CharField(max_length=60, unique=True)
    descricao = models.CharField('descrição', max_length=200, blank=True)
    ativo = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Programa da entrega'
        verbose_name_plural = 'Programas da entrega'
        ordering = ['-ativo', 'nome']

    def __str__(self):
        return self.nome


class ProdutoFiscal(models.Model):
    """Dados fiscais do produto (NCM, unidade fiscal)."""

    ORIGENS = [('0', '0 — nacional')]

    produto = models.OneToOneField('pedidos.Produto', on_delete=models.CASCADE, related_name='fiscal')
    ncm = models.CharField('NCM', max_length=8, validators=[SO_DIGITOS, RegexValidator(r'^\d{8}$', 'O NCM tem 8 números.')])
    cest = models.CharField('CEST', max_length=7, blank=True, validators=[SO_DIGITOS])
    unidade = models.CharField('unidade fiscal', max_length=6, default='KG', help_text='Ex.: KG, UN, MC (maço), CX, DZ.')
    origem = models.CharField(max_length=1, choices=ORIGENS, default='0')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Dados fiscais do produto'
        verbose_name_plural = 'Dados fiscais dos produtos'

    def __str__(self):
        return f'{self.produto} — NCM {self.ncm}'


class Participante(models.Model):
    """Destinatário (venda) ou remetente (entrada) da nota, com endereço completo."""

    CONTRIBUINTE, ISENTO, NAO_CONTRIBUINTE = 1, 2, 9
    INDICADORES_IE = [(NAO_CONTRIBUINTE, 'Não contribuinte (órgão público, pessoa física sem IE)'),
                      (CONTRIBUINTE, 'Contribuinte do ICMS (tem IE)'), (ISENTO, 'Contribuinte isento de inscrição')]

    nome = models.CharField('nome ou razão social', max_length=60)
    documento = models.CharField('CPF ou CNPJ', max_length=14, validators=[SO_DIGITOS])
    indicador_ie = models.PositiveSmallIntegerField('situação perante o ICMS', choices=INDICADORES_IE,
                                                    default=NAO_CONTRIBUINTE)
    ie = models.CharField('inscrição estadual', max_length=14, blank=True, validators=[SO_DIGITOS],
                          help_text='Produtor rural: a inscrição de produtor.')
    email = models.EmailField('e-mail (recebe o XML)', blank=True)
    logradouro = models.CharField(max_length=60)
    numero = models.CharField('número', max_length=60, default='S/N')
    complemento = models.CharField(max_length=60, blank=True)
    bairro = models.CharField(max_length=60)
    codigo_municipio = models.CharField('código IBGE do município', max_length=7, validators=[SO_DIGITOS])
    municipio = models.CharField('município', max_length=60)
    uf = models.CharField('UF', max_length=2, default='RS')
    cep = models.CharField('CEP', max_length=8, validators=[SO_DIGITOS])
    telefone = models.CharField(max_length=14, blank=True, validators=[SO_DIGITOS])
    cliente = models.OneToOneField('pedidos.Cliente', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='fiscal')
    comprador = models.OneToOneField('fornecimentos.Comprador', on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='fiscal')
    cooperado = models.OneToOneField('cooperados.Cooperado', on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='fiscal')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Destinatário ou remetente'
        verbose_name_plural = 'Destinatários e remetentes'
        ordering = ['nome']

    def __str__(self):
        return self.nome

    def cnpj(self):
        return len(self.documento) == 14


class Nota(models.Model):
    RASCUNHO, PRONTA, AUTORIZADA, REJEITADA, CANCELADA, DENEGADA, INUTILIZADA = (
        'rascunho', 'pronta', 'autorizada', 'rejeitada', 'cancelada', 'denegada', 'inutilizada')
    STATUS = [(RASCUNHO, 'Em preparação'), (PRONTA, 'Assinada, pronta para transmitir'), (AUTORIZADA, 'Autorizada'),
              (REJEITADA, 'Rejeitada pela SEFAZ'), (CANCELADA, 'Cancelada'), (DENEGADA, 'Denegada'),
              (INUTILIZADA, 'Número inutilizado')]

    tipo = models.PositiveSmallIntegerField(choices=TIPOS)
    regra = models.ForeignKey(RegraFiscal, on_delete=models.PROTECT, related_name='notas', verbose_name='regra fiscal')
    participante = models.ForeignKey(Participante, on_delete=models.PROTECT, related_name='notas',
                                     verbose_name='destinatário ou remetente')
    ambiente = models.PositiveSmallIntegerField(choices=AMBIENTES)
    serie = models.PositiveSmallIntegerField('série', null=True, blank=True)
    numero = models.PositiveIntegerField('número', null=True, blank=True)
    codigo_numerico = models.CharField(max_length=8, blank=True)
    chave = models.CharField('chave de acesso', max_length=44, blank=True)
    emissao = models.DateTimeField('emitida em', null=True, blank=True)
    status = models.CharField('situação', max_length=20, choices=STATUS, default=RASCUNHO)
    tipo_emissao = models.PositiveSmallIntegerField('tipo de emissão', default=1,
                                                    choices=[(1, 'Normal (SEFAZ-RS)'), (6, 'Contingência SVC-AN')])
    pedido = models.ForeignKey('pedidos.Pedido', on_delete=models.PROTECT, null=True, blank=True, related_name='notas_emitidas',
                               verbose_name='pedido do comprador')
    pedidos = models.ManyToManyField('pedidos.Pedido', blank=True, related_name='notas_agrupadas',
                                     verbose_name='pedidos juntados nesta nota',
                                     help_text='Várias entregas da mesma escola numa nota só.')
    empenho = models.ForeignKey('fornecimentos.Empenho', on_delete=models.PROTECT, null=True, blank=True,
                                related_name='notas_fiscais')
    empenho_numero = models.CharField('nº do empenho', max_length=50, blank=True,
                                      help_text='Preenchido pelo empenho escolhido; pode ser digitado.')
    entrega_em = models.DateField('entrega em', null=True, blank=True)
    programa_entrega = models.ForeignKey(ProgramaEntrega, on_delete=models.PROTECT, null=True, blank=True,
                                         related_name='notas', verbose_name='programa')
    recibos = models.TextField('recibos de entrega', blank=True, help_text='Números separados por espaço, vírgula ou ;')
    fornecimentos = models.ManyToManyField('fornecimentos.Fornecimento', blank=True, related_name='notas_de_venda',
                                           help_text='Entregas dos cooperados que esta nota vende.')
    referencias = models.TextField('NF-e referenciadas', blank=True,
                                   help_text='Chaves de acesso (44 números), uma por linha. Ex.: a NF-e do produtor.')
    informacoes = models.TextField('informações complementares', blank=True)
    valor_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    xml = models.TextField('XML assinado', blank=True)
    xml_autorizado = models.TextField('XML autorizado (com protocolo)', blank=True)
    protocolo = models.CharField('protocolo de autorização', max_length=20, blank=True)
    recibo = models.CharField('recibo do lote', max_length=20, blank=True)
    autorizada_em = models.DateTimeField(null=True, blank=True)
    transmitida_em = models.DateTimeField('última transmissão', null=True, blank=True)
    motivo = models.CharField('retorno da SEFAZ', max_length=500, blank=True)
    cancelamento_justificativa = models.CharField(max_length=255, blank=True)
    cancelamento_protocolo = models.CharField(max_length=20, blank=True)
    cancelada_em = models.DateTimeField(null=True, blank=True)
    xml_cancelamento = models.TextField('XML do cancelamento (com protocolo)', blank=True)
    movimento = models.OneToOneField('financeiro.Movimento', on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='nota_fiscal', verbose_name='lançamento no financeiro')
    importada = models.BooleanField(default=False, help_text='Veio do sistema anterior (XML autorizado).')
    criado_em = models.DateTimeField(auto_now_add=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+', null=True,
                                   blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Nota fiscal emitida'
        verbose_name_plural = 'Notas fiscais emitidas'
        ordering = ['-criado_em']
        constraints = [models.UniqueConstraint(fields=['ambiente', 'serie', 'numero'], name='nota_numero_unico',
                                               condition=models.Q(numero__isnull=False))]

    def __str__(self):
        if self.numero:
            return f'NF-e {self.numero:09d}, série {self.serie}'
        return f'Nota em preparação para {self.participante}'

    PENDENTES = (RASCUNHO, PRONTA, REJEITADA)

    def editavel(self):
        return self.status in (self.RASCUNHO, self.REJEITADA)

    def excluivel(self):
        """Pode ser apagada: nunca foi à SEFAZ (ou foi rejeitada, o que não usa o número)."""
        return (self.status in (self.RASCUNHO, self.REJEITADA)
                or self.status == self.PRONTA and self.transmitida_em is None)

    def cancelavel(self, agora=None):
        """Autorizada e dentro das 24 horas do prazo de cancelamento."""
        from django.utils import timezone
        return (self.status == self.AUTORIZADA and self.autorizada_em is not None
                and (agora or timezone.now()) - self.autorizada_em <= PRAZO_CANCELAMENTO)

    def lista_de_recibos(self):
        return [r for r in re.split(r'[\s,;]+', self.recibos) if r]

    def lista_de_referencias(self):
        return [''.join(c for c in r if c.isdigit()) for r in self.referencias.splitlines() if r.strip()]


class ItemNota(models.Model):
    nota = models.ForeignKey(Nota, on_delete=models.CASCADE, related_name='itens')
    produto = models.ForeignKey('pedidos.Produto', on_delete=models.PROTECT, related_name='+', null=True, blank=True)
    codigo = models.CharField('código', max_length=60, blank=True)
    ncm = models.CharField('NCM', max_length=8, blank=True)
    unidade = models.CharField(max_length=6, blank=True)
    quantidade = models.DecimalField(max_digits=15, decimal_places=4, validators=[MinValueValidator(Decimal('0.0001'))])
    valor_unitario = models.DecimalField('valor unitário', max_digits=21, decimal_places=10,
                                         validators=[MinValueValidator(Decimal('0'))])
    descricao = models.CharField('descrição na nota', max_length=120, blank=True,
                                 help_text='Em branco, usa o nome do produto.')
    fornecimento = models.ForeignKey('fornecimentos.Fornecimento', on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='itens_de_nota')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Item da nota'
        verbose_name_plural = 'Itens da nota'
        ordering = ['pk']

    def valor_total(self):
        return (self.quantidade * self.valor_unitario).quantize(Decimal('0.01'))

    def nome(self):
        return self.descricao or (self.produto.nome if self.produto_id else '')

    def ncm_fiscal(self):
        if self.ncm:
            return self.ncm
        fiscal = getattr(self.produto, 'fiscal', None) if self.produto_id else None
        return fiscal.ncm if fiscal else ''

    def unidade_fiscal(self):
        if self.unidade:
            return self.unidade
        fiscal = getattr(self.produto, 'fiscal', None) if self.produto_id else None
        return fiscal.unidade if fiscal else ''


class CartaCorrecao(models.Model):
    """Carta de correção (CC-e): corrige dados que não mexem em valores, impostos, partes nem datas. Até 20 por nota."""

    nota = models.ForeignKey(Nota, on_delete=models.PROTECT, related_name='cartas')
    sequencia = models.PositiveSmallIntegerField('nº da carta')
    texto = models.TextField('correção')
    protocolo = models.CharField(max_length=20, blank=True)
    registrada_em = models.DateTimeField(null=True, blank=True)
    xml = models.TextField('XML (com protocolo)', blank=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Carta de correção'
        verbose_name_plural = 'Cartas de correção'
        ordering = ['nota', 'sequencia']
        constraints = [models.UniqueConstraint(fields=['nota', 'sequencia'], name='cce_sequencia_unica')]

    def __str__(self):
        return f'CC-e {self.sequencia} da {self.nota}'


class Inutilizacao(models.Model):
    """Faixa de números que não vai ser usada (pulo na numeração ou nota numerada e nunca autorizada)."""

    ambiente = models.PositiveSmallIntegerField(choices=AMBIENTES)
    serie = models.PositiveSmallIntegerField('série')
    inicio = models.PositiveIntegerField('do número')
    fim = models.PositiveIntegerField('até o número')
    justificativa = models.CharField(max_length=255)
    protocolo = models.CharField(max_length=20, blank=True)
    homologada_em = models.DateTimeField(null=True, blank=True)
    motivo = models.CharField('retorno da SEFAZ', max_length=500, blank=True)
    xml = models.TextField('XML (com protocolo)', blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Inutilização de numeração'
        verbose_name_plural = 'Inutilizações de numeração'
        ordering = ['-criado_em']

    def __str__(self):
        return f'Inutilização {self.inicio}–{self.fim}, série {self.serie}'


class ReferenciaProdutor(models.Model):
    """Nota de produtor em talão (modelo 04) referenciada na nota de entrada."""

    nota = models.ForeignKey(Nota, on_delete=models.CASCADE, related_name='referencias_produtor')
    uf = models.CharField('UF', max_length=2, default='RS')
    emissao = models.DateField('emissão', help_text='Só o mês e o ano vão na nota.')
    cpf = models.CharField('CPF do produtor', max_length=11, validators=[SO_DIGITOS])
    ie = models.CharField('inscrição estadual do produtor', max_length=14, validators=[SO_DIGITOS])
    modelo = models.CharField(max_length=2, default='04', choices=[('04', '04 — talão de produtor'), ('01', '01 — nota modelo 1')])
    serie = models.PositiveIntegerField('série')
    numero = models.PositiveIntegerField('número')

    class Meta:
        verbose_name = 'Nota de produtor referenciada'
        verbose_name_plural = 'Notas de produtor referenciadas'

    def __str__(self):
        return f'Nota de produtor {self.numero}, série {self.serie}'


class NotaAnterior(models.Model):
    """Nota autorizada no sistema anterior (importada dos XMLs): consulta e base das regras fiscais."""

    chave = models.CharField(max_length=44, unique=True)
    serie = models.PositiveSmallIntegerField()
    numero = models.PositiveIntegerField()
    emissao = models.DateTimeField()
    tipo = models.PositiveSmallIntegerField(choices=TIPOS)
    natureza = models.CharField(max_length=60)
    cfop = models.CharField(max_length=4)
    nome = models.CharField('destinatário / remetente', max_length=60)
    documento = models.CharField(max_length=14)
    valor = models.DecimalField(max_digits=14, decimal_places=2)
    protocolo = models.CharField(max_length=20)
    cancelada = models.BooleanField(default=False)
    xml = models.TextField()

    class Meta:
        verbose_name = 'Nota do sistema anterior'
        verbose_name_plural = 'Notas do sistema anterior'
        ordering = ['-emissao']
        indexes = [models.Index(fields=['natureza', 'tipo'])]

    def __str__(self):
        return f'NF-e {self.numero} ({self.natureza})'


class EnvioNota(models.Model):
    """Cada envio do XML/DANFE por e-mail: para quem, quando, por quem e o erro, se não saiu."""

    nota = models.ForeignKey(Nota, on_delete=models.CASCADE, related_name='envios')
    para = models.CharField(max_length=300)
    enviado_em = models.DateTimeField(auto_now_add=True)
    enviado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    erro = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = 'Envio da nota por e-mail'
        verbose_name_plural = 'Envios das notas por e-mail'
        ordering = ['-enviado_em']

    def __str__(self):
        return f'{self.nota} → {self.para}'
