"""Presentation adapters; all business writes use Django forms/services."""
from datetime import date
from decimal import Decimal
from django import forms
from django.conf import settings
from django.core.exceptions import PermissionDenied,ValidationError
from django.db import models,transaction
from django.db.models import Q
from django.http import Http404,JsonResponse,QueryDict
from django.utils import timezone
from django.urls import reverse
from django.core import signing
from pedidos.api_interface import contrato,corpo,inteiro
from pedidos.api_pedidos import data_iso,dinheiro,esquema as esquema_base,validar,historico as eventos
from pedidos.perfis import pode
from pedidos.servicos import ler_quantidade
from pedidos.models import Produto,ItemPedido
from pedidos import prazo
from cooperados.models import Cooperado,UnidadeProdutiva,GrupoCooperado
from . import servicos as s,preparacao,views
from .models import (Fornecimento,NotaFiscal,Lancamento,Comprador,Empenho,ItemProgramado,Programa,Compromisso,TabelaPreco,PrecoProduto,RegraLimite)
from .forms import (AtribuirForm,NotaFiscalForm,LancamentoForm,CompradorForm,EmpenhoForm,TabelaForm,GrupoForm,ProgramaForm,RegraForm)

PREFIX='/api/v1/fornecimentos/'
def exigir(request,p):
    if not pode(request.user,p):raise PermissionDenied

def entrada(request):
    if request.content_type!='application/json':return request.POST
    out=QueryDict(mutable=True)
    for k,v in corpo(request).items():
        if isinstance(v,list) and k in ('fornecimentos','c','produtos') and all(type(x) in (str,int) for x in v):out.setlist(k,[str(x) for x in v])
        elif v is None:out[k]=''
        elif isinstance(v,bool):out[k]='on' if v else ''
        elif type(v) in (str,int,float):out[k]=str(v)
        else:raise ValidationError('Envie campos simples ou a seleção de objetos autorizada.')
    return out

def obj(model,valor,**scope):return __import__('django.shortcuts',fromlist=['get_object_or_404']).get_object_or_404(model,pk=inteiro(str(valor),'identificador'),**scope)
def coop(request):
    c=getattr(request.user,'cooperado',None)
    if c is None:raise Http404
    for g in (request.GET,entrada(request) if request.method=='POST' else {}):
        if g.get('cooperado') and inteiro(str(g['cooperado']),'cooperado')!=c.pk:raise Http404
    return c

def scoped(request,model):
    return model.objects.all() if pode(request.user,'fornecimentos.ver') else model.objects.filter(cooperado=coop(request))

def esquema(form):
    result=esquema_base(form)
    for f in result:
        if f['nome'] not in form.fields:continue
        field=form.fields[f['nome']];f['label']=str(form[f['nome']].label)
        if isinstance(field,forms.ModelMultipleChoiceField):f.update(multiplo=True,valor=[str(x) for x in (form[f['nome']].value() or [])])
        if isinstance(field,forms.FileField):f['aceita']=field.widget.attrs.get('accept','.pdf,.xml,.jpg,.jpeg,.png')
    return result

def campo(nome,label,valor='',**kw):return {'nome':nome,'label':label,'valor':valor,**kw}
def motivo(label='Motivo'):return campo('motivo',label,tipo='textarea',obrigatorio=True,ajuda='Informe fonte ou justificativa; ao menos 15 caracteres quando houver ajuste/cancelamento.')
def hidden(nome,v):return campo(nome,nome,str(v),tipo='hidden')
def escolha(nome,label,rows,**kw):return campo(nome,label,tipo='select',opcoes=[{'id':x.pk,'rotulo':str(x)} for x in rows],**kw)
def acao(titulo,nome,campos,url=None,confirmacao='Confirma esta ação? O servidor revalida os dados antes de gravar.'):
    return {'titulo':titulo,'acao':nome,'campos':campos,'url':url,'confirmacao':confirmacao}

