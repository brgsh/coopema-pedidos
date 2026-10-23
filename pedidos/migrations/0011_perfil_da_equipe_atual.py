from django.db import migrations


def dar_perfil(apps, schema_editor):
    """Quem já era da equipe: superusuário vira Administrador; os demais, Administrativo."""
    User = apps.get_model('auth', 'User')
    MembroEquipe = apps.get_model('pedidos', 'MembroEquipe')
    for user in User.objects.filter(is_staff=True, equipe__isnull=True):
        MembroEquipe.objects.create(user=user, perfil='administrador' if user.is_superuser else 'administrativo')


class Migration(migrations.Migration):
    dependencies = [('pedidos', '0010_perfis_da_equipe')]
    operations = [migrations.RunPython(dar_perfil, migrations.RunPython.noop)]
