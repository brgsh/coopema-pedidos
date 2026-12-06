"""Meeting forms and explicit decisions over native services, without external messages."""
from django.urls import path
from pedidos.api_interface import contrato
from pedidos.api_projecao import executar
from pedidos.api_governanca import resposta,paginar,esquema,campo,oculto,escolha,acao
from pedidos.perfis import pode
from assistente.tarefas import bloco
P='/api/v1/assembleias/'

def construir(request,match,c):
    c=paginar(request,match,c)
    n=match.url_name;url=request.path;acts=[];files=[];links=[];filters=[];edit=pode(request.user,'assembleias.editar');config=pode(request.user,'assembleias.configurar')
    def add(t,fs=(),a='',e='O Django valida os campos, o estado e a permissão antes de gravar.'):
        acts.append(acao(t,url,fs,a,e))
    if n=='encontros':
        filters=[campo('tipo','Tipo',c['tipo'],tipo='select',opcoes=[{'id':k,'rotulo':v} for k,v in c['tipos']]),campo('ano','Ano',c['ano'])]
        if edit:links.append({'titulo':'Novo encontro','url':'/app/assembleias/assembleias/novo/'})
    if n in {'encontro_novo','assembleias_livro','assembleias_livro_novo'} and edit:add('Criar encontro' if n=='encontro_novo' else 'Salvar livro',esquema(c['form']))
    if n in {'assembleias_cooperativa','assembleias_modelo'} and config:add('Salvar configuração',esquema(c['form']))
    if n=='assembleias_livros' and edit:links.append({'titulo':'Novo livro','url':'/app/assembleias/assembleias/livros/novo/'})
    if n=='encontro':
        en=c['encontro'];effect=f'{en}; estado {en.get_status_display()}; data {en.data}; aptos {c["aptos"]}; presentes {c["presentes"]}; quórum {c["quorum"]}. '
        def task(t,fs=(),a='',e=''):add(t,fs,a,effect+e)
        files=[{'titulo':t,'url':P+f'assembleias/{en.pk}/{s}/'} for t,s in [('Edital','edital'),('Ata para impressão','ata'),('Lista de presença','presenca')]]
        if en.arquivo:files.append({'titulo':'Ata assinada arquivada' if en.travada() else 'Arquivo assinado anterior — encontro reaberto','url':P+f'assembleias/{en.pk}/ata-assinada/'})
        links += [{'titulo':'Versão da ata '+str(h.history_id)+' · '+str(h.history_date),'url':f'/app/assembleias/assembleias/{en.pk}/versoes/{h.history_id}/'} for h in en.history.all()[:50]]
        vistos=set()
        for h in en.history.exclude(arquivo=''):
            if str(h.arquivo) in vistos:continue
            vistos.add(str(h.arquivo))
            files.append({'titulo':'Versão arquivada '+str(h.history_id),'url':P+f'assembleias/{en.pk}/versoes/{h.history_id}/arquivo/'})
        if edit:
            if en.travada():task('Reabrir ata assinada',[campo('motivo','Motivo da reabertura',tipo='textarea',obrigatorio=True)],'reabrir','Reabre com motivo e mantém arquivo anterior no armazenamento. Exige novo arquivamento após a revisão.')
            else:
                task('Salvar dados do encontro',esquema(c['form']),'dados','Atualiza o registro; não aprova sobras nem capital por si só.')
                task('Incluir assunto na pauta',[campo('titulo','Assunto',obrigatorio=True)],'pauta_nova','Inclui item sem decisão aprovada.')
                for item,form in c['itens']:
                    task('Salvar pauta '+str(item.pk),[oculto('item',item.pk),*esquema(form)],'pauta_item','Registra discussão e deliberação no histórico; documento oficial continua exigindo assinatura.')
                    task('Retirar pauta '+str(item.pk),[oculto('item',item.pk)],'pauta_remover','Retira somente o item selecionado.')
                task('Registrar presenças',[campo('presente','Associados presentes',[str(p.pk) for p in c['presencas'] if p.presente],tipo='select',multiplo=True,opcoes=[{'id':p.pk,'rotulo':p.nome} for p in c['presencas']]),campo('convidados','Convidados, um por linha',tipo='textarea'),*[campo('just_'+str(p.pk),'Justificativa de '+p.nome,p.justificativa) for p in c['presencas'] if p.cooperado_id]],'presenca','Atualiza presença e quórum; não registra voto nem assinatura automaticamente.')
                task('Registrar reunião preparatória',[escolha('setor','Setor',c['setores']),campo('data','Data',tipo='date',obrigatorio=True),campo('hora','Hora',tipo='time'),campo('local','Local')],'prep_nova','Registra a reunião do setor; não marca como realizada.')
                for r in c['preparatorias']:
                    task('Marcar preparatória realizada '+str(r.pk),[oculto('reuniao',r.pk)],'prep_realizada','Registra a realização da preparatória selecionada.')
                    task('Retirar preparatória '+str(r.pk),[oculto('reuniao',r.pk)],'prep_remover','Retira a preparatória selecionada.')
                if not en.aviso_id and en.status in ('rascunho','convocada'):task('Publicar convocação no portal',a='convocar',e='Publica aviso interno para destinatários selecionados. Não envia e-mail, WhatsApp ou comunicação externa.')
                task('Gerar texto da ata',a='gerar_ata',e='Substitui o texto pelo modelo com os dados atuais; ainda não é ata assinada.')
                task('Salvar texto da ata',[campo('texto','Texto da ata',en.texto,tipo='textarea')],'salvar_ata','Guarda a versão do texto; ainda não é decisão oficial comprovada.')
                if en.status in ('rascunho','convocada'):task('Encerrar encontro',a='encerrar',e='Registra reunião realizada após validações nativas. Assinatura e decisões vinculadas têm ações próprias.')
                if en.status=='realizada':task('Arquivar ata assinada',esquema(c['assinar']),'assinar','Arquiva documento com hash e trava a ata. Confira o arquivo oficial antes de confirmar.')
    ia=[]
    if n=='encontro' and edit and not c['encontro'].travada():ia.append(bloco('assembleias.anotacoes','Passar as anotações para a pauta','Cole as anotações ou a transcrição da reunião. O assistente distribui o que foi dito pelos itens da pauta (o que foi tratado, deliberação e votos) e a mesa. Você confere a prévia e aplica; depois gere o texto da ata pelo modelo.',params={'encontro':c['encontro'].pk},exemplo='Abertura 19h10 pelo presidente Malcon, secretário Claudio. Item 1 contas de 2025: tesoureiro apresentou, aprovadas por unanimidade...',botao='Ler as anotações'))
    r=resposta({'encontros':'Assembleias e reuniões','encontro_novo':'Novo encontro','encontro':'Encontro, pauta e documentos','assembleias_livros':'Livros obrigatórios','assembleias_modelos':'Modelos de documentos','assembleias_cooperativa':'Dados da cooperativa'}.get(n,'Governança e documentos'),c,acts,files,links,filters,limites='Rascunho, reunião realizada e decisão oficial comprovada são estados distintos. Publicação somente no portal da cooperativa.')
    if ia:r['assistente']=ia
    return r
