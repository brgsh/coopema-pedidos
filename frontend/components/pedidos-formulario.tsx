'use client';
import {FormEvent,useEffect,useRef,useState} from 'react';
import type {ReactNode} from 'react';
import {api,Contexto,ErroAPI} from '../lib/contracts';
import {Registro,registro,lista,texto} from './recibos-comum';
export type CampoPedido={nome:string;label:string;tipo?:string;valor?:string|boolean|string[];obrigatorio?:boolean;desabilitado?:boolean;ajuda?:string;opcoes?:Registro[];multiplo?:boolean;aceita?:string;tem_atual?:boolean};
export function campos(v:unknown):CampoPedido[]{return lista(v) as unknown as CampoPedido[];}

type GrupoCampos={key:string;titulo?:string;fields:CampoPedido[]};
function gruposCampos(fields:CampoPedido[]):GrupoCampos[]{
 const groups:GrupoCampos[]=[];
 for(const f of fields){
  const match=f.nome.match(/^(.+)-(\d+)-.+$/);
  // Only native formset labels contain this separator. Standalone fields retain their order.
  const group=match?match[1]+'-'+match[2]:undefined;
  const last=groups[groups.length-1];
  if(group&&last?.key===group){last.fields.push(f);if(!last.titulo&&f.label.includes(' · '))last.titulo=f.label.split(' · ')[0];}
  else groups.push({key:group||f.nome,titulo:group&&f.label.includes(' · ')?f.label.split(' · ')[0]:undefined,fields:[f]});
 }
 return groups;
}
export default function PedidosFormulario({titulo,url,acao,campos:fields,ctx,confirmacao,conferencia,concluiu,expirou,botao='Salvar'}:{titulo:string;url:string;acao:string;campos:CampoPedido[];ctx:Contexto;confirmacao?:string;conferencia?:(dados:FormData)=>ReactNode;concluiu:(r:Registro)=>void;expirou:()=>void;botao?:string}){
 const [ocupado,setOcupado]=useState(false),[erro,setErro]=useState(''),[pendente,setPendente]=useState<FormData|null>(null);
 const alert=useRef<HTMLDivElement>(null),dialog=useRef<HTMLDialogElement>(null);const id=titulo.replace(/[^a-zA-Z0-9]/g,'-');
 useEffect(()=>{if(erro)alert.current?.focus();},[erro]);
 async function enviar(fd:FormData){
  setOcupado(true);setErro('');dialog.current?.close();fd.set('acao',acao);
  try{const r=await api<Registro>(url,{method:'POST',headers:{'X-CSRFToken':ctx.csrf},body:fd});concluiu(r);}
  catch(e){if(e instanceof ErroAPI&&e.status===401)expirou();else setErro((e instanceof Error?e.message:'Não foi possível concluir.')+(e instanceof ErroAPI?' '+Object.values(e.campos).flat().join(' '):''));}
  finally{setOcupado(false);setPendente(null);}
 }
 function submeter(e:FormEvent<HTMLFormElement>){e.preventDefault();if(ocupado)return;const fd=new FormData(e.currentTarget);if(confirmacao){setPendente(fd);dialog.current?.showModal();}else enviar(fd);}
 const renderCampo=(f:CampoPedido)=>f.tipo==='hidden'?<input key={f.nome} type="hidden" name={f.nome} value={String(f.valor||'')}/>:<label className={f.tipo==='checkbox'?'pedido-check':undefined} key={f.nome}>{f.label}
 {f.tipo==='select'?<select aria-label={f.label} name={f.nome} defaultValue={f.multiplo?(Array.isArray(f.valor)?f.valor:[]):String(f.valor??'')} multiple={f.multiplo} required={f.obrigatorio} disabled={f.desabilitado}><option value="">Escolha…</option>{(f.opcoes||[]).map(o=><option key={String(o.id)} value={String(o.id)}>{texto(o.rotulo||o.nome)}</option>)}</select>:
 f.tipo==='checkbox'?<input aria-label={f.label} type="checkbox" name={f.nome} defaultChecked={Boolean(f.valor)} disabled={f.desabilitado}/>:
 f.tipo==='textarea'?<textarea aria-label={f.label} name={f.nome} defaultValue={String(f.valor||'')} required={f.obrigatorio} disabled={f.desabilitado} rows={3}/>:
 f.tipo==='file'?<input aria-label={f.label} type="file" name={f.nome} accept={f.aceita} required={f.obrigatorio&&!f.tem_atual} disabled={f.desabilitado}/>:
 <input aria-label={f.label} type={f.tipo==='password'?'password':f.tipo==='date'?'date':f.tipo==='email'?'email':f.tipo==='time'?'time':f.tipo==='datetime-local'?'datetime-local':'text'} autoComplete={f.tipo==='password'?'new-password':undefined} name={f.nome} defaultValue={String(f.valor??'')} required={f.obrigatorio} disabled={f.desabilitado} maxLength={1000} inputMode={f.nome.startsWith('quantidade_')||f.nome.startsWith('preco_')?'decimal':undefined}/>}
 {f.ajuda&&<small>{f.ajuda}</small>}{f.tem_atual&&<small>Há arquivo salvo. Escolher outro substitui o anexo.</small>}
 </label>;
 return <section className="card pedidos-form"><h2>{titulo}</h2>{erro&&<div ref={alert} tabIndex={-1} className="alert erro" role="alert">{erro}</div>}
 <form onSubmit={submeter} encType="multipart/form-data" className="task-form">
 {gruposCampos(fields).map(g=>g.titulo?<fieldset className="form-related-group" key={g.key}><legend>{g.titulo}</legend><div className="related-fields">{g.fields.map(renderCampo)}</div></fieldset>:g.fields.map(renderCampo))}<div className="form-submit"><button className="primary" disabled={ocupado}>{ocupado?'Processando…':botao}</button></div>
 </form><dialog ref={dialog} aria-labelledby={'confirmar-'+id}><h2 id={'confirmar-'+id}>Confirmar: {titulo}</h2><p>{confirmacao}</p>{pendente&&conferencia?.(pendente)}<div className="actions"><button onClick={()=>{dialog.current?.close();setPendente(null);}}>Voltar</button><button className="primary" disabled={ocupado||!pendente} onClick={()=>pendente&&enviar(pendente)}>Confirmar ação</button></div></dialog></section>;
}
