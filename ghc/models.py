"""
GHC (Grupo Hospitalar Conceição): o que vem do portal do fornecedor.

- AFM (Autorização de Fornecimento): lida do portal com os itens. A equipe confere os produtos e a semana de
  entrega e transforma em EMPENHO do comprador (fornecimentos), que entra na demanda, no rateio e na nota do empenho.
- NF no portal: as notas da COOPEMA que o GHC tem "a pagar" (vencimento) e "pagas" (data e ordem bancária) com as
  retenções. Ligada à NF-e do sistema pelo número; o pagamento dá baixa no financeiro.
- Comprovante anual de retenção (IR/CSLL/COFINS/PIS) por unidade e ano, para a contadora.
- Sincronização: cada leitura do portal, com o resultado, as AFMs ainda não abertas e as tarefas do Workflow.
"""
import datetime

from django.conf import settings
from django.db import models
from simple_history.models import HistoricalRecords


class Configuracao(models.Model):
    """Uma linha só. Liga cada hospital do GHC ao comprador do sistema e diz onde cai o pagamento."""

    comprador_hnsc = models.ForeignKey('fornecimentos.Comprador', on_delete=models.PROTECT, null=True, blank=True,
                                       related_name='+', verbose_name='Hospital Nossa Senhora da Conceição')
    comprador_hcr = models.ForeignKey('fornecimentos.Comprador', on_delete=models.PROTECT, null=True, blank=True,
                                      related_name='+', verbose_name='Hospital Cristo Redentor')
    comprador_femina = models.ForeignKey('fornecimentos.Comprador', on_delete=models.PROTECT, null=True, blank=True,
                                         related_name='+', verbose_name='Hospital Fêmina')
    comprador_bonsucesso = models.ForeignKey('fornecimentos.Comprador', on_delete=models.PROTECT, null=True,
                                             blank=True, related_name='+',
                                             verbose_name='Hospital Federal de Bonsucesso')
    conta = models.ForeignKey('financeiro.Conta', on_delete=models.PROTECT, null=True, blank=True, related_name='+',
                              verbose_name='conta onde o GHC deposita',
                              help_text='Com a conta escolhida, o pagamento visto no portal dá baixa sozinho na NF-e.')
    baixa_automatica = models.BooleanField('dar baixa sozinho quando o GHC pagar', default=True)
    responsavel = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name='+', verbose_name='responsável pela baixa automática',
                                    help_text='Quem salvou a configuração: assina as baixas feitas pela rotina.')
    desde = models.DateField('ler notas desde', default=datetime.date(2026, 1, 1),
                             help_text='Data inicial das notas lidas do portal.')
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'Configuração do GHC'
        verbose_name_plural = 'Configuração do GHC'

    CAMPOS_UNIDADE = {1: 'comprador_hnsc', 2: 'comprador_hcr', 3: 'comprador_femina', 6: 'comprador_bonsucesso'}

    @classmethod
    def atual(cls):
        if not cls.objects.exists():
            cls.objects.create()
        return cls.objects.first()  # lido do banco: datas já como date

    def comprador_da_unidade(self, emp):
        campo = self.CAMPOS_UNIDADE.get(emp)
        return getattr(self, campo) if campo else None

    def compradores(self):
        return [c for c in (getattr(self, campo) for campo in self.CAMPOS_UNIDADE.values()) if c is not None]


