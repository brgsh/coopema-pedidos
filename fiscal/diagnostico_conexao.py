"""Erros de transporte com causa útil; nunca registrar texto bruto de exceções.

Uma exceção Requests pode transportar URL, corpo fiscal ou credenciais nos
args. Só campos tipados e vocabulário controlado entram no diagnóstico.
"""
from collections import deque
from datetime import datetime, timezone
import errno
import json
import logging
import socket
import ssl
from urllib.parse import urlsplit
from uuid import uuid4

import requests
from urllib3 import exceptions as ue

logger = logging.getLogger(__name__)
CLASSES = (requests.exceptions.ProxyError, requests.exceptions.SSLError,
    requests.exceptions.ConnectTimeout, requests.exceptions.ReadTimeout,
    requests.exceptions.ConnectionError, requests.exceptions.RequestException,
    ue.NameResolutionError, ue.NewConnectionError, ue.MaxRetryError,
    ue.ConnectTimeoutError, ue.ReadTimeoutError, ue.ProxyError, ue.SSLError,
    socket.gaierror, ssl.SSLError, TimeoutError, OSError)
SERVICOS = {'consulta','status','autorizacao','evento','inutilizacao'}
HOSTS = {'nfe.sefazrs.rs.gov.br','nfe-homologacao.sefazrs.rs.gov.br'}


class FalhaComunicacao(ConnectionError):
    """Mensagem construída neste módulo, segura para apresentação ao operador."""


def analisar(erro):
    fila=deque([erro]);vistos=set();classes=[];codigos=[];objetos=[]
    while fila and len(vistos)<32:
        atual=fila.popleft()
        if id(atual) in vistos:continue
        vistos.add(id(atual));objetos.append(atual)
        # Não utilizar nome de classe arbitrária ou __str__/repr de objetos.
        nome=next((c.__name__ for c in CLASSES if type(atual) is c),'Excecao')
        if nome not in classes:classes.append(nome)
        if isinstance(atual,OSError) and type(atual.errno) is int and -4095<=atual.errno<=4095:
            if atual.errno not in codigos:codigos.append(atual.errno)
        fila.extend(e for e in (atual.__cause__,atual.__context__,getattr(atual,'reason',None),*atual.args)
                    if isinstance(e,BaseException))
    if any(isinstance(e,(requests.exceptions.ProxyError,ue.ProxyError)) for e in objetos):
        categoria='proxy'
    elif any(isinstance(e,(socket.gaierror,ue.NameResolutionError)) for e in objetos):
        categoria='dns'
    elif any(isinstance(e,(requests.exceptions.SSLError,ssl.SSLError,ue.SSLError)) for e in objetos):
        categoria='tls'
    elif any(isinstance(e,(requests.exceptions.ReadTimeout,ue.ReadTimeoutError)) for e in objetos):
        categoria='timeout_leitura'
    elif any(n in (errno.ENETUNREACH,errno.EHOSTUNREACH) for n in codigos):
        categoria='rota'
    elif errno.ECONNREFUSED in codigos:
        categoria='tcp_recusado'
    elif errno.ETIMEDOUT in codigos:
        categoria='timeout_conexao'
    elif any(isinstance(e,ue.NewConnectionError) for e in objetos):
        categoria='abertura_tcp'
    elif any(isinstance(e,(requests.exceptions.ConnectTimeout,ue.ConnectTimeoutError,TimeoutError)) for e in objetos):
        categoria='timeout_conexao'
    else:categoria='transporte'
    return {'categoria':categoria,'cadeia_classes':classes,'errno':codigos}


def falha(erro, *, servico, ambiente, endpoint):
    d=analisar(erro)
    d.update(id=uuid4().hex,utc=datetime.now(timezone.utc).isoformat(),
        servico=servico if servico in SERVICOS else 'desconhecido',
        ambiente=ambiente if type(ambiente) is int and ambiente in (1,2) else None)
    try:host=urlsplit(endpoint).hostname
    except (ValueError,TypeError):host=None
    d['host']=host if host in HOSTS else 'desconhecido'
    # Sem traceback, args, reason textual, URL/caminho/query, XML ou certificado.
    logger.warning('SEFAZ_TRANSPORTE %s',json.dumps(d,sort_keys=True))
    mensagens={
        'rota':'O servidor está sem rota de rede para a SEFAZ. A equipe de infraestrutura deve verificar a saída de rede.',
        'dns':'O servidor não conseguiu resolver o endereço da SEFAZ. A equipe de infraestrutura deve verificar o DNS.',
        'proxy':'Não foi possível conectar pelo proxy. A equipe de infraestrutura deve conferir a configuração autorizada.',
        'tls':'A conexão segura não foi validada. A equipe técnica deve conferir cadeia, hostname e certificado; não desativar a validação.',
        'tcp_recusado':'O destino recusou a conexão. A equipe de infraestrutura deve verificar disponibilidade e regras de acesso.',
        'timeout_conexao':'A abertura da conexão excedeu o tempo limite. Aguarde antes de tentar novamente.',
        'timeout_leitura':'A resposta não chegou no tempo limite. Preserve a pendência e confira a situação antes de novo envio.',
    }
    mensagem=mensagens.get(d['categoria'],'Não foi possível abrir a comunicação com a SEFAZ. A equipe técnica deve verificar a conectividade.')
    return FalhaComunicacao(mensagem+' Referência técnica: '+d['id']+'.')
