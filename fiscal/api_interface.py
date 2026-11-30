"""Fiscal task contracts over the native Django views and forms."""
from django import forms
from django.urls import path
from django.http import JsonResponse,Http404,HttpResponse
from pedidos.api_interface import contrato
from pedidos.api_projecao import executar
from pedidos.projecao_interface import publico,esquema,campo,oculto,escolha,acao
from pedidos.perfis import pode
from . import servicos
from .models import Nota,Configuracao,Participante,RegraFiscal,ProgramaEntrega
from .forms import ProdutoFiscalForm
from pedidos.models import Produto
from fornecimentos.models import Empenho
P='/api/v1/fiscal/'
TITULOS={'fiscal_notas':'NF-e — notas de entrada e saída','fiscal_nota_nova':'Preparar uma nota','fiscal_nota':'Nota, documentos e eventos','fiscal_entrada':'Entrada da produção do associado','fiscal_inutilizacoes':'Inutilização de numeração','fiscal_cadastros':'Cadastros fiscais','fiscal_configuracao':'Emitente, ambiente e sequência','fiscal_regras':'Regras fiscais','fiscal_regra':'Regra fiscal','fiscal_regra_nova':'Nova regra fiscal','fiscal_produtos':'Produtos e unidades fiscais','fiscal_participantes':'Destinatários e remetentes','fiscal_participante':'Cadastro do destinatário','fiscal_participante_novo':'Novo destinatário','fiscal_nota_empenho':'Nota do empenho','fiscal_programas':'Programas das entregas'}

