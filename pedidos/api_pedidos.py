"""School/team presentation adapters. Domain writes remain in forms/services."""
from datetime import date
from decimal import Decimal
import json
from django import forms
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied,ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404,HttpResponse,JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from . import prazo,servicos,views,cadastros,planilha_cotas
from .api_interface import contrato,corpo,inteiro
from .forms import AFForm,ClienteForm,ProdutoForm,ContratoForm,EquipeForm,ChamadaForm
from .models import Cliente,Produto,Contrato,ClienteProduto,Pedido,Chamada,ItemPedido
from .perfis import pode


def entrada(request):
    if request.content_type!='application/json':return request.POST
    dados=corpo(request);result={}
    for k,v in dados.items():
        if isinstance(v,list) and k=='clientes' and all(type(x) in (str,int) for x in v):result[k]=[str(x) for x in v]
        elif v is None:result[k]=''
        elif isinstance(v,bool):result[k]='on' if v else ''
        elif type(v) in (str,int,float):result[k]=str(v)
        else:raise ValidationError('Envie campos simples; listas só são aceitas na seleção de clientes.')
    return result

def exigir(user,acao):
    if not pode(user,acao):raise PermissionDenied

def id_obj(model,valor,**scope):return get_object_or_404(model,pk=inteiro(str(valor),'identificador'),**scope)

def data_iso(valor):
    try:
        d=date.fromisoformat(str(valor))
        if d.isoformat()!=valor:raise ValueError
        return d
    except (TypeError,ValueError):raise ValidationError('Data inválida. Use AAAA-MM-DD.')

def dinheiro(v):return int((v*100).quantize(Decimal('1')))

def resposta(**dados):return JsonResponse({'versao':1,**dados})

def escola(request):
    c=getattr(request.user,'cliente',None)
    if c is None or hasattr(request.user,'cooperado'):raise Http404
    for g in (request.GET,entrada(request) if request.method=='POST' else {}):
        if g.get('cliente') and inteiro(str(g['cliente']),'cliente')!=c.pk:raise Http404
    return c

def clientes(request):
    return Cliente.objects.all() if pode(request.user,'pedidos') else Cliente.objects.filter(pk=escola(request).pk)

def pedido_obj(request,pk):return id_obj(Pedido.objects.select_related('cliente__user').prefetch_related('itens__produto'),pk,cliente__in=clientes(request))

def cliente_dto(c):return {'id':c.pk,'rotulo':c.nome,'nome':c.nome,'usuario':c.user.username,'ativo':c.user.is_active,'documento':c.documento,'telefone':c.telefone,'endereco':c.endereco,'programa':str(c.programa) if c.programa_id else '', 'programa_id':c.programa_id,'observacoes':c.observacoes,'trocar_senha':c.trocar_senha}

def produto_dto(p):return {'id':p.pk,'rotulo':p.nome,'nome':p.nome,'unidade':p.unidade,'preco_padrao_centavos':dinheiro(p.preco_padrao),'ativo':p.ativo}

def contrato_dto(c):return {'id':c.pk,'rotulo':str(c),'cliente':c.cliente_id,'numero':c.numero,'chamada':c.chamada_id,'inicio':c.inicio,'fim':c.fim,'situacao':c.situacao(),'tem_arquivo':bool(c.arquivo),'observacoes':c.observacoes}

def cotas_dto(c):
    return [{'produto':produto_dto(cp.produto),'quantidade_contratada':str(cp.quantidade_total),'consumido':str(cp.consumido()),'saldo':str(cp.saldo()),'preco_centavos':dinheiro(cp.preco)} for cp in c.cotas.select_related('produto','contrato')]

def historico(obj):
    return [{'instante':h.history_date,'autor':str(h.history_user) if h.history_user_id else 'sistema','acao':h.history_type,'motivo':h.history_change_reason or ''} for h in obj.history.select_related('history_user').all()]

