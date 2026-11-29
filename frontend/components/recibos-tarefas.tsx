'use client';
import {FormEvent,useEffect,useRef,useState} from 'react';
import {api,Contexto,ErroAPI} from '../lib/contracts';
import {acoesRecibos} from '../lib/recibos-acoes';
import {FormAcao,lista,Registro,registro,Tabela,texto,Valor} from './recibos-comum';

const nomes:Record<string,string>={importacoes:'Importações e fontes',smed:'Lotes originais da SMED',alteracoes:'Determinações e alterações',configuracao:'Decisões e configuração',documentos:'Empenhos e NFs da semana',entregas:'Entrega: fonte e ajustes','documentos-emitidos':'Documento emitido',trilha:'Trilha completa',modelos:'Modelos e publicação','controle-fiscal':'Controle fiscal e regularização'};
type Local={recurso:string;id?:string;query:string};

export default function TarefasRecibos({contexto,expirou}:{contexto:Contexto;expirou:()=>void}){
  const [local,setLocal]=useState<Local|null>(null),[dados,setDados]=useState<Registro|null>(null);
  const [query,setQuery]=useState(''),[erro,setErro]=useState(''),[mensagem,setMensagem]=useState(''),[epoch,setEpoch]=useState(0);
  const alerta=useRef<HTMLDivElement>(null);
  useEffect(()=>{const ler=()=>{setQuery(location.search);const parts=location.pathname.replace('/app/recibos/','').split('/').filter(Boolean);setLocal({recurso:parts[0],id:parts[1],query:location.search});};ler();window.addEventListener('popstate',ler);return()=>window.removeEventListener('popstate',ler);},[]);
  useEffect(()=>{
    if(!local)return;if(!nomes[local.recurso]){setErro('Tarefa não encontrada. Volte à conferência de Recibos.');return;}
    const abort=new AbortController();setDados(null);setErro('');
    api<Registro>('/api/v1/recibos/'+local.recurso+'/'+(local.id?local.id+'/':'')+local.query,{signal:abort.signal}).then(d=>{
      setDados(d);const q=new URLSearchParams(local.query),c=registro(d.contexto);q.set('rede',String(registro(c.rede).codigo));q.set('data',String(c.data));const normal='?'+q;
      setQuery(normal);history.replaceState(null,'',location.pathname+normal);window.dispatchEvent(new Event('coopema-contexto-recibos'));
    }).catch(e=>{if(abort.signal.aborted)return;if(e instanceof ErroAPI&&e.status===401)expirou();else setErro((e instanceof Error?e.message:'Não foi possível abrir a tarefa.')+(e instanceof ErroAPI?' '+Object.values(e.campos).flat().join(' '):''));});
    return()=>abort.abort();
    // Authentication is rechecked by the parent on every account/session change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  },[local,epoch]);
  useEffect(()=>{if(erro)alerta.current?.focus();},[erro]);
  // Leitura do documento pelo assistente: atualiza sozinha (sem piscar) até as propostas chegarem.
  const leitura=String(registro(dados?.alteracao).leitura||'');
  const lendo=!!local&&local.recurso==='alteracoes'&&!!local.id&&(leitura.startsWith('Lendo')||leitura.startsWith('Na fila'));
  useEffect(()=>{
    if(!lendo||!local)return;
    const url='/api/v1/recibos/'+local.recurso+'/'+local.id+'/'+local.query;
    // Só a situação, as propostas e o histórico mudam; opções e formulários continuam os mesmos objetos (nada é
    // remontado: o que a pessoa está digitando fica).
    const t=setInterval(()=>{api<Registro>(url).then(d=>setDados(atual=>atual?{...atual,alteracao:d.alteracao,itens:d.itens,historico:d.historico}:d)).catch(e=>{if(e instanceof ErroAPI&&e.status===401)expirou();});},5000);
    return()=>clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  },[lendo,local]);
  if(!local)return <p role="status">Abrindo tarefa…</p>;
  const recurso=local.recurso,id=local.id;
  const href=(t:string,r?:Registro)=>{
    const q=new URLSearchParams(query);if(typeof r?.data==='string')q.set('data',r.data);
    return '/app/recibos/'+t+(t.endsWith('/')?'':'/')+'?'+q;
  };
  const anexo=(tipo:string,id:unknown)=>'/api/v1/recibos/anexos/'+tipo+'/'+id+'/'+query;
  const documento=(r:Registro)=><a href={href('documentos-emitidos/'+r.id,r)}>Abrir nº {String(r.numero)}</a>;
  function consultar(e:FormEvent<HTMLFormElement>){
    e.preventDefault();const f=new FormData(e.currentTarget),q=new URLSearchParams(query);
    if(q.get('rede')!==f.get('rede'))for(const k of ['modalidade','escola','rota','entrega','estado','pagina'])q.delete(k);
    q.set('rede',String(f.get('rede')));q.set('data',String(f.get('data')));
    if(recurso==='controle-fiscal')q.set('busca_nf',String(f.get('busca_nf')||''));
    const v='?'+q;history.pushState(null,'',location.pathname+v);setLocal({...local!,query:v});setMensagem('');
  }
  const concluiu=()=>{setMensagem('Ação registrada. Confira abaixo o estado e as pendências atualizados.');setEpoch(v=>v+1);};
  const preparar = !id && ['importacoes', 'smed', 'alteracoes'].includes(recurso);
  const disponiveis = dados ? acoesRecibos(recurso, id, dados, contexto.permissoes, query) : [];
  const operacoes = disponiveis.length > 0 && <section className="task-section">
    <h2>{preparar ? 'Receber fontes' : 'Ações disponíveis para seu perfil'}</h2>
    {disponiveis.map((def, i) => <details key={def.id + '-' + epoch} className="task-operation" open={preparar && i === 0}>
      <summary>{def.titulo}</summary>
      <FormAcao def={def} contexto={contexto} url={'/api/v1/recibos/' + recurso + '/' + (id ? id + '/' : '') + query} concluido={concluiu} expirou={expirou}/>
    </details>)}
  </section>;
  return <section className="recibos-tarefas">
    <div className="page-heading"><div><span className="eyebrow">Recibos de entrega / {nomes[recurso]||'Tarefa'}</span><h1>{nomes[recurso]||'Tarefa não encontrada'}</h1><p className="lead">Programação, documentos e decisões com origem e responsável.</p></div><a className="button" href={'/app/recibos/'+(query||local.query)}>Voltar à conferência</a></div>
    {erro&&<div className="alert erro" role="alert" tabIndex={-1} ref={alerta}>{erro}<button onClick={()=>setEpoch(v=>v+1)}>Tentar novamente</button></div>}
    {mensagem&&<div className="alert success" role="status">{mensagem}</div>}
    {!dados&&!erro&&<p className="card" role="status">Lendo fontes e verificando permissões…</p>}
    {dados&&<>
      <form className="card context-filter" onSubmit={consultar} key={query}>
        <label>Rede<select aria-label="Rede" name="rede" defaultValue={String(registro(registro(dados.contexto).rede).codigo)}>{lista(dados.redes).map(r=><option key={String(r.codigo)} value={String(r.codigo)}>{texto(r.nome)}</option>)}</select></label>
        <label>Data da entrega<input type="date" name="data" required defaultValue={String(registro(dados.contexto).data)}/></label>
        {recurso==='controle-fiscal'&&<label>Buscar NF por número ou chave<input name="busca_nf" defaultValue={new URLSearchParams(query).get('busca_nf')||''}/></label>}
        <button>Consultar contexto</button>
      </form>
      {preparar && operacoes}
      {recurso==='importacoes'&&!id&&<><p>Recebimento síncrono. O arquivo original é preservado; aplicar é uma decisão separada.</p><Tabela rows={lista(dados.importacoes)} nome="Histórico de recebimentos" colunas={['nome_original','tipo','status','semana','revisao','criada_por_nome','criada_em']} acoes={r=><><a href={href('importacoes/'+r.id,r)}>Conferir arquivo</a><a href={anexo('importacao',r.id)}>Baixar original</a></>}/></>}
      {recurso==='importacoes'&&id&&<>
        <section className="card"><h2>{texto(registro(dados.importacao).nome_original)}</h2><Valor value={dados.importacao}/><a href={anexo('importacao',id)}>Baixar planilha original</a></section>
        {!!dados.erro&&<div className="alert warning" role="status">Erro na leitura: {texto(dados.erro)}</div>}
        {registro(dados.importacao).tipo==='smed'&&<a className="button" href={href('smed/'+registro(dados.importacao).lote_id)}>Conferir no lote original</a>}
        <section className="card"><h2>Diagnóstico e diferenças da planilha</h2><Valor value={dados.plano}/></section>
        <section className="card"><h2>Histórico desta versão</h2><Valor value={dados.historico}/></section>
      </>}
      {recurso==='smed'&&!id&&<Tabela rows={lista(dados.lotes)} nome="Lotes recebidos" colunas={['competencia','descricao','status','criado_por_nome','criado_em','resumo']} acoes={r=><a href={href('smed/'+r.id)}>Conferir lote</a>}/>}
      {recurso==='smed'&&id&&<>
        <section className="card"><h2>Estado do lote</h2><Valor value={dados.lote}/></section>
        <section className="card"><h2>Pendências, conflitos e avisos</h2><Valor value={{pendencias:registro(dados.plano).pendencias,conflitos:registro(dados.plano).conflitos,avisos:registro(dados.plano).avisos,contagem:registro(dados.plano).contagem}}/></section>
        {lista(registro(dados.plano).arquivos).map((a,k)=><section className="card task-section" key={k}><h2>{texto(registro(a.importacao).nome_original)}</h2><div className="actions"><a href={href('importacoes/'+registro(a.importacao).id)}>Versão e histórico</a><a href={anexo('importacao',registro(a.importacao).id)}>Baixar original</a></div><Valor value={a}/></section>)}
        <section className="card"><h2>Comparação entre versões</h2><Valor value={dados.revisoes}/></section>
        <Tabela rows={lista(registro(dados.plano).diferencas)} nome="Programação consolidada: antes e depois" colunas={['data','escola','modalidade','produto','antes','depois','situacao','arquivo','celula']}/>
        <section className="card"><h2>Correspondências ainda pendentes</h2><Valor value={{escolas:registro(dados.plano).nao_identificadas,produtos:registro(dados.plano).produtos_faltando}}/></section>
      </>}
      {recurso==='alteracoes'&&!id&&<Tabela rows={lista(dados.alteracoes)} nome="Documentos de determinação" colunas={['data','nome_original','fonte','criada_por_nome','criada_em']} acoes={r=><><a href={href('alteracoes/'+r.id,r)}>Revisar determinações</a><a href={anexo('alteracao',r.id)}>Baixar documento</a></>}/>}
      {recurso==='alteracoes'&&id&&leitura&&<p className={'alert '+(lendo?'warning':'success')} role="status" aria-live="polite">{lendo?'⏳ ':'✍️ '}{leitura}{lendo?' A tela se atualiza sozinha.':''}</p>}
      {recurso==='alteracoes'&&id&&<><section className="card"><h2>Documento da SMED</h2><Valor value={dados.alteracao}/><a href={anexo('alteracao',id)}>Baixar determinação original</a></section><Tabela rows={lista(dados.itens)} nome="Propostas, valores e decisões"/><section className="card"><h2>Histórico do documento</h2><Valor value={dados.historico}/></section></>}
      {recurso==='configuracao'&&<>
        <section className="card"><h2>Decisões que dependem da fonte</h2><p>Uma sugestão não cria vínculo automaticamente. A gestão informa a decisão e sua fonte; o servidor registra o responsável.</p><Valor value={{grupos_sem_modalidade:dados.grupos,precos_faltando:dados.sem_preco,unidades_faltando:dados.sem_unidade,rotas_a_conferir:dados.rotas}}/></section>
        <Tabela rows={lista(dados.modalidades)} nome="Modalidades e programas" colunas={['nome','coluna_recibo','rotulos_planilha','programa_entrega_id']}/>
        <Tabela rows={lista(dados.precos)} nome="Preços e equivalências"/>
        <Tabela rows={lista(dados.vinculos)} nome="Vínculos de escola e modalidade"/>
      </>}
      {recurso==='documentos'&&<>
        <p>Registrar número/empenho é diferente de comprovar identidade, assinatura, vínculo e situação. As pendências fiscais precisam de sua fonte oficial.</p>
        {lista(dados.linhas).map((l,k)=><section className="card task-section" key={k}><h2>{texto(l.modalidade)}</h2><Valor value={l}/><a href={href('controle-fiscal')}>Abrir vínculo e evidências fiscais</a></section>)}
        {!lista(dados.linhas).length&&<p className="card">Não há modalidades com entrega nesta data. Confira a programação antes de registrar documentos.</p>}
      </>}
      {recurso==='entregas'&&id&&<>
        <section className="card"><h2>Entrega e contexto</h2><Valor value={dados.entrega}/></section>
        <Tabela rows={lista(dados.itens).map(r=>({...registro(r.item),produto:r.produto,historico:r.historico}))} nome="Produtos, fontes e histórico do ajuste" colunas={['produto','quantidade_original','quantidade','unidade_fonte','fonte','motivo','historico']}/>
        <Tabela rows={lista(dados.recibos)} nome="Documentos desta entrega" colunas={['numero','status','data','hash','motivo_anulacao']} acoes={documento}/>
        <section className="card"><h2>Histórico completo da entrega</h2><Valor value={dados.historico}/></section>
      </>}
      {recurso==='documentos-emitidos'&&id&&<>
        <section className="card"><h2>Recibo nº {String(registro(dados.recibo).numero)}</h2><Valor value={{documento:dados.recibo,integridade:dados.integridade}}/>
          {registro(dados.recibo).status==='emitido'&&<a className="button" target="_blank" rel="noopener" href={'/api/v1/recibos/'+id+'/pdf/'+query}>Reimprimir documento salvo</a>}
        </section><section className="card"><h2>Dados preservados da emissão</h2><Valor value={dados.snapshot}/></section><section className="card"><h2>Histórico do documento</h2><Valor value={dados.historico}/></section>
      </>}
      {recurso==='modelos'&&<>
        <p>O Django mantém o desenho das três vias A4. A gestão visualiza as versões; configurar e publicar exige o papel autorizado. Prévia de rascunho não vale como recibo.</p>
        {lista(dados.modelos).map((r,k)=><section className="card task-section" key={k}><h2>{texto(r.modelo)}</h2><Valor value={r}/><a className="button" target="_blank" rel="noopener" href={'/api/v1/recibos/previa.pdf'+query+'&modelo='+registro(r.modelo).id}>Abrir prévia desta versão</a></section>)}
      </>}
      {recurso==='trilha'&&<><a className="button" href={'/api/v1/recibos/trilha/'+query+'&formato=csv'}>Exportar trilha CSV</a><Tabela rows={lista(dados.linhas)} nome="Origem até documento emitido" colunas={Array.isArray(dados.colunas)?dados.colunas.map(v=>String((v as unknown[])[0])):undefined}/></>}
      {recurso==='controle-fiscal'&&<>
        <div className="alert warning"><strong>Alcance da consulta: {texto(dados.ambiente_consulta)}.</strong> O caso real elegível, a confiança independente e os 15 minutos propostos continuam em aceites próprios. Esta tela não aprova tributos nem reescreve recibos.</div>
        <Tabela rows={lista(dados.notas)} nome="Notas e alcance da comprovação" colunas={['numero','chave','serie','ambiente','status','programa','empenho_numero','valor_total_centavos','cadastro_documental','ultima_captura','problemas','itens']}/>
        <Tabela rows={lista(dados.documentos)} nome="Documentos semanais vinculáveis"/>
        <Tabela rows={lista(dados.referencias)} nome="Referências por Nota e chave" acoes={r=><a href={anexo('referencia',r.id)}>Baixar fonte do vínculo</a>}/>
        <Tabela rows={lista(dados.ajustes)} nome="Ajustes documentais de metadados" acoes={r=><a href={anexo('ajuste',r.id)}>Baixar fonte do ajuste</a>}/>
        <Tabela rows={lista(dados.recibos)} nome="Recibos e linhas originais" colunas={['numero','data','status','linhas_snapshot']} acoes={documento}/>
        <Tabela rows={lista(dados.programacoes)} nome="Consulta inicial e acompanhamento 7/30"/>
        <Tabela rows={lista(dados.pendencias)} nome="Pendências fiscais atuais"/>
        {lista(dados.casos).map((r,k)=><section className="card task-section" key={k}><h2>Regularização #{String(registro(r.caso).id)} · {texto(registro(r.caso).estado)}</h2><Valor value={r}/><div className="actions"><a href={anexo('regularizacao',registro(r.caso).id)}>Baixar fonte</a><a target="_blank" rel="noopener" href={'/api/v1/recibos/controle-fiscal/'+registro(r.caso).id+'/demonstrativo.pdf'+query}>Demonstrativo complementar PDF</a></div></section>)}
      </>}
      {!preparar && operacoes}
    </>}
  </section>;
}
