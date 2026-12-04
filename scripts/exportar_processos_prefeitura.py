#!/usr/bin/env python3
"""
Exporta os processos da COOPEMA no portal da Prefeitura de Gravataí (consulta de processo digital), com os
trâmites, para importar no sistema (Protocolos na prefeitura → Atualizar os processos).

Roda no computador de quem está LOGADO no portal (o servidor não entra lá: o portal bloqueia acesso automatizado).
Só lê. Vai devagar (pausa entre as consultas) e para sozinho, salvando o que já leu, se o portal pedir captcha,
restringir a rede ou derrubar a sessão.

Uso (precisa de Python 3 e da biblioteca requests: pip install requests):
    python exportar_processos_prefeitura.py                 # pergunta o cookie; ano atual
    python exportar_processos_prefeitura.py --ano 2026 --todos

O cookie: no portal logado, F12 → Rede (Network) → atualize → clique na 1ª requisição → Cabeçalhos da requisição
→ copie o valor inteiro de "Cookie:" (ou só o PHPSESSID). Ele não é gravado em lugar nenhum.

Adaptado do cliente que a COOPEMA levantou do portal (IPM Atende.Net, 2026-12).
"""
from __future__ import annotations

import argparse
import getpass
import json
import sys
import time
from datetime import date, datetime

import requests

BASE = 'https://gravatai.atende.net'
EMBED = ('/autoatendimento/servicos/embed/data/'
         'eyJpZCI6ImVsLWkxOWJiYWFkODZjIiwiY29kaWdvIjoiMTkiLCJ0aXBvIjoiMSIsInBhcmFtZXRybyI6e30sImNoYXZlIjp7fSwicHJveHkiOnRydWV9'
         '/servicos/consulta-de-processo-digital/detalhar')
RPC = BASE + EMBED + '/atende.php'
REFERER = BASE + EMBED + '/1'
FORM = {'autoId': '1', 'monitor': '0', 'flush': '0', 'versaoSistema': 'v2', 'portalCidadao': 'true',
        'portalAutoatendimento': 'true'}
CAMPOS = ['tbprocessofluxodinamico.fldcodigo', 'procodigo', 'pronumero', 'proano', 'ano_numero_ordena',
          'requerente_nome', 'observacao_ultimo_tramite', 'proapensado', 'profinalidade', 'tbprocesso.hissequencia',
          'tbprocesso.histipo', 'situacao_formatado', 'data_abertura', 'horario', 'assnumero', 'assunto', 'subnumero',
          'subassunto', 'proorigem', 'ultimo_movimento.movprevisaosaida', 'prodataprevisao',
          'pendenteRequerenteResponsavel', 'data_encerramento', 'tbprocessofluxodinamico.pfddescricaosituacaoatual',
          'tipo_assunto_subassunto', 'permite_complemento']
CAMPOS_HISTORICO = ['assimagem', 'GuiaProcesso.assinado', 'GuiaProcesso.upload.id_arquivo', 'sequencia',
                    'processo.codigo', 'tipo', 'data_hora', 'data', 'hora', 'usuario_principal.codigo',
                    'disponivelPortal', 'Movimento.tipoTramite', 'GuiaProcesso.PessoaCertificado.nomeRazao']


class Parar(Exception):
    """O portal pediu para parar (captcha, rede restrita, sessão caiu)."""


def _j(o):
    return json.dumps(o, ensure_ascii=False, separators=(',', ':'))


