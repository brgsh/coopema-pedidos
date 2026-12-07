'use client';
import {FormEvent,useEffect,useRef,useState} from 'react';
import type {ReactNode} from 'react';
import {api,Contexto,ErroAPI} from '../lib/contracts';
import {Registro,registro,lista,texto,Valor,titulo,AcoesFiltro,Tabela} from './recibos-comum';
import {Financeiro,MenuFinanceiro,tituloFinanceiro} from './financeiro';
import CapturaCampo from './captura-campo';
import Assistente from './assistente';
import PedidosFormulario,{campos} from './pedidos-formulario';
const tarefas={gestao:[['Números e fontes','numeros/']],auditoria:[['Eventos e filtros','']],administracao:[['Cadastros e operações','']],caderno:[['Ciclos','caderno/'],['Novo compromisso','caderno/ciclos/novo/'],['Reuniões','caderno/reunioes/'],['Culturas','caderno/culturas/'],['Responsáveis','caderno/responsaveis/'],['Previsão','caderno/previsao/']],trator:[['Agenda','trator/'],['Serviços','trator/servicos/'],['Vistoria','trator/vistoria/'],['Equipamentos','trator/equipamentos/'],['Checklist','trator/checklist/'],['Preços e atendimento','trator/precos/']],cooperados:[['Cooperados','cooperados/'],['Unidades','unidades/'],['Setores','setores/'],['Admissões','admissoes/'],['Desligamentos','desligamentos/'],['Capital','capital/'],['Livro de Matrícula','capital/livro-de-matricula/'],['Importar','cooperados/importar/']],assembleias:[['Encontros','assembleias/'],['Novo encontro','assembleias/novo/'],['Livros','assembleias/livros/'],['Modelos','assembleias/modelos/'],['Dados da cooperativa','assembleias/cooperativa/']],atendimento:[['Fila da equipe','atendimento/'],['Abrir pela equipe','atendimento/nova/'],['Avisos da equipe','atendimento/avisos/'],['Minhas solicitações','minhas-solicitacoes/'],['Meus avisos','avisos/']],fiscal:[['Notas','notas/'],['Nova nota','notas/nova/?tipo=1'],['Nota do empenho','notas/empenho/'],['Destinatários','notas/destinatarios/'],['Produtos fiscais','notas/produtos/'],['Regras','notas/regras/'],['Programas','notas/programas/'],['Inutilização','notas/inutilizacoes/'],['Configuração','notas/configuracao/']],financeiro:[] as string[][]};
const rotulos:Record<string,string>={n_planejados:'Planejados',n_atrasados:'Atrasados',n_plantados:'Plantados',n_produtores:'Produtores',n_andamento:'Em andamento',n_novidade:'Com novidade',n_atrasadas:'Atrasadas',n_sem_responsavel:'Sem responsável',solicitados:'Pedidos para agendar',agendados:'Agendados e em andamento',a_conferir:'Executados para conferir',a_pagar:'A pagar',encontros:'Reuniões e assembleias',ciclos:'Ciclos de cultivo',solicitacoes:'Solicitações',c:'Associado selecionado',texto:'Texto registrado',aptos:'Associados aptos',integralizado_centavos:'Capital integralizado',a_integralizar_centavos:'Capital a integralizar',nota:'Documento selecionado',emitente_configurado:'Emitente e ambiente',pendencias:'Pendências para resolver',itens:'Itens e quantidades',itens_xml:'Itens do XML autorizado',impostos:'Apuração tributária',obs_icms:'Observações do ICMS',obs_demais:'Informações complementares',cartas:'Cartas de correção',referencias_produtor:'Documentos do produtor referenciados',pendente:'Nota em preparação',cooperativa:'Cadastro do emitente',certificado:'Certificado no servidor',r:'Resultado calculado',do_mes:'Resultado do mês',contas:'Contas e saldos',aberto:'A pagar e a receber',n_pendentes:'Linhas aguardando conciliação',para_resolver:'Pendências da origem fiscal',repasses:'Repasses ainda não trazidos',lancamentos:'Lançamentos do período',tabela:'Valores previstos por categoria e mês',analise:'Comparação com o realizado',a:'Indicadores do projeto',apuracao:'Apuração do exercício',detalhe_apurado:'Resultado registrado na apuração',reserva:'Fundo de Reserva',fates:'FATES',sem_conta:'Falta cadastrar conta ativa',historico_resumido:'Histórico',valor_centavos:'Valor',valor_total_centavos:'Valor total',valor_unitario_centavos:'Valor unitário',saldo_inicial_centavos:'Saldo inicial',situacao_financeira:'Situação do movimento'};
const contextoDaTela = new Set(['busca', 'situacao', 'situacoes', 'so_pendencias', 'hoje', 'consulta', 'filtros', 'tipos', 'categorias', 'status', 'tipo', 'ano', 'mes', 'cultura']);
const rotulo=(k:string)=>rotulos[k]||titulo(k.replace(/_centavos$/,''));
function resumoRegistro(r:Registro,i:number){
 if(r.quando){const acao=({'+':'Inclusão','~':'Alteração','-':'Exclusão'} as Record<string,string>)[String(r.acao)]||texto(r.acao);return `${texto(r.quando)} · ${acao} · ${texto(r.alvo||r.modelo||r.quem||r.autor||'Registro')}`;}
 return texto(r.rotulo||r.descricao||r.nome||r.motivo||r.instante||`Registro ${i+1}`);
}
const camposLista: Record<string, Record<string, string[]>> = {
 caderno: {
  ciclos: ['cooperado', 'cultura', 'plantio_previsto', 'status'],
  reunioes: ['data', 'local', 'status'],
  culturas: ['nome', 'unidade'],
  responsaveis: ['nome', 'registro', 'ativo'],
 },
 assembleias: {
  encontros: ['tipo', 'data', 'hora', 'status'],
  proximos: ['data', 'hora', 'local', 'status'],
  livros: ['tipo', 'abertura', 'encerramento'],
  modelos: ['tipo', 'nome'],
 },
 atendimento: {
  solicitacoes: ['cooperado', 'categoria', 'status', 'prazo'],
  avisos: ['tipo', 'evento_em', 'publicado_em', 'local'],
 },
 trator: {
  solicitados: ['cooperado', 'data_desejada', 'prioridade', 'status'],
  agendados: ['cooperado', 'data_agendada', 'operador', 'status'],
  a_conferir: ['cooperado', 'executado_em', 'status'],
  a_pagar: ['cooperado', 'executado_em', 'status'],
  servicos: ['cooperado', 'data_agendada', 'status'],
  equipamentos: ['tipo', 'identificacao', 'horimetro', 'ativo'],
 },
 fiscal: {
  participantes: ['documento', 'municipio', 'uf'],
  operacoes: ['tipo', 'natureza', 'cfop'],
  programas: ['nome', 'ativo'],
 },
 cooperados: {
  cooperados: ['matricula', 'cpf', 'telefone', 'situacao'],
  unidades: ['caf_numero', 'caf_validade', 'municipio', 'localidade'],
  setores: ['coordenador', 'descricao'],
 },
};
function LinhasDominio({itens, campos}: {itens: Registro[]; campos: string[]}) {
 return <div className="lista dominio-lista">{itens.map((item, i) => <article className="linha-lista" key={String(item.id ?? i)}>
  <div className="info">
   <h3 className="titulo">{texto(item.assunto || item.titulo || item.nome || item.rotulo || `Registro ${i + 1}`)}</h3>
   <dl className="lista-fatos">{campos.filter(k => item[k] !== null && item[k] !== undefined && item[k] !== '').map(k => <div key={k}><dt>{rotulo(k)}</dt><dd><Valor campo={k} value={item[k]}/></dd></div>)}</dl>
   {Array.isArray(item.pendencias_cadastrais) && item.pendencias_cadastrais.length > 0 && <ul className="dominio-pendencias">{item.pendencias_cadastrais.map((pendencia,i)=><li className="selo selo-atencao" key={i}>{texto(pendencia)}</li>)}</ul>}
  </div>
  {typeof item.url_tarefa === 'string' && <div className="botoes"><a className="button" href={item.url_tarefa}>Abrir registro</a></div>}
  <details className="dominio-registro"><summary>Todos os dados de {texto(item.rotulo || item.nome || `registro ${i + 1}`)}</summary><Conteudo v={item}/></details>
 </article>)}</div>;
}
function Conteudo({v,campo=''}:{v:unknown;campo?:string}){
 if(Array.isArray(v))return v.length?<div>{v.map((x,i)=><details className="nested-details" key={i}><summary>{resumoRegistro(registro(Array.isArray(x)?x[0]:x),i)}</summary><Conteudo v={x}/></details>)}</div>:<p className="muted">Sem registros neste contexto.</p>;
 const r=registro(v);if(Object.keys(r).length){const {url_tarefa,url_continuidade,...data}=r;return <>{typeof url_tarefa==='string'&&<p><a href={url_tarefa}>Abrir tarefa: {texto(r.rotulo)}</a></p>}{typeof url_continuidade==='string'&&<p><a href={url_continuidade}>Continuar na interface anterior</a></p>}<dl className="data-grid">{Object.entries(data).filter(([k])=>!k.endsWith('_id')&&k!=='grupo_parcelas'&&!(k+'_centavos' in data)).map(([k,x])=><div key={k} className={typeof x==='string'&&x.length>250?'data-wide':undefined}><dt>{k==='data'&&'data_pagamento' in data?'Competência':rotulo(k)}</dt><dd>{typeof x==='object'&&x!==null?<Conteudo v={x}/>:typeof x==='string'&&x.length>250?<div className="task-prose">{texto(x)}</div>:k.startsWith('url_')&&typeof x==='string'&&x.startsWith('/')&&!x.startsWith('//')?<a href={x}>{k==='url_detalhe'?'Abrir evento':k==='url_origem'?'Consultar origem':'Abrir referência'}</a>:<Valor campo={k} value={x}/>}</dd></div>)}</dl></>;}
 return <Valor campo={campo} value={v}/>;
}
function ConteudoModulo({modulo, campo, value}: {modulo: string; campo: string; value: unknown}) {
 if (modulo === 'fiscal' && campo === 'notas' && Array.isArray(value)) {
  return <Tabela nome="Notas fiscais" rows={lista(value)} colunas={['rotulo', 'participante', 'emissao', 'status', 'valor_total_centavos']}
   acoes={item => <>{typeof item.url_tarefa === 'string' && <a href={item.url_tarefa}>Abrir nota</a>}<details><summary>Todos os dados</summary><Conteudo v={item}/></details></>}/>;
 }
 const campos = camposLista[modulo]?.[campo];
 if (campos && Array.isArray(value) && value.every(item => item && typeof item === 'object' && !Array.isArray(item))) {
  return value.length ? <LinhasDominio itens={lista(value)} campos={campos}/> : <p className="empty-small">Sem registros neste contexto. Confira os filtros acima.</p>;
 }
 return <Conteudo v={value} campo={campo}/>;
}
export default function Dominios({modulo,contexto:ctx,expirou}:{modulo:'fiscal'|'financeiro'|'cooperados'|'assembleias'|'atendimento'|'caderno'|'trator'|'auditoria'|'administracao'|'gestao';contexto:Contexto;expirou:()=>void}){
 const prefix='/app/'+modulo+'/',[local,setLocal]=useState<{path:string;query:string}|null>(null),[dados,setDados]=useState<Registro|null>(null),[erro,setErro]=useState(''),[mensagem,setMensagem]=useState(''),[epoch,setEpoch]=useState(0),[preenchido,setPreenchido]=useState<{alvo:string;campos:Record<string,string>;id:number;vez:number}|null>(null),alert=useRef<HTMLDivElement>(null),enviadoIA=useRef<Record<string,string>|null>(null);
 // Conta ao servidor se o formulário preenchido pelo assistente foi enviado como veio ou corrigido (mede se ajuda).
 const desfechoIA=(id:number,enviado:Record<string,string>)=>{enviadoIA.current=null;fetch('/api/v1/assistente/',{method:'POST',keepalive:true,credentials:'same-origin',headers:{'X-CSRFToken':ctx.csrf,'Content-Type':'application/json'},body:JSON.stringify({id,enviado})}).catch(()=>{});};
 useEffect(()=>{const ler=()=>setLocal({path:location.pathname.startsWith(prefix)?location.pathname.slice(prefix.length):modulo==='financeiro'?location.pathname.replace(/^\/financeiro\//,''):modulo==='auditoria'?location.pathname.replace(/^\/admin-auditoria\//,''):modulo==='administracao'?location.pathname.replace(/^\/admin\//,'').replace(/\/change\/$/,'/').replace(/\/add\/$/,'/novo/').replace(/\/history\/$/,'/historico/').replace(/\/delete\/$/,'/excluir/'):location.pathname.replace(/^\//,''),query:location.search});ler();addEventListener('popstate',ler);return()=>removeEventListener('popstate',ler);},[prefix]);
 const path=local?.path||(modulo==='fiscal'?'notas/':''),query=local?.query||'',url='/api/v1/'+modulo+'/'+path+query;
 const ultimaUrlFinanceira=useRef('');
 useEffect(()=>{if(!local)return;const a=new AbortController();if(modulo!=='financeiro'||ultimaUrlFinanceira.current!==url)setDados(null);ultimaUrlFinanceira.current=url;setErro('');api<Registro>(url,{signal:a.signal}).then(r=>{if(r.destino&&!r.titulo)location.assign(destino(String(r.destino)));else setDados(r);}).catch(e=>{if(a.signal.aborted)return;if(e instanceof ErroAPI&&e.status===401)expirou();else setErro((e instanceof Error?e.message:'Não foi possível abrir.')+(e instanceof ErroAPI?' '+Object.values(e.campos).flat().join(' '):''));});return()=>a.abort();
 // eslint-disable-next-line react-hooks/exhaustive-deps
 },[url,epoch,local]);
 useEffect(()=>{if(erro)alert.current?.focus();},[erro]);
 function navegar(p:URLSearchParams){
  const q=p.size?'?'+p:'';
  history.pushState(null,'',location.pathname+q);
  setLocal({...local!,query:q});
  setMensagem('');
 }
 function filtrar(e:FormEvent<HTMLFormElement>){
  e.preventDefault();
  const p=new URLSearchParams();
  for(const [k,v] of new FormData(e.currentTarget))if(v)p.append(k,String(v));
  navegar(p);
 }
 function destino(p:string){if(modulo==='fiscal'&&p.startsWith('/notas/'))return '/app/fiscal'+p;if(modulo==='financeiro'&&p.startsWith('/financeiro/'))return '/app'+p;if(modulo==='administracao')return prefix+p.replace(/^\//,'');if(['caderno','trator'].includes(modulo)){if(p==='/portal/pedidos/')return '/app/fornecimentos/meus/';const m=p.match(/^\/fornecimentos\/(\d+)\/$/);if(m)return '/app/fornecimentos/detalhe/'+m[1]+'/';return prefix+p.replace(/^\//,'');}if(['cooperados','assembleias','atendimento'].includes(modulo)){if(p==='/cadastros/acesso-criado/')return '/app/cooperados/acesso-gerado/';return prefix+p.replace(/^\//,'');}return prefix;}
 const portal=ctx.usuario.perfil==='cooperado'||(modulo==='cooperados'&&path==='meu-cadastro/')||(modulo==='atendimento'&&(path.startsWith('minhas-solicitacoes/')||path.startsWith('avisos/')));
 const disponiveis=modulo==='caderno'?(portal||path.startsWith('portal/')?[['Meu caderno','portal/caderno/'],['Registrar no campo','portal/caderno/campo/']]:tarefas.caderno.filter(([,p])=>p!=='caderno/ciclos/novo/'||ctx.permissoes.includes('caderno.editar'))):modulo==='trator'?(portal||path.startsWith('portal/')?[['Meus serviços','portal/trator/']]:tarefas.trator.filter(([,p])=>p==='trator/vistoria/'?ctx.permissoes.includes('trator.operar'):p==='trator/checklist/'?ctx.permissoes.includes('trator.gerir'):p==='trator/precos/'?ctx.permissoes.includes('configuracao'):true)):modulo==='cooperados'?(portal?[['Meu cadastro','meu-cadastro/']]:tarefas[modulo].filter(([,p])=>p!=='cooperados/importar/'||ctx.permissoes.includes('cooperados.editar'))):modulo==='atendimento'?tarefas[modulo].filter(([,p])=>portal?!p.startsWith('atendimento/'):p.startsWith('atendimento/')&&(!p.endsWith('nova/')||ctx.permissoes.includes('atendimento.editar'))):modulo==='assembleias'?tarefas[modulo].filter(([,p])=>p==='assembleias/novo/'?ctx.permissoes.includes('assembleias.editar'):p==='assembleias/cooperativa/'?ctx.permissoes.includes('assembleias.configurar'):true):tarefas[modulo];
 const links=disponiveis.filter(([,p])=>!(p.includes('nova/')||modulo==='fiscal'&&p==='notas/empenho/')||ctx.permissoes.includes(modulo+'.'+(modulo==='fiscal'?'emitir':'editar')));
 const financeiro=modulo==='financeiro';
 const tituloTela=financeiro?tituloFinanceiro(path):undefined;
 const financeiroVisual=financeiro&&(tituloTela!==undefined||/^viabilidade\/\d+\/$/.test(path));
 function operacao(a:Registro,conferencia?:(dados:FormData)=>ReactNode,aberto=false){
  const ia=preenchido&&preenchido.alvo===String(a.titulo)?preenchido:null;
  const lista_campos=ia?campos(a.campos).map(f=>f.nome in ia.campos?{...f,valor:f.tipo==='checkbox'?ia.campos[f.nome]==='true':ia.campos[f.nome]}:f):campos(a.campos);
  return <details className="task-operation" id={'op-'+String(a.titulo).replace(/\W/g,'-')} key={String(a.titulo)+'-'+epoch+'-'+(ia?ia.vez:0)} open={aberto||!!ia} onSubmitCapture={ia?e=>{const f=e.target as HTMLFormElement,v:Record<string,string>={};f.querySelectorAll<HTMLInputElement>('input[type=checkbox]').forEach(c=>{if(c.name)v[c.name]=c.checked?'true':'';});new FormData(f).forEach((x,k)=>{if(typeof x==='string'&&!(k in v&&v[k]==='true'))v[k]=x==='on'?'true':x;});enviadoIA.current=v;}:undefined}><summary>{String(a.titulo)}</summary>
   <PedidosFormulario titulo={String(a.titulo)} url={String(a.url)} acao={String(a.acao||'')} campos={lista_campos} ctx={ctx}
    confirmacao={String(a.confirmacao)} conferencia={conferencia} expirou={expirou} botao="Conferir e continuar" concluiu={r=>{
     if(r.dados){setDados(r);setMensagem(String(r.mensagem||'Consulta disponível somente nesta sessão.'));return;}
     if(ia&&enviadoIA.current)desfechoIA(ia.id,enviadoIA.current);
     const alvo=r.destino?destino(String(r.destino)):'';
     if(financeiro&&alvo.startsWith(prefix)){
      const u=new URL(alvo,location.origin);
      if(u.pathname!==location.pathname){
       history.pushState(null,'',u.pathname+u.search);
       setLocal({path:u.pathname.slice(prefix.length),query:u.search});
       window.scrollTo(0,0);
      }
     }else if(alvo&&alvo!==location.pathname+location.search){
      location.assign(alvo);
      return;
     }
     setMensagem(String(r.mensagem||'Ação registrada.'));
     setPreenchido(null);
     setEpoch(x=>x+1);
    }}/>
  </details>;
 }
 return <section className="dominio-mata" data-modulo={modulo}>
 <div className={'page-heading'+(financeiro?' fin-cabecalho':'')}><div>
  <span className="eyebrow">{modulo==='fiscal'?'NF-e · documentos e eventos':financeiro?'Financeiro':modulo==='cooperados'?'Cooperados · cadastro e capital':modulo==='assembleias'?'Assembleias · registros e documentos':modulo==='gestao'?'Gestão · fontes por situação':modulo==='auditoria'?'Auditoria · fontes e histórico':modulo==='administracao'?'Cadastros · permissões e efeitos':modulo==='caderno'?'Caderno de campo · planejamento e registros':modulo==='trator'?'Trator · agenda e execução':'Atendimento · solicitações e avisos'}</span>
  <h1>{erro?(erro.includes('Seu perfil')?'Acesso não permitido':'Não foi possível abrir esta tarefa'):String(tituloTela??dados?.titulo??'Consultando tarefa…')}</h1>

 </div>{lista(dados?.links).slice(0,1).map((link,i)=><a key={i} className="button primary" href={String(link.url)}>{String(link.titulo)}</a>)}</div>
 {financeiro
  ?ctx.permissoes.includes('financeiro.ver')&&<MenuFinanceiro path={path}/>
  :<nav className="task-nav" aria-label={'Tarefas de '+modulo}>{links.map(([n,p])=><a key={p} href={prefix+p} aria-current={p===path?'page':undefined}>{n}</a>)}</nav>}
 {dados?.simulado===true&&<p className="alert warning" role="status">Ensaio com transporte fiscal simulado. Respostas e documentos sem valor fiscal; nenhuma transmissão oficial.</p>}
 {!financeiroVisual&&!!dados?.limites&&<p className="card">{String(dados.limites)}</p>}
 {erro&&<div role="alert" tabIndex={-1} ref={alert} className="alert erro">{erro}<button onClick={()=>setEpoch(x=>x+1)}>Tentar novamente</button><a href="/app/">Voltar à minha rotina</a></div>}{mensagem&&<p className="alert success" role="status">{mensagem}</p>}
 {!dados&&!erro&&<p role="status">Consultando permissões e dados…</p>}
 {dados&&(financeiroVisual?<Financeiro atualizou={mensagem=>{setMensagem(mensagem);setEpoch(v=>v+1);}} contexto={ctx} expirou={expirou} path={path} resposta={dados} filtrar={filtrar} navegar={navegar} operacao={operacao}/>:<>
 {!!dados.captura&&<CapturaCampo dados={registro(dados.captura)} ctx={ctx}/>} {lista(dados.filtros).length>0&&<form className="card pedidos-filtros" onSubmit={filtrar} key={query}>{campos(dados.filtros).map(f=><label key={f.nome}>{f.label}{f.tipo==='select'?<select name={f.nome} aria-label={f.label} defaultValue={String(f.valor??'')}><option value="">Todas / escolha…</option>{(f.opcoes||[]).map(o=><option key={String(o.id)} value={String(o.id)}>{texto(o.rotulo)}</option>)}</select>:<input name={f.nome} aria-label={f.label} type={f.tipo==='date'?'date':'text'} defaultValue={String(f.valor??'')}/>}</label>)}<AcoesFiltro limpar={prefix+path}/></form>}
 {lista(dados.links).length>1&&<section className="card"><h2>Outras tarefas</h2><div className="actions">{lista(dados.links).slice(1).map((l,i)=><a key={i} href={String(l.url)}>{String(l.titulo)}</a>)}</div></section>}
 <div className="domain-sections">{Object.entries(registro(dados.dados)).filter(([k])=>!contextoDaTela.has(k)&&!(k+'_centavos' in registro(dados.dados))).sort(([a],[b])=>Number(b.startsWith('n_'))-Number(a.startsWith('n_'))).map(([k,v])=><section key={k} className={"card task-section "+(typeof v==='object'&&v!==null?'domain-wide':k.startsWith('n_')?'domain-fact domain-counter':'domain-fact')}><h2>{rotulo(k)}</h2><ConteudoModulo modulo={modulo} campo={k} value={v}/></section>)}</div>
 {Object.keys(registro(dados.dados)).some(k=>contextoDaTela.has(k))&&<details className="task-operation"><summary>Contexto da consulta</summary><div className="card"><Conteudo v={Object.fromEntries(Object.entries(registro(dados.dados)).filter(([k])=>contextoDaTela.has(k)))}/></div></details>}
 {lista(dados.arquivos).length>0&&<section className="card"><h2>Documentos selecionados</h2><div className="actions">{lista(dados.arquivos).map((f,i)=><a key={i} href={String(f.url)} target="_blank" rel="noopener">{String(f.titulo)}</a>)}</div></section>}
 {lista(dados.assistente).map(b=><Assistente key={String(b.tarefa)+'-'+path} bloco={b} ctx={ctx} expirou={expirou}
   preencher={(alvo,c,id)=>{setPreenchido(p=>({alvo,campos:c,id,vez:(p?.vez||0)+1}));setTimeout(()=>document.getElementById('op-'+alvo.replace(/\W/g,'-'))?.scrollIntoView({behavior:'smooth',block:'start'}),50);}}
   aplicado={m=>{setMensagem(m);setPreenchido(null);setEpoch(x=>x+1);window.scrollTo(0,0);}}/>)}
 {lista(dados.acoes).map((a,i)=>operacao(a,undefined,i===0&&/\/(novo|nova|editar)\/$/.test(path)))}
 {!!dados.paginacao&&<nav className="pagination" aria-label="Páginas do servidor"><span>Página {String(registro(dados.paginacao).pagina)} de {String(registro(dados.paginacao).paginas)}</span>{[-1,1].map(d=><button key={d} disabled={d===-1?Number(registro(dados.paginacao).pagina)<=1:Number(registro(dados.paginacao).pagina)>=Number(registro(dados.paginacao).paginas)} onClick={()=>{const q=new URLSearchParams(query);q.set('pagina',String(Number(registro(dados.paginacao).pagina)+d));history.pushState(null,'',location.pathname+'?'+q);setLocal({...local!,query:'?'+q});}}>{d===-1?'Anterior':'Próxima'}</button>)}</nav>}
 </>)}</section>;
}
