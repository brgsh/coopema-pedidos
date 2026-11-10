"""Reason/actor for native bulk deletion histories, isolated across requests and threads."""
from contextlib import contextmanager
from contextvars import ContextVar
from django.dispatch import receiver
from simple_history.signals import pre_create_historical_record
_contexto=ContextVar('coopema_motivo_operacao',default=None)
@receiver(pre_create_historical_record,dispatch_uid='coopema_motivo_operacao')
def preencher(sender,history_instance,**kwargs):
 valor=_contexto.get()
 if valor:
  history_instance.history_change_reason=valor[0]
  history_instance.history_user=valor[1]
@contextmanager
def motivo_historico(motivo,autor):
 token=_contexto.set((motivo,autor))
 try:yield
 finally:_contexto.reset(token)
