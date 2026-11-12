// Production same-origin gateway; backend owns authentication and all business writes.
import http from 'node:http';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { isIP } from 'node:net';
import { existsSync } from 'node:fs';
const FRONT = Number(process.env.COOPEMA_FRONT_PORT || 8002), BACK = Number(process.env.COOPEMA_BACK_PORT || 8001), EDGE = Number(process.env.COOPEMA_EDGE_PORT || 8000);
for(const p of [FRONT,BACK,EDGE])if(!Number.isInteger(p)||p<1024||p>65535)throw new Error('Porta inválida');
if(new Set([FRONT,BACK,EDGE]).size!==3)throw new Error('Portas devem ser distintas');
const hosts=new Set((process.env.COOPEMA_PUBLIC_HOSTS||'pedidos.bastosborges.adv.br').split(',').map(s=>s.trim().toLowerCase()).filter(Boolean));
const release=process.env.COOPEMA_RELEASE||'nao-identificada';
const maintenancePath=resolve(process.env.COOPEMA_MAINTENANCE_FILE||'/var/lib/coopema-pedidos/manutencao-frontend');
const configPath=resolve(process.env.COOPEMA_ROUTES_FILE||'/etc/coopema-pedidos/rotas-online.json');
const visualCSS = ['fontes.css', 'modelo-global.css', 'estilo-b-modulos.css']
  .map(arquivo => readFileSync(new URL('../pedidos/static/pedidos/' + arquivo, import.meta.url), 'utf8'))
  .join('\n');
