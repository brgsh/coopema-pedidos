"""
Como cada comprador escreve o produto → produto do sistema. Regra ÚNICA para planilhas e e-mails da SMED,
empenhos, contratos e AFs do Estado (e, no futuro, outros compradores).

Ordem, do mais seguro ao menos:
1. nome já confirmado por uma pessoa para aquela origem (tabela de correspondências);
2. nome igual ao do cadastro (sem acento, maiúsculas, pontuação);
3. igual a menos de plural ("Tomates" = "Tomate");
4. o nome do cadastro no começo e o resto só qualificadores ("Aipim descascado", "Alface u n", "Rúcula mç").

Nunca por "parecido": "Couve Flor" NÃO vira "Couve", "Morango" NÃO vira "Moranga". Quando não identifica, devolve
os parecidos só como SUGESTÃO, para a pessoa escolher; a escolha vira correspondência confirmada e vale das
próximas vezes.
"""
import difflib
import re
import unicodedata

QUALIFICADORES = {'descascado', 'descascada', 'descascados', 'descascadas', 'in', 'natura', 'u', 'n', 'un', 'und',
                  'unid', 'unidade', 'unidades', 'mc', 'maco', 'macos', 'molho', 'molhos', 'kg', 'kgs', 'quilo',
                  'organico', 'organica', 'organicos', 'organicas', 'fresco', 'fresca', 'frescos', 'frescas', 'cx',
                  'caixa', 'pct', 'pacote', 'pe', 'pes', 'cabeca', 'cabecas', 'g', 'gr', 'gramas', 'tipo', 'extra',
                  'especial', 'de', 'em', 'a', 'o'}


def normalizar(texto):
    """Sem acento, minúsculo, só letras/números, espaços simples."""
    t = unicodedata.normalize('NFKD', str(texto or '')).encode('ascii', 'ignore').decode().lower()
    return ' '.join(re.sub(r'[^a-z0-9 ]', ' ', t).split())


def _singular(palavra):
    if len(palavra) > 4 and palavra.endswith('oes'):
        return palavra[:-3] + 'ao'
    if len(palavra) > 4 and palavra.endswith('aes'):
        return palavra[:-3] + 'ao'
    if len(palavra) > 4 and palavra.endswith(('res', 'zes', 'les')):
        return palavra[:-2]
    if len(palavra) > 3 and palavra.endswith('s'):
        return palavra[:-1]
    return palavra


def _chave(texto):
    return ' '.join(_singular(p) for p in normalizar(texto).split())


def _sem_numeros(palavras):
    return [p for p in palavras if not re.fullmatch(r'\d+([.,]\d+)?(kg|g|gr|un)?', p)]


class Resultado:
    """produto (ou None), como foi achado ('confirmado', 'igual', 'plural', 'qualificador', None), aviso, sugestões."""

    def __init__(self, produto=None, como=None, aviso=None, sugestoes=()):
        self.produto, self.como, self.aviso, self.sugestoes = produto, como, aviso, list(sugestoes)

    def __iter__(self):  # compatível com "produto, aviso = achar(...)"
        return iter((self.produto, self.aviso))


def identificar(nome, *, confirmados=None, produtos=None):
    """
    `confirmados`: {nome normalizado: produto} confirmados para a origem. `produtos`: lista de produtos candidatos
    (padrão: os ativos). Devolve Resultado.
    """
    from .models import Produto
    original = ' '.join(str(nome or '').split())
    alvo = normalizar(original)
    if not alvo:
        return Resultado()
    confirmados = confirmados or {}
    if alvo in confirmados:
        return Resultado(confirmados[alvo], 'confirmado')
    if produtos is None:
        produtos = list(Produto.objects.filter(ativo=True))
    iguais = [p for p in produtos if normalizar(p.nome) == alvo]
    if len(iguais) == 1:
        return Resultado(iguais[0], 'igual')
    chave = _chave(original)
    plurais = [p for p in produtos if _chave(p.nome) == chave]
    if len(plurais) == 1:
        return Resultado(plurais[0], 'plural', f'"{original}" entendido como {plurais[0].nome}.')
    palavras = _sem_numeros(chave.split())
    contidos = []
    for p in produtos:
        pn = _chave(p.nome).split()
        if pn and palavras[:len(pn)] == pn and set(palavras[len(pn):]) <= QUALIFICADORES:
            contidos.append((len(pn), p))
    if contidos:
        maior = max(n for n, _ in contidos)
        melhores = [p for n, p in contidos if n == maior]
        if len(melhores) == 1:
            return Resultado(melhores[0], 'qualificador', f'"{original}" entendido como {melhores[0].nome}.')
    sugestoes = parecidos(original, produtos)
    lista = ', '.join(p.nome for p in sugestoes) or 'nenhum parecido'
    return Resultado(None, None, f'Produto "{original}" não identificado (parecidos: {lista}): escolha o produto.',
                     sugestoes)


def parecidos(nome, produtos, quantos=3):
    alvo = normalizar(nome)
    notas = sorted(((difflib.SequenceMatcher(None, alvo, normalizar(p.nome)).ratio(), p) for p in produtos),
                   key=lambda x: -x[0])
    return [p for nota, p in notas[:quantos] if nota >= 0.5]


# ─── Correspondências confirmadas ────────────────────────────────────────────

def confirmados_da_origem(origem):
    from .models import NomeProdutoComprador
    return {n.nome_normalizado: n.produto
            for n in NomeProdutoComprador.objects.filter(origem=origem).select_related('produto')}


def achar(origem, nome):
    return identificar(nome, confirmados=confirmados_da_origem(origem))


def confirmar(origem, nome, produto, usuario):
    """Grava (ou troca) "como este comprador escreve" → produto. Sempre com quem confirmou e histórico."""
    from django.core.exceptions import ValidationError
    from .models import NomeProdutoComprador
    alvo = normalizar(nome)
    if not alvo:
        raise ValidationError('Nome vazio.')
    atual = NomeProdutoComprador.objects.filter(origem=origem, nome_normalizado=alvo).first()
    if atual and atual.produto_id == produto.pk:
        return atual
    if atual is None:
        atual = NomeProdutoComprador(origem=origem, nome=' '.join(str(nome).split())[:120])
    atual.produto, atual.confirmado_por = produto, usuario
    atual._history_user = usuario
    atual.save()
    return atual
