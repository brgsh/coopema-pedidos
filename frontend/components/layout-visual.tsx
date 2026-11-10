'use client';
import type{CSSProperties,ReactNode}from'react';
import{useEffect,useState}from'react';
import Icone from'./icone';
import type{LayoutVisual,ElementoVisual,ModoTela}from'../lib/editor-visual';
export function estiloElemento(n:ElementoVisual,mode:ModoTela):CSSProperties{const p=n[mode];return {gridColumn:`${p.x+1} / span ${p.w}`,gridRow:`${p.y+1} / span ${p.h}`,zIndex:n.tipo==='forma'?0:1};}
export function ConteudoVisual({node,render}:{node:ElementoVisual;render:(n:ElementoVisual)=>ReactNode}){
 const p=node.props,color=({texto:'var(--ink)',floresta:'var(--forest)',suave:'var(--dim)'}as Record<string,string>)[String(p.cor)]||'var(--ink)';
 if(node.tipo==='texto')return <p className="ev-texto" style={{fontSize:Number(p.tamanho),color,textAlign:p.alinhamento as CSSProperties['textAlign']}}>{String(p.texto)}</p>;
 if(node.tipo==='forma')return <div aria-hidden="true" className={'ev-forma ev-forma-'+p.forma} style={{backgroundColor:String(p.cor)}}/>;
 if(node.tipo==='icone')return <div className="ev-icone" aria-hidden="true" style={{color}}><Icone nome={String(p.icone)}/></div>;
 return render(node);
}
export default function LayoutPublicado({layout,versao,render}:{layout:LayoutVisual;versao:number;render:(n:ElementoVisual)=>ReactNode}){
 const[mode,setMode]=useState<ModoTela>('desktop');useEffect(()=>{const mq=matchMedia('(max-width:740px)'),update=()=>setMode(mq.matches?'mobile':'desktop');update();mq.addEventListener('change',update);return()=>mq.removeEventListener('change',update);},[]);
 const rows=Math.max(...layout.elementos.map(n=>n[mode].y+n[mode].h),1);
 return <div className="ev-publicado ev-grade" data-layout-publicado={versao} data-perfil-layout="sessao-atual" style={{'--ev-colunas':mode==='desktop'?12:4,'--ev-linhas':rows}as CSSProperties}>{layout.elementos.map(n=><div key={n.id} className={'ev-elemento ev-'+n.tipo} data-bloco={n.tipo} style={estiloElemento(n,mode)}><ConteudoVisual node={n} render={render}/></div>)}</div>;
}