def publico(x):
    if isinstance(x,models.Model):
        fields={Fornecimento:('data_entrega','status','origem','modalidade','destino','quantidade_solicitada','quantidade_proposta','quantidade_confirmada','quantidade_entregue','quantidade_aceita','preco','taxa','resposta','observacoes','criado_em'),NotaFiscal:('numero','serie','emissao','valor','chave','link','status','parecer','enviada_em'),Lancamento:('data','tipo','valor','descricao'),Comprador:('nome','documento','contato','observacoes','ativo'),Empenho:('numero','inicio','fim','observacoes'),Programa:('sigla','nome','ativo','tem_limite'),TabelaPreco:('nome','inicio','fim','taxa','observacoes'),PrecoProduto:('preco',),RegraLimite:('exercicio','modalidade','limite','alerta_1','alerta_2','bloquear','fundamento'),Cooperado:('nome','situacao'),UnidadeProdutiva:('nome','caf_numero'),GrupoCooperado:('nome','descricao'),Produto:('nome','unidade','ativo'),ItemProgramado:('data_entrega','quantidade'),Compromisso:()}
        d={'id':x.pk,'rotulo':str(x)}
        for f in fields.get(type(x),()):d[f]=getattr(x,f)
        for f in ('cooperado','produto','programa','comprador','grupo','tabela','unidade','criado_por','enviada_por','conferida_por'):
            if getattr(x,f+'_id',None):d[f]=str(getattr(x,f));d[f+'_id']=getattr(x,f+'_id')
        for f in ('arquivo','comprovante'):
            if hasattr(x,f):d['tem_'+f]=bool(getattr(x,f))
        if isinstance(x,Fornecimento):d.update(unidade_produto=x.produto.unidade,quantidade_atual=x.quantidade(),bruto_centavos=dinheiro(x.valor_bruto()),taxa_centavos=dinheiro(x.valor_taxa()),liquido_centavos=dinheiro(x.valor_liquido()),parcial=x.entrega_parcial())
        return d
    if isinstance(x,dict):return {k:publico(v) for k,v in x.items()}
    if isinstance(x,(list,tuple,set,models.QuerySet)):return [publico(v) for v in x]
    return x

def resposta(titulo,**data):return JsonResponse({'versao':1,'titulo':titulo,**publico(data)})
def tabela(titulo,rows,colunas=None):return {'titulo':titulo,'linhas':publico(rows),'colunas':colunas}
def bloco(titulo,dados):return {'titulo':titulo,'dados':publico(dados)}
def historico(x):
    return [{'instante':h.history_date,'autor':str(h.history_user) if h.history_user_id else 'sistema','motivo':h.history_change_reason or '', 'acao':h.history_type,'valores':{f.name:getattr(h,f.attname) for f in x._meta.fields if not isinstance(f,models.FileField)}} for h in x.history.select_related('history_user')]
def contexto(request):
    dia=data_iso(request.GET.get('entrega') or prazo.entrega_atual().isoformat());pr=Programa.objects.filter(ativo=True)
    p=obj(pr,request.GET['programa']) if request.GET.get('programa') else pr.first()
    if not p:raise Http404
    return dia,p

def filtros_ctx(d,p):return [campo('entrega','Data da entrega',d.isoformat(),tipo='date',obrigatorio=True),escolha('programa','Programa',Programa.objects.filter(ativo=True),valor=str(p.pk))]

def demanda_detalhada(d,p):
    rows=[]
    for l in s.demanda_da_entrega(d,p):
        escolas=list(ItemPedido.objects.filter(pedido__status='ativo',pedido__data_entrega=d,pedido__cliente__programa=p,produto_id=l['produto_id']).values('pedido_id','pedido__cliente__nome','quantidade'))
        empenhos=list(ItemProgramado.objects.filter(data_entrega=d,empenho__comprador__programa=p,produto_id=l['produto_id'],quantidade__gt=0).values('empenho__numero','empenho__comprador__nome','quantidade'))
        rows.append({**l,'fontes_escolas':escolas,'fontes_empenhos':empenhos})
    return rows

