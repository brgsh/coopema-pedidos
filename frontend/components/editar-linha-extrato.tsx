'use client';

import { FormEvent, useEffect, useRef, useState } from 'react';
import { api, Contexto, ErroAPI } from '../lib/contracts';
import { lista, registro, Registro, texto } from './recibos-comum';

const moeda = (v: unknown) =>
  new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(
    Number(v ?? 0),
  );
const nomes: Record<string, string> = {
  data: 'Data',
  descricao: 'Descrição',
  valor: 'Valor',
  movimento: 'Lançamento vinculado',
  ignorada: 'Ignorada',
};

export default function EditarLinhaExtrato({
  id,
  ctx,
  expirou,
  atualizou,
  modo,
}: {
  modo?: 'editar' | 'origem' | 'historico';
  id: string;
  ctx: Contexto;
  expirou: () => void;
  atualizou: (mensagem: string) => void;
}) {
  const url = '/api/v1/financeiro/linhas/' + id + '/';
  const [linha, setLinha] = useState<Registro>();
  const [plano, setPlano] = useState<Registro>();
  const [erro, setErro] = useState('');
  const [ocupado, setOcupado] = useState(false);
  const [desconciliar, setDesconciliar] = useState(false);
  const [duplicidade, setDuplicidade] = useState(false);
  const alerta = useRef<HTMLDivElement>(null);
  const editar = ctx.permissoes.includes('financeiro.editar');
  function falha(e: unknown) {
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
    api<Registro>(url, { signal: a.signal })
      .then(setLinha)
      .catch((e) => {
        if (!a.signal.aborted) falha(e);
      });
    return () => a.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url]);
  useEffect(() => {
    if (erro) alerta.current?.focus();
  }, [erro]);
  async function conferir(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (ocupado) return;
    const dados = Object.fromEntries(new FormData(e.currentTarget));
    setOcupado(true);
    setErro('');
    try {
      const r = await api<Registro>(url + 'prever/', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': ctx.csrf,
        },
        body: JSON.stringify({ ...dados, versao_linha: linha!.versao_linha }),
      });
      setPlano(r);
      setDesconciliar(false);
      setDuplicidade(false);
    } catch (e) {
      falha(e);
    } finally {
      setOcupado(false);
    }
  }
  async function salvar() {
    if (ocupado || !plano) return;
    setOcupado(true);
    setErro('');
    try {
      await api<Registro>(url + 'salvar/', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': ctx.csrf,
        },
        body: JSON.stringify({
          token: plano.token,
          confirmar_desconciliacao: desconciliar,
          duplicidade_conferida: duplicidade,
        }),
      });
      atualizou('Alteração da linha bancária registrada no histórico.');
    } catch (e) {
      falha(e);
    } finally {
      setOcupado(false);
    }
  }
  return (
    <section
      className="imp-edicao"
      aria-label={'Origem e edição da linha ' + id}
    >
      <h3>Linha bancária {id}</h3>
      {erro && (
        <div ref={alerta} role="alert" tabIndex={-1} className="alert erro">
          {erro}
          <button
            disabled={ocupado}
            onClick={() =>
              api<Registro>(url)
                .then((r) => {
                  setLinha(r);
                  setPlano(undefined);
                  setErro('');
                })
                .catch(falha)
            }
          >
            Atualizar linha
          </button>
        </div>
      )}
      {!linha && !erro && <p role="status">Consultando origem e histórico…</p>}
      {linha && (
        <>
          {(!modo || modo === 'origem') && <details open={modo === 'origem'} className="fin-recolhivel">
            <summary>Valores originalmente importados</summary>
            <dl className="fin-fatos">
              <div>
                <dt>Data original</dt>
                <dd>{texto(registro(linha.original).data)}</dd>
              </div>
              <div>
                <dt>Descrição original</dt>
                <dd>{texto(registro(linha.original).descricao)}</dd>
              </div>
              <div>
                <dt>Valor original</dt>
                <dd>{moeda(registro(linha.original).valor)}</dd>
              </div>
              <div>
                <dt>Identidade da reimportação</dt>
                <dd className="imp-identidade">
                  {texto(registro(linha.original).id_externo)}
                </dd>
              </div>
            </dl>
          </details>}
          {editar && !linha.excluida_em && (!modo || modo === 'editar') && (
            <form
              className="task-form"
              key={String(linha.versao_linha)}
              onSubmit={conferir}
              onChange={() => setPlano(undefined)}
            >
              <label>
                Data da linha
                <input
                  type="date"
                  name="data"
                  required
                  defaultValue={String(linha.data)}
                />
              </label>
              <label>
                Descrição da linha
                <textarea
                  aria-label="Descrição da linha"
                  name="descricao"
                  required
                  maxLength={300}
                  defaultValue={String(linha.descricao)}
                />
              </label>
              <label>
                Valor da linha
                <input
                  name="valor"
                  inputMode="decimal"
                  required
                  defaultValue={String(linha.valor)}
                />
              </label>
              <div className="form-submit">
                <button disabled={ocupado} className="primary">
                  Conferir alteração
                </button>
              </div>
            </form>
          )}
          {plano && (
            <section className="imp-efeitos" aria-label="Efeitos da alteração">
              <h4>Efeitos antes de salvar</h4>
              <dl className="fin-fatos">
                {Object.entries(registro(plano.mudancas)).map(([k, v]) => (
                  <div key={k}>
                    <dt>{nomes[k] || k}</dt>
                    <dd>
                      {k === 'valor'
                        ? moeda(registro(v).antes)
                        : texto(registro(v).antes)}{' '}
                      →{' '}
                      {k === 'valor'
                        ? moeda(registro(v).depois)
                        : texto(registro(v).depois)}
                    </dd>
                  </div>
                ))}
              </dl>
              {!Object.keys(registro(plano.mudancas)).length && (
                <p>Os valores conferidos são iguais aos registrados.</p>
              )}
              <p>
                Soma das linhas importadas da conta ·{' '}
                {moeda(plano.soma_extrato_antes)} →{' '}
                {moeda(plano.soma_extrato_depois)}
              </p>
              <ul className="fin-lista">
                {lista(plano.saldos_contas).map((s) => (
                  <li key={String(s.conta)}>
                    Saldo do controle financeiro · {texto(s.conta)}
                    <strong>
                      {moeda(s.antes)} → {moeda(s.depois)}
                    </strong>
                  </li>
                ))}
              </ul>
              {plano.desconciliar === true ? (
                <div className="alert warning">
                  <p>
                    A alteração exige devolver a linha à fila de conciliação. A
                    baixa do lançamento {texto(plano.movimento)} será estornada
                    pelo serviço existente.
                  </p>
                  {plano.cancelar_origem_banco === true && (
                    <p>
                      O lançamento criado a partir do banco será cancelado pelo
                      mesmo serviço.
                    </p>
                  )}
                  <label className="pedido-check">
                    <input
                      type="checkbox"
                      checked={desconciliar}
                      onChange={(e) => setDesconciliar(e.target.checked)}
                    />
                    Confirmo a desconciliação antes de salvar
                  </label>
                </div>
              ) : linha.movimento ? (
                <p>A conciliação existente será preservada.</p>
              ) : (
                <p>A linha continuará com sua situação atual na fila.</p>
              )}
              {lista(plano.duplicadas).length > 0 && (
                <div className="alert warning">
                  <p>
                    Há linhas semelhantes. Confira as ocorrências antes de
                    salvar.
                  </p>
                  <ul>
                    {lista(plano.duplicadas).map((d) => (
                      <li key={String(d.id)}>
                        Linha {texto(d.id)} · {texto(d.data)} ·{' '}
                        {texto(d.descricao)} · {moeda(d.valor)}
                      </li>
                    ))}
                  </ul>
                  <label className="pedido-check">
                    <input
                      type="checkbox"
                      checked={duplicidade}
                      onChange={(e) => setDuplicidade(e.target.checked)}
                    />
                    Conferi as linhas semelhantes
                  </label>
                </div>
              )}
              <button
                className="primary"
                onClick={salvar}
                disabled={
                  ocupado ||
                  (plano.desconciliar === true && !desconciliar) ||
                  (lista(plano.duplicadas).length > 0 && !duplicidade)
                }
              >
                Salvar alteração da linha
              </button>
            </section>
          )}
          {(!modo || modo === 'historico') && <details open={modo === 'historico'} className="fin-recolhivel">
            <summary>Histórico de alterações e vínculos</summary>
            <ol>
              {lista(linha.historico).map((h) => (
                <li key={String(h.id)}>
                  <strong>{texto(h.acao)}</strong> · {texto(h.operador)} ·{' '}
                  {texto(h.quando)}
                  <dl className="fin-fatos">
                    {Object.entries(registro(h.alteracoes)).map(([k, v]) => (
                      <div key={k}>
                        <dt>{nomes[k] || k}</dt>
                        <dd>
                          {k === 'valor'
                            ? moeda(registro(v).antes)
                            : texto(registro(v).antes)}{' '}
                          →{' '}
                          {k === 'valor'
                            ? moeda(registro(v).depois)
                            : texto(registro(v).depois)}
                        </dd>
                      </div>
                    ))}
                  </dl>
                </li>
              ))}
            </ol>
          </details>}
        </>
      )}
    </section>
  );
}
