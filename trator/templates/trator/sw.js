{% load static %}
importScripts('{% static "pedidos/fila-nucleo.js" %}');
const CACHE='coopema-estaticos-v7',PRIVADO='coopema-privado-v5',OFFLINE='{% url "offline" %}';
const GUARDAR=[OFFLINE,'{% static "pedidos/modelo-global.css" %}','{% static "pedidos/modelo-nativo.css" %}','{% static "pedidos/modelo-admin.css" %}','{% static "pedidos/modelo-nativo.js" %}','{% static "pedidos/icones-modelo.svg" %}','{% static "pedidos/estilo.css" %}','{% static "pedidos/logo-topo.jpg" %}',
'{% static "pedidos/offline-sessao.js" %}','{% static "pedidos/fila-nucleo.js" %}','{% static "pedidos/fila.js" %}',
'{% static "trator/comum.js" %}','{% static "trator/execucao.js" %}','{% static "trator/vistoria.js" %}','{% static "caderno/campo.js" %}',
'{% static "entregas/rota.js" %}','{% static "entregas/jsQR.js" %}'];
self.addEventListener('install',e=>e.waitUntil(caches.open(CACHE).then(c=>c.addAll(GUARDAR)).then(()=>self.skipWaiting())));
// Preserve predecessor caches and the encrypted v5 page format during upgrade.
self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));
function abrirOffline(){return new Response(`<!doctype html><html lang="pt-br"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>COOPEMA — sem internet</title><link rel="stylesheet" href="{% static 'pedidos/modelo-global.css' %}"><script src="{% static 'pedidos/offline-sessao.js' %}"></script><script src="{% static 'pedidos/fila-nucleo.js' %}"></script></head><body class="modelo-coopema acesso-modelo"><main class="card"><div class="auth-hero"><h1>Sem internet</h1></div><div class="estado-publico-conteudo"><p>Abra esta conta com internet nesta aba antes de acessar suas telas guardadas.</p></div></main><script>CoopemaNucleo.paginaOffline(location.href.split('#')[0]).then(function(html){if(html){document.open();document.write(html);document.close();}}).catch(function(){});</script></body></html>`,{headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store'}});}
self.addEventListener('fetch',e=>{
 const pedido=e.request,url=new URL(pedido.url);if(pedido.method!=='GET'||url.origin!==location.origin)return;
 const pessoal=/^\/(?:app\/trator\/)?trator\/servicos\/\d+\/executar\/$/.test(url.pathname)||/^\/entregas\/viagem\/\d+\/$/.test(url.pathname)||url.pathname==='/entregas/'||['/trator/vistoria/','/portal/caderno/campo/','/app/trator/trator/vistoria/','/app/caderno/portal/caderno/campo/'].includes(url.pathname);
 const contrato=url.pathname==='/api/v1/contexto/'||/^\/api\/v1\/trator\/trator\/servicos\/\d+\/executar\/$/.test(url.pathname)||['/api/v1/caderno/portal/caderno/campo/','/api/v1/trator/trator/vistoria/'].includes(url.pathname);
 if(pessoal||contrato){e.respondWith(fetch(pedido).then(async r=>{if(r.ok&&!r.redirected){try{await CoopemaNucleo.guardarPagina(pedido,r);}catch(x){}}return r;}).catch(()=>contrato?new Response('{"erro":"offline"}',{status:503,headers:{'Content-Type':'application/json','X-Coopema-Offline-Fallback':'1','Cache-Control':'no-store'}}):abrirOffline()));}
 else if(url.pathname.startsWith('/static/')||url.pathname.startsWith('/_next/static/')){e.respondWith(fetch(pedido).then(async r=>{if(r.ok)(await caches.open(CACHE)).put(pedido,r.clone());return r;}).catch(()=>caches.match(pedido).then(r=>r||Response.error())));}
 else if(pedido.mode==='navigate'){e.respondWith(fetch(pedido).catch(()=>caches.match(OFFLINE)));}
});
async function enviarFila(falhar){const r=await CoopemaNucleo.enviarTudo();(await self.clients.matchAll()).forEach(c=>c.postMessage({tipo:'fila-enviada'}));if(r.problema&&falhar)throw new Error(r.problema);}
self.addEventListener('sync',e=>{if(e.tag==='coopema-fila')e.waitUntil(enviarFila(true));});
self.addEventListener('message',e=>{if(e.data&&e.data.tipo==='enviar-fila')e.waitUntil(enviarFila(false).catch(()=>{}));});