@contrato(metodo=('GET','POST'),permissao='fornecimentos.ver')
def distribuir(request):
    d,p=contexto(request);g=entrada(request) if request.method=='POST' else None;avisos=[]
    if g is not None:
        exigir(request,'fornecimentos.editar')
        with transaction.atomic():
            preparacao.conferir(g.get('preparacao'),d,p,request.user)
            if g.get('acao')=='atribuir':
                f=AtribuirForm(g);validar(f)
                if f.cleaned_data['data_entrega']!=d or f.cleaned_data['programa']!=p:raise ValidationError('A atribuição deve manter a data/programa da preparação. Atualize o contexto.')
                falta=next((l['falta'] for l in s.demanda_da_entrega(d,p) if l['produto_id']==f.cleaned_data['produto'].pk),Decimal(0))
                fornecimento,avisos=s.atribuir(usuario=request.user,**f.cleaned_data)
                if fornecimento.origem=='pedidos' and fornecimento.quantidade_solicitada>max(Decimal(0),falta):avisos.append('A atribuição manual supera a demanda ainda faltante. O fluxo atual permite essa atribuição; confira origem, quantidade e fonte. O rateio automático permanece limitado à demanda.')
            elif g.get('acao')=='aplicar':
                proposta=s.proposta_da_entrega(d,p);quantidades={}
                validos={f'q_{l["produto_id"]}_{r["cooperado"].pk}':(l['produto'],r['cooperado']) for l in proposta for r in l['rateio']}
                if any(k.startswith('q_') and k not in validos for k in g):raise ValidationError('A seleção do rateio mudou. Reabra a proposta.')
                for k,pair in validos.items():quantidades[pair]=ler_quantidade(g.get(k))
                if not any(v>0 for v in quantidades.values()):raise ValidationError('Informe ao menos uma quantidade positiva para aplicar o rateio.')
                criados,avisos=s.aplicar_rateio(d,p,quantidades,request.user)
            else:raise ValidationError('Ação inválida.')
    token=preparacao.emitir(d,p,request.user);proposta=s.proposta_da_entrega(d,p);actions=[]
    if pode(request.user,'fornecimentos.editar'):
        actions.append(acao('Atribuir fornecimento','atribuir',[hidden('preparacao',token),*esquema(AtribuirForm(initial={'data_entrega':d,'programa':p.pk,'origem':Fornecimento.PEDIDOS}))]))
        if proposta:actions.append(acao('Aplicar rateio revisado','aplicar',[hidden('preparacao',token),*[campo(f'q_{l["produto_id"]}_{r["cooperado"].pk}',f'{l["nome"]} · {r["cooperado"]}',str(r['quantidade']),ajuda=f'{l["unidade"]}; colheita prevista no caderno: {"sem caderno" if r.get("previsto") is None else r["previsto"]}; zero deixa sem atribuição nesta aplicação.') for l in proposta for r in l['rateio']]],confirmacao='Aplicar somente as quantidades revisadas? A demanda, os candidatos, os preços e os limites são revalidados. Dados alterados desde a prévia bloqueiam toda a aplicação.'))
    return resposta('Demanda, distribuição e rateio',filtros=filtros_ctx(d,p),contexto={'data':d,'programa':p},acoes=actions,avisos=avisos,
        tabelas=[tabela('Demanda e origem',demanda_detalhada(d,p),['nome','unidade','pedido','distribuido','falta','fontes_escolas','fontes_empenhos']),tabela('Fornecimentos da entrega',Fornecimento.objects.filter(data_entrega=d,programa=p),['id','data_entrega','cooperado','produto','unidade_produto','status','origem','quantidade_solicitada','quantidade_proposta','quantidade_confirmada','quantidade_entregue','quantidade_aceita','liquido_centavos'])],
        blocos=[bloco('Proposta de rateio — visualizar não grava',proposta)],mensagem='Ação registrada; confira a demanda atualizada.' if g else '',
        explicacao='Cliente/escola, comprador e cooperado têm vínculos distintos. Consulta e proposta não criam atribuição, entrega de Recibos ou NF-e.')

