"""Private support projection. Ownership and note visibility stay in the native views."""
from django.urls import path
from pedidos.api_interface import contrato
from pedidos.api_projecao import executar
from pedidos.api_governanca import resposta,paginar,esquema,campo,oculto,escolha,acao
from pedidos.perfis import pode
from assistente.tarefas import bloco
P='/api/v1/atendimento/'

def construir(request,match,c):
    c=paginar(request,match,c)
    n=match.url_name;url=request.path;acts=[];files=[];links=[];filters=[];edit=pode(request.user,'atendimento.editar');portal=n in {'minhas_solicitacoes','minha_solicitacao','meus_avisos'}
    def add(t,fs=(),a='',u=url,e='Registra somente no atendimento interno, com autoria e cronologia; nenhuma comunicação externa é enviada.'):acts.append(acao(t,u,fs,a,e))
    if n=='solicitacoes':
        filters=[campo('q','Protocolo, cooperado ou assunto',c['busca']),campo('situacao','Situação',c['situacao'],tipo='select',opcoes=[{'id':k,'rotulo':v} for k,v in [('andamento','Em andamento'),('novidade','Com novidade'),('minhas','Minhas')]+c['status']]),campo('categoria','Categoria',c['categoria'],tipo='select',opcoes=[{'id':k,'rotulo':v} for k,v in c['categorias']])]
        if edit:links.append({'titulo':'Abrir solicitação pela equipe','url':'/app/atendimento/atendimento/nova/'})
    if n in {'solicitacao_nova_equipe','minhas_solicitacoes'} and (edit or portal):add('Abrir solicitação',esquema(c['form']))
    if n in {'solicitacao_detalhe','minha_solicitacao'}:
        s=c['solicitacao']
        if edit or (portal and not s.fechada()):add('Responder solicitação',esquema(c['form']),e=f'{s}; {s.assunto}; situação {s.get_status_display()}. Resposta interna fica restrita à equipe; mudança de situação é visível ao titular. Não envia mensagem externa.')
        files += [{'titulo':'Anexo da mensagem '+str(m.pk),'url':P+f'atendimento/mensagens/{m.pk}/anexo/'} for m in c['mensagens'] if m.anexo]
    if n=='avisos' and edit:links.append({'titulo':'Publicar aviso interno','url':'/app/atendimento/atendimento/avisos/novo/'})
    if n=='aviso_novo' and edit:add('Publicar aviso no portal',esquema(c['form']),e='Este fluxo nativo publica imediatamente no portal para o grupo selecionado ou todos. Não existe rascunho de aviso no modelo atual. Nenhum envio externo é realizado por esta ação.')
    if n=='aviso_detalhe':
        a=c['aviso']
        if a.anexo:files.append({'titulo':'Anexo do aviso','url':P+f'avisos/{a.pk}/anexo/'})
        if edit and not a.retirado_em:
            add('Retirar aviso do portal',a='retirar',u=P+f'atendimento/avisos/{a.pk}/acao/',e=f'{a.titulo}: retira a publicação; confirmações anteriores são preservadas.')
            if a.pede_ciencia and c['faltam']:add('Registrar ciência pela equipe',[escolha('cooperado','Destinatário que confirmou',c['faltam'])],a='ciencia',u=P+f'atendimento/avisos/{a.pk}/acao/',e=f'{a.titulo}: registra ciência informada por telefone ou pessoalmente, com o autor da equipe. Não é assinatura documental.')
    if n=='meus_avisos':
        for a in c['avisos']:
            if a.anexo:files.append({'titulo':'Anexo: '+a.titulo,'url':P+f'avisos/{a.pk}/anexo/'})
            if a.pede_ciencia and not a.ciencia:add('Li e estou ciente: '+a.titulo,u=P+f'avisos/{a.pk}/ciente/',e='Registra ciência deste aviso para o titular da sessão; repetir mantém uma confirmação.')
    ia=[]
    if n in {'solicitacao_nova_equipe','minhas_solicitacoes'} and (edit or portal):ia.append(bloco('atendimento.abrir','Conte com suas palavras','Escreva ou dite no celular o que você precisa. O assistente preenche o formulário abaixo para você conferir e enviar.' if portal else 'Escreva ou cole o que o cooperado pediu (telefone, WhatsApp, conversa). O assistente preenche o formulário para conferir.',alvo='Abrir solicitação',exemplo='o trator não veio na terça e preciso gradear a área do aipim antes da chuva'))
    if n=='solicitacao_detalhe' and edit:ia.append(bloco('atendimento.responder','Rascunho da resposta','Diga em poucas palavras o que responder. O assistente lê a conversa e escreve a resposta no formulário abaixo; nada é enviado sem você.',alvo='Responder solicitação',params={'solicitacao':c['solicitacao'].pk},exemplo='o trator vai na quinta de manhã, pedir para deixar a porteira aberta'))
    if n=='aviso_novo' and edit:ia.append(bloco('atendimento.aviso','Escrever o aviso','Descreva o aviso em poucas palavras (o quê, quando, onde). O assistente escreve título e texto no formulário abaixo.',alvo='Publicar aviso no portal',exemplo='reunião do setor Morungava sexta 19h no galpão para combinar o plantio de inverno'))
    r=resposta({'solicitacoes':'Fila de atendimento','minhas_solicitacoes':'Minhas solicitações','solicitacao_detalhe':'Atendimento da equipe','minha_solicitacao':'Minha solicitação','avisos':'Avisos da equipe','aviso_novo':'Novo aviso interno','aviso_detalhe':'Destinatários e ciências','meus_avisos':'Meus avisos'}.get(n,'Atendimento'),c,acts,files,links,filters,portal,'Avisos são publicações internas. Ciência, resposta e aprovação documental são registros distintos.')
    if ia:r['assistente']=ia
    return r
@contrato(metodo=('GET','POST'))
def interface(request,caminho='atendimento/'):
    return executar(request,'atendimento',caminho,construir)
urlpatterns=[path('',interface),path('<path:caminho>',interface)]