@contrato(metodo=('GET','POST'),permissao='assembleias.ver')
def interface(request,caminho='assembleias/'):
    return executar(request,'assembleias',caminho,construir)
@contrato(permissao='assembleias.ver')
def arquivo_versao(request,encontro_id,historico_id):
    from django.shortcuts import get_object_or_404
    from pedidos.views import _arquivo
    from .models import Encontro
    en=get_object_or_404(Encontro,pk=encontro_id);h=get_object_or_404(en.history,history_id=historico_id)
    return _arquivo(h.instance.arquivo,f'ata-{en.pk}-versao-{historico_id}')
@contrato(permissao='assembleias.ver')
def versao_ata(request,encontro_id,historico_id):
    from django.shortcuts import get_object_or_404
    from django.http import JsonResponse
    from .models import Encontro
    en=get_object_or_404(Encontro,pk=encontro_id);h=get_object_or_404(en.history,history_id=historico_id)
    return JsonResponse({'versao':1,'titulo':'Versão registrada da ata','dados':{'versao':{'encontro':en.pk,'versao':h.history_id,'registrada_em':h.history_date,'autor':str(h.history_user) if h.history_user_id else 'sistema','motivo':h.history_change_reason,'titulo':h.titulo,'data':h.data,'status':h.status,'texto':h.texto}},'acoes':[],'arquivos':[{'titulo':'Arquivo desta versão','url':P+f'assembleias/{en.pk}/versoes/{h.history_id}/arquivo/'}] if h.arquivo else [],'links':[{'titulo':'Voltar à versão atual','url':f'/app/assembleias/assembleias/{en.pk}/'}]})
urlpatterns=[path('assembleias/<int:encontro_id>/versoes/<int:historico_id>/',versao_ata),path('assembleias/<int:encontro_id>/versoes/<int:historico_id>/arquivo/',arquivo_versao),path('',interface),path('<path:caminho>',interface)]
