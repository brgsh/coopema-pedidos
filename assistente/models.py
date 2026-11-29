"""
Registro de cada pedido feito ao modelo de linguagem local (serviço coopema-llm): o que foi pedido, por quem, o que
o modelo sugeriu e quanto tempo levou. A sugestão nunca grava nada sozinha: quem pediu confere e confirma na tela
do próprio módulo, e o registro confirmado segue o caminho normal (validação, histórico e auditoria do módulo).
"""
from django.conf import settings
from django.db import models


class Sugestao(models.Model):
    PENDENTE, PRONTA, ERRO = 'pendente', 'pronta', 'erro'
    STATUS = [(PENDENTE, 'Processando'), (PRONTA, 'Pronta'), (ERRO, 'Erro')]

    criado_em = models.DateTimeField(auto_now_add=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='sugestoes_assistente')
    tarefa = models.CharField(max_length=60, help_text='Ex.: caderno.registro')
    contexto = models.JSONField(default=dict, blank=True, help_text='Ex.: {"ciclo": 12}')
    entrada = models.TextField('texto recebido')
    status = models.CharField(max_length=10, choices=STATUS, default=PENDENTE)
    saida = models.JSONField('sugestão', null=True, blank=True)
    erro = models.CharField(max_length=300, blank=True)
    segundos = models.FloatField(null=True, blank=True)
    concluido_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'sugestão do assistente'
        verbose_name_plural = 'sugestões do assistente'
        ordering = ['-criado_em']
        indexes = [models.Index(fields=['tarefa', 'criado_em'])]

    def __str__(self):
        return f'{self.tarefa} #{self.pk} ({self.get_status_display()})'