@contrato()
def lista(request,meus=False):
    c=coop(request) if meus else None
    if not meus:exigir(request,'fornecimentos.ver')
    qs=Fornecimento.objects.filter(cooperado=c) if c else Fornecimento.objects.all()
    st=request.GET.get('situacao','andamento' if not meus else '') if not request.GET.get('estados') else ''
    if st=='andamento':qs=qs.filter(status__in=Fornecimento.EM_ANDAMENTO)
    elif st and st!='todos':
        if st not in dict(Fornecimento.STATUS):raise ValidationError('Situação inválida.')
        qs=qs.filter(status=st)
    if request.GET.get('q'):qs=qs.filter(Q(cooperado__nome__icontains=request.GET['q'])|Q(produto__nome__icontains=request.GET['q']))
    if request.GET.get('entrega'):qs=qs.filter(data_entrega=data_iso(request.GET['entrega']))
    if request.GET.get('programa'):qs=qs.filter(programa=obj(Programa,request.GET['programa']))
    from pedidos.filtros_origem import fornecimentos as filtro_origem
    qs=filtro_origem(request,qs)
    from pedidos.api_pedidos import paginar
    rows,pag=paginar(request,qs.select_related('produto','cooperado','programa'))
    return resposta('Meus fornecimentos' if meus else 'Fornecimentos',tabelas=[tabela('Fornecimentos encontrados',rows)],paginacao=pag,
        filtros=[campo('inicio','Entrega a partir de',request.GET.get('inicio',''),tipo='date'),campo('fim','Entrega até',request.GET.get('fim',''),tipo='date'),campo('estados','Situações selecionadas',__import__('pedidos.filtros_origem',fromlist=['estados_selecionados']).estados_selecionados(request),tipo='select',multiplo=True,opcoes=[{'id':k,'rotulo':v} for k,v in Fornecimento.STATUS]),campo('q','Buscar',request.GET.get('q','')),campo('entrega','Data da entrega',request.GET.get('entrega',''),tipo='date'),escolha('programa','Programa',Programa.objects.all(),valor=request.GET.get('programa','')),campo('situacao','Situação',st,tipo='select',opcoes=[{'id':'todos','rotulo':'Todas as situações'},{'id':'andamento','rotulo':'Em andamento'}]+[{'id':k,'rotulo':v} for k,v in Fornecimento.STATUS])])

@contrato(metodo=('GET','POST'))
def detalhe(request,pk):
    with transaction.atomic():
        f=obj(scoped(request,Fornecimento).select_for_update(),pk)
        if request.method=='POST':
            g=entrada(request);a=g.get('acao');q=ler_quantidade(g.get('quantidade'));m=g.get('motivo','')
            if a in ('confirmar','ajuste','recusar'):
                if f.cooperado_id!=coop(request).pk:raise Http404
                s.responder(f,a,quantidade=q,justificativa=m)
            else:
                exigir(request,'fornecimentos.editar')
                if a not in views.ACOES:raise Http404
                views.ACOES[a](f,q,m)
    actions=[]
    if getattr(request.user,'cooperado',None) and request.user.cooperado.pk==f.cooperado_id and f.status==Fornecimento.ATRIBUIDO:
        actions=[acao('Confirmar fornecimento','confirmar',[]),acao('Propor ajuste','ajuste',[campo('quantidade','Quantidade proposta',obrigatorio=True),motivo('Justificativa do ajuste')]),acao('Recusar fornecimento','recusar',[motivo('Justificativa da recusa')])]
    if pode(request.user,'fornecimentos.editar'):
        if f.status=='ajuste':actions.append(acao('Aprovar ajuste proposto','aprovar_ajuste',[]))
        if f.status in ('atribuido','ajuste','confirmado'):actions.append(acao('Alterar quantidade','alterar',[campo('quantidade','Nova quantidade',obrigatorio=True),motivo()]))
        if f.status in ('confirmado','entregue'):actions.append(acao('Registrar entrega','entrega',[campo('quantidade','Quantidade entregue',str(f.quantidade_confirmada or ''),obrigatorio=True),campo('motivo','Observação da entrega',tipo='textarea')]))
        if f.status=='entregue':actions.append(acao('Conferir entrega','conferir',[campo('quantidade','Quantidade aceita',str(f.quantidade_entregue),obrigatorio=True),campo('motivo','Motivo da divergência',tipo='textarea',ajuda='Obrigatório quando aceitar menos que o entregue; ao menos 15 caracteres.')]))
        if f.status in Fornecimento.EM_ANDAMENTO:actions.append(acao('Cancelar fornecimento','cancelar',[motivo()]))
    from caderno.servicos import lotes_possiveis
    return resposta('Fornecimento e histórico',blocos=[bloco('Fornecimento',f),bloco('Histórico de quantidades e decisões',historico(f)),bloco('Consumo e limites da unidade',s.cotas_da_unidade(f.unidade,f.data_entrega.year))],
        tabelas=[tabela('Notas vinculadas',f.notas.all()),tabela('Lotes rastreados', [{'lote':str(l),'origem':str(l.colheita)} for l in f.lotes.select_related('colheita')])],acoes=actions,
        continuidade=[{'titulo':'Vincular lotes no caderno','url':f'/app/caderno/caderno/entregas/{f.pk}/lotes/'}] if pode(request.user,'fornecimentos.editar') else [{'titulo':'Informar lotes da minha entrega','url':f'/app/caderno/portal/pedidos/{f.pk}/lotes/'}] if getattr(request.user,'cooperado',None) and request.user.cooperado.pk==f.cooperado_id and f.status in ('confirmado','entregue','conferido') else [],mensagem='Ação registrada.' if request.method=='POST' else '')

