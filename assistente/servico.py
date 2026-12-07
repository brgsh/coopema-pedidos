"""
Conversa com o modelo de linguagem local (llama.cpp, API compatível com OpenAI) em ASSISTENTE_URL.

- A resposta sai sempre num formato fixo (JSON Schema): o modelo não consegue responder fora dele.
- O pedido roda em segundo plano (uma thread): o modelo leva de 20 s a 1 min no processador, mais que o tempo
  limite do gunicorn. Quem pediu consulta a Sugestao até ficar pronta.
- Uma chamada por vez no servidor inteiro (trava em arquivo): os workers do site nunca ficam presos esperando o
  modelo, e o modelo não divide o processador entre vários pedidos.
"""
import fcntl
import json
import logging
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.request

from django.conf import settings
from django.db import close_old_connections, connection
from django.utils import timezone

from .models import Sugestao

log = logging.getLogger(__name__)
TRAVA = os.path.join(tempfile.gettempdir(), 'coopema-assistente.lock')
LIMITE_PENDENTE = 300  # segundos sem resposta: a sugestão é dada como perdida
REPETICOES = 0  # quantas vezes a gramática travou e a chamada foi repetida sem ela (avaliação e diagnóstico)


class Indisponivel(Exception):
    """O modelo não respondeu (serviço parado, demora demais ou resposta fora do formato)."""


def url_base():
    return getattr(settings, 'ASSISTENTE_URL', 'http://127.0.0.1:8090').rstrip('/')


def chamar(sistema, texto, esquema, max_tokens=600, timeout=180, ao_progresso=None, intervalo=5):
    """
    Uma chamada ao modelo. Devolve o JSON já convertido em dict.
    Com `ao_progresso(texto_parcial, segundos)`, a resposta vem em partes (stream) e a função é chamada a cada
    `intervalo` segundos com o que o modelo já escreveu: dá para mostrar o andamento ao vivo.

    Primeiro pede o JSON pelo texto (esquema nas instruções) e confere o formato aqui (`conferir`). Só se vier
    fora do formato repete UMA vez com a gramática do llama.cpp, que prende a resposta ao esquema. A ordem era a
    inversa até 12/2026: a gramática trava no meio de textos em português (ex.: "R$ 4.120,30") e gasta todos os
    tokens; no teste de 07/12/2026 (resumo semanal, 6 vezes, Gemma 4 E4B), com gramática 6 de 6 travaram (~150 s
    cada) e sem ela 6 de 6 saíram certas (~60 s). O llama.cpp mais novo (8b8662c) trava igual.
    """
    global REPETICOES
    livre = {
        'messages': [{'role': 'system', 'content': sistema + '\n\nResponda SOMENTE com um objeto JSON válido, sem '
                      'texto antes ou depois, que siga este JSON Schema:\n' + json.dumps(esquema, ensure_ascii=False)},
                     {'role': 'user', 'content': texto}],
        'temperature': 0, 'max_tokens': max_tokens,
    }
    try:
        bruto = _completar(livre, timeout, ao_progresso, intervalo)
        dados = json.loads(bruto[bruto.index('{'):bruto.rindex('}') + 1])
        conferir(esquema, dados)
        return dados
    except ValueError as e:
        REPETICOES += 1
        log.warning('Resposta fora do formato (%s); repetindo com a gramática.', e)
    preso = {
        'messages': [{'role': 'system', 'content': sistema}, {'role': 'user', 'content': texto}],
        'temperature': 0, 'max_tokens': max_tokens,
        'response_format': {'type': 'json_schema', 'json_schema': {'name': 'resposta', 'schema': esquema}},
    }
    try:
        return json.loads(_completar(preso, timeout, ao_progresso, intervalo))
    except ValueError as e:
        raise Indisponivel('O assistente respondeu fora do formato.') from e


def conferir(esquema, valor, onde='resposta'):
    """Confere o JSON contra o esquema (o que as tarefas usam: tipos, required, enum, pattern, minimum, maxItems, itens). ValueError."""
    tipos = esquema.get('type')
    tipos = [tipos] if isinstance(tipos, str) else (tipos or [])
    python = {'object': dict, 'array': list, 'string': str, 'boolean': bool, 'null': type(None),
              'integer': int, 'number': (int, float)}
    if tipos and not any(isinstance(valor, python[t]) and not (t in ('integer', 'number') and isinstance(valor, bool))
                         for t in tipos):
        raise ValueError(f'{onde}: tipo errado')
    if 'enum' in esquema and valor not in esquema['enum']:
        raise ValueError(f'{onde}: opção fora da lista')
    if 'minimum' in esquema and isinstance(valor, (int, float)) and valor < esquema['minimum']:
        raise ValueError(f'{onde}: abaixo do mínimo')
    if 'maxItems' in esquema and isinstance(valor, list) and len(valor) > esquema['maxItems']:
        raise ValueError(f'{onde}: itens demais')
    if 'pattern' in esquema and isinstance(valor, str) and not re.search(esquema['pattern'], valor):
        raise ValueError(f'{onde}: formato errado')
    if isinstance(valor, dict):
        faltam = [k for k in esquema.get('required', []) if k not in valor]
        if faltam:
            raise ValueError(f'{onde}: falta {", ".join(faltam)}')
        for k, sub in (esquema.get('properties') or {}).items():
            if k in valor:
                conferir(sub, valor[k], k)
    if isinstance(valor, list) and isinstance(esquema.get('items'), dict):
        for n, item in enumerate(valor):
            conferir(esquema['items'], item, f'{onde}[{n}]')

