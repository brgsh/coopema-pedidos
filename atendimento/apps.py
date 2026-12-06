from django.apps import AppConfig


class AtendimentoConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'atendimento'
    verbose_name = 'Solicitações e avisos'

    def ready(self):
        from . import assistente
        assistente.registrar_tarefas()