class Portal:
    def __init__(self, cookie, pausa):
        self.s = requests.Session()
        self.pausa = pausa
        self.s.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
                          'Chrome/158.0.0.0 Safari/537.36',
            'Accept': 'application/json, text/javascript, */*; q=0.01', 'Accept-Language': 'pt-BR,pt;q=0.9',
            'X-Requested-With': 'XMLHttpRequest', 'Origin': BASE, 'Referer': REFERER, 'Cookie': cookie})

    def _post(self, params, data):
        time.sleep(self.pausa)
        params = {**params, 'ajaxPrevent': str(int(time.time() * 1000))}
        try:
            r = self.s.post(RPC, params=params, data={**data, **FORM}, timeout=60)
        except requests.RequestException as e:
            raise Parar(f'portal não respondeu: {e}')
        texto = r.text
        if 'captcha' in texto.lower() or 'atividade incomum' in texto.lower():
            raise Parar('o portal pediu captcha / restringiu a rede. Espere algumas horas e rode de novo.')
        if r.status_code in (401, 403) or 'Efetue login' in texto:
            raise Parar('a sessão não vale (faça login de novo no navegador e copie o cookie outra vez).')
        if r.status_code >= 400:
            raise Parar(f'o portal respondeu {r.status_code}: {texto[:200]}')
        try:
            return r.json()
        except ValueError:
            raise Parar(f'resposta inesperada do portal: {texto[:200]}')

    def processos(self, ano, pagina, por_pagina=50):
        chave = {'sercodigo': '19', 'sertipo': '1', 'servicos': 'consulta-de-processo-digital', 'detalhar': '1',
                 'janelaAutoId': '1', 'selecionar': False, 'selecionar_multipla': False, 'permiteAcaoSelecionar': False}
        filtro = lambda campo, tipo, valor, tc: {'filtroCampo': campo, 'filtroTipo': tipo, 'filtroValor': valor,
                                                 'filtroValor02': '', 'filtroTipoCampo': tc, 'filtroPodeSalvar': 'true',
                                                 'filtroEncoded': False}
        parametro = {
            'chaveAutoatendimento': True, **chave,
            '__identificadores': {'listaSituacao': None, 'codigoServico': 19, 'tipoServico': 1},
            '__filtros_consulta_processo_requerente': [
                filtro('tbprocesso.histipo', 'IN', '', 'lista_multipla'), filtro('possui_anexo', '=', '', 'lista'),
                filtro('tbprocesso.unicodigo', '=', '', 'booleano'), filtro('processoFluxo', '=', '', 'lista'),
                filtro('etapasAtrasadas', '=', '', 'booleano'),
                {'filtroCampo': 'proano', 'filtroTipo': '=', 'filtroValor': str(ano), 'filtroValor02': '',
                 'filtroTipoCampo': 'ano'},
                {'filtroCampo': 'pronumero', 'filtroTipo': '=', 'filtroValor': '', 'filtroValor02': '',
                 'filtroTipoCampo': 'numerico'}],
            '__order_consulta_processo_requerente': [{'order': 'proano', 'orderT': 'asc', 'tipo': 1},
                                                     {'order': 'pronumero', 'orderT': 'asc', 'tipo': 1}],
            'nome_consulta': 'consulta_processo_requerente',
            '_proxy': {'Rotina': 16111, 'Acao': 101, 'AutoId': 1, 'exigeCaptcha': False, 'caminho': '', 'descricao': None},
            'campos_consulta': CAMPOS, 'dados_agrupador': []}
        res = self._post({'rot': '61072', 'aca': '101', 'ajax': 't', 'processo': 'processaDados',
                          'registros': str(por_pagina), 'pagina': str(pagina), 'selecionar': 'false',
                          'contaRegistros': 'true', 'totalizaRegistros': 'false', 'nivelArvore': 'null'},
                         {'chave': _j(chave), 'caller': 'null', 'parametro': _j(parametro)})
        if not isinstance(res, dict) or 'dados' not in res:
            raise Parar(f'resposta inesperada na lista: {str(res)[:200]}')
        return int(res.get('total') or 0), [d['valor'] for d in res.get('dados') or []]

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
        res = self._post({'rot': '16379', 'aca': '101', 'ajax': 't', 'processo': 'processaDados', 'registros': 'false',
                          'pagina': '0', 'selecionar': 'false', 'contaRegistros': 'true', 'totalizaRegistros': 'false',
                          'nivelArvore': 'null'},
                         {'chave': _j({'procodigo': int(procodigo)}), 'caller': 'null', 'parametro': _j(parametro)})
        if not isinstance(res, dict) or 'dados' not in res:
            raise Parar(f'resposta inesperada no histórico: {str(res)[:200]}')
        return [d['valor'] for d in res.get('dados') or []]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--ano', type=int, default=date.today().year)
    ap.add_argument('--todos', action='store_true', help='trâmites de todos (padrão: só dos que não estão encerrados)')
    ap.add_argument('--pausa', type=float, default=3.0, help='segundos entre consultas (padrão 3; não diminua)')
    ap.add_argument('--saida', default=None)
    a = ap.parse_args()
    cookie = getpass.getpass('Cole o cookie do portal (não aparece na tela) e Enter: ').strip()
    if not cookie:
        sys.exit('Sem cookie.')
    if '=' not in cookie:
        cookie = f'PHPSESSID={cookie}; cidade=padrao'
    saida = a.saida or f'processos_prefeitura_{a.ano}_{datetime.now():%Y%m%d_%H%M}.json'
    p = Portal(cookie, max(a.pausa, 2.0))
    processos, parou = [], ''
    try:
        pagina, total = 0, None
        while total is None or len(processos) < total:
            total, lote = p.processos(a.ano, pagina)
            if not lote:
                break
            processos += lote
            pagina += 1
            print(f'lista: {len(processos)} de {total}')
        for i, proc in enumerate(processos, 1):
            if not a.todos and str(proc.get('situacao_formatado', '')).lower() == 'encerrado':
                continue
            proc['historico'] = p.historico(proc['procodigo'])
            print(f'trâmites {i}/{len(processos)}: {proc.get("ano_numero_ordena")} ({len(proc["historico"])})')
    except Parar as e:
        parou = str(e)
        print('PAROU:', parou)
    except KeyboardInterrupt:
        parou = 'interrompido pela pessoa'
    with open(saida, 'w', encoding='utf-8') as f:
        json.dump({'gerado_em': datetime.now().strftime('%Y-%m-%d %H:%M:%S'), 'ano': a.ano, 'parou': parou,
                   'processos': processos}, f, ensure_ascii=False, indent=1)
    print(f'\n{len(processos)} processo(s) salvos em {saida}.' + (' (incompleto)' if parou else ''))
    print('Envie esse arquivo em Protocolos na prefeitura → Atualizar os processos.')


if __name__ == '__main__':
    main()
