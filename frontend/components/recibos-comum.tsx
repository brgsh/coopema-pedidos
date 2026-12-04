'use client';
import { FormEvent, useEffect, useId, useRef, useState } from 'react';
import { api, Contexto, dinheiro, ErroAPI } from '../lib/contracts';

export type Registro = Record<string, unknown>;
export const registro = (v: unknown): Registro => v && typeof v==='object' && !Array.isArray(v) ? v as Registro : {};
export const lista = (v: unknown): Registro[] => Array.isArray(v) ? v.map(registro) : [];
export function texto(v: unknown): string {
  if(v===null || v===undefined || v==='')return 'Não informado';
  if(typeof v==='boolean')return v?'Sim':'Não';
  if(typeof v==='object')return String(registro(v).rotulo || registro(v).nome || 'Ver detalhes');
  const s=String(v);
  if(/^\d{4}-\d{2}-\d{2}$/.test(s))return s.split('-').reverse().join('/');
  if(/^\d{4}-\d{2}-\d{2}T/.test(s) && !isNaN(Date.parse(s)))return new Intl.DateTimeFormat('pt-BR',{dateStyle:'short',timeStyle:'short',timeZone:'America/Sao_Paulo'}).format(new Date(s));
  return s;
}
const labels: Record<string,string>={situacao:'Situação',responsavel:'Responsável',emissao:'Emissão',matricula:'Matrícula',cpf:'CPF',municipio:'Município',uf:'UF',caf_numero:'CAF',caf_validade:'Validade do CAF',tipo_servico:'Serviço',data_agendada:'Data agendada',data_desejada:'Data desejada',plantio_previsto:'Plantio previsto',area:'Área',area_ha:'Área (ha)',horimetro:'Horímetro',executado_em:'Executado em',data_pagamento:'Pagamento',url_tarefa:'Tarefa',id:'Identificação',rotulo:'Descrição',tipo:'Tipo',data:'Data',status:'Situação',estado:'Estado',nome_original:'Arquivo original',sha256:'SHA-256 do arquivo',revisao:'Revisão',substitui_id:'Substitui a versão',criada_em:'Recebido em',criado_em:'Criado em',fonte:'Fonte',fonte_hash:'Hash da fonte',historico:'Histórico completo',antes:'Antes',depois:'Depois',prova:'Alcance da conferência',motivo:'Motivo',texto:'Trecho da determinação',escola:'Escola',modalidade:'Modalidade',produto:'Produto',arquivo:'Planilha',celula:'Aba/célula de origem',quantidade_original:'Quantidade original',quantidade:'Quantidade ajustada',quantidade_fonte:'Valor da célula',unidade_fonte:'Unidade da planilha',multiplicador:'Coluna escolhida',decidido_por_nome:'Responsável pela decisão',criado_por_nome:'Autor',criada_por_nome:'Recebido por',registrado_por_nome:'Registrado por',autor_nome:'Proponente',publicado_por_nome:'Publicado por',linhas_snapshot:'Linhas do recibo emitido',no_recibo:'Quantidade no documento emitido',final:'Quantidade final',apos_opcao:'Após a opção',opcao:'Decisão da coluna',smed_bruto:'Valor bruto SMED',programa_fiscal:'Programa da NF-e',cadastro_consistente:'Cadastro consistente',documentacao_verificada:'Comprovação documental',conferida:'Conferência concluída',problemas:'Pendências',pendencias:'Pendências',competencia:'Competência',descricao:'Descrição',avisos:'Avisos',ultima_captura:'Última captura',instante:'Instante',procedencia:'Procedência',documento_hash:'Hash do documento conferido',configuracao:'Configuração do modelo',renderizador:'Modelo gráfico',vigencia_inicio:'Vigente desde',vigencia_fim:'Vigente até',observacoes:'Observações',empenhos:'Empenhos',notas:'Notas fiscais',publicado_em:'Publicado em',anulado_em:'Anulado em',motivo_anulacao:'Motivo da anulação',integridade:'Integridade do documento'};
export const titulo = (key: string) => labels[key] || key.replaceAll('_',' ').replace(/^./,c=>c.toUpperCase());

