import io
import secrets
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from lxml import etree
from reportlab.pdfgen import canvas

from pedidos.perfis import requer
from fiscal.models import Nota, ItemNota, ProgramaEntrega, ProgramacaoConsulta, PendenciaFiscal
from fiscal import consultas
from fiscal.diagnostico_conexao import FalhaComunicacao
from fornecimentos.models import Empenho
from .models import Rede, Recibo, DocumentosSemana, RegularizacaoFiscal, ReferenciaNota
from . import regularizacao as reg


@requer('recibos.ver')
def painel(request):
    rede = get_object_or_404(Rede, codigo=request.GET.get('rede') or request.POST.get('rede') or Rede.MUNICIPAL_GRAVATAI)
    notas = Nota.objects.filter(participante__comprador_id=rede.comprador_id) if rede.comprador_id else Nota.objects.none()
    recibos = Recibo.objects.filter(rede=rede)
    docs = DocumentosSemana.objects.filter(rede=rede)
    casos = RegularizacaoFiscal.objects.filter(recibo__rede=rede)
    if request.method == 'POST':
        g = request.POST.get
        try:
            acao = g('acao')
            if acao == 'consultar':
                n=get_object_or_404(notas, pk=g('nota'))
                reg.autorizar(request.user,'fornecer',rede,n)
                consultas.consultar(n.pk)
            elif acao == 'fornecer_xml':
                n=get_object_or_404(notas,pk=g('nota'))
                reg.fornecer_xml(n.pk,rede,request.FILES.get('fonte'),g('motivo',''),request.user)
            elif acao == 'referenciar':
                doc=get_object_or_404(docs,pk=g('documentos'));n=get_object_or_404(notas,pk=g('nota'))
                reg.referenciar(doc.pk,n.pk,g('chave',''),request.FILES.get('fonte'),g('motivo',''),request.user)
            elif acao == 'metadados':
                n=get_object_or_404(notas,pk=g('nota'))
                reg.autorizar(request.user,'aprovar',rede,n)
                p=get_object_or_404(ProgramaEntrega,pk=g('programa'))
                e=get_object_or_404(Empenho,pk=g('empenho'),comprador_id=rede.comprador_id)
                reg.ajustar_metadados(n.pk,rede,p.pk,e.pk,request.FILES.get('fonte'),g('motivo',''),request.user)
            elif acao == 'propor':
                r=get_object_or_404(recibos,pk=g('recibo'));n=get_object_or_404(notas,pk=g('nota'))
                reg.propor(r.pk,n.pk,g('natureza',''),g('motivo',''),request.FILES.get('fonte'),request.user,g('idempotencia',''))
            elif acao == 'alocar':
                c=get_object_or_404(casos,pk=g('caso'))
                reg.autorizar(request.user,'fornecer',rede)
                o=get_object_or_404(ItemNota,pk=g('original'),nota=c.original)
                d=get_object_or_404(ItemNota,pk=g('devolucao'),nota__in=notas)
                n=get_object_or_404(ItemNota,pk=g('nova'),nota__in=notas)
                reg.alocar(c.pk,int(g('linha')),o.pk,d.pk,n.pk,g('quantidade'),request.user)
            elif acao in ('conferir','aprovar','reabrir'):
                c=get_object_or_404(casos,pk=g('caso'))
                if acao == 'reabrir':reg.reabrir(c.pk,g('motivo',''),request.user)
                else:reg.transicionar(c.pk,acao,g('motivo',''),request.user)
            else:
                raise Http404
            messages.success(request,'Ação registrada. Documentos originais preservados.')
        except FalhaComunicacao as erro:
            messages.error(request,str(erro))
        except (ValidationError, ValueError, TypeError, ConnectionError, etree.Error) as erro:
            messages.error(request,' '.join(erro.messages) if isinstance(erro,ValidationError) else 'Dados ou resposta inválidos. Equipe fiscal deve conferir a fonte e tentar novamente.')
        return redirect(reverse('recibos_controle_fiscal')+'?rede='+rede.codigo)
    busca=request.GET.get('busca_nf','')
    termos=[x.strip() for x in busca.split(',') if x.strip()][:20]
    if termos:
        numeros=[int(t) for t in termos if t.isascii() and t.isdigit() and len(t)<=9]
        notas=notas.filter(Q(chave__in=termos)|Q(numero__in=numeros))
    dia=request.GET.get('semana')
    if dia:
        from datetime import date
        try:dia=date.fromisoformat(dia)
        except ValueError:raise Http404('Semana inválida.')
        docs=docs.filter(data=dia);recibos=recibos.filter(data=dia)
    from .models import AlocacaoFiscal
    coberturas=[]
    for r in recibos.order_by('-pk')[:100]:
        coberturas.append({'recibo':r,'linhas':list(AlocacaoFiscal.objects.filter(regularizacao__recibo=r,
            regularizacao__estado='concluida').values('linha_recibo').annotate(quantidade=Sum('quantidade'))),
            'pendencias':PendenciaFiscal.objects.filter(recibo=r).count()})
    return render(request,'recibos/controle_fiscal.html',{'area':'recibos','aba':'fiscal','rede':rede,
        'redes':Rede.objects.all(),'notas':notas.order_by('-pk').prefetch_related('itens')[:100],'recibos':recibos.order_by('-pk')[:100],
        'documentos':docs.order_by('-data')[:100],'casos':casos.order_by('-pk')[:100],
        'programas':ProgramaEntrega.objects.all(),'empenhos':Empenho.objects.filter(comprador_id=rede.comprador_id),
        'referencias':ReferenciaNota.objects.filter(documentos__rede=rede).select_related('nota','documentos'),
        'programacoes':ProgramacaoConsulta.objects.filter(nota__in=notas).select_related('nota'),
        'pendencias':PendenciaFiscal.objects.filter(recibo__rede=rede).select_related('nota','recibo'),
        'idempotencia':secrets.token_hex(16),'coberturas':coberturas,'busca_nf':busca,'semana':dia})