def _completar(corpo, timeout, ao_progresso, intervalo):
    """Texto da resposta do modelo (inteiro). ValueError se veio cortada ou malformada."""
    if ao_progresso:
        corpo = {**corpo, 'stream': True}
    req = urllib.request.Request(url_base() + '/v1/chat/completions', data=json.dumps(corpo).encode(),
                                 headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if not ao_progresso:
                escolha = json.load(r)['choices'][0]
                if escolha.get('finish_reason') == 'length':
                    raise ValueError('resposta cortada no limite de tokens')
                return escolha['message']['content']
            partes, inicio, ultimo, fim = [], time.monotonic(), time.monotonic(), None
            for linha in r:
                linha = linha.decode('utf-8', 'replace').strip()
                if not linha.startswith('data:'):
                    continue
                dado = linha[5:].strip()
                if dado == '[DONE]':
                    break
                escolha = (json.loads(dado).get('choices') or [{}])[0]
                partes.append((escolha.get('delta') or {}).get('content') or '')
                fim = escolha.get('finish_reason') or fim
                if time.monotonic() - ultimo >= intervalo:
                    ultimo = time.monotonic()
                    try:
                        ao_progresso(''.join(partes), round(ultimo - inicio))
                    except Exception:  # andamento é só informativo
                        log.exception('Falha ao registrar o andamento')
            if fim == 'length':
                raise ValueError('resposta cortada no limite de tokens')
            return ''.join(partes)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise Indisponivel(f'Assistente fora do ar ({e.__class__.__name__}).') from e
    except (KeyError, IndexError) as e:
        raise ValueError('resposta sem o campo esperado') from e


def disponivel():
    try:
        with urllib.request.urlopen(url_base() + '/health', timeout=3) as r:
            return json.load(r).get('status') == 'ok'
    except Exception:
        return False


def pedir(tarefa, usuario, entrada, contexto, preparar, sincrono=False):
    """
    Cria a Sugestao e processa em segundo plano.
    preparar(sugestao) -> (sistema, esquema, converter[, opcoes]); converter(saida_do_modelo) -> dict guardado em
    saida; opcoes vão para chamar() (ex.: {'max_tokens': 3000, 'timeout': 900} para documentos longos).
    sincrono=True espera a resposta (rotinas de linha de comando, que terminariam antes da thread).
    """
    s = Sugestao.objects.create(tarefa=tarefa, usuario=usuario, entrada=entrada, contexto=contexto)
    if sincrono or getattr(settings, 'ASSISTENTE_SINCRONO', False):
        _executar(s.pk, preparar)
        s.refresh_from_db()
    else:
        threading.Thread(target=_executar_em_thread, args=(s.pk, preparar), daemon=True).start()
    return s


def _executar_em_thread(pk, preparar):
    close_old_connections()
    try:
        _executar(pk, preparar)
    finally:
        connection.close()


def _executar(pk, preparar):
    s = Sugestao.objects.get(pk=pk)
    inicio = time.monotonic()
    try:
        with open(TRAVA, 'w') as trava:
            fcntl.flock(trava, fcntl.LOCK_EX)
            preparo = preparar(s)
            sistema, esquema, converter = preparo[:3]
            opcoes = preparo[3] if len(preparo) > 3 else {}
            saida = converter(chamar(sistema, s.entrada, esquema, **opcoes))
        s.status, s.saida = Sugestao.PRONTA, saida
    except Indisponivel as e:
        s.status, s.erro = Sugestao.ERRO, str(e)[:300]
    except Exception as e:  # nunca deixar a sugestão pendurada
        log.exception('Falha no assistente (sugestão %s)', pk)
        s.status, s.erro = Sugestao.ERRO, f'Erro interno: {e.__class__.__name__}'
    s.segundos = round(time.monotonic() - inicio, 1)
    s.concluido_em = timezone.now()
    s.save(update_fields=['status', 'saida', 'erro', 'segundos', 'concluido_em'])


def situacao(s, limite=LIMITE_PENDENTE):
    """Estado para a tela; pendente há tempo demais vira erro (ex.: o worker foi reiniciado no meio)."""
    if s.status == Sugestao.PENDENTE and (timezone.now() - s.criado_em).total_seconds() > limite:
        s.status, s.erro = Sugestao.ERRO, 'O assistente demorou demais. Preencha o formulário à mão.'
        s.save(update_fields=['status', 'erro'])
    return s.status


def _normal(valor):
    v = ' '.join(str('' if valor is None else valor).split()).lower()
    return {'on': 'true', 'false': '', '0': ''}.get(v, v)


def comparar(sugeridos, enviados):
    """Campos sugeridos que a pessoa mudou antes de enviar (comparação sem espaços e maiúsculas)."""
    return sorted(k for k, v in (sugeridos or {}).items() if k in enviados and _normal(v) != _normal(enviados[k]))


def marcar(s, desfecho, alterados=()):
    """Registra o que a pessoa fez com a sugestão. Vale o primeiro desfecho: o resto é repetição da mesma tela."""
    if s.desfecho or desfecho not in dict(Sugestao.DESFECHOS):
        return False
    if desfecho == Sugestao.ACEITA and alterados:
        desfecho = Sugestao.CORRIGIDA
    s.desfecho, s.desfecho_em, s.alterados = desfecho, timezone.now(), list(alterados)
    s.save(update_fields=['desfecho', 'desfecho_em', 'alterados'])
    return True


def marcar_enviado(s, enviados):
    """A pessoa enviou o formulário que o assistente preencheu: aceita ou corrigida, conforme os campos."""
    return marcar(s, Sugestao.ACEITA, comparar((s.saida or {}).get('campos'), enviados))
