"""
Tarefas do assistente que as telas do Next usam pelo endpoint único /api/v1/assistente/.

Cada módulo registra as suas aqui (no ready() do app) com:
- pedir(request, texto, params) -> Sugestao: confere a permissão e o objeto (levanta PermissionDenied/Http404) e
  cria o pedido ao modelo;
- aplicar(request, sugestao) -> mensagem (opcional): grava a sugestão conferida, pelo caminho normal do módulo.

Sem `aplicar`, a sugestão só preenche um formulário da própria tela ({'campos': {nome: valor}}) e quem pediu salva
pelo botão de sempre. Com `aplicar`, a tela mostra a prévia ({'previa': [...]}) e um botão para gravar.
"""
from dataclasses import dataclass
from typing import Callable, Optional

REGISTRO = {}


@dataclass
class Tarefa:
    nome: str
    pedir: Callable
    aplicar: Optional[Callable] = None
    minimo: int = 5          # caracteres mínimos no texto
    maximo: int = 2000       # caracteres máximos no texto


def registrar(nome, pedir, aplicar=None, minimo=5, maximo=2000):
    REGISTRO[nome] = Tarefa(nome, pedir, aplicar, minimo, maximo)


def bloco(tarefa, titulo, dica, *, alvo=None, params=None, exemplo='', botao='Pedir ao assistente', texto=''):
    """O que a API da tela devolve em `assistente` para o Next desenhar a caixa do assistente."""
    t = REGISTRO[tarefa]
    from .models import Sugestao
    tempos = sorted(x for x in Sugestao.objects.filter(tarefa=tarefa, status=Sugestao.PRONTA)
                    .order_by('-criado_em').values_list('segundos', flat=True)[:20] if x)
    return {'tempo_tipico': round(tempos[len(tempos) // 2]) if len(tempos) >= 3 else None,'tarefa': tarefa, 'titulo': titulo, 'dica': dica, 'alvo': alvo, 'params': params or {},
            'exemplo': exemplo, 'botao': botao, 'modo': 'aplicar' if t.aplicar else 'preencher',
            'minimo': t.minimo, 'maximo': t.maximo, 'texto': texto}
