"""Financial tasks: native views/services own all calculations and writes."""
from django.utils import timezone
from django import forms
from django.urls import include, path
from django.http import FileResponse,Http404
from django.shortcuts import get_object_or_404
from pedidos.api_interface import contrato
from pedidos.api_projecao import executar
from pedidos.projecao_interface import publico,esquema,campo,oculto,escolha,acao
from pedidos.perfis import pode
from . import extrato, servicos
from .apresentacao import construir_apresentacao
from .models import Movimento,Categoria,Conta
from .forms import BaixaForm
P='/api/v1/financeiro/'
TITULOS={'financeiro':'Financeiro — saldos e pendências','lancamentos':'Lançamentos e competências','lancamento_novo':'Novo lançamento','lancamento_editar':'Lançamento e histórico','contas_financeiras':'Contas e categorias','conta_nova':'Nova conta','conta_editar':'Conta','categoria_nova':'Nova categoria','categoria_editar':'Categoria','extrato_banco':'Extrato bancário e conciliação','resultado':'Resultado por competência ou caixa','fluxo':'Fluxo de caixa','orcamento':'Orçamento','projecao':'Projeções e cenários','projetos':'Projetos e viabilidade','projeto_novo':'Novo projeto','projeto_editar':'Editar projeto','projeto':'Análise do projeto','sobras':'Sobras e decisão da assembleia','exportar_financeiro':'Exportação para contabilidade'}

