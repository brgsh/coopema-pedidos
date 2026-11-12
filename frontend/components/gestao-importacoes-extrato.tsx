'use client';

import {useEffect, useRef, useState} from 'react';
import {api, Contexto, ErroAPI} from '../lib/contracts';
import {lista, registro, Registro, texto} from './recibos-comum';
import DesconciliarExtrato from './desconciliar-extrato';
import EditarLinhaExtrato from './editar-linha-extrato';

const P = '/api/v1/financeiro/importacoes/';
const moeda = (v: unknown) => new Intl.NumberFormat('pt-BR', {style: 'currency', currency: 'BRL'}).format(Number(v));

export default function GestaoImportacoesExtrato({ctx, expirou}: {ctx: Contexto; expirou: () => void}) {
  const [listaLotes, setListaLotes] = useState<Registro>();
  const [paginaLotes, setPaginaLotes] = useState(1);
  const [escopo, setEscopo] = useState('');
  const [pagina, setPagina] = useState(1);
  const [dados, setDados] = useState<Registro>();
  const [selecionadas, setSelecionadas] = useState<number[]>([]);
  const [plano, setPlano] = useState<Registro>();
  const [somenteElegiveis, setSomenteElegiveis] = useState(false);
  const [erro, setErro] = useState('');
  const [mensagem, setMensagem] = useState('');
  const [ocupado, setOcupado] = useState(false);
  const [epoch, setEpoch] = useState(0);
  const [historico, setHistorico] = useState<string>();
  const dialogo = useRef<HTMLDialogElement>(null);
  const editar = ctx.permissoes.includes('financeiro.editar');
  function falha(e: unknown) {
    if (e instanceof ErroAPI && e.status === 401) expirou();
    else setErro((e instanceof Error ? e.message : 'Não foi possível concluir.') + (e instanceof ErroAPI ? ' ' + Object.values(e.campos).flat().join(' ') : ''));
  }
  useEffect(() => {
    const a = new AbortController();
    api<Registro>(P + '?pagina=' + paginaLotes, {signal: a.signal}).then(setListaLotes).catch(e => {if (!a.signal.aborted) falha(e);});
    return () => a.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [paginaLotes, epoch]);
  useEffect(() => {
    if (!escopo) return;
    const a = new AbortController();
    api<Registro>(P + 'linhas/?' + escopo + '&pagina=' + pagina, {signal: a.signal}).then(setDados).catch(e => {if (!a.signal.aborted) falha(e);});
    return () => a.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [escopo, pagina, epoch]);
  function abrir(valor: string) {
    setEscopo(valor); setPagina(1); setSelecionadas([]); setDados(undefined); setPlano(undefined); setHistorico(undefined); setErro('');
  }
  async function conferir(todas: boolean) {
    if (ocupado) return;
    setOcupado(true); setErro(''); setPlano(undefined); setSomenteElegiveis(false);
    try {
      const r = await api<Registro>(P + 'prever/?' + escopo, {
        method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRFToken': ctx.csrf},
        body: JSON.stringify({modo: todas ? 'todas' : 'selecionadas', linhas: selecionadas}),
      });
      setPlano(r); dialogo.current?.showModal();
    } catch (e) { falha(e); } finally { setOcupado(false); }
  }
  async function excluir() {
    if (ocupado || !plano) return;
    setOcupado(true); setErro('');
    try {
      const r = await api<Registro>(P + 'excluir/', {
        method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRFToken': ctx.csrf},
        body: JSON.stringify({token: plano.token, somente_elegiveis: somenteElegiveis}),
      });
      setMensagem(texto(r.quantidade) + ' linhas retiradas da importação.');
      dialogo.current?.close(); setPlano(undefined); setSelecionadas([]); setDados(undefined); setEpoch(v => v + 1);
    } catch (e) { falha(e); } finally { setOcupado(false); }
  }
  return <section className="fin-card imp-gestao" aria-label="Importações do extrato">
    <header><h2>Importações</h2><a href="/app/financeiro/extrato/">Voltar aos movimentos</a></header>
    {mensagem && <p role="status">{mensagem}</p>}
    {erro && !plano && <p role="alert">{erro}</p>}
    {!listaLotes && <p role="status">Consultando importações…</p>}
    {listaLotes && <>
      <div className="fin-tabela"><table><caption className="sr-only">Lotes importados</caption>
        <thead><tr>{['Conta e arquivo', 'Período', 'Importação', 'Situações', 'Ação'].map(t => <th scope="col" key={t}>{t}</th>)}</tr></thead>
        <tbody>{lista(listaLotes.lotes).map(l => <tr key={String(l.id)}>
          <th scope="row"><strong>{texto(l.conta)}</strong><small>{texto(l.arquivo)}</small><small>{texto(l.id)}</small></th>
          <td data-label="Período">{texto(l.inicio)} – {texto(l.fim)}</td>
          <td data-label="Importação">{texto(l.confirmado_em || l.criado_em)}<small>{texto(l.estado)}</small></td>
          <td data-label="Situações">{Object.entries(registro(l.contagens)).map(([k,v]) => <small key={k}>{k} · {texto(v)}</small>)}
            {Number(l.referencias_outros_lotes) > 0 && <small>{texto(l.referencias_outros_lotes)} correspondências de outros lotes</small>}</td>
          <td data-label="Ação"><button onClick={() => abrir('lote=' + l.id)}>Abrir importação<span className="sr-only"> {texto(l.arquivo)} {texto(l.id)}</span></button></td>
        </tr>)}</tbody>
      </table></div>
      <nav className="pagination" aria-label="Páginas de importações"><button disabled={paginaLotes === 1} onClick={() => setPaginaLotes(p => p - 1)}>Anteriores</button>
        <span>Página {paginaLotes}</span><button disabled={paginaLotes * 30 >= Number(listaLotes.total)} onClick={() => setPaginaLotes(p => p + 1)}>Próximas</button></nav>
      {lista(listaLotes.legadas).map(c => <button key={String(c.id)} onClick={() => abrir('conta=' + c.id)}>Linhas anteriores sem lote · {texto(c.nome)}</button>)}
    </>}
    {escopo && !dados && <p role="status">Consultando linhas da importação…</p>}
    {dados && <section aria-label="Linhas da importação" className="imp-revisar">
      <h3>{texto(registro(dados.lote).arquivo || 'Linhas anteriores sem lote identificado')}</h3>
      <p>{texto(dados.conta)} · {texto(dados.total)} registros · {selecionadas.length} linhas selecionadas entre as páginas</p>
      {editar && <div className="fin-acoes">
        <button disabled={ocupado} onClick={() => conferir(true)}>Excluir importação inteira</button>
        <button disabled={ocupado || !selecionadas.length} onClick={() => conferir(false)}>Excluir linhas selecionadas ({selecionadas.length})</button>
      </div>}
      <div className="fin-tabela"><table><caption className="sr-only">Seleção de linhas da importação</caption><thead><tr>
        {['Selecionar', 'Linha', 'Valor', 'Situação e dependência', 'Ações'].map(t => <th scope="col" key={t}>{t}</th>)}</tr></thead>
        <tbody>{lista(dados.linhas).map(l => <tr key={String(l.id)}>
          <td data-label="Selecionar">{editar && !l.excluida_em && <input type="checkbox" aria-label={'Selecionar linha ' + l.id}
            checked={selecionadas.includes(Number(l.id))} onChange={e => setSelecionadas(v => e.target.checked ? [...v,Number(l.id)] : v.filter(i => i !== Number(l.id)))}/>}</td>
          <th scope="row">{texto(l.data)}<small>Linha {texto(l.id)} · {texto(l.descricao)}</small></th>
          <td data-label="Valor">{moeda(l.valor)}</td><td data-label="Situação e dependência">{texto(l.situacao)}
            {Boolean(l.dependencia) && <small>Lançamento {texto(registro(l.dependencia).movimento)} · baixa {texto(registro(l.dependencia).baixa)} · {texto(registro(l.dependencia).descricao)}</small>}</td>
          <td data-label="Ações">{editar && registro(l.dependencia).pode_desconciliar === true && <DesconciliarExtrato id={String(l.id)} ctx={ctx} expirou={expirou} concluiu={() => {setPlano(undefined);setDados(undefined);setEpoch(v => v + 1);}}/>}
            <button onClick={() => setHistorico(String(l.id))}>Histórico<span className="sr-only"> da linha {texto(l.id)}</span></button></td>
        </tr>)}</tbody></table></div>
      <nav className="pagination" aria-label="Páginas de linhas"><button disabled={pagina === 1} onClick={() => {setDados(undefined);setPagina(p => p - 1);}}>Anterior</button>
        <span>Página {pagina}</span><button disabled={pagina * 50 >= Number(dados.total)} onClick={() => {setDados(undefined);setPagina(p => p + 1);}}>Próxima</button></nav>
      {historico && <EditarLinhaExtrato id={historico} modo="historico" ctx={ctx} expirou={expirou} atualizou={() => setEpoch(v => v + 1)}/>}
      <details className="fin-recolhivel"><summary>Histórico de exclusões da importação</summary><ol>{lista(dados.historico).map(h => <li key={String(h.id)}>{texto(h.quando)} · {texto(h.operador)} · linhas {(h.retiradas as number[]).join(', ')}</li>)}</ol></details>
    </section>}
    <dialog ref={dialogo} aria-label="Conferência da exclusão">
      <h2>Conferir exclusão da importação</h2>
      {plano && <>
        <p>{texto(plano.conta)} · {texto(plano.arquivo)}</p>
        <p>{texto(plano.quantidade)} linhas selecionadas · {Array.isArray(plano.elegiveis) ? plano.elegiveis.length : 0} elegíveis · {lista(plano.bloqueadas).length} com dependência</p>
        <p>Entradas {moeda(plano.entradas)} · Saídas {moeda(plano.saidas)}</p>
        <p>A exclusão retira as linhas elegíveis da fila e dos totais do extrato. A origem e o histórico ficam disponíveis.</p>
        {lista(plano.bloqueadas).length > 0 && <>
          <ul>{lista(plano.bloqueadas).map(l => <li key={String(l.id)}>Linha {texto(l.id)} · {texto(l.descricao)} · lançamento {texto(registro(l.dependencia).movimento)} · {texto(registro(l.dependencia).efeito)}</li>)}</ul>
          <label className="pedido-check"><input type="checkbox" checked={somenteElegiveis} onChange={e => setSomenteElegiveis(e.target.checked)}/>
            Confirmo excluir somente as {Array.isArray(plano.elegiveis) ? plano.elegiveis.length : 0} linhas elegíveis</label>
        </>}
        {erro && <p role="alert">{erro}</p>}
        <div className="fin-acoes"><button disabled={ocupado} onClick={() => {dialogo.current?.close();setPlano(undefined);}}>Voltar</button>
          <button className="primary" onClick={excluir} disabled={ocupado || !(plano.elegiveis as number[]).length || (lista(plano.bloqueadas).length > 0 && !somenteElegiveis)}>Confirmar exclusão de {(plano.elegiveis as number[]).length} linhas</button></div>
      </>}
    </dialog>
  </section>;
}
