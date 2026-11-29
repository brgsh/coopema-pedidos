"""Recibos API v1: presentation adapters over the existing Django services.

Never accepts a filesystem path or credentials. Object lookups are scoped before
calling services. Uploaded evidence is served only through authenticated downloads.
"""
from datetime import date
from decimal import Decimal, InvalidOperation
import json
import secrets
from pathlib import Path

from django import forms
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import models, transaction, IntegrityError
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone

from pedidos.api_interface import contrato, corpo, erro, inteiro, selecao, pdf
from pedidos.models import Produto
from pedidos.perfis import pode
from . import importacao as imp, smed_servicos as ss, servicos, alteracoes as alt, regularizacao as reg, relatorio
from .models import (Rede, Escola, Modalidade, Rota, VinculoModalidade, PrecoRede, Entrega, ItemEntrega,
                     Recibo, Importacao, LoteSmed, DecisaoColuna, AlteracaoSemana, AlteracaoItem,
                     DocumentosSemana, ModeloRecibo, RegularizacaoFiscal, ReferenciaNota, AlocacaoFiscal)


def entrada(request):
    return corpo(request) if request.content_type == 'application/json' else request.POST.dict()


def exigir_permissao(request, nome):
    if not pode(request.user, nome):
        raise PermissionDenied


def ident(valor, nome='identificador'):
    return inteiro(str(valor) if type(valor) is int else valor, nome)


def objeto(model, valor, **scope):
    return get_object_or_404(model, pk=ident(valor), **scope)


def dia(valor):
    try:
        d = date.fromisoformat(str(valor))
        if d.isoformat() != valor: raise ValueError
        return d
    except (ValueError, TypeError):
        raise ValidationError('Data inválida. Use AAAA-MM-DD.')


def numero(valor):
    try:
        n = Decimal(str(valor).replace(',', '.'))
        if not n.is_finite(): raise ValueError
        return n
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError('Quantidade ou valor inválido.')


def dados_json(valor, padrao):
    if valor in (None, ''): return padrao
    if isinstance(valor, str):
        try: return json.loads(valor)
        except ValueError: raise ValidationError('Estrutura JSON inválida.')
    return valor


def correspondencias(valor, campo):
    rows=dados_json(valor,[])
    if not isinstance(rows,list) or any(not isinstance(r,dict) or not isinstance(r.get('nome'),str) or not r.get(campo) for r in rows):
        raise ValidationError('Correspondências devem indicar nome de origem e cadastro escolhido.')
    return rows


def historico(obj):
    if not hasattr(obj, 'history'): return []
    return [{'instante': h.history_date, 'autor': str(h.history_user) if h.history_user_id else 'sistema',
             'motivo': h.history_change_reason or '', 'operacao': h.history_type,
             'valores': {f.name: getattr(h, f.attname) for f in obj._meta.fields if not isinstance(f, models.FileField)}}
            for h in obj.history.select_related('history_user').all()]