@contrato(metodo=('GET','POST'))
def notas(request,meus=False):
    c=coop(request) if meus else None
    if not meus:exigir(request,'fornecimentos.ver')
    from django.contrib import admin
    pode_cadastrar_equipe=pode(request.user,'fornecimentos.editar') and admin.site._registry[NotaFiscal].has_add_permission(request)
    if request.method=='POST':
        if c is None:
            if not pode_cadastrar_equipe:raise PermissionDenied
            c=obj(Cooperado,entrada(request).get('cooperado'))
        g=entrada(request)
        if g.get('acao')!='enviar':raise ValidationError('Confirme o envio da nota.')
        with transaction.atomic():
            form=NotaFiscalForm(g,request.FILES,cooperado=c);validar(form);n=form.save(commit=False);n.cooperado=c;n.enviada_por=request.user;n.save();form.save_m2m()
        return resposta('Nota enviada',nota=n,mensagem='Nota cadastrada para conferência; não é aprovação fiscal ou lançamento financeiro.')
    qs=NotaFiscal.objects.filter(cooperado=c) if c else NotaFiscal.objects.all();st=request.GET.get('situacao','' if meus else 'enviada')
    if st:
        if st not in dict(NotaFiscal.STATUS):raise ValidationError('Situação inválida.')
        qs=qs.filter(status=st)
    from pedidos.api_pedidos import paginar
    rows,pag=paginar(request,qs.select_related('cooperado'))
    sem_nota=Fornecimento.objects.filter(status__in=(Fornecimento.ENTREGUE,Fornecimento.CONFERIDO),notas__isnull=True)
    if c:sem_nota=sem_nota.filter(cooperado=c)
    actions=[]
    if meus:actions=[acao('Enviar nota do produtor','enviar',esquema(NotaFiscalForm(cooperado=c)))]
    elif pode_cadastrar_equipe:
        escolhido=obj(Cooperado,request.GET['cooperado']) if request.GET.get('cooperado') else None
        if escolhido:actions=[acao('Cadastrar nota pelo titular selecionado','enviar',[hidden('cooperado',escolhido.pk),*esquema(NotaFiscalForm(cooperado=escolhido))])]
    return resposta('Minhas notas do produtor' if meus else 'Notas do produtor',tabelas=[tabela('Notas encontradas',rows),tabela('Fornecimentos sem nota',sem_nota[:200],['id','data_entrega','cooperado','produto','quantidade_atual','unidade_produto','bruto_centavos'])],paginacao=pag,acoes=actions,
        filtros=[campo('situacao','Situação',st,tipo='select',opcoes=[{'id':'','rotulo':'Todas'}]+[{'id':k,'rotulo':v} for k,v in NotaFiscal.STATUS])]+([escolha('cooperado','Titular para novo cadastro',Cooperado.objects.all(),valor=request.GET.get('cooperado',''))] if not meus and pode_cadastrar_equipe else []),
        explicacao='Nota do produtor é cadastro com fonte e vínculos. Não é NF-e de saída nem comprovante de entrega. Dados informados não substituem XML ou comprovante oficial.')

