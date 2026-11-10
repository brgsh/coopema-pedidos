'use client';
import {EstadoPublico} from '../components/modelo-publico';
export default function ErrorPage({reset}:{error:Error&{digest?:string};reset:()=>void}){return <EstadoPublico titulo="Não foi possível abrir esta página" descricao="Tente novamente. Os registros guardados no aparelho continuam preservados." acao={reset}/>;}