def publico(v):
    """Allowlisted summaries; fiscal XML, A1 and raw file paths never enter JSON."""
    if isinstance(v, models.Model):
        d = {'id': v.pk, 'rotulo': str(v)}
        fields = {
            Importacao: ('nome_original','tipo','semana','status','sha256','revisao','substitui_id','lote_id','grupo','produto','criada_em','criada_por_id','motivo'),
            LoteSmed: ('competencia','descricao','status','criado_em','criado_por_id','resumo'),
            Escola: ('nome','endereco','ativa','rede_id','rota_padrao_id'),
            Modalidade: ('nome','codigo','coluna_recibo','programa_entrega_id','rotulos_planilha','ordem','ativa'),
            Rota: ('numero','nome','ativa'), Produto: ('nome','unidade'),
            DecisaoColuna: ('data','multiplicador','arredondamento','motivo','decidido_em','decidido_por_id'),
            Entrega: ('data','escola_id','modalidade_id','rota_id','status','motivo','importacao_id'),
            ItemEntrega: ('produto_id','quantidade_original','quantidade','unidade_fonte','quantidade_fonte','fonte','motivo','multiplicador','importacao_id'),
            PrecoRede: ('produto_id','modalidade_id','unidade','preco','inicio','fim','unidades_aceitas'),
            VinculoModalidade: ('escola_id','modalidade_id','rota_id','ordem'),
            DocumentosSemana: ('data','modalidade_id','empenhos','notas','fonte','registrado_por_id'),
            AlteracaoSemana: ('data','nome_original','sha256','fonte','criada_em','criada_por_id','leitura'),
            AlteracaoItem: ('alteracao_id','tipo','escola_id','modalidade_id','produto_id','fator','quantidade','semana','ate','texto','produto_lido','pretendido','origem','avisos','status','antes','depois','criado_por_id','decidido_por_id','decidido_em'),
            ModeloRecibo: ('codigo','versao','nome','status','renderizador','configuracao','vigencia_inicio','vigencia_fim','observacoes','publicado_por_id','publicado_em'),
            Recibo: ('numero','data','escola_id','modalidade_id','entrega_id','status','hash','motivo_anulacao','anulado_por_id','anulado_em'),
            RegularizacaoFiscal: ('recibo_id','original_id','natureza','motivo','fonte_hash','autor_id','criada_em','estado','revisao','idempotencia','prova'),
            ReferenciaNota: ('documentos_id','nota_id','chave','fonte_hash','motivo','autor_id','criada_em'),
            AlocacaoFiscal: ('regularizacao_id','linha_recibo','original_id','devolucao_id','nova_id','quantidade'),
        }
        for f in fields.get(type(v), ()):
            d[f] = publico(getattr(v, f))
        for f in ('criada_por','criado_por','decidido_por','registrado_por','autor','anulado_por','publicado_por'):
            if getattr(v,f+'_id',None):d[f+'_nome']=str(getattr(v,f))
        if isinstance(v,Recibo):
            d['linhas_snapshot']=[{'id':k,'rotulo':f'{k+1}. {i["produto"]} — {i.get("quantidade") or "0"} {i.get("unidade", "")}'}
                                  for k,i in enumerate(v.dados.get('itens',[])) if i.get('quantidade')]
        return d
    if isinstance(v, dict):
        return {str(k): publico(x) for k,x in v.items()
                if str(k) not in ('resposta_base64','selo','segredo','xml_autorizado','xml','corpo_bruto')}
    if isinstance(v, (list, tuple, set)): return [publico(x) for x in v]
    if isinstance(v, models.QuerySet): return [publico(x) for x in v]
    return v


def contexto(rede, data):
    return {'rede': {'codigo':rede.codigo,'nome':rede.nome}, 'data':data.isoformat()}


def resposta(rede, data, **dados):
    return JsonResponse({'versao':1,'contexto':contexto(rede,data),
        'redes':list(Rede.objects.values('codigo','nome')),**publico(dados)})


def opcoes(rede):
    from fiscal.models import ProgramaEntrega
    return {'escolas': publico(rede.escolas.all()), 'modalidades':publico(rede.modalidades.all()),
            'rotas':publico(rede.rotas.all()), 'produtos':publico(Produto.objects.all()),
            'programas':publico(ProgramaEntrega.objects.all())}


def arquivo(request, nome='arquivo', *, limite, extensoes=None):
    f=request.FILES.get(nome)
    if not f or not 0 < f.size <= limite:
        raise ValidationError(f'Envie {nome} de até {limite//1024//1024} MB.')
    if extensoes and not f.name.lower().endswith(extensoes):
        raise ValidationError('Tipo de arquivo não permitido.')
    return f


@contrato(metodo=('GET','POST'),permissao='recibos.importar')
def importacoes(request):
    rede,data,_,_=selecao(request)
    if request.method=='POST':
        g=entrada(request);tipo=g.get('tipo')
        if tipo not in (Importacao.SEMANA,Importacao.CADASTROS):
            raise ValidationError('Escolha consolidada ou cadastro. Para originais SMED, use Lotes SMED.')
        f=arquivo(request,limite=30*1024*1024,extensoes=('.xlsx',))
        obj,nova=imp.receber_arquivo(rede,tipo,f.name,f.read(),request.user)
        return resposta(rede,data,importacao=obj,nova=nova,processamento='síncrono: arquivo recebido, aguarda conferência/aplicação')
    return resposta(rede,data,importacoes=list(Importacao.objects.filter(rede=rede)),
                    tipos=[{'id':t,'rotulo':n} for t,n in Importacao.TIPOS if t!=Importacao.SMED])


