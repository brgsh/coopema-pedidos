'use client';
import { FormEvent, useCallback, useEffect, useRef, useState } from 'react';
import { api, Contexto, ErroAPI } from '../lib/contracts';
import Recibos from './recibos';
import Pedidos from './pedidos';
import Fornecimentos from './fornecimentos';
import Dominios from './dominios';
import Gestao from './gestao';
import {prepararOffline,ativarFila} from '../lib/offline';
import TarefasRecibos from './recibos-tarefas';
import {NavegacaoRecibos} from './recibos-comum';

function limparContextoOffline() {
  // Never assign or remove a pending queue; only forget the tab's decryption context.
  sessionStorage.removeItem('coopema-contexto-v2');
  const owner = document.cookie.split('; ').find(c=>c.startsWith('coopema_offline_owner='))?.split('=')[1] || '';
  localStorage.setItem('coopema-owner-atual-v2', owner);
}

export default function Workspace({ recibos = false, login = false, senha = false, tarefa = false, pedidos = false, fornecimentos = false, dominio }: {recibos?: boolean; login?: boolean; senha?: boolean; tarefa?: boolean; pedidos?: boolean; fornecimentos?: boolean; dominio?: 'fiscal'|'financeiro'|'cooperados'|'assembleias'|'atendimento'|'caderno'|'trator'|'gestao'|'auditoria'|'administracao'}) {
  const [ctx, setCtx] = useState<Contexto|null>(null);
  const [esperando, setEsperando] = useState(true);
  const [anonimo, setAnonimo] = useState(false);
  const [erro, setErro] = useState('');
  const [campos, setCampos] = useState<Record<string, string[]>>({});
  const [menu, setMenu] = useState(false);
  const [ocupado, setOcupado] = useState(false);
  const [csrf, setCsrf] = useState('');
  const mensagem = useRef<HTMLDivElement>(null);
  const carregar = useCallback(async () => {
    try {
      await prepararOffline();
      const c = await api<Contexto>('/api/v1/contexto/');
      await ativarFila(c.csrf);
      setCtx(c); setCsrf(c.csrf); setAnonimo(false);
      if (c.trocar_senha && !senha) location.replace('/app/senha/');
      else if (login) location.replace('/app/');
    } catch (e) {
      setCtx(null);
      if (e instanceof ErroAPI && e.status === 401) {
        setAnonimo(true);
        // The response sets the CSRF cookie for the login form.
        setCsrf(document.cookie.split('; ').find(c => c.startsWith('csrftoken='))?.slice(10) || '');
        limparContextoOffline();
      } else setErro(e instanceof Error ? e.message : 'Não foi possível abrir o sistema.');
    } finally { setEsperando(false); }
  }, [login, senha]);
  useEffect(() => {
    carregar();
    const sincronizar = () => { setCtx(null); setEsperando(true); carregar(); };
    const storage = (e: StorageEvent) => { if (e.key === 'coopema-conta-interface' || e.key === 'coopema-owner-atual-v2') {limparContextoOffline(); sincronizar();} };
    window.addEventListener('storage', storage);
    window.addEventListener('pageshow', sincronizar);
    // Background tabs are blanked. On return, session/permissions must be fetched again.
    const visibilidade = () => { if (document.hidden) setCtx(null); else sincronizar(); };
    document.addEventListener('visibilitychange', visibilidade);
    return () => { window.removeEventListener('storage', storage); window.removeEventListener('pageshow', sincronizar); document.removeEventListener('visibilitychange', visibilidade); };
  }, [carregar]);
  useEffect(() => { if (erro) mensagem.current?.focus(); }, [erro]);
  function anunciarTroca() {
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
  if (esperando) return <main className="login"><p role="status">Abrindo seu espaço de trabalho…</p></main>;
  if (anonimo || (senha && ctx)) return <main className="login">
    <a className="brand" href="/app/">COOPEMA<span>Cooperativa dos Pequenos Produtores de Morungava</span></a>
    <section className="card"><span className="eyebrow">Seu trabalho, em um só lugar</span><h1>{senha ? 'Minha senha' : 'Bem-vindo à COOPEMA'}</h1>
      <p>{senha ? 'Informe sua senha atual e escolha a nova senha.' : 'Entre com o mesmo usuário e senha do sistema.'}</p>{aviso}
      <form onSubmit={autenticar}>
        {(senha ? [['old_password','Senha atual','current-password'],['new_password1','Nova senha','new-password'],['new_password2','Repita a nova senha','new-password']] : [['username','Usuário','username'],['password','Senha','current-password']]).map(([name,label,complete]) => <label key={name}>{label}<input name={name} type={name==='username'?'text':'password'} autoComplete={complete} required maxLength={name==='username'?150:256} /></label>)}
        <button className="primary" disabled={ocupado || !csrf}>{ocupado?'Aguarde…':senha?'Salvar senha':'Entrar'}</button>
      </form>{senha && <a href="/app/">Voltar</a>}
    </section><p className="ambiente">Ambiente de validação · dados fictícios</p>
  </main>;
  if (!ctx) return <main className="login">{aviso || <p role="status">Verificando sua sessão…</p>}</main>;
  return <div className="workspace">
    <a href="#conteudo" className="skip">Pular para o conteúdo</a>
    <aside className={'sidebar '+(menu?'aberto':'')}>
      <a className="brand" href="/app/">COOPEMA<span>O pequeno produtor unido é mais forte.</span></a>
      <nav id="navegacao" aria-label="Tarefas da cooperativa">{ctx.menu.map(g => <section key={g.titulo}><h2>{g.titulo}</h2>{g.itens.map(i => <a key={i.href} href={i.href} aria-current={(recibos||tarefa)&&i.href==='/app/recibos/'?'page':undefined}>{i.titulo}{i.interface==='atual' && <span className="sr-only"> — interface atual</span>}</a>)}</section>)}</nav>
      <a href="/app/senha/">Minha senha</a>
      <div className="sidebar-foot">Cultivando cooperação.<br/>Organizando o dia a dia.</div>
    </aside>
    <div className="content"><header className="topbar">
      <button className="menu-button" aria-expanded={menu} aria-controls="navegacao" onClick={()=>setMenu(!menu)}>{menu?'Fechar menu':'☰ Menu'}</button>
      <span className="env-dot">Validação · dados fictícios</span><div className="account"><strong>{ctx.usuario.nome}</strong><span>{ctx.usuario.perfil_nome}</span></div><button disabled={ocupado} onClick={sair}>Sair</button>
    </header><main id="conteudo" className="main" tabIndex={-1}>{aviso}
      {(recibos||tarefa)&&<NavegacaoRecibos contexto={ctx}/>}
      {dominio==='gestao'&&!location.pathname.includes('/fontes/')?<Gestao ctx={ctx} expirou={()=>{setCtx(null);setAnonimo(true);carregar();}}/>:dominio ? <Dominios modulo={dominio} contexto={ctx} expirou={()=>{setCtx(null);setAnonimo(true);carregar();}}/> : fornecimentos ? <Fornecimentos contexto={ctx} expirou={()=>{setCtx(null);setAnonimo(true);carregar();}}/> : pedidos ? <Pedidos contexto={ctx} expirou={()=>{setCtx(null);setAnonimo(true);carregar();}}/> : tarefa ? <TarefasRecibos contexto={ctx} expirou={()=>{setCtx(null);setAnonimo(true);carregar();}}/> : recibos ? <Recibos contexto={ctx} sessaoExpirada={() => {setCtx(null); setAnonimo(true); carregar();}} /> : <>
        <span className="eyebrow">Meu trabalho</span><h1>Bom trabalho, {ctx.usuario.nome.split(' ')[0]}.</h1><p className="lead">Escolha uma tarefa para começar.</p>
        <div className="home-grid">{ctx.menu.flatMap(g => g.itens).map(i => <a className="card task" key={i.href} href={i.href}><span>{i.interface==='next'?'Consulta e conferência':'Acessar tarefa'}</span><h2>{i.titulo}</h2><span aria-hidden="true">↗</span></a>)}</div>
      </>}
    </main><footer>COOPEMA · Cooperativa dos Pequenos Produtores de Morungava</footer></div>
  </div>;
}