export function Valor({value, campo='', nivel=0}:{value:unknown;campo?:string;nivel?:number}) {
  if(campo.endsWith('centavos') && typeof value==='number')return <>{dinheiro(value)}</>;
  if(value===null || typeof value!=='object')return <>{campo.includes('quantidade') || campo==='fator'?texto(value).replace('.',','):texto(value)}</>;
  if(Array.isArray(value)){
    if(!value.length)return <span className="muted">Sem registros.</span>;
    if(value.every(v=>v===null || typeof v!=='object'))return <ul>{value.map((v,k)=><li key={k}>{texto(v)}</li>)}</ul>;
    return <div>{value.map((v,k)=><details key={k} className="nested-details"><summary>{texto(registro(v).rotulo || registro(v).nome_original || registro(v).produto || registro(v).nome || `Registro ${k+1}`)}</summary><Valor value={v} nivel={nivel+1}/></details>)}</div>;
  }
  return <dl className="data-grid">{Object.entries(registro(value)).map(([k,v])=><div key={k}><dt>{titulo(k)}</dt><dd><Valor value={v} campo={k} nivel={nivel+1}/></dd></div>)}</dl>;
}

const TECNICAS=/^(id|pk|csrf|url_.*|.*_url|.*_hash|sha256|hash|.*_id|historico|historico_resumido|linhas_snapshot|configuracao|renderizador|prova)$/;
const COL_SITUACAO=/^(status|situacao|estado|situacao_financeira|cobranca)$/;
const semAcento=(s:string)=>s.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
const ETIQUETAS:[string,RegExp][]=[
  ['perigo',/vencid|cancelad|recusad|rejeitad|\berro\b|divergen|atrasad|bloquead|reprovad|denegad|inativ|falhou|excedid/],
  ['ok',/\bpag[ao]s?\b|recebid|autorizad|conferid|conclu|confirmad|\bativ[ao]s?\b|entregue|em dia|aprovad|liberad|baixad|emitid|anexad|vigente|\bsim\b|pronto/],
  ['atencao',/a conferir|pendent|aguard|andamento|agendad|a pagar|a receber|rascunho|em aberto|\baberto|prepara|programad|solicitad|a vencer|parcial|ajuste|atribuid|\bnov[ao]s?\b|futuro|assinad/],
  ['info',/encerrad|ignorad|arquivad|substituid|\bnao\b/]];
export function tipoEtiqueta(t:string){const s=semAcento(t);for(const [tipo,re] of ETIQUETAS)if(re.test(s))return tipo;return '';}
export function Etiqueta({children}:{children:string}){return <span className={'etiqueta '+tipoEtiqueta(children)}>{children}</span>;}
const vazio=(v:unknown)=>v===null||v===undefined||v===''||(Array.isArray(v)&&!v.length);
function chave(k:string,v:unknown):[number,number|string]{
  if(typeof v==='number')return [0,v];
  if(typeof v==='boolean')return [0,v?1:0];
  const s=texto(v);
  if(/^\d{4}-\d{2}-\d{2}/.test(String(v??'')))return [0,Date.parse(String(v))||0];
  return [1,semAcento(s)];
}