def plano_importacao(i):
    conteudo=i.arquivo.open('rb').read()
    if i.tipo==Importacao.SMED:
        return {'lote':i.lote_id,'leitura':i.resumo,'revisoes':ss.comparar_versoes(i) if i.substitui_id else []}
    return (imp.planejar_semana(i.rede,imp.ler_semana(conteudo)) if i.tipo==Importacao.SEMANA
            else imp.planejar_cadastros(i.rede,imp.ler_cadastros(conteudo)))


@contrato(metodo=('GET','POST'),permissao='recibos.importar')
def importacao(request, pk):
    rede,data,_,_=selecao(request);i=objeto(Importacao,pk,rede=rede)
    if request.method=='POST':
        g=entrada(request);acao=g.get('acao')
        if i.tipo==Importacao.SMED:raise ValidationError('Use o lote para decidir e aplicar esta planilha original.')
        if acao=='nomes':
            escolhas=correspondencias(g.get('nomes'),'escola')
            for n in escolhas:imp.confirmar_nome(rede,n['nome'],objeto(Escola,n['escola'],rede=rede),request.user)
        elif acao=='descartar':
            i.status=Importacao.DESCARTADA;i.save()
        elif acao=='aplicar':
            if i.tipo==Importacao.SEMANA:imp.aplicar_semana(i,request.user,g.get('motivo',''))
            else:
                decisoes=dados_json(g.get('decisoes'),{})
                if not isinstance(decisoes,dict):raise ValidationError('Decisões inválidas.')
                # Explicit existing school decisions must belong to this network.
                for v in decisoes.values():
                    if str(v).isdigit():objeto(Escola,v,rede=rede)
                imp.aplicar_cadastros(i,request.user,decisoes)
        else:raise Http404
        i.refresh_from_db()
    try:plano=plano_importacao(i);erro_plano=''
    except (ValidationError,ValueError) as e:plano=None;erro_plano='; '.join(getattr(e,'messages',[str(e)]))
    return resposta(rede,data,importacao=i,plano=plano,erro=erro_plano,opcoes=opcoes(rede),historico=historico(i))


@contrato(metodo=('GET','POST'),permissao='recibos.importar')
def lotes(request):
    rede,data,_,_=selecao(request)
    if request.method=='POST':
        g=entrada(request);files=request.FILES.getlist('arquivos')
        if not files or len(files)>200:raise ValidationError('Escolha de 1 a 200 arquivos .xlsx/.zip.')
        if sum(f.size for f in files)>ss.MAX_TOTAL:raise ValidationError('Envio passa do limite total de 60 MB.')
        competencia=str(g.get('competencia',''))
        if len(competencia)!=7:raise ValidationError('Competência inválida. Use AAAA-MM.')
        lote,avisos=ss.receber_lote(rede,dia(competencia+'-01'),[(f.name,f.read()) for f in files],request.user,g.get('descricao',''))
        return resposta(rede,data,lote=lote,avisos=avisos,processamento='síncrono, sem fila de tarefas')
    return resposta(rede,data,lotes=list(LoteSmed.objects.filter(rede=rede)))


def escopos_validos(valor, lote):
    d=dados_json(valor,{})
    if not isinstance(d,dict):raise ValidationError('Escopos inválidos.')
    result={}
    for k,v in d.items():
        if v not in ('datas','tudo'):raise ValidationError('Escopo deve ser datas ou tudo.')
        result[objeto(Importacao,k,lote=lote).pk]=v
    return result


