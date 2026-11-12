import type {Contexto} from './contracts';

type Grupo = Contexto['menu'][number];
type ItemMenu = Grupo['itens'][number];
const ordem = ['Rotina', 'Pedidos', 'Recibos', 'Financeiro e fiscal', 'Campo', 'Cooperados', 'Gestão'];

export function menuEstiloB(originais: Contexto['menu']): Contexto['menu'] {
  const grupos = new Map<string, ItemMenu[]>();
  function adicionar(grupo: string, item: ItemMenu) {
    grupos.set(grupo, [...(grupos.get(grupo) || []), item]);
  }
  for (const grupo of originais) for (const item of grupo.itens) {
    const href = item.href;
    if (href === '/app/recibos/') {
      for (const [etapa, titulo] of [['preparar', 'Preparar'], ['conferir', 'Conferir'], ['emitir', 'Emitir e acompanhar']]) {
        adicionar('Recibos', {...item, titulo, href: href + '?etapa=' + etapa});
      }
    } else if (href === '/app/' || href === '/app/fila/') {
      adicionar('Rotina', {...item, titulo: href === '/app/' ? 'Início' : 'Fila do aparelho'});
    } else if (href.startsWith('/app/gestao/') || href.startsWith('/app/auditoria/') || href.startsWith('/app/cadastros/') || href.includes('/cadastros/equipe/')) {
      adicionar('Gestão', {...item, titulo: href === '/app/gestao/' ? 'Gestão' : href === '/app/cadastros/' ? 'Cadastros' : item.titulo});
    } else if (href.startsWith('/app/trator/') || href.startsWith('/app/caderno/')) {
      adicionar('Campo', item);
    } else if (href.startsWith('/app/cooperados/') || href.startsWith('/app/assembleias/') || href.startsWith('/app/atendimento/')) {
      adicionar('Cooperados', {...item, titulo: item.titulo === 'Atendimento e avisos' ? 'Atendimento' : item.titulo});
    } else if (href.startsWith('/app/financeiro/') || href.startsWith('/app/fiscal/')) {
      adicionar('Financeiro e fiscal', {...item, titulo: item.titulo === 'NF-e' ? 'Notas fiscais' : item.titulo});
    } else {
      adicionar('Pedidos', {...item, titulo: item.titulo === 'Pedidos das escolas' ? 'Pedidos' : item.titulo});
    }
  }
  return ordem.filter(titulo => grupos.has(titulo)).map(titulo => ({titulo, itens: grupos.get(titulo)!}));
}

export function atalhosEstiloB(ctx: Contexto): NonNullable<Contexto['mobile']> {
  const originais = ctx.mobile || [{titulo: 'Início', href: '/app/', icone: 'inicio'}, {titulo: 'Menu', href: '#menu', icone: 'menu'}];
  const itens = ctx.menu.flatMap(g => g.itens);
  const menu = {titulo: 'Menu', href: '#menu', icone: 'menu'};
  if (ctx.usuario.cooperado) {
    const caderno = itens.find(i => i.href.startsWith('/app/caderno/portal/'));
    return [{titulo: 'Início', href: '/app/', icone: 'inicio'}, ...(caderno ? [{...caderno, titulo: 'Caderno'}] : []), menu];
  }
  if (ctx.usuario.perfil === 'operador') {
    const agenda = originais.find(i => i.href === '/app/trator/trator/');
    const vistoria = ctx.permissoes.includes('trator.operar') ? [{titulo: 'Vistoria', href: '/app/trator/trator/vistoria/', icone: 'trator'}] : [];
    return [...(agenda ? [agenda] : []), ...vistoria, menu];
  }
  const gestao = itens.find(i => i.href === '/app/gestao/');
  if (gestao) {
    const numeros = ctx.permissoes.includes('gerencial.financeiro') ? [{titulo: 'Números', href: '/app/gestao/numeros/', icone: 'financeiro'}] : [];
    return [{...gestao, titulo: 'Pendências'}, ...numeros, menu];
  }
  return originais;
}
