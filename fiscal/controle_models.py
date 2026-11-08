"""Observações fiscais: não substituem XMLs, eventos nem o estado original da NF."""
from django.conf import settings
from django.db import models


class CapturaConsulta(models.Model):
    nota = models.OneToOneField('fiscal.Nota', on_delete=models.PROTECT, related_name='consulta_atual')
    documento_hash = models.CharField(max_length=64)
    recebida_em = models.DateTimeField()
    codigo = models.CharField(max_length=4)
    conteudo = models.JSONField()
    selo = models.CharField(max_length=64)


class ProgramacaoConsulta(models.Model):
    nota = models.OneToOneField('fiscal.Nota', on_delete=models.PROTECT)
    etapas = models.JSONField(default=dict)
    tentativas = models.PositiveIntegerField(default=0)
    proxima = models.DateTimeField()
    encerrada = models.BooleanField(default=False)
    alerta = models.CharField(max_length=250, blank=True)
    token = models.CharField(max_length=32, blank=True)
    ocupada_ate = models.DateTimeField(null=True)


class RecepcaoOficial(models.Model):
    nota = models.ForeignKey('fiscal.Nota', on_delete=models.PROTECT)
    recebida_em = models.DateTimeField()
    conteudo = models.JSONField()
    selo = models.CharField(max_length=64)


class PendenciaFiscal(models.Model):
    nota = models.ForeignKey('fiscal.Nota', on_delete=models.PROTECT)
    recibo = models.ForeignKey('recibos.Recibo', on_delete=models.PROTECT)
    identidade = models.CharField(max_length=64)
    motivo = models.CharField(max_length=250)
    criada_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['nota', 'recibo', 'identidade'], name='pendencia_fiscal_unica')]


class AjusteMetadados(models.Model):
    nota = models.ForeignKey('fiscal.Nota', on_delete=models.PROTECT)
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    criado_em = models.DateTimeField(auto_now_add=True)
    motivo = models.TextField()
    fonte = models.FileField(upload_to='fiscal/ajustes/%Y/')
    fonte_hash = models.CharField(max_length=64)
    antes = models.JSONField()
    depois = models.JSONField()
