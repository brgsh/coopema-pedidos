/* Service worker da COOPEMA: guarda a tela de execução do trator e os arquivos estáticos para abrir sem internet. */
var CACHE = 'coopema-v1';

self.addEventListener('install', function () { self.skipWaiting(); });
self.addEventListener('activate', function (evento) { evento.waitUntil(self.clients.claim()); });

self.addEventListener('fetch', function (evento) {
  var pedido = evento.request;
  if (pedido.method !== 'GET') return;
  var url = new URL(pedido.url);
  if (url.origin !== self.location.origin) return;
  var execucao = /^\/trator\/servicos\/\d+\/executar\/$/.test(url.pathname);
  var estatico = url.pathname.indexOf('/static/') === 0;
  if (!execucao && !estatico) return;
  // Internet primeiro (sempre a versão mais nova); sem internet, a última guardada.
  evento.respondWith(fetch(pedido).then(function (resposta) {
    if (resposta.ok && !resposta.redirected) {
      var copia = resposta.clone();
      caches.open(CACHE).then(function (cache) { cache.put(pedido, copia); });
    }
    return resposta;
  }).catch(function () {
    return caches.match(pedido).then(function (guardada) { return guardada || Response.error(); });
  }));
});