def pedido_dto(p,user,detalhe=False):
    d={'id':p.pk,'rotulo':str(p),'cliente':p.cliente_id,'escola':p.cliente.nome,'data':p.data,'entrega':p.data_entrega,'status':p.status,
       'total_centavos':dinheiro(p.total()),'af_numero':p.af_numero,'tem_af':bool(p.af_arquivo),
       'pode_cancelar':p.ativo and (pode(user,'pedidos') or servicos.cliente_pode_mexer(p)),
       'pode_alterar':p.ativo and p.data_entrega==prazo.entrega_atual() and (pode(user,'pedidos') or servicos.cliente_pode_mexer(p)),
       'motivo_cancelamento':p.motivo_cancelamento,'cancelado_em':p.cancelado_em,'cancelado_por':str(p.cancelado_por) if p.cancelado_por_id else '',
       'itens':[{'produto':i.produto.nome,'produto_id':i.produto_id,'unidade':i.produto.unidade,'quantidade':str(i.quantidade),'preco_centavos':dinheiro(i.preco),'subtotal_centavos':dinheiro(i.subtotal())} for i in p.itens.all()]}
    if detalhe:d['historico']=historico(p)
    return d

def paginar(request,qs):
    pagina=inteiro(request.GET.get('pagina','1'),'pagina');p=Paginator(qs,20).get_page(pagina)
    return list(p),{'pagina':p.number,'paginas':p.paginator.num_pages,'total':p.paginator.count,'tamanho':20}

def filtrar(request,qs):
    if request.GET.get('entrega'):qs=qs.filter(data_entrega=data_iso(request.GET['entrega']))
    if request.GET.get('estado'):
        if request.GET['estado'] not in dict(Pedido.STATUS_CHOICES):raise ValidationError('Situação inválida.')
        qs=qs.filter(status=request.GET['estado'])
    if request.GET.get('cliente'):qs=qs.filter(cliente=id_obj(clientes(request),request.GET['cliente']))
    if request.GET.get('q'):qs=qs.filter(cliente__nome__icontains=request.GET['q'][:200])
    return qs

def esquema(form,limpar=True):
    """Expose Django form labels/options, not client-side validation rules."""
    out=[]
    for n,f in form.fields.items():
        field=form[n];v=field.value();tipo='text'
        if isinstance(f,forms.ModelChoiceField) or isinstance(f,forms.ChoiceField):tipo='select'
        elif isinstance(f,forms.BooleanField):tipo='checkbox'
        elif isinstance(f,forms.FileField):tipo='file'
        elif isinstance(f,forms.DateField):tipo='date'
        elif isinstance(f.widget,forms.Textarea):tipo='textarea'
        elif 'senha' in n:tipo='password'
        elif isinstance(f,forms.EmailField):tipo='email'
        opts=[{'id':str(k),'rotulo':str(label)} for k,label in f.choices if str(k)] if tipo=='select' else []
        item={'nome':n,'label':str(f.label or n),'tipo':tipo,'valor':bool(v) if tipo=='checkbox' else (str(v) if v is not None and tipo!='file' else ''),'obrigatorio':f.required,'desabilitado':f.disabled,'ajuda':str(f.help_text),'opcoes':opts}
        if tipo=='file':item.update(aceita='.pdf,.jpg,.jpeg,.png',tem_atual=bool(v))
        out.append(item)
        if tipo=='file' and v and limpar:out.append({'nome':n+'-clear','label':'Remover arquivo atual de '+str(f.label),'tipo':'checkbox','valor':False,'obrigatorio':False})
    return out

def validar(form):
    if not form.is_valid():raise ValidationError([f'{form.fields[k].label if k in form.fields else "Formulário"}: {m}' for k,ms in form.errors.items() for m in ms])


