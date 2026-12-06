from django.apps import AppConfig


class AssembleiasConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'assembleias'
    verbose_name = 'Reuniões, assembleias e atas'

    def ready(self):
        from . import assistente
        assistente.registrar_tarefas()