@contrato(metodo=('GET','POST'))
def nota(request,pk):
    with transaction.atomic():
        n=obj(scoped(request,NotaFiscal).select_for_update(),pk)
        if request.method=='POST':
            exigir(request,'fornecimentos.editar');g=entrada(request);st=g.get('status');parecer=g.get('parecer','').strip()
            if st not in ('aprovada','corrigir','rejeitada'):raise ValidationError('Escolha o resultado da conferência.')
            if st!='aprovada' and not parecer:raise ValidationError('Informe o que corrigir ou por que rejeitar a nota.')
            if n.fornecimentos.exclude(cooperado=n.cooperado).exists():raise ValidationError('Há vínculo com outro titular. Reconcile os vínculos antes da conferência.')
            n.status,n.parecer,n.conferida_por=st,parecer,request.user;n._change_reason=parecer[:100] or n.get_status_display();n.save()
    fs=list(n.fornecimentos.all());total=sum((f.valor_bruto() for f in fs),Decimal(0));warnings=[]
    if not fs:warnings.append('Sem fornecimento vinculado. O cadastro atual permite nota sem vínculo; conferir a fonte antes da decisão.')
    if fs and n.valor!=total:warnings.append('Valor da nota difere da soma dos fornecimentos. Confira se há cobertura parcial, documentos complementares ou dado incorreto; a aprovação atual é manual e não reconcilia itens do XML.')
    actions=[]
    if pode(request.user,'fornecimentos.editar'):actions=[acao('Registrar conferência da nota','conferir',[campo('status','Resultado',tipo='select',opcoes=[{'id':v,'rotulo':t} for v,t in NotaFiscal.STATUS if v!='enviada'],obrigatorio=True),campo('parecer','Parecer e fonte',tipo='textarea')])]
    return resposta('Nota do produtor e conferência',blocos=[bloco('Nota',n),bloco('Histórico',historico(n)),bloco('Soma dos fornecimentos',{'bruto_centavos':dinheiro(total),'valor_nota_centavos':dinheiro(n.valor)})],tabelas=[tabela('Itens de fornecimento vinculados',fs)],acoes=actions,avisos=warnings,
        arquivos=[{'titulo':'Abrir arquivo da nota','url':PREFIX+f'notas/{n.pk}/arquivo/'}] if n.arquivo else [],mensagem='Conferência cadastrada; não emite NF-e nem repasse.' if request.method=='POST' else '')

@contrato(metodo=('GET','POST'))
def extrato(request,pk=None):
    if pk is None:c=coop(request)
    else:exigir(request,'fornecimentos.ver');c=obj(Cooperado,pk)
    if request.method=='POST':
        exigir(request,'fornecimentos.editar')
        if pk is None:raise PermissionDenied
        form=LancamentoForm(entrada(request),request.FILES,instance=Lancamento(cooperado=c,criado_por=request.user));validar(form)
        with transaction.atomic():form.save()
    ini=data_iso(request.GET.get('inicio') or f'{timezone.localdate().year}-01-01');fim=data_iso(request.GET.get('fim') or f'{timezone.localdate().year}-12-31')
    if ini>fim:raise ValidationError('Início do período deve ser anterior ao fim.')
    rows,resumo=s.extrato(c,ini,fim);files=[]
    for l in rows:
        if l.get('lancamento') and l['lancamento'].comprovante:files.append({'titulo':'Comprovante '+str(l['lancamento']),'url':PREFIX+f'comprovantes/{l["lancamento"].pk}/'})
    return resposta('Extrato — '+str(c),blocos=[bloco('Resumo do período e saldo acumulado',resumo)],tabelas=[tabela('Movimentos e saldo',rows,['data','tipo','descricao','bruto','taxa','valor','saldo'])],arquivos=files,
        acoes=[acao('Registrar lançamento no extrato','lancar',esquema(LancamentoForm(initial={'data':timezone.localdate()})))] if pk and pode(request.user,'fornecimentos.editar') else [],
        filtros=[campo('inicio','Início',ini.isoformat(),tipo='date'),campo('fim','Fim',fim.isoformat(),tipo='date')],mensagem='Lançamento registrado pelo fluxo atual.' if request.method=='POST' else '')

@contrato()
def arquivo(request,tipo,pk):
    if tipo=='nota':n=obj(scoped(request,NotaFiscal),pk);return views.nota_arquivo(request,nota_id=n.pk)
    if tipo=='comprovante':n=obj(scoped(request,Lancamento),pk);return views.comprovante_arquivo(request,lancamento_id=n.pk)
    if tipo=='empenho':exigir(request,'fornecimentos.ver');return views.empenho_arquivo(request,empenho_id=obj(Empenho,pk).pk)
    raise Http404