const marcaSistema = readFileSync(new URL('../pedidos/static/pedidos/marca-estilo-b.jpg', import.meta.url)).toString('base64');
function paginaSistema(titulo,mensagem){return '<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>COOPEMA</title><style>'+visualCSS+'</style><body class="modelo-coopema estilo-b acesso-modelo" data-layout="conferencia-integral-v1"><a class="marca-publica" href="/app/"><img class="marca-acesso" src="data:image/jpeg;base64,'+marcaSistema+'" alt="" width="110" height="66">COOPEMA</a><main class="card"><div class="auth-hero"><h1>'+titulo+'</h1><p>'+mensagem+'</p></div><div class="estado-publico-conteudo"><a class="button" href="/app/">Tentar novamente</a></div></main></body></html>';}
const server = http.createServer((req, res) => {
  if (!hosts.has((req.headers.host || '').toLowerCase())) {
    res.writeHead(400); return res.end('Origem inválida.');
  }
  if (!req.url?.startsWith('/') || req.url.startsWith('//') || /%2f|%5c|\\/i.test(req.url.split('?')[0])) {
    res.writeHead(400); return res.end('Caminho inválido.');
  }
  const path = req.url.split('?')[0];
  if(existsSync(maintenancePath)){res.writeHead(503,{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store','Retry-After':'60','X-Coopema-Release':release});return res.end(paginaSistema('Atualização do sistema','Estamos concluindo uma atualização. Seus dados continuam preservados. Tente novamente em instantes.'));}
  let novos={};
  let cutover=false, pedidosNext=false, fornecimentosNext=false, fiscalNext=false, financeiroNext=false;
  try {const config=JSON.parse(readFileSync(configPath,'utf8'));if(config.interface==='django'){if(path==='/app'||path.startsWith('/app/')){res.writeHead(302,{Location:'/', 'Cache-Control':'no-store','X-Coopema-Release':release});return res.end();}for(const k of ['recibos','pedidos','fornecimentos','fiscal','financeiro','cooperados','capital','assembleias','atendimento','caderno','trator','gestao','auditoria','administracao','layout'])config[k]='atual';}else if(config.interface&&config.interface!=='integrada')throw new Error('Interface inválida');for(const k of ['cooperados','capital','assembleias','atendimento','caderno','trator','gestao','auditoria','administracao','layout']){if(!['atual','next'].includes(config[k]||'atual'))throw new Error('Configuração inválida');novos[k]=config[k]==='next';}if(!['atual','next'].includes(config.recibos||'atual') || !['atual','next'].includes(config.pedidos||'atual') || !['atual','next'].includes(config.fornecimentos||'atual'))throw new Error('Configuração inválida');cutover=config.recibos==='next';pedidosNext=config.pedidos==='next';fornecimentosNext=config.fornecimentos==='next';for(const k of ['fiscal','financeiro'])if(!['atual','next'].includes(config[k]||'atual'))throw new Error('Configuração inválida');fiscalNext=config.fiscal==='next';financeiroNext=config.financeiro==='next';}
  catch(e){const html=(req.headers.accept||'').includes('text/html');res.writeHead(503,{'Cache-Control':'no-store','Content-Type':html?'text/html; charset=utf-8':'text/plain; charset=utf-8'});return res.end(html?paginaSistema('Sistema temporariamente indisponível','Tente novamente em instantes. Seus registros continuam preservados.'):'Configuração de rotas indisponível.');}
  const caminhos={
    '/recibos/':'/app/recibos/', '/recibos/importar/':'/app/recibos/importacoes/',
    '/recibos/smed/':'/app/recibos/smed/', '/recibos/alteracoes/':'/app/recibos/alteracoes/',
    '/recibos/configuracao/':'/app/recibos/configuracao/', '/recibos/documentos/':'/app/recibos/documentos/',
    '/recibos/modelos/':'/app/recibos/modelos/', '/recibos/trilha/':'/app/recibos/trilha/',
    '/recibos/controle-fiscal/':'/app/recibos/controle-fiscal/',
  };
  let nova=caminhos[path];
  for(const [origem,destino] of [['importacao','importacoes'],['entrega','entregas'],['smed','smed'],['alteracoes','alteracoes']]){
    const m=path.match(new RegExp('^/recibos/'+origem+'/(\\d+)/$'));if(m)nova='/app/recibos/'+destino+'/'+m[1]+'/';
  }
  // Explicit exports/actions must stay in Django even while the page is Next.js.
  if(path==='/recibos/trilha/' && new URL(req.url,'http://localhost').searchParams.get('formato')==='csv')nova=undefined;
  const pedidosCaminhos={
    '/painel/':'escola/','/historico/':'escola/historico/','/admin-painel/':'equipe/',
    '/cadastros/':'cadastros/clientes/','/cadastros/acesso-criado/':'credenciais/',
    '/cadastros/clientes/':'cadastros/clientes/','/cadastros/produtos/':'cadastros/produtos/',
    '/cadastros/contratos/':'cadastros/contratos/','/cadastros/equipe/':'cadastros/equipe/'
  };
  let pedidoNova=pedidosCaminhos[path],novoCadastro=false;
  let m=path.match(/^\/(?:admin-)?cancelar\/(\d+)\/$/);if(m)pedidoNova='pedidos/'+m[1]+'/';
  m=path.match(/^\/admin-clientes\/(\d+)\/(pedidos|novo-pedido)\/$/);if(m)pedidoNova='equipe/clientes/'+m[1]+'/'+(m[2]==='novo-pedido'?'pedido/':'');
  m=path.match(/^\/cadastros\/(clientes|produtos|contratos|equipe|chamadas)\/(\d+|novo|nova)\/(?:editar\/)?$/);
  if(m){novoCadastro=['novo','nova'].includes(m[2]);pedidoNova='cadastros/'+m[1]+'/'+(novoCadastro?'':m[2]+'/');}
  if(pedidosNext && pedidoNova)nova='/app/pedidos/'+pedidoNova;
  const forncaminhos={'/fornecimentos/':'lista/','/fornecimentos/distribuir/':'distribuir/','/fornecimentos/rateio/':'distribuir/','/fornecimentos/notas/':'notas/','/fornecimentos/compradores/':'cadastros/compradores/','/fornecimentos/tabelas/':'cadastros/tabelas/','/fornecimentos/limites/':'cadastros/limites/','/fornecimentos/limites/programa/':'cadastros/programas/','/fornecimentos/cotas/':'cotas/','/portal/':'portal/','/portal/pedidos/':'meus/','/portal/notas/':'minhas-notas/','/portal/extrato/':'meu-extrato/'};
  let fornNova=forncaminhos[path];
  m=path.match(/^\/fornecimentos\/(\d+)\/$/);if(m)fornNova='detalhe/'+m[1]+'/';
  m=path.match(/^\/fornecimentos\/(notas|extrato)\/(\d+)\/$/);if(m)fornNova=m[1]+'/'+m[2]+'/';
  m=path.match(/^\/cooperados\/(\d+)\/compromissos\/$/);if(m)fornNova='compromissos/'+m[1]+'/';
  m=path.match(/^\/fornecimentos\/(compradores|empenhos|tabelas|grupos|limites)\/(\d+|novo|nova)\/(?:editar\/)?$/);
  if(m){novoCadastro=['novo','nova'].includes(m[2]);fornNova='cadastros/'+m[1]+'/'+(novoCadastro?'':m[2]+'/');}
  if(fornecimentosNext&&fornNova)nova='/app/fornecimentos/'+fornNova;
  const fiscalPagina=path.startsWith('/notas/')&&!path.includes('/xml/')&&!path.endsWith('danfe.pdf')&&!path.includes('/gerar/')&&!path.includes('/testar-conexao/');
  const financeiroPagina=path.startsWith('/financeiro/')&&!/\/(baixar|estornar|cancelar|conciliar|criar|ignorar|restaurar|desfazer|apurar|aprovar)\/$/.test(path)&&path!=='/financeiro/repasses/'&&!(path==='/financeiro/exportar/'&&['csv','xlsx'].includes(new URL(req.url,'http://localhost').searchParams.get('formato')));
  if(fiscalNext&&fiscalPagina)nova='/app/fiscal'+path;
  if(financeiroNext&&financeiroPagina)nova='/app'+path;
  const novoModulo=path.startsWith('/capital/')?'capital':/^\/(cooperados|unidades|propriedades|talhoes|setores|admissoes|desligamentos|meu-cadastro)(\/|$)/.test(path)?'cooperados':path.startsWith('/assembleias/')?'assembleias':/^\/(atendimento|minhas-solicitacoes|avisos)(\/|$)/.test(path)?'atendimento':null;
  const arquivoNovo=/\/(arquivo|anexo|edital|ata|presenca|ata-assinada)\/$/.test(path)||path.endsWith('.xlsx');
  const acaoNova=/\/(criar-acesso|nova-senha|acesso|unidade|representantes|documentos|remover|propriedades|talhoes|ativo|referendar|aprovar|recusar|levar-ao-ca|notificar|recurso|concluir|cancelar|chamada|receber|subscrever|transferir|pagar-restituicao|programar|restituir|acao|ciente)\/$/.test(path);
  const novaRota=novoModulo&&novos[novoModulo]&&!arquivoNovo&&!acaoNova&&!fornNova;
  if(novaRota)nova='/app/'+(novoModulo==='capital'?'cooperados':novoModulo)+path;
  const campoModulo=/^\/(caderno|portal\/caderno)(\/|$)/.test(path)||/^\/portal\/pedidos\/\d+\/lotes\/$/.test(path)?'caderno':/^\/(trator|portal\/trator)(\/|$)/.test(path)?'trator':null;
  const campoPagina=campoModulo&&novos[campoModulo]&&!/\/(enviar|foto|comprovante|imprimir)\/$/.test(path)&&!path.includes('/arquivos/')&&!path.includes('/fotos/')&&!/\/foto\/(trator|horimetro|equipamento)\/$/.test(path);
  if(campoPagina)nova='/app/'+campoModulo+path;
  const entradaLayout=novos.layout&&({'/':'/app/','/login/':'/app/login/','/minha-senha/':'/app/senha/'})[path];
  if(entradaLayout)nova=entradaLayout;
  const gestaoPagina=novos.gestao&&['/gestao/','/gestao/numeros/'].includes(path);
  const auditoriaPagina=novos.auditoria&&path.startsWith('/admin-auditoria/')&&new URL(req.url,'http://localhost').searchParams.get('formato')!=='csv';
  if(gestaoPagina)nova=path==='/gestao/'?'/app/gestao/':'/app/gestao/numeros/';
  if(auditoriaPagina)nova='/app/auditoria/'+path.slice('/admin-auditoria/'.length);
  const adminForms=new Set(['recibos/rede','recibos/rota','recibos/escola','recibos/modalidade','recibos/precorede','recibos/documentossemana','recibos/modelorecibo','fornecimentos/tabelapreco','fornecimentos/programa','fornecimentos/regralimite','fornecimentos/comprador','fornecimentos/compromisso','fornecimentos/empenho','fornecimentos/itemprogramado','financeiro/conta','financeiro/categoria','financeiro/itemorcamento','financeiro/projeto','financeiro/movimento','cooperados/unidadeprodutiva','cooperados/propriedade','cooperados/talhao','pedidos/produto','pedidos/chamada']);
  const am=path.match(/^\/admin\/([^/]+)\/([^/]+)\/(.*)$/),sp=new URL(req.url,'http://localhost').searchParams;
  const adminPagina=novos.administracao&&!sp.has('_popup')&&!sp.has('_to_field')&&(path==='/admin/'||am&&adminForms.has(am[1]+'/'+am[2])&&/^(?:|add\/|\d+\/(?:change\/|delete\/|history\/))$/.test(am[3]));
  if(adminPagina)nova='/app/administracao/'+(am?am[1]+'/'+am[2]+'/'+am[3].replace(/^add\/$/,'novo/').replace(/\/change\/$/,'/').replace(/\/delete\/$/,'/excluir/').replace(/\/history\/$/,'/historico/'):'');
  const substituir = (entradaLayout || gestaoPagina || auditoriaPagina || adminPagina || campoPagina || novaRota || (cutover && path.startsWith('/recibos/')) || (pedidosNext && pedidoNova) || (fornecimentosNext && fornNova) || (fiscalNext&&fiscalPagina) || (financeiroNext&&financeiroPagina)) && nova && ['GET','HEAD'].includes(req.method);
  const appNova=path.match(/^\/app\/(cooperados|assembleias|atendimento|caderno|trator|gestao|auditoria|administracao)\/(.*)$/);
  const grupoApp=appNova?(appNova[1]==='cooperados'&&appNova[2].startsWith('capital/')?'capital':appNova[1]):null;
  const retornarApp=appNova&&grupoApp&&!novos[grupoApp];
  const front = !retornarApp && (substituir || path === '/app' || path.startsWith('/app/') || path.startsWith('/_next/'));
  let destino=req.url;
  if(substituir){destino=nova+req.url.slice(path.length);if(novoCadastro){const u=new URL(destino,'http://localhost');u.searchParams.set('novo','1');destino=u.pathname+u.search;}}
  if(retornarApp&&appNova[1]==='gestao'){destino='/gestao/'+appNova[2]+req.url.slice(path.length);}
  else if(retornarApp&&appNova[1]==='auditoria'){destino='/admin-auditoria/'+appNova[2]+req.url.slice(path.length);}
  else if(retornarApp&&appNova[1]==='administracao'){let rest=appNova[2];if(/\/novo\/$/.test(rest))rest=rest.replace(/\/novo\/$/,'/add/');else if(/\/historico\/$/.test(rest))rest=rest.replace(/\/historico\/$/,'/history/');else if(/\/excluir\/$/.test(rest))rest=rest.replace(/\/excluir\/$/,'/delete/');else if(/\/\d+\/$/.test(rest))rest+='change/';destino='/admin/'+rest+req.url.slice(path.length);}
  else if(retornarApp){const raiz=appNova[1]==='cooperados'?'cooperados/':appNova[1]+'/';const nativo=appNova[2]||raiz;destino='/'+nativo+req.url.slice(path.length);if(nativo==='acesso-gerado/')destino='/cadastros/acesso-criado/';}
  if(retornarApp&&appNova[1]==='administracao'){
    const u=new URL(destino,'http://localhost');const pagina=u.searchParams.get('pagina');
    if(pagina&&/^[0-9]+$/.test(pagina)&&Number.isSafeInteger(Number(pagina))&&Number(pagina)>=1){u.searchParams.delete('pagina');u.searchParams.set('p',u.pathname.endsWith('/history/')?pagina:String(Number(pagina)-1));destino=u.pathname+u.search;}
  }
  if(path.startsWith('/legado/'))destino=req.url.replace('/legado/','/');
  const headers = {...req.headers};
  for (const name of Object.keys(headers)) {
    if (name.startsWith('x-forwarded-') || name === 'forwarded' || name === 'x-middleware-subrequest' || name === 'proxy-authorization' || ['connection','proxy-connection','keep-alive','transfer-encoding','upgrade','te','trailer'].includes(name)) delete headers[name];
  }
  headers['x-forwarded-proto'] = req.headers['x-forwarded-proto']==='https'?'https':'http';
  headers['x-forwarded-host'] = req.headers.host;
  headers['x-forwarded-for'] = isIP(req.headers['cf-connecting-ip']||'')?req.headers['cf-connecting-ip']:'127.0.0.1';
  headers.connection='close';
  const upstream = http.request({hostname:'127.0.0.1', port:front?FRONT:BACK, path:destino, method:req.method, headers}, response=>{
    if(substituir)response.headers['x-coopema-canonical-path']=destino;
    const h={...response.headers};
    if (!path.startsWith('/_next/static/')) {
      h['cache-control']='private, no-store, max-age=0';
      delete h.etag; delete h['last-modified'];
    }
    h['x-content-type-options']='nosniff'; h['x-frame-options']='DENY'; h['referrer-policy']='same-origin';
    h['x-coopema-interface']=front?'next':'django';h['x-coopema-release']=release;
    if(front&&(campoModulo||/^\/app\/(caderno|trator)\//.test(path))&&/\/(campo|executar|vistoria)\/$/.test(path)){
      response.pause();
      const identity=http.get({hostname:'127.0.0.1',port:BACK,path:'/_offline/contexto/',headers:{host:req.headers.host,cookie:req.headers.cookie||''}},ir=>{
        ir.resume();if(ir.statusCode===200&&ir.headers['x-coopema-offline-owner'])h['x-coopema-offline-owner']=ir.headers['x-coopema-offline-owner'];
        res.writeHead(response.statusCode||502,h);response.pipe(res);response.resume();
      });identity.setTimeout(3000,()=>identity.destroy());identity.on('error',()=>{if(!res.headersSent){res.writeHead(response.statusCode||502,h);response.pipe(res);response.resume();}});
    }else{res.writeHead(response.statusCode||502,h); response.pipe(res);}
  });
  upstream.setTimeout(30000,()=>upstream.destroy());
  upstream.on('error',()=>{const html=(req.headers.accept||'').includes('text/html');if(!res.headersSent)res.writeHead(502,{'Content-Type':html?'text/html; charset=utf-8':'text/plain; charset=utf-8','Cache-Control':'no-store'});res.end(html?paginaSistema('Sistema temporariamente indisponível','Tente novamente em instantes. Seus registros continuam preservados.'):'Sistema temporariamente indisponível. Tente novamente em instantes.');});
  req.on('aborted',()=>upstream.destroy()); req.pipe(upstream);
});
server.headersTimeout=15000;server.requestTimeout=45000;
server.listen(EDGE,'127.0.0.1',()=>console.log(`Gateway COOPEMA em loopback: ${EDGE}`));