def formulario_pedido(request,c,como_equipe):
    atual=servicos.pedido_da_semana(c);info=prazo.info_prazo();contrato_atual,cotas=servicos.cotas_da_entrega(c,info['entrega'])
    if request.method=='POST':
        g=entrada(request)
        if g.get('acao')!='enviar':raise ValidationError('Confirme explicitamente o envio do pedido.')
        for campo in g:
            if campo.startswith('quantidade_') and campo[11:] not in {str(cp.produto_id) for cp in cotas}:raise Http404
        with transaction.atomic():
            af=AFForm(g,request.FILES,instance=atual);validar(af)
            quantidades={cp.produto_id:servicos.ler_quantidade(g.get(f'quantidade_{cp.produto_id}')) for cp in cotas}
            atual,criado=servicos.salvar_pedido(c,quantidades,ignorar_prazo=como_equipe)
            if af.cleaned_data.get('af_numero') or af.cleaned_data.get('af_arquivo'):
                atual.af_numero=af.cleaned_data['af_numero'] or atual.af_numero
                if af.cleaned_data.get('af_arquivo'):atual.af_arquivo=af.cleaned_data['af_arquivo']
                atual.save()
        return resposta(pedido=pedido_dto(atual,request.user,True),criado=criado,mensagem='Pedido registrado.' if criado else 'Itens do mesmo pedido ativo substituídos; não foi criado outro pedido.')
    return resposta(cliente=cliente_dto(c),contrato=contrato_dto(contrato_atual) if contrato_atual else None,
        contratos=[contrato_dto(x) for x in c.contratos.all()],prazo=info,pode_enviar=como_equipe or info['aberto'],
        calendario_ensaio=getattr(__import__('django.conf',fromlist=['settings']).settings,'COOPEMA_PEDIDOS_CALENDARIO_FICTICIO',''),
        pedido=pedido_dto(atual,request.user) if atual else None,
        ocorrencias_pendentes=[{'id':o.pk,'texto':str(o),'detalhe':o.descricao,'entrega':o.pedido.data_entrega} for o in __import__('entregas.servicos',fromlist=['x']).pendentes_de_ciencia(c)],
        ocorrencias_url='/entregas/escola/',
        linhas=[{'produto':produto_dto(l['cp'].produto),'consumido':str(l['consumido']),'saldo':str(l['saldo']),'disponivel':str(l['disponivel']),'ja_pedida':str(l['ja_pedida'] or '') ,'quantidade_contratada':str(l['cp'].quantidade_total),'preco_centavos':dinheiro(l['cp'].preco)} for l in views._linhas_do_formulario(cotas,atual)],af_formulario=esquema(AFForm(instance=atual),limpar=False),contato=__import__('django.conf',fromlist=['settings']).settings.EMAIL_CONTATO_PEDIDOS)


@contrato(metodo=('GET','POST'))
def escola_painel(request):return formulario_pedido(request,escola(request),False)

@contrato()
def escola_historico(request):
    c=escola(request);qs=filtrar(request,c.pedidos.select_related('cliente').prefetch_related('itens__produto'))
    rows,pag=paginar(request,qs)
    return resposta(cliente=cliente_dto(c),pedidos=[pedido_dto(p,request.user) for p in rows],paginacao=pag,contratos=[contrato_dto(x) for x in c.contratos.all()])

@contrato(metodo=('GET','POST'))
def detalhe(request,pk):
    p=pedido_obj(request,pk)
    if request.method=='POST':
        g=entrada(request)
        if g.get('acao')=='cancelar':
            if not pode(request.user,'pedidos') and not servicos.cliente_pode_mexer(p):raise ValidationError('Este pedido não pode mais ser cancelado pela escola. Entre em contato com a COOPEMA.')
            servicos.cancelar_pedido(p,g.get('motivo'),request.user)
        elif g.get('acao')=='af':
            if not p.ativo:raise ValidationError('Só é possível anexar AF a pedido ativo.')
            with transaction.atomic():
                form=AFForm(g,request.FILES,instance=p);validar(form);form.save()
        else:raise ValidationError('Ação inválida.')
        p.refresh_from_db()
    return resposta(pedido=pedido_dto(p,request.user,True),af_formulario=esquema(AFForm(instance=p)),cliente=cliente_dto(p.cliente))

