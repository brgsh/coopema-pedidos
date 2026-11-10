from django.conf import settings
from django.db import models

class TelaPerfil(models.Model):
    tela = models.CharField(max_length=24, default='inicio', editable=False)
    perfil = models.CharField(max_length=32)
    revisao = models.PositiveIntegerField(default=0)
    rascunho = models.JSONField(null=True, blank=True)
    publicada = models.ForeignKey('Publicacao', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    editado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    editado_em = models.DateTimeField(null=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['tela', 'perfil'], name='editor_tela_perfil_unico')]
        verbose_name = 'estado do layout'
        verbose_name_plural = 'estados dos layouts'
    def __str__(self): return self.tela+' · '+self.perfil

class Publicacao(models.Model):
    tela_perfil = models.ForeignKey(TelaPerfil, on_delete=models.PROTECT, related_name='versoes')
    numero = models.PositiveIntegerField()
    layout = models.JSONField(null=True, blank=True)
    acao = models.CharField(max_length=16, choices=[('publicar','Publicação'),('reverter','Reversão'),('padrao','Padrão original')])
    origem = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    autor_nome = models.CharField(max_length=160)
    criada_em = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['tela_perfil', 'numero'], name='editor_publicacao_numero_unico')]
        ordering = ['-numero']
        verbose_name = 'versão publicada'
        verbose_name_plural = 'versões publicadas'
    def __str__(self): return str(self.tela_perfil)+' · v'+str(self.numero)