class Sincronizacao(models.Model):
    ANDAMENTO, OK, ERRO = 'andamento', 'ok', 'erro'
    SITUACOES = [(ANDAMENTO, 'Em andamento'), (OK, 'Concluída'), (ERRO, 'Com erro')]

    inicio = models.DateTimeField(auto_now_add=True)
    fim = models.DateTimeField(null=True, blank=True)
    situacao = models.CharField(max_length=10, choices=SITUACOES, default=ANDAMENTO)
    pedida_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                   related_name='+', help_text='Em branco: rotina automática.')
    erro = models.TextField(blank=True)
    resumo = models.JSONField(default=dict, blank=True)
    afms_no_portal = models.JSONField('AFMs listadas no portal', default=list, blank=True)
    tarefas = models.JSONField('tarefas do Workflow', default=list, blank=True)

    class Meta:
        verbose_name = 'Sincronização com o GHC'
        verbose_name_plural = 'Sincronizações com o GHC'
        ordering = ['-inicio']

    def __str__(self):
        return f'{self.inicio:%d/%m/%Y %H:%M} — {self.get_situacao_display()}'

    def novas_no_portal(self):
        """AFMs que ainda precisam ser abertas no portal (só depois disso o sistema consegue ler)."""
        return [a for a in self.afms_no_portal if a.get('nova')]