@contrato()
def portal(request):
    c=coop(request);_,resumo=s.extrato(c);qs=c.fornecimentos.select_related('produto','programa');hoje=timezone.localdate()
    from atendimento.servicos import avisos_pendentes
    return resposta('Meu trabalho — '+str(c),blocos=[bloco('Resumo financeiro',resumo),bloco('Limites da unidade',s.cotas_da_unidade(c.unidade_principal(),hoje.year)),bloco('Pendências do cadastro',c.pendencias())],
        tabelas=[tabela('Aguardando minha resposta',qs.filter(status='atribuido')),tabela('Ajustes em análise',qs.filter(status='ajuste')),tabela('Próximas entregas',qs.filter(status='confirmado',data_entrega__gte=hoje)[:10]),tabela('Notas a corrigir',c.notas.filter(status='corrigir'))],
        continuidade=[{'titulo':'Cadastro e documentos do associado (Django)','url':reverse('meu_cadastro')},{'titulo':'Avisos e atendimento (Django)','url':reverse('meus_avisos')},{'titulo':'Caderno de campo (Django)','url':reverse('meu_caderno')},{'titulo':'Trator (Django)','url':reverse('meus_servicos')}],
        avisos=[f'{len(avisos_pendentes(c))} aviso(s) pendente(s)',f'{c.solicitacoes.filter(novidade_cooperado=True).count()} resposta(s) nova(s) no atendimento',f'{c.servicos_trator.filter(status="executado").count()} serviço(s) de trator a confirmar'])

CATALOGOS={'compradores':(Comprador,CompradorForm,'fornecimentos.ver','fornecimentos.editar'),'empenhos':(Empenho,EmpenhoForm,'fornecimentos.editar','fornecimentos.editar'),'tabelas':(TabelaPreco,TabelaForm,'configuracao','configuracao'),'grupos':(GrupoCooperado,GrupoForm,'configuracao','configuracao'),'programas':(Programa,ProgramaForm,'configuracao','configuracao'),'limites':(RegraLimite,RegraForm,'configuracao','configuracao')}
@contrato(metodo=('GET','POST'))
def catalogo(request,tipo,pk=None):
    if tipo not in CATALOGOS:raise Http404
    model,fc,read,write=CATALOGOS[tipo]
    # Empenho detail is readable by ver; editing the native form remains editar.
    exigir(request,'fornecimentos.ver' if tipo=='empenhos' and pk else read)
    n=obj(model,pk) if pk else None;g=entrada(request) if request.method=='POST' else None
    form=fc(g,request.FILES or None,instance=n)
    if g is not None:
        exigir(request,write)
        with transaction.atomic():
            a=g.get('acao')
            if a=='salvar':
                validar(form);salvo=form.save(commit=False)
                if tipo=='empenhos' and n is None:salvo.criado_por=request.user
                salvo.save();n=salvo
            elif a=='precos' and tipo=='tabelas' and n:
                # Same validation/mutations as the legacy price grid.
                antigos={x.produto_id:x for x in n.precos.all()}
                for p in Produto.objects.filter(Q(ativo=True)|Q(pk__in=antigos)):
                    text=g.get(f'preco_{p.pk}','').strip();atual=antigos.get(p.pk)
                    if not text:
                        if atual:atual.delete()
                    else:
                        preco=ler_quantidade(text)
                        if atual:atual.preco=preco;atual.save()
                        else:PrecoProduto.objects.create(tabela=n,produto=p,preco=preco)
            elif a=='cronograma' and tipo=='empenhos' and n:
                quant={}
                for k,v in g.items():
                    if k.startswith('q_'):
                        _,produto,raw=k.split('_');p=obj(Produto,produto);d=date(int(raw[:4]),int(raw[4:6]),int(raw[6:8]))
                        if d not in n.entregas():raise ValidationError('Data não pertence às entregas do empenho.')
                        quant[(d,p.pk)]=ler_quantidade(v)
                s.salvar_cronograma(n,quant,g.get('motivo',''))
            else:raise ValidationError('Ação indisponível neste cadastro.')
        return resposta('Cadastro salvo',objeto=n,mensagem='Ação registrada.')
    actions=[];rows=model.objects.all()
    if pode(request.user,write):actions=[acao('Editar '+str(n) if n else 'Criar '+tipo,'salvar',esquema(form))]
    tables=[tabela('Cadastros',rows)];blocks=[bloco('Histórico',historico(n))] if n else []
    if n:blocks.insert(0,bloco('Cadastro selecionado',n))
    if tipo=='compradores':tables.append(tabela('Empenhos',Empenho.objects.filter(comprador=n) if n else Empenho.objects.all()))
    if tipo=='empenhos' and n:
        tables.append(tabela('Cronograma e origem',n.itens.all()))
        selected=set(n.itens.values_list('produto_id',flat=True))|{inteiro(x,'produto') for x in request.GET.getlist('produto')}
        if pode(request.user,write):
            fs=[campo('motivo','Motivo e fonte do ajuste',tipo='textarea')]
            for p in Produto.objects.filter(pk__in=selected):
                for d in n.entregas():
                    i=n.itens.filter(produto=p,data_entrega=d).first();fs.append(campo(f'q_{p.pk}_{d:%Y%m%d}',f'{p} · {d:%d/%m/%Y}',str(i.quantidade) if i else ''))
            actions.append(acao('Salvar cronograma do empenho','cronograma',fs))
    if tipo=='tabelas' and n:
        tables.append(tabela('Preços da tabela',n.precos.all()));actions.append(acao('Salvar preços da tabela','precos',[campo(f'preco_{p.pk}',f'Preço: {p}',str(n.precos.get(produto=p).preco) if n.precos.filter(produto=p).exists() else '') for p in Produto.objects.filter(Q(ativo=True)|Q(pk__in=n.precos.values('produto_id')))]))
    files=[{'titulo':'Arquivo do empenho','url':PREFIX+f'empenhos/{n.pk}/arquivo/'}] if tipo=='empenhos' and n and n.arquivo else []
    filtros=[escolha('produto','Adicionar produto ao cronograma',Produto.objects.filter(ativo=True),valor=request.GET.get('produto',''))] if tipo=='empenhos' and n and pode(request.user,write) else []
    return resposta('Cadastros — '+tipo,tabelas=tables,blocos=blocks,acoes=actions,arquivos=files,filtros=filtros)