@contrato(metodo=('GET','POST'),permissao='recibos.importar')
def lote(request, pk):
    rede,data,_,_=selecao(request);l=objeto(LoteSmed,pk,rede=rede)
    g=entrada(request) if request.method=='POST' else request.GET
    escopos=escopos_validos(g.get('escopos'),l)
    resultado=None
    if request.method=='POST':
        acao=g.get('acao')
        if acao=='decidir':
            i=objeto(Importacao,g.get('importacao'),lote=l)
            resultado=ss.decidir_coluna(i,dia(g.get('dia_decisao')),g.get('multiplicador'),g.get('arredondamento'),g.get('motivo'),request.user)
        elif acao=='nomes':
            nomes=correspondencias(g.get('nomes'),'escola');produtos=correspondencias(g.get('produtos'),'produto')
            with transaction.atomic():
                for n in nomes:imp.confirmar_nome(rede,n['nome'],objeto(Escola,n['escola'],rede=rede),request.user)
                for p in produtos:ss.confirmar_produto(rede,p['nome'],objeto(Produto,p['produto']),request.user)
        elif acao=='descartar':
            resultado=ss.descartar_arquivo(objeto(Importacao,g.get('importacao'),lote=l),request.user,g.get('motivo'))
        elif acao=='aplicar':
            exigir_permissao(request,'recibos.aprovar')
            resultado=ss.aplicar_lote(l,request.user,escopos=escopos,motivo=g.get('motivo',''))
        else:raise Http404
        l.refresh_from_db()
    plano=ss.planejar_lote(l,escopos)
    for a in plano['arquivos']:
        for d in a['datas']:
            if d['situacao']=='pendente' and d.get('candidatos'):
                try:d['simulacao']=ss.simular_arredondamento(a['importacao'],dia(d['data']),d['candidatos'][0])
                except ValidationError as e:d['simulacao']={'pendencias':e.messages}
    revisoes={a['importacao'].pk:ss.comparar_versoes(a['importacao']) for a in plano['arquivos'] if a['importacao'].substitui_id}
    return resposta(rede,data,lote=l,plano=plano,revisoes=revisoes,opcoes=opcoes(rede),resultado=resultado,
                    arredondamentos=[{'id':k,'rotulo':v} for k,v in DecisaoColuna.ARREDONDAMENTOS])


@contrato(metodo=('GET','POST'),permissao='recibos.importar')
def alteracoes(request):
    rede,data,_,_=selecao(request)
    if request.method=='POST':
        g=entrada(request);f=arquivo(request,'documento',limite=15*1024*1024,extensoes=alt.EXTENSOES)
        a,nova=alt.registrar(rede,dia(g.get('semana') or data.isoformat()),f.name,f.read(),g.get('fonte',''),request.user)
        if nova and settings.ASSISTENTE_LER_ALTERACOES:
            from . import assistente;assistente.ler(a,request.user)
        return resposta(rede,data,alteracao=a,nova=nova)
    return resposta(rede,data,alteracoes=list(AlteracaoSemana.objects.filter(rede=rede)))


@contrato(metodo=('GET','POST'),permissao='recibos.importar')
def alteracao(request,pk):
    rede,data,_,_=selecao(request);a=objeto(AlteracaoSemana,pk,rede=rede)
    from . import assistente;assistente.atualizar(a)
    if request.method=='POST':
        g=entrada(request);acao=g.get('acao')
        if acao=='propor':
            m=objeto(Modalidade,g['modalidade'],rede=rede) if g.get('modalidade') else None
            p=objeto(Produto,g['produto']) if g.get('produto') else None
            alt.propor(a,request.user,tipo=g.get('tipo'),escola=objeto(Escola,g.get('escola'),rede=rede),modalidade=m,produto=p,
                texto=g.get('texto'),fator=numero(g['fator']) if g.get('fator') else None,
                quantidade=numero(g['quantidade']) if g.get('quantidade') else None)
        elif acao=='produto':
            alt.corrigir_produto(objeto(AlteracaoItem,g.get('item'),alteracao=a),objeto(Produto,g.get('produto')),request.user)
        elif acao in ('aplicar','descartar'):
            exigir_permissao(request,'recibos.aprovar')
            item=objeto(AlteracaoItem,g.get('item'),alteracao=a)
            (alt.aplicar if acao=='aplicar' else alt.descartar)(item,request.user)
        else:raise Http404
    return resposta(rede,data,alteracao=a,itens=list(a.itens.all()),opcoes=opcoes(rede),historico=historico(a),
                    tipos=[{'id':k,'rotulo':v} for k,v in AlteracaoItem.TIPOS])


