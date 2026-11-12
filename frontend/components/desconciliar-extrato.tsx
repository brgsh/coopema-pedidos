'use client';

import {useRef, useState} from 'react';
import {api, Contexto, ErroAPI} from '../lib/contracts';
import {lista, registro, Registro, texto} from './recibos-comum';

const P = '/api/v1/financeiro/importacoes/desconciliar/';
const moeda = (v: unknown) => new Intl.NumberFormat('pt-BR', {style: 'currency', currency: 'BRL'}).format(Number(v));

export default function DesconciliarExtrato({id, ctx, expirou, concluiu}: {
  id: string; ctx: Contexto; expirou: () => void; concluiu: () => void;
}) {
  const [plano, setPlano] = useState<Registro>();
  const [erro, setErro] = useState('');
  const [ocupado, setOcupado] = useState(false);
  const dialogo = useRef<HTMLDialogElement>(null);
  async function executar(confirmar: boolean) {
    if (ocupado) return;
    setOcupado(true);
    setErro('');
    try {
      const r = await api<Registro>(P + id + '/' + (confirmar ? 'confirmar/' : 'prever/'), {
        method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRFToken': ctx.csrf},
        body: JSON.stringify(confirmar ? {token: plano!.token} : {}),
      });
      if (confirmar) {
        dialogo.current?.close();
        setPlano(undefined);
        concluiu();
      } else {
        setPlano(r);
        dialogo.current?.showModal();
      }
    } catch (e) {
      if (e instanceof ErroAPI && e.status === 401) expirou();
      else setErro((e instanceof Error ? e.message : 'Não foi possível conferir.') + (e instanceof ErroAPI ? ' ' + Object.values(e.campos).flat().join(' ') : ''));
    } finally { setOcupado(false); }
  }
  return <>
    <button disabled={ocupado} onClick={() => executar(false)}>Conferir desconciliação<span className="sr-only"> da linha {id}</span></button>
    {erro && !plano && <p role="alert">{erro}</p>}
    <dialog ref={dialogo} aria-label={'Desconciliar linha ' + id}>
      <h2>Conferir desconciliação</h2>
      {plano && <>
        <p>Linha {id} · Lançamento {texto(registro(plano.dependencia).movimento)}</p>
        <p>{texto(registro(plano.dependencia).efeito)}</p>
        <ul>{lista(plano.saldos).map(s => <li key={String(s.conta)}>{texto(s.conta)} · {moeda(s.antes)} → {moeda(s.depois)}</li>)}</ul>
        {erro && <p role="alert">{erro}</p>}
        <div className="fin-acoes">
          <button disabled={ocupado} onClick={() => dialogo.current?.close()}>Voltar</button>
          <button className="primary" disabled={ocupado} onClick={() => executar(true)}>Confirmar desconciliação</button>
        </div>
      </>}
    </dialog>
  </>;
}
