// Isolated same-origin router. No production domains or external upstreams.
import http from 'node:http';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
const FRONT = 19102, BACK = 19101, EDGE = 19100;
const configPath=fileURLToPath(new URL('../../runtime/rotas.json',import.meta.url));
const server = http.createServer((req, res) => {
  if (!['127.0.0.1:19100', 'localhost:19100'].includes(req.headers.host || '')) {
    res.writeHead(400); return res.end('Origem inválida.');
  }
  if (!req.url?.startsWith('/') || req.url.startsWith('//') || /%2f|%5c|\\/i.test(req.url.split('?')[0])) {
    res.writeHead(400); return res.end('Caminho inválido.');
  }
  const path = req.url.split('?')[0];
  let cutover=false;
  try {const config=JSON.parse(readFileSync(configPath,'utf8'));if(!['atual','next'].includes(config.recibos))throw new Error('Configuração inválida');cutover=config.recibos==='next';}
  catch(e){if(e.code!=='ENOENT'){res.writeHead(503,{'Cache-Control':'no-store'});return res.end('Configuração de rotas pendente de revisão.');}}
  const substituir = cutover && path==='/recibos/' && ['GET','HEAD'].includes(req.method);
  const front = substituir || path === '/app' || path.startsWith('/app/') || path.startsWith('/_next/');
  let destino=req.url;
  if(substituir)destino='/app/recibos/'+req.url.slice(path.length);
  if(path==='/legado/recibos/')destino='/recibos/'+req.url.slice(path.length);
  const headers = {...req.headers};
  for (const name of Object.keys(headers)) {
    if (name.startsWith('x-forwarded-') || name === 'forwarded' || name === 'x-middleware-subrequest' || name === 'proxy-authorization') delete headers[name];
  }
  headers['x-forwarded-proto'] = 'http';
  headers['x-forwarded-host'] = req.headers.host;
  headers['x-forwarded-for'] = '127.0.0.1';
  const upstream = http.request({hostname:'127.0.0.1', port:front?FRONT:BACK, path:destino, method:req.method, headers}, response=>{
    const h={...response.headers};
    if (!path.startsWith('/_next/static/')) {
      h['cache-control']='private, no-store, max-age=0';
      delete h.etag; delete h['last-modified'];
    }
    h['x-content-type-options']='nosniff'; h['x-frame-options']='DENY'; h['referrer-policy']='same-origin';
    h['x-coopema-staging-interface']=front?'next':'django';
    res.writeHead(response.statusCode||502,h); response.pipe(res);
  });
  upstream.setTimeout(30000,()=>upstream.destroy());
  upstream.on('error',()=>{if(!res.headersSent)res.writeHead(502,{'Content-Type':'text/plain; charset=utf-8','Cache-Control':'no-store'});res.end('Ambiente de validação temporariamente indisponível.');});
  req.on('aborted',()=>upstream.destroy()); req.pipe(upstream);
});
server.headersTimeout=15000;server.requestTimeout=45000;
server.listen(EDGE,'127.0.0.1',()=>console.log(`Staging protegido em http://127.0.0.1:${EDGE}/app/`));
