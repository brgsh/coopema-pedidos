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

export function Tabela({rows, nome, colunas, acoes}:{rows:Registro[];nome:string;colunas?:string[];acoes?:(r:Registro)=>React.ReactNode}){
  const [pagina,setPagina]=useState(1);
  const hint=useId();
  const classe=(k:string,v:unknown)=>[k==='id'?'cell-id':'',/^\d{4}-\d{2}-\d{2}(T|$)/.test(String(v??''))?'cell-date':'',k.endsWith('centavos')&&typeof v==='number'?'cell-money':'',v&&typeof v==='object'?'cell-data':'',typeof v==='string'&&v.length>60?'cell-long':''].filter(Boolean).join(' ');
  const keys=colunas || [...new Set(rows.flatMap(r=>Object.keys(r)))];
  const paginas=Math.max(1,Math.ceil(rows.length/20));
  useEffect(()=>setPagina(1),[rows]);
  return <section className="task-section"><h2>{nome}</h2>{!rows.length?<p className="empty-small">Sem registros neste contexto.</p>:<>
    <p id={hint} className="table-help">Todos os dados estão disponíveis. Role a tabela na horizontal para consultar mais colunas.</p><div className={"table-scroll task-table"+(acoes?" has-actions":"")} tabIndex={0} role="region" aria-label={nome} aria-describedby={hint}><table role="table"><caption className="sr-only">{nome}</caption><thead><tr role="row">{keys.map(k=><th key={k} scope="col">{titulo(k)}</th>)}{acoes&&<th scope="col">Ações</th>}</tr></thead><tbody>{rows.slice((pagina-1)*20,pagina*20).map((r,i)=><tr role="row" key={String(r.id??i)}>{keys.map((k,n)=>n===0?<th key={k} className={classe(k,r[k])} scope="row" role="rowheader" data-label={titulo(k)}><Valor value={r[k]} campo={k}/></th>:<td key={k} className={classe(k,r[k])} role="cell" data-label={titulo(k)}><Valor value={r[k]} campo={k}/></td>)}{acoes&&<td role="cell" data-label="Ações"><div className="actions">{acoes(r)}</div></td>}</tr>)}</tbody></table></div>
    <nav className="pagination" aria-label={'Páginas: '+nome}><span>{rows.length} registro(s) · página {pagina} de {paginas}</span><button disabled={pagina===1} onClick={()=>setPagina(v=>v-1)}>Anterior</button><button disabled={pagina===paginas} onClick={()=>setPagina(v=>v+1)}>Próxima</button></nav>
  </>}</section>;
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