def construir(request,match,c):
    name=match.url_name;url=request.path+('?' + request.GET.urlencode() if request.GET else '');actions=[];files=[];links=[];filtros=[];editar=pode(request.user,'financeiro.editar')
    def add(t,fs=(),a='',u=url,e='Confira os valores, a competência, a origem e o efeito antes de confirmar. O Django revalida a operação.'):actions.append(acao(t,u,fs,a,e))
    if 'form' in c and editar:
        if name=='lancamento_editar' and c.get('movimento') and pode(request.user,'financeiro.autorizar'):
            from .forms import MovimentoForm
            c['form']=MovimentoForm(instance=c['movimento'],initial={'versao':servicos.versao(c['movimento'])},mostrar_justificativa=True)
        elif name=='lancamento_novo' and pode(request.user,'financeiro.autorizar'):
            from .forms import MovimentoForm
            c['form']=MovimentoForm(initial=c['form'].initial,mostrar_justificativa=True)
        campos_form = esquema(c['form'])
        if name == 'lancamento_novo':
            campos_form.append(campo('outro', 'Abrir outro lançamento após salvar', False, tipo='checkbox'))
        add('Importar extrato' if name=='extrato_banco' else 'Salvar '+('lançamento' if name.startswith('lancamento_') else 'cadastro'), campos_form)
    if name == 'financeiro' and editar:
        links.extend([
            {'titulo': 'Nova despesa', 'url': '/app/financeiro/lancamentos/novo/?tipo=despesa'},
            {'titulo': 'Nova receita', 'url': '/app/financeiro/lancamentos/novo/?tipo=receita'},
        ])
    if name=='financeiro' and editar:add('Trazer repasses de Fornecimentos',[dict(escolha('conta','Conta para os repasses',Conta.objects.filter(ativa=True)), obrigatorio=True)],u=P+'repasses/',e='Importa vínculos dos repasses ainda não trazidos; não é transferência bancária e não autoriza NF-e.')
    if name=='contas_financeiras' and editar:links += [{'titulo':'Nova conta','url':'/app/financeiro/contas/nova/'},{'titulo':'Nova categoria','url':'/app/financeiro/categorias/nova/'}]
    if name=='projetos' and editar:links.append({'titulo':'Novo projeto','url':'/app/financeiro/viabilidade/novo/'})
    if name=='lancamentos':
        filtros=[campo('q','Buscar',request.GET.get('q','')),campo('situacao','Situação',request.GET.get('situacao','abertos'),tipo='select',opcoes=[{'id':k,'rotulo':v} for k,v in c['situacoes']]),campo('tipo','Tipo',request.GET.get('tipo',''),tipo='select',opcoes=[{'id':k,'rotulo':v} for k,v in c['tipos']]),escolha('conta','Conta',c['contas'],request.GET.get('conta','')),escolha('categoria','Categoria',c['categorias'],request.GET.get('categoria','')),campo('inicio','Vence desde',request.GET.get('inicio',''),tipo='date'),campo('fim','Vence até',request.GET.get('fim',''),tipo='date')]
        if editar:links.append({'titulo':'Novo lançamento','url':'/app/financeiro/lancamentos/novo/'})
    movements=list(c.get('lancamentos',[]))
    if c.get('movimento'):movements.append(c['movimento'])
    if editar:
        for m in movements:
            if m.cancelado:continue
            pre=f'Movimento {m.pk}: {m.descricao}; R$ {m.valor:.2f}; competência {m.data}; origem {m.origem}. '
            if not m.pago():add('Registrar baixa — '+str(m.pk),esquema(BaixaForm(initial={'data':timezone.localdate(),'conta':m.conta})),u=P+f'lancamentos/{m.pk}/baixar/',e=pre+'Registra a baixa no controle financeiro da cooperativa.')
            else:add('Estornar baixa — '+str(m.pk),[campo('motivo','Motivo do estorno',tipo='textarea',obrigatorio=True)],u=P+f'lancamentos/{m.pk}/estornar/',e=pre+'Desfaz a baixa conforme origem, conciliação e exercício; preserva histórico.')
            add('Cancelar movimento — '+str(m.pk),[campo('motivo','Motivo do cancelamento',tipo='textarea',obrigatorio=True)],u=P+f'lancamentos/{m.pk}/cancelar/',e=pre+'Cancela conforme regras de origem/baixa/exercício, sem apagar histórico.')
    for m in movements:
        if m.anexo:files.append({'titulo':'Anexo do movimento '+str(m.pk),'url':P+f'documentos/{m.pk}/'})
    if name=='extrato_banco':
        filtros=[campo('ver','Mostrar',request.GET.get('ver','pendentes'),tipo='select',opcoes=[{'id':k,'rotulo':v} for k,v in c['opcoes']])]
        if editar:
            versoes = extrato.versoes_linhas([l for l, _ in c['linhas']])
            for l,sugestoes in c['linhas']:
                controle = [oculto('versao_linha', versoes.get(str(l.pk), ''))]
                u=P+f'extrato/{l.pk}/';prefix=f'Linha {l.pk} — {l.data}: {l.descricao}; R$ {l.valor:.2f}. '
                if l.pendente():
                    add('Conciliar linha '+str(l.pk),[dict(escolha('movimento','Movimento do mesmo valor e sentido',sugestoes), obrigatorio=True)] + controle,u=u+'conciliar/',e=prefix+'Vincula ao movimento selecionado e registra a baixa; diferença de valor não permite conciliação parcial automática.')
                    add('Criar e conciliar linha '+str(l.pk),[dict(escolha('categoria','Categoria',Categoria.objects.filter(ativa=True,tipo='receita' if l.valor>0 else 'despesa')), obrigatorio=True),campo('descricao','Descrição',l.descricao),campo('contraparte','Contraparte')] + controle,u=u+'criar/',e=prefix+'Cria movimento de origem banco, registra baixa e vínculo na mesma transação.')
                    add('Ignorar linha '+str(l.pk),controle,u=u+'ignorar/',e=prefix+'Preserva a linha e a decisão de ignorar, inclusive em reimportação.')
                elif l.movimento_id:add('Desfazer conciliação '+str(l.pk),controle,u=u+'desfazer/',e=prefix+'Desfaz vínculo/baixa; se origem banco, estorna e cancela o movimento conforme serviço nativo.')
                else:add('Restaurar linha '+str(l.pk),controle,u=u+'restaurar/',e=prefix+'Reabre a linha ignorada para conciliação.')
    if name in ('resultado','fluxo','orcamento','sobras'):
        filtros=[campo('ano','Exercício',str(c['ano']))]
        if name=='resultado':filtros += [campo('mes','Mês (vazio: ano)',request.GET.get('mes','')),campo('base','Base',request.GET.get('base','competencia'),tipo='select',opcoes=[{'id':'competencia','rotulo':'Competência'},{'id':'caixa','rotulo':'Caixa'}])]
    if name=='orcamento' and editar:
        from django.http import Http404
        categorias=[r['categoria'] for r in c['tabela']]
        filtros.append(escolha('categoria','Categoria para editar',categorias,request.GET.get('categoria','')))
        escolhida=request.GET.get('categoria','')
        if escolhida and escolhida not in {str(x.pk) for x in categorias}:raise Http404
        rows=[r for r in c['tabela'] if str(r['categoria'].pk)==escolhida]
        fs=[campo(f'o_{r["categoria"].pk}_{m["mes"]}',f'{r["categoria"]} · mês {m["mes"]}',str(m['valor'])) for r in rows for m in r['meses']]
        if rows:add('Salvar orçamento do exercício',fs)
        add('Copiar orçamento de outro exercício',[campo('copiar','Exercício de origem',str(c['ano']-1),obrigatorio=True)])
    if name=='sobras' and editar:
        ano=c['ano'];a=c.get('apuracao')
        if not a or a.status != 'aprovada':
            add('Apurar sobras do exercício', [
                campo('perc_reserva', 'Percentual de reserva (mínimo de 10%)', str(a.perc_reserva) if a else '10'),
                campo('perc_fates', 'Percentual de FATES (mínimo de 5%)', str(a.perc_fates) if a else '5'),
            ], u=P+f'sobras/{ano}/apurar/', e=f'Apura o exercício {ano}. Confira as fontes antes de confirmar.')
        if a and a.status!='aprovada':add('Registrar aprovação da assembleia',[escolha('encontro','Assembleia ordinária',c['assembleias']),campo('a_distribuir','Distribuir','0'),campo('a_reserva','Reforçar reserva','0'),campo('retido','Retido',str(a.restante))],u=P+f'sobras/{ano}/aprovar/',e=f'Encerra o exercício {ano} e gera os lançamentos de sobras/perdas previstos pelo serviço. Exige assembleia válida; confira a decisão oficial antes de confirmar.')
    if name=='projecao':filtros=[campo('meses','Meses',str(c['meses'])),*[campo(k,k.replace('_',' ').capitalize(),str(c[k])) for k in ('pess_r','pess_d','otim_r','otim_d')]]
    if name=='exportar_financeiro':
        filtros=[campo('inicio','Desde',c['inicio'].isoformat(),tipo='date'),campo('fim','Até',c['fim'].isoformat(),tipo='date')]
        files += [{'titulo':'Exportar '+ext.upper(),'url':P+'exportar/?inicio='+c['inicio'].isoformat()+'&fim='+c['fim'].isoformat()+'&formato='+ext} for ext in ('csv','xlsx')]
    if name=='projeto' and editar:links.append({'titulo':'Editar projeto','url':'/app/financeiro/viabilidade/'+str(c['projeto'].pk)+'/editar/'})
    apresentacao = construir_apresentacao(request, name, c)
    safe={k:v for k,v in c.items() if k not in ('form','area','aba','titulo','anos','nomes','nomes_meses','opcoes') and not isinstance(v,forms.BaseForm)}
    return {'versao':1,'titulo':c.get('titulo') or TITULOS.get(name,'Financeiro'),'dados':publico(safe),'apresentacao':publico(apresentacao),'acoes':actions,'arquivos':files,'links':links,'filtros':filtros,'limites':'Controle gerencial; nota fiscal, movimento financeiro, repasse no extrato e pagamento bancário são fatos distintos.'}

