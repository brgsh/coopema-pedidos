'use client';
import { FormEvent, useCallback, useEffect, useRef, useState } from 'react';
import { api, Contexto, ErroAPI } from '../lib/contracts';
import Recibos from './recibos';
import {atalhosEstiloB, menuEstiloB} from '../lib/navegacao-estilo-b';
import Pedidos from './pedidos';
import Fornecimentos from './fornecimentos';
import Dominios from './dominios';
import Gestao from './gestao';
import Rotina from './rotina';
import {donoEditor,type MemoriaEditor} from '../lib/editor-visual';
import FilaAparelho,{EstadoFila} from './fila-aparelho';
import CadastrosGerais from './cadastros-gerais';
import Icone from './icone';
import {EstadoPublico} from './modelo-publico';
import {prepararOffline,ativarFila} from '../lib/offline';
import TarefasRecibos from './recibos-tarefas';
import {NavegacaoRecibos} from './recibos-comum';

function limparContextoOffline() {
  // Never assign or remove a pending queue; only forget the tab's decryption context.
  sessionStorage.removeItem('coopema-contexto-v2');
  const owner = document.cookie.split('; ').find(c=>c.startsWith('coopema_offline_owner='))?.split('=')[1] || '';
  localStorage.setItem('coopema-owner-atual-v2', owner);
}

