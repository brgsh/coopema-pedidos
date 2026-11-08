from django.conf import settings
from django.db import models


class ReferenciaNota(models.Model):
    documentos = models.ForeignKey('recibos.DocumentosSemana', on_delete=models.PROTECT, related_name='referencias_fiscais')
    nota = models.ForeignKey('fiscal.Nota', on_delete=models.PROTECT)
    chave = models.CharField(max_length=44)
    fonte = models.FileField(upload_to='recibos/referencias/%Y/')
    fonte_hash = models.CharField(max_length=64)
    motivo = models.TextField()
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    criada_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['documentos', 'nota'], name='referencia_fiscal_unica')]


class RegularizacaoFiscal(models.Model):
    recibo = models.ForeignKey('recibos.Recibo', on_delete=models.PROTECT, related_name='regularizacoes')
    original = models.ForeignKey('fiscal.Nota', on_delete=models.PROTECT)
    natureza = models.CharField(max_length=20, choices=[('documental', 'Regularização documental'), ('mercadoria', 'Devolução efetiva')])
    motivo = models.TextField()
    fonte = models.FileField(upload_to='recibos/regularizacoes/%Y/')
    fonte_hash = models.CharField(max_length=64)
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    criada_em = models.DateTimeField(auto_now_add=True)
    estado = models.CharField(max_length=20, default='pendente')
    revisao = models.PositiveIntegerField(default=0)
    idempotencia = models.CharField(max_length=64, unique=True)
    prova = models.JSONField(default=dict)


class AlocacaoFiscal(models.Model):
    regularizacao = models.ForeignKey(RegularizacaoFiscal, on_delete=models.PROTECT, related_name='alocacoes')
    linha_recibo = models.PositiveIntegerField()
    original = models.ForeignKey('fiscal.ItemNota', on_delete=models.PROTECT, related_name='+')
    devolucao = models.ForeignKey('fiscal.ItemNota', on_delete=models.PROTECT, related_name='+')
    nova = models.ForeignKey('fiscal.ItemNota', on_delete=models.PROTECT, related_name='+')
    quantidade = models.DecimalField(max_digits=15, decimal_places=4)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['regularizacao', 'linha_recibo', 'original', 'devolucao', 'nova'], name='alocacao_fiscal_unica')]


class HistoricoRegularizacao(models.Model):
    regularizacao = models.ForeignKey(RegularizacaoFiscal, on_delete=models.PROTECT, related_name='eventos')
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    criada_em = models.DateTimeField(auto_now_add=True)
    estado = models.CharField(max_length=20)
    motivo = models.TextField()
    prova = models.JSONField(default=dict)
