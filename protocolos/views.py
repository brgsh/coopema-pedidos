"""Telas dos protocolos na prefeitura (Django)."""
import mimetypes
from datetime import date

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from fiscal.models import SAIDA, Nota
from pedidos.perfis import pode, requer

from . import servicos
from .models import AnexoProtocolo, Certidao, Importacao, Processo, Protocolo

AREA = {'area': 'fiscal'}


def _erros(request, erro):
    for m in getattr(erro, 'messages', [str(erro)]):
        messages.error(request, m)


def _gerir(request):
    if not pode(request.user, 'protocolos.gerir'):
        raise Http404


@requer('protocolos.ver')
def painel(request):
    if request.method == 'POST':
        _gerir(request)
        if request.POST.get('acao') == 'atualizar':
            try:
                servicos.sincronizar_em_segundo_plano(request.user)
                messages.success(request, 'Lendo o portal da prefeitura. Leva alguns minutos; recarregue a página depois.')
            except ValidationError as erro:
                _erros(request, erro)
            return redirect('protocolos_painel')
        arquivo = request.FILES.get('arquivo')
        if not arquivo:
            messages.error(request, 'Escolha o arquivo dos processos (JSON ou CSV).')
        elif arquivo.size > 20 * 1024 * 1024:
            messages.error(request, 'O arquivo passa de 20 MB.')
        else:
            try:
                imp = servicos.importar(arquivo.read(), arquivo.name, request.user)
                r = imp.resumo
                messages.success(request, f'{r["lidos"]} processo(s) lido(s): {r["novos"]} novo(s), {r["atualizados"]} '
                                          f'atualizado(s), {r["tramites_novos"]} trâmite(s) novo(s), {r["ligados"]} '
                                          'ligado(s) a NF-e.')
            except ValidationError as erro:
                _erros(request, erro)
        return redirect('protocolos_painel')
    hoje = timezone.localdate()
    ver = request.GET.get('ver', 'andamento')
    processos = Processo.objects.select_related('nota')
    if ver == 'andamento':
        processos = processos.exclude(situacao__iexact='Encerrado')
    elif ver == 'sem_nota':
        processos = processos.filter(nota__isnull=True)
    contexto = {
        **AREA, 'hoje': hoje, 'ver': ver, 'pend': servicos.pendencias(hoje),
        'protocolar': [(n, servicos.emissao(n), getattr(n, 'protocolo_prefeitura', None))
                       for n in servicos.para_protocolar()],
        'processos': processos[:300], 'parados': {p.pk for p in servicos.parados(hoje)},
        'certidoes': servicos.situacao_certidoes(hoje), 'importacoes': Importacao.objects.all()[:5],
        'gerir': pode(request.user, 'protocolos.gerir'), 'portal_consulta': servicos.PORTAL_CONSULTA,
        'sem_smed': not servicos.compradores_smed(),
        'configurado': bool(getattr(settings, 'PREFEITURA_LOGIN', '') and getattr(settings, 'PREFEITURA_SENHA', '')),
        'andamento': servicos.leitura_em_andamento(),
    }
    return render(request, 'protocolos/painel.html', contexto)


@requer('protocolos.ver')
def preparar(request, nota_id):
    nota = get_object_or_404(Nota, pk=nota_id)
    gerir = pode(request.user, 'protocolos.gerir')
    protocolo = Protocolo.objects.filter(nota=nota).first()
    if request.method == 'POST':
        _gerir(request)
        acao = request.POST.get('acao')
        try:
            protocolo = protocolo or servicos.protocolo_da_nota(nota, request.user)
            if acao == 'texto':
                servicos.salvar_texto(protocolo, request.POST.get('texto'), request.user)
                messages.success(request, 'Texto salvo.')
            elif acao == 'refazer_texto':
                servicos.salvar_texto(protocolo, servicos.texto_protocolo(nota), request.user)
                messages.success(request, 'Texto refeito com os dados atuais da nota.')
            elif acao == 'anexar':
                feitos = servicos.anexar(protocolo, request.FILES.getlist('arquivos'), request.user,
                                         request.POST.get('tipo') or AnexoProtocolo.RECIBO)
                messages.success(request, f'{len(feitos)} arquivo(s) anexado(s).')
            elif acao == 'remover':
                a = get_object_or_404(AnexoProtocolo, pk=request.POST.get('anexo') or 0, protocolo=protocolo)
                a.arquivo.delete(save=False)
                a.delete()
                messages.success(request, 'Anexo removido.')
            elif acao == 'processo':
                dia = request.POST.get('data')
                servicos.registrar_processo(protocolo, request.POST.get('processo'),
                                            date.fromisoformat(dia) if dia else None, request.user)
                messages.success(request, f'Processo {protocolo.processo} registrado na NF-e {nota.numero}.')
        except ValueError:
            messages.error(request, 'Data inválida.')
        except ValidationError as erro:
            _erros(request, erro)
        return redirect('protocolos_preparar', nota_id=nota.pk)
    if protocolo is None and gerir:
        try:
            protocolo = servicos.protocolo_da_nota(nota, request.user)
        except ValidationError as erro:
            _erros(request, erro)
            return redirect('protocolos_painel')
    if protocolo is None:
        raise Http404
    return render(request, 'protocolos/preparar.html', {
        **AREA, 'nota': nota, 'p': protocolo, 'anexos': protocolo.anexos.all(), 'gerir': gerir,
        'certidoes': servicos.situacao_certidoes(), 'outras': [c for c in servicos.certidoes_vigentes()
                                                                if c.tipo == Certidao.OUTRA],
        'portal': servicos.PORTAL_PROTOCOLO, 'processos': nota.processos_prefeitura.all(),
        'emissao': servicos.emissao(nota), 'hoje': timezone.localdate(),
    })


