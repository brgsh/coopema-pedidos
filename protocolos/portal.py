"""
Leitura dos processos da COOPEMA no portal da Prefeitura de Gravataí (IPM Atende.Net, gravatai.atende.net).

O servidor entra com o login e a senha do servidor (PREFEITURA_LOGIN / PREFEITURA_SENHA em /etc/coopema-pedidos/env),
lê a lista de processos e os trâmites, e sai. Só LEITURA: nunca abre, responde nem anexa nada.

Login (igual ao navegador, levantado em 2026-12):
  1. GET da página de login (cookie de sessão);
  2. montaTela 1062/102 → a página traz LOGIN_CRYPTO_KEY;
  3. getExigeCaptchaFormularioAjax (1211/102) para o validaLogin: o portal diz se quer captcha agora.
     Se quiser, PARAMOS (não contornamos captcha). Idem se pedir código de verificação (MFA);
  4. validaLogin 1062/102: chave={senhaCrypto, acessoLogin}, dados={tipoLogin, cpfcnpj, codigo, senha=MD5}.
     senhaCrypto = base64(JSON{p1: AES-CBC(senha) em base64, p2: iv hex, p3: salt hex}), chave AES por
     PBKDF2-SHA512(LOGIN_CRYPTO_KEY, salt de 256 bytes, 999 iterações, 32 bytes).
Logado, as consultas não pedem captcha (o captcha do portal vale para quem não está logado).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time

import requests

BASE = 'https://gravatai.atende.net'
LOGIN_PAGINA = (BASE + '/cidadao/acesso/tipo/1/redirect/'
                'YXV0b2F0ZW5kaW1lbnRvL3NlcnZpY29zL2NvbnN1bHRhLWRlLXByb2Nlc3NvLWRpZ2l0YWwvZGV0YWxoYXIvMQ==')
LOGIN_RPC = BASE + '/cidadao/acesso/tipo/1/redirect/atende.php'
URL_REDIRECT = BASE + '/autoatendimento/servicos/consulta-de-processo-digital/detalhar/1/'
EMBED = ('/autoatendimento/servicos/embed/data/'
         'eyJpZCI6ImVsLWkxOWJiYWFkODZjIiwiY29kaWdvIjoiMTkiLCJ0aXBvIjoiMSIsInBhcmFtZXRybyI6e30sImNoYXZlIjp7fSwicHJveHkiOnRydWV9'
         '/servicos/consulta-de-processo-digital/detalhar')
EMBED_RPC = BASE + EMBED + '/atende.php'
EMBED_REFERER = BASE + EMBED + '/1'
PORTAL_RPC = URL_REDIRECT + 'atende.php'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
      'Chrome/158.0.0.0 Safari/537.36')

CAMPOS = ['tbprocessofluxodinamico.fldcodigo', 'procodigo', 'pronumero', 'proano', 'ano_numero_ordena',
          'requerente_nome', 'observacao_ultimo_tramite', 'proapensado', 'profinalidade', 'tbprocesso.hissequencia',
          'tbprocesso.histipo', 'situacao_formatado', 'data_abertura', 'horario', 'assnumero', 'assunto', 'subnumero',
          'subassunto', 'proorigem', 'ultimo_movimento.movprevisaosaida', 'prodataprevisao',
          'pendenteRequerenteResponsavel', 'data_encerramento', 'tbprocessofluxodinamico.pfddescricaosituacaoatual',
          'tipo_assunto_subassunto', 'permite_complemento']
CAMPOS_HISTORICO = ['assimagem', 'GuiaProcesso.assinado', 'GuiaProcesso.upload.id_arquivo', 'sequencia',
                    'processo.codigo', 'tipo', 'data_hora', 'data', 'hora', 'usuario_principal.codigo',
                    'disponivelPortal', 'Movimento.tipoTramite', 'GuiaProcesso.PessoaCertificado.nomeRazao']


class ErroPortal(Exception):
    """Não deu para ler: sem senha, senha recusada, portal fora do ar, formato mudou."""


class PrecisaDePessoa(ErroPortal):
    """O portal pediu captcha ou código de verificação: só uma pessoa resolve. Paramos."""


def _j(o):
    return json.dumps(o, ensure_ascii=False, separators=(',', ':'))


def cifrar(chave, texto, *, salt=None, iv=None):
    """Mesmo formato do Criptografia.criptografaAES do portal (CryptoJS)."""
    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    salt = salt or os.urandom(256)
    iv = iv or os.urandom(16)
    k = hashlib.pbkdf2_hmac('sha512', chave.encode('utf-8'), salt, 999, dklen=32)
    p = padding.PKCS7(128).padder()
    dados = p.update(texto.encode('utf-8')) + p.finalize()
    e = Cipher(algorithms.AES(k), modes.CBC(iv)).encryptor()
    cifrado = e.update(dados) + e.finalize()
    pacote = {'p1': base64.b64encode(cifrado).decode(), 'p2': iv.hex(), 'p3': salt.hex()}
    return base64.b64encode(json.dumps(pacote, separators=(',', ':')).encode('utf-8')).decode()


def decifrar(chave, pacote):
    """Inverso de cifrar (usado só nos testes)."""
    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    o = json.loads(base64.b64decode(pacote))
    k = hashlib.pbkdf2_hmac('sha512', chave.encode('utf-8'), bytes.fromhex(o['p3']), 999, dklen=32)
    d = Cipher(algorithms.AES(k), modes.CBC(bytes.fromhex(o['p2']))).decryptor()
    bruto = d.update(base64.b64decode(o['p1'])) + d.finalize()
    u = padding.PKCS7(128).unpadder()
    return (u.update(bruto) + u.finalize()).decode('utf-8')


def formatar_documento(doc):
    d = re.sub(r'\D', '', doc or '')
    if len(d) == 14:
        return f'{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}'
    if len(d) == 11:
        return f'{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}'
    return doc


def _bloqueio(texto):
    return bool(re.search(r'atividade incomum|acesso foi restrito|valida[cç][aã]o autom[aá]tica de seguran', texto or '',
                          re.I))


class Prefeitura:
    """Uma sessão logada. Use: `with Prefeitura(login, senha) as p:`."""

    def __init__(self, login, senha, *, pausa=3.0, timeout=60):
        if not login or not senha:
            raise ErroPortal('O acesso ao portal da prefeitura não está configurado: falta PREFEITURA_LOGIN ou '
                             'PREFEITURA_SENHA em /etc/coopema-pedidos/env.')
        self.login, self.senha, self.pausa, self.timeout = login, senha, pausa, timeout
        self.s = requests.Session()
        self.s.headers.update({'User-Agent': UA, 'Accept-Language': 'pt-BR,pt;q=0.9'})
        self.ip = ''
        self.usuario = None

    def __enter__(self):
        self.entrar()
        return self

    def __exit__(self, *exc):
        self.s.close()

    # transporte
    def _post(self, url, params, data, referer, *, json_esperado=True):
        time.sleep(self.pausa)
        params = {**params, 'ajax': 't', 'ajaxPrevent': str(int(time.time() * 1000))}
        corpo = {**data, 'autoId': '1', 'monitor': '0', 'flush': '0', 'versaoSistema': 'v2'}
        if self.ip:
            corpo['ip'] = self.ip
        try:
            r = self.s.post(url, params=params, data=corpo, timeout=self.timeout,
                            headers={'X-Requested-With': 'XMLHttpRequest', 'Origin': BASE, 'Referer': referer,
                                     'Accept': 'application/json, text/javascript, */*; q=0.01'})
        except requests.RequestException as e:
            raise ErroPortal(f'Portal da prefeitura não respondeu: {e}') from e
        texto = r.content.decode('utf-8', errors='replace')
        if _bloqueio(texto):
            raise PrecisaDePessoa('O portal da prefeitura pediu verificação de segurança (captcha). A leitura parou; '
                                  'tente mais tarde.')
        if r.status_code in (401, 403):
            raise ErroPortal('A sessão no portal da prefeitura caiu.')
        if r.status_code >= 400:
            raise ErroPortal(f'Portal da prefeitura respondeu {r.status_code}.')
        if not json_esperado:
            return texto
        try:
            return json.loads(texto)
        except ValueError:
            raise ErroPortal(f'Resposta inesperada do portal da prefeitura: {texto[:150]}')

    # login
    def entrar(self):
        try:
            pagina = self.s.get(LOGIN_PAGINA, timeout=self.timeout).content.decode('utf-8', errors='replace')
        except requests.RequestException as e:
            raise ErroPortal(f'Portal da prefeitura fora do ar ou sem rede: {e}') from e
        if _bloqueio(pagina):
            raise PrecisaDePessoa('O portal da prefeitura está restringindo esta rede. Tente mais tarde.')
        m = re.search(r"__sLocalIpAddress'\]\s*=\s*\"([\d.]+)\"", pagina)
        self.ip = m.group(1) if m else ''
        parametro = {'isAcessoPortal': True, 'tipoLogin': 1, 'urlRedirect': URL_REDIRECT, 'exibeBrasao': True,
                     'nomeEntidade': 'MUNICÍPIO DE GRAVATAÍ', 'keyRegraLogin': None, 'bAcessoAssistente': None,
                     'janelaAutoId': '1'}
        tela = self._post(LOGIN_RPC, {'rot': '1062', 'aca': '102', 'processo': 'montaTela'},
                          {'frame': '', 'override': '1', 'chave': '{}', 'caller': 'null', 'parametro': _j(parametro),
                           'dados': '[]'}, LOGIN_PAGINA, json_esperado=False)
        m = re.search(r'LOGIN_CRYPTO_KEY\s*=\s*"([0-9a-fA-F]{16,128})"', tela)
        if not m:
            raise ErroPortal('A tela de login da prefeitura mudou (não achei a chave de criptografia).')
        chave_cripto = m.group(1)
        chave = {'senhaCrypto': cifrar(chave_cripto, self.senha), 'acessoLogin': '0'}
        dados = {'tipoLogin': '1', 'cpfcnpj': formatar_documento(self.login), 'codigo': '',
                 'senha': hashlib.md5(self.senha.encode('utf-8')).hexdigest()}
        exige = self._post(LOGIN_RPC, {'rot': '1211', 'aca': '102', 'processo': 'getExigeCaptchaFormularioAjax'},
                           {'chave': _j(chave), 'caller': 'null', 'dados': _j(dados),
                            'parametro': _j({**parametro, 'formularioValidacaoCaptcha': {
                                'rotina': 1062, 'acao': 102, 'processo': 'validaLogin'}})},
                           LOGIN_PAGINA, json_esperado=False).strip()
        if exige not in ('', 'null', 'false', '0'):
            raise PrecisaDePessoa('O portal da prefeitura pediu captcha para entrar. A leitura parou; uma pessoa '
                                  'precisa entrar pelo navegador e tentar de novo mais tarde.')
        resposta = self._post(LOGIN_RPC, {'rot': '1062', 'aca': '102', 'processo': 'validaLogin'},
                              {'chave': _j(chave), 'caller': 'null', 'parametro': _j(parametro), 'dados': _j(dados)},
                              LOGIN_PAGINA, json_esperado=False).strip()
        if re.search(r'Mfa|codigo de verifica|código de verifica', resposta, re.I) and not resposta.startswith('true;'):
            raise PrecisaDePessoa('O portal da prefeitura pediu código de verificação (duas etapas). Não dá para '
                                  'entrar sozinho.')
        if not resposta.startswith('true;'):
            msg = re.sub(r'<[^>]+>', ' ', resposta)
            raise ErroPortal('O portal da prefeitura recusou o login: ' + ' '.join(msg.split())[:200])
        self.usuario = self.dados_usuario()

    def dados_usuario(self):
        time.sleep(self.pausa)
        r = self.s.get(PORTAL_RPC, params={'rot': '61066', 'aca': '102', 'processo': 'getDadosSessaoUsuarioJson',
                                           'ajax': 't', 'cachePrevent': '%010x' % int(time.time() * 1000)},
                       headers={'Accept': 'application/json, text/plain, */*', 'Referer': URL_REDIRECT},
                       timeout=self.timeout)
        try:
            d = r.json()
        except ValueError:
            d = None
        if not d or not d.get('usucodigo'):
            raise ErroPortal('Entrou no portal da prefeitura, mas a sessão não ficou ativa.')
        return d

    # leitura
    def processos(self, ano, pagina, por_pagina=50):
        chave = {'sercodigo': '19', 'sertipo': '1', 'servicos': 'consulta-de-processo-digital', 'detalhar': '1',
                 'janelaAutoId': '1', 'selecionar': False, 'selecionar_multipla': False, 'permiteAcaoSelecionar': False}
        f = lambda campo, tipo, valor, tc: {'filtroCampo': campo, 'filtroTipo': tipo, 'filtroValor': valor,
                                            'filtroValor02': '', 'filtroTipoCampo': tc, 'filtroPodeSalvar': 'true',
                                            'filtroEncoded': False}
        parametro = {
            'chaveAutoatendimento': True, **chave,
            '__identificadores': {'listaSituacao': None, 'codigoServico': 19, 'tipoServico': 1},
            '__filtros_consulta_processo_requerente': [
                f('tbprocesso.histipo', 'IN', '', 'lista_multipla'), f('possui_anexo', '=', '', 'lista'),
                f('tbprocesso.unicodigo', '=', '', 'booleano'), f('processoFluxo', '=', '', 'lista'),
                f('etapasAtrasadas', '=', '', 'booleano'),
                {'filtroCampo': 'proano', 'filtroTipo': '=', 'filtroValor': str(ano), 'filtroValor02': '',
                 'filtroTipoCampo': 'ano'},
                {'filtroCampo': 'pronumero', 'filtroTipo': '=', 'filtroValor': '', 'filtroValor02': '',
                 'filtroTipoCampo': 'numerico'}],
            '__order_consulta_processo_requerente': [{'order': 'proano', 'orderT': 'asc', 'tipo': 1},
                                                     {'order': 'pronumero', 'orderT': 'asc', 'tipo': 1}],
            'nome_consulta': 'consulta_processo_requerente',
            '_proxy': {'Rotina': 16111, 'Acao': 101, 'AutoId': 1, 'exigeCaptcha': False, 'caminho': '', 'descricao': None},
            'campos_consulta': CAMPOS, 'dados_agrupador': []}
        res = self._post(EMBED_RPC, {'rot': '61072', 'aca': '101', 'processo': 'processaDados',
                                     'registros': str(por_pagina), 'pagina': str(pagina), 'selecionar': 'false',
                                     'contaRegistros': 'true', 'totalizaRegistros': 'false', 'nivelArvore': 'null'},
                         {'chave': _j(chave), 'caller': 'null', 'parametro': _j(parametro),
                          'portalCidadao': 'true', 'portalAutoatendimento': 'true'}, EMBED_REFERER)
        if not isinstance(res, dict) or 'dados' not in res:
            raise ErroPortal(f'Lista de processos em formato inesperado: {str(res)[:150]}')
        return int(res.get('total') or 0), [d['valor'] for d in res.get('dados') or []]

    def todos(self, ano):
        saida, pagina, total = [], 0, None
        while total is None or len(saida) < total:
            total, lote = self.processos(ano, pagina)
            if not lote:
                break
            saida += lote
            pagina += 1
        return saida

    def historico(self, procodigo):
        parametro = {
            'remover_gerador_relatorio': True, 'servico': '19', 'servico.tipo': '1', 'exibe_anexos': '1',
            'isPortal': True, 'janelaAutoId': '1', 'selecionar': False, 'selecionar_multipla': False,
            'permiteAcaoSelecionar': False, 'isVisualizacao': True, 'tiposHistoricosPossibilitaImpressao': '[]',
            '__identificadores': {'ocultarUsuarios': False},
            '__filtros_consulta_historico_processo': [
                {'filtroCampo': 'Movimento.tipoTramite', 'filtroTipo': 'IN', 'filtroValor': '', 'filtroValor02': '',
                 'filtroTipoCampo': 'lista_multipla', 'filtroPodeSalvar': True, 'filtroEncoded': False},
                {'filtroCampo': 'tipo', 'filtroTipo': 'IN', 'filtroValor': '', 'filtroValor02': '',
                 'filtroTipoCampo': 'lista_multipla'},
                {'filtroCampo': 'processo.codigo', 'filtroTipo': '=', 'filtroValor': str(procodigo),
                 'filtroValor02': '', 'filtroTipoCampo': 'numerico'}],
            '__order_consulta_historico_processo': [{'order': 'sequencia', 'orderT': 'asc', 'tipo': 1}],
            'nome_consulta': 'consulta_historico_processo', 'campos_consulta': CAMPOS_HISTORICO, 'dados_agrupador': []}
        res = self._post(EMBED_RPC, {'rot': '16379', 'aca': '101', 'processo': 'processaDados', 'registros': 'false',
                                     'pagina': '0', 'selecionar': 'false', 'contaRegistros': 'true',
                                     'totalizaRegistros': 'false', 'nivelArvore': 'null'},
                         {'chave': _j({'procodigo': int(procodigo)}), 'caller': 'null', 'parametro': _j(parametro),
                          'portalCidadao': 'true', 'portalAutoatendimento': 'true'}, EMBED_REFERER)
        if not isinstance(res, dict) or 'dados' not in res:
            raise ErroPortal(f'Trâmites em formato inesperado: {str(res)[:150]}')
        return [d['valor'] for d in res.get('dados') or []]
