export type ModoTela='desktop'|'mobile';
export type TipoElemento='saudacao'|'prioridade'|'rotina'|'atalho'|'texto'|'forma'|'icone';
export type Posicao={x:number;y:number;w:number;h:number};
export type ElementoVisual={id:string;tipo:TipoElemento;nome:string;props:Record<string,string|number>;desktop:Posicao;mobile:Posicao};
export type LayoutVisual={schema:1;tela:'inicio';grade:Record<ModoTela,{linhas:number}>;elementos:ElementoVisual[]};
export type AtalhoVisual={id:string;titulo:string;href:string;icone:string};
export type VersaoVisual={numero:number;autor:string;data:string;acao:string;origem:number|null;padrao:boolean};
export type EstadoEditor={versao:1;tela:'inicio';perfil:string;revisao:number;rascunho:LayoutVisual|null;publicada:VersaoVisual|null;layout_publicado:LayoutVisual|null;editado_em:string|null;historico:VersaoVisual[];paginacao:{pagina:number;paginas:number;total:number};padrao:LayoutVisual;catalogo:{perfis:{id:string;titulo:string}[];tipos:{id:TipoElemento;titulo:string}[];icones:string[];atalhos:AtalhoVisual[]}};
export type LayoutAtual={versao:1;perfil:string;layout:LayoutVisual|null;publicacao:{numero:number;data:string}|null;aviso:string;atalhos:AtalhoVisual[]};
export const minimo:Record<TipoElemento,[number,number]>={saudacao:[4,6],prioridade:[4,8],rotina:[4,12],atalho:[2,4],texto:[1,3],icone:[1,2],forma:[1,1]};
export function problemaGeometria(layout:LayoutVisual):string{
 for(const mode of ['desktop','mobile'] as ModoTela[]){const cols=mode==='desktop'?12:4,rows=layout.grade[mode].linhas;if(!Number.isInteger(rows)||rows<8||rows>160)return 'A altura da área deve ficar entre 8 e 160 linhas.';
  for(const n of layout.elementos){const p=n[mode],min=minimo[n.tipo];if(Object.values(p).some(v=>!Number.isInteger(v))||p.x<0||p.y<0||p.w<min[0]||p.h<min[1]||p.x+p.w>cols||p.y+p.h>rows)return `${n.nome}: ajuste posição e tamanho na prévia ${mode==='desktop'?'de computador':'de celular'}.`;}
  const content=layout.elementos.filter(n=>n.tipo!=='forma');for(let i=0;i<content.length;i++)for(let j=i+1;j<content.length;j++){const a=content[i][mode],b=content[j][mode];if(a.x<b.x+b.w&&b.x<a.x+a.w&&a.y<b.y+b.h&&b.y<a.y+a.h)return `${content[i].nome} e ${content[j].nome} se sobrepõem na prévia ${mode==='desktop'?'de computador':'de celular'}.`;}
 }return '';
}
export function encontrarEspaco(layout:LayoutVisual,mode:ModoTela,w:number,h:number):Posicao|null{const cols=mode==='desktop'?12:4;for(let y=0;y<=layout.grade[mode].linhas-h;y++)for(let x=0;x<=cols-w;x++){const p={x,y,w,h};if(!layout.elementos.some(n=>{const q=n[mode];return n.tipo!=='forma'&&p.x<q.x+q.w&&q.x<p.x+p.w&&p.y<q.y+q.h&&q.y<p.y+p.h}))return p;}return null;}
// Volatile, account-bound checkpoint. Never stored in localStorage or the device queue.
export type MemoriaEditor={owner:string;aberto:boolean;perfil:string;layout:LayoutVisual|null;revisao:number;sujo:boolean;modo:ModoTela;selecionado:string};
export type BufferEditor={current:MemoriaEditor|null};
export function donoEditor(){return typeof document==='undefined'?'':document.cookie.split('; ').find(c=>c.startsWith('coopema_offline_owner='))?.split('=')[1]||'';}
