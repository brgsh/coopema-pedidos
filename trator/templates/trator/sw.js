{% load static %}/*
 * Service worker da COOPEMA (app instalável).
 * - Guarda as telas de campo (execução e vistoria do trator, caderno do produtor) e os estáticos para abrir sem internet.
 * - Sem internet, outras páginas mostram um aviso em vez do erro do navegador.
 * - No Android, envia a fila de registros do trator quando a internet volta, mesmo com o app fechado.
 */
importScripts('{% static "pedidos/fila-nucleo.js" %}');

var CACHE = 'coopema-v4';
var OFFLINE = '{% url "offline" %}';
var GUARDAR_NA_INSTALACAO = [
  OFFLINE, '{% static "pedidos/estilo.css" %}', '{% static "pedidos/logo-topo.jpg" %}',
  '{% static "pedidos/fila-nucleo.js" %}', '{% static "pedidos/fila.js" %}', '{% static "trator/comum.js" %}',
  '{% static "trator/execucao.js" %}', '{% static "trator/vistoria.js" %}', '{% static "caderno/campo.js" %}'
];

self.addEventListener('install', function (evento) {
  evento.waitUntil(caches.open(CACHE).then(function (cache) {
    return cache.addAll(GUARDAR_NA_INSTALACAO);
  }).then(function () { return self.skipWaiting(); }));
});

self.addEventListener('activate', function (evento) {
  evento.waitUntil(caches.keys().then(function (nomes) {
    return Promise.all(nomes.filter(function (n) { return n !== CACHE; }).map(function (n) { return caches.delete(n); }));
  }).then(function () { return self.clients.claim(); }));
});

function guardar(pedido, resposta) {
  if (resposta.ok && !resposta.redirected) {
    var copia = resposta.clone();
    caches.open(CACHE).then(function (cache) { cache.put(pedido, copia); });
  }
  return resposta;
}

self.addEventListener('fetch', function (evento) {
  var pedido = evento.request;
  if (pedido.method !== 'GET') return;
  var url = new URL(pedido.url);
  if (url.origin !== self.location.origin) return;
  var execucao = /^\/trator\/servicos\/\d+\/executar\/$/.test(url.pathname) ||
    ['/trator/vistoria/', '/portal/caderno/campo/'].indexOf(url.pathname) > -1;
  var estatico = url.pathname.indexOf('/static/') === 0;

  if (execucao || estatico) {
    // Internet primeiro (sempre a versão mais nova); sem internet, a última guardada.
    evento.respondWith(fetch(pedido).then(function (r) { return guardar(pedido, r); }).catch(function () {
      return caches.match(pedido).then(function (guardada) { return guardada || Response.error(); });
    }));
  } else if (pedido.mode === 'navigate') {
    evento.respondWith(fetch(pedido).catch(function () { return caches.match(OFFLINE); }));
  }
});

function enviarFila(falharSePendente) {
  return CoopemaNucleo.enviarTudo().then(function (r) {
    return self.clients.matchAll().then(function (clientes) {
      clientes.forEach(function (c) { c.postMessage({tipo: 'fila-enviada'}); });
      if (r.problema && falharSePendente) throw new Error(r.problema);  // o sistema tenta de novo mais tarde
    });
  });
}

// Android: o sistema chama quando a internet volta, mesmo com o app fechado.
self.addEventListener('sync', function (evento) {
  if (evento.tag === 'coopema-fila') evento.waitUntil(enviarFila(true));
});

// A página pede para enviar: o envio continua mesmo se o app for fechado logo depois.
self.addEventListener('message', function (evento) {
  if (evento.data && evento.data.tipo === 'enviar-fila') evento.waitUntil(enviarFila(false));
});
