'use client';

import { FormEvent, useEffect, useRef, useState } from 'react';
import { api, Contexto, ErroAPI } from '../lib/contracts';
import { lista, registro, Registro, texto } from './recibos-comum';

const API = '/api/v1/financeiro/importacao/';
const moeda = (v: unknown) =>
  new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(
    Number(v || 0),
  );
const rotulos: Record<string, string> = {
  data: 'Data',
  descricao: 'Descrição',
  valor: 'Valor com sinal',
  credito: 'Crédito',
  debito: 'Débito',
  identificador: 'Identificador da transação',
  saldo: 'Saldo após a movimentação',
};
const estados: Record<string, string> = {
  nova: 'Nova',
  repetida: 'Já importada',
  ambigua: 'Revisar correspondência',
  conflito: 'Conflito',
  invalida: 'Inválida',
  excluida: 'Excluída',
};

type Props = { ctx: Contexto; expirou: () => void };
export default function ImportarExtrato({ ctx, expirou }: Props) {
  const [inicio, setInicio] = useState<Registro>();
  const [lote, setLote] = useState<Registro>();
  const [erro, setErro] = useState('');
  const [ocupado, setOcupado] = useState(false);
  const [config, setConfig] = useState<Registro>({});
  const [mensagem, setMensagem] = useState('');
  const [modelo, setModelo] = useState('');
  const [aberta, setAberta] = useState('');
  const [pagina, setPagina] = useState(1);
  const [mostrarExcluidas, setMostrarExcluidas] = useState(false);
  const [alterado, setAlterado] = useState(false);
  const [modeloSalvo, setModeloSalvo] = useState<number>();
  const alerta = useRef<HTMLDivElement>(null);
  const dialogo = useRef<HTMLDialogElement>(null);
  const titulo = useRef<HTMLHeadingElement>(null);
  const revisao = Number(lote?.revisao);
  const resumo = registro(lote?.resumo);
  const meta = registro(lote?.meta);
  const linhas = lista(lote?.linhas);
  const visiveis = mostrarExcluidas
    ? linhas
    : linhas.filter((l) => l.classe !== 'excluida');
  const paginas = Math.max(1, Math.ceil(visiveis.length / 20));
  const confirmada = Boolean(lote?.confirmado);

  function erroApi(e: unknown) {
    if (e instanceof ErroAPI && e.status === 401) {
      expirou();
      return;
    }
    setErro(
      (e instanceof Error ? e.message : 'Não foi possível concluir.') +
        (e instanceof ErroAPI
          ? ' ' + Object.values(e.campos).flat().join(' ')
          : ''),
    );
  }
  useEffect(() => {
    const a = new AbortController();
    api<Registro>(API, { signal: a.signal })
      .then(setInicio)
      .catch((e) => {
        if (!a.signal.aborted) erroApi(e);
      });
    return () => a.abort();
    // The parent unmounts this component when the session changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    if (erro) alerta.current?.focus();
  }, [erro]);
  function receber(r: Registro) {
    setLote(r);
    setConfig(registro(r.configuracao));
    setAlterado(false);
    setPagina(1);
    setAberta('');
    setModelo(r.modelo ? String(r.modelo) : '');
    requestAnimationFrame(() => titulo.current?.focus());
  }
  async function executar(fn: () => Promise<void>) {
    if (ocupado) return;
    setOcupado(true);
    setErro('');
    setMensagem('');
    try {
      await fn();
    } catch (e) {
      erroApi(e);
    } finally {
      setOcupado(false);
    }
  }
  async function enviar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const dados = new FormData(e.currentTarget);
    await executar(async () =>
      receber(
        await api<Registro>(API + 'criar/', {
          method: 'POST',
          headers: { 'X-CSRFToken': ctx.csrf },
          body: dados,
        }),
      ),
    );
  }
  function editar(chave: string, valor: unknown) {
    setConfig((c) => ({ ...c, [chave]: valor }));
    setAlterado(true);
    setMensagem('');
  }
  async function recalcular() {
    await executar(async () =>
      receber(
        await api<Registro>(API + String(lote!.id) + '/revisar/', {
          method: 'POST',
          headers: {
            'X-CSRFToken': ctx.csrf,
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            revisao,
            configuracao: config,
            modelo: modelo || null,
          }),
        }),
      ),
    );
  }
  async function confirmar() {
    dialogo.current?.close();
    await executar(async () => {
      const r = await api<Registro>(API + String(lote!.id) + '/confirmar/', {
        method: 'POST',
        headers: {
          'X-CSRFToken': ctx.csrf,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ revisao }),
      });
      receber(r);
      setMensagem(
        r.precisa_reconferir
          ? 'O extrato da conta mudou. Confira as diferenças e a nova revisão antes de confirmar.'
          : 'Importação concluída. O resultado deste lote fica disponível para consulta.',
      );
    });
  }
  async function abrir(id: string) {
    await executar(async () => receber(await api<Registro>(API + id + '/')));
  }
  function decidir(e: FormEvent<HTMLFormElement>, linha: Registro) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    const decisao: Registro = { motivo: fd.get('motivo') };
    for (const k of ['data', 'descricao', 'valor', 'duplicidade', 'linha_id'])
      if (fd.get(k)) decisao[k] = fd.get(k);
    if (fd.get('excluir')) decisao.excluir = true;
    editar('decisoes', {
      ...registro(config.decisoes),
      [String(linha.numero)]: decisao,
    });
    setAberta('');
    setMensagem(
      'Correção preparada. Recalcule a prévia para conferir os totais e as correspondências.',
    );
  }
  async function salvarModelo(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    await executar(async () => {
      const r = await api<Registro>(API + String(lote!.id) + '/modelo/', {
        method: 'POST',
        headers: {
          'X-CSRFToken': ctx.csrf,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(Object.fromEntries(fd)),
      });
      setModeloSalvo(Number(r.id));
      setMensagem(
        'Modelo candidato salvo na versão ' +
          r.versao +
          '. Confira antes de ativar.',
      );
      setInicio(await api<Registro>(API));
    });
  }
  async function ativar(id: number) {
    await executar(async () => {
      await api(API + 'modelos/' + id + '/ativar/', {
        method: 'POST',
        headers: { 'X-CSRFToken': ctx.csrf },
      });
      setInicio(await api<Registro>(API));
      setMensagem('Versão do modelo ativada para reconhecimento automático.');
      setModeloSalvo(undefined);
    });
  }

  return (
    <section
      className="fin-card imp-extrato"
      aria-label="Assistente de importação do extrato"
    >
      <header>
        <h2>Importar extrato bancário</h2>
      </header>
      {erro && (
        <div role="alert" tabIndex={-1} ref={alerta} className="alert erro">
          {erro}
        </div>
      )}
      {mensagem && (
        <p role="status" className="alert success">
          {mensagem}
        </p>
      )}
      {!inicio && !erro && <p role="status">Consultando contas e modelos…</p>}
      {ocupado && <p role="status">Processando o extrato…</p>}
      {!lote && inicio && (
        <>
          <p className="fin-nota">
            Envie o arquivo exportado pelo banco ou preencha o modelo Excel.
            OFX, CSV, XLSX e PDF Cresol com texto · até 10 MB.
          </p>
          <form onSubmit={enviar} className="task-form">
            <label>
              Conta bancária
              <select name="conta" required defaultValue="">
                <option value="">Escolha a conta…</option>
                {lista(inicio.contas).map((c) => (
                  <option key={String(c.id)} value={String(c.id)}>
                    {texto(c.nome)}
                  </option>
                ))}
              </select>
            </label>
            <div className="imp-upload">
              <label>
                Enviar extrato
                <input
                  type="file"
                  name="arquivo"
                  required
                  accept=".ofx,.csv,.xlsx,.pdf"
                />
              </label>
              <a className="button" href={API + 'planilha.xlsx'}>
                Baixar modelo Excel (.xlsx)
              </a>
            </div>
            <label>
              Referência textual do documento de origem (opcional)
              <input
                name="referencia_origem"
                maxLength={2000}
                placeholder="Exemplo fictício — extrato de novembro, páginas 1 a 3"
              />
            </label>
            <p className="fin-nota">
              A planilha contém as abas Movimentações e Instruções. Preencha uma
              linha por movimentação e preserve os sinais de crédito e débito.
            </p>
            <div className="form-submit">
              <button
                className="primary"
                disabled={ocupado || !lista(inicio.contas).length}
              >
                Preparar prévia
              </button>
            </div>
          </form>
          {!lista(inicio.contas).length && (
            <p className="alert warning">
              Cadastre uma conta bancária ativa em Contas e categorias.
            </p>
          )}
          {lista(inicio.lotes).length > 0 && (
            <details className="fin-recolhivel">
              <summary>Pré-visualizações e importações recentes</summary>
              <ul className="fin-lista">
                {lista(inicio.lotes).map((l) => (
                  <li key={String(l.id)}>
                    <div>
                      <strong>{texto(l.arquivo)}</strong>
                      <small>
                        {texto(l.conta)} ·{' '}
                        {l.confirmado ? 'Importado' : 'Prévia em conferência'} ·{' '}
                        {texto(l.criado_em)}
                      </small>
                    </div>
                    <button
                      onClick={() => abrir(String(l.id))}
                      disabled={ocupado}
                    >
                      Abrir lote
                    </button>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}
      {lote && (
        <div className="imp-preparacao">
          <div className="fin-acoes">
            <h3 ref={titulo} tabIndex={-1}>
              {confirmada ? 'Resultado da importação' : 'Conferir prévia'} ·
              revisão {revisao}
            </h3>
            <button
              disabled={ocupado}
              onClick={() => {
                setLote(undefined);
                setErro('');
                setMensagem('');
                setModeloSalvo(undefined);
                api<Registro>(API).then(setInicio).catch(erroApi);
              }}
            >
              Substituir arquivo
            </button>
          </div>
          <dl className="fin-fatos">
            <div>
              <dt>Conta</dt>
              <dd>{texto(registro(lote.conta).nome)}</dd>
            </div>
            <div>
              <dt>Arquivo</dt>
              <dd>{texto(lote.arquivo)}</dd>
            </div>
            <div>
              <dt>Origem</dt>
              <dd>
                {lote.origem === 'manual'
                  ? 'Preenchimento manual'
                  : 'Arquivo bancário'}
              </dd>
            </div>
            <div>
              <dt>Período das movimentações</dt>
              <dd>
                {texto(resumo.inicio)} a {texto(resumo.fim)}
              </dd>
            </div>
          </dl>
          {!!config.referencia_origem && (
            <p className="fin-nota">
              Referência de origem · {String(config.referencia_origem)}
            </p>
          )}
          <div className="fin-acoes">
            <a href={String(lote.arquivo_url)}>Baixar arquivo original</a>
            {!!lote.pdf_url && (
              <a href={String(lote.pdf_url)}>Baixar PDF de origem</a>
            )}
          </div>
          {!confirmada && (
            <fieldset disabled={ocupado} className="imp-config">
              <legend>Identificação e leitura</legend>
              {['csv', 'xlsx'].includes(String(lote.formato)) && (
                <>
                  <div className="fin-filtros-campos">
                    {Array.isArray(meta.abas) && (
                      <label>
                        Aba
                        <select
                          value={String(config.aba || '')}
                          onChange={(e) => {
                            editar('aba', e.target.value);
                            editar('cabecalho', null);
                            editar('colunas', null);
                          }}
                        >
                          {meta.abas.map((a) => (
                            <option key={String(a)}>{String(a)}</option>
                          ))}
                        </select>
                      </label>
                    )}
                    <label>
                      Linha do cabeçalho
                      <input
                        type="number"
                        min={1}
                        value={String(config.cabecalho ?? 1)}
                        onChange={(e) => {
                          editar('cabecalho', Number(e.target.value));
                          editar('colunas', null);
                        }}
                      />
                    </label>
                    {lote.formato === 'csv' && (
                      <label>
                        Separador
                        <select
                          value={String(config.separador || ';')}
                          onChange={(e) => {
                            editar('separador', e.target.value);
                            editar('colunas', null);
                          }}
                        >
                          {[
                            [';', 'Ponto e vírgula'],
                            [',', 'Vírgula'],
                            ['\t', 'Tabulação'],
                            ['|', 'Barra vertical'],
                          ].map(([v, n]) => (
                            <option key={v} value={v}>
                              {n}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}
                  </div>
                  <p className="fin-nota">
                    Ao alterar a aba, o cabeçalho ou o separador, recalcule para
                    reconhecer as novas colunas.
                  </p>
                  <div className="fin-filtros-campos">
                    {Object.entries(rotulos).map(([k, n]) => (
                      <label key={k}>
                        {n}
                        <select
                          value={String(registro(config.colunas)[k] ?? '')}
                          onChange={(e) =>
                            editar('colunas', {
                              ...registro(config.colunas),
                              [k]:
                                e.target.value === ''
                                  ? null
                                  : Number(e.target.value),
                            })
                          }
                        >
                          <option value="">Selecionar coluna…</option>
                          {Array.isArray(meta.cabecalho) &&
                            meta.cabecalho.map((c, i) => (
                              <option value={i} key={i}>
                                {i + 1} · {String(c || 'Sem título')}
                              </option>
                            ))}
                        </select>
                      </label>
                    ))}
                  </div>
                  {lote.origem !== 'manual' && (
                    <label className="pedido-check">
                      <input
                        type="checkbox"
                        checked={config.identificador_confiavel === true}
                        onChange={(e) =>
                          editar('identificador_confiavel', e.target.checked)
                        }
                      />
                      O identificador mapeado é o código bancário estável da
                      transação
                    </label>
                  )}
                  <div className="fin-filtros-campos">
                    <label>
                      Formato das datas
                      <select
                        value={String(config.data_formato || 'auto')}
                        onChange={(e) => editar('data_formato', e.target.value)}
                      >
                        {[
                          ['auto', 'Reconhecimento automático'],
                          ['dmy', 'Dia/mês/ano'],
                          ['mdy', 'Mês/dia/ano'],
                          ['ymd', 'Ano-mês-dia'],
                        ].map(([v, n]) => (
                          <option key={v} value={v}>
                            {n}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Separador decimal
                      <select
                        value={String(config.decimal || 'auto')}
                        onChange={(e) => editar('decimal', e.target.value)}
                      >
                        {[
                          ['auto', 'Reconhecimento automático'],
                          ['virgula', 'Vírgula decimal'],
                          ['ponto', 'Ponto decimal'],
                        ].map(([v, n]) => (
                          <option key={v} value={v}>
                            {n}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>
                </>
              )}
              <label>
                Modelo de leitura
                <select
                  value={modelo}
                  onChange={(e) => {
                    setModelo(e.target.value);
                    setAlterado(true);
                  }}
                >
                  <option value="">
                    Mapeamento conferido para este arquivo
                  </option>
                  {lista(inicio?.modelos)
                    .filter(
                      (m) =>
                        m.formato === lote.formato &&
                        m.estrutura === meta.estrutura,
                    )
                    .map((m) => (
                      <option value={String(m.id)} key={String(m.id)}>
                        {texto(m.nome)} · v{texto(m.versao)} ·{' '}
                        {m.ativo ? 'Ativo' : 'Candidato'}
                      </option>
                    ))}
                </select>
              </label>
              <p className="fin-nota">
                {meta.paginas
                  ? texto(meta.paginas) +
                    ' páginas com texto extraído. Cada movimento indica a página de origem.'
                  : 'Confira o cabeçalho e a leitura de cada coluna.'}
              </p>
              <div className="imp-amostra">
                <h4>Identificação presente no arquivo</h4>
                <p>
                  Banco {texto(meta.banco)} · Agência {texto(meta.agencia)} ·
                  Conta {texto(meta.conta)}
                </p>
                <p>
                  Cadastro da conta · Banco {texto(registro(lote.conta).banco)}{' '}
                  · Agência {texto(registro(lote.conta).agencia)} · Conta{' '}
                  {texto(registro(lote.conta).numero)}{' '}
                  {texto(registro(lote.conta).digito)}
                </p>
                <a
                  href={
                    '/app/financeiro/contas/' + registro(lote.conta).id + '/'
                  }
                >
                  Conferir cadastro da conta
                </a>
              </div>
              <label>
                Conferência manual da conta
                <textarea
                  rows={2}
                  value={String(config.conferencia_conta || '')}
                  onChange={(e) => editar('conferencia_conta', e.target.value)}
                  placeholder="Registre os elementos conferidos quando a identificação estiver ausente ou mascarada."
                />
              </label>
              <details className="fin-recolhivel">
                <summary>Saldos de conferência</summary>
                <p className="fin-nota">
                  Use saldos contábeis da mesma conta, moeda e período. Os
                  saldos extraídos do documento permanecem na conferência.
                </p>
                <div className="fin-filtros-campos">
                  <label>
                    Saldo inicial informado
                    <input
                      inputMode="decimal"
                      value={String(config.saldo_inicial || '')}
                      onChange={(e) => editar('saldo_inicial', e.target.value)}
                    />
                  </label>
                  <label>
                    Saldo final informado
                    <input
                      inputMode="decimal"
                      value={String(config.saldo_final || '')}
                      onChange={(e) => editar('saldo_final', e.target.value)}
                    />
                  </label>
                  <label>
                    Natureza do saldo
                    <select
                      value={String(config.saldo_tipo || 'contabil')}
                      onChange={(e) => editar('saldo_tipo', e.target.value)}
                    >
                      <option value="contabil">Contábil</option>
                      <option value="disponivel">Disponível</option>
                    </select>
                  </label>
                </div>
              </details>
              <button
                type="button"
                className="primary"
                disabled={ocupado}
                onClick={recalcular}
              >
                Recalcular prévia
              </button>
            </fieldset>
          )}
          <dl className="fin-indicadores">
            <div>
              <dt>Entradas do arquivo</dt>
              <dd>{moeda(resumo.entradas)}</dd>
            </div>
            <div>
              <dt>Saídas do arquivo</dt>
              <dd>{moeda(resumo.saidas)}</dd>
            </div>
            <div>
              <dt>Conferência de saldo</dt>
              <dd className="imp-estado-saldo">
                {texto(registro(resumo.saldo).situacao)}
              </dd>
              <dd className="fin-indicador-detalhe">
                {String(
                  registro(resumo.saldo).motivo ||
                    'Confira os saldos do período.',
                )}
              </dd>
            </div>
          </dl>
          <div className="fin-sumario">
            {Object.entries(registro(resumo.contagens)).map(([k, v]) => (
              <span key={k}>
                {estados[k] || k} <strong>{texto(v)}</strong>
              </span>
            ))}
          </div>
          {Array.isArray(resumo.pendencias) && resumo.pendencias.length > 0 && (
            <div className="alert warning">
              <h4>Pendências para resolver</h4>
              <ul>
                {resumo.pendencias.map((p, i) => (
                  <li key={i}>{String(p)}</li>
                ))}
              </ul>
            </div>
          )}
          {!confirmada && alterado && (
            <p role="status" className="alert warning">
              Há alterações na conferência. Recalcule a prévia antes de
              confirmar.
            </p>
          )}
          <label className="pedido-check">
            <input
              type="checkbox"
              checked={mostrarExcluidas}
              onChange={(e) => {
                setMostrarExcluidas(e.target.checked);
                setPagina(1);
              }}
            />
            Mostrar cabeçalhos, saldos e linhas excluídas
          </label>
          <div
            className="fin-tabela"
            role="region"
            aria-label="Linhas da prévia"
            tabIndex={0}
          >
            <table role="table">
              <caption className="sr-only">Linhas da prévia</caption>
              <thead>
                <tr>
                  <th scope="col">Origem</th>
                  <th scope="col">Data e descrição</th>
                  <th scope="col">Valor</th>
                  <th scope="col">Resultado</th>
                  <th scope="col">Conferência</th>
                </tr>
              </thead>
              <tbody>
                {visiveis.slice((pagina - 1) * 20, pagina * 20).map((l) => (
                  <tr key={String(l.numero)}>
                    <th scope="row">
                      Linha {texto(l.numero)}
                      {l.pagina ? (
                        <small>Página {texto(l.pagina)}</small>
                      ) : null}
                    </th>
                    <td data-label="Data e descrição">
                      {l.data ? <small>{texto(l.data)}</small> : null}
                      <strong>{texto(l.descricao || l.motivo)}</strong>
                      <details className="fin-recolhivel">
                        <summary>Texto original</summary>
                        <p className="imp-original">
                          {Array.isArray(l.original)
                            ? l.original.join(' | ')
                            : ''}
                        </p>
                      </details>
                    </td>
                    <td data-label="Valor">
                      {l.valor !== undefined ? moeda(l.valor) : '—'}
                    </td>
                    <td data-label="Resultado">
                      {estados[String(l.situacao || l.classe)] ||
                        texto(l.classe)}
                      {l.motivo ? <small>{texto(l.motivo)}</small> : null}
                      {l.linha_id ? (
                        <a href={'/app/financeiro/extrato/?ver=todas'}>
                          Ver no extrato
                        </a>
                      ) : null}
                    </td>
                    <td data-label="Conferência">
                      {!confirmada && (
                        <button
                          type="button"
                          onClick={() => setAberta(String(l.numero))}
                          disabled={ocupado}
                        >
                          Revisar linha {texto(l.numero)}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!visiveis.length && (
            <p className="fin-vazio">
              Sem linhas para mostrar. Confira o arquivo e o cabeçalho.
            </p>
          )}
          <nav className="pagination" aria-label="Páginas da prévia">
            <span>
              {visiveis.length} linhas · página {pagina} de {paginas}
            </span>
            <button
              disabled={pagina === 1}
              onClick={() => setPagina((p) => p - 1)}
            >
              Anterior
            </button>
            <button
              disabled={pagina >= paginas}
              onClick={() => setPagina((p) => p + 1)}
            >
              Próxima
            </button>
          </nav>
          {aberta &&
            !confirmada &&
            (() => {
              const l = linhas.find((x) => String(x.numero) === aberta)!;
              const dec = registro(registro(config.decisoes)[aberta]);
              return (
                <form
                  key={aberta}
                  className="imp-revisar task-form"
                  onSubmit={(e) => decidir(e, l)}
                >
                  <h4>Revisar linha {aberta}</h4>
                  <label>
                    Data corrigida
                    <input
                      type="date"
                      name="data"
                      defaultValue={String(dec.data || l.data || '')}
                    />
                  </label>
                  <label>
                    Descrição corrigida
                    <textarea
                      name="descricao"
                      defaultValue={String(dec.descricao || l.descricao || '')}
                    />
                  </label>
                  <label>
                    Valor corrigido
                    <input
                      name="valor"
                      inputMode="decimal"
                      defaultValue={String(dec.valor || l.valor || '')}
                    />
                  </label>
                  {lista(l.candidatos).length > 0 && (
                    <>
                      <label>
                        Correspondência
                        <select
                          name="duplicidade"
                          defaultValue={String(dec.duplicidade || '')}
                        >
                          <option value="">Escolha após conferir…</option>
                          <option value="existente">
                            Usar correspondência ou reimportar a linha retirada
                          </option>
                          {inicio?.autorizar_duplicidade === true && (
                            <option value="nova">
                              Outra ocorrência legítima, registrar nova
                            </option>
                          )}
                        </select>
                      </label>
                      <label>
                        Linha já importada
                        <select
                          name="linha_id"
                          defaultValue={String(dec.linha_id || '')}
                        >
                          <option value="">Escolha a correspondência…</option>
                          {lista(l.candidatos).map((c) => (
                            <option key={String(c.id)} value={String(c.id)}>
                              #{texto(c.id)} · {texto(c.data)} ·{' '}
                              {moeda(c.valor)} ·{' '}
                              {c.excluida
                                ? 'Retirada — conferir reimportação'
                                : c.conciliada
                                ? 'Conciliada'
                                : c.ignorada
                                  ? 'Ignorada'
                                  : 'Pendente'}
                            </option>
                          ))}
                        </select>
                      </label>
                    </>
                  )}
                  <label className="pedido-check">
                    <input
                      type="checkbox"
                      name="excluir"
                      defaultChecked={Boolean(dec.excluir)}
                    />
                    Classificar como cabeçalho, saldo, rodapé ou linha sem
                    movimento
                  </label>
                  <label>
                    Motivo da correção ou decisão
                    <textarea
                      name="motivo"
                      required
                      defaultValue={String(dec.motivo || '')}
                    />
                  </label>
                  <div className="form-submit">
                    <button disabled={ocupado}>Preparar correção</button>
                    <button type="button" onClick={() => setAberta('')}>
                      Fechar revisão
                    </button>
                  </div>
                </form>
              );
            })()}
          {!confirmada && (
            <div className="fin-acoes">
              <button
                className="primary"
                disabled={ocupado || alterado || !resumo.pode_confirmar}
                onClick={() => dialogo.current?.showModal()}
              >
                Conferir e confirmar importação
              </button>
            </div>
          )}
          {confirmada && (
            <div className="alert success">
              <h4>Importação registrada</h4>
              <p>
                {texto(registro(resumo.resultado).novas)} novas linhas ·{' '}
                {texto(registro(resumo.resultado).repetidas)} já importadas.
              </p>
              <a className="button primary" href="/app/financeiro/extrato/">
                Abrir fila de conciliação
              </a>
            </div>
          )}
          {inicio?.gestao_modelos === true && (
            <details className="fin-recolhivel">
              <summary>Gerenciar modelo desta leitura</summary>
              <form className="task-form" onSubmit={salvarModelo}>
                <label>
                  Nome do modelo
                  <input name="nome" required maxLength={120} />
                </label>
                <label>
                  Instituição
                  <input
                    name="banco"
                    defaultValue={String(
                      meta.banco || registro(lote.conta).banco || '',
                    )}
                    maxLength={100}
                  />
                </label>
                <label>
                  Versão anterior
                  <select name="anterior">
                    <option value="">Criar nova família de modelos</option>
                    {lista(inicio.modelos)
                      .filter((m) => m.formato === lote.formato)
                      .map((m) => (
                        <option key={String(m.id)} value={String(m.id)}>
                          {texto(m.nome)} · v{texto(m.versao)}
                        </option>
                      ))}
                  </select>
                </label>
                <div className="form-submit">
                  <button
                    disabled={ocupado || alterado || !resumo.pode_confirmar}
                  >
                    Salvar versão candidata
                  </button>
                </div>
              </form>
              {modeloSalvo && (
                <button onClick={() => ativar(modeloSalvo)} disabled={ocupado}>
                  Ativar versão candidata conferida
                </button>
              )}
            </details>
          )}
          <details className="fin-recolhivel">
            <summary>Histórico das revisões</summary>
            <ul className="fin-lista">
              {lista(lote.historico).map((r) => (
                <li key={String(r.numero)}>
                  Revisão {texto(r.numero)} · {texto(r.operador)} ·{' '}
                  {texto(r.quando)}
                </li>
              ))}
            </ul>
          </details>
          <dialog ref={dialogo} aria-labelledby="imp-confirmar">
            <h2 id="imp-confirmar">Confirmar importação do extrato</h2>
            <p>
              {texto(registro(lote.conta).nome)} · {texto(lote.arquivo)} ·
              revisão {revisao}
            </p>
            <p>
              Entradas {moeda(resumo.entradas)} · Saídas {moeda(resumo.saidas)}
            </p>
            <p>
              O lote será registrado integralmente. Depois, confira e vincule
              suas linhas na conciliação.
            </p>
            <div className="fin-acoes">
              <button onClick={() => dialogo.current?.close()}>
                Voltar à conferência
              </button>
              <button
                className="primary"
                disabled={ocupado}
                onClick={confirmar}
              >
                Confirmar importação
              </button>
            </div>
          </dialog>
        </div>
      )}
    </section>
  );
}
