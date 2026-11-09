"""Explicit presentation contracts; no administrative CRUD is inferred from routes."""
from decimal import Decimal
from django import forms
from django.db import models
from pedidos.projecao_interface import publico,esquema,campo,oculto,escolha,acao

PAGINAS={'cooperados.cooperado':('cooperados','cooperados'),'cooperados.unidadeprodutiva':('cooperados','unidades'),'cooperados.propriedade':('cooperados','propriedades'),'cooperados.setor':('cooperados','setores'),'assembleias.encontro':('assembleias','assembleias'),'assembleias.livro':('assembleias','assembleias/livros'),'assembleias.modelo':('assembleias','assembleias/modelos')}

def dados(v,portal=False,nivel=0):
    """Do not expose paths, account metadata or support internals through a model serializer."""
    if nivel>7:return 'Confira na tarefa de origem'
    if isinstance(v,forms.BaseForm):return None
    if isinstance(v,models.Model):
        label=v._meta.label_lower
        if label.startswith('atendimento.'):
            allowed={'atendimento.solicitacao':{'id','ano','numero','assunto','categoria','status','aberta_em','atualizada_em','novidade_cooperado'},'atendimento.mensagem':{'id','texto','criada_em','status_anterior','status_novo'},'atendimento.aviso':{'id','tipo','titulo','texto','evento_em','local','pede_ciencia','publicado_em','retirado_em'},'atendimento.ciencia':{'id','em'}}[label]
            if not portal:allowed|={'prioridade','responsavel','prazo','novidade_equipe','cooperado','interna','autor','aberta_por','publicado_por','grupo','usuario'}
            r={'rotulo':str(v),**{f.name:(str(getattr(v,f.name)) if f.is_relation else getattr(v,f.name)) for f in v._meta.fields if f.name in allowed}}
            if label=='atendimento.mensagem':r['autor']=v.autor.get_full_name() or v.autor.username;r['equipe']=v.autor.is_staff
            if label=='atendimento.aviso' and hasattr(v,'ciencia'):r['ciencia']=dados(v.ciencia,portal,nivel+1)
            if label=='atendimento.solicitacao':r['url_tarefa']='/app/atendimento/'+('minhas-solicitacoes/' if portal else 'atendimento/')+str(v.pk)+'/'
            elif label=='atendimento.aviso' and not portal:r['url_tarefa']='/app/atendimento/atendimento/avisos/'+str(v.pk)+'/'
            return r
        r=publico(v,nivel)
        if isinstance(r,dict):
            if label in PAGINAS:
                m,p=PAGINAS[label];r['url_tarefa']='/app/'+m+'/'+p+'/'+str(v.pk)+'/'
            if portal:r.pop('historico_resumido',None);r.pop('url_tarefa',None)
            if label=='cooperados.cooperado':r['email']=v.email;r['pendencias_cadastrais']=v.pendencias()
        return r
    if isinstance(v,dict):
        r={str(k):dados(x,portal,nivel+1) for k,x in v.items() if not isinstance(x,forms.BaseForm)}
        for k,x in v.items():
            if k in {'capital_a_restituir','integralizado','a_integralizar','subscrito','em_atraso','a_restituir','atrasado','minimo','valor_da_quota'} and isinstance(x,Decimal):r[k+'_centavos']=int(x*100)
        return r
    if isinstance(v,(models.QuerySet,list,tuple,range,set)):return [dados(x,portal,nivel+1) for x in list(v)[:500]]
    return publico(v,nivel)

def resposta(titulo,c,actions=(),files=(),links=(),filters=(),portal=False,limites=''):
    safe={k:v for k,v in c.items() if not isinstance(v,forms.BaseForm) and k not in {'area','aba','pode_editar','assembleias','ordinarias','colegas','contas','form','assinar','itens','anos','tipos','status','categorias','_paginacao'}}
    if 'itens' in c:safe['pauta']=[x[0] for x in c['itens']]
    return {'versao':1,'titulo':titulo,'dados':dados(safe,portal),'acoes':list(actions),'arquivos':list(files),'links':list(links),'filtros':list(filters),'limites':limites,'paginacao':c.get('_paginacao')}


def paginar(request,match,c):
    from django.core.paginator import Paginator,InvalidPage
    from django.core.exceptions import ValidationError
    nomes={'cooperados_lista':'cooperados','unidades_lista':'unidades','setores_lista':'setores','admissoes_lista':'admissoes','desligamentos_lista':'desligamentos','livro_de_matricula':'linhas','encontros':'encontros','solicitacoes':'solicitacoes','minhas_solicitacoes':'solicitacoes'}
    key=nomes.get(match.url_name)
    if key:
        try:p=Paginator(c[key],20).page(request.GET.get('pagina','1'))
        except InvalidPage:raise ValidationError('Página fora do resultado. Volte à primeira página.')
        c={**c,key:list(p.object_list),'_paginacao':{'pagina':p.number,'paginas':p.paginator.num_pages,'total':p.paginator.count,'tamanho':20}}
    return c
