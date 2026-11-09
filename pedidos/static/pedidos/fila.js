/*
 * Fila de envios na página (para registrar o trator e o caderno de campo sem internet). O trabalho pesado está em fila-nucleo.js,
 * que o service worker também usa. Carregado em todas as páginas da equipe e dos cooperados (base.html): a fila
 * anda mesmo fora da tela onde o registro foi feito, e um aviso no topo mostra o que espera internet.
 */
(function () {
  'use strict';
  var N = window.CoopemaNucleo;
  var ouvintes = [];

  function csrf() {
    var meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.content : '';
  }

  function avisar() {
    return N.todos('fila').then(function (itens) {
      ouvintes.forEach(function (f) { try { f(itens); } catch (e) {} });
      atualizarSelo(itens);
      return itens;
    });
  }

  // Aviso no topo de qualquer página: "2 registros esperando internet".
  function atualizarSelo(itens) {
    var selo = document.getElementById('fila-selo');
    if (!itens.length) { if (selo) selo.remove(); return; }
    if (!selo) {
      selo = document.createElement('div');
      selo.id = 'fila-selo';
      selo.className = 'aviso aviso-atencao';
      selo.style.margin = '0 0 1rem';
      var main = document.querySelector('main');
      if (main) main.insertBefore(selo, main.firstChild);
    }
    var comErro = itens.some(function (i) { return i.erro; });
    selo.textContent = comErro
      ? '⚠ Há registro feito sem internet que o sistema não aceitou. Abra a tela onde ele foi feito para ver.'
      : '📶 ' + itens.length + ' registro' + (itens.length > 1 ? 's' : '') +
        ' guardado' + (itens.length > 1 ? 's' : '') + ' no celular, esperando internet para enviar.';
  }

  // No Android, pede ao sistema para avisar o service worker quando a internet voltar (mesmo com o app fechado).
  // Além disso, pede ao service worker para já tentar: se o app for fechado no meio do envio, ele continua.
  function agendarEnvio() {
    if (!('serviceWorker' in navigator)) return;
    navigator.serviceWorker.ready.then(function (reg) {
      if (reg.active) reg.active.postMessage({tipo: 'enviar-fila'});
      if (reg.sync) return reg.sync.register('coopema-fila');
    }).catch(function () {});
  }

  function enviarTudo() {
    return N.enviarTudo(csrf()).then(function (r) { return avisar().then(function () { return r; }); });
  }

  window.CoopemaFila = {
    guardar: function (item) {
      item.criado = Date.now();
      return N.legadoPendente().then(function(pendente) { if(pendente) throw new Error('Há registros de uma versão anterior. Concilie-os na conta de origem antes de continuar neste aparelho.'); return N.operar('fila', 'readwrite', function (s) { s.put(item); }); }).then(function () {
        agendarEnvio();
        return avisar();
      });
    },
    itens: function () { return N.todos('fila'); },
    // Descarta o item com erro e os seguintes do mesmo serviço (para refazer a partir dele).
    descartarDesde: function (chave) {
      return N.todos('fila').then(function (itens) {
        var alvo = itens.filter(function (i) { return i.chave === chave; })[0];
        if (!alvo) return;
        var apagar = itens.filter(function (i) { return i.servico === alvo.servico && i.criado >= alvo.criado; });
        return N.operar('fila', 'readwrite', function (s) { apagar.forEach(function (i) { s.delete(i.chave); }); });
      }).then(avisar);
    },
    enviarTudo: enviarTudo,
    aoMudar: function (f) { ouvintes.push(f); return function(){ouvintes=ouvintes.filter(function(x){return x!==f;});}; },
    rascunho: {
      ler: function (id) { return N.operar('rascunhos', 'readonly', function (s) { return s.get(id); }); },
      gravar: function (id, valor) { return N.operar('rascunhos', 'readwrite', function (s) { s.put({id: id, valor: valor}); }); },
      apagarPrefixo: function (prefixo) {
        return N.todos('rascunhos').then(function(itens) { return N.operar('rascunhos','readwrite',function(s) { itens.filter(function(i){return String(i.id).indexOf(prefixo)===0;}).forEach(function(i){s.delete(i.id);}); }); });
      }
    }
  };

  function tentar() { if (navigator.onLine !== false) enviarTudo().catch(function () {}); }

  function iniciar() {
    // Guarda o token desta sessão para o service worker enviar sozinho.
    if (csrf()) window.CoopemaFila.rascunho.gravar('csrf', csrf()).catch(function () {});
    N.legadoPendente().then(function(pendente){if(pendente){var a=document.createElement('div');a.className='aviso aviso-atencao';a.id='offline-legado';a.textContent='Há registros de uma versão anterior. Concilie-os na conta de origem antes de usar este aparelho compartilhado.';var main=document.querySelector('main');if(main)main.prepend(a);}}).catch(function(){});
    avisar().catch(function () {});
    tentar();
  }
  window.addEventListener('online', tentar);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) tentar(); });
  setInterval(tentar, 60000);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', iniciar);
  else iniciar();

  if ('serviceWorker' in navigator) {
    // O service worker avisa quando enviou algo em segundo plano.
    navigator.serviceWorker.addEventListener('message', function (e) {
      if (e.data && e.data.tipo === 'fila-enviada') avisar().catch(function () {});
    });
    // Pede ao celular para não apagar os registros guardados quando faltar espaço.
    if (navigator.storage && navigator.storage.persist) navigator.storage.persist().catch(function () {});
  }
})();
