'use client';
import {FormEvent,useEffect,useRef,useState} from 'react';
import {api,Contexto,ErroAPI} from '../lib/contracts';
import {Registro,registro,lista,texto,Valor,Tabela,AcoesFiltro} from './recibos-comum';
import PedidosFormulario,{campos} from './pedidos-formulario';
const PREFIX='/app/fornecimentos/';
export default function Fornecimentos({contexto:ctx,expirou}:{contexto:Contexto;expirou:()=>void}){
 const [local,setLocal]=useState<{path:string;query:string}|null>(null),[dados,setDados]=useState<Registro|null>(null),[erro,setErro]=useState(''),[mensagem,setMensagem]=useState(''),[epoch,setEpoch]=useState(0);const alert=useRef<HTMLDivElement>(null);
 const equipe=ctx.permissoes.includes('fornecimentos.ver');
 useEffect(()=>{const ler=()=>setLocal({path:location.pathname.replace(PREFIX,'').replace(/^\/+|\/+$/g,''),query:location.search});ler();addEventListener('popstate',ler);return()=>removeEventListener('popstate',ler);},[]);
 const path=local?.path||(equipe?'distribuir':'portal'),query=local?.query||'',url='/api/v1/fornecimentos/'+path+'/'+query;
 useEffect(()=>{if(!local)return;const abort=new AbortController();setDados(null);setErro('');api<Registro>(url,{signal:abort.signal}).then(setDados).catch(e=>{if(abort.signal.aborted)return;if(e instanceof ErroAPI&&e.status===401)expirou();else setErro((e instanceof Error?e.message:'Não foi possível abrir.')+(e instanceof ErroAPI?' '+Object.values(e.campos).flat().join(' '):''));});return()=>abort.abort();
 // Session changes unmount this content. Every server action rechecks authorization.
 // eslint-disable-next-line react-hooks/exhaustive-deps
 },[url,epoch,local]);
 useEffect(()=>{if(erro)alert.current?.focus();},[erro]);
 const href=(p:string,q=query)=>PREFIX+p+q;
 function filtrar(e:FormEvent<HTMLFormElement>){e.preventDefault();const q=new URLSearchParams();for(const [k,v] of new FormData(e.currentTarget))if(v)q.append(k,String(v));const s=q.size?'?'+q:'';history.pushState(null,'',location.pathname+s);setLocal({...local!,query:s});setMensagem('');}
 function abrirObjeto(titulo:string,r:Registro){
  const id=String(r.id),current=path.split('/');
  if(titulo==='Fornecimentos sem nota')return <a href={href('detalhe/'+id+'/')}>Abrir fornecimento</a>;
  if(titulo.includes('Nota')||titulo.includes('nota'))return <a href={href('notas/'+id+'/')}>Abrir nota</a>;
  if(titulo==='Cadastros')return <a href={href('cadastros/'+current[1]+'/'+id+'/')}>Abrir cadastro</a>;
  if(titulo==='Empenhos')return <a href={href('cadastros/empenhos/'+id+'/')}>Cronograma e documento</a>;
  if(titulo==='Cooperados')return <><a href={href('extrato/'+id+'/')}>Extrato</a>{ctx.permissoes.includes('cooperados.ver')&&<a href={href('compromissos/'+id+'/')}>Compromissos</a>}</>;
  if(titulo.includes('Fornecimento')||titulo.includes('fornecimento')||titulo.includes('resposta')||titulo==='Próximas entregas'||titulo==='Ajustes em análise')return <a href={href('detalhe/'+id+'/')}>Abrir fornecimento</a>;
  return null;
 }
 const contextoNav=new URLSearchParams();for(const k of ['entrega','programa','inicio','fim','ano']){const v=new URLSearchParams(query).get(k);if(v)contextoNav.set(k,v);}const queryNav=contextoNav.size?'?'+contextoNav:'';
 const nav: [string,string][]=[];
 if(equipe)nav.push(['Demanda e distribuição','distribuir/'],['Respostas e entregas','lista/'],['Notas do produtor','notas/'],['Cooperados e extratos','cooperados/'],['Compradores','cadastros/compradores/'],['Cotas','cotas/']);
 if(ctx.usuario.cooperado)nav.push(['Meu início','portal/'],['Meus fornecimentos','meus/'],['Minhas notas','minhas-notas/'],['Meu extrato','meu-extrato/']);
 if(ctx.permissoes.includes('fornecimentos.editar'))nav.push(['Empenhos','cadastros/empenhos/']);
 if(ctx.permissoes.includes('configuracao'))nav.push(['Tabelas de preços','cadastros/tabelas/'],['Grupos','cadastros/grupos/'],['Programas','cadastros/programas/'],['Limites','cadastros/limites/']);
 return <section className="fornecimentos-mata">

 <div className="page-heading"><div><span className="eyebrow">Fornecimentos · {equipe?'Equipe':'Meu trabalho'}</span><h1>{String(dados?.titulo||'Fornecimentos')}</h1><p className="lead">Demanda, resposta do produtor e documentos com origem e responsável.</p></div>{(path.startsWith('detalhe/')||path.startsWith('notas/'))&&<a className="button" href={href(path.startsWith('notas/')?(equipe?'notas/':'minhas-notas/'):(equipe?'lista/':'meus/'))}>Voltar ao resultado</a>}</div>
 <nav className="task-nav" aria-label="Tarefas de Fornecimentos">{nav.map(([n,p])=><a href={href(p,queryNav)} key={p} aria-current={path+'/'===p?'page':undefined}>{n}</a>)}</nav>
 {erro&&<div className="alert erro" ref={alert} role="alert" tabIndex={-1}>{erro}<button onClick={()=>setEpoch(v=>v+1)}>Tentar novamente</button></div>}
 {mensagem&&<div className="alert success" role="status">{mensagem}</div>}
 {!dados&&!erro&&<p className="card" role="status">Consultando dados e permissões…</p>}
 {dados&&<>
 {!!dados.explicacao&&<p className="card">{String(dados.explicacao)}</p>}
 {Array.isArray(dados.avisos)&&dados.avisos.length>0?<section className="alert warning" role="status"><Valor value={dados.avisos}/></section>:null}
 {Array.isArray(dados.filtros)&&dados.filtros.length>0&&<form className="card pedidos-filtros" onSubmit={filtrar} key={query}>
 {campos(dados.filtros).map(f=><label key={f.nome}>{f.label}{f.tipo==='select'?<select aria-label={f.label} name={f.nome} defaultValue={f.multiplo?(Array.isArray(f.valor)?f.valor:[]):String(f.valor||'')} multiple={f.multiplo} required={f.obrigatorio} onChange={e=>{const form=e.currentTarget.form;if(f.nome==='situacao'){const m=form?.elements.namedItem('estados') as HTMLSelectElement|null;if(m)for(const o of m.options)o.selected=false;}else if(f.nome==='estados'){const single=form?.elements.namedItem('situacao') as HTMLSelectElement|null;if(single)single.value='';}}}>{!f.multiplo&&<option value="">{f.nome==='situacao'?'Selecionar uma situação':'Todas / escolha…'}</option>}{(f.opcoes||[]).filter(o=>o.id!=='').map(o=><option key={String(o.id)} value={String(o.id)}>{texto(o.rotulo)}</option>)}</select>:<input aria-label={f.label} type={f.tipo==='date'?'date':f.tipo==='checkbox'?'checkbox':'text'} name={f.nome} defaultValue={f.tipo==='checkbox'?'1':String(f.valor||'')} defaultChecked={f.tipo==='checkbox'?Boolean(f.valor):undefined} required={f.obrigatorio}/>}</label>)}<AcoesFiltro limpar={href(path+'/','')}/></form>}
 {lista(dados.blocos).map((b,k)=><section className="card task-section" key={k}><h2>{texto(b.titulo)}</h2><Valor value={b.dados}/></section>)}
 {lista(dados.tabelas).map((t,k)=><Tabela key={k} nome={String(t.titulo)} rows={lista(t.linhas)} colunas={Array.isArray(t.colunas)?t.colunas.map(String):undefined} acoes={r=>abrirObjeto(String(t.titulo),r)}/>)}
 {lista(dados.arquivos).length>0&&<section className="card"><h2>Documentos autorizados</h2><div className="actions">{lista(dados.arquivos).map((f,k)=><a key={k} href={String(f.url)} target="_blank" rel="noopener">{String(f.titulo)}</a>)}</div></section>}
 {lista(dados.acoes).map((a,k)=><details className="task-operation" key={String(a.titulo)+'-'+epoch}><summary>{String(a.titulo)}</summary><PedidosFormulario titulo={String(a.titulo)} url={a.url?String(a.url):url} acao={String(a.acao)} campos={campos(a.campos)} ctx={ctx} confirmacao={String(a.confirmacao)} expirou={expirou} botao={a.acao==='aplicar'?'Aplicar rateio':a.acao==='enviar'?'Enviar nota':a.acao==='confirmar'?'Confirmar':'Registrar ação'} concluiu={r=>{if(r.objeto&&path.startsWith('cadastros/'))location.assign(href('cadastros/'+path.split('/')[1]+'/'+registro(r.objeto).id+'/',''));else if(r.nota)location.assign(href('notas/'+registro(r.nota).id+'/',''));else{setMensagem(String(r.mensagem||'Ação registrada.'));setEpoch(v=>v+1);}}}/></details>)}
 {!!dados.paginacao&&<nav className="pagination" aria-label="Páginas do servidor"><span>Página {String(registro(dados.paginacao).pagina)} de {String(registro(dados.paginacao).paginas)}</span>{[-1,1].map(delta=><button key={delta} disabled={delta===-1?Number(registro(dados.paginacao).pagina)<=1:Number(registro(dados.paginacao).pagina)>=Number(registro(dados.paginacao).paginas)} onClick={()=>{const q=new URLSearchParams(query);q.set('pagina',String(Number(registro(dados.paginacao).pagina)+delta));history.pushState(null,'',location.pathname+'?'+q);setLocal({...local!,query:'?'+q});}}>{delta===-1?'Anterior':'Próxima'}</button>)}</nav>}
 {lista(dados.continuidade).length>0&&<section className="card"><h2>Próximas tarefas</h2><p>Continue na tarefa autorizada, mantendo a origem dos registros e as permissões.</p><div className="actions">{lista(dados.continuidade).map((r,k)=><a key={k} href={String(r.url)}>{String(r.titulo)}</a>)}</div></section>}
 </>}
 </section>;
}
