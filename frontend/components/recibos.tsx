'use client';
import { Fragment, FormEvent, useEffect, useRef, useState } from 'react';
import { api, Conferencia, Contexto, dinheiro, ErroAPI, Item } from '../lib/contracts';
import {lista,registro,Registro,texto} from './recibos-comum';
import Sinal from './recibos-icone';

const iniciais={rede:'',data:'',modalidade:'',rota:'',escola:'',estado:'',pagina:'1'};
type Filtros=typeof iniciais;
type Etapa='preparar'|'conferir'|'emitir';
const etapas:Etapa[]=['preparar','conferir','emitir'];
const titulos={preparar:'Fontes da programação',conferir:'Entregas da data',emitir:'Prévia e recibos emitidos'};
const estados={pronto:'Pronta para prévia',pendente:'Com pendência',emitido:'Emitido'};
function pendencia(item:Item){if(item.estado!=='pendente')return estados[item.estado];const p=item.pendencias.join(' ');return /preço/i.test(p)?'Preço pendente':/document|NF|nota|empenho|XML/i.test(p)?'Documento pendente':'Conferência pendente';}

export default function Recibos({contexto,sessaoExpirada}:{contexto:Contexto;sessaoExpirada:()=>void}){
 const [filtros,setFiltros]=useState<Filtros|null>(null),[dados,setDados]=useState<Conferencia|null>(null);
 const [etapa,setEtapa]=useState<Etapa>('conferir'),[aberto,setAberto]=useState<string|null>(null);
 const [erro,setErro]=useState(''),[esperando,setEsperando]=useState(false),[epoch,setEpoch]=useState(0);
 const [selecao,setSelecao]=useState<number[]>([]),[revisao,setRevisao]=useState(false),[variante,setVariante]=useState(false),[resultado,setResultado]=useState(''),[enviando,setEnviando]=useState(false);
 const [fontes,setFontes]=useState<{fontes:Registro[];alteracoes:Registro[]}|null>(null),[erroFontes,setErroFontes]=useState('');
 const dialogo=useRef<HTMLDialogElement>(null),alerta=useRef<HTMLDivElement>(null),revisar=useRef<HTMLButtonElement>(null);
 const pode=(p:string)=>contexto.permissoes.includes('recibos.'+p);
 const consulta=(f:Filtros)=>new URLSearchParams(Object.entries(f).filter(([,v])=>!!v));
 function mudou(){window.dispatchEvent(new Event('coopema-contexto-recibos'));}
 function navegar(f:Filtros,s:Etapa=etapa,detalhe:string|null=null,replace=false){const q=consulta(f);q.set('etapa',s);if(detalhe)q.set('detalhe',detalhe);history[replace?'replaceState':'pushState'](null,'','/app/recibos/?'+q);mudou();}
 useEffect(()=>{const ler=()=>{const q=new URLSearchParams(location.search);setFiltros(Object.fromEntries(Object.entries(iniciais).map(([k,v])=>[k,q.get(k)||v])) as Filtros);setEtapa(etapas.includes(q.get('etapa') as Etapa)?q.get('etapa') as Etapa:'conferir');setAberto(q.get('detalhe'));};ler();window.addEventListener('popstate',ler);return()=>window.removeEventListener('popstate',ler);},[]);
 useEffect(()=>{
  if(!filtros)return;const abort=new AbortController();setEsperando(true);setErro('');setDados(null);setSelecao([]);setRevisao(false);setFontes(null);
  api<Conferencia>('/api/v1/recibos/?'+consulta(filtros),{signal:abort.signal}).then(d=>{setDados(d);const q=new URLSearchParams(location.search);navegar({...filtros,rede:d.rede.codigo,data:d.data},etapas.includes(q.get('etapa') as Etapa)?q.get('etapa') as Etapa:'conferir',q.get('detalhe'),true);}).catch(e=>{if(abort.signal.aborted)return;if(e instanceof ErroAPI&&e.status===401)sessaoExpirada();else setErro((e instanceof Error?e.message:'Não foi possível consultar.')+(e instanceof ErroAPI?' '+Object.values(e.campos).flat().join(' '):''));}).finally(()=>{if(!abort.signal.aborted)setEsperando(false);});return()=>abort.abort();
  // A change of session unmounts the entire workspace.
  // eslint-disable-next-line react-hooks/exhaustive-deps
 },[filtros,epoch]);
 useEffect(()=>{
  if(etapa!=='preparar'||!dados||!pode('importar'))return;const abort=new AbortController();setErroFontes('');setFontes(null);
  const q=new URLSearchParams({rede:dados.rede.codigo,data:dados.data});
  Promise.all([api<Registro>('/api/v1/recibos/importacoes/?'+q,{signal:abort.signal}),api<Registro>('/api/v1/recibos/alteracoes/?'+q,{signal:abort.signal})]).then(([i,a])=>setFontes({fontes:lista(i.importacoes).filter(r=>r.semana===dados.data),alteracoes:lista(a.alteracoes).filter(r=>r.data===dados.data)})).catch(e=>{if(abort.signal.aborted)return;if(e instanceof ErroAPI&&e.status===401)sessaoExpirada();else setErroFontes(e instanceof Error?e.message:'Não foi possível consultar as fontes.');});return()=>abort.abort();
  // Permissions are supplied by the authenticated parent.
  // eslint-disable-next-line react-hooks/exhaustive-deps
 },[etapa,dados,epoch]);
 useEffect(()=>{if(erro)alerta.current?.focus();},[erro]);
 function normal(){return {...iniciais,...filtros,rede:dados?.rede.codigo||filtros?.rede||'',data:dados?.data||filtros?.data||''};}
 function aplicar(e:FormEvent<HTMLFormElement>){e.preventDefault();const f={...normal(),...Object.fromEntries(new FormData(e.currentTarget)),pagina:'1'} as Filtros;if(f.rede!==dados?.rede.codigo)for(const k of ['rota','modalidade','escola'] as const)f[k]='';navegar(f);setAberto(null);setResultado('');setFiltros(f);}
 function filtrar(k:'rota'|'estado'|'modalidade'|'escola',v:string){const f={...normal(),[k]:v,pagina:'1'};navegar(f);setAberto(null);setResultado('');setFiltros(f);}
 function mudarEtapa(s:Etapa){setEtapa(s);setAberto(null);navegar(normal(),s);}
 function detalhe(id:string){const next=aberto===id?null:id;setAberto(next);navegar(normal(),etapa,next);}
 const qBase=()=>new URLSearchParams({rede:dados!.rede.codigo,data:dados!.data});
 const href=(path:string)=>path+'?'+(()=>{const q=consulta(normal());q.set('etapa',etapa);if(aberto)q.set('detalhe',aberto);return q;})();
 function pdf(item:Item){const q=qBase();if(item.recibo)return '/api/v1/recibos/'+item.recibo.id+'/pdf/?'+q;q.set('entrega',String(item.id));return '/api/v1/recibos/previa.pdf?'+q;}
 function fechar(){dialogo.current?.close();requestAnimationFrame(()=>revisar.current?.focus());}
 async function emitir(){if(!dados||!selecao.length||!revisao||enviando)return;setEnviando(true);setErro('');try{const r=await api<{emitidos:{id:number;numero:number}[];pendentes:{entrega:number;motivo:string}[]}>('/api/v1/recibos/emitir/?'+qBase(),{method:'POST',headers:{'Content-Type':'application/json','X-CSRFToken':contexto.csrf},body:JSON.stringify({entregas:selecao,aceitar_variante_longa:variante})});fechar();setResultado(`${r.emitidos.length} recibo(s) emitido(s)${r.emitidos.length?': '+r.emitidos.map(i=>'nº '+i.numero).join(', '):''}. ${r.pendentes.map(i=>i.motivo).join(' ')}`);setEpoch(v=>v+1);}catch(e){fechar();if(e instanceof ErroAPI&&e.status===401)sessaoExpirada();else setErro((e instanceof Error?e.message:'Não foi possível emitir.')+(e instanceof ErroAPI?' '+Object.values(e.campos).flat().join(' '):''));}finally{setEnviando(false);}}
 function fonte(r:Registro,tipo:'fonte'|'alteracao'){
  const id=tipo+'-'+r.id,expanded=aberto===id;
  return <li key={id}><div className="row"><div><strong>{texto(r.nome_original)}</strong><p className="small">{tipo==='fonte'?`Fonte da programação · versão ${r.revisao}`:'Alterações da semana · documento recebido'}</p></div><span className="status"><Sinal nome="check"/>{tipo==='fonte'?texto(r.status):'Recebida'}</span><button className="action" type="button" aria-label={(expanded?'Fechar':'Ver')+' detalhes de '+texto(r.nome_original)} aria-expanded={expanded} aria-controls={'detalhe-'+id} onClick={()=>detalhe(id)}>{expanded?'Fechar':'Detalhes'}</button></div>{expanded&&<div className="detail" id={'detalhe-'+id}><strong>{tipo==='fonte'?'Versão '+r.revisao+' · '+(r.substitui_id?'substitui a versão de origem #'+r.substitui_id:'sem substituição informada'):texto(r.fonte)}</strong><p>Motivo: {texto(r.motivo||r.fonte)} · Autor: {texto(r.criada_por_nome)}</p><p className="doc-hash">SHA-256 {texto(r.sha256)}</p><a href={href('/app/recibos/'+(tipo==='fonte'?'importacoes':'alteracoes')+'/'+r.id+'/')}>Abrir fonte, decisões e histórico</a></div>}</li>;
 }
 return <div id="coopema-conferencia">
  <nav className="breadcrumb" aria-label="Localização"><a href="/app/">Início</a><span aria-hidden="true">/</span><span>Recibos</span><span aria-hidden="true">/</span><strong>{['Preparar','Conferir','Emitir e acompanhar'][etapas.indexOf(etapa)]}</strong></nav>
   <div className="stepbar" role="group" aria-label="Etapa atual">{etapas.map((s,n)=><button type="button" className="step" key={s} aria-pressed={etapa===s} onClick={()=>mudarEtapa(s)}><span className="number">{n+1}</span>{['Preparar','Conferir','Emitir e acompanhar'][n]}</button>)}</div>
  <header className="hero"><div><div className="crumb">Recibos · {['Preparar','Conferir','Emitir e acompanhar'][etapas.indexOf(etapa)]}</div><h1>Conferência por data</h1><p>Confira as entregas da data e da rede antes de emitir.</p></div><button type="button" className="action" onClick={()=>document.getElementById('filtro-rede-recibos')?.focus()}>Alterar rede e data</button></header>
  <div className="filters filters-principais">
    <form id="contexto-recibos" onSubmit={aplicar} key={dados?.rede.codigo+'-'+dados?.data}>
      <label>Rede<select id="filtro-rede-recibos" name="rede" aria-label="Rede" defaultValue={dados?.rede.codigo||filtros?.rede||''} required disabled={!dados}>{dados?.opcoes.redes.map(r=><option key={r.codigo} value={r.codigo}>{r.nome}</option>)}</select></label>
      <label>Data da entrega<input type="date" name="data" defaultValue={dados?.data||filtros?.data} required/></label>
    </form>
    {dados&&etapa!=='preparar'&&<><label>Rota<select aria-label="Rota" value={filtros?.rota||''} onChange={e=>filtrar('rota',e.target.value)}><option value="">Todas as rotas</option>{dados.opcoes.rotas.map(r=><option key={r.numero} value={r.numero}>Rota {r.numero}{r.nome?' · '+r.nome:''}</option>)}</select></label><label>Situação<select aria-label="Situação" value={filtros?.estado||''} onChange={e=>filtrar('estado',e.target.value)}><option value="">Todas as situações</option>{Object.entries(estados).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label></>}
    <div className="filter-actions"><button className="action issue-primary" form="contexto-recibos" disabled={esperando}>Consultar data</button><button className="action" type="button" onClick={()=>{const f={...iniciais,rede:dados?.rede.codigo||'',data:dados?.data||''};navegar(f);setFiltros(f);}}>Limpar filtros</button></div>
  </div>
  <div className="summary" aria-label="Totais da data e rede completas">
    <div className="metric"><strong>{dados?.resumo_data?Object.values(dados.resumo_data).reduce((a,b)=>a+b,0):'—'}</strong><small>Entregas na data</small></div>
    {([['pronto','Prontas para prévia'],['pendente','Com pendência'],['emitido','Recibos emitidos']] as const).map(([key,label])=><div className={'metric'+(key==='pendente'?' warn':'')} key={key}><strong data-total={key}>{dados?.resumo_data?.[key]??'—'}</strong><small>{label}</small></div>)}
  </div>
  <p className="totais-data small" role="note"><strong>Totais da data e rede completas</strong><span>Programação atual. A reimpressão utiliza o snapshot preservado na emissão.</span></p>
  <section className="work" aria-label="Etapas da conferência" aria-busy={esperando}>

   <div className="work-inner">
   {erro&&<div className="detail erro" role="alert" ref={alerta} tabIndex={-1}>{erro}<div className="extra-actions"><button className="action" onClick={()=>setEpoch(v=>v+1)}>Tentar novamente</button><button className="action" onClick={()=>{const f={...iniciais};navegar(f);setFiltros(f);}}>Limpar filtros</button></div></div>}
   {resultado&&<p className="detail" role="status">{resultado}</p>}
   {esperando&&<p className="empty" role="status">Consultando programação e documentos…</p>}
   {dados&&<>
    {!dados.resumo_data&&<p className="detail warning" role="status">Os totais da data não estão disponíveis nesta consulta. Reconecte e atualize; o total da lista continua seguindo os filtros.</p>}
    {dados.erro_modelo&&<p className="detail warning">Modelo de recibo pendente. {dados.erro_modelo}</p>}
    <div className="listhead"><h2>{titulos[etapa]}</h2><span className="small" aria-live="polite">{etapa==='preparar'?(fontes?fontes.fontes.length+fontes.alteracoes.length:0):dados.paginacao.total} {etapa==='preparar'?'fonte(s) da data':'entrega(s) no resultado'}</span></div>
    {etapa==='preparar'?<>
      {!pode('importar')?<p className="empty">Seu perfil pode conferir as entregas. A equipe responsável consulta e prepara as fontes.</p>:erroFontes?<div className="detail erro" role="alert">{erroFontes}<button className="action" onClick={()=>setEpoch(v=>v+1)}>Tentar consultar fontes novamente</button></div>:!fontes?<p role="status" className="empty">Consultando fontes, versões e alterações…</p>:<ul className="rows">{fontes.fontes.map(r=>fonte(r,'fonte'))}{fontes.alteracoes.map(r=>fonte(r,'alteracao'))}{!fontes.fontes.length&&!fontes.alteracoes.length&&<li className="empty">Nenhuma fonte vinculada a esta data. Consulte os lotes SMED e importações para revisar fontes ainda não aplicadas.</li>}</ul>}
      <nav className="extra-actions" aria-label="Preparação da programação">{pode('importar')&&<><a href={href('/app/recibos/importacoes/')}>Importações e versões</a><a href={href('/app/recibos/smed/')}>Lotes SMED</a><a href={href('/app/recibos/alteracoes/')}>Alterações da semana</a><a href="/empenhos-smed/">Empenhos e saldo</a><a href="/nomes-de-produto/">Nomes de produto</a><a href="/frete-smed/">Frete e romaneio</a></>}<a href={href('/app/recibos/configuracao/')}>Decisões e configuração</a></nav>
     </>:<>
      {etapa==='emitir'&&<div className="issue-actions"><p className="small">Selecione explicitamente as entregas prontas e confira suas prévias. O Django revalida documentos e numeração ao emitir.</p><div className="extra-actions">{pode('emitir')&&<button className="action issue-primary" ref={revisar} disabled={!selecao.length} onClick={()=>{setRevisao(false);setVariante(false);dialogo.current?.showModal();}}>Revisar emissão ({selecao.length})</button>}<a className="action" target="_blank" rel="noopener" href={'/api/v1/recibos/imprimir/?'+consulta(normal())}>Imprimir emitidos deste resultado <span className="sr-only">em nova aba</span></a></div></div>}
      <section className="filtros-adicionais" aria-label="Filtrar por escola ou modalidade"><div className="filters"><label>Modalidade<select aria-label="Modalidade" value={filtros?.modalidade||''} onChange={e=>filtrar('modalidade',e.target.value)}><option value="">Todas</option>{dados.opcoes.modalidades.map(m=><option key={m.id} value={m.id}>{m.nome}</option>)}</select></label><label>Escola<select aria-label="Escola" value={filtros?.escola||''} onChange={e=>filtrar('escola',e.target.value)}><option value="">Todas</option>{dados.opcoes.escolas.map(e=><option key={e.id} value={e.id}>{e.nome}</option>)}</select></label></div></section>
      <div className="conferencia-tabela" role="region" aria-label="Entregas da data" tabIndex={0}><table>
        <caption className="sr-only">Entregas, cadastro e comprovação documental</caption><thead><tr>
          {etapa==='emitir'&&pode('emitir')&&<th scope="col">Selecionar</th>}
          {['Escola','Modalidade','Rota','Total','Cadastro','Comprovação documental','Situação','Ações'].map(t=><th scope="col" key={t}>{t}</th>)}
        </tr></thead><tbody>{dados.itens.map(item=>{const id=String(item.id),expanded=aberto===id;return <Fragment key={id}>
          <tr data-entrega={id}>
            {etapa==='emitir'&&pode('emitir')&&<td><label className="emission-selection"><input type="checkbox" checked={selecao.includes(item.id)} disabled={item.estado!=='pronto'} aria-label={'Selecionar '+item.escola.nome+' '+item.modalidade.nome} onChange={e=>setSelecao(s=>e.target.checked?[...s,item.id]:s.filter(i=>i!==item.id))}/><span className="sr-only">Selecionar para emissão</span></label></td>}
            <th scope="row">{item.escola.nome}</th><td>{item.modalidade.nome}</td><td>{item.rota?'Rota '+item.rota:'Sem rota'}</td><td className="num">{dinheiro(item.recibo?item.recibo.total_centavos:item.total_centavos)}</td>
            <td><span className={'status '+(item.conferencia.cadastro_consistente?'ready':'pending')}>{item.conferencia.cadastro_consistente?'Consistente':'Pendente'}</span></td>
            <td><span className={'status '+(item.conferencia.documentacao_verificada?'ready':'pending')}>{item.conferencia.documentacao_verificada?'Verificada':'Pendente'}</span></td>
            <td><span className={'status '+(item.estado==='pendente'?'pending':item.estado==='emitido'?'issued':'ready')}>{pendencia(item)}</span></td>
            <td><button type="button" className="action" aria-label={(expanded?'Fechar':'Ver')+' detalhes de '+item.escola.nome} aria-expanded={expanded} aria-controls={'detalhe-'+id} onClick={()=>detalhe(id)}>{expanded?'Fechar':'Detalhes'}</button></td>
          </tr>
          {expanded&&<tr className="detalhe-entrega"><td colSpan={etapa==='emitir'&&pode('emitir')?9:8}><div className="detail" id={'detalhe-'+id}><strong>{item.recibo?'Recibo '+item.recibo.numero+' emitido. O PDF preserva o conteúdo da emissão.':item.pendencias.length?item.pendencias[0]:'Entrega programada e documentação conferida.'}</strong><p className="small">{item.recibo?'A comprovação da entrega aparece separadamente do estado do recibo.':item.pendencias.length?'Próximo passo: a equipe responsável deve revisar as pendências abaixo.':'Próxima etapa: revisar a prévia antes de selecionar para emissão.'}</p>
       {!!item.pendencias.length&&<><ul>{item.pendencias.map((p,n)=><li key={n}>{p}</li>)}</ul><div className="extra-actions">{pode('preparar')&&<a href={href('/app/recibos/documentos/')}>Conferir documentos da semana</a>}{pode('configurar')&&<a href={href('/app/recibos/configuracao/')}>Revisar preço e configuração</a>}{(pode('fiscal.fornecer')||pode('fiscal.aprovar'))&&<a href={href('/app/recibos/controle-fiscal/')}>Conferir vínculo e documento oficial</a>}</div></>}
       <dl className="receipt-facts"><div><dt>Cadastro</dt><dd>{item.conferencia.cadastro_consistente?'Consistente':'Pendente'}</dd></div><div><dt>Comprovação documental</dt><dd>{item.conferencia.documentacao_verificada?'Verificada':'Pendente'}</dd></div><div><dt>Entrega</dt><dd>{item.entrega_situacao||'Consultar origem'}</dd></div><div><dt>Programa NF-e</dt><dd>{item.programa_fiscal||'Pendente'}</dd></div><div><dt>Empenho</dt><dd>{item.empenhos||'Pendente'}</dd></div><div><dt>NF da semana</dt><dd>{item.notas||'Pendente'}</dd></div><div><dt>Total</dt><dd>{dinheiro(item.recibo?item.recibo.total_centavos:item.total_centavos)}</dd></div></dl>
       {!!item.avisos.length&&<p className="warning">{item.avisos.join(' ')}</p>}
       <details><summary>Produtos e valores</summary>{item.recibo&&<p>Programação atual. A reimpressão utiliza o snapshot preservado na emissão.</p>}<div className="table-scroll" role="region" aria-label={'Produtos de '+item.escola.nome} tabIndex={0}><table><caption className="sr-only">Itens da entrega à {item.escola.nome}</caption><thead><tr><th scope="col">Produto</th><th scope="col">Quantidade</th><th scope="col">Unidade</th><th scope="col">Preço</th><th scope="col">Total</th></tr></thead><tbody>{item.itens.filter(i=>i.quantidade!==null).map((i,n)=><tr key={n}><th scope="row">{i.produto}</th><td>{i.quantidade?.replace('.',',')}</td><td>{i.unidade}</td><td>{dinheiro(i.preco_centavos)}</td><td>{dinheiro(i.total_centavos)}</td></tr>)}</tbody></table></div></details>
       <details><summary>Fonte e último ajuste</summary>{item.origens.map((i,n)=><div key={n}><strong>{i.produto}</strong><p>Quantidade original: {i.quantidade_original} · Ajustada: {i.quantidade_ajustada} {i.unidade_fonte}</p><p>Fonte: {i.fonte||'Não informada'} · Valor na planilha: {i.quantidade_fonte||'Não informado'} · Multiplicador: {i.multiplicador||'Não informado'}</p><p>Motivo: {i.motivo||'Sem ajuste informado'}</p></div>)}</details>
       {item.recibo&&<p className="doc-hash">Documento salvo · SHA-256 {item.recibo.hash}</p>}
       <div className="extra-actions">{item.recibo&&<a href={href('/app/recibos/documentos-emitidos/'+item.recibo.id+'/')}>Recibo e histórico</a>}<a href={href('/app/recibos/entregas/'+item.id+'/')}>{pode('preparar')?'Editar entrega':'Ver entrega'}</a>{(item.recibo||dados.modelo)?<a className="action" href={pdf(item)} target="_blank" rel="noopener">{item.recibo?'Reimprimir recibo':'Abrir prévia'} <span className="sr-only">PDF em nova aba</span></a>:<span>Prévia indisponível: modelo pendente.</span>}</div>
      </div></td></tr>}
        </Fragment>;})}
        {!dados.itens.length&&<tr><td colSpan={etapa==='emitir'&&pode('emitir')?9:8} className="empty">Nenhuma entrega corresponde aos filtros. Confira a rede e a data.{pode('importar')&&<p><a href={href('/app/recibos/importacoes/')}>Preparar importação</a></p>}</td></tr>}
        </tbody></table></div>
        {etapa==='conferir'&&pode('emitir')&&<div className="extra-actions"><button className="action issue-primary" onClick={()=>mudarEtapa('emitir')}>Selecionar para emissão</button><a className="action" target="_blank" rel="noopener" href={'/api/v1/recibos/imprimir/?'+consulta(normal())}>Imprimir emitidos deste resultado</a></div>}
      {dados.paginacao.paginas>1&&<nav className="pagination" aria-label="Páginas do resultado"><span>Página {dados.paginacao.pagina} de {dados.paginacao.paginas}</span>{[-1,1].map(delta=><button className="action" key={delta} disabled={delta===-1?dados.paginacao.pagina===1:dados.paginacao.pagina===dados.paginacao.paginas} onClick={()=>{const f={...normal(),pagina:String(dados.paginacao.pagina+delta)};navegar(f);setAberto(null);setFiltros(f);}}>{delta===-1?'Anterior':'Próxima'}</button>)}</nav>}

     </>}
   </>}
   </div>
  </section>
  {dados&&<details className="acompanhamento"><summary>Documentos, configuração e acompanhamento</summary><nav className="extra-actions" aria-label="Acompanhamento de Recibos"><a href={href('/app/recibos/documentos/')}>Documentos da semana</a><a href={href('/app/recibos/controle-fiscal/')}>Controle fiscal</a><a href={href('/app/recibos/modelos/')}>Modelos</a><a href={href('/app/recibos/trilha/')}>Trilha completa</a><a href={href('/legado/recibos/')}>Interface anterior</a></nav><p className="small">Na data e rede completas: {dados.canceladas_na_data} entrega(s) cancelada(s) e {dados.anulados_na_data} recibo(s) anulado(s), separados do resultado filtrado.</p></details>}
  {pode('emitir')&&<dialog ref={dialogo} onCancel={e=>{if(enviando)e.preventDefault();}} aria-labelledby="confirmar-titulo"><h2 id="confirmar-titulo">Conferir antes de emitir</h2><p>Você selecionou {selecao.length} entrega(s). A emissão grava os documentos e utiliza a numeração da rede. O Django confere novamente cada vínculo e documento antes de reservar números.</p><label className="emission-selection"><input type="checkbox" checked={revisao} onChange={e=>setRevisao(e.target.checked)}/>Conferi as prévias e as entregas selecionadas.</label><label className="emission-selection"><input type="checkbox" checked={variante} onChange={e=>setVariante(e.target.checked)}/>Aceitar tabela longa quando as três vias não couberem em uma folha.</label><div className="extra-actions"><button className="action" disabled={enviando} onClick={fechar}>Voltar à conferência</button><button className="action issue-primary" disabled={!revisao||enviando} onClick={emitir}>{enviando?'Emitindo…':'Confirmar emissão'}</button></div></dialog>}
 </div>;
}