@contrato(permissao='pedidos')
def equipe_painel(request):
    qs=filtrar(request,Pedido.objects.select_related('cliente').prefetch_related('itens__produto'))
    # Unfiltered dashboard defaults to the current delivery, same as legacy.
    if not request.GET.get('entrega') and request.GET.get('todas')!='1':qs=qs.filter(data_entrega=prazo.entrega_atual())
    rows,pag=paginar(request,qs);somas={}
    for p in qs:
        if p.ativo:
            for i in p.itens.all():
                r=somas.setdefault(i.produto_id,{'produto':i.produto.nome,'unidade':i.produto.unidade,'quantidade':Decimal(0),'total_centavos':0})
                r['quantidade']+=i.quantidade;r['total_centavos']+=dinheiro(i.subtotal())
    entrega=data_iso(request.GET['entrega']) if request.GET.get('entrega') else prazo.entrega_atual()
    sem=Cliente.objects.filter(user__is_active=True,cotas__contrato__inicio__lte=entrega,cotas__contrato__fim__gte=entrega).exclude(pk__in=Pedido.objects.filter(data_entrega=entrega,status=Pedido.ATIVO).values('cliente_id')).distinct()
    return resposta(pedidos=[pedido_dto(p,request.user) for p in rows],paginacao=pag,prazo=prazo.info_prazo(),
        clientes=[cliente_dto(c) for c in Cliente.objects.select_related('user')],sem_pedido=[cliente_dto(c) for c in sem],separar=list(somas.values()),total_centavos=sum(r['total_centavos'] for r in somas.values()),
        fronteira='Pedidos não criam entregas ou recibos por navegação. Distribuição e Fornecimentos conservam os serviços e referências atuais.')

@contrato(metodo=('GET','POST'),permissao='pedidos')
def equipe_cliente(request,pk):return formulario_pedido(request,id_obj(Cliente,pk),True)

@contrato(permissao='pedidos')
def equipe_historico(request,pk):
    c=id_obj(Cliente,pk);rows,pag=paginar(request,filtrar(request,c.pedidos.select_related('cliente').prefetch_related('itens__produto')))
    return resposta(cliente=cliente_dto(c),pedidos=[pedido_dto(p,request.user) for p in rows],paginacao=pag,contratos=[contrato_dto(x) for x in c.contratos.all()])

@contrato()
def comprovante(request,pk):
    p=pedido_obj(request,pk);return views.recibo_pdf(request,pedido_id=p.pk)

@contrato()
def af_download(request,pk):
    p=pedido_obj(request,pk);return views.af_arquivo(request,pedido_id=p.pk)

@contrato()
def contrato_download(request,pk):
    c=id_obj(Contrato,pk,cliente__in=clientes(request));return views.contrato_arquivo(request,contrato_id=c.pk)

@contrato(permissao='pedidos')
def relatorio(request,pk=None):
    from .relatorios import gerar_relatorio_xlsx
    qs=Pedido.objects.all();titulo='Relatório geral de pedidos'
    if pk is not None:
        c=id_obj(Cliente,pk);qs=qs.filter(cliente=c);titulo=f'Pedidos — {c}'
    elif request.GET.get('entrega'):titulo=f'Pedidos para entrega em {data_iso(request.GET["entrega"]):%d/%m/%Y}'
    return views._xlsx(gerar_relatorio_xlsx(filtrar(request,qs),titulo),'relatorio_pedidos.xlsx')

@contrato(permissao='pedidos')
def guias(request,pk=None):
    if pk is not None:return views.guia_pedido(request,pedido_id=id_obj(Pedido,pk).pk)
    from .guias import gerar_guias_pdf
    entrega=data_iso(request.GET['entrega']) if request.GET.get('entrega') else prazo.entrega_atual()
    qs=filtrar(request,Pedido.objects.filter(data_entrega=entrega,status=Pedido.ATIVO).select_related('cliente').order_by('cliente__nome'))
    if not qs.exists():raise ValidationError('Nenhum pedido ativo neste filtro para gerar guias.')
    return views._pdf(gerar_guias_pdf(qs,2 if request.GET.get('vias')=='2' else 1),'guias_pedidos.pdf')

@contrato(permissao='auditoria')
def auditoria(request):
    from .api_auditoria import lista
    return lista(request)


