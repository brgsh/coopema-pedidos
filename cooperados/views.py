"""
Telas do cadastro de cooperados (equipe) e do Portal do Cooperado.

Equipe: ver precisa de 'cooperados.ver'; qualquer gravação precisa de 'cooperados.editar'.
Cooperado: só enxerga o próprio cadastro (sempre buscado a partir de request.user).
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Prefetch, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from pedidos.projecao_interface import render, escrita_atomica
from django.urls import reverse
from django.views.decorators.http import require_POST

from pedidos import servicos as servicos_pedidos
from pedidos.cadastros import guardar_credenciais
from pedidos.perfis import pode, requer
from pedidos.views import XLSX, _arquivo

from . import importacao, servicos
from .forms import (CooperadoForm, DocumentoForm, PropriedadeForm, RepresentanteForm, TalhaoForm, UnidadeForm,
                    VinculoForm)
from .models import Cooperado, DocumentoCooperado, Propriedade, Representante, Talhao, UnidadeProdutiva, VinculoUnidade


def _erros(request, form):
    for erro in form.non_field_errors():
        messages.error(request, erro)
    for campo, erros in form.errors.items():
        if campo == '__all__':
            continue
        rotulo = form.fields[campo].label if campo in form.fields else campo
        for erro in erros:
            messages.error(request, f'{rotulo}: {erro}')


def _somente_leitura(form):
    for campo in form.fields.values():
        campo.disabled = True
    return form


def _editar_ou_ver(request, form):
    """Quem só pode ver recebe o formulário travado; POST sem permissão de editar é recusado."""
    pode_editar = pode(request.user, 'cooperados.editar')
    if request.method == 'POST' and not pode_editar:
        raise PermissionDenied
    if not pode_editar:
        _somente_leitura(form)
    return pode_editar


# ─── Cooperados ──────────────────────────────────────────────────────────────

def _com_relacionados(qs):
    return qs.select_related('user').prefetch_related('unidades', Prefetch(
        'documentos', queryset=DocumentoCooperado.objects.filter(substituido_em__isnull=True)))


@escrita_atomica
@requer('cooperados.ver')
def cooperados_lista(request):
    busca = request.GET.get('q', '').strip()
    situacao = request.GET.get('situacao', Cooperado.ATIVO)
    cooperados = _com_relacionados(Cooperado.objects.all())
    if busca:
        digitos = ''.join(c for c in busca if c.isdigit())
        filtro = Q(nome__icontains=busca) | Q(matricula__iexact=busca) | Q(unidades__caf_numero__icontains=busca)
        if digitos:
            filtro |= Q(cpf__contains=digitos) | Q(telefone__icontains=busca)
        cooperados = cooperados.filter(filtro).distinct()
    if situacao in dict(Cooperado.SITUACOES):
        cooperados = cooperados.filter(situacao=situacao)
    cooperados = list(cooperados)
    for c in cooperados:
        c.lista_pendencias = c.pendencias()
    if request.GET.get('pendencias'):
        cooperados = [c for c in cooperados if c.lista_pendencias]
    return render(request, 'cooperados/lista.html', {
        'cooperados': cooperados, 'busca': busca, 'situacao': situacao, 'so_pendencias': bool(request.GET.get('pendencias')),
        'situacoes': Cooperado.SITUACOES, 'aba': 'cooperados', 'area': 'cooperados',
    })


@escrita_atomica
@requer('cooperados.ver')
def cooperado_form(request, cooperado_id=None):
    if cooperado_id is None and not pode(request.user, 'cooperados.editar'):
        raise PermissionDenied
    cooperado = get_object_or_404(_com_relacionados(Cooperado.objects.all()), pk=cooperado_id) if cooperado_id else None
    form = CooperadoForm(request.POST or None, instance=cooperado)
    pode_editar = _editar_ou_ver(request, form)

    if request.method == 'POST' and form.is_valid():
        salvo = form.save()
        if salvo.user_id and salvo.email != salvo.user.email:
            salvo.user.email = salvo.email
            salvo.user.save()
        messages.success(request, f'Cadastro de {salvo} salvo.')
        return redirect('cooperado_editar', cooperado_id=salvo.pk)

    contexto = {'form': form, 'cooperado': cooperado, 'pode_editar': pode_editar, 'aba': 'cooperados', 'area': 'cooperados'}
    if cooperado is not None:
        contexto.update({
            'pendencias': cooperado.pendencias(),
            'vinculos': cooperado.vinculos.select_related('unidade'),
            'vinculo_form': VinculoForm(cooperado=cooperado),
            'representantes': cooperado.representantes.all(),
            'representante_form': RepresentanteForm(),
            'compromissos': cooperado.compromissos.select_related('programa', 'produto'),
            'documentos': cooperado.documentos.select_related('enviado_por'),
            'documento_form': DocumentoForm(),
        })
    return render(request, 'cooperados/cooperado_form.html', contexto)


@escrita_atomica
@requer('cooperados.editar')
@require_POST
def cooperado_criar_acesso(request, cooperado_id):
    cooperado = get_object_or_404(Cooperado, pk=cooperado_id)
    if cooperado.user_id:
        messages.error(request, f'{cooperado} já tem acesso.')
        return redirect('cooperado_editar', cooperado_id=cooperado.pk)
    senha = servicos_pedidos.gerar_senha()
    user = servicos.criar_acesso(cooperado, senha)
    guardar_credenciais(request, nome=cooperado.nome, usuario=user.username, senha=senha,
                        telefone=cooperado.whatsapp(), voltar=reverse('cooperado_editar', args=[cooperado.pk]),
                        provisoria=True, portal=True)
    return redirect('credenciais')


@escrita_atomica
@requer('cooperados.editar')
@require_POST
def cooperado_nova_senha(request, cooperado_id):
    cooperado = get_object_or_404(Cooperado.objects.select_related('user'), pk=cooperado_id, user__isnull=False)
    senha = servicos_pedidos.gerar_senha()
    servicos.nova_senha(cooperado, senha)
    guardar_credenciais(request, nome=cooperado.nome, usuario=cooperado.user.username, senha=senha,
                        telefone=cooperado.whatsapp(), voltar=reverse('cooperado_editar', args=[cooperado.pk]),
                        provisoria=True, portal=True)
    return redirect('credenciais')


@escrita_atomica
@requer('cooperados.editar')
@require_POST
def cooperado_acesso(request, cooperado_id):
    cooperado = get_object_or_404(Cooperado.objects.select_related('user'), pk=cooperado_id, user__isnull=False)
    cooperado.user.is_active = not cooperado.user.is_active
    cooperado.user.save()
    estado = 'liberado' if cooperado.user.is_active else 'bloqueado'
    messages.success(request, f'Acesso de {cooperado} {estado}.')
    return redirect('cooperado_editar', cooperado_id=cooperado.pk)


@escrita_atomica
@requer('cooperados.editar')
@require_POST
def cooperado_vincular(request, cooperado_id):
    cooperado = get_object_or_404(Cooperado, pk=cooperado_id)
    form = VinculoForm(request.POST, cooperado=cooperado)
    if form.is_valid():
        vinculo = servicos.vincular(cooperado, form.cleaned_data['papel'], form.cleaned_data['unidade'],
                                    form.cleaned_data['nome_nova'])
        messages.success(request, f'{cooperado} ligado à unidade "{vinculo.unidade}".')
        if form.cleaned_data['unidade'] is None:
            return redirect('unidade_editar', unidade_id=vinculo.unidade_id)
    else:
        _erros(request, form)
    return redirect('cooperado_editar', cooperado_id=cooperado.pk)


@escrita_atomica
@requer('cooperados.editar')
@require_POST
def vinculo_remover(request, vinculo_id):
    vinculo = get_object_or_404(VinculoUnidade.objects.select_related('cooperado', 'unidade'), pk=vinculo_id)
    vinculo.delete()
    messages.success(request, f'{vinculo.cooperado} desligado da unidade "{vinculo.unidade}". A unidade continua cadastrada.')
    if request.POST.get('voltar') == 'unidade':
        return redirect('unidade_editar', unidade_id=vinculo.unidade_id)
    return redirect('cooperado_editar', cooperado_id=vinculo.cooperado_id)


@escrita_atomica
@requer('cooperados.editar')
@require_POST
def representante_novo(request, cooperado_id):
    cooperado = get_object_or_404(Cooperado, pk=cooperado_id)
    form = RepresentanteForm(request.POST, instance=Representante(cooperado=cooperado))
    if form.is_valid():
        form.save()
        messages.success(request, f'Representante "{form.instance}" cadastrado.')
    else:
        _erros(request, form)
    return redirect(reverse('cooperado_editar', args=[cooperado.pk]) + '#representantes')


@escrita_atomica
@requer('cooperados.editar')
@require_POST
def representante_remover(request, representante_id):
    representante = get_object_or_404(Representante, pk=representante_id)
    representante.delete()
    messages.success(request, f'Representante "{representante}" retirado.')
    return redirect(reverse('cooperado_editar', args=[representante.cooperado_id]) + '#representantes')


@escrita_atomica
@requer('cooperados.editar')
@require_POST
def documento_novo(request, cooperado_id):
    cooperado = get_object_or_404(Cooperado, pk=cooperado_id)
    form = DocumentoForm(request.POST, request.FILES, instance=DocumentoCooperado(cooperado=cooperado))
    if form.is_valid():
        documento = servicos.guardar_documento(form.instance, request.user)
        messages.success(request, f'Documento "{documento}" guardado.')
    else:
        _erros(request, form)
    return redirect(reverse('cooperado_editar', args=[cooperado.pk]) + '#documentos')


@escrita_atomica
@login_required
def documento_arquivo(request, documento_id):
    """A equipe com permissão ou o próprio cooperado. Para os outros, o documento 'não existe'."""
    documento = get_object_or_404(DocumentoCooperado.objects.select_related('cooperado'), pk=documento_id)
    dono = documento.cooperado.user_id is not None and documento.cooperado.user_id == request.user.pk
    if not (dono or pode(request.user, 'cooperados.ver')):
        raise Http404
    return _arquivo(documento.arquivo, f'{documento.get_tipo_display()}_{documento.cooperado}'.replace('/', '-'))


# ─── Unidades produtivas, propriedades e talhões ────────────────────────────

@escrita_atomica
@requer('cooperados.ver')
def unidades_lista(request):
    busca = request.GET.get('q', '').strip()
    unidades = UnidadeProdutiva.objects.prefetch_related('cooperados', 'propriedades').annotate(
        n_propriedades=Count('propriedades', distinct=True))
    if busca:
        unidades = unidades.filter(Q(nome__icontains=busca) | Q(caf_numero__icontains=busca)
                                   | Q(cooperados__nome__icontains=busca)).distinct()
    return render(request, 'cooperados/unidades.html', {'unidades': unidades, 'busca': busca, 'aba': 'unidades', 'area': 'cooperados'})


@escrita_atomica
@requer('cooperados.ver')
def unidade_form(request, unidade_id):
    unidade = get_object_or_404(UnidadeProdutiva, pk=unidade_id)
    form = UnidadeForm(request.POST or None, instance=unidade)
    pode_editar = _editar_ou_ver(request, form)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, f'Unidade "{unidade}" salva.')
        return redirect('unidade_editar', unidade_id=unidade.pk)
    return render(request, 'cooperados/unidade_form.html', {
        'form': form, 'unidade': unidade, 'pode_editar': pode_editar, 'aba': 'unidades', 'area': 'cooperados',
        'situacao_caf': unidade.situacao_caf(),
        'vinculos': unidade.vinculos.select_related('cooperado'),
        'propriedades': unidade.propriedades.annotate(n_talhoes=Count('talhoes', filter=Q(talhoes__ativo=True))),
        'propriedade_form': PropriedadeForm(),
    })


@escrita_atomica
@requer('cooperados.editar')
@require_POST
def propriedade_nova(request, unidade_id):
    unidade = get_object_or_404(UnidadeProdutiva, pk=unidade_id)
    form = PropriedadeForm(request.POST, instance=Propriedade(unidade=unidade))
    if form.is_valid():
        propriedade = form.save()
        messages.success(request, f'Propriedade "{propriedade}" cadastrada. Agora cadastre os talhões.')
        return redirect('propriedade_editar', propriedade_id=propriedade.pk)
    _erros(request, form)
    return redirect(reverse('unidade_editar', args=[unidade.pk]) + '#propriedades')


@escrita_atomica
@requer('cooperados.ver')
def propriedade_form(request, propriedade_id):
    propriedade = get_object_or_404(Propriedade.objects.select_related('unidade'), pk=propriedade_id)
    form = PropriedadeForm(request.POST or None, instance=propriedade)
    pode_editar = _editar_ou_ver(request, form)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, f'Propriedade "{propriedade}" salva.')
        return redirect('propriedade_editar', propriedade_id=propriedade.pk)
    return render(request, 'cooperados/propriedade_form.html', {
        'form': form, 'propriedade': propriedade, 'pode_editar': pode_editar, 'aba': 'unidades', 'area': 'cooperados',
        'talhoes': propriedade.talhoes.all(), 'talhao_form': TalhaoForm(propriedade=propriedade),
    })


@escrita_atomica
@requer('cooperados.editar')
@require_POST
def talhao_novo(request, propriedade_id):
    propriedade = get_object_or_404(Propriedade, pk=propriedade_id)
    form = TalhaoForm(request.POST, instance=Talhao(propriedade=propriedade), propriedade=propriedade)
    if form.is_valid():
        form.save()
        messages.success(request, f'Talhão "{form.instance.nome}" cadastrado.')
    else:
        _erros(request, form)
    return redirect(reverse('propriedade_editar', args=[propriedade.pk]) + '#talhoes')


@escrita_atomica
@requer('cooperados.editar')
@require_POST
def talhao_ativo(request, talhao_id):
    talhao = get_object_or_404(Talhao, pk=talhao_id)
    talhao.ativo = not talhao.ativo
    talhao.save()
    messages.success(request, f'Talhão "{talhao.nome}" {"reativado" if talhao.ativo else "desativado"}.')
    return redirect(reverse('propriedade_editar', args=[talhao.propriedade_id]) + '#talhoes')


# ─── Importação ──────────────────────────────────────────────────────────────

@escrita_atomica
@requer('cooperados.editar')
def importar(request):
    resultado = None
    if request.method == 'POST':
        arquivo = request.FILES.get('planilha')
        if not arquivo:
            messages.error(request, 'Escolha o arquivo da planilha.')
        else:
            try:
                if request.POST.get('acao')=='diagnosticar':
                    resultado={'diagnostico':importacao.diagnosticar(arquivo),'gravacoes':0}
                    return render(request,'cooperados/importar.html',{'resultado':resultado,'colunas':importacao.COLUNAS,'aba':'importar','area':'cooperados'})
                criados, ignorados, unidades = importacao.importar(arquivo)
            except ValidationError as erro:
                messages.error(request, 'A planilha não foi aplicada (nada foi gravado). Corrija e envie de novo:')
                for texto in erro.messages[:30]:
                    messages.error(request, texto)
                if len(erro.messages) > 30:
                    messages.error(request, f'… e mais {len(erro.messages) - 30} erro(s).')
            else:
                messages.success(request, f'Planilha aplicada: {len(criados)} cooperado(s) novo(s), '
                                          f'{len(unidades)} unidade(s) produtiva(s) nova(s).')
                resultado = {'criados': criados, 'ignorados': ignorados}
    return render(request, 'cooperados/importar.html', {
        'resultado': resultado, 'colunas': importacao.COLUNAS, 'aba': 'importar', 'area': 'cooperados',
    })


@escrita_atomica
@requer('cooperados.ver')
def planilha_modelo(request):
    resposta = HttpResponse(importacao.planilha_modelo(), content_type=XLSX)
    resposta['Content-Disposition'] = 'attachment; filename="modelo_cooperados.xlsx"'
    return resposta


# ─── Portal do Cooperado ─────────────────────────────────────────────────────

@escrita_atomica
@login_required
def meu_cadastro(request):
    try:
        cooperado = _com_relacionados(Cooperado.objects.all()).get(user=request.user)
    except Cooperado.DoesNotExist:
        raise Http404('Usuário sem cadastro de cooperado.')
    vinculos = cooperado.vinculos.select_related('unidade').prefetch_related('unidade__propriedades__talhoes')
    return render(request, 'cooperados/meu_cadastro.html', {
        'cooperado': cooperado, 'vinculos': vinculos, 'pendencias': cooperado.pendencias(),
        'documentos': cooperado.documentos_atuais(), 'representantes': cooperado.representantes.all(),
        'compromissos': cooperado.compromissos.select_related('programa', 'produto'),
    })
