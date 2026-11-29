import type {Acao,Campo,Registro} from '../components/recibos-comum';
import {lista,registro,texto} from '../components/recibos-comum';

const txt=(nome:string,label:string,valor='',obrigatorio=true):Campo=>({nome,label,valor,obrigatorio});
const motivo=(min=10):Campo=>({...txt('motivo','Motivo e fonte da decisão'),tipo:'textarea',ajuda:`Explique a decisão e sua fonte; no mínimo ${min} caracteres.`});
const oculto=(nome:string,valor:unknown):Campo=>({nome,label:nome,tipo:'hidden',valor:String(valor??'')});
const escolha=(nome:string,label:string,opcoes:Registro[],valor='',obrigatorio=true):Campo=>({nome,label,tipo:'select',opcoes,valor,obrigatorio});
const upload=(nome:string,label:string,aceita?:string,multiplo=false):Campo=>({nome,label,tipo:'file',aceita,multiplo});
const dataCampo=(nome:string,label:string,valor=''):Campo=>({nome,label,tipo:'date',valor});
const decimal=(nome:string,label:string,valor=''):Campo=>({...txt(nome,label,valor),ajuda:'Use vírgula ou ponto decimal. O servidor valida precisão e limites.'});
const perf=(p:string[],key:string)=>p.includes('recibos.'+key);

