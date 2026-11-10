'use client';
import{useCallback,useEffect,useRef,useState}from'react';
import{Contexto}from'../lib/contracts';
export type ItemFila={chave:string;rotulo?:string;url?:string;erro?:string};
type Fila={itens:()=>Promise<ItemFila[]>;enviarTudo:()=>Promise<unknown>;aoMudar:(fn:()=>void)=>(()=>void)};
export function useFila(ctx:Contexto){
 const[itens,setItens]=useState<ItemFila[]>([]),[erro,setErro]=useState(''),[legado,setLegado]=useState(false),[online,setOnline]=useState(true),[carregando,setCarregando]=useState(true);
 const epoca=useRef(0);
 const ler=useCallback(async()=>{const atual=epoca.current;try{const fila=window.CoopemaFila as Fila|undefined;if(!fila)throw new Error('Reconecte e entre novamente na conta original para abrir a fila.');const rows=await fila.itens();const nucleo=window.CoopemaNucleo as unknown as {legadoPendente:()=>Promise<boolean>};const pendente=await nucleo.legadoPendente();if(epoca.current===atual){setItens(rows);setLegado(pendente);setErro('');}}catch(e){if(epoca.current===atual){setItens([]);setErro(e instanceof Error?e.message:'Não foi possível ler a fila desta conta.');}}finally{if(epoca.current===atual)setCarregando(false);}},[]);
 useEffect(()=>{epoca.current++;ler();const rede=()=>setOnline(navigator.onLine);rede();addEventListener('online',rede);addEventListener('offline',rede);const fila=window.CoopemaFila as Fila|undefined;const remover=fila?.aoMudar(()=>{ler();});return()=>{epoca.current++;remover?.();removeEventListener('online',rede);removeEventListener('offline',rede);}},[ctx,ler]);
 return{itens,erro,legado,online,carregando,ler};
}
export default function FilaAparelho({ctx}:{ctx:Contexto}){
 const f=useFila(ctx),[enviando,setEnviando]=useState(false),[mensagem,setMensagem]=useState('');const aviso=useRef<HTMLDivElement>(null);
 useEffect(()=>{if(f.erro)aviso.current?.focus()},[f.erro]);
 async function enviar(){setEnviando(true);setMensagem('');try{await(window.CoopemaFila as Fila).enviarTudo();await f.ler();setMensagem('Tentativa concluída. Confira abaixo os itens que ainda aguardam confirmação do servidor.');}catch{setMensagem('O envio não foi confirmado. Os itens continuam guardados para a conta original.');}finally{setEnviando(false)}}
 return <><div className="page-heading"><div><span className="eyebrow">Campo e máquinas</span><h1>Fila deste aparelho</h1><p className="lead">Registros da sua conta, guardados até a confirmação do servidor.</p></div></div>
 <p className="connection-state" role="status">{f.online?'Conexão disponível no aparelho':'Offline'} · {f.carregando?'Consultando fila…':`${f.itens.length} aguardando envio ou confirmação`}</p>
 {f.erro&&<div className="alert erro" tabIndex={-1} ref={aviso} role="alert">{f.erro}<p>Reconecte e entre na conta original. A fila e os rascunhos permanecem cifrados neste aparelho.</p><a href="/app/conta/">Reconectar a conta</a></div>}
 {f.legado&&<div className="alert warning">Há registros antigos sem autoria em conciliação. A equipe precisa identificá-los; eles não serão enviados automaticamente nem atribuídos a outra conta.</div>}
 {mensagem&&<p className="alert" role="status">{mensagem}</p>}
 {!f.carregando&&!f.erro&&<><section className="card"><h2>{f.itens.length?'Aguardando envio':'Sem itens nesta fila'}</h2><p>{f.itens.length?'Salvo neste aparelho. O item continua aqui até que o servidor confirme o recebimento.':'Esta conta não tem itens aguardando envio. Os registros já confirmados podem ser consultados nas tarefas de origem.'}</p>{f.itens.length>0&&<button className="primary" disabled={enviando||!f.online} onClick={enviar}>{enviando?'Tentando enviar…':'Tentar enviar agora'}</button>}</section>
 <div className="routine-list">{f.itens.map(i=><article className="card" key={i.chave}><span className={'badge '+(i.erro?'pendente':'pronto')}>{i.erro?'Erro de envio':'Aguardando envio'}</span><h2>{i.rotulo||'Registro de campo'}</h2><p>Salvo neste aparelho para a conta atual.</p>{i.erro&&<p role="status">{i.erro}</p>}<a href={i.url?.includes('vistoria')?'/app/trator/trator/vistoria/':i.url?.includes('/trator/')?'/app/trator/trator/':'/app/caderno/portal/caderno/campo/'}>Abrir tarefa de origem</a></article>)}</div></>}
 <section className="card status-guide"><h2>Como acompanhar</h2><dl><dt>Offline</dt><dd>O aparelho está sem conexão detectada.</dd><dt>Salvo neste aparelho</dt><dd>O registro e as fotos estão guardados para a conta original.</dd><dt>Aguardando envio</dt><dd>O recebimento ainda não foi confirmado pelo servidor.</dd><dt>Sincronizado</dt><dd>O servidor confirmou o registro; consulte a tarefa de origem.</dd><dt>Erro de envio</dt><dd>O servidor recusou o item. Confira a mensagem e peça orientação à equipe.</dd></dl></section></>;
}

export function EstadoFila({ctx}:{ctx:Contexto}){
 const f=useFila(ctx),permitido=ctx.usuario.cooperado||ctx.permissoes.includes('trator.operar');
 if(!permitido||f.carregando||(!f.itens.length&&!f.legado&&!f.erro&&f.online))return null;
 return <div className="queue-banner" role="status">{!f.online&&<strong>Offline · </strong>}{f.erro?<span>Reconecte e entre na conta original para recuperar a fila e os rascunhos.</span>:f.itens.length>0?<span>{f.itens.length} registro(s) salvo(s) neste aparelho · {f.itens.some(i=>i.erro)?'há erro de envio a conferir':'aguardando confirmação do servidor'}.</span>:<span>Sem itens aguardando envio nesta conta.</span>}{f.legado&&<span> Há registros antigos sem autoria em conciliação.</span>} <a href="/app/fila/">Conferir minha fila</a></div>;
}