@contrato(metodo=('GET','POST'),permissao='cooperados.ver')
def compromissos(request,pk):
    c=obj(Cooperado,pk);pr=list(Programa.objects.filter(ativo=True));products=Produto.objects.filter(Q(ativo=True)|Q(compromissos__cooperado=c)).distinct()
    if request.method=='POST':
        exigir(request,'cooperados.editar');g=entrada(request);validos={f'{p.pk}_{x.pk}':(p.pk,x.pk) for p in pr for x in products}
        marcados={validos[k] for k in g.getlist('c') if k in validos};marcados|=set(c.compromissos.exclude(programa__in=pr).values_list('programa_id','produto_id'));s.salvar_compromissos(c,marcados)
    current=set(c.compromissos.values_list('programa_id','produto_id'));fs=[campo('c','Produtos por programa',tipo='select',multiplo=True,valor=[f'{p}_{x}' for p,x in current],opcoes=[{'id':f'{p.pk}_{x.pk}','rotulo':f'{p} · {x}'} for p in pr for x in products])]
    return resposta('Compromissos — '+str(c),tabelas=[tabela('Produtos comprometidos',c.compromissos.all())],acoes=[acao('Salvar compromissos','salvar',fs)] if pode(request.user,'cooperados.editar') else [])

@contrato(permissao='fornecimentos.ver')
def cotas(request):
    raw=request.GET.get('ano',str(timezone.localdate().year));ano=inteiro(raw,'ano')
    if not 1900<=ano<=9999:raise ValidationError('Ano inválido.')
    rows=[]
    for u in UnidadeProdutiva.objects.all():
        ap=s.cotas_da_unidade(u,ano)
        if request.GET.get('todas') or any(x['realizado'] or x['comprometido'] for x in ap):rows.append({'unidade':u,'apuracoes':ap})
    return resposta('Consumo por unidade produtiva',tabelas=[tabela('Cotas e alertas',rows)],filtros=[campo('ano','Ano',str(ano)),campo('todas','Mostrar todas as unidades',request.GET.get('todas',''),tipo='checkbox')])
@contrato(permissao='fornecimentos.ver')
def cooperados(request):return resposta('Cooperados para consulta',tabelas=[tabela('Cooperados',Cooperado.objects.all())])
