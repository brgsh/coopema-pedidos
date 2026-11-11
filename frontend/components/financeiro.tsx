'use client';

import {Fragment, useId, useRef, useState} from 'react';
import type {FormEvent, ReactNode} from 'react';
import type {Contexto} from '../lib/contracts';
import EditarLinhaExtrato from './editar-linha-extrato';
import ImportarExtrato from './importar-extrato';
import {api, ErroAPI, dinheiro} from '../lib/contracts';
import {campos} from './pedidos-formulario';
import type {CampoPedido} from './pedidos-formulario';
import {lista, registro, texto} from './recibos-comum';
import type {Registro} from './recibos-comum';

const raiz = '/app/financeiro/';
const grupos = [
  {titulo: 'Operação', telas: [['Lançamentos', 'lancamentos/'], ['Extrato e conciliação', 'extrato/'], ['Contas e categorias', 'contas/']]},
  {titulo: 'Análise e planejamento', telas: [['Resultado', 'resultado/'], ['Fluxo de caixa', 'fluxo/'], ['Orçamento', 'orcamento/'], ['Projeções', 'projecao/'], ['Projetos e viabilidade', 'viabilidade/']]},
  {titulo: 'Fechamento', telas: [['Sobras do exercício', 'sobras/'], ['Exportações', 'exportar/']]},
];
const telas = Object.fromEntries([['', 'Painel'], ...grupos.flatMap(g => g.telas.map(([nome, rota]) => [rota, nome]))]);
const meses = ['Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho', 'Julho', 'Agosto', 'Setembro', 'Outubro', 'Novembro', 'Dezembro'];
const formatador = new Intl.NumberFormat('pt-BR', {style: 'currency', currency: 'BRL'});
const moeda = (v: unknown) => v === null || v === undefined || v === '' ? '—' : formatador.format(Number(v));
const valor = (r: Registro) => typeof r.valor_centavos === 'number' ? dinheiro(r.valor_centavos) : moeda(r.valor);
const pares = (v: unknown): unknown[][] => Array.isArray(v) ? v.filter(Array.isArray) : [];
const rotulos: Record<string, string> = {aberto: 'Em aberto', vencido: 'Vencido', pago: 'Com baixa', recebido: 'Recebido', conciliado: 'Conciliado', cancelado: 'Cancelado', ignorado: 'Ignorado', pendente: 'Para conciliar', excesso: 'Acima do previsto', receita: 'Receita', despesa: 'Despesa', transferencia: 'Transferência'};
const dataMes = (v: unknown) => {
  const [ano, mes] = String(v ?? '').split('-');
  return mes ? `${meses[Number(mes) - 1]} de ${ano}` : '—';
};

export function tituloFinanceiro(path: string) {
  return telas[path];
}

export function MenuFinanceiro({path}: {path: string}) {
  return <nav className="fin-nav" aria-label="Navegação do Financeiro">
    <a className="fin-nav-home" href={raiz} aria-current={!path ? 'page' : undefined}>Painel</a>
    {grupos.map(grupo => <div className="fin-nav-grupo" key={grupo.titulo}>
      <span>{grupo.titulo}</span>
      <ul>{grupo.telas.map(([nome, rota]) => <li key={rota}><a href={raiz + rota}
        aria-current={path === rota ? 'page' : path.startsWith(rota) ? 'location' : undefined}>{nome}</a></li>)}</ul>
    </div>)}
  </nav>;
}

function Cartao({titulo, acao, children}: {titulo: string; acao?: ReactNode; children: ReactNode}) {
  const id = useId();
  return <section className="fin-card" aria-labelledby={id}>
    <header><h2 id={id}>{titulo}</h2>{acao}</header>{children}
  </section>;
}

type Indicador = [string, ReactNode, ReactNode?, ('principal' | 'atencao')?];
function Indicadores({itens}: {itens: Indicador[]}) {
  return <dl className="fin-indicadores">{itens.map(([nome, numero, detalhe, tema]) =>
    <div key={nome} className={tema && 'fin-' + tema}>
      <dt>{nome}</dt><dd>{numero}</dd>{detalhe && <dd className="fin-indicador-detalhe">{detalhe}</dd>}
    </div>)}</dl>;
}

function Vazio({children}: {children: ReactNode}) {
  return <p className="fin-vazio">{children}</p>;
}

function Selo({estado}: {estado: string}) {
  return <span className={'fin-selo fin-selo-' + estado}>{rotulos[estado] ?? estado}</span>;
}

function LinkAcao({href, children, primaria = false}: {href: string; children: ReactNode; primaria?: boolean}) {
  return <a className={'button' + (primaria ? ' primary' : '')} href={href}>{children}</a>;
}

function LinkContrato({item, primaria = false}: {item?: Registro; primaria?: boolean}) {
  return item && <LinkAcao href={String(item.url)} primaria={primaria}>{texto(item.titulo)}</LinkAcao>;
}

function Tabela({nome, colunas, linhas, vazio, detalhe}: {
  nome: string; colunas: string[]; linhas: {id: string; celulas: ReactNode[]}[]; vazio: string; detalhe?: (id: string) => ReactNode;
}) {
  const [aberto, setAberto] = useState<string>();
  const idTabela = useId();
  if (!linhas.length) return <Vazio>{vazio}</Vazio>;
  const headers = detalhe ? [...colunas, 'Detalhes'] : colunas;
  return <div className="fin-tabela" role="region" aria-label={nome} tabIndex={0}>
    <table role="table">
      <caption className="sr-only">{nome}</caption>
      <thead><tr role="row">{headers.map(c => <th scope="col" role="columnheader" key={c}>{c}</th>)}</tr></thead>
      <tbody>{linhas.map(({id, celulas}) => <Fragment key={id}>
        <tr role="row">{celulas.map((v, i) => i === 0
          ? <th scope="row" role="rowheader" key={i}>{v}</th>
          : <td role="cell" key={i} data-label={colunas[i]}>{v}</td>)}
          {detalhe && <td role="cell" className="fin-detalhe-botao"><button type="button"
            aria-expanded={aberto === id} aria-controls={aberto === id ? idTabela : undefined}
            onClick={() => setAberto(aberto === id ? undefined : id)}>
            {aberto === id ? 'Fechar detalhes' : 'Ver detalhes'}<span className="sr-only"> de {String(id)}</span>
          </button></td>}
        </tr>
        {detalhe && aberto === id && <tr role="row" className="fin-detalhe-linha">
          <td role="cell" id={idTabela} colSpan={headers.length}>{detalhe(id)}</td>
        </tr>}
      </Fragment>)}</tbody>
    </table>
  </div>;
}