@requer('recibos.ver')
def demonstrativo(request, caso_id):
    rede=get_object_or_404(Rede,codigo=request.GET.get('rede'))
    c=get_object_or_404(RegularizacaoFiscal,pk=caso_id,recibo__rede=rede)
    r=c.recibo
    linhas=[f'DEMONSTRATIVO COMPLEMENTAR - REGULARIZACAO {c.pk}',
            f'Recibo original {r.numero} / estado da regularizacao: {c.estado}',
            'Este demonstrativo nao altera o recibo ou PDF original.',
            f'Natureza: {c.natureza}; proponente: {c.autor_id}', f'Fonte SHA256: {c.fonte_hash}',
            f'Snapshot original SHA256: {r.hash}',f'Motivo: {c.motivo}']
    for a in c.alocacoes.select_related('original__nota','devolucao__nota','nova__nota'):
        linhas += [f'Linha {a.linha_recibo}: {a.quantidade} {a.original.unidade_fiscal()}',
                   f'Original: {a.original.nota.chave}',f'Devolucao: {a.devolucao.nota.chave}',f'Nova: {a.nova.nota.chave}']
    for e in c.eventos.order_by('pk'):
        linhas.append(f'{e.criada_em.isoformat()} / {e.estado} / responsavel {e.autor_id}: {e.motivo}')
    for p in PendenciaFiscal.objects.filter(recibo=r):linhas.append('PENDENCIA FISCAL: '+p.motivo)
    linhas.append('Cobertura concluida depende da situacao documental; conferir pendencias atuais.')
    buf=io.BytesIO();pdf=canvas.Canvas(buf);y=800
    import textwrap
    for linha in linhas:
        for parte in textwrap.wrap(linha,95) or ['']:
            if y<45:pdf.showPage();y=800
            pdf.drawString(35,y,parte);y-=15
    pdf.save()
    response=HttpResponse(buf.getvalue(),content_type='application/pdf')
    response['Content-Disposition']=f'inline; filename="regularizacao_{c.pk}_complementar.pdf"'
    return response
