import {leituraOffline} from './offline';
export type Contexto = {
  versao: 1; csrf: string; trocar_senha: boolean;
  usuario: { nome: string; perfil: string; perfil_nome: string; cooperado?: boolean };
  permissoes: string[];
  mobile?: {titulo:string;href:string;icone?:string}[];
  menu: { titulo: string; itens: { titulo: string; href: string; interface: 'next'|'atual'; icone?:string }[] }[];
};
export type Item = {
  id: number; entrega_situacao?:string; escola: { id: number; nome: string }; modalidade: { id: number; nome: string };
  programa_fiscal: string|null; rota: number|null; estado: 'pronto'|'pendente'|'emitido';
  total_centavos: number|null; subtotal_conhecido_centavos: number;
  pendencias: string[]; avisos: string[]; empenhos: string; notas: string;
  conferencia: {cadastro_consistente: boolean; documentacao_verificada: boolean};
  origens: {produto: string; quantidade_original: string; quantidade_ajustada: string; unidade_fonte: string; quantidade_fonte: string; fonte: string; multiplicador: string; motivo: string}[];
  recibo: {id: number; numero: number; hash: string; total_centavos: number}|null;
  itens: { produto: string; quantidade: string|null; unidade: string; preco_centavos: number|null; total_centavos: number|null }[];
};
export type Conferencia = {
  versao: 1; rede: { codigo: string; nome: string }; data: string;
  opcoes: {redes: {codigo: string; nome: string}[]; modalidades: {id: number; nome: string}[];
    rotas: {numero: number; nome: string}[]; escolas: {id: number; nome: string}[]};
  modelo: {nome: string; versao: number}|null; erro_modelo: string;
  resumo_data?: {pronto: number; pendente: number; emitido: number};
  resumo_filtrado: {pronto: number; pendente: number; emitido: number};
  canceladas_na_data: number; anulados_na_data: number;
  paginacao: {pagina: number; paginas: number; tamanho: number; total: number}; itens: Item[];
};
export class ErroAPI extends Error {
  constructor(public status: number, public codigo: string, mensagem: string, public campos: Record<string, string[]> = {}) { super(mensagem); }
}
export async function api<T>(url: string, init?: RequestInit): Promise<T> {
  let response:Response;
  try{response=await fetch(url,{...init,credentials:'same-origin',cache:'no-store',redirect:'error'});}
  catch(e){if(!init?.method||init.method==='GET'){try{return await leituraOffline(url) as T;}catch{throw new ErroAPI(401,'offline_indisponivel','Sem conexão ou credencial offline nesta aba. Os registros guardados continuam no aparelho; entre na conta de origem com internet.');}}throw e;}
  if(response.headers.get('X-Coopema-Offline-Fallback')==='1'&&(!init?.method||init.method==='GET'))return await leituraOffline(url) as T;
  const owner = document.cookie.split('; ').find(c=>c.startsWith('coopema_offline_owner='))?.split('=')[1];
  if (response.headers.get('X-Coopema-Offline-Owner') && response.headers.get('X-Coopema-Offline-Owner') !== owner) {
    throw new ErroAPI(401, 'conta_alterada', 'A conta mudou. Atualize a página para continuar.');
  }
  if (!response.headers.get('content-type')?.includes('application/json')) {
    throw new ErroAPI(response.status, 'resposta', 'Não foi possível concluir. Atualize a página e tente novamente.');
  }
  const data = await response.json();
  if (!response.ok) throw new ErroAPI(response.status, data.erro?.codigo || 'resposta', data.erro?.mensagem || 'Falha na solicitação.', data.erro?.campos);
  return data as T;
}
export const dinheiro = (valor: number|null) => valor === null ? 'Valor pendente' : new Intl.NumberFormat('pt-BR', {style: 'currency', currency: 'BRL'}).format(valor/100);
