'use client';
import '../../pedidos/static/pedidos/modelo-global.css';
import {EstadoPublico} from '../components/modelo-publico';
export default function GlobalError({reset}:{error:Error&{digest?:string};reset:()=>void}){return <html lang="pt-BR"><body className="modelo-coopema"><EstadoPublico titulo="Sistema temporariamente indisponível" descricao="Tente novamente em instantes. Os registros guardados no aparelho continuam preservados." acao={reset}/></body></html>;}