export default function Workspace({ recibos = false, login = false, senha = false, conta = false, fila = false, cadastros = false, tarefa = false, pedidos = false, fornecimentos = false, dominio }: {recibos?: boolean; login?: boolean; senha?: boolean; conta?:boolean; fila?:boolean; cadastros?:boolean; tarefa?: boolean; pedidos?: boolean; fornecimentos?: boolean; dominio?: 'fiscal'|'financeiro'|'cooperados'|'assembleias'|'atendimento'|'caderno'|'trator'|'gestao'|'auditoria'|'administracao'}) {
  const memoriaEditor=useRef<MemoriaEditor|null>(null);
  const [ctx, setCtx] = useState<Contexto|null>(null);
  useEffect(()=>{const preservar=(e:BeforeUnloadEvent)=>{const m=memoriaEditor.current;if(m?.sujo&&m.owner===donoEditor()){e.preventDefault();e.returnValue='';}};addEventListener('beforeunload',preservar);return()=>removeEventListener('beforeunload',preservar);},[]);
  const [esperando, setEsperando] = useState(true);
  // Entregador (frete) usa só as telas de entregas: a página inicial leva direto para a rota dele.
  useEffect(()=>{if(ctx?.usuario.perfil==='entregador'&&(location.pathname==='/app/'||location.pathname==='/app'))location.replace('/entregas/');},[ctx]);
  const [anonimo, setAnonimo] = useState(false);
  const [erro, setErro] = useState('');
  const [campos, setCampos] = useState<Record<string, string[]>>({});
  const [menu, setMenu] = useState(false);
  const [ocupado, setOcupado] = useState(false);
  const [csrf, setCsrf] = useState('');
  const mensagem = useRef<HTMLDivElement>(null);
  const [path,setPath]=useState(''),[estreita,setEstreita]=useState(false),[etapaRecibos,setEtapaRecibos]=useState('conferir');
  const painel=useRef<HTMLElement>(null),abridor=useRef<HTMLButtonElement|null>(null);
  function fecharMenu(){setMenu(false);requestAnimationFrame(()=>abridor.current?.focus());}
  function abrirMenu(e:React.MouseEvent<HTMLButtonElement>){abridor.current=e.currentTarget;setMenu(v=>!v);}
  useEffect(()=>{const atualizar=()=>{setPath(location.pathname);setEtapaRecibos(new URLSearchParams(location.search).get('etapa')||'conferir');setEstreita(matchMedia('(max-width: 740px)').matches);};atualizar();addEventListener('popstate',atualizar);addEventListener('resize',atualizar);addEventListener('coopema-contexto-recibos',atualizar);return()=>{removeEventListener('popstate',atualizar);removeEventListener('resize',atualizar);removeEventListener('coopema-contexto-recibos',atualizar);};},[]);
  useEffect(()=>{if(!menu||!estreita)return;const foco=document.activeElement as HTMLElement,prev=document.body.style.overflow;document.body.style.overflow='hidden';painel.current?.querySelector<HTMLButtonElement>('button')?.focus();const tecla=(e:KeyboardEvent)=>{if(e.key==='Escape'){e.preventDefault();fecharMenu();}if(e.key==='Tab'){const all=Array.from(painel.current?.querySelectorAll<HTMLElement>('a[href],button:not([disabled])')||[]).filter(e=>e.getClientRects().length);const first=all[0],last=all[all.length-1];if(e.shiftKey&&document.activeElement===first){e.preventDefault();last?.focus();}else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first?.focus();}}};addEventListener('keydown',tecla);return()=>{document.body.style.overflow=prev;removeEventListener('keydown',tecla);if(foco?.isConnected)foco.focus();};},[menu,estreita]);
  const carregar = useCallback(async () => {
    try {
      if(!location.pathname.startsWith('/app')){
        try{const r=await fetch(location.href,{method:'HEAD',cache:'no-store'});const canonica=r.headers.get('X-Coopema-Canonical-Path');if(canonica?.startsWith('/app/')&&!canonica.startsWith('//')&&!/[\r\n]/.test(canonica)){location.replace(canonica+location.hash);return;}}catch{/* Existing encrypted native field pages retain their native route when offline. */}
      }
      await prepararOffline();
      const c = await api<Contexto>('/api/v1/contexto/');
      await ativarFila(c.csrf);
      if(memoriaEditor.current&&memoriaEditor.current.owner!==donoEditor())memoriaEditor.current=null;
      setCtx(c); setCsrf(c.csrf); setAnonimo(false);
      if (c.trocar_senha && !senha) location.replace('/app/senha/');
      else if (login) location.replace('/app/');
    } catch (e) {
      setCtx(null);
      if (e instanceof ErroAPI && e.status === 401) {
        memoriaEditor.current=null;setAnonimo(true);
        // The response sets the CSRF cookie for the login form.
        setCsrf(document.cookie.split('; ').find(c => c.startsWith('csrftoken='))?.slice(10) || '');
        limparContextoOffline();
      } else setErro(e instanceof Error ? e.message : 'Não foi possível abrir o sistema.');
    } finally { setEsperando(false); }
  }, [login, senha]);
  useEffect(() => {
    carregar();
    const sincronizar = () => { setCtx(null); setEsperando(true); carregar(); };
    const storage = (e: StorageEvent) => { if (e.key === 'coopema-conta-interface' || e.key === 'coopema-owner-atual-v2') {memoriaEditor.current=null;limparContextoOffline(); sincronizar();} };
    window.addEventListener('storage', storage);
    window.addEventListener('pageshow', sincronizar);
    // Background tabs are blanked. On return, session/permissions must be fetched again.
    const visibilidade = () => { if (document.hidden) setCtx(null); else sincronizar(); };
    document.addEventListener('visibilitychange', visibilidade);
    return () => { window.removeEventListener('storage', storage); window.removeEventListener('pageshow', sincronizar); document.removeEventListener('visibilitychange', visibilidade); };
  }, [carregar]);
  useEffect(() => { if (erro) mensagem.current?.focus(); }, [erro]);
  function anunciarTroca() {
    memoriaEditor.current=null;
    limparContextoOffline();
    localStorage.setItem('coopema-conta-interface', crypto.randomUUID());
  }
  async function autenticar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); setOcupado(true); setErro(''); setCampos({});
    const dados = Object.fromEntries(new FormData(e.currentTarget));
    try {
      await api('/api/v1/auth/' + (senha ? 'senha/' : 'login/'), {
        method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrf}, body: JSON.stringify(dados),
      });
      anunciarTroca(); location.replace('/app/');
    } catch (ex) {
      setErro(ex instanceof Error ? ex.message : 'Não foi possível continuar.');
      if (ex instanceof ErroAPI) setCampos(ex.campos);
    } finally { setOcupado(false); }
  }
  async function sair() {
    setOcupado(true);
    try { await api('/api/v1/auth/logout/', {method: 'POST', headers: {'X-CSRFToken': csrf}}); anunciarTroca(); setCtx(null); location.replace('/app/login/'); }
    catch (ex) { setErro(ex instanceof Error ? ex.message : 'Não foi possível sair.'); }
    finally { setOcupado(false); }
  }
  const aviso = erro && <div ref={mensagem} tabIndex={-1} role="alert" className="alert erro">{erro}{Object.entries(campos).map(([k,v]) => <p key={k}>{v.join(' ')}</p>)}<button onClick={() => {setEsperando(true); setErro(''); carregar();}}>Tentar novamente</button></div>;
  if (esperando) return <main className="login modelo-coopema estilo-b acesso-modelo"><a className="brand marca-publica" href="/app/"><img className="marca-acesso" src="/static/pedidos/marca-estilo-b.jpg" width="110" height="66" alt=""/>COOPEMA</a><p className="card" role="status">Abrindo seu espaço de trabalho…</p></main>;
  if (anonimo || (senha && ctx)) return <main className="login modelo-coopema estilo-b acesso-modelo">
    <a className="brand marca-publica" href="/app/"><img className="marca-acesso" src="/static/pedidos/marca-estilo-b.jpg" width="110" height="66" alt=""/><span className="marca-nome">COOPEMA<small>Cooperativa dos Pequenos Produtores de Morungava</small></span></a>
    <section className="card"><div className="auth-hero"><span className="eyebrow">Seu trabalho, em um só lugar</span><h1>{senha ? 'Minha senha' : 'Bem-vindo à COOPEMA'}</h1>
      <p>{senha ? 'Informe sua senha atual e escolha a nova senha.' : 'Entre com o mesmo usuário e senha do sistema.'}</p></div>{aviso}
      <form onSubmit={autenticar}>
        {(senha ? [['old_password','Senha atual','current-password'],['new_password1','Nova senha','new-password'],['new_password2','Repita a nova senha','new-password']] : [['username','Usuário','username'],['password','Senha','current-password']]).map(([name,label,complete]) => <label key={name}>{label}<input name={name} type={name==='username'?'text':'password'} autoComplete={complete} required maxLength={name==='username'?150:256} /></label>)}
        <button className="primary" disabled={ocupado || !csrf}>{ocupado?'Aguarde…':senha?'Salvar senha':'Entrar'}</button>
      </form>{senha && <a href="/app/">Voltar</a>}
    </section><p className="ambiente">Acesso seguro ao sistema COOPEMA</p>
  </main>;
  if (!ctx) return <EstadoPublico titulo="Não foi possível abrir sua sessão" descricao="Confira sua conexão e tente novamente.">{aviso || <p role="status">Verificando sua sessão…</p>}</EstadoPublico>;
  const todos=ctx.menu.flatMap(g=>g.itens),exato=todos.filter(i=>i.href!=='/app/'&&path.startsWith(i.href.split('?')[0])).sort((a,b)=>b.href.length-a.href.length)[0]?.href;
  const cadastroAberto=path.startsWith('/app/pedidos/cadastros/')&&!path.startsWith('/app/pedidos/cadastros/equipe/')||path.startsWith('/app/administracao/');
  const selecionado=exato||(cadastroAberto?todos.find(i=>i.href==='/app/cadastros/')?.href:todos.find(i=>i.href!=='/app/'&&i.href.split('/')[2]===path.split('/')[2])?.href);
  const mobileSelecionado=(atalhosEstiloB(ctx)||[]).filter(i=>i.href!=='#menu'&&(i.href==='/app/'?(path==='/app/'||path==='/app'):path.startsWith(i.href.split('?')[0]))&&(!i.href.includes('?')||location.search==='?'+i.href.split('?')[1])).sort((a,b)=>b.href.length-a.href.length)[0]?.href;
  const grupo=ctx.menu.find(g=>g.itens.some(i=>i.href===selecionado));
  const navegacao=atalhosEstiloB(ctx)||[{titulo:'Início',href:'/app/',icone:'inicio'},{titulo:'Menu',href:'#menu',icone:'menu'}];
  const expirar=()=>{setCtx(null);setAnonimo(true);carregar();};
  return <div className="workspace conferencia-exata modelo-coopema estilo-b" data-layout="conferencia-integral-v1" data-interface="layout-aprovado-v1">
    <a href="#conteudo" className="skip">Pular para o conteúdo</a>
    {menu&&estreita&&<button className="nav-backdrop" onClick={fecharMenu} aria-label="Fechar menu" tabIndex={-1}/>}
    <aside ref={painel} className={'sidebar '+(menu?'aberto':'')} id="menu-principal" role={menu&&estreita?'dialog':undefined} aria-modal={menu&&estreita?true:undefined} aria-label="Menu principal">
      <div className="nav-brand"><a className="brand" href="/app/"><img src="/static/pedidos/marca-estilo-b.jpg" alt="" width="58" height="35"/><span className="marca-textos"><strong>COOPEMA</strong><small>O pequeno produtor unido é mais forte.</small></span></a><button className="nav-close" onClick={fecharMenu}>Fechar menu <span aria-hidden="true">×</span></button></div>
      <nav id="navegacao" aria-label="Tarefas da cooperativa">{menuEstiloB(ctx.menu).map(g=><section key={g.titulo}><h2>{g.titulo}</h2>{g.itens.map(i=><a key={i.href} href={i.href} aria-current={(i.href.startsWith('/app/recibos/?')?path==='/app/recibos/'&&i.href.endsWith('='+etapaRecibos):i.href===(selecionado||(path==='/app/'||path==='/app'?'/app/':null)))?'page':undefined}><span>{i.titulo}</span>{i.interface==='atual'&&<span className="sr-only"> — interface anterior</span>}</a>)}</section>)}</nav>
      <div className="sidebar-foot"><a href="/app/conta/"><Icone nome="conta"/>Minha conta</a><p>Cultivando cooperação.<br/>Organizando o dia a dia.</p></div>
    </aside>
    <div className="content" inert={menu&&estreita?true:undefined}><header className="topbar">
      <button className="menu-button" aria-expanded={menu} aria-controls="menu-principal" onClick={abrirMenu}><Icone nome="menu"/>Menu</button>
      <a className="top-brand brand" href="/app/"><img src="/static/pedidos/marca-estilo-b.jpg" alt="" width="46" height="28"/>COOPEMA</a><span className="env-dot">Sistema COOPEMA</span>
      <details className="usuario-menu" onKeyDown={e=>{if(e.key==='Escape'){e.currentTarget.open=false;e.currentTarget.querySelector('summary')?.focus();}}}>
        <summary><span className="conferencia-avatar" aria-hidden="true">{ctx.usuario.nome.slice(0,1).toLocaleUpperCase('pt-BR')}</span><span className="account"><strong>{ctx.usuario.nome}</strong><span>{ctx.usuario.perfil==='cliente'?'Escola':ctx.usuario.perfil_nome}</span></span></summary>
        <nav aria-label="Opções da conta"><a href="/app/conta/">Minha conta</a><a href="/app/senha/">Trocar minha senha</a><button className="signout" disabled={ocupado} onClick={sair}>Sair</button></nav>
      </details>
    </header><main id="conteudo" className="main" tabIndex={-1}>{aviso}<EstadoFila ctx={ctx}/>
      {!recibos&&path!=='/app/'&&path!=='/app'&&<nav className="breadcrumb" aria-label="Localização"><a href="/app/">Início</a><span aria-hidden="true">/</span><span>{conta?'Minha conta':fila?'Fila do aparelho':cadastros?'Cadastros gerais':grupo?.titulo||'Tarefas da cooperativa'}</span></nav>}
      {tarefa&&<NavegacaoRecibos contexto={ctx}/>}
      {conta?<><div className="page-heading"><div><span className="eyebrow">Sessão atual</span><h1>Minha conta</h1><p className="lead">Seus acessos são definidos pela cooperativa.</p></div></div><section className="card account-panel"><h2>{ctx.usuario.nome}</h2><p>{ctx.usuario.perfil==='cliente'?'Escola':ctx.usuario.perfil_nome}</p><div className="actions"><a className="button primary" href="/app/senha/">Minha senha</a><button onClick={sair} disabled={ocupado}>Trocar de conta</button></div><p>Ao trocar de conta, a fila e os rascunhos permanecem guardados para a conta original neste aparelho. Reconecte e entre na conta original para recuperá-los.</p></section></>:fila?<FilaAparelho ctx={ctx}/>:cadastros?<CadastrosGerais expirou={expirar}/>:dominio==='gestao'&&!location.pathname.includes('/fontes/')?<Gestao ctx={ctx} expirou={expirar}/>:dominio?<Dominios modulo={dominio} contexto={ctx} expirou={expirar}/>:fornecimentos?<Fornecimentos contexto={ctx} expirou={expirar}/>:pedidos?<Pedidos contexto={ctx} expirou={expirar}/>:tarefa?<TarefasRecibos contexto={ctx} expirou={expirar}/>:recibos?<Recibos contexto={ctx} sessaoExpirada={expirar}/>:<Rotina ctx={ctx} expirou={expirar} memoria={memoriaEditor}/>}
    </main><footer>COOPEMA · Cooperativa dos Pequenos Produtores de Morungava</footer></div>
    <nav className="mobile-nav" aria-label="Atalhos da rotina" inert={menu&&estreita?true:undefined}>{navegacao.slice(0,4).map(i=>i.href==='#menu'?<button key={i.href} onClick={abrirMenu} aria-expanded={menu} aria-controls="menu-principal"><Icone nome={i.icone}/><span>{i.titulo}</span></button>:<a key={i.href} href={i.href} aria-current={i.href===mobileSelecionado?'page':undefined}><Icone nome={i.icone}/><span>{i.titulo}</span></a>)}</nav>
  </div>;
}
