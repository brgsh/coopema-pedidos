"""
Cargos do estatuto e seus mandatos.

Conselho de Administração (art. 33 e 34): presidente, vice-presidente, tesoureiro e secretário, mandato de 3 anos,
associados com 21 anos ou mais. Conselho Fiscal (art. 42): 3 titulares, mandato de 1 ano. Os cargos são ocupados
por associados e dão o acesso do perfil correspondente (perfis.py).
"""

from datetime import date, timedelta

from django.utils import timezone

from . import perfis
from .models import MembroEquipe

MANDATO_ANOS = {perfis.PRESIDENTE: 3, perfis.VICE_PRESIDENTE: 3, perfis.TESOUREIRO: 3, perfis.SECRETARIO: 3,
                perfis.CONSELHO_FISCAL: 1}
IDADE_MINIMA = {perfis.PRESIDENTE: 21, perfis.VICE_PRESIDENTE: 21, perfis.TESOUREIRO: 21, perfis.SECRETARIO: 21,
                perfis.CONSELHO_FISCAL: 18}  # art. 33, parágrafo único (21 anos) e art. 6º, b (18 anos)
TITULARES_FISCAL = 3  # art. 42
AVISO_MANDATO_DIAS = 90


def mais_anos(data, n):
    try:
        return data.replace(year=data.year + n)
    except ValueError:  # 29 de fevereiro
        return data.replace(year=data.year + n, day=28)


def fim_padrao(perfil, inicio):
    """O mandato acaba um dia antes do aniversário do início (3 anos, ou 1 no Conselho Fiscal)."""
    return mais_anos(inicio, MANDATO_ANOS[perfil]) - timedelta(days=1)


def idade(nascimento, hoje=None):
    hoje = hoje or timezone.localdate()
    return hoje.year - nascimento.year - ((hoje.month, hoje.day) < (nascimento.month, nascimento.day))


def ocupantes(perfil):
    """Quem ocupa hoje o cargo (acesso liberado), com o associado e o usuário."""
    return list(MembroEquipe.objects.filter(perfil=perfil, user__is_active=True)
                .select_related('user', 'cooperado').order_by('mandato_inicio', 'pk'))


def titular(perfil):
    """O ocupante do cargo (presidente, vice, tesoureiro ou secretário), ou None."""
    lista = ocupantes(perfil)
    return lista[0] if lista else None


def nome_do_titular(perfil):
    membro = titular(perfil)
    if membro is None:
        return ''
    return (membro.cooperado.nome if membro.cooperado else membro.user.get_full_name() or membro.user.username)


def situacao(hoje=None):
    """Vagas e mandatos: {'vagos': [perfis sem ocupante], 'fiscal_faltam': n, 'mandatos': [(membro, dias_restantes)]}."""
    hoje = hoje or timezone.localdate()
    vagos = [p for p in perfis.CARGOS_ADMINISTRACAO if not ocupantes(p)]
    fiscais = ocupantes(perfis.CONSELHO_FISCAL)
    mandatos = []
    for perfil in perfis.CARGOS:
        for membro in ocupantes(perfil):
            if membro.mandato_fim:
                mandatos.append((membro, (membro.mandato_fim - hoje).days))
    return {'vagos': vagos, 'fiscal_faltam': max(TITULARES_FISCAL - len(fiscais), 0), 'mandatos': mandatos,
            'nenhum': not any(ocupantes(p) for p in perfis.CARGOS)}