const opcoesMes = (todos?: string) => [
  ...(todos ? [{id: '', rotulo: todos}] : []),
  ...meses.map((rotulo, i) => ({id: i + 1, rotulo})),
];
const seletorMes = (valor: unknown, todos?: string): CampoPedido => ({
  nome: 'mes', label: 'Mês', valor: String(valor ?? ''), tipo: 'select', opcoes: opcoesMes(todos),
});
const nomesFiltros: Record<string, string> = {
  pess_r: 'Receitas no pessimista (%)', pess_d: 'Despesas no pessimista (%)',
  otim_r: 'Receitas no otimista (%)', otim_d: 'Despesas no otimista (%)', meses: 'Horizonte em meses',
};
function CampoFiltro({f}: {f: CampoPedido}) {
  const rotulo = nomesFiltros[f.nome] ?? f.label;
  const opcional = ['tipo', 'conta', 'categoria'].includes(f.nome);
  return <label>{rotulo}{f.tipo === 'select'
    ? <select name={f.nome} defaultValue={String(f.valor ?? '')}>
      {opcional && <option value="">{f.nome === 'categoria' ? 'Todas as categorias' : 'Todas as opções'}</option>}
      {f.opcoes?.map(o => <option key={String(o.id)} value={String(o.id)}>{texto(o.rotulo)}</option>)}
    </select>
    : <input name={f.nome} type={f.tipo === 'date' ? 'date' : ['ano', 'meses'].includes(f.nome) ? 'number' : f.nome === 'q' ? 'search' : 'text'}
      min={f.nome === 'ano' ? 2000 : f.nome === 'meses' ? 1 : undefined}
      max={f.nome === 'ano' ? 2100 : f.nome === 'meses' ? 24 : undefined}
      placeholder={f.nome === 'q' ? 'Descrição, documento ou contraparte' : undefined}
      inputMode={f.nome in nomesFiltros && f.nome !== 'meses' ? 'decimal' : undefined} defaultValue={String(f.valor ?? '')}/>}
  </label>;
}

function Filtros({fields, path, filtrar}: {fields: CampoPedido[]; path: string; filtrar: (e: FormEvent<HTMLFormElement>) => void}) {
  const avancados = path === 'lancamentos/' ? fields.slice(3) : path === 'projecao/' ? fields.slice(1) : [];
  const principais = fields.slice(0, fields.length - avancados.length);
  return <form className="fin-card fin-filtros" onSubmit={filtrar} aria-label="Filtros da tela">
    <div className="fin-filtros-campos">{principais.map(f => <CampoFiltro key={f.nome} f={f}/>)}</div>
    {!!avancados.length && <details className="fin-mais-filtros" open={avancados.some(f => Boolean(f.valor)) && path !== 'projecao/'}>
      <summary>{path === 'projecao/' ? 'Ajustar premissas' : 'Mais filtros'}</summary>
      <div className="fin-filtros-campos">{avancados.map(f => <CampoFiltro key={f.nome} f={f}/>)}</div>
    </details>}
    <div className="fin-acoes"><button className="primary">Aplicar filtros</button><a href={raiz + path}>Limpar filtros</a></div>
  </form>;
}

function MovimentoLink({m}: {m: Registro}) {
  return <a href={raiz + 'consulta/' + String(m.id) + '/'}>{texto(m.descricao)}</a>;
}

function SituacaoMovimento({m, hoje}: {m: Registro; hoje?: unknown}) {
  const estado = String(m.situacao_financeira ?? '');
  const vence = String(m.vencimento || m.data || '');
  return <Selo estado={estado === 'aberto' && hoje && vence < String(hoje) ? 'vencido' : estado}/>;
}

function Agenda({movimentos, titulo, vazio}: {movimentos: Registro[]; titulo: string; vazio: string}) {
  return <div className="fin-agenda-grupo"><h3>{titulo}</h3>
    {movimentos.length ? <ul className="fin-lista">{movimentos.map(m => <li key={String(m.id)}>
      <div><MovimentoLink m={m}/><small>{texto(m.vencimento || m.data)} · {rotulos[String(m.tipo)]}</small></div>
      <strong>{valor(m)}</strong>
    </li>)}</ul> : <Vazio>{vazio}</Vazio>}
  </div>;
}

type Operacao = (a: Registro, conferencia?: (dados: FormData) => ReactNode) => ReactNode;
type TelaProps = {
  dados: Registro; extra: Registro; acoes: Registro[]; links: Registro[]; arquivos: Registro[];
  contexto: Contexto; expirou:()=>void; atualizou:(mensagem:string)=>void; operacao: Operacao; navegar: (p: URLSearchParams) => void;
};

