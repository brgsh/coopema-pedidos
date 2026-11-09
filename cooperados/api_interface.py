"""Cooperados, admission and capital: native operations and object authorization."""
from django.urls import path
from django.utils import timezone
from pedidos.api_interface import contrato
from pedidos.api_projecao import executar
from pedidos.api_governanca import resposta,paginar,esquema,campo,oculto,escolha,acao
from pedidos.perfis import pode
from .models import Cooperado,Admissao,Desligamento
P='/api/v1/cooperados/'

def construir(request,match,c):
    c=paginar(request,match,c)
    n=match.url_name;url=request.path;acts=[];files=[];links=[];filters=[];edit=pode(request.user,'cooperados.editar');cap=pode(request.user,'capital.editar');portal=n=='meu_cadastro'
    def add(t,fs=(),a='',u=url,e='O Django confere o cadastro e registra a alteração e seu histórico. Cadastro preenchido não comprova documento oficial.'):
        acts.append(acao(t,u,fs,a,e))
    def link(t,p):links.append({'titulo':t,'url':'/app/cooperados/'+p})
    def data(nome='data',label='Data'):return campo(nome,label,timezone.localdate().isoformat(),tipo='date',obrigatorio=True)
    titulos={'cooperados_lista':'Cooperados e pendências','cooperado_editar':'Cadastro do cooperado','cooperado_novo':'Novo cooperado','unidades_lista':'Unidades produtivas','unidade_editar':'Unidade, CAF e propriedades','propriedade_editar':'Propriedade e talhões','setores_lista':'Setores e coordenação','setor_novo':'Novo setor','setor_editar':'Editar setor','admissoes_lista':'Propostas de admissão','admissao_nova':'Nova proposta de admissão','desligamentos_lista':'Desligamentos e recursos','desligamento_novo':'Abrir desligamento','capital_painel':'Capital social','capital_socio':'Capital do associado','livro_de_matricula':'Livro de Matrícula','cooperados_importar':'Importar cooperados','meu_cadastro':'Meu cadastro e documentos'}
    if n=='cooperados_lista':
        filters=[campo('q','Nome, matrícula, CPF ou CAF',c['busca']),campo('situacao','Situação',c['situacao'],tipo='select',opcoes=[{'id':k,'rotulo':v} for k,v in Cooperado.SITUACOES]),campo('pendencias','Somente pendências',request.GET.get('pendencias',''),tipo='select',opcoes=[{'id':'1','rotulo':'Com pendências'}])]
        if edit:link('Novo cooperado','cooperados/novo/')
    if n in {'cooperado_editar','cooperado_novo','unidade_editar','propriedade_editar','setor_novo','setor_editar','admissao_nova','desligamento_novo'} and edit:add('Salvar cadastro' if n not in {'admissao_nova','desligamento_novo'} else 'Registrar proposta' if n=='admissao_nova' else 'Registrar pedido de desligamento',esquema(c['form']))
    co=c.get('cooperado')
    if n=='cooperado_editar' and co:
        link('Capital deste associado',f'capital/{co.pk}/');links.append({'titulo':'Compromissos de fornecimento','url':f'/app/fornecimentos/compromissos/{co.pk}/'})
        c['acesso']={'usuario':co.user.username if co.user_id else 'Sem acesso','ativo':co.user.is_active if co.user_id else False,'senha_provisoria':co.trocar_senha}
        if edit:
            add('Bloquear acesso' if co.user_id and co.user.is_active else 'Liberar acesso' if co.user_id else 'Criar acesso provisório',u=P+f'cooperados/{co.pk}/'+('acesso/' if co.user_id else 'criar-acesso/'),e=f'{co.nome}: altera somente o acesso ao portal. A senha provisória precisa ser trocada pelo titular.')
            if co.user_id:add('Gerar nova senha provisória',u=P+f'cooperados/{co.pk}/nova-senha/',e=f'{co.nome}: invalida a senha anterior e exige troca. Não envia mensagem externa.')
            for key,t,suffix in [('vinculo_form','Vincular unidade','unidade/'),('representante_form','Cadastrar representante','representantes/'),('documento_form','Guardar documento','documentos/')]:add(t,esquema(c[key]),u=P+f'cooperados/{co.pk}/'+suffix)
            for v in c['vinculos']:add('Retirar vínculo '+str(v.pk),u=P+f'cooperados/vinculos/{v.pk}/remover/',e=f'Retira o vínculo de {co} com {v.unidade}. A unidade e seus documentos permanecem.')
            for r in c['representantes']:add('Retirar representante '+str(r.pk),u=P+f'cooperados/representantes/{r.pk}/remover/')
    if n in {'cooperado_editar','meu_cadastro'}:
        files += [{'titulo':'Documento '+str(d)+' · '+('substituído' if d.substituido_em else 'vigente'),'url':P+f'cooperados/documentos/{d.pk}/arquivo/'} for d in c.get('documentos',[]) if d.arquivo]
    if n=='unidades_lista':filters=[campo('q','Buscar unidade ou CAF',c['busca'])]
    if n=='unidade_editar' and edit:
        u=c['unidade'];add('Cadastrar propriedade',esquema(c['propriedade_form']),u=P+f'unidades/{u.pk}/propriedades/')
        for v in c['vinculos']:add('Retirar vínculo '+str(v.pk),[oculto('voltar','unidade')],u=P+f'cooperados/vinculos/{v.pk}/remover/')
    if n=='propriedade_editar' and edit:
        prop=c['propriedade'];add('Cadastrar talhão',esquema(c['talhao_form']),u=P+f'propriedades/{prop.pk}/talhoes/')
        for t in c['talhoes']:add(('Desativar' if t.ativo else 'Reativar')+' talhão '+str(t.pk),u=P+f'talhoes/{t.pk}/ativo/')
    if n=='setores_lista' and edit:link('Novo setor','setores/novo/')
    if n=='admissoes_lista' and edit:
        link('Nova proposta','admissoes/nova/')
        for a in c['admissoes']:
            base=P+f'admissoes/{a.pk}/';efeito=f'Proposta de {a.nome}, CPF {a.cpf}, estado {a.get_status_display()}. '
            if a.status==Admissao.PROPOSTA:add('Referendar proposta '+str(a.pk),[escolha('coordenador_1','Primeiro membro da coordenação',a.setor.coordenacao()),escolha('coordenador_2','Segundo membro da coordenação',a.setor.coordenacao()),data()],u=base+'referendar/',e=efeito+'Registra referendo; não é aprovação da assembleia.')
            if a.status==Admissao.REFERENDADA:add('Aprovar admissão '+str(a.pk),[escolha('encontro','Assembleia que aprovou',c['assembleias'])],u=base+'aprovar/',e=efeito+'Cria associado, matrícula e vínculo com a CAF. Exige comprovação da decisão oficial fora deste ensaio.')
            if a.status in (Admissao.PROPOSTA,Admissao.REFERENDADA):add('Recusar proposta '+str(a.pk),[campo('motivo','Motivo',tipo='textarea'),escolha('encontro','Assembleia quando houver',c['assembleias'])],u=base+'recusar/',e=efeito+'Registra a recusa e seu motivo.')
    if n=='desligamentos_lista' and edit:
        link('Novo desligamento','desligamentos/novo/')
        for d in c['desligamentos']:
            if d.status!=Desligamento.ABERTO:continue
            for code,title,fs in [('levar-ao-ca','Registrar análise do conselho',[data()]),('notificar','Registrar notificação',[data()]),('recurso','Registrar recurso',[data()]),('concluir','Concluir desligamento',[data(),escolha('encontro','Assembleia deliberativa',c['assembleias'])]),('cancelar','Cancelar desligamento',[campo('motivo','Motivo',tipo='textarea')])]:
                if code=='levar-ao-ca' and (d.tipo!=Desligamento.DEMISSAO or d.levado_ao_ca_em):continue
                if code in ('notificar','recurso') and d.tipo==Desligamento.DEMISSAO:continue
                if code=='recurso' and not d.notificado_em:continue
                if code=='concluir' and not (d.levado_ao_ca_em if d.tipo==Desligamento.DEMISSAO else d.notificado_em):continue
                add(title+' '+str(d.pk),fs,u=P+f'desligamentos/{d.pk}/{code}/',e=f'{d.cooperado}; {d.get_tipo_display()}; estado {d.get_status_display()}. O serviço confere etapas, datas e decisão; conclusão não paga restituição automaticamente.')
    if n=='cooperados_importar':
        add('Diagnosticar planilha',[campo('planilha','Planilha fictícia',tipo='file',aceita='.csv,.xlsx',obrigatorio=True)],a='diagnosticar',e='Apenas lê e valida a planilha; mostra registros existentes e divergências, sem gravar cadastro, vínculo ou histórico.')
        add('Conferir e aplicar planilha',[campo('planilha','Planilha fictícia',tipo='file',aceita='.csv,.xlsx',obrigatorio=True)],e='Aplica tudo ou nada. Registros existentes são mantidos; divergências não são atualizadas automaticamente. Confira o resultado e corrija o arquivo antes de reenviar.')
        files.append({'titulo':'Baixar modelo de planilha','url':P+'cooperados/importar/modelo.xlsx'})
    if n=='capital_painel':
        if cap:add('Registrar chamada extraordinária',[escolha('encontro','Assembleia deliberativa',c['assembleias']),campo('quotas','Quotas por associado',obrigatorio=True),campo('parcelas','Parcelas',obrigatorio=True),data('vencimento','Primeiro vencimento')],u=P+'capital/chamada/',e='A chamada subscreve quotas e gera parcelas para todos os associados ativos; não comprova integralização nem gera recebimento em caixa. Só uma chamada por assembleia.')
        for row in c['r']['linhas']:link('Capital de '+str(row['cooperado']),f'capital/{row["cooperado"].pk}/')
    if n=='capital_socio' and cap:
        co=c['c'];base=P+f'capital/{co.pk}/';effect=f'{co}; quotas {c["quotas"]}; integralizado R$ {c["integralizado"]}; saldo R$ {c["integralizado"]}. '
        if co.situacao!=Cooperado.DESLIGADO:add('Subscrever quotas',[campo('quotas','Quantidade de quotas','1',obrigatorio=True),data()],u=base+'subscrever/',e=effect+'Gera nova subscrição e parcelas. Repetir cria outra subscrição válida; confira o livro antes de confirmar. Não recebe dinheiro.')
        if co.situacao!=Cooperado.DESLIGADO and c['quotas']:add('Transferir quotas',[escolha('para','Associado que recebe',c['colegas']),campo('quotas','Quotas a transferir',obrigatorio=True),campo('termo','Termo assinado no Livro',obrigatorio=True),data()],u=base+'transferir/',e=effect+'Escritura saída e entrada entre associados e exige termo e limite. Não movimenta caixa.')
        if co.situacao==Cooperado.DESLIGADO and c['integralizado']>0:add('Programar restituição',[escolha('encontro','AGO que liberou a restituição',c['ordinarias']),campo('parcelas','Parcelas',obrigatorio=True),data('vencimento','Primeiro vencimento')],u=base+'programar/',e=effect+'Reserva o saldo do desligado em parcelas; não é pagamento. Exige AGO do exercício devido.')
        if co.situacao==Cooperado.DESLIGADO and c['integralizado']>0:add('Restituir capital',[escolha('encontro','AGO que liberou a restituição',c['ordinarias']),escolha('conta','Conta de saída',c['contas']),campo('valor','Valor a restituir',obrigatorio=True),data()],u=base+'restituir/',e=effect+'Registra restituição no livro e despesa patrimonial no financeiro fictício; não envia transferência bancária.')
        for p in c['parcelas']:
            if not p.pago_em:add(('Pagar restituição ' if p.devolucao else 'Receber parcela ')+str(p.pk),[escolha('conta','Conta',c['contas']),data()],u=P+f'capital/parcelas/{p.pk}/'+('pagar-restituicao/' if p.devolucao else 'receber/'),e=effect+f'Parcela {p.pk}: R$ {p.valor}; vencimento {p.vencimento}. Gera lançamento no livro e movimento patrimonial na conta selecionada; repetir é bloqueado.')
    if n=='capital_socio' and c['c'].situacao==Cooperado.DESLIGADO:
        c={**c,'capital_a_restituir':c['integralizado']};c.pop('a_integralizar',None);c.pop('integralizado',None)
    if n=='livro_de_matricula':files.append({'titulo':'Imprimir Livro de Matrícula no Django','url':'/legado/capital/livro-de-matricula/'})
    return resposta(titulos.get(n,'Cooperados'),c,acts,files,links,filters,portal,'Dados cadastrais, documento anexado e aprovação oficial são verificações distintas. Ensaio com dados fictícios.')

@contrato(metodo=('GET','POST'))
def interface(request,caminho='cooperados/'):
    return executar(request,'cooperados',caminho,construir)
@contrato(metodo=('GET','POST'),permissao='cooperados.editar')
def acesso_gerado(request):
    from django.http import JsonResponse
    if request.method=='POST':
        d=request.session.pop('credenciais',None)
        if d:d={k:v for k,v in d.items() if k in {'nome','usuario','senha','provisoria'}}
        return JsonResponse({'versao':1,'titulo':'Acesso provisório gerado','dados':{'acesso':d or 'Acesso já consultado ou ausente.'},'acoes':[],'links':[{'titulo':'Voltar aos cooperados','url':'/app/cooperados/cooperados/'}]})
    return JsonResponse({'versao':1,'titulo':'Consultar acesso gerado','dados':{'orientacao':'Consulte uma vez, entregue ao titular por canal seguro e exija a troca. Nenhuma mensagem externa é enviada.'},'acoes':[acao('Consultar acesso uma vez',request.path)] if request.session.get('credenciais') else []})
urlpatterns=[path('acesso-gerado/',acesso_gerado),path('',interface),path('<path:caminho>',interface)]