CATALOGOS={'clientes':(Cliente,ClienteForm),'produtos':(Produto,ProdutoForm),'contratos':(Contrato,ContratoForm),'equipe':(User,EquipeForm),'chamadas':(Chamada,ChamadaForm)}

def catalogo_dto(tipo,obj):
    if tipo=='clientes':return cliente_dto(obj)
    if tipo=='produtos':return produto_dto(obj)
    if tipo=='contratos':return contrato_dto(obj)
    if tipo=='equipe':
        from .perfis import perfil,NOMES
        return {'id':obj.pk,'rotulo':obj.get_full_name() or obj.username,'usuario':obj.username,'email':obj.email,'ativo':obj.is_active,'perfil':perfil(obj),'perfil_nome':NOMES.get(perfil(obj),'')}
    return {'id':obj.pk,'rotulo':obj.nome,'inicio':obj.inicio,'fim':obj.fim,'observacoes':obj.observacoes}

@contrato(metodo=('GET','POST'))
def catalogo(request,tipo,pk=None):
    if tipo not in CATALOGOS:raise Http404
    exigir(request.user,'equipe' if tipo=='equipe' else 'pedidos')
    model,formclass=CATALOGOS[tipo];scope={'is_staff':True} if tipo=='equipe' else {}
    obj=id_obj(model,pk,**scope) if pk else None
    g=entrada(request) if request.method=='POST' else None
    formkwargs={'instance':obj}
    if tipo=='equipe':formkwargs['editor']=request.user
    if not obj and tipo in ('clientes','equipe'):formkwargs['initial']={'senha':servicos.gerar_senha()}
    form=formclass(g,request.FILES or None,**formkwargs)
    if request.method=='POST':
        acao=g.get('acao');extra=None
        with transaction.atomic():
            if acao=='salvar':
                validar(form);salvo=form.save()
                if tipo=='chamadas':
                    if obj is not None and g.get('aplicar_datas'):
                        for c in salvo.contratos.all():
                            c.inicio,c.fim=salvo.inicio,salvo.fim
                            if c.sobrepostos().exists():raise ValidationError(f'{c.cliente}: vigência sobreposta.')
                            c.save()
                    if form.cleaned_data.get('copiar_de'):servicos.renovar_chamada(form.cleaned_data['copiar_de'],salvo)
                if tipo in ('clientes','equipe') and obj is None:
                    u=salvo.user if tipo=='clientes' else salvo
                    cadastros.guardar_credenciais(request,nome=(salvo.nome if tipo=='clientes' else u.get_full_name() or u.username),usuario=u.username,senha=form.cleaned_data['senha'],voltar='/app/pedidos/cadastros/'+tipo+'/',provisoria=tipo=='clientes')
                    extra='Acesso criado. Consulte as credenciais uma única vez.'
                obj=salvo
            elif acao in ('acesso','nova_senha') and obj is not None and tipo in ('clientes','equipe'):
                u=obj.user if tipo=='clientes' else obj
                if acao=='acesso':
                    if u==request.user:raise ValidationError('Você não pode bloquear o próprio acesso.')
                    u.is_active=not u.is_active;u.save()
                else:
                    senha=servicos.gerar_senha();u.set_password(senha);u.save()
                    if tipo=='clientes':obj.trocar_senha=True;obj.save(update_fields=['trocar_senha'])
                    cadastros.guardar_credenciais(request,nome=(obj.nome if tipo=='clientes' else u.get_full_name() or u.username),usuario=u.username,senha=senha,voltar='/app/pedidos/cadastros/'+tipo+'/',provisoria=tipo=='clientes')
                    extra='Nova senha gerada. Consulte as credenciais uma única vez.'
            elif acao=='cotas' and tipo=='contratos' and obj is not None:
                linhas=cadastros._linhas_cotas(obj,g);servicos.atualizar_cotas(obj,cadastros._dados_cotas(linhas))
            elif tipo=='chamadas' and obj is not None and acao=='adicionar':
                raw=g.getlist('clientes') if hasattr(g,'getlist') else g.get('clientes',[])
                if not isinstance(raw,list) or not raw:raise ValidationError('Selecione os colégios.')
                cs=[id_obj(Cliente,v) for v in raw];servicos.criar_contratos(obj,cs)
            elif tipo=='chamadas' and obj is not None and acao=='precos':
                precos={inteiro(k[6:],'produto'):servicos.ler_quantidade(v) for k,v in g.items() if k.startswith('preco_') and str(v).strip()}
                servicos.aplicar_precos(obj.contratos.all(),precos)
            elif tipo=='chamadas' and obj is not None and acao=='importar':
                f=request.FILES.get('planilha')
                if not f or f.size>10*1024*1024 or not f.name.lower().endswith('.xlsx'):raise ValidationError('Envie planilha XLSX de até 10 MB.')
                planilha_cotas.importar_planilha(obj,f)
            else:raise ValidationError('Ação inválida neste cadastro.')
        return resposta(objeto=catalogo_dto(tipo,obj),mensagem=extra or 'Ação registrada.',credenciais_disponiveis=bool(extra))
    qs=model.objects.filter(**scope)
    if request.GET.get('q'):
        qs=qs.filter(Q(nome__icontains=request.GET['q'])|Q(user__username__icontains=request.GET['q'])) if tipo=='clientes' else qs.filter(**{('username__icontains' if tipo=='equipe' else ('numero__icontains' if tipo=='contratos' else 'nome__icontains')):request.GET['q'][:200]})
    situacao=request.GET.get('situacao','')
    if tipo=='clientes' and situacao in ('ativos','bloqueados'):qs=qs.filter(user__is_active=situacao=='ativos')
    if tipo=='produtos' and situacao in ('ativos','inativos'):qs=qs.filter(ativo=situacao=='ativos')
    if tipo=='contratos':
        hoje=timezone.localdate()
        if situacao=='vigentes':qs=qs.filter(inicio__lte=hoje,fim__gte=hoje)
        elif situacao=='futuros':qs=qs.filter(inicio__gt=hoje)
        elif situacao=='encerrados':qs=qs.filter(fim__lt=hoje)
    rows,pag=paginar(request,qs.order_by('pk') if tipo=='equipe' else qs)
    dados={'objetos':[catalogo_dto(tipo,x) for x in rows],'paginacao':pag,'objeto':catalogo_dto(tipo,obj) if obj else None,'formulario':esquema(form)+([{'nome':'aplicar_datas','label':'Aplicar datas aos contratos vinculados','tipo':'checkbox','valor':False,'obrigatorio':False}] if tipo=='chamadas' and obj else []),'historico':historico(obj) if obj else []}
    if tipo=='clientes' and obj:dados['contratos']=[contrato_dto(c) for c in obj.contratos.all()]
    if tipo=='contratos' and obj:
        dados['cotas']=cotas_dto(obj);dados['formulario_cotas']=[{'produto':produto_dto(l['produto']),'ativo':l['marcado'],'quantidade':str(l['quantidade']),'preco':str(l['preco']),'consumido':str(l['consumido'] or 0)} for l in cadastros._linhas_cotas(obj)]
    if tipo=='chamadas' and obj:
        dados['contratos']=[contrato_dto(c) for c in obj.contratos.all()];dados['clientes_fora']=[cliente_dto(c) for c in Cliente.objects.filter(user__is_active=True).exclude(contratos__chamada=obj)]
        dados['produtos']=[produto_dto(p) for p in Produto.objects.filter(ativo=True)];dados['resumo']=[{**r,'produto':produto_dto(r['produto']),'precos':list(r['precos'])} for r in cadastros._resumo_produtos(ClienteProduto.objects.filter(contrato__chamada=obj).select_related('produto','contrato'))]
    return resposta(**dados)

@contrato(metodo='POST',permissao='pedidos')
def credenciais(request):
    d=request.session.pop('credenciais',None)
    return resposta(credenciais=d)

@contrato(permissao='pedidos')
def planilha_download(request,pk):return cadastros.chamada_planilha(request,chamada_id=id_obj(Chamada,pk).pk)