@contrato(metodo=('GET','POST'),permissao='recibos.ver')
def configuracao(request):
    from fiscal.models import ProgramaEntrega
    rede,data,_,_=selecao(request);resultado=None
    if request.method=='POST':
        exigir_permissao(request,'recibos.configurar');g=entrada(request);motivo=g.get('motivo');acao=g.get('acao')
        if acao=='rotulo':resultado=ss.confirmar_rotulo(objeto(Modalidade,g.get('modalidade'),rede=rede),g.get('grupo'),request.user,motivo)
        elif acao=='programa':
            with transaction.atomic():
                nome=(g.get('novo_programa') or '').strip()
                programa=ProgramaEntrega.objects.get_or_create(nome=nome[:60])[0] if nome else objeto(ProgramaEntrega,g.get('programa'))
                resultado=ss.definir_programa_nfe(objeto(Modalidade,g.get('modalidade'),rede=rede),programa,request.user,motivo)
        elif acao=='unidade':resultado=ss.aceitar_unidade(objeto(PrecoRede,g.get('preco'),rede=rede),g.get('unidade'),request.user,motivo)
        elif acao=='preco':
            m=objeto(Modalidade,g['modalidade'],rede=rede) if g.get('modalidade') else None
            try:
                with transaction.atomic():resultado=ss.cadastrar_preco(rede,objeto(Produto,g.get('produto')),m,g.get('unidade',''),numero(g.get('preco')),dia(g.get('inicio')),request.user,motivo)
            except IntegrityError:raise ValidationError('Já existe preço nesse produto/modalidade/vigência. Revise o cadastro existente.')
        elif acao=='rota_vinculo':
            if not request.user.has_perms(('recibos.change_escola','recibos.change_vinculomodalidade')):
                raise PermissionDenied
            resultado=ss.definir_rota_do_vinculo(objeto(VinculoModalidade,g.get('vinculo'),escola__rede=rede),objeto(Rota,g.get('rota'),rede=rede),request.user,motivo)
        else:raise Http404
    sem_preco,sem_unidade=relatorio.faltas(rede,data)
    return resposta(rede,data,grupos=ss.grupos_sem_modalidade(rede),modalidades=list(rede.modalidades.all()),
        precos=list(PrecoRede.objects.filter(rede=rede)),vinculos=list(VinculoModalidade.objects.filter(escola__rede=rede)),
        rotas=ss.rotas_a_conferir(rede),sem_preco=sem_preco,sem_unidade=sem_unidade,opcoes=opcoes(rede),resultado=resultado,
        pode_rota_vinculo=request.user.has_perms(('recibos.change_escola','recibos.change_vinculomodalidade')))


@contrato(metodo=('GET','POST'),permissao='recibos.ver')
def documentos(request):
    rede,data,_,_=selecao(request)
    if request.method=='POST':
        exigir_permissao(request,'recibos.preparar');g=entrada(request)
        ss.registrar_documentos(rede,data,objeto(Modalidade,g.get('modalidade'),rede=rede),g.get('empenhos'),g.get('notas'),g.get('fonte'),request.user)
    linhas=[]
    usadas=set(Entrega.objects.filter(rede=rede,data=data).values_list('modalidade_id',flat=True))
    for m in rede.modalidades.filter(pk__in=usadas):
        d=DocumentosSemana.objects.filter(rede=rede,data=data,modalidade=m).first()
        conferencias=ss.conferir_documentos(d) if d else []
        # No XML, PEM, raw response body or custody secret reaches the browser.
        seguros=[]
        for c in conferencias:
            seguros.append({k:publico(c.get(k)) for k in ('numero','conferida','cadastro_consistente','documentacao_verificada','problemas')})
        linhas.append({'modalidade':m,'documentos':d,'conferencia':seguros,'historico':historico(d) if d else []})
    return resposta(rede,data,linhas=linhas,opcoes=opcoes(rede))


