"""
Cadastro dos cooperados e das unidades produtivas (base do Portal do Cooperado).

Unidade produtiva = a unidade familiar identificada pela CAF. Um cooperado pode estar
em mais de uma, e uma unidade pode ter vários cooperados (ex.: casal de associados).
"""

from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone
from simple_history.models import HistoricalRecords

from pedidos.models import _validar_arquivo

# Com quantos dias de antecedência um vencimento (CAF, documento) vira pendência.
AVISO_VENCIMENTO_DIAS = 30


def so_digitos(texto):
    return ''.join(c for c in (texto or '') if c.isdigit())


def cpf_valido(cpf):
    """Confere os dígitos verificadores de um CPF (só dígitos, 11 posições)."""
    if len(cpf) != 11 or cpf == cpf[0] * 11:
        return False
    for posicao in (9, 10):
        soma = sum(int(cpf[i]) * (posicao + 1 - i) for i in range(posicao))
        if (soma * 10 % 11) % 10 != int(cpf[posicao]):
            return False
    return True


def validar_cpf(valor):
    if valor and not cpf_valido(valor):
        raise ValidationError('CPF inválido. Confira os números.')


def formatar_cpf(cpf):
    return f'{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}' if len(cpf) == 11 else cpf


def _situacao_validade(validade, hoje):
    """'vencido', 'a_vencer' ou 'ok' (None se não há validade)."""
    if validade is None:
        return None
    if validade < hoje:
        return 'vencido'
    if validade <= hoje + timedelta(days=AVISO_VENCIMENTO_DIAS):
        return 'a_vencer'
    return 'ok'