def construir(request,match,c):
    name=match.url_name;url=P+match.route if '<' not in match.route else P+request.path.removeprefix(P)
    url=request.path+('?' + request.GET.urlencode() if request.GET else '')
    actions=[];files=[];links=[];filtros=[];can=pode(request.user,'fiscal.emitir');config=pode(request.user,'fiscal.configurar')
    def add(t,fields=(),a='',u=url,e='O documento selecionado e seus dados serão revalidados pelo Django antes de gravar.'):actions.append(acao(t,u,fields,a,e))
    if name=='fiscal_notas':
        filtros=[campo('q','Buscar',request.GET.get('q','')),escolha('participante','Participante',Participante.objects.all(),request.GET.get('participante','')),campo('situacao','Situação',request.GET.get('situacao',''),tipo='select',opcoes=[{'id':k,'rotulo':v} for k,v in Nota.STATUS]),campo('tipo','Entrada ou saída',request.GET.get('tipo',''),tipo='select',opcoes=[{'id':'0','rotulo':'Entrada'},{'id':'1','rotulo':'Saída'}]),campo('de','Desde',request.GET.get('de',''),tipo='date'),campo('ate','Até',request.GET.get('ate',''),tipo='date')]
        if can:links.append({'titulo':'Preparar nova nota','url':'/app/fiscal/notas/nova/?tipo=1'})
    if name=='fiscal_nota_nova':
        filtros=[campo('tipo','Tipo da nova nota',str(c.get('tipo') if c.get('tipo') is not None else ''),tipo='select',opcoes=[{'id':1,'rotulo':'Saída'},{'id':0,'rotulo':'Entrada'}])]
        if can and c.get('tipo') is not None:add('Criar rascunho',[oculto('tipo',c['tipo']),*esquema(c['form'])])
        if c.get('tipo')==1:links += [{'titulo':'Nota da SMED a partir dos recibos da semana','url':'/nota-da-smed/'},{'titulo':'Uma nota para várias entregas de uma escola','url':'/nota-dos-pedidos/'}]
        if can and c.get('tipo')==1:
            add('Gerar do pedido',[escolha('pedido','Pedido de origem',c.get('pedidos',[])),escolha('regra','Regra de saída',c['regras'])],u=P+'notas/gerar/pedido/')
        if c.get('cooperados') is not None:links += [{'titulo':'Entregas de '+str(x),'url':'/app/fiscal/notas/entrada/'+str(x.pk)+'/'} for x in c['cooperados']]
    if name=='fiscal_entrada' and can:add('Gerar nota de entrada',[oculto('cooperado',c['cooperado'].pk),escolha('entrega','Fornecimentos recebidos',c['entregas'],multiplo=True),escolha('regra','Regra de entrada',c['regras'])],u=P+'notas/gerar/entrada/')
    if name=='fiscal_entrada' and can and c.get('notas_produtor'):add('Uma contranota para várias notas do produtor',[oculto('cooperado',c['cooperado'].pk),escolha('nota_produtor','Notas do produtor (aprovadas, sem contranota)',c['notas_produtor'],multiplo=True),escolha('regra','Regra de entrada',c['regras'])],u=P+'notas/gerar/notas-produtor/',e='Os itens são as entregas conferidas ligadas às notas marcadas; cada nota entra como referência.')
    if name=='fiscal_nota':
        n=c['nota'];effect=f'Nota {n.pk}; número {n.numero or "ainda não reservado"}; estado {n.get_status_display()}; chave {n.chave or "ainda não gerada"}. '
        def nota(t,fs=(),a='',e=''):add(t,fs,a,e=effect+(e or 'Confirme a ação após conferir o documento e o efeito.'))
        if can and n.editavel():
            nota('Salvar dados da nota',esquema(c['nota_form']),'dados');nota('Incluir item',esquema(c['item_form']),'item');nota('Referenciar nota do produtor',esquema(c['nfp_form']),'nfp')
            for i in c['itens']:nota('Retirar item '+str(i.pk),[oculto('item',i.pk)],'remover')
            for r in c['referencias_produtor']:nota('Retirar referência '+str(r.pk),[oculto('referencia',r.pk)],'nfp_remover')
            nota('Numerar, assinar e validar',a='preparar',e='Esta ação reserva numeração e gera XML assinado. Não transmite por leitura ou prévia.')
        if can and n.status==Nota.PRONTA and n.transmitida_em is None and (n.tipo_emissao==6)!=bool(Configuracao.atual().contingencia_inicio):
            nota('Assinar de novo '+('em contingência (SVC-AN)' if Configuracao.atual().contingencia_inicio else 'para a SEFAZ-RS'),a='reassinar',e='A nota nunca foi transmitida: mesmo número, nova chave com o tipo de emissão atual.')
        if can and n.status==Nota.PRONTA:nota('Transmitir nota'+(' novamente' if n.transmitida_em else ''),a='transmitir',e='Transmissão é ação explícita. Após resposta incerta o serviço consulta e reconcilia antes de reenviar.')
        if can and n.chave:nota('Consultar situação da nota',a='consultar',e='A consulta é explícita e pode recuperar autorização e seu efeito financeiro nativo.')
        if can and n.cancelavel():nota('Cancelar nota',[campo('justificativa','Justificativa',tipo='textarea',obrigatorio=True)],'cancelar',e='Cancelamento fiscal e efeito financeiro nativo; não apaga XML autorizado.')
        if can and n.status==Nota.AUTORIZADA:
            nota('Registrar carta de correção',[campo('texto','Texto da correção',tipo='textarea',obrigatorio=True)],'carta')
            nota('Criar devolução',[escolha('regra','Operação de devolução',c['devolucoes'])],'devolucao')
        if can and n.status in (Nota.AUTORIZADA,Nota.CANCELADA) and n.xml_autorizado:
            ult=n.envios.first()
            nota('Enviar XML e DANFE por e-mail'+(f' (último: {ult.para} em {ult.enviado_em:%d/%m/%Y %H:%M}{" — falhou" if ult.erro else ""})' if ult else ''),
                 [campo('para','E-mail(s) do destinatário',n.participante.email or '',obrigatorio=True)],'email',
                 e='Envia o XML autorizado e o DANFE em anexo para os e-mails informados (até 5, separados por vírgula). O envio fica registrado.')
        if can and n.excluivel():nota('Excluir rascunho ou nota não transmitida',a='excluir',e='A exclusão segue o serviço nativo, inclusive eventual liberação da última numeração.')
        for label,path,valid in [('XML selecionado',f'notas/{n.pk}/xml/',n.xml_autorizado or n.xml),('DANFE',f'notas/{n.pk}/danfe.pdf',n.xml_autorizado and n.status in (Nota.AUTORIZADA,Nota.CANCELADA)),('XML do cancelamento',f'notas/{n.pk}/xml/cancelamento/',n.xml_cancelamento)]:
            if valid:files.append({'titulo':label,'url':P+path})
        files += [{'titulo':f'XML carta {x.sequencia}','url':P+f'notas/{n.pk}/cce/{x.sequencia}/xml/'} for x in c['cartas']]
        seen=set()
        import hashlib
        for h in n.history.all():
            raw=h.xml_autorizado or h.xml
            digest=hashlib.sha256(raw.encode()).hexdigest() if raw else ''
            if digest and digest not in seen:
                seen.add(digest);files.append({'titulo':f'Versão XML {h.history_id} · {digest[:12]}','url':P+f'notas/{n.pk}/versoes/{h.history_id}/xml/'})
        links += [{'titulo':'Nota '+str(x),'url':f'/app/fiscal/notas/{x}/'} for x in (c.get('anterior'),c.get('proxima')) if x]
    if name=='fiscal_inutilizacoes':
        if can:add('Inutilizar faixa',[campo('serie','Série',str(Configuracao.atual().serie),obrigatorio=True),campo('inicio','Número inicial',obrigatorio=True),campo('fim','Número final',obrigatorio=True),campo('justificativa','Justificativa',tipo='textarea',obrigatorio=True)])
        files += [{'titulo':'XML da inutilização '+str(x.pk),'url':P+f'notas/inutilizacoes/{x.pk}/xml/'} for x in c['inutilizacoes'] if x.xml]
    if name=='fiscal_configuracao':
        if config:add('Salvar configuração',esquema(c['form']))
        if can:add('Testar conexão explicitamente',u=P+'notas/testar-conexao/',e='Consulta de status do ambiente fiscal selecionado. Esta ação acessa a SEFAZ e exige permissão.')
        if can:add('Testar conexão com a contingência SVC-AN',[oculto('autorizador','svc-an')],u=P+'notas/testar-conexao/',e='Consulta de status da SVC-AN (Ambiente Nacional), sem efeito fiscal.')
        cfg=Configuracao.atual()
        if config and not cfg.contingencia_inicio:add('Ligar contingência SVC-AN (SEFAZ-RS fora do ar)',[oculto('acao','entrar'),campo('justificativa','Motivo (15 a 256 caracteres)',tipo='textarea',obrigatorio=True)],u=P+'notas/contingencia/',e='As próximas notas assinadas saem pela SVC-AN (tipo de emissão 6). Cancelamento e CC-e continuam pela SEFAZ-RS. Fica no histórico.')
        if config and cfg.contingencia_inicio:add(f'Encerrar contingência SVC-AN (ligada em {cfg.contingencia_inicio:%d/%m/%Y %H:%M})',[oculto('acao','sair')],u=P+'notas/contingencia/',e='As notas voltam a sair pela SEFAZ-RS. Não encerra se houver nota enviada à SVC-AN sem resposta.')
    if name in ('fiscal_regra','fiscal_regra_nova') and config:add('Salvar regra fiscal',esquema(c['form']))
    if name in ('fiscal_participante','fiscal_participante_novo') and can:add('Salvar destinatário',esquema(c['form']))
    if name=='fiscal_produtos':
        from .models import ProdutoFiscal
        c['classificacoes_fiscais']=ProdutoFiscal.objects.select_related('produto')
    if name=='fiscal_regras' and config:links.append({'titulo':'Nova regra fiscal','url':'/app/fiscal/notas/regras/nova/'})
    if name=='fiscal_participantes' and can:links.append({'titulo':'Novo destinatário avulso','url':'/app/fiscal/notas/destinatarios/novo/'})
    if name=='fiscal_produtos' and can:
        for p in c['produtos']:
            from .models import ProdutoFiscal
            f=ProdutoFiscalForm(instance=getattr(p,'fiscal',None) or ProdutoFiscal(produto=p));add('Dados fiscais: '+str(p),[oculto('produto',p.pk),*esquema(f)])
    if name=='fiscal_programas' and config:add('Cadastrar programa de entrega',esquema(c['form']))
    if name=='fiscal_nota_empenho':
        filtros=[escolha('empenho','Empenho',c['empenhos'],request.GET.get('empenho','')),campo('de','Desde',request.GET.get('de',''),tipo='date'),campo('ate','Até',request.GET.get('ate',''),tipo='date')]
        if can and c.get('empenho'):add('Gerar nota do empenho',[oculto('empenho',c['empenho'].pk),oculto('de',c['inicio']),oculto('ate',c['fim']),escolha('entrega','Entregas do período',c['entregas'],multiplo=True),escolha('regra','Operação de saída',c['regras']),escolha('programa','Programa da entrega',c['programas']),campo('entrega_em','Data da entrega',tipo='date'),campo('recibos','Recibos e fonte',tipo='textarea')])
    if name=='fiscal_participantes' and can:
        links += [{'titulo':'Cadastrar fiscal de '+str(x),'url':'/app/fiscal/notas/destinatarios/novo/?'+key+'='+str(x.pk)} for key,keyc in [('cooperado','cooperados_sem'),('cliente','clientes_sem')] for x in c[keyc]]
    if c.get('configuracao'):c['emitente_configurado']=c['configuracao']
    safe={k:v for k,v in c.items() if k not in ('form','item_form','nota_form','nfp_form','grupos','area','aba','anos','meses_ano','nomes_meses','destinos') and not isinstance(v,forms.BaseForm)}
    if 'pagina' in safe:safe['notas']=list(safe.pop('pagina').object_list)
    return {'versao':1,'titulo':TITULOS.get(name,'Fiscal'),'dados':publico(safe),'acoes':actions,'arquivos':files,'links':links,'filtros':filtros,'simulado':bool(__import__('django.conf',fromlist=['settings']).settings.COOPEMA_TRANSPORTE_SIMULADO) if hasattr(__import__('django.conf',fromlist=['settings']).settings,'COOPEMA_TRANSPORTE_SIMULADO') else False,'paginacao':{'pagina':c['pagina'].number,'paginas':c['pagina'].paginator.num_pages,'total':c['pagina'].paginator.count} if 'pagina' in c else None}

