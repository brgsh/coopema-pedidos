/*
 * Núcleo da fila de envios do celular (IndexedDB), usado pela página (fila.js) e pelo service worker (/sw.js),
 * que no Android envia a fila quando a internet volta mesmo com o app fechado.
 * Cada item é um formulário (campos de texto + fotos) com uma chave única; o servidor ignora reenvios da mesma
 * chave, então página e service worker podem tentar ao mesmo tempo sem duplicar.
 */
(function (global) {
  'use strict';
  var BANCO = 'coopema', VERSAO = 1;

  function abrir() {
    return new Promise(function (ok, falha) {
      if (!global.indexedDB) { falha(new Error('sem IndexedDB')); return; }
      var pedido = indexedDB.open(BANCO, VERSAO);
      pedido.onupgradeneeded = function () {
        var db = pedido.result;
        if (!db.objectStoreNames.contains('fila')) db.createObjectStore('fila', {keyPath: 'chave'});
        if (!db.objectStoreNames.contains('rascunhos')) db.createObjectStore('rascunhos', {keyPath: 'id'});
      };
      pedido.onsuccess = function () { ok(pedido.result); };
      pedido.onerror = function () { falha(pedido.error); };
    });
  }

  function operar(loja, modo, acao) {
    return abrir().then(function (db) {
      return new Promise(function (ok, falha) {
        var tx = db.transaction(loja, modo);
        var resultado = acao(tx.objectStore(loja));
        tx.oncomplete = function () { ok(resultado && 'result' in resultado ? resultado.result : undefined); };
        tx.onerror = function () { falha(tx.error); };
        tx.onabort = function () { falha(tx.error); };
      });
    });
  }

  function todos(loja) {
    return operar(loja, 'readonly', function (s) { return s.getAll(); }).then(function (lista) {
      return (lista || []).sort(function (a, b) { return (a.criado || 0) - (b.criado || 0); });
    });
  }

  // O token CSRF da última página aberta fica guardado para o service worker usar.
  function csrfGuardado() {
    return operar('rascunhos', 'readonly', function (s) { return s.get('csrf'); }).then(function (r) {
      return r ? r.valor : '';
    });
  }

  function enviarItem(item, csrf) {
    var dados = new FormData();
    item.campos.forEach(function (c) {
      if (c.blob) dados.append(c.nome, c.blob, c.arquivo || 'foto.jpg');
      else dados.append(c.nome, c.valor);
    });
    return fetch(item.url, {
      method: 'POST', body: dados, credentials: 'same-origin',
      headers: {'X-CSRFToken': csrf, 'Accept': 'application/json'}
    }).then(function (resposta) {
      var tipo = resposta.headers.get('Content-Type') || '';
      if (tipo.indexOf('application/json') === -1) {
        // Sessão expirou (foi para a tela de login) ou outro problema: tenta de novo depois.
        var e = new Error(resposta.redirected || resposta.status === 403
          ? 'Entre no sistema de novo para enviar os registros guardados.' : 'Servidor indisponível.');
        e.tentarDepois = true;
        throw e;
      }
      return resposta.json().then(function (corpo) { return {status: resposta.status, corpo: corpo}; });
    });
  }

  var emCurso = null;

  // Envia na ordem. Para no primeiro erro de rede; erro de regra (400) marca o item e segura os seguintes
  // do mesmo serviço, que dependem dele. Devolve {mensagens, avisos, problema}.
  function enviarTudo(csrf) {
    if (emCurso) return emCurso;
    var travados = {};
    var resultado = {mensagens: [], avisos: [], problema: null};
    emCurso = Promise.all([todos('fila'), csrf ? Promise.resolve(csrf) : csrfGuardado()]).then(function (r) {
      var itens = r[0], token = r[1];
      var cadeia = Promise.resolve(false);
      itens.forEach(function (item) {
        cadeia = cadeia.then(function (parar) {
          if (parar || item.erro || travados[item.servico]) {
            if (item.erro) travados[item.servico] = true;
            return parar;
          }
          return enviarItem(item, token).then(function (resp) {
            if (resp.corpo.ok) {
              resultado.mensagens = resultado.mensagens.concat(resp.corpo.mensagens || []);
              resultado.avisos = resultado.avisos.concat(resp.corpo.avisos || []);
              return operar('fila', 'readwrite', function (s) { s.delete(item.chave); }).then(function () { return false; });
            }
            item.erro = (resp.corpo.erros || ['O sistema não aceitou este registro.']).join(' ');
            travados[item.servico] = true;
            return operar('fila', 'readwrite', function (s) { s.put(item); }).then(function () { return false; });
          }, function (erro) {
            resultado.problema = erro.tentarDepois ? erro.message : 'Sem internet agora.';
            return true;
          });
        });
      });
      return cadeia;
    }).then(function () {
      emCurso = null;
      return resultado;
    }, function (erro) {
      emCurso = null;
      throw erro;
    });
    return emCurso;
  }

  global.CoopemaNucleo = {abrir: abrir, operar: operar, todos: todos, enviarTudo: enviarTudo};
})(self);
