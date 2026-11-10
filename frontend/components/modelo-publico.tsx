'use client';
import type {ReactNode} from 'react';
import Sinal from './recibos-icone';
export function MarcaPublica(){return <a className="brand marca-publica" href="/app/"><span className="conferencia-marca"><Sinal nome="sprout"/></span><span className="marca-nome">COOPEMA<small>Cooperativa dos Pequenos Produtores de Morungava</small></span></a>;}
export function EstadoPublico({titulo,descricao,children,acao}:{titulo:string;descricao:string;children?:ReactNode;acao?:()=>void}){return <main className="login modelo-coopema acesso-modelo"><MarcaPublica/><section className="card"><div className="auth-hero"><h1>{titulo}</h1><p>{descricao}</p></div><div className="estado-publico-conteudo">{children}<div className="actions">{acao&&<button type="button" className="primary" onClick={acao}>Tentar novamente</button>}<a className="button" href="/app/">Voltar ao sistema</a></div></div></section><p className="ambiente">COOPEMA · Seu trabalho, em um só lugar</p></main>;}
