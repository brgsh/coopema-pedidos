'use client';
import { FormEvent, useEffect, useRef, useState } from 'react';
import { api, Conferencia, Contexto, dinheiro, ErroAPI, Item } from '../lib/contracts';

const nomes = {pronto: 'Pronto para conferência', pendente: 'Com pendência', emitido: 'Emitido'};
const iniciais = {rede: '', data: '', modalidade: '', rota: '', escola: '', estado: '', pagina: '1'};
type Filtros = typeof iniciais;
export default function Recibos({ contexto, sessaoExpirada }: {contexto: Contexto; sessaoExpirada: ()=>void}) {
  const [filtros, setFiltros] = useState<Filtros|null>(null);
  const [dados, setDados] = useState<Conferencia|null>(null);
  const [erro, setErro] = useState('');
  const [esperando, setEsperando] = useState(false);
  const [selecao, setSelecao] = useState<number[]>([]);
  const [revisao, setRevisao] = useState(false);
  const [variante, setVariante] = useState(false);
  const [resultado, setResultado] = useState('');
  const [enviando, setEnviando] = useState(false);
  const [recarregar, setRecarregar] = useState(0);
  const dialogo = useRef<HTMLDialogElement>(null);
  const alerta = useRef<HTMLDivElement>(null);
  const podeEmitir = contexto.permissoes.includes('recibos.emitir');
  const consulta = (f: Filtros) => new URLSearchParams(Object.entries(f).filter(([,v])=>!!v)).toString();
  useEffect(()=>{
    const ler = () => {const q = new URLSearchParams(location.search); setFiltros(Object.fromEntries(Object.entries(iniciais).map(([k,v])=>[k,q.get(k)||v])) as Filtros);};
    ler(); window.addEventListener('popstate',ler); return ()=>window.removeEventListener('popstate',ler);
  }, []);
  useEffect(()=>{
    if (!filtros) return;
    const abort = new AbortController();
    setEsperando(true);setErro('');setDados(null);setSelecao([]);setRevisao(false);
    api<Conferencia>('/api/v1/recibos/?'+consulta(filtros), {signal:abort.signal})
      .then(d=>{setDados(d); const q = consulta({...filtros,rede:d.rede.codigo,data:d.data});history.replaceState(null,'','/app/recibos/?'+q);contextoMudou();})
      .catch(e=>{if(abort.signal.aborted)return;if(e instanceof ErroAPI&&e.status===401)sessaoExpirada();else setErro(e instanceof Error?e.message:'Não foi possível consultar.');})
      .finally(()=>{if(!abort.signal.aborted)setEsperando(false);});
    return ()=>abort.abort();
    // Session changes unmount this entire component.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filtros, recarregar]);
  useEffect(()=>{if(erro)alerta.current?.focus();},[erro]);
  function aplicar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();setResultado('');const f=Object.fromEntries(new FormData(e.currentTarget)) as Filtros;
    const novo={...iniciais,...f,pagina:'1'};history.pushState(null,'','?'+consulta(novo));contextoMudou();setFiltros(novo);
  }
  function mudarPagina(pagina: number) {if(filtros){const f={...filtros,pagina:String(pagina)};history.pushState(null,'','?'+consulta(f));contextoMudou();setFiltros(f);}}
  function baseParams() {return new URLSearchParams({rede:dados!.rede.codigo,data:dados!.data});}
  function urlPdf(item: Item) {
    const q = baseParams();
    if (item.recibo) return '/api/v1/recibos/'+item.recibo.id+'/pdf/?'+q;
    q.set('entrega',String(item.id));return '/api/v1/recibos/previa.pdf?'+q;
  }
  function antiga(caminho: string) {
    const troca:Record<string,string>={'/recibos/documentos/':'/app/recibos/documentos/','/recibos/configuracao/':'/app/recibos/configuracao/','/recibos/importar/':'/app/recibos/importacoes/'};
    const novo=troca[caminho] || caminho.replace('/recibos/entrega/','/app/recibos/entregas/');
    return novo+'?'+new URLSearchParams({...Object.fromEntries(new URLSearchParams(consulta(filtros||iniciais))),rede:dados!.rede.codigo,data:dados!.data});
  }
  function contextoMudou(){window.dispatchEvent(new Event('coopema-contexto-recibos'));}
  async function emitir() {
    if(!dados||!selecao.length||!revisao||enviando)return;
    setEnviando(true);setErro('');
    try {
      const r=await api<{emitidos:{id:number;numero:number}[];pendentes:{entrega:number;motivo:string}[]}>('/api/v1/recibos/emitir/?'+baseParams(),{
        method:'POST',headers:{'Content-Type':'application/json','X-CSRFToken':contexto.csrf},
        body:JSON.stringify({entregas:selecao,aceitar_variante_longa:variante}),
      });
      dialogo.current?.close();setResultado(`${r.emitidos.length} recibo(s) emitido(s)${r.emitidos.length?': '+r.emitidos.map(i=>'nº '+i.numero).join(', '):''}. ${r.pendentes.map(i=>i.motivo).join(' ')}`);setRecarregar(v=>v+1);
    } catch(e) {
      dialogo.current?.close();
      if(e instanceof ErroAPI&&e.status===401)sessaoExpirada();
      else setErro((e instanceof Error?e.message:'Não foi possível emitir.')+(e instanceof ErroAPI?' '+Object.values(e.campos).flat().join(' '):''));
    } finally {setEnviando(false);}
  }
  return <>
    <div className="page-heading"><div><span className="eyebrow">Operação / Recibos de entrega</span><h1>Conferência de recibos</h1><p className="lead">Da programação à entrega, com cada pendência à vista.</p></div>
      {dados && <a className="button secondary" href={antiga('/legado/recibos/')}>Abrir interface atual ↗</a>}
    </div>
    {erro && <div className="alert erro" role="alert" ref={alerta} tabIndex={-1}>{erro}<div><button onClick={()=>setRecarregar(v=>v+1)}>Tentar novamente</button> <button onClick={()=>setFiltros({...iniciais})}>Limpar filtros</button></div></div>}
    {resultado && <div className="alert success" role="status">{resultado}</div>}
    {esperando && <p className="card" role="status">Consultando programação e documentos…</p>}
    {dados && <>
      <form className="card filters" onSubmit={aplicar} key={consulta(filtros||iniciais)+'-'+dados.rede.codigo}>
        <label className="wide">Rede<select aria-label="Rede" name="rede" defaultValue={dados.rede.codigo} onChange={e=>{const f=e.currentTarget.form!;for(const k of ['modalidade','rota','escola'])(f.elements.namedItem(k) as HTMLSelectElement).value='';}}>{dados.opcoes.redes.map(r=><option key={r.codigo} value={r.codigo}>{r.nome}</option>)}</select></label>
        <label>Data da entrega<input type="date" name="data" defaultValue={dados.data} required /></label>
        <label>Modalidade<select aria-label="Modalidade" name="modalidade" defaultValue={filtros?.modalidade}><option value="">Todas</option>{dados.opcoes.modalidades.map(m=><option key={m.id} value={m.id}>{m.nome}</option>)}</select></label>
        <label>Rota<select aria-label="Rota" name="rota" defaultValue={filtros?.rota}><option value="">Todas</option>{dados.opcoes.rotas.map(r=><option key={r.numero} value={r.numero}>Rota {r.numero}{r.nome?' · '+r.nome:''}</option>)}</select></label>
        <label className="wide">Escola<select aria-label="Escola" name="escola" defaultValue={filtros?.escola}><option value="">Todas</option>{dados.opcoes.escolas.map(e=><option key={e.id} value={e.id}>{e.nome}</option>)}</select></label>
        <label>Estado<select aria-label="Estado" name="estado" defaultValue={filtros?.estado}><option value="">Todos</option>{Object.entries(nomes).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
        <div className="filter-actions"><button className="primary">Consultar</button><button type="button" onClick={()=>{setResultado('');setFiltros({...iniciais,rede:dados.rede.codigo,data:dados.data});}}>Limpar filtros</button></div>
      </form>
      <section className="stats" aria-label="Resumo do resultado filtrado">
        <div className="card"><span>Entregas no resultado</span><strong>{dados.paginacao.total}</strong><small>Escola × modalidade</small></div>
        <div className="card"><span>Com pendência</span><strong className="amber">{dados.resumo_filtrado.pendente}</strong><small>Requerem conferência</small></div>
        <div className="card"><span>Prontos para conferência</span><strong>{dados.resumo_filtrado.pronto}</strong><small>O Django revalida ao emitir</small></div>
        <div className="card"><span>Já emitidos</span><strong className="green">{dados.resumo_filtrado.emitido}</strong><small>Reimpressão do documento salvo</small></div>
      </section>
      {dados.erro_modelo && <div className="alert warning"><strong>Modelo de recibo pendente.</strong> {dados.erro_modelo}</div>}
      <div className="actions"><a className="button" href={"/api/v1/recibos/imprimir/?"+new URLSearchParams({...Object.fromEntries(new URLSearchParams(consulta(filtros||iniciais))),rede:dados.rede.codigo,data:dados.data})} target="_blank" rel="noopener">Imprimir emitidos deste resultado</a></div><div className="section-heading"><div><h2>Escolas e modalidades</h2><p>Cadastro consistente e comprovação oficial são verificações distintas. A prévia permite inspeção e não vale como recibo.</p></div>
        {podeEmitir && <button className="primary" disabled={!selecao.length} onClick={()=>{setRevisao(false);setVariante(false);dialogo.current?.showModal();}}>Revisar emissão ({selecao.length})</button>}
      </div>
      {!dados.itens.length ? <section className="card empty"><span aria-hidden="true">◇</span><h2>Nenhuma entrega neste resultado</h2><p>Confira a rede, a data e os filtros. Se a programação ainda não chegou, solicite a planilha à equipe responsável.</p>{contexto.permissoes.includes('recibos.importar')&&<a href={antiga('/app/recibos/importacoes/')}>Preparar importação</a>}</section> :
      <div className="receipt-list">{dados.itens.map(item=><article className="card receipt" key={item.id}>
        <div className="receipt-header"><div>{podeEmitir&&<label className="select-row"><input type="checkbox" checked={selecao.includes(item.id)} disabled={item.estado!=='pronto'} aria-label={'Selecionar '+item.escola.nome+' '+item.modalidade.nome} onChange={e=>setSelecao(s=>e.target.checked?[...s,item.id]:s.filter(i=>i!==item.id))}/><span className="sr-only">Selecionar para emissão</span></label>}<h3>{item.escola.nome}</h3><p>{item.modalidade.nome} <span aria-hidden="true">·</span> {item.rota?'Rota '+item.rota:'Sem rota'}</p></div>
          <div className="receipt-state"><span className={'badge '+item.estado}>{item.recibo?'Emitido · nº '+item.recibo.numero:nomes[item.estado]}</span><strong>{dinheiro(item.recibo?item.recibo.total_centavos:item.total_centavos)}</strong></div>
        </div>
        <div className="receipt-meta"><span>Programa NF-e <strong>{item.programa_fiscal||'Pendente'}</strong></span><span>Empenho <strong>{item.empenhos||'Pendente'}</strong></span><span>NF da semana <strong>{item.notas||'Pendente'}</strong></span></div>
        <div className="receipt-meta"><span>Entrega <strong>{item.entrega_situacao||'Consultar origem'}</strong></span><span>Cadastro <strong>{item.conferencia.cadastro_consistente?'Consistente':'Pendente'}</strong></span><span>Comprovação documental <strong>{item.conferencia.documentacao_verificada?'Verificada':'Pendente'}</strong></span></div>
        {!!item.pendencias.length && <div className="pendency"><strong>{item.recibo?'Pendências atuais da programação — recibo salvo preservado':'O que precisa de atenção'}</strong><ul>{item.pendencias.map((p,i)=><li key={i}>{p}</li>)}</ul>
          <div className="actions">{contexto.permissoes.includes('recibos.preparar')&&<a href={antiga('/app/recibos/documentos/')}>Conferir documentos ↗</a>}{contexto.permissoes.includes('recibos.configurar')&&<a href={antiga('/app/recibos/configuracao/')}>Revisar configuração ↗</a>}</div>
        </div>}
        {!!item.avisos.length&&<div className="alert warning">{item.avisos.join(' ')}</div>}
        <div className="receipt-bottom"><details><summary>Produtos e valores</summary>{item.recibo && <p>Programação atual da entrega. A reimpressão utiliza os dados preservados na emissão, mesmo que a programação tenha mudado.</p>}<div className="table-scroll"><table><caption className="sr-only">Itens da entrega à {item.escola.nome}</caption><thead><tr><th scope="col">Produto</th><th scope="col">Quantidade</th><th scope="col">Unidade</th><th scope="col">Preço</th><th scope="col">Total</th></tr></thead><tbody>{item.itens.filter(i=>i.quantidade!==null).map((i,n)=><tr key={n}><th scope="row">{i.produto}</th><td>{i.quantidade?.replace('.',',')}</td><td>{i.unidade}</td><td>{dinheiro(i.preco_centavos)}</td><td>{dinheiro(i.total_centavos)}</td></tr>)}</tbody></table></div>{item.recibo&&<p className="hash">Documento salvo · SHA-256 {item.recibo.hash}</p>}</details>
          <div className="actions">{item.recibo&&<a href={antiga('/app/recibos/documentos-emitidos/'+item.recibo.id+'/')}>Recibo e histórico ↗</a>}<a href={antiga('/app/recibos/entregas/'+item.id+'/')}>{contexto.permissoes.includes('recibos.preparar')?'Editar entrega':'Ver entrega'} ↗</a>{(item.recibo || dados.modelo) ? <a className="button" href={urlPdf(item)} target="_blank" rel="noopener">{item.recibo?'Reimprimir recibo':'Abrir prévia'} <span className="sr-only">PDF em nova aba</span>↗</a> : <span>Prévia indisponível: modelo pendente.</span>}</div>
        </div>
        <details className="source-details"><summary>Fonte e último ajuste</summary>{item.origens.map((i,n)=><div key={n}><strong>{i.produto}</strong><p>Quantidade original: {i.quantidade_original} · Ajustada: {i.quantidade_ajustada} {i.unidade_fonte}</p><p>Fonte: {i.fonte||'Não informada'} · Valor armazenado na planilha: {i.quantidade_fonte||'Não informado'} · Multiplicador: {i.multiplicador||'Não informado'}</p><p>Motivo do último ajuste: {i.motivo||'Sem ajuste informado'}</p></div>)}<a href={antiga('/app/recibos/entregas/'+item.id+'/')}>Abrir fonte e trilha completa</a></details>
      </article>)}</div>}
      <nav className="pagination" aria-label="Páginas do resultado"><span>{dados.paginacao.total} entrega(s) · Página {dados.paginacao.pagina} de {dados.paginacao.paginas}</span><button disabled={dados.paginacao.pagina===1} onClick={()=>mudarPagina(dados.paginacao.pagina-1)}>Anterior</button><button disabled={dados.paginacao.pagina===dados.paginacao.paginas} onClick={()=>mudarPagina(dados.paginacao.pagina+1)}>Próxima</button></nav>
      <p className="footnote">Na data e rede completas: {dados.canceladas_na_data} entrega(s) cancelada(s) e {dados.anulados_na_data} recibo(s) anulado(s). <a href={antiga('/legado/recibos/')}>Consultar na interface atual</a>. Estas contagens não integram o resultado filtrado.</p>
      <dialog ref={dialogo} onCancel={e=>{if(enviando)e.preventDefault();}} aria-labelledby="confirmar-titulo"><h2 id="confirmar-titulo">Conferir antes de emitir</h2><p>Você selecionou {selecao.length} entrega(s). A emissão grava os documentos e utiliza a numeração da rede. O Django confere novamente cada vínculo e documento antes de reservar números.</p><label className="check"><input type="checkbox" checked={revisao} onChange={e=>setRevisao(e.target.checked)} />Conferi as prévias e as entregas selecionadas.</label><label className="check"><input type="checkbox" checked={variante} onChange={e=>setVariante(e.target.checked)}/>Aceitar tabela longa quando as três vias não couberem em uma folha.</label><div className="actions"><button disabled={enviando} onClick={()=>dialogo.current?.close()}>Voltar à conferência</button><button className="primary" disabled={!revisao||enviando} onClick={emitir}>{enviando?'Emitindo…':'Confirmar emissão'}</button></div></dialog>
    </>}
  </>;
}