@requer('protocolos.ver')
def pacote(request, nota_id):
    protocolo = get_object_or_404(Protocolo, nota_id=nota_id)
    dados, _ = servicos.pacote(protocolo)
    r = HttpResponse(dados, content_type='application/zip')
    r['Content-Disposition'] = f'attachment; filename="protocolo NF {protocolo.nota.numero}.zip"'
    return r


def _arquivo(campo, nome):
    try:
        f = campo.open('rb')
    except OSError:
        raise Http404
    tipo = mimetypes.guess_type(campo.name)[0] or 'application/octet-stream'
    return FileResponse(f, content_type=tipo, filename=nome)


@requer('protocolos.ver')
def anexo(request, pk):
    a = get_object_or_404(AnexoProtocolo, pk=pk)
    return _arquivo(a.arquivo, a.nome_original)


@requer('protocolos.ver')
def certidao_arquivo(request, pk):
    c = get_object_or_404(Certidao, pk=pk)
    return _arquivo(c.arquivo, f'{c.get_tipo_display()} - {c.validade:%d-%m-%Y}.{c.arquivo.name.rsplit(".", 1)[-1]}')


@requer('protocolos.ver')
def certidoes(request):
    if request.method == 'POST':
        _gerir(request)
        try:
            c = Certidao(tipo=request.POST.get('tipo') or '', descricao=(request.POST.get('descricao') or '')[:150],
                         emissao=date.fromisoformat(request.POST.get('emissao') or ''),
                         validade=date.fromisoformat(request.POST.get('validade') or ''),
                         arquivo=request.FILES.get('arquivo'), enviada_por=request.user)
            if c.validade < c.emissao:
                raise ValidationError('A validade vem antes da emissão.')
            if not c.arquivo:
                raise ValidationError('Anexe o arquivo da certidão.')
            c.full_clean(exclude=['enviada_por'])
            c._history_user = request.user
            c.save()
            messages.success(request, f'{c} cadastrada.')
        except ValueError:
            messages.error(request, 'Informe a data de emissão e a validade.')
        except ValidationError as erro:
            _erros(request, erro)
        return redirect('protocolos_certidoes')
    return render(request, 'protocolos/certidoes.html', {
        **AREA, 'situacao': servicos.situacao_certidoes(), 'todas': Certidao.objects.all()[:100],
        'tipos': Certidao.TIPOS, 'gerir': pode(request.user, 'protocolos.gerir'), 'hoje': timezone.localdate(),
    })


@requer('protocolos.ver')
def processo(request, pk):
    proc = get_object_or_404(Processo, pk=pk)
    if request.method == 'POST':
        _gerir(request)
        nota = Nota.objects.filter(numero=request.POST.get('numero') or 0, tipo=SAIDA).exclude(status=Nota.RASCUNHO)
        if nota.count() != 1:
            messages.error(request, 'Não achei uma única NF-e de saída com esse número.')
        else:
            servicos.ligar_a_mao(proc, nota.first(), request.user)
            messages.success(request, f'Processo {proc.numero} ligado à NF-e {proc.nota.numero}.')
        return redirect('protocolos_processo', pk=proc.pk)
    return render(request, 'protocolos/processo.html', {
        **AREA, 'proc': proc, 'tramites': proc.tramites.all(), 'gerir': pode(request.user, 'protocolos.gerir'),
        'portal_consulta': servicos.PORTAL_CONSULTA,
    })
