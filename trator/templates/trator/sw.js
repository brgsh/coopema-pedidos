{% load static %}
importScripts('{% static "pedidos/fila-nucleo.js" %}');
const CACHE='coopema-estaticos-v5',PRIVADO='coopema-privado-v5',OFFLINE='{% url "offline" %}';
const GUARDAR=[OFFLINE,'{% static "pedidos/estilo.css" %}','{% static "pedidos/logo-topo.jpg" %}',
'{% static "pedidos/offline-sessao.js" %}','{% static "pedidos/fila-nucleo.js" %}','{% static "pedidos/fila.js" %}',
'{% static "trator/comum.js" %}','{% static "trator/execucao.js" %}','{% static "trator/vistoria.js" %}','{% static "caderno/campo.js" %}'];
self.addEventListener('install',e=>e.waitUntil(caches.open(CACHE).then(c=>c.addAll(GUARDAR)).then(()=>self.skipWaiting())));
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(names=>Promise.all(names.filter(n=>n.startsWith('coopema-')&&n!==CACHE&&n!==PRIVADO).map(n=>caches.delete(n)))).then(()=>self.clients.claim())));
function abrirOffline(){return new Response(`<!doctype html><html lang="pt-br"><head><meta charset="utf-8"><title>COOPEMA — sem internet</title><script src="{% static 'pedidos/offline-sessao.js' %}"></script><script src="{% static 'pedidos/fila-nucleo.js' %}"></script></head><body><main><p>Sem internet. Abra esta conta com internet nesta aba antes de acessar suas telas guardadas.</p></main><script>CoopemaNucleo.paginaOffline(location.href.split('#')[0]).then(function(html){if(html){document.open();document.write(html);document.close();}}).catch(function(){});</script></body></html>`,{headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store'}});}
self.addEventListener('fetch',e=>{
 const pedido=e.request,url=new URL(pedido.url);if(pedido.method!=='GET'||url.origin!==location.origin)return;
 const pessoal=/^\/trator\/servicos\/\d+\/executar\/$/.test(url.pathname)||['/trator/vistoria/','/portal/caderno/campo/'].includes(url.pathname);
 if(pessoal){e.respondWith(fetch(pedido).then(async r=>{if(r.ok&&!r.redirected){try{await CoopemaNucleo.guardarPagina(pedido,r);}catch(x){}}return r;}).catch(()=>abrirOffline()));}
 else if(url.pathname.startsWith('/static/')){e.respondWith(fetch(pedido).then(async r=>{if(r.ok)(await caches.open(CACHE)).put(pedido,r.clone());return r;}).catch(()=>caches.match(pedido).then(r=>r||Response.error())));}
 else if(pedido.mode==='navigate'){e.respondWith(fetch(pedido).catch(()=>caches.match(OFFLINE)));}
});
async function enviarFila(falhar){const r=await CoopemaNucleo.enviarTudo();(await self.clients.matchAll()).forEach(c=>c.postMessage({tipo:'fila-enviada'}));if(r.problema&&falhar)throw new Error(r.problema);}
self.addEventListener('sync',e=>{if(e.tag==='coopema-fila')e.waitUntil(enviarFila(true));});
self.addEventListener('message',e=>{if(e.data&&e.data.tipo==='enviar-fila')e.waitUntil(enviarFila(false).catch(()=>{}));});
