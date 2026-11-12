'use client';

import {FormEvent, Fragment, useEffect, useRef, useState} from 'react';
import {api, Contexto, ErroAPI} from '../lib/contracts';
import {lista, registro, Registro, texto} from './recibos-comum';
import EditarLinhaExtrato from './editar-linha-extrato';
import DesconciliarExtrato from './desconciliar-extrato';

const P = '/api/v1/financeiro/importacoes/';
const moeda = (v: unknown) => new Intl.NumberFormat('pt-BR', {style: 'currency', currency: 'BRL'}).format(Number(v));
type Modo = 'classificar' | 'criar' | 'escolher';

export default function FilaExtrato({linhas, versoes, ctx, expirou, atualizou}: {
  linhas: unknown[][]; versoes: Registro; ctx: Contexto; expirou: () => void; atualizou: (m: string) => void;
}) {
  const [apoio, setApoio] = useState<Registro>();
  const [erro, setErro] = useState('');
  const [ocupado, setOcupado] = useState(false);
  const [tarefa, setTarefa] = useState<{linha: Registro; modo: Modo}>();
  const [candidatos, setCandidatos] = useState<Registro[]>([]);
  const [escolhido, setEscolhido] = useState('');
  const [categoria, setCategoria] = useState('');
  const [detalhe, setDetalhe] = useState<{id: string; modo: 'editar' | 'origem' | 'historico'}>();
  const [regras, setRegras] = useState<Registro>();
  const dialogo = useRef<HTMLDialogElement>(null);
  const focoProxima = useRef<string | undefined>(undefined);
  const editar = ctx.permissoes.includes('financeiro.editar');
  const chave = linhas.map(([l]) => {const r = registro(l); return String(r.id) + ':' + String(versoes[String(r.id)]);}).join('|');
  function falha(e: unknown) {
    if (e instanceof ErroAPI && e.status === 401) expirou();
    else setErro((e instanceof Error ? e.message : 'Não foi possível concluir.') + (e instanceof ErroAPI ? ' ' + Object.values(e.campos).flat().join(' ') : ''));
  }
  function sugestao(linha: Registro) {return registro(registro(apoio?.linhas)[String(linha.id)]);}
  useEffect(() => {
    const a = new AbortController();
    const q = new URLSearchParams();
    linhas.forEach(([l]) => q.append('linha', String(registro(l).id)));
    api<Registro>(P + 'classificacao/?' + q, {signal: a.signal}).then(setApoio).catch(e => {if (!a.signal.aborted) falha(e);});
    if (focoProxima.current) {
      document.getElementById('extrato-linha-' + focoProxima.current)?.focus({preventScroll: true});
      focoProxima.current = undefined;
    }
    return () => a.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chave]);
  async function enviar(url: string, dados: FormData) {
    return api<Registro>(url, {method: 'POST', headers: {'X-CSRFToken': ctx.csrf}, body: dados});
  }
  function concluiu(linha: Registro, mensagem: string) {
    const pos = linhas.findIndex(([l]) => registro(l).id === linha.id);
    const proxima = linhas.slice(pos + 1).find(([l]) => !registro(l).movimento_id && !registro(l).ignorada)
      || linhas.find(([l]) => registro(l).id !== linha.id && !registro(l).movimento_id && !registro(l).ignorada);
    focoProxima.current = proxima ? String(registro(proxima[0]).id) : undefined;
    dialogo.current?.close(); setTarefa(undefined); setErro(''); atualizou(mensagem);
  }
  async function vincular(linha: Registro, movimento: Registro) {
    if (ocupado) return;
    setOcupado(true); setErro('');
    const fd = new FormData();
    fd.set('movimento', String(movimento.id));
    fd.set('versao_linha', String(versoes[String(linha.id)] ?? ''));
    fd.set('versao_movimento', String(movimento.versao ?? registro(sugestao(linha).versoes_movimentos)[String(movimento.id)] ?? ''));
    try {
      await enviar('/api/v1/financeiro/extrato/' + linha.id + '/conciliar/', fd);
      concluiu(linha, 'Lançamento vinculado e baixa registrada.');
    } catch (e) {falha(e);} finally {setOcupado(false);}
  }
  function abrir(linha: Registro, sugestoes: Registro[], modo: Modo) {
    setTarefa({linha, modo}); setCandidatos(sugestoes); setEscolhido(''); setErro('');
    const categorias = lista(sugestao(linha).categorias);
    setCategoria(categorias.length === 1 ? String(categorias[0].id) : '');
    dialogo.current?.showModal();
  }
  async function buscar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); if (!tarefa || ocupado) return;
    const q = String(new FormData(e.currentTarget).get('q') || '');
    setOcupado(true); setErro('');
    try {
      const r = await api<Registro>(P + 'buscar/' + tarefa.linha.id + '/?q=' + encodeURIComponent(q));
      setCandidatos(lista(r.candidatos)); setEscolhido('');
    } catch (e) {falha(e);} finally {setOcupado(false);}
  }
  async function criar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); if (!tarefa || ocupado) return;
    setOcupado(true); setErro('');
    const fd = new FormData(e.currentTarget);
    fd.set('versao_linha', String(versoes[String(tarefa.linha.id)] ?? ''));
    try {
      await enviar('/api/v1/financeiro/extrato/' + tarefa.linha.id + '/criar/', fd);
      concluiu(tarefa.linha, 'Lançamento criado, baixado e conciliado.');
    } catch (e) {falha(e);} finally {setOcupado(false);}
  }
  async function mudarSituacao(linha: Registro) {
    if (ocupado) return;
    setOcupado(true); setErro('');
    const fd = new FormData();
    fd.set('versao_linha', String(versoes[String(linha.id)] ?? ''));
    try {
      await enviar('/api/v1/financeiro/extrato/' + linha.id + '/' + (linha.ignorada ? 'restaurar/' : 'ignorar/'), fd);
      concluiu(linha, linha.ignorada ? 'Linha devolvida à fila.' : 'Linha marcada como ignorada.');
    } catch (e) {falha(e);} finally {setOcupado(false);}
  }
  async function carregarRegras() {
    try {setRegras(await api<Registro>(P + 'regras/'));} catch (e) {falha(e);}
  }
  async function salvarRegra(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); if (ocupado) return;
    const dados = Object.fromEntries(new FormData(e.currentTarget));
    setOcupado(true); setErro('');
    try {
      setRegras(await api<Registro>(P + 'regras/', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRFToken': ctx.csrf}, body: JSON.stringify(dados)}));
      const q = new URLSearchParams();
      linhas.forEach(([l]) => q.append('linha', String(registro(l).id)));
      setApoio(await api<Registro>(P + 'classificacao/?' + q));
      atualizou('Regra de classificação registrada.');
    } catch (e) {falha(e);} finally {setOcupado(false);}
  }
  return <section className="fin-card" aria-label="Fila de conciliação">
    <header><h2>Movimentos do extrato</h2>{editar && <button onClick={carregarRegras}>Regras de classificação</button>}</header>
    {erro && !tarefa && <p role="alert">{erro}</p>}
    {!linhas.length ? <p>Nenhuma linha nesta situação.</p> : <div className="fin-tabela"><table>
      <caption className="sr-only">Movimentos do extrato e ações de conciliação</caption>
      <thead><tr>{['Data', 'Descrição', 'Valor', 'Sugestão', 'Ação', 'Mais opções'].map(t => <th scope="col" key={t}>{t}</th>)}</tr></thead>
      <tbody>{linhas.map(([l, s]) => {
        const linha = registro(l), id = String(linha.id), sugestoes = lista(s), categorias = lista(sugestao(linha).categorias);
        return <Fragment key={id}><tr id={'extrato-linha-' + id} tabIndex={-1}>
          <td data-label="Data">{texto(linha.data)}</td><th scope="row">{texto(linha.descricao)}<small>{texto(linha.conta)}</small></th>
          <td data-label="Valor">{moeda(linha.valor)}</td><td data-label="Sugestão">
            {linha.movimento_id ? <a href={'/app/financeiro/consulta/' + linha.movimento_id + '/'}>{texto(linha.movimento)}</a>
              : linha.ignorada ? 'Linha ignorada' : sugestoes.length === 1 ? <><strong>{texto(sugestoes[0].descricao)}</strong><small>{texto(sugestoes[0].vencimento || sugestoes[0].data)} · {moeda(sugestoes[0].valor)} · mesmo valor e sentido, conta compatível</small></>
              : sugestoes.length > 1 ? <>{sugestoes.length} lançamentos plausíveis{ sugestoes.slice(0, 3).map(m => <small key={String(m.id)}>{texto(m.descricao)} · {texto(m.vencimento || m.data)} · {moeda(m.valor)}</small>)}</>
              : categorias.length ? <>{categorias.map(c => <strong key={String(c.id)}>{texto(c.nome)}</strong>)}<small>{texto(sugestao(linha).explicacao)}</small></>
              : 'Categoria a definir'}
          </td><td data-label="Ação">
            {linha.movimento_id ? <a className="button" href={'/app/financeiro/consulta/' + linha.movimento_id + '/'}>Ver vínculo</a>
              : editar && !linha.ignorada ? <button className="primary" disabled={ocupado || !apoio} onClick={() => {
                if (sugestoes.length === 1) vincular(linha, sugestoes[0]);
                else abrir(linha, sugestoes, sugestoes.length > 1 ? 'escolher' : categorias.length === 1 ? 'criar' : 'classificar');
              }}>{sugestoes.length === 1 ? 'Vincular' : sugestoes.length > 1 ? 'Escolher lançamento' : categorias.length === 1 ? 'Criar e conciliar' : 'Classificar'}<span className="sr-only"> linha {id}</span></button> : null}
          </td><td data-label="Mais opções"><details><summary>Mais opções<span className="sr-only"> da linha {id}</span></summary><div className="fin-acoes">
            {editar && <button onClick={() => setDetalhe({id, modo: 'editar'})}>Editar linha {id}</button>}
            <button onClick={() => setDetalhe({id, modo: 'origem'})}>Ver origem {id}</button>
            <button onClick={() => setDetalhe({id, modo: 'historico'})}>Histórico {id}</button>
            {editar && !linha.movimento_id && <button disabled={ocupado} onClick={() => mudarSituacao(linha)}>{linha.ignorada ? 'Restaurar linha' : 'Ignorar linha'} {id}</button>}
            {editar && Boolean(linha.movimento_id) && <DesconciliarExtrato id={id} ctx={ctx} expirou={expirou} concluiu={() => atualizou('Conciliação desfeita.')}/>}
          </div></details></td>
        </tr>{detalhe?.id === id && <tr><td colSpan={6}><button onClick={() => setDetalhe(undefined)}>Fechar</button><EditarLinhaExtrato id={id} modo={detalhe.modo} ctx={ctx} expirou={expirou} atualizou={atualizou}/></td></tr>}</Fragment>;
      })}</tbody>
    </table></div>}
    {regras && <section className="imp-revisar" aria-label="Regras de classificação">
      <h3>Regras cadastradas</h3><button onClick={() => setRegras(undefined)}>Fechar regras</button>
      <ul>{lista(regras.regras).map(r => <li key={String(r.id)}>{texto(r.conta)} · {texto(r.padrao)} → {texto(r.categoria)} · {r.ativa ? 'Ativa' : 'Desativada'}</li>)}</ul>
      <form className="task-form" onSubmit={salvarRegra}><label>Conta da regra<select name="conta" aria-label="Conta da regra" required><option value="">Escolha…</option>{lista(regras.contas).map(c => <option key={String(c.id)} value={String(c.id)}>{texto(c.nome)}</option>)}</select></label>
        <label>Padrão da descrição<input name="padrao" minLength={5} maxLength={200} required/></label>
        <label>Categoria da regra<select name="categoria" aria-label="Categoria da regra" required><option value="">Escolha…</option>{lista(apoio?.categorias).map(c => <option key={String(c.id)} value={String(c.id)}>{texto(c.nome)}</option>)}</select></label>
        <button className="primary" disabled={ocupado}>Salvar regra de classificação</button></form>
    </section>}
    <dialog ref={dialogo} aria-label="Classificar movimento do extrato" onClose={() => setTarefa(undefined)}>
      {tarefa && <>
        <h2>{tarefa.modo === 'escolher' ? 'Escolher lançamento' : 'Classificar e conciliar'}</h2>
        <p>{texto(tarefa.linha.data)} · {texto(tarefa.linha.descricao)} · {moeda(tarefa.linha.valor)}</p>
        <form className="fin-acoes" onSubmit={buscar}><label>Pesquisar lançamento existente<input name="q" type="search"/></label><button disabled={ocupado}>Pesquisar</button></form>
        {candidatos.length > 0 && <section aria-label="Lançamentos existentes"><h3>Escolher lançamento existente</h3>
          <label>Lançamento<select aria-label="Lançamento" value={escolhido} onChange={e => setEscolhido(e.target.value)}><option value="">Escolha após conferir…</option>{candidatos.map(m => <option key={String(m.id)} value={String(m.id)}>{texto(m.descricao)} · {texto(m.data)} · {moeda(m.valor)} · {texto(m.contraparte)}</option>)}</select></label>
          <button className="primary" disabled={ocupado || !escolhido} onClick={() => vincular(tarefa.linha, candidatos.find(m => String(m.id) === escolhido)!)}>Vincular lançamento escolhido</button>
        </section>}
        {tarefa.modo !== 'escolher' && <form className="task-form imp-revisar" onSubmit={criar}>
          <h3>Criar e conciliar</h3><p>A confirmação cria um lançamento financeiro, registra a baixa e o vincula a esta linha.</p>
          {Boolean(sugestao(tarefa.linha).explicacao) && <p>{texto(sugestao(tarefa.linha).explicacao)}</p>}
          <label>Categoria<select aria-label="Categoria" name="categoria" required value={categoria} onChange={e => setCategoria(e.target.value)}><option value="">Escolha a categoria…</option>{lista(apoio?.categorias).filter(c => c.tipo === (Number(tarefa.linha.valor) > 0 ? 'receita' : 'despesa')).map(c => <option key={String(c.id)} value={String(c.id)}>{texto(c.nome)}</option>)}</select></label>
          <label>Descrição<input name="descricao" maxLength={250} required defaultValue={String(tarefa.linha.descricao)}/></label>
          <label>Favorecido ou origem<input name="contraparte" maxLength={200}/></label>
          {Boolean(lista(apoio?.categorias).find(c => String(c.id) === categoria)?.autorizacao) && <label>Assembleia que autorizou<select name="autorizacao" required><option value="">Escolha…</option>{lista(apoio?.autorizacoes).map(a => <option key={String(a.id)} value={String(a.id)}>{texto(a.nome)}</option>)}</select></label>}
          <button className="primary" disabled={ocupado}>Confirmar criação e conciliação</button>
        </form>}
        {erro && <p role="alert">{erro}</p>}<button disabled={ocupado} onClick={() => dialogo.current?.close()}>Voltar</button>
      </>}
    </dialog>
  </section>;
}