export function Tabela({rows, nome, colunas, acoes}:{rows:Registro[];nome:string;colunas?:string[];acoes?:(r:Registro)=>React.ReactNode}){
  const [pagina,setPagina]=useState(1),[busca,setBusca]=useState(''),[ordem,setOrdem]=useState<[string,number]|null>(null),[filtro,setFiltro]=useState('');
  const id=useId();
  const todas=colunas || [...new Set(rows.flatMap(r=>Object.keys(r)))].filter(k=>!TECNICAS.test(k));
  const keys=todas.filter(k=>rows.some(r=>!vazio(r[k])));
  const situacao=keys.find(k=>COL_SITUACAO.test(k));
  const contagem:Record<string,number>={};
  if(situacao)rows.forEach(r=>{const t=texto(r[situacao]);contagem[t]=(contagem[t]||0)+1;});
  const nomesSit=Object.keys(contagem);
  const comFiltro=!!situacao&&nomesSit.length>=2&&nomesSit.length<=8&&rows.length>=6;
  const q=semAcento(busca.trim());
  let vis=rows.filter(r=>(!q||semAcento(keys.map(k=>texto(r[k])).join(' ')).includes(q))&&(!filtro||texto(r[situacao!])===filtro));
  if(ordem){const [k,dir]=ordem;vis=[...vis].sort((a,b)=>{const x=chave(k,a[k]),y=chave(k,b[k]);if(x[0]!==y[0])return x[0]-y[0];return (x[1]<y[1]?-1:x[1]>y[1]?1:0)*dir;});}
  const POR=25,paginas=Math.max(1,Math.ceil(vis.length/POR));
  useEffect(()=>setPagina(1),[rows,busca,filtro,ordem]);
  const numerica=(k:string)=>k.endsWith('centavos')||rows.every(r=>vazio(r[k])||typeof r[k]==='number');
  const celula=(k:string,r:Registro)=>k===situacao&&!vazio(r[k])?<Etiqueta>{texto(r[k])}</Etiqueta>:vazio(r[k])?<span className="muted">—</span>:<Valor value={r[k]} campo={k}/>;
  const classe=(k:string)=>numerica(k)?'tc-num':'';
  return <section className="task-section"><h2>{nome}</h2>{!rows.length?<p className="empty-small">Nenhum registro.</p>:<div className="tc">
    {(rows.length>=8||comFiltro)&&<div className="tc-barra">
      {rows.length>=8&&<input type="search" className="tc-busca" placeholder="Buscar nesta lista" aria-label={'Buscar em '+nome} value={busca} onChange={e=>setBusca(e.target.value)}/>}
      {comFiltro&&<div className="tc-filtros" role="group" aria-label="Filtrar por situação">
        <button type="button" className="tc-filtro" aria-pressed={!filtro} onClick={()=>setFiltro('')}>Todas ({rows.length})</button>
        {nomesSit.map(n=><button type="button" key={n} className="tc-filtro" aria-pressed={filtro===n} onClick={()=>setFiltro(n)}>{n} ({contagem[n]})</button>)}</div>}
      <span className="tc-contagem" aria-live="polite">{vis.length===rows.length?`${rows.length} ${rows.length===1?'registro':'registros'}`:`mostrando ${vis.length} de ${rows.length}`}</span></div>}
    <div className="tc-rolagem" role="region" aria-label={nome} tabIndex={0}><table><caption className="sr-only">{nome}</caption>
      <thead><tr>{keys.map(k=><th key={k} scope="col" className={classe(k)} aria-sort={ordem?.[0]===k?(ordem[1]===1?'ascending':'descending'):undefined}>
        <button type="button" className="tc-ordenar" onClick={()=>setOrdem(ordem?.[0]===k&&ordem[1]===1?[k,-1]:[k,1])}>{titulo(k)}</button></th>)}{acoes&&<th scope="col"><span className="sr-only">Ações</span></th>}</tr></thead>
      <tbody>{!vis.length&&<tr><td className="vazio" colSpan={keys.length+(acoes?1:0)}>Nada encontrado.</td></tr>}
        {vis.slice((pagina-1)*POR,pagina*POR).map((r,i)=><tr key={String(r.id??i)}>{keys.map((k,n)=>n===0
          ?<th key={k} scope="row" className={classe(k)} data-label={titulo(k)}>{celula(k,r)}</th>
          :<td key={k} className={classe(k)} data-label={titulo(k)}>{celula(k,r)}</td>)}
          {acoes&&<td data-label="Ações"><div className="actions">{acoes(r)}</div></td>}</tr>)}</tbody></table></div>
    {paginas>1&&<nav className="tc-paginas" aria-label={'Páginas: '+nome} id={id}><span>página {pagina} de {paginas}</span><button type="button" disabled={pagina===1} onClick={()=>setPagina(v=>v-1)}>Anterior</button><button type="button" disabled={pagina===paginas} onClick={()=>setPagina(v=>v+1)}>Próxima</button></nav>}
  </div>}</section>;
}

export function AcoesFiltro({limpar,botao='Consultar contexto'}:{limpar?:string;botao?:string}){return <div className="filter-toolbar"><button>{botao}</button>{limpar&&<a href={limpar}>Limpar filtros</a>}</div>;}

export type Campo={nome:string;label:string;tipo?:'text'|'textarea'|'select'|'file'|'date'|'month'|'number'|'hidden';valor?:string;obrigatorio?:boolean;opcoes?:Registro[];multiplo?:boolean;aceita?:string;min?:number;step?:string;ajuda?:string};
export type Acao={id:string;titulo:string;botao:string;acao?:string;url?:string;campos:Campo[];confirmacao?:string;coletar?:(f:FormData)=>void;destino?:(r:Registro)=>string};

