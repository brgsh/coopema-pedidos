/*
 * Fila de envios guardada no celular (IndexedDB), para registrar sem internet.
 * Cada item é um formulário (campos de texto + fotos) com uma chave única; o servidor ignora reenvios da
 * mesma chave. Os itens são enviados na ordem em que foram registrados, sempre que houver internet.
 * Carregado em todas as páginas da equipe (base.html), então a fila anda mesmo fora da tela de execução.
 */
(function () {
  'use strict';
  var BANCO = 'coopema', VERSAO = 1;
  var ouvintes = [];
  var enviando = null;  // o envio em curso (Promise), para quem pedir de novo esperar o mesmo

  function abrir() {
    return new Promise(function (ok, falha) {
      if (!window.indexedDB) { falha(new Error('sem IndexedDB')); return; }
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

  function avisar() {
    return todos('fila').then(function (itens) {
      ouvintes.forEach(function (f) { try { f(itens, !!enviando); } catch (e) {} });
      atualizarSelo(itens);
      return itens;
    });
  }

  // Selo no topo de qualquer página: "2 registros esperando internet".
  function atualizarSelo(itens) {
    var selo = document.getElementById('fila-selo');
    if (!selo) {
      if (!itens.length) return;
      selo = document.createElement('div');
      selo.id = 'fila-selo';
      selo.className = 'aviso aviso-atencao';
      selo.style.margin = '0 0 1rem';
      var main = document.querySelector('main');
      if (main) main.insertBefore(selo, main.firstChild);
    }
    var comErro = itens.filter(function (i) { return i.erro; }).length;
    if (!itens.length) { selo.remove(); return; }
    selo.textContent = comErro
      ? '⚠ Há registro do trator que o sistema não aceitou. Abra a tela do serviço para ver.'
      : '📶 ' + itens.length + ' registro' + (itens.length > 1 ? 's' : '') +
        ' do trator guardado' + (itens.length > 1 ? 's' : '') + ' no celular, esperando internet para enviar.';
  }

  function csrf() {
    var meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.content : '';
  }

  function enviarItem(item) {
    var dados = new FormData();
    item.campos.forEach(function (c) {
      if (c.blob) dados.append(c.nome, c.blob, c.arquivo || 'foto.jpg');
      else dados.append(c.nome, c.valor);
    });
    return fetch(item.url, {
      method: 'POST', body: dados, credentials: 'same-origin',
      headers: {'X-CSRFToken': csrf(), 'Accept': 'application/json'}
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

  // Envia na ordem. Para no primeiro erro de rede; erro de regra (400) marca o item e segura os seguintes
  // do mesmo serviço, que dependem dele.
  function enviarTudo() {
    if (enviando) return enviando;
    var travados = {};
    var resultado = {mensagens: [], avisos: []};
    enviando = todos('fila').then(function (itens) {
      var cadeia = Promise.resolve(false);
      itens.forEach(function (item) {
        cadeia = cadeia.then(function (parar) {
          if (parar || item.erro || travados[item.servico]) {
            if (item.erro) travados[item.servico] = true;
            return parar;
          }
          return enviarItem(item).then(function (r) {
            if (r.corpo.ok) {
              resultado.mensagens = resultado.mensagens.concat(r.corpo.mensagens || []);
              resultado.avisos = resultado.avisos.concat(r.corpo.avisos || []);
              return operar('fila', 'readwrite', function (s) { s.delete(item.chave); }).then(function () { return false; });
            }
            item.erro = (r.corpo.erros || ['O sistema não aceitou este registro.']).join(' ');
            travados[item.servico] = true;
            return operar('fila', 'readwrite', function (s) { s.put(item); }).then(function () { return false; });
          }, function (erro) {
            resultado.problema = erro.message && erro.tentarDepois ? erro.message : 'Sem internet agora.';
            return true;
          });
        });
      });
      return cadeia;
    }).then(function () {
      enviando = null;
      return avisar().then(function () { return resultado; });
    }, function (erro) {
      enviando = null;
      throw erro;
    });
    return enviando;
  }

  window.CoopemaFila = {
    guardar: function (item) {
      item.criado = Date.now();
      return operar('fila', 'readwrite', function (s) { s.put(item); }).then(avisar);
    },
    itens: function () { return todos('fila'); },
    // Descarta o item com erro e os seguintes do mesmo serviço (para refazer a partir dele).
    descartarDesde: function (chave) {
      return todos('fila').then(function (itens) {
        var alvo = itens.filter(function (i) { return i.chave === chave; })[0];
        if (!alvo) return;
        var apagar = itens.filter(function (i) { return i.servico === alvo.servico && i.criado >= alvo.criado; });
        return operar('fila', 'readwrite', function (s) { apagar.forEach(function (i) { s.delete(i.chave); }); });
      }).then(avisar);
    },
    enviarTudo: enviarTudo,
    aoMudar: function (f) { ouvintes.push(f); },
    rascunho: {
      ler: function (id) { return operar('rascunhos', 'readonly', function (s) { return s.get(id); }); },
      gravar: function (id, valor) { return operar('rascunhos', 'readwrite', function (s) { s.put({id: id, valor: valor}); }); },
      apagarPrefixo: function (prefixo) {
        return operar('rascunhos', 'readwrite', function (s) {
          var cursor = s.openCursor();
          cursor.onsuccess = function () {
            var c = cursor.result;
            if (!c) return;
            if (String(c.key).indexOf(prefixo) === 0) c.delete();
            c.continue();
          };
        });
      }
    }
  };

  function tentar() { if (navigator.onLine !== false) enviarTudo().catch(function () {}); }
  window.addEventListener('online', tentar);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) tentar(); });
  setInterval(tentar, 60000);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function () { avisar().catch(function () {}); tentar(); });
  else { avisar().catch(function () {}); tentar(); }

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js').catch(function () {});
  }
})();