@contrato(metodo=('GET','POST'),permissao='recibos.ver')
def entrega(request,pk):
    rede,data,_,_=selecao(request);e=objeto(Entrega,pk,rede=rede,data=data)
    if request.method=='POST':
        exigir_permissao(request,'recibos.preparar');g=entrada(request);motivo=g.get('motivo');acao=g.get('acao')
        if acao=='ajustar':servicos.ajustar_item(objeto(ItemEntrega,g.get('item'),entrega=e),numero(g.get('quantidade')),motivo,request.user)
        elif acao=='rota':servicos.trocar_rota(e,objeto(Rota,g.get('rota'),rede=rede),motivo,request.user)
        elif acao=='cancelar':servicos.cancelar_entrega(e,motivo,request.user)
        else:raise Http404
        e.refresh_from_db()
    return resposta(rede,data,entrega=e,itens=[{'item':i,'historico':historico(i),'produto':i.produto} for i in e.itens.select_related('produto')],
        recibos=list(e.recibos.all()),historico=historico(e),opcoes=opcoes(rede))


@contrato(metodo=('GET','POST'),permissao='recibos.ver')
def recibo(request,pk):
    rede,data,_,_=selecao(request);r=objeto(Recibo,pk,rede=rede,data=data)
    if request.method=='POST':
        exigir_permissao(request,'recibos.anular');g=entrada(request)
        if g.get('acao')!='anular':raise Http404
        servicos.anular(r,request.user,g.get('motivo'))
    return resposta(rede,data,recibo=r,snapshot=r.dados,historico=historico(r),integridade=servicos._hash(r.dados)==r.hash)


@contrato(permissao='recibos.ver')
def trilha(request):
    rede,data,_,_=selecao(request);linhas=relatorio.trilha(rede,data)
    if request.GET.get('formato')=='csv':
        r=HttpResponse(relatorio.trilha_csv(linhas),content_type='text/csv; charset=utf-8')
        r['Content-Disposition']=f'attachment; filename="trilha_{data:%Y%m%d}.csv"';return r
    return resposta(rede,data,linhas=linhas,colunas=relatorio.COLUNAS)


class FormModelo(forms.ModelForm):
    class Meta:
        model=ModeloRecibo
        fields=['codigo','versao','nome','renderizador','configuracao','vigencia_inicio','vigencia_fim','observacoes']


@contrato(metodo=('GET','POST'),permissao='recibos.ver')
def modelos(request):
    from django.contrib import admin
    rede,data,_,_=selecao(request)
    cadastro=admin.site._registry[ModeloRecibo]
    if request.method=='POST':
        exigir_permissao(request,'recibos.modelos');g=entrada(request)
        m=objeto(ModeloRecibo,g['modelo'],rede=rede) if g.get('modelo') else ModeloRecibo(rede=rede)
        if g.get('acao')=='publicar':
            if not m.pk:raise Http404
            servicos.publicar_modelo(m,request.user)
        elif g.get('acao')=='salvar':
            permitido=cadastro.has_change_permission(request,m) if m.pk else cadastro.has_add_permission(request)
            if not permitido:raise PermissionDenied
            form=FormModelo(g,instance=m)
            if not form.is_valid():return erro('validacao','Confira os campos do modelo.',422,dict(form.errors))
            m=form.save(commit=False);m._history_user=request.user;m._change_reason='Configuração pela interface de Recibos';m.save()
        else:raise Http404
        return resposta(rede,data,modelo=m,historico=historico(m))
    return resposta(rede,data,modelos=[{'modelo':m,'historico':historico(m),'pode_editar':cadastro.has_change_permission(request,m)} for m in ModeloRecibo.objects.filter(rede=rede)],
        pode_criar=cadastro.has_add_permission(request),
        renderizadores=[{'id':k,'rotulo':v} for k,v in ModeloRecibo.RENDERIZADORES])


def nota_publica(n,rede):
    from fiscal.models import CapturaConsulta
    from .documentos import conferir
    c=conferir(n,rede);captura=CapturaConsulta.objects.filter(nota=n).first()
    return {'id':n.pk,'rotulo':str(n),'numero':n.numero,'chave':n.chave,'serie':n.serie,'ambiente':n.ambiente,'status':n.status,'tipo':n.tipo,
            'programa':n.programa_entrega_id,'empenho':n.empenho_id,'empenho_numero':n.empenho_numero,
            'valor_total_centavos':int(n.valor_total*100),'problemas':c['problemas'],
            'cadastro_documental':{k:c.get(k) for k in ('estrutura','correspondencia','assinaturas','confianca_local','aprovada')},
            'ultima_captura':{'instante':captura.recebida_em,'codigo':captura.codigo,'documento_hash':captura.documento_hash,
                              'procedencia':'consulta armazenada; conferir alcance e idade, não aprova vínculos'} if captura else None,
            'itens':[{'id':i.pk,'rotulo':str(i),'produto':str(i.produto),'quantidade':str(i.quantidade),'unidade':i.unidade_fiscal(),
                      'valor_unitario_centavos':int(i.valor_unitario*100)} for i in n.itens.all()]}