export function FormAcao({def,contexto,url,concluido,expirou}:{def:Acao;contexto:Contexto;url:string;concluido:()=>void;expirou:()=>void}){
  const [ocupado,setOcupado]=useState(false),[erro,setErro]=useState('');
  const [dados,setDados]=useState<FormData|null>(null);
  const aviso=useRef<HTMLDivElement>(null),modal=useRef<HTMLDialogElement>(null);
  useEffect(()=>{if(erro)aviso.current?.focus();},[erro]);
  async function enviar(fd:FormData){
    setOcupado(true);setErro('');modal.current?.close();
    try{
      if(def.acao)fd.set('acao',def.acao);def.coletar?.(fd);
      const r=await api<Registro>(def.url||url,{method:'POST',headers:{'X-CSRFToken':contexto.csrf},body:fd});
      if(def.destino)location.assign(def.destino(r));else concluido();
    }catch(e){
      if(e instanceof ErroAPI && e.status===401)expirou();
      else setErro((e instanceof Error?e.message:'Não foi possível concluir.')+(e instanceof ErroAPI?' '+Object.values(e.campos).flat().join(' '):''));
    }finally{setOcupado(false);setDados(null);}
  }
  function submeter(e:FormEvent<HTMLFormElement>){
    e.preventDefault();if(ocupado)return;const fd=new FormData(e.currentTarget);
    if(def.confirmacao){setDados(fd);modal.current?.showModal();}else enviar(fd);
  }
  return <section className="card action-card" aria-labelledby={'titulo-'+def.id}>
    <h2 id={'titulo-'+def.id}>{def.titulo}</h2>
    {erro&&<div ref={aviso} tabIndex={-1} role="alert" className="alert erro">{erro}</div>}
    <form onSubmit={submeter} encType="multipart/form-data" className="task-form">
      {def.campos.map(c=>c.tipo==='hidden'?<input key={c.nome} name={c.nome} type="hidden" value={c.valor||''}/>:<label key={c.nome}>{c.label}
        {c.tipo==='select'?<select aria-label={c.label} name={c.nome} defaultValue={c.valor||''} required={c.obrigatorio!==false}><option value="">Escolha…</option>{(c.opcoes||[]).map(o=><option key={String(o.id)} value={String(o.id)}>{texto(o.rotulo||o.nome||o.id)}</option>)}</select>:
        c.tipo==='textarea'?<textarea aria-label={c.label} name={c.nome} defaultValue={c.valor||''} required={c.obrigatorio!==false} rows={4}/>:
        c.tipo==='file'?<input aria-label={c.label} name={c.nome} type="file" required={c.obrigatorio!==false} multiple={c.multiplo} accept={c.aceita}/>:
        <input aria-label={c.label} name={c.nome} type={c.tipo||'text'} defaultValue={c.valor||''} required={c.obrigatorio!==false} inputMode={c.step==='any'?'decimal':undefined} min={c.min} step={c.step} maxLength={c.tipo==='text'||!c.tipo?1000:undefined}/>}
        {c.ajuda&&<small>{c.ajuda}</small>}
      </label>)}
      <div className="form-submit"><button className="primary" disabled={ocupado}>{ocupado?'Processando…':def.botao}</button><small>O servidor confere permissões e pendências antes de gravar.</small></div>
    </form>
    <dialog ref={modal} aria-labelledby={'confirmar-'+def.id}><h2 id={'confirmar-'+def.id}>Confirmar: {def.titulo}</h2><p>{def.confirmacao}</p><div className="actions"><button onClick={()=>{modal.current?.close();setDados(null);}}>Voltar</button><button className="primary" disabled={ocupado||!dados} onClick={()=>dados&&enviar(dados)}>Confirmar ação</button></div></dialog>
  </section>;
}

export const navegacao=[['Conferência','', 'recibos.ver'],['Importações','importacoes/','recibos.importar'],['Lotes SMED','smed/','recibos.importar'],['Alterações','alteracoes/','recibos.importar'],['Decisões e configuração','configuracao/','recibos.ver'],['Documentos da semana','documentos/','recibos.ver'],['Controle fiscal','controle-fiscal/','recibos.ver'],['Modelos','modelos/','recibos.ver'],['Trilha completa','trilha/','recibos.ver']];
export function NavegacaoRecibos({contexto}:{contexto:Contexto}){
  const [query,setQuery]=useState(''),[path,setPath]=useState('');
  useEffect(()=>{const ler=()=>{setQuery(location.search);setPath(location.pathname);};ler();window.addEventListener('coopema-contexto-recibos',ler);window.addEventListener('popstate',ler);return()=>{window.removeEventListener('coopema-contexto-recibos',ler);window.removeEventListener('popstate',ler);};},[]);
  const grupos=[['Preparar',['importacoes/','smed/','alteracoes/','configuracao/']],['Conferir',['','documentos/','controle-fiscal/']],['Emitir e acompanhar',['modelos/','trilha/']]] as const;
  return <nav className="task-nav recibos-steps" aria-label="Tarefas de Recibos">{grupos.map(([titulo,rotas],n)=><section key={titulo}><h2><span aria-hidden="true">{n+1}</span>{titulo}</h2><div>{navegacao.filter(([,r,p])=>rotas.includes(r as never)&&contexto.permissoes.includes(p)).map(([nome,r])=><a key={r} href={'/app/recibos/'+r+query} aria-current={path==='/app/recibos/'+r?'page':undefined}>{r===''?'Conferência por data':nome}</a>)}</div></section>)}</nav>;

}