@contrato(metodo=('GET','POST'),permissao='fiscal.ver')
def interface(request,caminho='notas/'):
    return executar(request,'fiscal',caminho,construir)
@contrato(permissao='fiscal.ver')
def versao(request,pk,historico):
    from django.shortcuts import get_object_or_404
    n=get_object_or_404(Nota,pk=pk);h=get_object_or_404(n.history,history_id=historico);raw=h.xml_autorizado or h.xml
    if not raw:raise Http404
    r=HttpResponse(raw,content_type='application/xml; charset=utf-8');r['Content-Disposition']=f'attachment; filename="nota-{pk}-versao-{historico}.xml"';return r
@contrato(permissao='fiscal.ver')
def participante_consulta(request,pk):
    from django.shortcuts import get_object_or_404
    p=get_object_or_404(Participante,pk=pk)
    return JsonResponse({'versao':1,'titulo':'Destinatário e origem','dados':{'participante':publico(p)},'acoes':[],'links':[{'titulo':'Editar destinatário','url':f'/app/fiscal/notas/destinatarios/{pk}/'}] if pode(request.user,'fiscal.emitir') else []})
urlpatterns=[path('notas/destinatarios/<int:pk>/consulta/',participante_consulta),path('notas/<int:pk>/versoes/<int:historico>/xml/',versao),path('',interface),path('<path:caminho>',interface)]
