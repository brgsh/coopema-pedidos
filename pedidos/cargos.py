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


# ─── Suplentes do Conselho Fiscal e parentesco (Lei 5.764/71, arts. 51 e 56) ─

SUPLENTES_FISCAL = 3  # art. 56: 3 efetivos e 3 suplentes
ADMINISTRACAO, FISCAL = 'administracao', 'fiscal'


def suplentes():
    from .models import SuplenteFiscal
    return list(SuplenteFiscal.objects.filter(assumiu_em__isnull=True, encerrado_em__isnull=True)
                .select_related('cooperado').order_by('ordem'))


def composicao():
    """{'administracao': [cooperados], 'fiscal': [cooperados titulares e suplentes]}."""
    adm = [m.cooperado for p in perfis.CARGOS_ADMINISTRACAO for m in ocupantes(p) if m.cooperado_id]
    fiscal = [m.cooperado for m in ocupantes(perfis.CONSELHO_FISCAL) if m.cooperado_id]
    return {ADMINISTRACAO: adm, FISCAL: fiscal + [s.cooperado for s in suplentes()]}


def _parentes(cooperado):
    """{outro cooperado: (tipo, rótulo)} pelos parentescos declarados (nos dois sentidos)."""
    from cooperados.models import Parentesco
    saida = {}
    for p in Parentesco.objects.filter(cooperado=cooperado).select_related('parente'):
        saida[p.parente.pk] = (p.tipo, p.get_tipo_display())
    for p in Parentesco.objects.filter(parente=cooperado).select_related('cooperado'):
        saida.setdefault(p.cooperado.pk, (p.tipo, p.get_tipo_display()))
    return saida


def _mesma_familia(a, b):
    return a.vinculos.filter(unidade__vinculos__cooperado=b).exists()


def impedimentos(cooperado, orgao, ignorar=()):
    """
    (bloqueios, avisos) para `cooperado` entrar no órgão ('administracao' ou 'fiscal'):
    - Administração: parentes até o 2º grau no próprio Conselho de Administração (art. 51, parágrafo único).
    - Fiscal: parentes até o 2º grau de membros da Administração ou do próprio Conselho Fiscal (art. 56, § 1º).
    Cônjuge, afinidade, "outro" e mesma unidade familiar (CAF) viram aviso para conferir com o estatuto.
    """
    from cooperados.models import Parentesco
    comp = composicao()
    alvo = comp[ADMINISTRACAO] if orgao == ADMINISTRACAO else comp[ADMINISTRACAO] + comp[FISCAL]
    ignorar = {getattr(c, 'pk', c) for c in ignorar} | {cooperado.pk}
    parentes = _parentes(cooperado)
    bloqueios, avisos = [], []
    for outro in alvo:
        if outro.pk in ignorar:
            continue
        onde = 'no Conselho de Administração' if outro in comp[ADMINISTRACAO] else 'no Conselho Fiscal'
        if outro.pk in parentes:
            tipo, rotulo = parentes[outro.pk]
            texto = f'{cooperado} e {outro} ({onde}): {rotulo.split(" — ")[0].lower()}'
            (bloqueios if tipo in Parentesco.IMPEDEM else avisos).append(texto)
        elif _mesma_familia(cooperado, outro):
            avisos.append(f'{cooperado} e {outro} ({onde}) são da mesma unidade familiar (CAF): confira o parentesco.')
    return bloqueios, avisos


def conferencia():
    """Problemas na composição atual dos conselhos: [(gravidade, texto)], sem repetir o mesmo par."""
    comp = composicao()
    vistos, saida = set(), []
    for orgao, membros in ((ADMINISTRACAO, comp[ADMINISTRACAO]), (FISCAL, comp[FISCAL])):
        for c in membros:
            bloqueios, avisos = impedimentos(c, orgao)
            for gravidade, lista in (('impedimento', bloqueios), ('conferir', avisos)):
                for t in lista:
                    chave = frozenset(t.split(' (')[0].split(' e ', 1))
                    if chave not in vistos:
                        vistos.add(chave)
                        saida.append((gravidade, t))
    faltam = SUPLENTES_FISCAL - len(suplentes())
    if faltam > 0:
        saida.append(('vaga', f'{faltam} suplente(s) a menos no Conselho Fiscal (são {SUPLENTES_FISCAL}, art. 56).'))
    return saida