export function acoesRecibos(recurso:string,id:string|undefined,d:Registro,p:string[],query:string):Acao[]{
  const op=registro(d.opcoes),opts=(n:string)=>lista(op[n]);
  const redeData=registro(d.contexto),data=String(redeData.data||'');
  const a:Acao[]=[];
  const add=(id:string,titulo:string,botao:string,acao:string,campos:Campo[],confirmacao?:string,extra:Partial<Acao>={})=>a.push({id,titulo,botao,acao,campos,confirmacao,...extra});
  const ir=(base:string,key:string)=>(r:Registro)=>'/app/recibos/'+base+'/'+String(registro(r[key]).id)+'/'+query;
  if(recurso==='importacoes'&&!id&&perf(p,'importar'))add('receber-consolidada','Receber consolidada ou cadastro','Receber arquivo','receber',[
    escolha('tipo','Tipo da planilha',lista(d.tipos)),upload('arquivo','Planilha .xlsx','.xlsx')],undefined,{destino:ir('importacoes','importacao')});
  if(recurso==='importacoes'&&id&&perf(p,'importar')){
    const i=registro(d.importacao),plano=registro(d.plano);
    if(i.tipo!=='smed'&&i.status==='pendente'){
      const nomes=lista(plano.nao_identificadas);
      if(nomes.length)add('confirmar-nomes','Confirmar escolas da consolidada','Confirmar nomes','nomes',nomes.map((n,k)=>escolha('nome_'+k,`“${texto(n.nome)}” corresponde à escola`,opts('escolas'),'',false)),undefined,{coletar:f=>f.set('nomes',JSON.stringify(nomes.flatMap((n,k)=>f.get('nome_'+k)?[{nome:n.nome,escola:f.get('nome_'+k)}]:[])))});
      const confirmar=lista(plano.confirmar);
      add('aplicar-importacao','Aplicar planilha conferida','Aplicar planilha','aplicar',[
        ...confirmar.map((n,k)=>escolha('decisao_'+k,`Identidade da escola “${texto(n.escola)}”`,[
          {id:'nova',rotulo:'É outra escola: criar'},...((Array.isArray(n.parecidas)?n.parecidas:[]).map(v=>({id:'igual:'+v,rotulo:'É a mesma escola da planilha: '+v}))),...opts('escolas')])),
        {...motivo(),obrigatorio:false}], 'Aplicar a programação ou cadastro desta planilha? O servidor verifica pendências, ajustes e recibos antes de gravar.',
        {coletar:f=>f.set('decisoes',JSON.stringify(Object.fromEntries(confirmar.map((n,k)=>[String(n.escola),f.get('decisao_'+k)]).filter(([,v])=>!!v))))});
      add('descartar-importacao','Descartar recebimento','Descartar planilha','descartar',[],'Descartar a importação? O arquivo original continuará guardado.');
    }
  }
  if(recurso==='smed'&&!id&&perf(p,'importar'))add('receber-lote','Receber fontes originais da SMED','Receber lote','receber',[
    {nome:'competencia',label:'Competência',tipo:'month',valor:data.slice(0,7)},txt('descricao','Descrição do lote','',false),
    upload('arquivos','Planilhas .xlsx ou ZIP','.xlsx,.zip',true)],undefined,{destino:ir('smed','lote')});
  if(recurso==='smed'&&id&&perf(p,'importar')){
    const plano=registro(d.plano),lote=registro(d.lote),arquivos=lista(plano.arquivos);
    if(lote.status==='pendente'){
      for(const arq of arquivos){
        const i=registro(arq.importacao),leitura=registro(arq.leitura);
        if(i.status!=='pendente')continue;
        for(const dia of lista(arq.datas).filter(v=>v.situacao==='pendente')){
          const colunas=Object.entries(registro(leitura.colunas)).map(([key,c])=>({id:key,rotulo:texto(registro(c).rotulo)+' · soma '+texto(registro(c).soma)}));
          const arr=[{id:'armazenado',rotulo:'Valor armazenado, sem arredondar'},...(registro(dia.simulacao).pode_arredondar?[{id:'inteiro_mais_proximo',rotulo:'Inteiro mais próximo por escola (proposta)'}]:[])];
          add('decidir-'+i.id+'-'+dia.data,'Decidir coluna: '+texto(i.nome_original)+' · '+texto(dia.data),'Registrar decisão','decidir',[
            oculto('importacao',i.id),oculto('dia_decisao',dia.data),escolha('multiplicador','Coluna da planilha',colunas),escolha('arredondamento','Regra do valor',arr),motivo()],
            'Registrar esta escolha explícita de coluna e arredondamento? Confira a simulação e a fonte antes de confirmar.');
        }
        add('descartar-'+i.id,'Descartar fonte: '+texto(i.nome_original),'Descartar esta fonte','descartar',[oculto('importacao',i.id),motivo()],'Descartar apenas esta fonte? O original será preservado.');
      }
      const nomes=lista(plano.nao_identificadas),produtos=Array.isArray(plano.produtos_faltando)?plano.produtos_faltando:[];
      if(nomes.length||produtos.length)add('correspondencias','Confirmar correspondências explícitas','Confirmar nomes selecionados','nomes',[
        ...nomes.map((n,k)=>escolha('nome_'+k,`Escola “${texto(n.nome)}”`,opts('escolas'),'',false)),
        ...produtos.map((n,k)=>escolha('produto_'+k,`Produto “${texto(n)}”`,opts('produtos'),'',false))],undefined,{coletar:f=>{
          f.set('nomes',JSON.stringify(nomes.flatMap((n,k)=>f.get('nome_'+k)?[{nome:n.nome,escola:f.get('nome_'+k)}]:[])));
          f.set('produtos',JSON.stringify(produtos.flatMap((n,k)=>f.get('produto_'+k)?[{nome:n,produto:f.get('produto_'+k)}]:[])));
        }});
      if(perf(p,'aprovar'))add('aplicar-lote','Aprovar programação do lote','Aprovar e aplicar','aplicar',[
        ...arquivos.filter(arq=>registro(arq.importacao).substitui_id).map(arq=>escolha('escopo_'+registro(arq.importacao).id,'Escopo: '+texto(registro(arq.importacao).nome_original),[{id:'datas',rotulo:'Só as datas da planilha nova'},{id:'tudo',rotulo:'Cronograma inteiro; datas removidas serão excluídas'}],'datas')),
        {...motivo(),obrigatorio:false}], 'Aprovar e gravar a programação do lote? O servidor refaz o plano e bloqueia pendências e conflitos com ajustes/documentos emitidos.',{coletar:f=>f.set('escopos',JSON.stringify(Object.fromEntries([...f.entries()].filter(([k])=>k.startsWith('escopo_')).map(([k,v])=>[k.slice(7),v]))))});
    }
  }
  if(recurso==='alteracoes'&&!id&&perf(p,'importar'))add('receber-alteracao','Receber determinação da SMED','Guardar documento','receber',[
    dataCampo('semana','Data da entrega',data),txt('fonte','Fonte do documento'),upload('documento','Documento original','.doc,.docx,.pdf,.odt,.txt,.eml,.msg,.png,.jpg,.jpeg')],undefined,{destino:ir('alteracoes','alteracao')});
  if(recurso==='alteracoes'&&id&&perf(p,'importar')){
    add('propor-alteracao','Propor determinação','Registrar proposta','propor',[
      escolha('tipo','Tipo de determinação',lista(d.tipos)),escolha('escola','Escola',opts('escolas')),escolha('modalidade','Modalidade',opts('modalidades'),'',false),
      escolha('produto','Produto',opts('produtos'),'',false),{...decimal('fator','Fator de redução (ex.: 0,5)'),obrigatorio:false},
      {...decimal('quantidade','Quantidade a fixar'),obrigatorio:false},{nome:'texto',label:'Trecho do documento que determina a alteração',tipo:'textarea'}]);
    for(const i of lista(d.itens).filter(v=>v.status==='proposta'&&v.origem==='assistente'))add('produto-'+i.id,
      'Corrigir produto da determinação #'+i.id+(i.produto_lido?' ("'+String(i.produto_lido)+'")':''),'Corrigir produto','produto',
      [oculto('item',i.id),escolha('produto','Produto certo',opts('produtos'))],
      'O nome como veio escrito fica confirmado para esta rede e vale nas próximas leituras e planilhas. Confirma?');
    if(perf(p,'aprovar'))for(const i of lista(d.itens).filter(v=>v.status==='proposta'))for(const acao of ['aplicar','descartar'])add(acao+'-'+i.id,
      (acao==='aplicar'?'Aplicar':'Descartar')+' determinação #'+i.id,acao==='aplicar'?'Aplicar determinação':'Descartar proposta',acao,[oculto('item',i.id)],
      `Confirma ${acao} a determinação #${i.id}? ${acao==='aplicar'?'A programação será revalidada; recibo emitido impede alteração.':'A proposta fica preservada, sem mudar a programação.'}`);
  }
  if(recurso==='configuracao'&&perf(p,'configurar')){
    add('rotulo','Relacionar grupo à modalidade','Confirmar rótulo','rotulo',[txt('grupo','Grupo da planilha'),escolha('modalidade','Modalidade',opts('modalidades')),motivo()]);
    add('programa','Definir programa da NF-e','Definir programa','programa',[escolha('modalidade','Modalidade',opts('modalidades')),escolha('programa','Programa existente',opts('programas'),'',false),txt('novo_programa','Ou nome do novo programa','',false),motivo()],'Confirma o vínculo de programa com base na fonte informada? Isto não comprova a NF-e nem homologa tributos.');
    add('unidade','Registrar equivalência já aprovada','Aceitar unidade','unidade',[escolha('preco','Preço da rede',lista(d.precos)),txt('unidade','Unidade da planilha'),motivo()],'O servidor só aceita equivalências já aprovadas para esta rede e produto; não converte quilos em unidades.');
    add('preco','Cadastrar preço com fonte','Cadastrar preço','preco',[escolha('produto','Produto',opts('produtos')),escolha('modalidade','Modalidade (vazia = preço geral)',opts('modalidades'),'',false),txt('unidade','Unidade contratada'),decimal('preco','Preço unitário em reais'),dataCampo('inicio','Vigente desde',data),motivo()]);
    if(d.pode_rota_vinculo)add('rota-vinculo','Definir rota da escola por modalidade','Definir rota do vínculo','rota_vinculo',[escolha('vinculo','Vínculo escola × modalidade',lista(d.vinculos)),escolha('rota','Rota',opts('rotas')),motivo()],'Atualizar o vínculo e somente as entregas que seguiam sua rota anterior? Recibos emitidos e rotas alteradas manualmente serão preservados.');
  }
  if(recurso==='documentos'&&perf(p,'preparar'))add('documentos-semana','Registrar empenhos e NFs da semana','Registrar documentos','salvar',[
    escolha('modalidade','Modalidade',opts('modalidades')),txt('empenhos','Empenhos (número/ano separados por ponto e vírgula)','',false),txt('notas','Números das NFs','',false),txt('fonte','Fonte dos documentos')],
    'Registrar o texto dos documentos desta modalidade? Isso não substitui vínculo por Nota/chave, evidência oficial ou conferência fiscal.');
  if(recurso==='entregas'&&id&&perf(p,'preparar')){
    for(const r of lista(d.itens)){
      const i=registro(r.item);
      add('ajustar-'+i.id,'Ajustar quantidade: '+texto(r.produto),'Salvar ajuste','ajustar',[oculto('item',i.id),decimal('quantidade','Quantidade ajustada',String(i.quantidade??'')),motivo()]);
    }
    add('rota-entrega','Trocar rota só desta entrega','Trocar rota','rota',[escolha('rota','Nova rota efetiva',opts('rotas').filter(r=>r.ativa!==false)),motivo()]);
    add('cancelar-entrega','Cancelar entrega','Cancelar entrega','cancelar',[motivo()],'Cancelar a entrega desta escola/modalidade/data? O servidor impede alterar entrega com recibo emitido.');
  }
  if(recurso==='documentos-emitidos'&&id&&perf(p,'anular')&&registro(d.recibo).status==='emitido')add('anular-recibo','Anular recibo nº '+registro(d.recibo).numero,'Anular recibo','anular',[motivo(15)],
    'Confirma anular este recibo? O snapshot e histórico permanecem preservados. Não há devolução de número; qualquer nova emissão deve passar novamente pelo serviço.');
  if(recurso==='modelos'&&perf(p,'modelos')){
    const campos=(m:Registro):Campo[]=>[oculto('modelo',m.id),txt('codigo','Código',String(m.codigo||'')),{nome:'versao',label:'Versão',tipo:'number',min:1,valor:String(m.versao||1)},txt('nome','Nome do modelo',String(m.nome||'')),escolha('renderizador','Modelo gráfico',lista(d.renderizadores),String(m.renderizador||''),false),
      {nome:'configuracao',label:'Configuração do modelo (JSON)',tipo:'textarea',valor:JSON.stringify(m.configuracao||{},null,2),ajuda:'As mesmas opções do cadastro atual. Confira as três vias na prévia antes de publicar.'},
      {...dataCampo('vigencia_inicio','Vigente desde',String(m.vigencia_inicio||'')),obrigatorio:false},{...dataCampo('vigencia_fim','Vigente até',String(m.vigencia_fim||'')),obrigatorio:false},{nome:'observacoes',label:'Observações',tipo:'textarea',obrigatorio:false,valor:String(m.observacoes||'')}];
    if(d.pode_criar)add('novo-modelo','Criar versão de modelo','Salvar nova versão','salvar',campos({}));
    for(const r of lista(d.modelos)){
      const m=registro(r.modelo);
      if(r.pode_editar)add('modelo-'+m.id,'Configurar '+texto(m),'Salvar modelo','salvar',campos(m),'Salvar a configuração desta versão? Os PDFs já emitidos usam o snapshot e continuam preservados.');
      add('publicar-'+m.id,'Publicar '+texto(m),'Publicar modelo','publicar',[oculto('modelo',m.id)],'Publicar esta versão após a conferência visual? O serviço inativa a versão que se sobrepõe nesta rede.');
    }
  }
  if(recurso==='controle-fiscal'){
    const notas=lista(d.notas),docs=lista(d.documentos),rs=lista(d.recibos),notasEscolhas=notas.map(n=>({...n,rotulo:`NF ${n.numero} · série ${n.serie} · ${n.chave}`}));
    if(perf(p,'fiscal.fornecer')){
      add('consultar-nf','Consultar situação da NF selecionada','Consultar situação','consultar',[escolha('nota','Nota fiscal',notasEscolhas)],'Consultar a nota selecionada? O sistema exige fonte oficial configurada e plano de consumo autorizado.');
      add('fornecer-xml','Fornecer XML autorizado ausente','Fornecer XML','fornecer_xml',[escolha('nota','Nota fiscal',notasEscolhas),upload('fonte','XML nfeProc original','.xml'),motivo(15)],'Fornecer um documento ausente? O serviço não substitui XML já existente nem aprova automaticamente sua procedência.');
      add('referencia-nf','Vincular documento semanal à Nota e chave','Registrar vínculo','referenciar',[escolha('documentos','Documentos da modalidade',docs),escolha('nota','Nota fiscal',notasEscolhas),txt('chave','Chave de acesso (44 dígitos)'),upload('fonte','Fonte oficial do vínculo'),motivo(15)],'Confirma este vínculo explícito? A identidade e a fonte serão verificadas e preservadas.');
      add('propor-caso','Propor regularização complementar','Registrar proposta fiscal','propor',[escolha('recibo','Recibo original',rs),escolha('nota','NF original',notasEscolhas),escolha('natureza','Natureza da regularização',[{id:'documental',rotulo:'Regularização documental'},{id:'mercadoria',rotulo:'Devolução efetiva'}]),upload('fonte','Fonte e comprovante'),motivo(15),oculto('idempotencia',d.idempotencia)],'Abrir proposta sem reescrever o recibo original? Este perfil cobre a cadeia original → entrada de devolução emitida pela cooperativa → nova saída.');
    }
    if(perf(p,'fiscal.aprovar'))add('metadados-nf','Regularizar programa e empenho cadastrais','Registrar metadados','metadados',[
      escolha('nota','Nota fiscal',notasEscolhas),escolha('programa','Programa da NF-e',opts('programas')),escolha('empenho','Empenho oficial do comprador',lista(d.empenhos)),upload('fonte','Fonte oficial dos metadados'),motivo(15)],'Alterar apenas programa/empenho cadastrais? A prova anterior será invalidada para nova conferência; XML, identidade e valores continuam preservados.');
    for(const r of lista(d.casos)){
      const c=registro(r.caso),rec=rs.find(x=>x.id===c.recibo_id)||{},nota=notas.find(x=>x.id===c.original_id)||{};
      const itens=(tipo:number)=>notas.filter(n=>n.tipo===tipo && n.id!==c.original_id).flatMap(n=>lista(n.itens).map(i=>({...i,rotulo:'NF '+n.numero+' · '+texto(i.produto)+' · '+i.quantidade+' '+i.unidade})));
      if(c.estado==='pendente'&&perf(p,'fiscal.fornecer'))add('alocar-'+c.id,'Alocar itens da regularização #'+c.id,'Registrar alocação','alocar',[
        oculto('caso',c.id),escolha('linha','Linha do recibo original',lista(rec.linhas_snapshot)),escolha('original','Item da NF original',lista(nota.itens)),escolha('devolucao','Item da entrada de devolução',itens(0)),escolha('nova','Item da nova saída',itens(1)),decimal('quantidade','Quantidade coberta')],
        'Registrar a cobertura proposta desta linha? O servidor confere produto, unidade, referências, quantidades e sobreposição.');
      for(const [acao,estado,perm,label] of [['conferir','pendente','fiscal.conferir','Conferir proposta'],['aprovar','em_analise','fiscal.aprovar','Aprovar regularização'],['reabrir','em_analise','fiscal.conferir','Reabrir para revisão']]){
        if(c.estado===estado&&perf(p,perm))add(acao+'-caso-'+c.id,label+' #'+c.id,label,acao,[oculto('caso',c.id),motivo(15)],'Confirmar esta transição fiscal? O servidor exige o papel correto, separação do proponente e evidências atuais; divergências bloqueiam conclusão.');
      }
    }
  }
  return a;
}