function Painel({dados: d, extra, acoes, operacao}: TelaProps) {
  const {pagar, receber} = registro(d.aberto);
  const p = registro(pagar), r = registro(receber), mes = registro(d.do_mes), projecao = registro(d.projecao);
  const menor = registro(projecao.menor);
  const notas = lista(d.para_resolver);
  return <>
    <Indicadores itens={[
      ['Saldo das contas ativas', moeda(d.total), 'Com baixas registradas', 'principal'],
      ['A pagar', moeda(p.total), `${p.n_vencidos} vencido(s) · ${moeda(p.vencido)}`, 'atencao'],
      ['A receber', moeda(r.total), `${r.n_vencidos} vencido(s) · ${moeda(r.vencido)}`],
    ]}/>
    <div className="fin-colunas fin-painel">
      <Cartao titulo="Agenda financeira" acao={<a href={raiz + 'lancamentos/'}>Ver lançamentos</a>}>
        <Agenda titulo="Vencidos" movimentos={lista(extra.vencidos)} vazio="Nenhum lançamento vencido."/>
        <Agenda titulo="Próximos 7 dias" movimentos={lista(extra.proximos)} vazio="Nenhum vencimento nos próximos 7 dias."/>
      </Cartao>
      <div className="fin-pilha">
        <Cartao titulo="O que conferir">
          <ul className="fin-lista">
            <li><a href={raiz + 'extrato/'}>Linhas para conciliar</a><strong>{texto(d.a_conciliar)}</strong></li>
            <li><span>Repasses a trazer</span><strong>{texto(d.repasses)}</strong></li>
            {!!d.sem_conta && <li><a href={raiz + 'contas/'}>Cadastrar conta ativa</a></li>}
            {!!projecao.negativo && <li><a href={raiz + 'projecao/'}>Caixa projetado negativo em {dataMes(menor.mes)}</a><strong>{moeda(menor.saldo)}</strong></li>}
          </ul>
          {notas.length > 0 && <details className="fin-mais-filtros"><summary>Notas canceladas com lançamento ativo ({notas.length})</summary>
            <ul className="fin-lista">{notas.map(n => <li key={String(n.id)}>
              <span>{texto(n.rotulo)}{n.participante ? <small>{texto(n.participante)}</small> : null}</span>
              <a href={raiz + 'lancamentos/?' + new URLSearchParams({situacao:'todos', q:String(n.numero ?? '')})}>Abrir lançamentos</a>
            </li>)}</ul>
          </details>}
          {acoes.map(a => operacao(a))}
        </Cartao>
        <Cartao titulo={`Resultado de ${d.mes_nome}`} acao={<a href={raiz + 'resultado/'}>Ver resultado</a>}>
          <dl className="fin-fatos"><div><dt>Receitas</dt><dd>{moeda(mes.total_receitas)}</dd></div><div><dt>Despesas</dt><dd>{moeda(mes.total_despesas)}</dd></div>
            <div><dt>Resultado</dt><dd><strong>{moeda(mes.resultado)}</strong></dd></div></dl>
        </Cartao>
        <Cartao titulo="Contas ativas" acao={<a href={raiz + 'contas/'}>Ver contas</a>}>
          {pares(d.contas).length ? <ul className="fin-lista">{pares(d.contas).map(([c, saldo]) => {
            const conta = registro(c);
            return <li key={String(conta.id)}><a href={String(conta.url_tarefa)}>{texto(conta.nome)}</a><strong>{moeda(saldo)}</strong></li>;
          })}</ul> : <Vazio>Nenhuma conta ativa.</Vazio>}
        </Cartao>
      </div>
    </div>
  </>;
}

function Lancamentos({dados: d, extra, acoes, arquivos, operacao, links}: TelaProps) {
  const movimentos = lista(d.lancamentos);
  const mapa = new Map(movimentos.map(m => [String(m.id), m]));
  const resumo = registro(extra.abertos), pagar = registro(resumo.pagar), receber = registro(resumo.receber);
  return <>
    <Indicadores itens={[
      ['A pagar em aberto', moeda(pagar.total), `${moeda(pagar.vencido)} vencidos`, 'atencao'],
      ['A receber em aberto', moeda(receber.total), `${moeda(receber.vencido)} vencidos`],
      ['Diferença na seleção', moeda(d.diferenca), 'Receitas menos despesas da lista', 'principal'],
    ]}/>
    <Cartao titulo="Movimentações" acao={<LinkContrato item={links[0]} primaria/>}>
      <div className="fin-sumario"><span>{movimentos.length} lançamento(s){movimentos.length === 500 ? ' · limite de 500. Refine os filtros.' : ''}</span>
        <span>Receitas na seleção <strong>{moeda(d.total_receitas)}</strong></span><span>Despesas na seleção <strong>{moeda(d.total_despesas)}</strong></span></div>
      <Tabela nome="Movimentações" colunas={['Descrição', 'Categoria', 'Vencimento', 'Situação', 'Valor']} vazio="Nenhum lançamento para os filtros informados."
        linhas={movimentos.map(m => ({id: String(m.id), celulas: [
          <><MovimentoLink m={m}/>{!!m.contraparte && <small>{texto(m.contraparte)}</small>}</>,
          texto(m.categoria || rotulos[String(m.tipo)]), texto(m.vencimento || m.data), <SituacaoMovimento m={m} hoje={d.hoje}/>, valor(m),
        ]}))}
        detalhe={id => {
          const m = mapa.get(id)!;
          const anexo = arquivos.find(a => String(a.url).endsWith('/' + id + '/'));
          const operacoes = acoes.filter(a => String(a.url).includes('/lancamentos/' + id + '/'));
          return <>
            <dl className="fin-fatos">{[
              ['Competência', m.data], ['Pagamento', m.data_pagamento], ['Conta', m.conta],
              ['Conta destino', m.conta_destino], ['Documento', m.documento], ['Contraparte', m.contraparte],
            ].filter(([, v]) => !!v).map(([k, v]) => <div key={String(k)}><dt>{String(k)}</dt><dd>{texto(v)}</dd></div>)}</dl>
            <div className="fin-acoes"><a href={raiz + 'consulta/' + id + '/'}>Abrir movimento e histórico</a>
              {anexo && <a href={String(anexo.url)}>Baixar anexo</a>}</div>
            {operacoes.map(a => operacao(a))}
          </>;
        }}/>
    </Cartao>
  </>;
}