@contrato(metodo=('GET','POST'),permissao='recibos.ver')
def fiscal(request):
    from fiscal.models import Nota, ItemNota, ProgramacaoConsulta, PendenciaFiscal, AjusteMetadados, ProgramaEntrega
    from fornecimentos.models import Empenho
    from fiscal import consultas
    from fiscal.diagnostico_conexao import FalhaComunicacao
    rede,data,_,_=selecao(request)
    notas=Nota.objects.filter(participante__comprador_id=rede.comprador_id) if rede.comprador_id else Nota.objects.none()
    resultado=None
    if request.method=='POST':
        g=entrada(request);acao=g.get('acao');motivo=g.get('motivo','')
        if acao in ('consultar','fornecer_xml','referenciar','metadados','propor'):
            n=objeto(notas,g.get('nota'))
            reg.autorizar(request.user,'aprovar' if acao=='metadados' else 'fornecer',rede,n)
        if acao=='consultar':
            try:resultado=consultas.consultar(n.pk)
            except (FalhaComunicacao,ConnectionError) as e:raise ValidationError(str(e))
        elif acao=='fornecer_xml':resultado=reg.fornecer_xml(n.pk,rede,arquivo(request,'fonte',limite=5*1024*1024),motivo,request.user)
        elif acao=='referenciar':
            doc=objeto(DocumentosSemana,g.get('documentos'),rede=rede,data=data)
            resultado=reg.referenciar(doc.pk,n.pk,g.get('chave',''),arquivo(request,'fonte',limite=5*1024*1024),motivo,request.user)
        elif acao=='metadados':
            e=objeto(Empenho,g.get('empenho'),comprador_id=rede.comprador_id)
            resultado=reg.ajustar_metadados(n.pk,rede,objeto(ProgramaEntrega,g.get('programa')).pk,e.pk,arquivo(request,'fonte',limite=5*1024*1024),motivo,request.user)
        elif acao=='propor':
            r=objeto(Recibo,g.get('recibo'),rede=rede,data=data)
            resultado=reg.propor(r.pk,n.pk,g.get('natureza'),motivo,arquivo(request,'fonte',limite=5*1024*1024),request.user,g.get('idempotencia',''))
        elif acao=='alocar':
            c=objeto(RegularizacaoFiscal,g.get('caso'),recibo__rede=rede,recibo__data=data)
            reg.autorizar(request.user,'fornecer',rede)
            o=objeto(ItemNota,g.get('original'),nota=c.original);d=objeto(ItemNota,g.get('devolucao'),nota__in=notas);n=objeto(ItemNota,g.get('nova'),nota__in=notas)
            try:linha=int(g.get('linha'))
            except (TypeError,ValueError):raise ValidationError('Linha do snapshot inválida.')
            if linha<0:raise ValidationError('Linha do snapshot inválida.')
            resultado=reg.alocar(c.pk,linha,o.pk,d.pk,n.pk,numero(g.get('quantidade')),request.user)
        elif acao in ('conferir','aprovar','reabrir'):
            c=objeto(RegularizacaoFiscal,g.get('caso'),recibo__rede=rede,recibo__data=data)
            resultado=reg.reabrir(c.pk,motivo,request.user) if acao=='reabrir' else reg.transicionar(c.pk,acao,motivo,request.user)
        else:raise Http404
    busca=request.GET.get('busca_nf','');termos=[s.strip() for s in busca.split(',') if s.strip()][:20]
    if termos:
        from django.db.models import Q
        nums=[int(t) for t in termos if t.isascii() and t.isdigit() and len(t)<=9]
        notas=notas.filter(Q(numero__in=nums)|Q(chave__in=termos))
    ids=list(notas.values_list('pk',flat=True));casos=RegularizacaoFiscal.objects.filter(recibo__rede=rede,recibo__data=data)
    # Result DTO must not serialize a connection/capture's sealed raw body.
    return resposta(rede,data,notas=[nota_publica(n,rede) for n in notas.prefetch_related('itens')],
        documentos=list(DocumentosSemana.objects.filter(rede=rede,data=data)),recibos=list(Recibo.objects.filter(rede=rede,data=data)),
        referencias=list(ReferenciaNota.objects.filter(documentos__rede=rede,documentos__data=data)),
        ajustes=[{'id':a.pk,'nota':a.nota_id,'autor':str(a.autor),'motivo':a.motivo,'antes':a.antes,'depois':a.depois,'fonte_hash':a.fonte_hash} for a in AjusteMetadados.objects.filter(nota_id__in=ids)],
        casos=[{'caso':c,'alocacoes':list(c.alocacoes.all()),'eventos':list(c.eventos.values('estado','motivo','autor_id','criada_em'))} for c in casos],
        programacoes=list(ProgramacaoConsulta.objects.filter(nota_id__in=ids).values('nota_id','proxima','etapas','tentativas','alerta')),
        pendencias=list(PendenciaFiscal.objects.filter(recibo__rede=rede).values('id','recibo_id','nota_id','motivo')),
        empenhos=[{'id':e.pk,'rotulo':str(e)} for e in Empenho.objects.filter(comprador_id=rede.comprador_id)],
        opcoes=opcoes(rede),idempotencia=secrets.token_hex(16),
        ambiente_consulta='simulado em staging' if getattr(settings,'COOPEMA_TRANSPORTE_SIMULADO',False) else 'depende de autorização de consumo',
        acao_concluida=request.method=='POST')


