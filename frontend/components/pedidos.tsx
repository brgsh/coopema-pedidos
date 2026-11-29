'use client';
import {FormEvent,useEffect,useRef,useState} from 'react';
import {api,Contexto,ErroAPI,dinheiro} from '../lib/contracts';
import {Registro,registro,lista,texto,Valor,Tabela,AcoesFiltro} from './recibos-comum';
import PedidosFormulario,{CampoPedido,campos} from './pedidos-formulario';

type Local={partes:string[];query:string};
const nomes:Record<string,string>={clientes:'Escolas e unidades',contratos:'Contratos e cotas',produtos:'Produtos',equipe:'Equipe e acesso',chamadas:'Chamadas públicas'};
const motivo:CampoPedido={nome:'motivo',label:'Motivo do cancelamento',tipo:'textarea',obrigatorio:true,ajuda:'De 15 a 250 caracteres. O motivo e o responsável ficam no histórico.'};
export default function Pedidos({contexto:ctx,expirou}:{contexto:Contexto;expirou:()=>void}){
 const [local,setLocal]=useState<Local|null>(null),[dados,setDados]=useState<Registro|null>(null),[erro,setErro]=useState(''),[mensagem,setMensagem]=useState(''),[epoch,setEpoch]=useState(0),[cred,setCred]=useState<Registro|null>(null);
 const alert=useRef<HTMLDivElement>(null);const equipe=ctx.permissoes.includes('pedidos');
 useEffect(()=>{const ler=()=>setLocal({partes:location.pathname.replace('/app/pedidos','').split('/').filter(Boolean),query:location.search});ler();addEventListener('popstate',ler);return()=>removeEventListener('popstate',ler);},[]);
 const parts=local?.partes||[],kind=parts[0]||(equipe?'equipe':'escola'),id=kind==='pedidos'?parts[1]:kind==='cadastros'?parts[2]:parts[1]==='clientes'?parts[2]:undefined;
 const tipo=parts[1]||'clientes';const formulario=kind==='escola'&&parts.length<=1||kind==='equipe'&&parts[1]==='clientes'&&parts[3]==='pedido';
 const history=kind==='escola'&&parts[1]==='historico'||kind==='equipe'&&parts[1]==='clientes'&&parts[3]!=='pedido';
 const endpoint=kind==='escola'?(history?'escola/historico/':'escola/'):kind==='equipe'?(parts[1]==='clientes'?'equipe/clientes/'+id+'/'+(formulario?'pedido/':'historico/'):'equipe/'):kind==='pedidos'?'pedidos/'+id+'/':kind==='cadastros'?'cadastros/'+tipo+'/'+(id?id+'/':''):kind==='auditoria'?'auditoria/':'credenciais/';
 const url='/api/v1/pedidos/'+endpoint+(local?.query||'');
 useEffect(()=>{
  if(!local||kind==='credenciais')return;const abort=new AbortController();setDados(null);setErro('');
  api<Registro>(url,{signal:abort.signal}).then(setDados).catch(e=>{if(abort.signal.aborted)return;if(e instanceof ErroAPI&&e.status===401)expirou();else setErro((e instanceof Error?e.message:'Não foi possível abrir.')+(e instanceof ErroAPI?' '+Object.values(e.campos).flat().join(' '):''));});
  return()=>abort.abort();
  // Session changes unmount this workspace; API checks the owner again.
  // eslint-disable-next-line react-hooks/exhaustive-deps
 },[url,epoch,local,kind]);
 useEffect(()=>{if(erro)alert.current?.focus();},[erro]);
 const href=(path:string,query=local?.query||'')=>'/app/pedidos/'+path+query;
 const detalhe=(p:Registro)=><a href={href('pedidos/'+p.id+'/')}>Abrir pedido #{String(p.id).padStart(4,'0')}</a>;
 const concluiu=(r:Registro)=>{setMensagem(String(r.mensagem||'Ação registrada.'));if(r.credenciais_disponiveis)setMensagem(String(r.mensagem)+' Abra “Acesso gerado” para consultar.');setEpoch(v=>v+1);};
 function filtro(e:FormEvent<HTMLFormElement>){e.preventDefault();const q=new URLSearchParams();for(const [k,v] of new FormData(e.currentTarget).entries())if(v)q.set(k,String(v));const query=q.size?'?'+q:'';historyReplace(query);}
 function historyReplace(query:string){window.history.pushState(null,'',location.pathname+query);setLocal({...local!,query});setMensagem('');}
 function pagina(n:number){const q=new URLSearchParams(local?.query);q.set('pagina',String(n));historyReplace('?'+q);}
 const pag=registro(dados?.paginacao);
 const form=(titulo:string,acao:string,fs:CampoPedido[],confirmacao?:string,destino?:(r:Registro)=>void,actionUrl=url)=><PedidosFormulario key={titulo+'-'+epoch} titulo={titulo} acao={acao} campos={fs} url={actionUrl} ctx={ctx} botao={acao==='enviar'?'Enviar pedido':acao==='cancelar'?'Cancelar pedido':acao==='af'?'Salvar AF':'Salvar'} confirmacao={confirmacao} concluiu={destino||concluiu} expirou={expirou}/>;
 const docs=(contratos:unknown)=><Tabela rows={lista(contratos)} nome="Contratos disponíveis" colunas={['rotulo','inicio','fim','situacao','tem_arquivo']} acoes={r=><>{r.tem_arquivo?<a target="_blank" rel="noopener" href={'/api/v1/pedidos/contratos/'+r.id+'/arquivo/'}>Abrir contrato assinado</a>:<span>Sem anexo.</span>}</>}/>;
 const titulo=kind==='cadastros'?nomes[tipo]||'Cadastro':kind==='pedidos'?'Detalhe do pedido':kind==='auditoria'?'Auditoria':kind==='credenciais'?'Acesso gerado':formulario?'Pedido da semana':history?'Histórico de pedidos':'Pedidos das escolas';
 return <section className="pedidos-mata">

 <div className="page-heading"><div><span className="eyebrow">Pedidos das escolas · {equipe?'Equipe':ctx.usuario.perfil==='cliente'?'Minha escola':'Consulta autorizada'}</span><h1>{titulo}</h1></div></div>
 <nav className="task-nav" aria-label="Tarefas de Pedidos">
 {equipe?<><a href={href('equipe/','')}>Conferência da equipe</a>{Object.entries(nomes).filter(([k])=>k!=='equipe'||ctx.permissoes.includes('equipe')).map(([k,n])=><a key={k} href={href('cadastros/'+k+'/','')}>{n}</a>)}<a href={href('credenciais/','')}>Acesso gerado</a></>:ctx.usuario.perfil==='cliente'?<><a href={href('escola/','')}>Fazer pedido</a><a href={href('escola/historico/','')}>Meus pedidos</a></>:null}
 {ctx.permissoes.includes('auditoria')&&<a href="/app/auditoria/">Auditoria</a>}
 </nav>
 {erro&&<div className="alert erro" role="alert" tabIndex={-1} ref={alert}>{erro}<button onClick={()=>setEpoch(v=>v+1)}>Tentar novamente</button></div>}
 {mensagem&&<div className="alert success" role="status">{mensagem}</div>}
 {!dados&&!erro&&kind!=='credenciais'&&<p role="status" className="card">Consultando seu acesso e os pedidos…</p>}
 {kind==='credenciais'&&<section className="card"><h2>Consultar acesso uma única vez</h2><p>Somente o acesso criado nesta sessão. Ao abrir, as informações deixam de ficar disponíveis para outra consulta.</p><button onClick={async()=>{try{const r=await api<Registro>('/api/v1/pedidos/credenciais/',{method:'POST',headers:{'X-CSRFToken':ctx.csrf}});setCred(registro(r.credenciais));}catch(e){setErro(e instanceof Error?e.message:'Falha ao abrir.');}}}>Abrir acesso gerado</button>{cred&&<Valor value={Object.keys(cred).length?{nome:cred.nome,usuario:cred.usuario,senha:cred.senha,provisoria:cred.provisoria}:{mensagem:'Nenhum acesso pendente nesta sessão.'}}/>}</section>}
 {dados&&<>
 {formulario&&<>
  <section className="card"><h2>{texto(dados.cliente)}</h2><Valor value={{contrato:registro(dados.contrato).rotulo,entrega:registro(dados.prazo).entrega,prazo_aberto:registro(dados.prazo).aberto}}/>{!!dados.calendario_ensaio&&<p className="alert warning">Calendário fictício do ensaio: {texto(dados.calendario_ensaio)}.</p>}
  <p>{dados.pedido?'Já existe pedido ativo: enviar novamente substitui seus itens no mesmo pedido.':'O pedido só é registrado ao confirmar o envio.'} Não há rascunho salvo automaticamente.</p>
  {lista(dados.ocorrencias_pendentes).length>0&&<p className="alert erro" role="alert">A entrega anterior teve {lista(dados.ocorrencias_pendentes).length} ocorrência(s): {lista(dados.ocorrencias_pendentes).map(o=>texto(registro(o).texto)).join('; ')}. Para fazer o novo pedido, <a href={texto(dados.ocorrencias_url)||'/entregas/escola/'}><strong>dê ciência aqui</strong></a>.</p>}
  {!dados.pode_enviar&&<p className="alert warning">Prazo encerrado. Reabertura: {texto(registro(dados.prazo).reabre_em)}. Contato: {texto(dados.contato)}</p>}</section>
  <Tabela rows={lista(dados.linhas).map(l=>({...l,produto:registro(l.produto).nome,unidade:registro(l.produto).unidade}))} nome="Disponibilidade, cotas e preços" colunas={['produto','unidade','quantidade_contratada','consumido','disponivel','preco_centavos','ja_pedida']}/>
  {!!dados.pode_enviar&&lista(dados.linhas).length>0&&form('Enviar pedido da semana','enviar',[
   ...lista(dados.linhas).map(l=>({nome:'quantidade_'+registro(l.produto).id,label:'Quantidade: '+texto(l.produto),valor:String(l.ja_pedida||''),ajuda:`${texto(registro(l.produto).unidade)} · disponível ${texto(l.disponivel).replace('.',',')} · ${dinheiro(Number(l.preco_centavos))} por unidade. Vazio retira o item.`,obrigatorio:false})),...campos(dados.af_formulario)],'Confirmar as quantidades e enviar? O servidor confere prazo, contrato, preço e saldo. Se já existe pedido ativo desta semana, os itens serão substituídos.',r=>location.assign(href('pedidos/'+registro(r.pedido).id+'/')))}
  {!lista(dados.linhas).length&&<p className="alert warning">Não há produtos disponíveis no contrato para esta entrega. A equipe precisa conferir a vigência e as cotas.</p>}
  {docs(dados.contratos)}
 </>}
 {(history||kind==='equipe'&&!formulario)&&<>
  <form className="card pedidos-filtros" onSubmit={filtro} key={local?.query}>
   <label>Entrega<input type="date" name="entrega" defaultValue={new URLSearchParams(local?.query).get('entrega')||''}/></label>
   <label>Situação<select name="estado" defaultValue={new URLSearchParams(local?.query).get('estado')||''}><option value="">Todas</option><option value="ativo">Ativos</option><option value="cancelado">Cancelados</option></select></label>
   {equipe&&<label>Escola<select name="cliente" defaultValue={new URLSearchParams(local?.query).get('cliente')||''}><option value="">Todas</option>{lista(dados.clientes||[dados.cliente]).map(c=><option key={String(c.id)} value={String(c.id)}>{texto(c)}</option>)}</select></label>}
   {kind==='equipe'&&!history&&<label className="pedido-check">Incluir outras semanas<input type="checkbox" name="todas" value="1" defaultChecked={new URLSearchParams(local?.query).get('todas')==='1'}/></label>}
   <AcoesFiltro botao="Filtrar pedidos" limpar={locationPath(local)}/>
  </form>
  {!!dados.cliente&&<section className="card"><h2>{texto(dados.cliente)}</h2>{equipe&&<a className="button" href={href('equipe/clientes/'+registro(dados.cliente).id+'/pedido/','')}>Fazer pedido em nome da escola</a>}</section>}
  <Tabela rows={lista(dados.pedidos)} nome="Pedidos encontrados" colunas={['id','escola','entrega','status','total_centavos','af_numero','tem_af','motivo_cancelamento']} acoes={detalhe}/>
  {equipe&&<div className="actions"><a href={'/api/v1/pedidos/equipe/'+(history?'clientes/'+registro(dados.cliente).id+'/':'')+'relatorio.xlsx'+(local?.query||'')}>Exportar relatório Excel {history?'desta escola':'geral'}</a><a target="_blank" rel="noopener" href={'/api/v1/pedidos/equipe/guias.pdf'+(local?.query||'')}>Guias da entrega (1 via)</a><a target="_blank" rel="noopener" href={'/api/v1/pedidos/equipe/guias.pdf'+(local?.query?local.query+'&':'?')+'vias=2'}>Guias da entrega (2 vias)</a></div>}
  {history&&docs(dados.contratos)}
  {kind==='equipe'&&!history&&<><section className="card"><h2>Total dos pedidos ativos no filtro</h2><strong>{dinheiro(Number(dados.total_centavos))}</strong><p>{texto(dados.fronteira)}</p></section><Tabela rows={lista(dados.separar)} nome="Produtos para separar"/><Tabela rows={lista(dados.sem_pedido)} nome="Escolas com contrato e sem pedido ativo na entrega" colunas={['nome','ativo']} acoes={c=><><a href={href('equipe/clientes/'+c.id+'/','')}>Histórico da escola</a><a href={href('equipe/clientes/'+c.id+'/pedido/','')}>Fazer pedido pela escola</a></>}/></>}
 </>}
 {kind==='pedidos'&&<>
  <section className="card"><h2>Pedido #{String(registro(dados.pedido).id).padStart(4,'0')} · {texto(registro(dados.pedido).escola)}</h2><Valor value={resumoPedido(registro(dados.pedido))}/><div className="actions">
  <a target="_blank" rel="noopener" href={'/api/v1/pedidos/pedidos/'+id+'/comprovante.pdf'}>Comprovante do pedido (PDF)</a>
  {!!registro(dados.pedido).tem_af&&<a target="_blank" rel="noopener" href={'/api/v1/pedidos/pedidos/'+id+'/af/arquivo/'}>Abrir arquivo da AF</a>}
  {equipe&&<a target="_blank" rel="noopener" href={'/api/v1/pedidos/equipe/pedidos/'+id+'/guia.pdf'}>Guia deste pedido</a>}
  {!!registro(dados.pedido).pode_alterar&&<a href={href(equipe?'equipe/clientes/'+registro(dados.pedido).cliente+'/pedido/':'escola/','')}>Alterar pedido desta semana</a>}
  <a href={href(equipe?'equipe/clientes/'+registro(dados.pedido).cliente+'/':'escola/historico/')}>Voltar ao histórico</a></div><p>Este comprovante pertence ao pedido; ele não é o recibo de entrega do módulo Recibos.</p></section>
  {registro(dados.pedido).status==='ativo'&&<details className="task-operation"><summary>Salvar autorização de fornecimento</summary>{form('Salvar AF do pedido','af',campos(dados.af_formulario),'Salvar o número e o arquivo da AF deste pedido ativo? O documento anterior será substituído se um novo arquivo for escolhido.')}</details>}
  {!!registro(dados.pedido).pode_cancelar&&<details className="task-operation"><summary>Cancelar pedido</summary>{form('Cancelar pedido','cancelar',[motivo],'Confirma cancelar este pedido? Os itens e o motivo ficam no histórico, e o saldo é devolvido. Um pedido novo recebe outro número.')}</details>}
 </>}
 {kind==='cadastros'&&<>
  <form className="card pedidos-filtros" onSubmit={filtro}><label>Buscar<input name="q" defaultValue={new URLSearchParams(local?.query).get('q')||''}/></label><label>Situação<select name="situacao" defaultValue={new URLSearchParams(local?.query).get('situacao')||''}><option value="">Todas</option>{(tipo==='contratos'?['vigentes','futuros','encerrados']:tipo==='produtos'?['ativos','inativos']:['ativos','bloqueados']).map(s=><option key={s} value={s}>{s}</option>)}</select></label><AcoesFiltro botao="Buscar cadastro"/></form>
  <Tabela rows={lista(dados.objetos)} nome={nomes[tipo]||'Cadastros'} acoes={r=><><a href={href('cadastros/'+tipo+'/'+r.id+'/')}>Abrir cadastro</a>{tipo==='clientes'&&<a href={href('equipe/clientes/'+r.id+'/','')}>Pedidos da escola</a>}</>}/>
  {id&&<section className="card"><h2>Cadastro selecionado</h2><Valor value={dados.objeto}/><details><summary>Histórico do cadastro</summary><Valor value={dados.historico}/></details></section>}
  <details className="task-operation" open={Boolean(id||new URLSearchParams(local?.query).get('novo'))}><summary>{id?'Editar cadastro':'Criar cadastro'}</summary>{form(id?'Editar '+(nomes[tipo]||'cadastro'):'Criar '+(nomes[tipo]||'cadastro'),'salvar',campos(dados.formulario),'Salvar os campos deste cadastro? O servidor aplica os mesmos formulários e validações do sistema.',r=>location.assign(href('cadastros/'+tipo+'/'+registro(r.objeto).id+'/','')))}</details>
  {id&&(tipo==='clientes'||tipo==='equipe')&&<>
   <details className="task-operation"><summary>Alterar acesso</summary>{form('Bloquear ou liberar acesso','acesso',[],'Confirma inverter o acesso desta conta? Pedidos e histórico permanecem guardados.')}</details>
   <details className="task-operation"><summary>Gerar nova senha</summary>{form('Gerar nova senha','nova_senha',[],'Confirma gerar nova senha? A senha anterior deixa de funcionar. O novo acesso poderá ser consultado uma única vez.',r=>{concluiu(r);location.assign(href('credenciais/',''));})}</details>
  </>}
  {!!dados.contratos&&<Tabela rows={lista(dados.contratos)} nome="Contratos vinculados" acoes={r=><a href={href('cadastros/contratos/'+r.id+'/','')}>Abrir contrato e cotas</a>}/>}
  {tipo==='contratos'&&id&&<><Tabela rows={lista(dados.cotas)} nome="Cotas, consumo e saldo"/>
   <details className="task-operation"><summary>Editar cotas do contrato</summary>{form('Salvar cotas do contrato','cotas',lista(dados.formulario_cotas).flatMap(l=>[{nome:'ativo_'+registro(l.produto).id,label:'Incluir '+texto(l.produto),tipo:'checkbox',valor:Boolean(l.ativo)},{nome:'quantidade_'+registro(l.produto).id,label:'Cota: '+texto(l.produto),valor:String(l.quantidade)},{nome:'preco_'+registro(l.produto).id,label:'Preço: '+texto(l.produto),valor:String(l.preco)}]),'Salvar as cotas deste contrato? O servidor impede reduzir abaixo do consumo ou remover produto já utilizado.')}</details></>}
  {tipo==='chamadas'&&id&&<>
   <Tabela rows={lista(dados.resumo)} nome="Resumo de cotas da chamada"/>
   <a href={'/api/v1/pedidos/chamadas/'+id+'/planilha.xlsx'}>Exportar planilha de cotas</a> <a href="/documentos-estado/">Ler contratos e AFs com o assistente</a> <a href="/nomes-de-produto/">Nomes de produto dos compradores</a>
   <details className="task-operation"><summary>Adicionar escolas à chamada</summary>{form('Adicionar escolas à chamada','adicionar',[{nome:'clientes',label:'Escolas sem contrato nesta chamada',tipo:'select',multiplo:true,opcoes:lista(dados.clientes_fora)}],'Criar contratos novos com a vigência desta chamada? Nenhum pedido é criado.')}</details>
   <details className="task-operation"><summary>Aplicar preços da chamada</summary>{form('Aplicar preços aos contratos','precos',lista(dados.produtos).map(p=>({nome:'preco_'+p.id,label:'Preço: '+texto(p),obrigatorio:false})),'Aplicar os preços informados às cotas dos contratos? Pedidos já gravados mantêm seu preço.')}</details>
   <details className="task-operation"><summary>Importar planilha de cotas</summary>{form('Importar planilha de cotas','importar',[{nome:'planilha',label:'Planilha XLSX',tipo:'file',obrigatorio:true,aceita:'.xlsx'}],'Aplicar esta planilha à chamada? O servidor valida todas as linhas antes de alterar cotas.')}</details>
  </>}
 </>}
 {kind==='auditoria'&&<Tabela rows={lista(dados.eventos)} nome="Alterações, responsáveis e motivos" colunas={['quando','quem','acao','alvo','detalhes']}/>}
 {!!dados.paginacao&&<nav className="pagination" aria-label="Páginas do servidor"><span>Página {String(pag.pagina)} de {String(pag.paginas)} · {String(pag.total)} registro(s)</span><button disabled={Number(pag.pagina)<=1} onClick={()=>pagina(Number(pag.pagina)-1)}>Anterior</button><button disabled={Number(pag.pagina)>=Number(pag.paginas)} onClick={()=>pagina(Number(pag.pagina)+1)}>Próxima</button></nav>}
 </>}
 </section>;
}
function locationPath(local:Local|null){return '/app/pedidos/'+(local?.partes.length?local.partes.join('/')+'/':'');}

function resumoPedido(p:Registro):Registro{return {escola:p.escola,data:p.data,entrega:p.entrega,status:p.status,total_centavos:p.total_centavos,numero_da_AF:p.af_numero,arquivo_da_AF_disponivel:p.tem_af,...(p.status==='cancelado'?{motivo_cancelamento:p.motivo_cancelamento,cancelado_em:p.cancelado_em,cancelado_por:p.cancelado_por}:{}),itens:lista(p.itens).map(i=>({produto:i.produto,quantidade:i.quantidade,unidade:i.unidade,preco_centavos:i.preco_centavos,subtotal_centavos:i.subtotal_centavos})),historico:p.historico};}
