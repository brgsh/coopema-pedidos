// Existing encrypted queue contract, shared with the Django capture screens.
export type NucleoOffline={paginaOffline:(url:string)=>Promise<string|null>;contexto:(forcar?:boolean)=>Promise<{owner:string}>};
declare global{interface Window{CoopemaNucleo?:NucleoOffline;CoopemaFila?:unknown;CoopemaOwnerAtual?:()=>string;}}
const carregados=new Map<string,Promise<void>>();
export function script(src:string,sempre=false):Promise<void>{
 if(!sempre&&carregados.has(src))return carregados.get(src)!;
 const p=new Promise<void>((resolve,reject)=>{const s=document.createElement('script');s.src=src;s.async=false;s.onload=()=>resolve();s.onerror=()=>{s.remove();carregados.delete(src);reject(new Error('Não foi possível carregar o registro no aparelho.'));};document.body.append(s);});if(!sempre)carregados.set(src,p);return p;
}
export async function prepararOffline(){await script('/static/pedidos/offline-sessao.js');await script('/static/pedidos/fila-nucleo.js');}
export async function ativarFila(csrf:string){
 let meta=document.querySelector<HTMLMetaElement>('meta[name="csrf-token"]');if(!meta){meta=document.createElement('meta');meta.name='csrf-token';document.head.append(meta);}meta.content=csrf;
 if('serviceWorker' in navigator){await navigator.serviceWorker.register('/sw.js',{scope:'/'});}
 await script('/static/pedidos/fila.js');
}
export async function leituraOffline(url:string):Promise<unknown>{
 await prepararOffline();const text=await window.CoopemaNucleo!.paginaOffline(new URL(url,location.origin).href);if(!text)throw new Error('Abra esta tarefa com internet antes de usar offline.');return JSON.parse(text);
}
