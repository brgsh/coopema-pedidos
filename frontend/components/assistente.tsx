'use client';
// Caixa do assistente local (IA no servidor da COOPEMA). A tela recebe da API `assistente: [bloco]`; cada bloco
// diz a tarefa, o formulário-alvo (modo "preencher") ou se a sugestão é gravada por um botão próprio (modo
// "aplicar"). Nada é enviado sem a pessoa conferir: no modo preencher, só os campos do formulário mudam.
import {FormEvent,useEffect,useRef,useState} from 'react';
import {api,Contexto,ErroAPI} from '../lib/contracts';
import {Registro,registro,lista} from './recibos-comum';

const URL='/api/v1/assistente/';
const ESPERA_MAXIMA=15*60; // segundos: documentos longos podem levar minutos no processador

type Estado={id:number;segundos:number}|null;

export default function Assistente({bloco,ctx,expirou,preencher,aplicado}:{bloco:Registro;ctx:Contexto;expirou:()=>void;preencher:(alvo:string,campos:Record<string,string>,id:number)=>void;aplicado:(mensagem:string)=>void}){
 const [texto,setTexto]=useState(String(bloco.texto||'')),[pedido,setPedido]=useState<Estado>(null),[saida,setSaida]=useState<Registro|null>(null),[erro,setErro]=useState(''),[aviso,setAviso]=useState(''),[ocupado,setOcupado]=useState(false);
 const alerta=useRef<HTMLDivElement>(null);const id='ia-'+String(bloco.tarefa).replace(/\W/g,'-');
 const enviar=(dados:Registro)=>api<Registro>(URL,{method:'POST',headers:{'X-CSRFToken':ctx.csrf,'Content-Type':'application/json'},body:JSON.stringify(dados)});
 function falhou(e:unknown){if(e instanceof ErroAPI&&e.status===401){expirou();return;}setErro((e instanceof Error?e.message:'O assistente não respondeu.')+(e instanceof ErroAPI?' '+Object.values(e.campos).flat().join(' '):''));setPedido(null);}
 useEffect(()=>{if(erro)alerta.current?.focus();},[erro]);
 useEffect(()=>{
  if(!pedido)return;
  let vivo=true;const inicio=Date.now()-pedido.segundos*1000;
  const t=setInterval(async()=>{
   const segundos=Math.round((Date.now()-inicio)/1000);
   if(segundos>ESPERA_MAXIMA){clearInterval(t);setPedido(null);setErro('O assistente demorou demais. Preencha à mão ou tente de novo mais tarde.');return;}
   try{
    const r=await enviar({id:pedido.id});if(!vivo)return;
    if(r.status==='pendente'){setPedido({id:pedido.id,segundos});return;}
    clearInterval(t);setPedido(null);avisarPronto();
    if(r.status==='erro'){setErro(String(r.erro||'O assistente não conseguiu.')+' Preencha à mão ou tente de novo.');return;}
    const s=registro(r.saida);
    if(bloco.modo==='preencher'){
     const campos=Object.fromEntries(Object.entries(registro(s.campos)).map(([k,v])=>[k,String(v)]));
     preencher(String(bloco.alvo),campos,pedido.id);
     setAviso('Formulário "'+String(bloco.alvo)+'" preenchido abaixo. Confira tudo antes de enviar.');
    }
    setSaida({...s,id:pedido.id});
   }catch(e){if(vivo){clearInterval(t);falhou(e);}}
  },3000);
  return()=>{vivo=false;clearInterval(t);};
 // eslint-disable-next-line react-hooks/exhaustive-deps
 },[pedido?.id]);
 // Se a pessoa foi para outra aba enquanto esperava, o título da aba avisa que terminou.
 function avisarPronto(){if(typeof document==='undefined'||!document.hidden)return;const t=document.title;document.title='✦ Pronto — '+t;const volta=()=>{if(!document.hidden){document.title=t;document.removeEventListener('visibilitychange',volta);}};document.addEventListener('visibilitychange',volta);}
 const tipico=Number(bloco.tempo_tipico)||0;
 async function pedir(e:FormEvent<HTMLFormElement>){
  e.preventDefault();if(pedido||ocupado)return;
  setErro('');setAviso('');setSaida(null);setOcupado(true);
  try{const r=await enviar({tarefa:bloco.tarefa,texto,params:registro(bloco.params)});setPedido({id:Number(r.id),segundos:0});}
  catch(e){falhou(e);}finally{setOcupado(false);}
 }
 async function aplicar(){
  if(!saida||ocupado)return;setOcupado(true);setErro('');
  try{const r=await enviar({id:saida.id,aplicar:true});setSaida(null);setTexto('');aplicado(String(r.mensagem||'Sugestão aplicada.'));}
  catch(e){falhou(e);}finally{setOcupado(false);}
 }
 function descartar(){if(saida)enviar({id:saida.id,descartar:true}).catch(()=>{});setSaida(null);setAviso('');}
 const avisos=Array.isArray(saida?.avisos)?(saida!.avisos as unknown[]).map(String):[];
 return <section className="card assistente" aria-labelledby={id}>
  <h2 id={id}><span aria-hidden="true">✦ </span>{String(bloco.titulo)}</h2>
  <p className="muted">{String(bloco.dica)} No celular, dá para ditar pelo microfone do teclado.</p>
  <form onSubmit={pedir}>
   <label className="assistente-texto">O que você quer dizer
    <textarea name="texto" value={texto} onChange={e=>setTexto(e.target.value)} rows={bloco.modo==='aplicar'?8:3} maxLength={Number(bloco.maximo)||2000} placeholder={bloco.exemplo?'Ex.: '+String(bloco.exemplo):undefined} disabled={!!pedido} required minLength={Number(bloco.minimo)||1}/>
   </label>
   <div className="actions"><button className="button primary" type="submit" disabled={!!pedido||ocupado||texto.trim().length<(Number(bloco.minimo)||1)}>{pedido?'O assistente está escrevendo…':String(bloco.botao||'Pedir ao assistente')}</button>
    {pedido&&<span role="status" className="muted">{pedido.segundos} s · {tipico?'costuma levar uns '+(tipico<90?tipico+' segundos':Math.round(tipico/60)+' minutos'):'costuma levar de 20 segundos a 1 minuto'+(bloco.modo==='aplicar'?' (textos longos, alguns minutos)':'')}. Pode continuar na página ou trocar de aba: avisamos no título quando terminar.</span>}</div>
  </form>
  {erro&&<div className="alert erro" role="alert" tabIndex={-1} ref={alerta}>{erro}</div>}
  {aviso&&<p className="alert success" role="status">{aviso} {saida&&bloco.modo==='preencher'&&<button type="button" className="link" onClick={descartar}>Não usar esta sugestão</button>}</p>}
  {avisos.map((a,i)=><p key={i} className="alert warning">{a}</p>)}
  {saida&&bloco.modo==='aplicar'&&<div className="assistente-previa">
   <h3>Prévia: confira antes de aplicar</h3>
   {lista(saida.previa).map((p,i)=><details key={i} open><summary>{String(p.titulo)}</summary>{(Array.isArray(p.linhas)?p.linhas as string[]:[]).map((l,j)=><p key={j}>{l}</p>)}</details>)}
   <div className="actions"><button className="button primary" type="button" onClick={aplicar} disabled={ocupado}>Aplicar</button><button type="button" onClick={descartar} disabled={ocupado}>Descartar</button></div>
  </div>}
  <p className="muted assistente-rodape">Assistente local: o texto não sai do servidor da COOPEMA. Ele pode errar; quem confere é você.</p>
 </section>;
}
