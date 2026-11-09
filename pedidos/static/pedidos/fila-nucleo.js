/* Fila e cache privados: AES-GCM por conta; a chave não é persistida no IndexedDB/CacheStorage. */
(function(global){
'use strict';
const DB='coopema-segura-v2', PRIVADO='coopema-privado-v5', CHAVE='coopema-contexto-v2';
let memoria=null, emCurso=null, corrente=Promise.resolve();
const enc=new TextEncoder(), dec=new TextDecoder();
function b64(bytes){let s='';for(let i=0;i<bytes.length;i+=32768)s+=String.fromCharCode.apply(null,bytes.subarray(i,i+32768));return btoa(s);}
function bytes(s){return Uint8Array.from(atob(s.replace(/-/g,'+').replace(/_/g,'/')),c=>c.charCodeAt(0));}
function ownerAtual(){return typeof document!=='undefined' && global.CoopemaOwnerAtual?global.CoopemaOwnerAtual():null;}
function conferir(c){if(typeof document!=='undefined' && ownerAtual()!==c.owner){memoria=null;sessionStorage.removeItem(CHAVE);throw new Error('A conta mudou. Entre novamente para acessar os registros.');}}
async function contexto(forcar){
 let atual=ownerAtual();
 if(memoria && !forcar && atual===memoria.owner){conferir(memoria);return memoria;}
 if(typeof document!=='undefined' && !forcar && navigator.onLine===false){
  let salvo=JSON.parse(sessionStorage.getItem(CHAVE)||'null');
  if(salvo && salvo.owner===atual){memoria=salvo;return salvo;}
  throw new Error('Abra esta conta com internet antes de usar offline nesta aba.');
 }
 let r;try{r=await fetch('/_offline/contexto/',{credentials:'same-origin',cache:'no-store',redirect:'error'});}catch(e){
  if(typeof document!=='undefined'&&!forcar){const salvo=JSON.parse(sessionStorage.getItem(CHAVE)||'null');if(salvo&&salvo.owner===atual){memoria=salvo;return salvo;}}
  throw e;
 }
 if(!r.ok)throw new Error('Entre na conta que criou os registros para enviá-los.');
 const c=await r.json();if(!c.owner||!c.segredo||!c.prova)throw new Error('Identidade offline indisponível.');
 conferir(c);memoria=c;
 if(typeof document!=='undefined')sessionStorage.setItem(CHAVE,JSON.stringify(c));
 return c;
}
async function chave(c){return crypto.subtle.importKey('raw',bytes(c.segredo),{name:'AES-GCM'},false,['encrypt','decrypt']);}
async function cifrar(valor,c,ad){
 const iv=crypto.getRandomValues(new Uint8Array(12));
 const data=await crypto.subtle.encrypt({name:'AES-GCM',iv:iv,additionalData:enc.encode(ad)},await chave(c),enc.encode(JSON.stringify(valor)));
 conferir(c);return {iv:b64(iv),cifra:b64(new Uint8Array(data))};
}
async function decifrar(valor,c,ad){
 const data=await crypto.subtle.decrypt({name:'AES-GCM',iv:bytes(valor.iv),additionalData:enc.encode(ad)},await chave(c),bytes(valor.cifra));
 conferir(c);return JSON.parse(dec.decode(data));
}
async function serializar(v){
 if(v instanceof Blob)return {__blob:true,tipo:v.type,dados:b64(new Uint8Array(await v.arrayBuffer()))};
 if(Array.isArray(v))return Promise.all(v.map(serializar));
 if(v && typeof v==='object'){let out={};for(const k of Object.keys(v))out[k]=await serializar(v[k]);return out;}
 return v;
}
function restaurar(v){if(v&&v.__blob)return new Blob([bytes(v.dados)],{type:v.tipo});if(Array.isArray(v))return v.map(restaurar);if(v&&typeof v==='object'){let o={};Object.keys(v).forEach(k=>o[k]=restaurar(v[k]));return o;}return v;}
function abrir(){return new Promise((ok,falha)=>{let r=indexedDB.open(DB,1);r.onupgradeneeded=()=>{r.result.createObjectStore('fila',{keyPath:'pk'});r.result.createObjectStore('rascunhos',{keyPath:'pk'});};r.onsuccess=()=>ok(r.result);r.onerror=()=>falha(r.error);});}
function tx(db,loja,modo,acao){return new Promise((ok,falha)=>{let t=db.transaction(loja,modo),r=acao(t.objectStore(loja));t.oncomplete=()=>ok(r&&'result'in r?r.result:undefined);t.onerror=()=>falha(t.error);t.onabort=()=>falha(t.error);});}
async function operarAgora(loja,modo,acao){
 const c=await contexto(), db=await abrir();
 try{
  const rows=await tx(db,loja,'readonly',s=>s.getAll()), mapa=new Map();
  for(const row of rows.filter(x=>x.owner===c.owner)){
   const v=restaurar(await decifrar(row,c,loja+'|'+row.pk));mapa.set(loja==='fila'?v.chave:v.id,v);
  }
  const gravar=new Map(),apagar=new Set();
  const s={get:k=>({result:mapa.get(k)}),getAll:()=>({result:Array.from(mapa.values())}),
   put:v=>{let k=loja==='fila'?v.chave:v.id;mapa.set(k,v);gravar.set(k,v);apagar.delete(k);},
   delete:k=>{mapa.delete(k);gravar.delete(k);apagar.add(k);}};
  const resultado=acao(s);
  if(modo==='readwrite'){
   let novos=[];for(const [id,v] of gravar){let pk=c.owner+'|'+id;novos.push({pk,owner:c.owner,...await cifrar(await serializar(v),c,loja+'|'+pk)});}
   conferir(c);await tx(db,loja,'readwrite',store=>{for(const id of apagar)store.delete(c.owner+'|'+id);novos.forEach(x=>store.put(x));});
  }
  conferir(c);return resultado&&'result'in resultado?resultado.result:undefined;
 }finally{db.close();}
}
function operar(loja,modo,acao){let p=corrente.catch(()=>{}).then(()=>operarAgora(loja,modo,acao));corrente=p;return p;}
function todos(loja){return operar(loja,'readonly',s=>s.getAll()).then(x=>(x||[]).sort((a,b)=>(a.criado||0)-(b.criado||0)));}
async function enviarItem(item,c,csrf){
 conferir(c);let dados=new FormData();item.campos.forEach(x=>{if(x.blob)dados.append(x.nome,x.blob,x.arquivo||'foto.jpg');else dados.append(x.nome,x.valor);});
 const resposta=await fetch(item.url,{method:'POST',body:dados,credentials:'same-origin',redirect:'error',headers:{'X-CSRFToken':csrf,'Accept':'application/json','X-Coopema-Offline-Owner':c.owner,'X-Coopema-Offline-Prova':c.prova}});
 if(!(resposta.headers.get('Content-Type')||'').includes('application/json'))throw new Error('Servidor indisponível ou sessão encerrada.');
 const corpo=await resposta.json();if(corpo.erro==='offline_identidade')throw new Error('A conta mudou. O registro continua guardado para a conta de origem.');
 conferir(c);return {status:resposta.status,corpo};
}
function enviarTudo(csrf){
 if(emCurso)return emCurso;
 emCurso=(async()=>{
  const out={mensagens:[],avisos:[],problema:null};
  try{
   const c=await contexto(true),itens=await todos('fila'),token=csrf||(await operar('rascunhos','readonly',s=>s.get('csrf'))||{}).valor||'';
   const travados={};
   for(const item of itens){
    if(item.erro||travados[item.servico]){travados[item.servico]=true;continue;}
    let resp;try{resp=await enviarItem(item,c,token);}catch(e){out.problema=e.message||'Sem internet agora.';break;}
    if(resp.status>=500||resp.status===401||resp.status===403&&resp.corpo.erro==='csrf'){out.problema='Servidor indisponível ou sessão encerrada; registros preservados. Entre novamente na conta de origem e tente reenviar.';break;}
    if(resp.corpo.ok){out.mensagens=out.mensagens.concat(resp.corpo.mensagens||[]);out.avisos=out.avisos.concat(resp.corpo.avisos||[]);await operar('fila','readwrite',s=>s.delete(item.chave));}
    else{item.erro=(resp.corpo.erros||['Registro não aceito.']).join(' ');travados[item.servico]=true;await operar('fila','readwrite',s=>s.put(item));}
   }
  }catch(e){out.problema=e.message||'Sem internet agora.';}
  return out;
 })().finally(()=>{emCurso=null;});return emCurso;
}
async function cacheKey(url,c){const h=new Uint8Array(await crypto.subtle.digest('SHA-256',enc.encode(url)));return location.origin+'/_offline/cache/'+c.owner+'/'+b64(h).replace(/\//g,'_').replace(/\+/g,'-');}
async function guardarPagina(pedido,resposta){
 const c=await contexto(true);if(resposta.headers.get('X-Coopema-Offline-Owner')!==c.owner)return;
 const texto=await resposta.clone().text();const cifra=await cifrar({html:texto},c,'pagina|'+pedido.url);
 await (await caches.open(PRIVADO)).put(await cacheKey(pedido.url,c),new Response(JSON.stringify(cifra),{headers:{'Content-Type':'application/octet-stream'}}));
}
async function paginaOffline(url){const c=await contexto(),r=await (await caches.open(PRIVADO)).match(await cacheKey(url,c));if(!r)return null;return (await decifrar(await r.json(),c,'pagina|'+url)).html;}
// Dados v1 não têm autoria comprovável. Nunca atribuir automaticamente à conta atual.
async function legadoPendente(){
 if(!indexedDB.databases)return true;
 const bases=await indexedDB.databases();if(!bases.some(x=>x.name==='coopema'))return false;
 return new Promise((ok,falha)=>{const r=indexedDB.open('coopema');r.onerror=()=>falha(r.error);r.onsuccess=async()=>{const db=r.result;try{const lojas=Array.from(db.objectStoreNames);const fila=lojas.includes('fila')?await tx(db,'fila','readonly',s=>s.getAll()):[];const ras=lojas.includes('rascunhos')?await tx(db,'rascunhos','readonly',s=>s.getAll()):[];ok(fila.length>0||ras.some(x=>x.id!=='csrf'));}catch(e){falha(e);}finally{db.close();}};});
}
async function csrfGuardado(){return (await operar('rascunhos','readonly',s=>s.get('csrf'))||{}).valor||'';}
global.CoopemaNucleo={abrir,operar,todos,enviarTudo,contexto,cifrar,decifrar,guardarPagina,paginaOffline,legadoPendente};
})(self);