@contrato(metodo=('GET','POST'),permissao='financeiro.ver')
def interface(request,caminho=''):
    return executar(request,'financeiro',caminho,construir)
@contrato(permissao='financeiro.ver')
def documento(request,pk):
    m=get_object_or_404(Movimento,pk=pk)
    if not m.anexo:raise Http404
    return FileResponse(m.anexo.open('rb'),as_attachment=True,filename=m.anexo.name.rsplit('/',1)[-1])
@contrato(permissao='financeiro.ver')
def consulta(request,pk):
    from types import SimpleNamespace
    m=get_object_or_404(Movimento,pk=pk);c={'movimento':m,'titulo':'Movimento e histórico'}
    d=construir(request,SimpleNamespace(url_name='movimento_consulta'),c)
    if pode(request.user,'financeiro.editar') and not m.cancelado:d['links'].append({'titulo':'Editar lançamento','url':'/app/financeiro/lancamentos/'+str(m.pk)+'/'})
    from django.http import JsonResponse
    return JsonResponse(d)
@contrato(permissao='financeiro.ver')
def cadastro_consulta(request,tipo,pk):
    if tipo not in ('contas','categorias'):raise Http404
    m=get_object_or_404(Conta if tipo=='contas' else Categoria,pk=pk)
    from django.http import JsonResponse
    return JsonResponse({'versao':1,'titulo':'Consulta de '+tipo,'dados':{'cadastro':publico(m)},'acoes':[],'links':[{'titulo':'Editar cadastro','url':f'/app/financeiro/{tipo}/{pk}/'}] if pode(request.user,'financeiro.editar') else []})
urlpatterns=[path('importacoes/', include('financeiro.api_gestao_extrato')),path('linhas/', include('financeiro.api_linhas')),path('importacao/', include('financeiro.api_importacao')),path('cadastros/<str:tipo>/<int:pk>/',cadastro_consulta),path('consulta/<int:pk>/',consulta),path('documentos/<int:pk>/',documento),path('',interface),path('<path:caminho>',interface)]