@contrato(permissao='recibos.ver')
def demonstrativo(request,pk):
    # Existing renderer and permission check, with an additional date/object boundary.
    from .views_fiscais import demonstrativo as existente
    rede,data,_,_=selecao(request);objeto(RegularizacaoFiscal,pk,recibo__rede=rede,recibo__data=data)
    return existente(request,caso_id=pk)


@contrato(permissao='recibos.ver')
def imprimir(request):
    rede,data,filtros,estado=selecao(request)
    rs=Recibo.objects.filter(rede=rede,data=data,status=Recibo.EMITIDO)
    if estado and estado!='emitido':rs=rs.none()
    for filtro,field in [('modalidade','modalidade_id'),('escola','escola_id'),('entrega','entrega_id')]:
        if filtro in filtros:rs=rs.filter(**{field:filtros[filtro]})
    if request.GET.get('recibo'):rs=rs.filter(pk=objeto(rs,request.GET['recibo']).pk)
    recibos=[r for r in rs if 'rota' not in filtros or str(r.dados.get('rota'))==str(filtros['rota'])]
    return pdf(servicos.pdf_emitidos(sorted(recibos,key=lambda r:r.numero)),f'recibos-{data.isoformat()}.pdf')


@contrato(permissao='recibos.ver')
def download(request,tipo,pk):
    from fiscal.models import AjusteMetadados
    rede,data,_,_=selecao(request)
    if tipo=='importacao':
        exigir_permissao(request,'recibos.importar');obj=objeto(Importacao,pk,rede=rede);campo=obj.arquivo;nome=obj.nome_original
    elif tipo=='alteracao':
        exigir_permissao(request,'recibos.importar');obj=objeto(AlteracaoSemana,pk,rede=rede,data=data);campo=obj.documento;nome=obj.nome_original
    elif tipo=='referencia':obj=objeto(ReferenciaNota,pk,documentos__rede=rede,documentos__data=data);campo=obj.fonte;nome='fonte-referencia'
    elif tipo=='regularizacao':obj=objeto(RegularizacaoFiscal,pk,recibo__rede=rede,recibo__data=data);campo=obj.fonte;nome='fonte-regularizacao'
    elif tipo=='ajuste':
        if not rede.comprador_id:raise Http404
        obj=objeto(AjusteMetadados,pk,nota__participante__comprador_id=rede.comprador_id);campo=obj.fonte;nome='fonte-ajuste'
    else:raise Http404
    return FileResponse(campo.open('rb'),as_attachment=True,filename=Path(nome).name,content_type='application/octet-stream')