function Extrato({
  dados: d,
  extra,
  acoes,
  operacao,
  contexto,
  expirou,
  atualizou,
}: TelaProps) {
  const linhas = pares(d.linhas);
  const [escolhas, setEscolhas] = useState<Record<string, string>>({});
  const [confirmacao, setConfirmacao] = useState<{
    linha: Registro;
    movimento: Registro;
    url: string;
  }>();
  const [erro, setErro] = useState('');
  const [ocupado, setOcupado] = useState(false);
  const dialogo = useRef<HTMLDialogElement>(null);
  const editar = contexto.permissoes.includes('financeiro.editar');
  const estado = (l: Registro) =>
    l.movimento_id ? 'Conciliada' : l.ignorada ? 'Ignorada' : 'Pendente';
  function conferir(linha: Registro, movimento: Registro, url: string) {
    setConfirmacao({ linha, movimento, url });
    setErro('');
    dialogo.current?.showModal();
  }
  async function vincular() {
    if (!confirmacao || ocupado) return;
    setOcupado(true);
    setErro('');
    const fd = new FormData();
    fd.set('movimento', String(confirmacao.movimento.id));
    fd.set(
      'versao_linha',
      String(
        registro(extra.versoes_linhas)[String(confirmacao.linha.id)] ?? '',
      ),
    );
    try {
      const r = await api<Registro>(confirmacao.url, {
        method: 'POST',
        headers: { 'X-CSRFToken': contexto.csrf },
        body: fd,
      });
      dialogo.current?.close();
      atualizou(String(r.mensagem || 'Vínculo registrado.'));
    } catch (e) {
      if (e instanceof ErroAPI && e.status === 401) expirou();
      else
        setErro(
          (e instanceof Error ? e.message : 'Não foi possível vincular.') +
            (e instanceof ErroAPI
              ? ' ' + Object.values(e.campos).flat().join(' ')
              : ''),
        );
    } finally {
      setOcupado(false);
    }
  }
  return (
    <>
      <div className="fin-acoes">
        <span className="fin-selo fin-selo-pendente">
          {texto(d.n_pendentes)} para conciliar
        </span>
      </div>
      {editar && <ImportarExtrato ctx={contexto} expirou={expirou} />}
      <Cartao titulo="Movimentos do extrato">
        <Tabela
          nome="Extrato e lançamentos para conciliação"
          colunas={[
            'Movimento do extrato',
            'Lançamento financeiro',
            'Situação',
            'Ação',
          ]}
          vazio="Nenhuma linha nesta situação."
          linhas={linhas.map(([l, sug]) => {
            const linha = registro(l),
              id = String(linha.id),
              sugestoes = lista(sug);
            const selecionado =
              escolhas[id] ??
              (sugestoes.length === 1 ? String(sugestoes[0].id) : '');
            const movimento = sugestoes.find(
              (m) => String(m.id) === selecionado,
            );
            const acao = acoes.find((a) =>
              String(a.url).endsWith('/extrato/' + id + '/conciliar/'),
            );
            return {
              id,
              celulas: [
                <>
                  <strong>{texto(linha.descricao)}</strong>
                  <small>
                    {texto(linha.data)} · {texto(linha.conta)}
                  </small>
                  <strong>{valor(linha)}</strong>
                </>,
                linha.movimento_id ? (
                  <a href={raiz + 'consulta/' + linha.movimento_id + '/'}>
                    {texto(linha.movimento)}
                  </a>
                ) : sugestoes.length ? (
                  <>
                    {sugestoes.length > 1 ? (
                      <select
                        aria-label={'Lançamento para linha ' + id}
                        value={selecionado}
                        onChange={(e) =>
                          setEscolhas((v) => ({ ...v, [id]: e.target.value }))
                        }
                      >
                        <option value="">Deixar pendente / escolher…</option>
                        {sugestoes.map((m) => (
                          <option key={String(m.id)} value={String(m.id)}>
                            {texto(m.descricao)} · {valor(m)}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <MovimentoLink m={sugestoes[0]} />
                    )}
                    {movimento && (
                      <small>
                        {texto(movimento.vencimento || movimento.data)} ·{' '}
                        {valor(movimento)}
                      </small>
                    )}
                  </>
                ) : (
                  <span>
                    {linha.ignorada
                      ? 'Linha ignorada'
                      : 'Sem lançamento sugerido'}
                  </span>
                ),
                estado(linha),
                acao && movimento ? (
                  <button
                    className="primary"
                    disabled={ocupado}
                    onClick={() => conferir(linha, movimento, String(acao.url))}
                  >
                    Vincular<span className="sr-only"> linha {id}</span>
                  </button>
                ) : (
                  <span>—</span>
                ),
              ],
            };
          })}
          detalhe={(id) => {
            return (
              <div className="imp-operacoes-linha">
                <EditarLinhaExtrato
                  id={id}
                  ctx={contexto}
                  expirou={expirou}
                  atualizou={atualizou}
                />
                {acoes
                  .filter(
                    (a) =>
                      String(a.url).includes('/extrato/' + id + '/') &&
                      !String(a.url).endsWith('/conciliar/'),
                  )
                  .map((a) => operacao(a))}
              </div>
            );
          }}
        />
      </Cartao>
      <dialog ref={dialogo} aria-labelledby="fin-confirmar-vinculo">
        <h2 id="fin-confirmar-vinculo">Confirmar vínculo</h2>
        {confirmacao && (
          <>
            <p>
              Linha {texto(confirmacao.linha.id)} ·{' '}
              {texto(confirmacao.linha.descricao)} · {valor(confirmacao.linha)}{' '}
              · {texto(confirmacao.linha.data)}
            </p>
            <p>
              Lançamento {texto(confirmacao.movimento.id)} ·{' '}
              {texto(confirmacao.movimento.descricao)} ·{' '}
              {valor(confirmacao.movimento)}
            </p>
            <p>A ação registra o vínculo e a baixa no controle financeiro.</p>
          </>
        )}
        {erro && (
          <div role="alert" className="alert erro">
            {erro}
          </div>
        )}
        <div className="fin-acoes">
          <button disabled={ocupado} onClick={() => dialogo.current?.close()}>
            Deixar pendente
          </button>
          <button className="primary" disabled={ocupado} onClick={vincular}>
            Confirmar vínculo
          </button>
        </div>
      </dialog>
    </>
  );
}

function Contas({dados: d, links}: TelaProps) {
  const [busca, setBusca] = useState(''), [grupo, setGrupo] = useState('');
  const categorias = lista(d.categorias);
  const normal = (s: unknown) => String(s ?? '').normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase();
  const grupos = [...new Set(categorias.map(c => String(c.grupo || 'Sem grupo')))].sort((a, b) => a.localeCompare(b, 'pt-BR'));
  const visiveis = categorias.filter(c => (!grupo || (c.grupo || 'Sem grupo') === grupo) && normal(`${c.codigo} ${c.nome}`).includes(normal(busca.trim())));
  return <div className="fin-pilha">
    <Cartao titulo="Contas bancárias e caixa" acao={<LinkContrato item={links.find(l => l.titulo === 'Nova conta')} primaria/>}>
      <Tabela nome="Contas bancárias e caixa" colunas={['Conta', 'Situação', 'Saldo']} vazio="Nenhuma conta cadastrada."
        linhas={pares(d.contas).map(([v, saldo]) => {
          const c = registro(v);
          return {id: String(c.id), celulas: [<a href={String(c.url_tarefa)}>{texto(c.nome)}</a>, <Selo estado={c.ativa ? 'Ativa' : 'Inativa'}/>, moeda(saldo)]};
        })}/>
    </Cartao>
    <Cartao titulo="Categorias" acao={<LinkContrato item={links.find(l => l.titulo === 'Nova categoria')} primaria/>}>
      <div className="fin-filtros-campos"><label>Buscar categoria<input type="search" value={busca} onChange={e => setBusca(e.target.value)} placeholder="Código ou nome"/></label>
        <label>Grupo<select value={grupo} onChange={e => setGrupo(e.target.value)}><option value="">Todos os grupos</option>{grupos.map(g => <option key={g}>{g}</option>)}</select></label></div>
      {!!d.fora_do_plano && <p className="fin-nota">{texto(d.fora_do_plano)} categoria(s) ativa(s) sem código no plano de contas.</p>}
      <Tabela nome="Categorias" colunas={['Categoria', 'Grupo', 'Tipo', 'Situação']} vazio="Nenhuma categoria encontrada."
        linhas={visiveis.map(c => ({id: String(c.id), celulas: [
          <a href={String(c.url_tarefa)}>{c.codigo ? String(c.codigo) + ' · ' : ''}{texto(c.nome)}</a>, texto(c.grupo || 'Sem grupo'),
          c.patrimonial ? 'Patrimonial' : rotulos[String(c.tipo)] ?? texto(c.tipo), <Selo estado={c.ativa ? 'Ativa' : 'Inativa'}/>,
        ]}))}/>
    </Cartao>
  </div>;
}

function MovimentosPeriodo({nome, movimentos, caixa = false}: {nome: string; movimentos: Registro[]; caixa?: boolean}) {
  return <>
    {movimentos.length === 500 && <p className="fin-nota">A lista exibe até 500 movimentos. Os totais consideram todo o período.</p>}
    <Tabela nome={nome} colunas={['Lançamento', caixa ? 'Pagamento' : 'Competência', 'Categoria', 'Tipo', 'Valor']}
      vazio="Nenhum movimento neste período." linhas={movimentos.map(m => ({id: String(m.id), celulas: [
        <MovimentoLink m={m}/>, texto(caixa ? m.data_pagamento : m.data), texto(m.categoria), rotulos[String(m.tipo)], valor(m),
      ]}))}/>
  </>;
}

function Resultado({dados: d, extra}: TelaProps) {
  const r = registro(d.r);
  return <>
    <p className="fin-nota">{texto(d.periodo)} · {d.so_pagos ? 'Caixa — movimentos baixados da competência selecionada' : 'Competência'}</p>
    <Indicadores itens={[
      ['Receitas', moeda(r.total_receitas)], ['Despesas', moeda(r.total_despesas)], ['Resultado', moeda(r.resultado), undefined, 'principal'],
    ]}/>
    <Cartao titulo="Lançamentos que compõem o resultado"><MovimentosPeriodo nome="Lançamentos do resultado" movimentos={lista(extra.movimentos)}/></Cartao>
    <div className="fin-colunas">
      {(['Receitas', 'Despesas'] as const).map(nome => <Cartao key={nome} titulo={nome + ' por categoria'}>
        <Tabela nome={nome + ' por categoria'} colunas={['Categoria', 'Grupo', 'Valor']} vazio={'Sem ' + nome.toLowerCase() + ' no período.'}
          linhas={lista(r[nome.toLowerCase()]).flatMap(g => lista(g.itens).map(i => {
            const c = registro(i.categoria);
            return {id: String(c.id), celulas: [texto(c.nome), texto(g.grupo), valor(i)]};
          }))}/>
      </Cartao>)}
    </div>
    <details className="fin-card fin-recolhivel"><summary>Ver resultado mês a mês</summary>
      <Tabela nome="Resultado por mês" colunas={['Mês', 'Receitas', 'Despesas', 'Resultado']} vazio="Sem valores no exercício."
        linhas={lista(extra.meses).map(m => ({id: String(m.mes), celulas: [
          meses[Number(m.mes) - 1], moeda(m.receitas), moeda(m.despesas), moeda(m.resultado),
        ]}))}/>
    </details>
  </>;
}

function Fluxo({dados: d, extra, navegar}: TelaProps) {
  const linhas = lista(d.linhas), mes = Number(extra.mes), atual = linhas[mes - 1] || {};
  const nomeMes = meses[mes - 1];
  return <>
    <p className="fin-nota">{nomeMes} de {texto(d.ano)} · Data do pagamento ou recebimento</p>
    <Indicadores itens={[
      ['Saldo inicial', moeda(mes === 1 ? d.inicial : linhas[mes - 2]?.saldo)],
      ['Entradas', moeda(atual.entradas)], ['Saídas', moeda(atual.saidas)], ['Saldo final', moeda(atual.saldo), undefined, 'principal'],
    ]}/>
    <Cartao titulo="Mês a mês">
      <Tabela nome="Fluxo de caixa mensal" colunas={['Mês', 'Entradas', 'Saídas', 'Líquido', 'Saldo final']} vazio="Sem valores no exercício."
        linhas={linhas.map(m => ({id: String(m.mes), celulas: [
          <button type="button" className="fin-botao-link" aria-pressed={Number(m.mes) === mes}
            onClick={() => navegar(new URLSearchParams({ano: String(d.ano), mes: String(m.mes)}))}>{meses[Number(m.mes) - 1]}</button>,
          moeda(m.entradas), moeda(m.saidas), moeda(m.liquido), moeda(m.saldo),
        ]}))}/>
    </Cartao>
    <Cartao titulo={'Movimentos de ' + nomeMes?.toLowerCase()}><MovimentosPeriodo nome="Movimentos do mês" movimentos={lista(extra.movimentos)} caixa/></Cartao>
  </>;
}

function Orcamento({dados: d, extra, acoes, operacao, navegar}: TelaProps) {
  const linhas = lista(extra.linhas);
  const mes = Number(extra.mes);
  const mapa = new Map(lista(d.analise).map(l => [String(registro(l.categoria).id), l]));
  const editar = acoes.some(a => String(a.titulo).startsWith('Copiar orçamento'));
  return <>
    <Cartao titulo="Previsto × realizado por categoria">
      <p className="fin-nota">{mes ? meses[mes - 1] + ' de ' : 'Exercício de '}{texto(d.ano)} · Competência</p>
      <Tabela nome="Comparação de orçamento" colunas={['Categoria', 'Previsto', 'Realizado', 'Diferença', 'Situação']}
        vazio="Nenhum valor previsto ou realizado neste período."
        linhas={linhas.map(l => {
          const c = registro(l.categoria), excedeu = c.tipo === 'despesa' && Number(l.diferenca) > 0;
          return {id: String(c.id), celulas: [
            <><strong>{texto(c.nome)}</strong>{editar && <small><button type="button" className="fin-botao-link"
              onClick={() => navegar(new URLSearchParams({ano: String(d.ano), categoria: String(c.id), ...(mes ? {mes: String(mes)} : {})}))}>Ajustar previsão de {texto(c.nome)}</button></small>}</>,
            moeda(l.orcado), moeda(l.realizado), moeda(l.diferenca), excedeu ? <Selo estado="excesso"/> : '—',
          ]};
        })}
        detalhe={!mes ? id => <Tabela nome="Previsão por mês" colunas={['Mês', 'Previsto', 'Realizado']} vazio="Sem valores."
          linhas={lista(mapa.get(id)?.meses).map(m => ({id: String(m.mes), celulas: [meses[Number(m.mes) - 1], moeda(m.orcado), moeda(m.realizado)]}))}/> : undefined}/>
    </Cartao>
    {editar && <Cartao titulo="Ajustar previsão">
      {!acoes.some(a => String(a.titulo).startsWith('Salvar')) && <Vazio>Selecione uma categoria nos filtros para editar a previsão mensal.</Vazio>}
      {acoes.map(a => operacao(a))}
    </Cartao>}
  </>;
}

function Projecoes({dados: d}: TelaProps) {
  const cenarios = pares(d.cenarios);
  const ordenados = ['Base', 'Pessimista', 'Otimista'].flatMap(nome => cenarios.filter(c => c[0] === nome));
  const porCenario = ordenados.map(([nome, r, despesa, dados]) => ({
    nome: String(nome), r, despesa, linhas: lista(registro(dados).linhas),
  }));
  return <>
    <p className="fin-nota">Saldo atual {moeda(d.saldo_hoje)} · Horizonte de {texto(d.meses)} mês(es)</p>
    <Indicadores itens={porCenario.map(({nome, linhas, r, despesa}) => {
      const primeiro = linhas.find(l => Number(l.saldo) < 0);
      return [nome, moeda(linhas.at(-1)?.saldo),
        <>Receitas {texto(r)}% · Despesas {texto(despesa)}%<br/>{primeiro ? 'Primeiro mês negativo: ' + dataMes(primeiro.mes) : 'Sem saldo negativo no horizonte'}</>,
        nome === 'Base' ? 'principal' : primeiro ? 'atencao' : undefined];
    })}/>
    <Cartao titulo="Saldo ao fim de cada mês">
      <Tabela nome="Comparação de cenários" colunas={['Mês', ...porCenario.map(c => c.nome)]} vazio="Sem meses projetados."
        linhas={(porCenario[0]?.linhas || []).map((l, i) => ({id: String(l.mes), celulas: [
          dataMes(l.mes), ...porCenario.map(c => <span className={Number(c.linhas[i]?.saldo) < 0 ? 'fin-negativo' : undefined}>{moeda(c.linhas[i]?.saldo)}</span>),
        ]}))}
        detalhe={id => <dl className="fin-fatos">{porCenario.map(c => {
          const l = c.linhas.find(l => String(l.mes) === id);
          return <div key={c.nome}><dt>{c.nome}</dt><dd>Entradas {moeda(l?.entradas)}<br/>Saídas {moeda(l?.saidas)}<br/>Líquido {moeda(l?.liquido)}</dd></div>;
        })}</dl>}/>
    </Cartao>
  </>;
}

function anosRetorno(v: unknown) {
  return v === undefined || v === null ? 'Sem retorno no horizonte' : String(v).replace('.', ',') + ' ano(s)';
}

function DetalheProjeto({p, a, acao}: {p: Registro; a: Registro; acao?: ReactNode}) {
  return <Cartao titulo={texto(p.nome)} acao={acao}>
    {!!p.descricao && <p className="fin-prosa">{texto(p.descricao)}</p>}
    <Indicadores itens={[
      ['Investimento inicial', moeda(p.investimento), undefined, 'principal'], ['Receita ou economia no primeiro ano', moeda(p.receita_anual)],
      ['Custos no primeiro ano', moeda(p.custo_anual)], ['Ganho operacional no primeiro ano', moeda(a.ganho_operacional)],
      ['Retorno simples', anosRetorno(a.retorno)], ['Valor presente líquido', moeda(a.vpl), a.viavel ? 'VPL positivo' : 'VPL igual ou inferior a zero'],
    ]}/>
    <dl className="fin-fatos">{[
      ['Horizonte', texto(p.anos) + ' ano(s)'], ['Crescimento anual', texto(p.crescimento) + '%'],
      ['Reajuste anual dos custos', texto(p.inflacao_custos) + '%'], ['Taxa de desconto', texto(a.taxa) + '%'],
      ['Valor residual', moeda(p.valor_residual)], ['TIR', a.tir == null ? '—' : texto(a.tir) + '%'],
      ['Retorno descontado', anosRetorno(a.retorno_descontado)], ['Fluxo total', moeda(a.total_fluxo)],
    ].map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
    <details className="fin-recolhivel"><summary>Ver fluxo anual do projeto</summary>
      <Tabela nome="Fluxo anual do projeto" colunas={['Ano', 'Receita', 'Custo', 'Residual', 'Fluxo', 'Acumulado', 'Valor presente']} vazio="Sem valores."
        linhas={lista(a.linhas).map(l => ({id: String(l.ano), celulas: [
          texto(l.ano), moeda(l.receita), moeda(l.custo), moeda(l.residual), moeda(l.fluxo), moeda(l.acumulado), moeda(l.presente),
        ]}))}/>
    </details>
  </Cartao>;
}

function Projetos({dados: d, links}: TelaProps) {
  const projetos = pares(d.projetos);
  const [id, setId] = useState('');
  const selecionado = projetos.find(([p]) => String(registro(p).id) === id) ?? projetos[0];
  return <div className="fin-colunas fin-projetos">
    <Cartao titulo="Projetos em análise" acao={<LinkContrato item={links[0]} primaria/>}>
      {projetos.length ? <ul className="fin-fila">{projetos.map(([v, a]) => {
        const p = registro(v), atual = String(p.id) === String(registro(selecionado?.[0]).id);
        return <li key={String(p.id)}><button type="button" aria-pressed={atual} onClick={() => setId(String(p.id))}>
          <span><strong>{texto(p.nome)}</strong><small>{moeda(p.investimento)} de investimento</small></span>
          <Selo estado={registro(a).viavel ? 'VPL positivo' : 'VPL não positivo'}/>
        </button></li>;
      })}</ul> : <Vazio>Nenhum projeto cadastrado.</Vazio>}
    </Cartao>
    {selecionado && <DetalheProjeto p={registro(selecionado[0])} a={registro(selecionado[1])}
      acao={<a href={String(registro(selecionado[0]).url_tarefa)}>Abrir projeto</a>}/>}
  </div>;
}

function Sobras({dados: d, acoes, operacao}: TelaProps) {
  const a = registro(d.apuracao);
  const apurada = Boolean(a.id), aprovada = a.status === 'aprovada';
  const apurar = acoes.find(a => String(a.url).endsWith('/apurar/')), aprovar = acoes.find(a => String(a.url).endsWith('/aprovar/'));
  const colunas = ['Operação', 'Receitas', 'Despesas diretas', 'Margem', 'Rateio administrativo', 'Resultado'];
  const linhas = (dados: unknown) => lista(dados).map(l => ({id: String(l.operacao), celulas: [
    texto(l.nome), moeda(l.receitas), moeda(l.diretas), moeda(l.margem), moeda(l.rateio), moeda(l.resultado),
  ]}));
  return <>
    <Indicadores itens={[
      ['Fundo de Reserva aprovado', moeda(d.reserva)], ['FATES disponível', moeda(d.fates)],
      ['Saldo para deliberação', apurada ? moeda(a.restante) : 'A apurar', aprovada ? 'Valor apurado antes da decisão' : undefined, 'principal'],
    ]}/>
    <Cartao titulo="Composição da apuração" acao={<Selo estado={aprovada ? 'Aprovada' : apurada ? 'Aguarda assembleia' : 'A apurar'}/>}>
      <p className="fin-nota">Exercício de {texto(d.ano)} · Despesas administrativas a ratear {moeda(d.indiretas)}</p>
      <Tabela nome="Resultado por operação" colunas={colunas} linhas={linhas(d.linhas)} vazio="Sem operações no exercício."/>
      {apurada && <details className="fin-recolhivel"><summary>Ver composição registrada na apuração</summary>
        <Tabela nome="Composição registrada" colunas={colunas} linhas={linhas(a.detalhe_apurado)} vazio="Sem detalhamento registrado."/>
      </details>}
      {apurar && operacao(apurar)}
    </Cartao>
    <div className="fin-colunas">
      <Cartao titulo="Fundos previstos">
        {apurada ? <dl className="fin-fatos">{[
          ['Sobras apuradas', a.sobras], ['Perdas apuradas', a.perdas], [`Reserva (${texto(a.perc_reserva)}%)`, a.reserva],
          [`FATES (${texto(a.perc_fates)}%)`, a.fates], ['Perda coberta pela reserva', a.perda_coberta], ['Perda rateada', a.perda_rateada],
        ].map(([k, v]) => <div key={String(k)}><dt>{String(k)}</dt><dd>{moeda(v)}</dd></div>)}</dl>
          : <Vazio>Apure o exercício para ver os valores dos fundos.</Vazio>}
      </Cartao>
      <Cartao titulo="Decisão da assembleia">
        {aprovada ? <dl className="fin-fatos">
          <div><dt>Assembleia</dt><dd>{a.encontro_id ? <a href={'/assembleias/' + a.encontro_id + '/'}>{texto(a.encontro)}</a> : texto(a.encontro)}</dd></div>
          <div><dt>Distribuir</dt><dd>{moeda(a.a_distribuir)}</dd></div><div><dt>Reforçar reserva</dt><dd>{moeda(a.a_reserva)}</dd></div>
          <div><dt>Retido</dt><dd>{moeda(a.retido)}</dd></div>
        </dl> : aprovar ? operacao(aprovar) : <Vazio>{apurada ? 'Aguardando decisão da assembleia.' : 'A decisão fica disponível depois da apuração.'}</Vazio>}
      </Cartao>
    </div>
    <Cartao titulo="Outros exercícios">
      {lista(d.apuracoes).length ? <ul className="fin-lista">{lista(d.apuracoes).map(a => <li key={String(a.id)}>
        <a href={raiz + 'sobras/?ano=' + a.ano}>Exercício de {texto(a.ano)}</a><Selo estado={a.status === 'aprovada' ? 'Aprovada' : 'Aguarda assembleia'}/>
      </li>)}</ul> : <Vazio>Nenhum exercício apurado.</Vazio>}
    </Cartao>
  </>;
}

function Exportacoes({dados: d, extra, arquivos}: TelaProps) {
  const previa = pares(extra.previa), colunas = Array.isArray(extra.colunas) ? extra.colunas.map(String) : [];
  return <>
    <Indicadores itens={[
      ['Documentos selecionados', texto(d.n), 'Lançamentos incluídos no arquivo', 'principal'],
      ['Início do período', texto(d.inicio)], ['Fim do período', texto(d.fim)],
    ]}/>
    <Cartao titulo="Prévia da exportação">
      {Number(d.n) > previa.length && <p className="fin-nota">Prévia dos primeiros {previa.length} de {texto(d.n)} lançamentos.</p>}
      <Tabela nome="Prévia dos lançamentos" colunas={colunas} vazio="Nenhum lançamento para exportar no período."
        linhas={previa.map((r, i) => ({id: String(i), celulas: r.map((v, k) => k === 10 ? moeda(v) : v ? texto(v) : '—')}))}/>
    </Cartao>
    <Cartao titulo="Formato do arquivo"><div className="fin-acoes">{arquivos.map((f, i) => <LinkContrato key={String(f.url)} item={f} primaria={i === 0}/>)}</div></Cartao>
  </>;
}

const componentes: Record<string, (props: TelaProps) => ReactNode> = {
  '': Painel, 'lancamentos/': Lancamentos, 'extrato/': Extrato, 'contas/': Contas,
  'resultado/': Resultado, 'fluxo/': Fluxo, 'orcamento/': Orcamento, 'projecao/': Projecoes,
  'viabilidade/': Projetos, 'sobras/': Sobras, 'exportar/': Exportacoes,
};

export function Financeiro({path, resposta, filtrar, navegar, operacao, contexto, expirou, atualizou}: {
  path: string; resposta: Registro; contexto:Contexto; expirou:()=>void; atualizou:(mensagem:string)=>void; filtrar: (e: FormEvent<HTMLFormElement>) => void; navegar: TelaProps['navegar']; operacao: Operacao;
}) {
  const dados = registro(resposta.dados), extra = registro(resposta.apresentacao);
  const links = lista(resposta.links);
  if (/^viabilidade\/\d+\/$/.test(path)) return <div className="fin-tela">
    <p><a href={raiz + 'viabilidade/'}>Voltar aos projetos</a></p>
    <DetalheProjeto p={registro(dados.projeto)} a={registro(dados.a)} acao={<LinkContrato item={links[0]} primaria/>}/>
  </div>;
  const Tela = componentes[path];
  if (!Tela) return null;
  let filtros = campos(resposta.filtros);
  if (path === 'resultado/') filtros = filtros.map(f => f.nome === 'mes' ? seletorMes(f.valor, 'Ano inteiro') : f);
  if (path === 'fluxo/' || path === 'orcamento/') {
    filtros = [filtros[0], seletorMes(extra.mes, path === 'orcamento/' ? 'Ano inteiro' : undefined), ...filtros.slice(1)];
  }
  return <div className="fin-tela">
    {path === '' && links.length > 0 && <div className="fin-acoes">{links.map(l => <LinkContrato key={String(l.url)} item={l}/>)}</div>}
    {filtros.length > 0 && <Filtros fields={filtros} path={path} filtrar={filtrar}/>}
    <Tela contexto={contexto} expirou={expirou} atualizou={atualizou} dados={dados} extra={extra} acoes={lista(resposta.acoes)} links={links} arquivos={lista(resposta.arquivos)} navegar={navegar} operacao={operacao}/>
  </div>;
}