class UnidadeProdutiva(models.Model):
    nome = models.CharField(max_length=200, help_text='Ex.: Família Silva — Morungava.')
    caf_numero = models.CharField('nº da CAF', max_length=60, blank=True,
                                  help_text='Cadastro Nacional da Agricultura Familiar.')
    caf_validade = models.DateField('validade da CAF', null=True, blank=True)
    municipio = models.CharField('município', max_length=100, blank=True)
    localidade = models.CharField(max_length=200, blank=True, help_text='Bairro, estrada ou linha.')
    observacoes = models.TextField('observações', blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Unidade produtiva'
        verbose_name_plural = 'Unidades produtivas'
        ordering = ['nome']
        constraints = [
            models.UniqueConstraint(fields=['caf_numero'], condition=~Q(caf_numero=''), name='caf_unica'),
        ]

    def __str__(self):
        return self.nome

    def situacao_caf(self, hoje=None):
        """'sem_caf', 'vencida', 'a_vencer', 'valida' ou 'sem_validade'."""
        if not self.caf_numero:
            return 'sem_caf'
        situacao = _situacao_validade(self.caf_validade, hoje or timezone.localdate())
        return {'vencido': 'vencida', 'a_vencer': 'a_vencer', 'ok': 'valida', None: 'sem_validade'}[situacao]

    def area_total(self):
        return sum((p.area_ha or 0 for p in self.propriedades.all()), 0)


# Municípios de onde se admitem associados (Estatuto, art. 1º, II). Para vender, a área é todo o território nacional.
AREA_DE_ACAO = ['Gravataí', 'Alvorada', 'Glorinha', 'Novo Hamburgo', 'Porto Alegre', 'Rolante',
                'Santo Antônio da Patrulha', 'Taquara', 'Viamão']


class Setor(models.Model):
    """
    Setor de produção (Estatuto, art. 2º, 3º e 45): o associado é ligado a um setor, que referenda a admissão, tem um
    coordenador e auxiliares, faz as reuniões preparatórias antes das assembleias e tem um representante no Conselho
    de Administração (art. 33). O funcionamento fica para o Regimento Interno.
    """

    nome = models.CharField(max_length=100, unique=True, help_text='Ex.: Hortaliças, Leite, Pesca, Artesanato.')
    descricao = models.CharField('descrição', max_length=250, blank=True)
    coordenador = models.ForeignKey('Cooperado', on_delete=models.PROTECT, null=True, blank=True,
                                    related_name='setores_coordenados')
    auxiliares = models.ManyToManyField('Cooperado', blank=True, related_name='setores_auxiliados')
    ativo = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Setor'
        verbose_name_plural = 'Setores'
        ordering = ['-ativo', 'nome']

    def __str__(self):
        return self.nome

    def coordenacao(self):
        """Coordenador e auxiliares (quem pode assinar a proposta de admissão, art. 4º)."""
        pessoas = [self.coordenador] if self.coordenador_id else []
        return pessoas + list(self.auxiliares.all())


class GrupoCooperado(models.Model):
    """Segmento de cooperados (ex.: orgânicos). Pode ter tabela de preços própria."""

    nome = models.CharField(max_length=100, unique=True)
    descricao = models.CharField('descrição', max_length=250, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Grupo de cooperados'
        verbose_name_plural = 'Grupos de cooperados'
        ordering = ['nome']

    def __str__(self):
        return self.nome


class Cooperado(models.Model):
    ATIVO, AFASTADO, DESLIGADO = 'ativo', 'afastado', 'desligado'
    SITUACOES = [(ATIVO, 'Ativo'), (AFASTADO, 'Afastado'), (DESLIGADO, 'Desligado')]

    user = models.OneToOneField(User, on_delete=models.PROTECT, related_name='cooperado', null=True, blank=True)
    nome = models.CharField('nome completo', max_length=200)
    cpf = models.CharField('CPF', max_length=11, blank=True, validators=[validar_cpf])
    matricula = models.CharField('nº de matrícula', max_length=30, blank=True)
    codigo_ms2 = models.CharField('código no MS2', max_length=30, blank=True,
                                  help_text='Identificador do cooperado no sistema MS2, se houver.')
    nascimento = models.DateField('data de nascimento', null=True, blank=True)
    telefone = models.CharField('telefone/WhatsApp', max_length=30, blank=True)
    email = models.EmailField('e-mail', blank=True)
    endereco = models.TextField('endereço', blank=True)
    situacao = models.CharField('situação', max_length=20, choices=SITUACOES, default=ATIVO)
    setor = models.ForeignKey(Setor, on_delete=models.PROTECT, related_name='cooperados', null=True, blank=True,
                              help_text='Setor de produção a que o associado pertence (Estatuto, art. 3º).')
    grupo = models.ForeignKey(GrupoCooperado, on_delete=models.PROTECT, related_name='cooperados', null=True,
                              blank=True, help_text='Define a tabela de preços. Sem grupo, vale a tabela geral.')
    admissao = models.DateField('data de admissão', null=True, blank=True)
    desligamento = models.DateField('data de desligamento', null=True, blank=True)
    observacoes = models.TextField('observações', blank=True)
    trocar_senha = models.BooleanField(
        'precisa trocar a senha', default=False,
        help_text='Senha provisória: no próximo acesso o sistema exige uma senha nova.',
    )
    unidades = models.ManyToManyField(UnidadeProdutiva, through='VinculoUnidade', related_name='cooperados')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Cooperado'
        verbose_name_plural = 'Cooperados'
        ordering = ['nome']
        constraints = [
            models.UniqueConstraint(fields=['cpf'], condition=~Q(cpf=''), name='cpf_unico'),
        ]

    def __str__(self):
        return self.nome

    def cpf_formatado(self):
        return formatar_cpf(self.cpf)

    def whatsapp(self):
        """Número no formato do wa.me (só dígitos, com 55), ou '' se não houver."""
        digitos = so_digitos(self.telefone)
        if len(digitos) in (10, 11):
            digitos = '55' + digitos
        return digitos if len(digitos) >= 12 else ''

    def unidade_principal(self):
        """A unidade (CAF) em que contam as vendas: a que ele é titular, senão a primeira."""
        vinculo = self.vinculos.select_related('unidade').order_by(
            models.Case(models.When(papel='titular', then=0), default=1), 'pk').first()
        return vinculo.unidade if vinculo else None

    def documentos_atuais(self):
        return self.documentos.filter(substituido_em__isnull=True)

    def pendencias(self, hoje=None):
        """Lista de textos curtos com o que falta ou venceu no cadastro."""
        hoje = hoje or timezone.localdate()
        if self.situacao == self.DESLIGADO:
            return []
        pendencias = []
        if not self.cpf:
            pendencias.append('sem CPF')
        unidades = list(self.unidades.all())
        if not unidades:
            pendencias.append('sem unidade produtiva')
        for unidade in unidades:
            situacao = unidade.situacao_caf(hoje)
            if situacao == 'sem_caf':
                pendencias.append(f'CAF não informada ({unidade})')
            elif situacao == 'vencida':
                pendencias.append(f'CAF vencida em {unidade.caf_validade:%d/%m/%Y}')
            elif situacao == 'a_vencer':
                pendencias.append(f'CAF vence em {unidade.caf_validade:%d/%m/%Y}')
        for doc in self.documentos.all():
            if doc.substituido_em is not None:
                continue
            situacao = _situacao_validade(doc.validade, hoje)
            if situacao == 'vencido':
                pendencias.append(f'{doc.get_tipo_display()} vencido em {doc.validade:%d/%m/%Y}')
            elif situacao == 'a_vencer':
                pendencias.append(f'{doc.get_tipo_display()} vence em {doc.validade:%d/%m/%Y}')
        return pendencias


class VinculoUnidade(models.Model):
    TITULAR, MEMBRO = 'titular', 'membro'
    PAPEIS = [(TITULAR, 'Titular'), (MEMBRO, 'Membro da família')]

    cooperado = models.ForeignKey(Cooperado, on_delete=models.CASCADE, related_name='vinculos')
    unidade = models.ForeignKey(UnidadeProdutiva, on_delete=models.CASCADE, related_name='vinculos')
    papel = models.CharField(max_length=20, choices=PAPEIS, default=TITULAR)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Vínculo com unidade produtiva'
        verbose_name_plural = 'Vínculos com unidades produtivas'
        ordering = ['unidade__nome', 'cooperado__nome']
        constraints = [
            models.UniqueConstraint(fields=['cooperado', 'unidade'], name='vinculo_unico'),
        ]

    def __str__(self):
        return f'{self.cooperado} — {self.unidade} ({self.get_papel_display()})'


class Propriedade(models.Model):
    CONDICOES = [
        ('propria', 'Própria'), ('arrendada', 'Arrendada'), ('parceria', 'Parceria'),
        ('comodato', 'Comodato'), ('assentamento', 'Assentamento'), ('outra', 'Outra'),
    ]

    unidade = models.ForeignKey(UnidadeProdutiva, on_delete=models.PROTECT, related_name='propriedades')
    nome = models.CharField(max_length=200, help_text='Ex.: Sítio Boa Vista.')
    municipio = models.CharField('município', max_length=100, blank=True)
    localidade = models.CharField(max_length=200, blank=True)
    area_ha = models.DecimalField('área total (ha)', max_digits=10, decimal_places=2, null=True, blank=True)
    condicao = models.CharField('condição de posse', max_length=20, choices=CONDICOES, blank=True)
    car = models.CharField('nº do CAR', max_length=60, blank=True, help_text='Cadastro Ambiental Rural.')
    ccir = models.CharField('nº do CCIR', max_length=60, blank=True,
                            help_text='Certificado de Cadastro de Imóvel Rural (INCRA).')
    # Localização da sede/entrada. Preenchida sozinha pelo GPS do operador do trator no primeiro serviço;
    # base para, no futuro, organizar rotas do trator.
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    observacoes = models.TextField('observações', blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Propriedade'
        verbose_name_plural = 'Propriedades'
        ordering = ['unidade__nome', 'nome']

    def __str__(self):
        return self.nome


class Talhao(models.Model):
    propriedade = models.ForeignKey(Propriedade, on_delete=models.PROTECT, related_name='talhoes')
    nome = models.CharField(max_length=100, help_text='Ex.: Talhão 1, Estufa A.')
    area_ha = models.DecimalField('área (ha)', max_digits=10, decimal_places=2, null=True, blank=True)
    ativo = models.BooleanField(default=True)
    observacoes = models.CharField('observações', max_length=250, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Talhão'
        verbose_name_plural = 'Talhões'
        ordering = ['-ativo', 'nome']
        constraints = [
            models.UniqueConstraint(fields=['propriedade', 'nome'], name='talhao_unico_na_propriedade'),
        ]

    def __str__(self):
        return f'{self.nome} ({self.propriedade})'


class Representante(models.Model):
    """Pessoa autorizada a tratar com a COOPEMA em nome do cooperado."""

    cooperado = models.ForeignKey(Cooperado, on_delete=models.CASCADE, related_name='representantes')
    nome = models.CharField(max_length=200)
    cpf = models.CharField('CPF', max_length=11, blank=True, validators=[validar_cpf])
    telefone = models.CharField(max_length=30, blank=True)
    relacao = models.CharField('relação com o cooperado', max_length=100, blank=True,
                               help_text='Ex.: cônjuge, filho, procurador.')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Representante autorizado'
        verbose_name_plural = 'Representantes autorizados'
        ordering = ['nome']

    def __str__(self):
        return self.nome

    def cpf_formatado(self):
        return formatar_cpf(self.cpf)


class DocumentoCooperado(models.Model):
    """Documento enviado. Um novo do mesmo tipo substitui o anterior, que continua guardado."""

    TIPOS = [
        ('caf', 'Extrato da CAF'),
        ('identidade', 'Documento de identidade'),
        ('residencia', 'Comprovante de residência'),
        ('certificacao', 'Certificação (orgânico etc.)'),
        ('outro', 'Outro documento'),
    ]
    # Destes tipos o cooperado tem um só em vigor; "outro" pode ter vários.
    TIPOS_UNICOS = {'caf', 'identidade', 'residencia'}

    cooperado = models.ForeignKey(Cooperado, on_delete=models.PROTECT, related_name='documentos')
    tipo = models.CharField(max_length=20, choices=TIPOS)
    descricao = models.CharField('descrição', max_length=200, blank=True)
    validade = models.DateField(null=True, blank=True)
    arquivo = models.FileField(upload_to='cooperados/%Y/', validators=[_validar_arquivo])
    enviado_em = models.DateTimeField(auto_now_add=True)
    enviado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+',
                                    null=True, blank=True)
    substituido_em = models.DateTimeField(null=True, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Documento do cooperado'
        verbose_name_plural = 'Documentos dos cooperados'
        ordering = [F('substituido_em').desc(nulls_first=True), 'tipo', '-enviado_em']

    def __str__(self):
        return self.descricao or self.get_tipo_display()

    def situacao(self, hoje=None):
        if self.substituido_em is not None:
            return 'substituido'
        return _situacao_validade(self.validade, hoje or timezone.localdate()) or 'ok'


class Admissao(models.Model):
    """
    Proposta de admissão de associado (Estatuto, art. 3º a 5º): a proposta é referendada pelo setor, assinada por 2 membros
    da Coordenação do setor e aprovada em Assembleia Geral; aprovada, vira associado (quotas: veja o capital social).
    """

    PROPOSTA, REFERENDADA, APROVADA, RECUSADA = 'proposta', 'referendada', 'aprovada', 'recusada'
    STATUS = [(PROPOSTA, 'Proposta (falta o referendo do setor)'), (REFERENDADA, 'Referendada pelo setor (falta a assembleia)'),
              (APROVADA, 'Aprovada em assembleia'), (RECUSADA, 'Recusada')]

    nome = models.CharField(max_length=200)
    cpf = models.CharField('CPF', max_length=11, validators=[validar_cpf])
    nascimento = models.DateField('data de nascimento')
    telefone = models.CharField(max_length=30, blank=True)
    email = models.EmailField('e-mail', blank=True)
    municipio = models.CharField('município', max_length=100, help_text='Onde produz (área de ação, art. 1º, II).')
    caf_numero = models.CharField('nº da CAF', max_length=60,
                                  help_text='Obrigatória: só entra quem tem CAF (art. 3º).')
    caf_validade = models.DateField('validade da CAF', null=True, blank=True)
    setor = models.ForeignKey(Setor, on_delete=models.PROTECT, related_name='propostas')
    assistido = models.BooleanField('assistido pelo responsável legal ou emancipado', default=False,
                                    help_text='De 16 a 18 anos (art. 3º, § 1º).')
    proposta_em = models.DateField('data da proposta')
    coordenador_1 = models.ForeignKey(Cooperado, on_delete=models.PROTECT, null=True, blank=True, related_name='+',
                                      verbose_name='1º membro da Coordenação que assinou')
    coordenador_2 = models.ForeignKey(Cooperado, on_delete=models.PROTECT, null=True, blank=True, related_name='+',
                                      verbose_name='2º membro da Coordenação que assinou')
    referendada_em = models.DateField('referendada pelo setor em', null=True, blank=True)
    encontro = models.ForeignKey('assembleias.Encontro', on_delete=models.PROTECT, null=True, blank=True,
                                 related_name='admissoes', verbose_name='assembleia que decidiu')
    decidida_em = models.DateField(null=True, blank=True)
    motivo = models.CharField('motivo da recusa', max_length=300, blank=True)
    status = models.CharField('situação', max_length=20, choices=STATUS, default=PROPOSTA)
    cooperado = models.OneToOneField(Cooperado, on_delete=models.PROTECT, null=True, blank=True,
                                     related_name='admissao_proposta')
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Proposta de admissão'
        verbose_name_plural = 'Propostas de admissão'
        ordering = ['-proposta_em', '-pk']

    def __str__(self):
        return f'{self.nome} — {self.setor}'


class Desligamento(models.Model):
    """
    Saída de associado: demissão (a pedido, levada ao Conselho de Administração e averbada, art. 10), eliminação
    (decisão da assembleia após notificação reiterada, com recurso de 30 dias, art. 11) ou exclusão (art. 12).
    """

    DEMISSAO, ELIMINACAO, EXCLUSAO = 'demissao', 'eliminacao', 'exclusao'
    TIPOS = [(DEMISSAO, 'Demissão (a pedido do associado)'), (ELIMINACAO, 'Eliminação (infração da lei ou do estatuto)'),
             (EXCLUSAO, 'Exclusão (art. 12: deixou de atender requisitos, morte, incapacidade...)')]
    ABERTO, CONCLUIDO, CANCELADO = 'aberto', 'concluido', 'cancelado'
    STATUS = [(ABERTO, 'Em andamento'), (CONCLUIDO, 'Concluído'), (CANCELADO, 'Cancelado')]
    PRAZO_RECURSO_DIAS = 30

    cooperado = models.ForeignKey(Cooperado, on_delete=models.PROTECT, related_name='desligamentos')
    tipo = models.CharField(max_length=20, choices=TIPOS)
    motivo = models.TextField(help_text='Eliminação e exclusão: os motivos constam do termo no Livro de Matrícula.')
    pedido_em = models.DateField('pedido/abertura em')
    # Demissão
    levado_ao_ca_em = models.DateField('levada ao Conselho de Administração em', null=True, blank=True)
    # Eliminação e exclusão
    notificacoes = models.PositiveSmallIntegerField('notificações enviadas', default=0,
                                                    help_text='A eliminação exige notificação reiterada (mais de uma).')
    notificado_em = models.DateField('última notificação recebida em', null=True, blank=True)
    recurso_em = models.DateField('recurso apresentado em', null=True, blank=True)
    encontro = models.ForeignKey('assembleias.Encontro', on_delete=models.PROTECT, null=True, blank=True,
                                 related_name='desligamentos', verbose_name='assembleia que decidiu')
    efetivado_em = models.DateField('desligado em', null=True, blank=True)
    averbado_em = models.DateField('averbado no Livro de Matrícula em', null=True, blank=True)
    status = models.CharField('situação', max_length=20, choices=STATUS, default=ABERTO)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Desligamento'
        verbose_name_plural = 'Desligamentos'
        ordering = ['-pedido_em', '-pk']

    def __str__(self):
        return f'{self.get_tipo_display().split(" (")[0]} de {self.cooperado}'

    def recurso_ate(self):
        return self.notificado_em + timedelta(days=self.PRAZO_RECURSO_DIAS) if self.notificado_em else None


class LancamentoCapital(models.Model):
    """
    Livro das quotas-partes (Estatuto, art. 16, § 2º: subscrição, realização, transferência e restituição são sempre
    escrituradas no Livro de Matrícula). Cada linha é um fato; os saldos são somados em `capital.py`.
    """

    SUBSCRICAO, INTEGRALIZACAO, SAIDA, ENTRADA, RESTITUICAO = 'subscricao', 'integralizacao', 'saida', 'entrada', 'restituicao'
    TIPOS = [(SUBSCRICAO, 'Subscrição de quotas'), (INTEGRALIZACAO, 'Pagamento (integralização)'),
             (SAIDA, 'Quotas transferidas a outro associado'), (ENTRADA, 'Quotas recebidas de outro associado'),
             (RESTITUICAO, 'Restituição ao desligado')]

    cooperado = models.ForeignKey(Cooperado, on_delete=models.PROTECT, related_name='capital')
    tipo = models.CharField(max_length=20, choices=TIPOS)
    data = models.DateField()
    quotas = models.PositiveIntegerField('quotas', default=0)
    valor = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    contraparte = models.ForeignKey(Cooperado, on_delete=models.PROTECT, null=True, blank=True, related_name='+',
                                    verbose_name='outro associado (transferência)')
    encontro = models.ForeignKey('assembleias.Encontro', on_delete=models.PROTECT, null=True, blank=True,
                                 related_name='+', verbose_name='assembleia')
    termo = models.CharField('termo no Livro de Matrícula', max_length=100, blank=True,
                             help_text='Folha ou número do termo assinado (transferência: cedente, cessionário e presidente).')
    observacoes = models.CharField('observações', max_length=250, blank=True)
    movimento = models.ForeignKey('financeiro.Movimento', on_delete=models.PROTECT, null=True, blank=True,
                                  related_name='+')
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Lançamento do capital'
        verbose_name_plural = 'Lançamentos do capital'
        ordering = ['data', 'pk']

    def __str__(self):
        return f'{self.cooperado} — {self.get_tipo_display()}'


class ParcelaCapital(models.Model):
    """Parcela de quota a pagar: R$ 15 no ato da admissão e 9 consecutivas (art. 16, § 5º), ou chamada extraordinária (§ 7º)."""

    cooperado = models.ForeignKey(Cooperado, on_delete=models.PROTECT, related_name='parcelas_capital')
    descricao = models.CharField('descrição', max_length=120)
    vencimento = models.DateField()
    valor = models.DecimalField(max_digits=12, decimal_places=2)
    pago_em = models.DateField(null=True, blank=True)
    devolucao = models.BooleanField(
        'restituição', default=False,
        help_text='Parcela que a cooperativa paga ao associado desligado (art. 13, § 2º), não ele à cooperativa.')
    encontro = models.ForeignKey('assembleias.Encontro', on_delete=models.PROTECT, null=True, blank=True,
                                 related_name='+', verbose_name='assembleia que liberou a restituição')
    lancamento = models.OneToOneField(LancamentoCapital, on_delete=models.PROTECT, null=True, blank=True,
                                      related_name='parcela')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Parcela do capital'
        verbose_name_plural = 'Parcelas do capital'
        ordering = ['vencimento', 'pk']

    def __str__(self):
        return f'{self.cooperado} — {self.descricao}'

    def atrasada(self, hoje=None):
        return self.pago_em is None and self.vencimento < (hoje or timezone.localdate())


class Parentesco(models.Model):
    """
    Parentesco declarado entre dois associados (vale nos dois sentidos). Serve para conferir a composição dos
    conselhos: Lei 5.764/71, art. 51, parágrafo único (Conselho de Administração) e art. 56, § 1º (Conselho Fiscal).
    """

    PAI_FILHO, AVO_NETO, IRMAOS = 'pai_filho', 'avo_neto', 'irmaos'
    CONJUGE, SOGRO_GENRO, CUNHADOS, OUTRO = 'conjuge', 'sogro_genro', 'cunhados', 'outro'
    TIPOS = [(PAI_FILHO, 'Pai/mãe e filho(a) — 1º grau, linha reta'),
             (AVO_NETO, 'Avô/avó e neto(a) — 2º grau, linha reta'),
             (IRMAOS, 'Irmãos — 2º grau, colateral'),
             (CONJUGE, 'Cônjuge ou companheiro(a)'),
             (SOGRO_GENRO, 'Sogro(a) e genro/nora — afinidade, 1º grau'),
             (CUNHADOS, 'Cunhados — afinidade, 2º grau'),
             (OUTRO, 'Outro (tio, sobrinho, primo...)')]
    # Até o 2º grau, em linha reta ou colateral: impedem (arts. 51 e 56). Os demais pedem conferência.
    IMPEDEM = (PAI_FILHO, AVO_NETO, IRMAOS)

    cooperado = models.ForeignKey(Cooperado, on_delete=models.CASCADE, related_name='parentescos')
    parente = models.ForeignKey(Cooperado, on_delete=models.CASCADE, related_name='parentescos_de')
    tipo = models.CharField(max_length=14, choices=TIPOS)
    observacao = models.CharField('observação', max_length=200, blank=True)
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    registrado_em = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Parentesco entre associados'
        verbose_name_plural = 'Parentescos entre associados'
        constraints = [models.UniqueConstraint(fields=['cooperado', 'parente'], name='parentesco_unico')]

    def __str__(self):
        return f'{self.cooperado} — {self.parente}: {self.get_tipo_display()}'