class AFM(models.Model):
    NOVA, IMPORTADA, IGNORADA = 'nova', 'importada', 'ignorada'
    SITUACOES = [(NOVA, 'A conferir'), (IMPORTADA, 'Virou empenho'), (IGNORADA, 'Ignorada')]

    id_portal = models.PositiveIntegerField('código no portal', unique=True)
    numero = models.CharField('número', max_length=30)
    unidade = models.PositiveSmallIntegerField(null=True, blank=True, help_text='Hospital (código do portal).')
    emitente = models.CharField(max_length=200, blank=True)
    cnpj_emitente = models.CharField(max_length=20, blank=True)
    data = models.DateField(null=True, blank=True)
    processo = models.CharField(max_length=30, blank=True)
    contrato = models.CharField(max_length=30, blank=True)
    vigencia = models.CharField('vigência', max_length=40, blank=True)
    empenho_numero = models.CharField('empenho', max_length=40, blank=True)
    grupo = models.CharField(max_length=120, blank=True)
    local_entrega = models.CharField('local de entrega', max_length=250, blank=True)
    recebimento = models.CharField('recebimento', max_length=250, blank=True)
    prazo_entrega = models.CharField('prazo de entrega', max_length=120, blank=True)
    condicoes_pagamento = models.CharField('condições de pagamento', max_length=120, blank=True)
    total = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    texto = models.TextField('documento (texto)', blank=True)
    situacao = models.CharField(max_length=10, choices=SITUACOES, default=NOVA)
    motivo = models.CharField('motivo (ignorada)', max_length=250, blank=True)
    empenho = models.OneToOneField('fornecimentos.Empenho', on_delete=models.PROTECT, null=True, blank=True,
                                   related_name='afm_ghc')
    lida_em = models.DateTimeField(auto_now_add=True)
    resolvida_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                      related_name='+')
    resolvida_em = models.DateTimeField(null=True, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'AFM do GHC'
        verbose_name_plural = 'AFMs do GHC'
        ordering = ['-data', '-id_portal']

    def __str__(self):
        return f'AFM {self.numero}'

    @property
    def nome_unidade(self):
        from .portal import UNIDADES
        return UNIDADES.get(self.unidade) or self.emitente or 'unidade não identificada'

    def resumo_produtos(self, quantos=3):
        """'Alface Crespa 20 kg · Banana Caturra 10 kg · +2' — para a linha da lista."""
        itens = list(self.itens.all())
        partes = [f'{i.nome_curto()} {i.quantidade_texto()}' for i in itens[:quantos]]
        if len(itens) > quantos:
            partes.append(f'+{len(itens) - quantos}')
        return ' · '.join(partes)


class ItemAFM(models.Model):
    afm = models.ForeignKey(AFM, on_delete=models.CASCADE, related_name='itens')
    item = models.PositiveSmallIntegerField()
    especificacao = models.TextField('especificação')
    codigo = models.CharField('código GHC', max_length=30, blank=True)
    unidade = models.CharField(max_length=20, blank=True)
    quantidade = models.DecimalField(max_digits=12, decimal_places=3)
    valor_unitario = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    valor_total = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    marca = models.CharField(max_length=120, blank=True)
    obs = models.TextField(blank=True)

    class Meta:
        ordering = ['afm', 'item']
        constraints = [models.UniqueConstraint(fields=['afm', 'item'], name='item_afm_unico')]

    def __str__(self):
        return f'{self.item}. {self.especificacao[:60]}'

    def nome_curto(self):
        """As primeiras palavras da especificação, sem detalhes técnicos: 'ALFACE CRESPA, TIPO...' → 'Alface Crespa'."""
        import re
        base = re.split(r'[,;(\-–]| TIPO | EM | COM | DE PRIMEIRA', self.especificacao.upper(), maxsplit=1)[0]
        palavras = base.split()[:3]
        return ' '.join(p.capitalize() if len(p) > 2 else p.lower() for p in palavras) or self.especificacao[:25]

    def quantidade_texto(self):
        q = self.quantidade.normalize()
        q = f'{q:f}'.replace('.', ',') if q != q.to_integral() else f'{int(q):,}'.replace(',', '.')
        return f'{q} {self.unidade.lower()}'.strip()


class NotaPortal(models.Model):
    """Uma NF da COOPEMA como aparece no portal do GHC."""

    A_PAGAR, PAGA = 'a_pagar', 'paga'
    SITUACOES = [(A_PAGAR, 'A pagar'), (PAGA, 'Paga')]

    unidade = models.PositiveSmallIntegerField()
    processo = models.CharField(max_length=30)
    nota_fiscal = models.CharField('NF no portal', max_length=30)
    situacao = models.CharField(max_length=10, choices=SITUACOES)
    vencimento = models.DateField(null=True, blank=True)
    pagamento = models.DateField(null=True, blank=True)
    valor_emitido = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    valor_pago = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    valor_retido = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    ob = models.CharField('ordem bancária', max_length=40, blank=True)
    data_ob = models.DateField('data da OB', null=True, blank=True)
    retencoes = models.JSONField(default=dict, blank=True)
    nota = models.ForeignKey('fiscal.Nota', on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='no_portal_ghc')
    aviso = models.CharField(max_length=250, blank=True, help_text='Por que não ligou com a NF-e ou não deu baixa.')
    baixada_em = models.DateTimeField('baixa dada em', null=True, blank=True)
    retencao_movimento = models.OneToOneField('financeiro.Movimento', on_delete=models.SET_NULL, null=True,
                                              blank=True, related_name='+')
    vista_em = models.DateTimeField('lida pela última vez', auto_now=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = 'NF no portal do GHC'
        verbose_name_plural = 'NFs no portal do GHC'
        ordering = ['-vencimento', '-pagamento']
        constraints = [models.UniqueConstraint(fields=['unidade', 'processo', 'nota_fiscal'], name='nf_portal_unica')]

    def __str__(self):
        return f'NF {self.nota_fiscal} ({self.get_situacao_display()})'

    @property
    def nome_unidade(self):
        from .portal import UNIDADES
        return UNIDADES.get(self.unidade, str(self.unidade))

    def numero(self):
        """Número da NF-e: os dígitos antes de uma barra ('1234/1' → 1234)."""
        import re
        m = re.match(r'\s*0*(\d+)', self.nota_fiscal or '')
        return int(m.group(1)) if m else None


class Comprovante(models.Model):
    """Comprovante anual de retenção (Lei 9.430/96, art. 64) de uma unidade."""

    unidade = models.PositiveSmallIntegerField()
    ano = models.PositiveSmallIntegerField()
    titulo = models.CharField(max_length=200, blank=True)
    dados = models.JSONField(default=dict)
    lido_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Comprovante de retenção do GHC'
        verbose_name_plural = 'Comprovantes de retenção do GHC'
        ordering = ['-ano', 'unidade']
        constraints = [models.UniqueConstraint(fields=['unidade', 'ano'], name='comprovante_ghc_unico')]

    @property
    def nome_unidade(self):
        from .portal import UNIDADES
        return UNIDADES.get(self.unidade, str(self.unidade))
