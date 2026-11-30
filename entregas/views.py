"""Telas das entregas do Estado: do entregador (celular, funciona sem internet) e da equipe. Telas do Django."""
import json
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_POST

from pedidos.models import Cliente, Pedido
from pedidos.perfis import pode, requer

from . import qr, servicos
from .models import EntregaEscola, Entregador, Ocorrencia, Parada, Rota, Viagem


def _erros(request, erro):
    for m in getattr(erro, 'messages', [str(erro)]):
        messages.error(request, m)


def _data(texto, padrao):
    try:
        return date.fromisoformat(texto) if texto else padrao
    except ValueError:
        return padrao


# ─── Entregador ──────────────────────────────────────────────────────────────

def _entregador(request):
    e = getattr(request.user, 'entregador', None)
    if e is None or not e.ativo:
        raise Http404
    return e


@requer('entregas.rota')
def inicio(request):
    e = _entregador(request)
    if e.gps_aceito is None:
        return redirect('entregas_termo')
    viagens = servicos.viagens_do_entregador(e)
    return render(request, 'entregas/inicio.html', {'entregador': e, 'viagens': viagens})


@requer('entregas.rota')
def termo(request):
    e = _entregador(request)
    if request.method == 'POST':
        servicos.responder_termo(e, request.POST.get('resposta') == 'aceito')
        return redirect('entregas_inicio')
    return render(request, 'entregas/termo.html', {'entregador': e})


@requer('entregas.rota')
def viagem(request, viagem_id):
    e = _entregador(request)
    v = get_object_or_404(Viagem.objects.select_related('rota'), pk=viagem_id, entregador=e)
    v = servicos.abrir_viagem(v.rota, v.data)
    estado = {'viagem': v.pk, 'gps': bool(e.gps_aceito), 'ocorrencias': [{'id': k, 'nome': n} for k, n in Ocorrencia.DO_ENTREGADOR],
              'entregas': []}
    for ent in v.entregas.select_related('pedido__cliente').prefetch_related('pedido__itens__produto'):
        c = ent.pedido.cliente
        estado['entregas'].append({
            'id': ent.pk, 'ordem': ent.ordem, 'escola': c.nome, 'endereco': c.endereco, 'telefone': c.telefone,
            'status': ent.status, 'qr': qr.codigo(ent.pedido), 'pedido': ent.pedido.pk,
            'itens': [{'produto_id': i.produto_id, 'produto': i.produto.nome, 'unidade': i.produto.unidade,
                       'quantidade': str(i.quantidade)} for i in ent.pedido.itens.all()]})
    return render(request, 'entregas/viagem.html', {'v': v, 'estado': estado})


@login_required
@require_POST
def enviar(request):
    """Recebe a confirmação da fila do celular (JSON). Reenviar a mesma chave não duplica."""
    if not pode(request.user, 'entregas.rota'):
        return JsonResponse({'ok': False, 'erros': ['Só o entregador confirma entregas.']}, status=403)
    g = request.POST.get
    try:
        entrega = EntregaEscola.objects.select_related('viagem').filter(pk=g('entrega') or 0).first()
        if entrega is None:
            raise ValidationError('Entrega não encontrada (a rota pode ter mudado).')
        servicos.confirmar(
            entrega, request.user, codigo=g('codigo'), entregue=g('entregue') == '1',
            quantidades=json.loads(g('quantidades') or '{}'), ocorrencias=json.loads(g('ocorrencias') or '[]'),
            recebedor=g('recebedor', ''), foto=request.FILES.get('foto'), gps=g('gps', ''),
            latitude=g('latitude') or None, longitude=g('longitude') or None, precisao=g('precisao') or None,
            capturado_em=parse_datetime(g('capturado_em') or ''), chave=(g('chave') or '')[:40] or None)
    except (ValidationError, ValueError) as erro:
        return JsonResponse({'ok': False, 'erros': getattr(erro, 'messages', [str(erro)])}, status=400)
    return JsonResponse({'ok': True, 'mensagens': [f'Entrega em {entrega.pedido.cliente} registrada.']})


@requer('entregas.rota')
def meu_extrato(request):
    e = _entregador(request)
    return _extrato(request, e, 'entregas/meu_extrato.html')


def _extrato(request, e, template):
    hoje = timezone.localdate()
    inicio = _data(request.GET.get('de'), hoje.replace(day=1))
    fim = _data(request.GET.get('ate'), hoje)
    x = servicos.extrato(e, inicio, fim)
    if request.GET.get('pdf'):
        from .pdf import extrato_pdf
        resposta = HttpResponse(extrato_pdf(x), content_type='application/pdf')
        resposta['Content-Disposition'] = f'inline; filename="extrato_entregas_{inicio:%Y%m%d}_{fim:%Y%m%d}.pdf"'
        return resposta
    return render(request, template, {'x': x, 'e': e})


# ─── QR lido por uma câmera qualquer ─────────────────────────────────────────

@login_required
def abrir_qr(request, codigo):
    pk = qr.ler(codigo)
    pedido = Pedido.objects.filter(pk=pk).select_related('cliente').first() if pk else None
    if pedido is None:
        raise Http404
    if pode(request.user, 'entregas.rota'):
        ent = EntregaEscola.objects.filter(pedido=pedido, viagem__entregador=request.user.entregador).first()
        if ent is None:
            raise Http404
        return redirect(f'/entregas/viagem/{ent.viagem_id}/#e{ent.pk}')
    if pode(request.user, 'entregas.ver'):
        ent = getattr(pedido, 'entrega_registrada', None)
        return redirect('entregas_entrega', ent.pk) if ent else redirect('admin_pedidos_cliente', pedido.cliente_id)
    if getattr(request.user, 'cliente', None) == pedido.cliente:
        return redirect('entregas_escola')
    raise Http404


# ─── Escola: ocorrências e ciência ───────────────────────────────────────────

@login_required
def escola(request):
    cliente = getattr(request.user, 'cliente', None)
    if cliente is None:
        raise Http404
    if request.method == 'POST':
        escolhidas = Ocorrencia.objects.filter(cliente=cliente, pk__in=request.POST.getlist('ocorrencia'))
        try:
            n = servicos.dar_ciencia(cliente, request.user, escolhidas, request.POST.get('resposta', ''),
                                     contestar=request.POST.get('contestar') == '1')
            messages.success(request, (f'Ciência registrada em {n} ocorrência(s).'
                                       + (' A COOPEMA vai responder a contestação.' if request.POST.get('contestar') == '1' else ''))
                             if n else 'Marque as ocorrências.')
        except ValidationError as erro:
            _erros(request, erro)
        return redirect('entregas_escola')
    return render(request, 'entregas/escola.html', {
        'cliente': cliente, 'pendentes': servicos.pendentes_de_ciencia(cliente),
        'historico': Ocorrencia.objects.filter(cliente=cliente, ciencia_em__isnull=False).select_related('produto', 'pedido')[:100]})


# ─── Equipe ──────────────────────────────────────────────────────────────────

AREA = {'area': 'entregas'}


@requer('entregas.ver')
def acompanhar(request):
    datas = servicos.datas_em_aberto()
    padrao = min(datas, key=lambda d: abs((d - timezone.localdate()).days)) if datas else timezone.localdate()
    data = _data(request.GET.get('data'), padrao)
    viagens = [servicos.abrir_viagem(r, data) for r in Rota.objects.filter(ativa=True)
               if servicos.pedidos_da_rota(r, data) or Viagem.objects.filter(rota=r, data=data).exists()]
    linhas = []
    for v in viagens:
        ents = list(v.entregas.select_related('pedido__cliente').prefetch_related('ocorrencias'))
        com_gps = [e for e in ents if e.latitude is not None]
        ultima = max(com_gps, key=lambda e: e.confirmada_em) if com_gps else None
        linhas.append({'v': v, 'entregas': ents, 'feitas': sum(1 for e in ents if e.status != EntregaEscola.PENDENTE),
                       'ultima': ultima})
    pontos = [{'lat': float(e.latitude), 'lng': float(e.longitude), 'rota': l['v'].rota.nome,
               'escola': e.pedido.cliente.nome, 'hora': timezone.localtime(e.confirmada_em).strftime('%H:%M'),
               'status': e.get_status_display(), 'ultima': e == l['ultima']}
              for l in linhas for e in l['entregas'] if e.latitude is not None]
    sem_rota = Pedido.objects.filter(data_entrega=data, status=Pedido.ATIVO, cliente__parada_entrega__isnull=True) \
        .select_related('cliente')
    if request.GET.get('json'):
        return JsonResponse({'pontos': pontos, 'viagens': [
            {'id': l['v'].pk, 'status': l['v'].get_status_display(), 'feitas': l['feitas'], 'total': len(l['entregas']),
             'entregas': {str(e.pk): e.get_status_display() for e in l['entregas']}} for l in linhas]})
    return render(request, 'entregas/acompanhar.html', {
        **AREA, 'data': data, 'datas': datas, 'linhas': linhas, 'pontos': pontos, 'sem_rota': sem_rota,
        'gerir': pode(request.user, 'entregas.gerir')})


@requer('entregas.ver')
def entrega(request, entrega_id):
    e = get_object_or_404(EntregaEscola.objects.select_related('pedido__cliente', 'viagem__rota', 'registrada_por'),
                          pk=entrega_id)
    if request.method == 'POST':
        if not pode(request.user, 'entregas.gerir'):
            raise Http404
        try:
            servicos.aplicar_quantidades(e, request.user)
            messages.success(request, 'Quantidades entregues levadas ao pedido.')
        except ValidationError as erro:
            _erros(request, erro)
        return redirect('entregas_entrega', e.pk)
    return render(request, 'entregas/entrega.html', {**AREA, 'e': e, 'gerir': pode(request.user, 'entregas.gerir'),
                                                     'ocorrencias': e.ocorrencias.select_related('produto')})


@requer('entregas.ver')
def foto(request, entrega_id):
    e = get_object_or_404(EntregaEscola, pk=entrega_id)
    if not e.foto:
        raise Http404
    return FileResponse(e.foto.open('rb'), content_type='image/jpeg')


@requer('entregas.ver')
def rotas(request):
    if request.method == 'POST':
        if not pode(request.user, 'entregas.gerir'):
            raise Http404
        nome = (request.POST.get('nome') or '').strip()
        if nome:
            r = Rota.objects.create(nome=nome[:80])
            return redirect('entregas_rota', r.pk)
    return render(request, 'entregas/rotas.html', {**AREA, 'rotas': Rota.objects.prefetch_related('paradas__cliente')
                                                   .select_related('entregador'), 'sem_rota': servicos.escolas_sem_rota(),
                                                   'gerir': pode(request.user, 'entregas.gerir')})


@requer('entregas.ver')
def rota(request, rota_id):
    r = get_object_or_404(Rota, pk=rota_id)
    if request.method == 'POST':
        if not pode(request.user, 'entregas.gerir'):
            raise Http404
        g, acao = request.POST.get, request.POST.get('acao')
        try:
            if acao == 'dados':
                r.nome = (g('nome') or r.nome)[:80]
                r.entregador = Entregador.objects.filter(pk=g('entregador') or 0).first()
                r.valor_frete = servicos._dec(g('valor_frete')) or 0
                r.ativa = g('ativa') == 'on'
                r.observacoes = g('observacoes', '')
                r._history_user = request.user
                r.save()
            elif acao == 'incluir':
                servicos.incluir_escola(r, get_object_or_404(Cliente, pk=g('cliente')), request.user)
            elif acao in ('subir', 'descer'):
                servicos.mover(get_object_or_404(Parada, pk=g('parada'), rota=r), -1 if acao == 'subir' else 1)
            elif acao == 'tirar':
                get_object_or_404(Parada, pk=g('parada'), rota=r).delete()
                servicos.renumerar(r)
            else:
                raise Http404
            messages.success(request, 'Rota atualizada. Vale para as próximas viagens.')
        except ValidationError as erro:
            _erros(request, erro)
        return redirect('entregas_rota', r.pk)
    return render(request, 'entregas/rota.html', {
        **AREA, 'r': r, 'paradas': r.paradas.select_related('cliente'), 'sem_rota': servicos.escolas_sem_rota(),
        'entregadores': Entregador.objects.filter(ativo=True), 'gerir': pode(request.user, 'entregas.gerir')})


@requer('entregas.ver')
def entregadores(request):
    if request.method == 'POST':
        if not pode(request.user, 'entregas.gerir'):
            raise Http404
        g = request.POST.get
        try:
            e = servicos.cadastrar_entregador(nome=(g('nome') or '').strip(), usuario_login=(g('usuario') or '').strip(),
                                              senha=g('senha'), documento=g('documento', ''), telefone=g('telefone', ''),
                                              chave_pix=g('chave_pix', ''))
            messages.success(request, f'Entregador {e} cadastrado. Acesso: {e.user.username}.')
        except ValidationError as erro:
            _erros(request, erro)
        return redirect('entregas_entregadores')
    return render(request, 'entregas/entregadores.html', {**AREA, 'lista': Entregador.objects.prefetch_related('rotas'),
                                                          'gerir': pode(request.user, 'entregas.gerir')})


@requer('entregas.ver')
def entregador(request, entregador_id):
    e = get_object_or_404(Entregador, pk=entregador_id)
    if request.method == 'POST':
        g, acao = request.POST.get, request.POST.get('acao')
        try:
            if acao == 'pagar' and pode(request.user, 'entregas.pagar'):
                from financeiro.models import Conta
                viagens = Viagem.objects.filter(entregador=e, pk__in=request.POST.getlist('viagem'))
                p = servicos.pagar(e, request.user, _data(g('data'), timezone.localdate()), viagens,
                                   Conta.objects.filter(pk=g('conta') or 0, ativa=True).first(), g('descricao'))
                messages.success(request, f'Pagamento de R$ {p.valor} registrado: baixado no financeiro e no extrato.')
            elif acao == 'dados' and pode(request.user, 'entregas.gerir'):
                for campo in ('nome', 'documento', 'telefone', 'chave_pix', 'dados_bancarios', 'observacoes'):
                    setattr(e, campo, (g(campo) or '').strip())
                e.ativo = g('ativo') == 'on'
                e._history_user = request.user
                e.save()
                messages.success(request, 'Cadastro salvo.')
            else:
                raise Http404
        except ValidationError as erro:
            _erros(request, erro)
        return redirect('entregas_entregador', e.pk)
    hoje = timezone.localdate()
    inicio, fim = _data(request.GET.get('de'), hoje.replace(day=1)), _data(request.GET.get('ate'), hoje)
    if request.GET.get('pdf'):
        return _extrato(request, e, '')
    from financeiro.models import Conta
    return render(request, 'entregas/entregador.html', {
        **AREA, 'e': e, 'x': servicos.extrato(e, inicio, fim), 'gerir': pode(request.user, 'entregas.gerir'),
        'pagar': pode(request.user, 'entregas.pagar'), 'hoje': hoje, 'a_pagar': servicos.viagens_a_pagar(e),
        'contas': Conta.objects.filter(ativa=True)})


@requer('entregas.ver')
def ocorrencias(request):
    if request.method == 'POST':
        if not pode(request.user, 'entregas.gerir'):
            raise Http404
        try:
            o = get_object_or_404(Ocorrencia, pk=request.POST.get('ocorrencia'))
            servicos.responder_contestacao(o, request.user, request.POST.get('texto'))
            messages.success(request, f'Resposta registrada para {o.cliente}. A escola vê no extrato.')
        except ValidationError as erro:
            _erros(request, erro)
        return redirect(request.get_full_path())
    qs = Ocorrencia.objects.select_related('cliente', 'produto', 'pedido', 'entrega__viagem__rota', 'respondida_por')
    filtro = request.GET.get('filtro') or ('pendentes' if request.GET.get('pendentes') else '')
    if filtro == 'pendentes':
        qs = qs.filter(ciencia_em__isnull=True)
    elif filtro == 'contestadas':
        qs = qs.filter(contestada=True, respondida_em__isnull=True)
    return render(request, 'entregas/ocorrencias.html', {
        **AREA, 'lista': qs[:300], 'filtro': filtro, 'gerir': pode(request.user, 'entregas.gerir'),
        'n_contestadas': servicos.contestacoes_sem_resposta().count()})


# ─── Escola: extrato e documentos ────────────────────────────────────────────

def _cliente(request):
    c = getattr(request.user, 'cliente', None)
    if c is None or request.user.is_staff:
        raise Http404
    return c


@login_required
def escola_documentos(request):
    from . import escola as ext
    c = _cliente(request)
    hoje = timezone.localdate()
    inicio = _data(request.GET.get('de'), hoje.replace(month=1, day=1))
    fim = _data(request.GET.get('ate'), hoje)
    x = ext.extrato(c, inicio, fim)
    if request.GET.get('pdf'):
        resposta = HttpResponse(ext.pdf(x), content_type='application/pdf')
        resposta['Content-Disposition'] = f'inline; filename="extrato_{inicio:%Y%m%d}_{fim:%Y%m%d}.pdf"'
        return resposta
    return render(request, 'entregas/escola_documentos.html', {'x': x})


@login_required
def escola_nota(request, nota_id, formato):
    from urllib.parse import quote
    from fiscal import leitura, sefaz
    from fiscal.models import Nota
    c = _cliente(request)
    from django.db.models import Q
    n = get_object_or_404(Nota.objects.filter(Q(pedido__cliente=c) | Q(pedidos__cliente=c)).distinct(), pk=nota_id,
                          status__in=(Nota.AUTORIZADA, Nota.CANCELADA))
    if formato == 'xml':
        conteudo, tipo, nome = n.xml_autorizado, 'application/xml; charset=utf-8', leitura.nome_do_arquivo(n, 'xml')
    elif formato == 'danfe':
        conteudo, tipo, nome = sefaz.danfe(n), 'application/pdf', leitura.nome_do_arquivo(n, 'pdf')
    else:
        raise Http404
    if not conteudo:
        raise Http404
    resposta = HttpResponse(conteudo, content_type=tipo)
    resposta['Content-Disposition'] = f"attachment; filename*=UTF-8''{quote(nome)}"
    return resposta


@login_required
def escola_guia(request, pedido_id):
    from pedidos.guias import gerar_guias_pdf
    c = _cliente(request)
    p = get_object_or_404(Pedido, pk=pedido_id, cliente=c)
    resposta = HttpResponse(gerar_guias_pdf([p]), content_type='application/pdf')
    resposta['Content-Disposition'] = f'inline; filename="guia_{p.pk:04d}.pdf"'
    return resposta


@login_required
def recibo_assinado(request, pagina_id, qual='arquivo'):
    """Página escaneada: a equipe vê qualquer uma; a escola, só as anexadas aos pedidos dela."""
    from .models import PaginaRecibo
    p = get_object_or_404(PaginaRecibo.objects.select_related('pedido'), pk=pagina_id)
    if not pode(request.user, 'entregas.ver'):
        c = getattr(request.user, 'cliente', None)
        if c is None or p.status != PaginaRecibo.ANEXADA or p.pedido.cliente_id != c.pk or qual != 'arquivo':
            raise Http404
    campo = p.imagem if qual == 'imagem' else p.arquivo
    if not campo:
        raise Http404
    tipo = 'application/pdf' if campo.name.lower().endswith('.pdf') else 'image/jpeg'
    return FileResponse(campo.open('rb'), content_type=tipo)


# ─── Equipe: lotes de recibos assinados ──────────────────────────────────────

@requer('entregas.ver')
def lotes(request):
    from . import escaneados
    from .models import LoteRecibos
    if request.method == 'POST':
        if not pode(request.user, 'entregas.gerir'):
            raise Http404
        arquivos = request.FILES.getlist('arquivos')
        if not arquivos:
            messages.error(request, 'Escolha o PDF do scanner ou as fotos.')
            return redirect('entregas_lotes')
        ultimo = None
        for f in arquivos:
            try:
                ultimo, novo = escaneados.receber(f.name, f.read(), request.user)
                messages.success(request, f'{f.name}: {ultimo.paginas} página(s).' if novo else
                                 f'{f.name}: este arquivo já tinha sido enviado.')
            except ValidationError as erro:
                _erros(request, erro)
        if ultimo and len(arquivos) == 1:
            return redirect('entregas_lote', ultimo.pk)
        return redirect('entregas_lotes')
    from django.db.models import Count, Q
    from .models import PaginaRecibo
    lista = LoteRecibos.objects.annotate(
        pendentes=Count('paginas_do_lote', filter=Q(paginas_do_lote__status=PaginaRecibo.PENDENTE))).select_related('enviado_por')[:100]
    return render(request, 'entregas/lotes.html', {**AREA, 'lista': lista, 'gerir': pode(request.user, 'entregas.gerir')})


@requer('entregas.ver')
def lote(request, lote_id):
    from . import escaneados
    from .models import LoteRecibos, PaginaRecibo
    l = get_object_or_404(LoteRecibos, pk=lote_id)
    if request.method == 'POST':
        if not pode(request.user, 'entregas.gerir'):
            raise Http404
        acao, feitas = request.POST.get('acao'), 0
        for pg in l.paginas_do_lote.all():
            try:
                if acao == 'anexar' and pg.status == PaginaRecibo.PENDENTE:
                    codigo = (request.POST.get(f'codigo_{pg.pk}') or '').strip()
                    pedido = Pedido.objects.filter(pk=request.POST.get(f'pedido_{pg.pk}') or 0).first()
                    if codigo or pedido:
                        escaneados.anexar(pg, request.user, codigo=codigo, pedido=None if codigo else pedido)
                        feitas += 1
                elif acao == f'descartar_{pg.pk}':
                    escaneados.descartar(pg, request.user, request.POST.get(f'motivo_{pg.pk}'))
                    feitas += 1
                elif acao == f'desfazer_{pg.pk}':
                    escaneados.desfazer(pg, request.user)
                    feitas += 1
            except ValidationError as erro:
                _erros(request, erro)
        if feitas:
            messages.success(request, f'{feitas} página(s) atualizada(s).')
        return redirect('entregas_lote', l.pk)
    paginas = list(l.paginas_do_lote.select_related('pedido__cliente', 'decidido_por'))
    return render(request, 'entregas/lote.html', {
        **AREA, 'l': l, 'paginas': paginas, 'gerir': pode(request.user, 'entregas.gerir'),
        'pedidos': escaneados.pedidos_para_escolher() if any(p.status == PaginaRecibo.PENDENTE for p in paginas) else []})


@requer('entregas.ver')
def lote_original(request, lote_id):
    from .models import LoteRecibos
    l = get_object_or_404(LoteRecibos, pk=lote_id)
    tipo = 'application/pdf' if l.nome_original.lower().endswith('.pdf') else 'image/jpeg'
    return FileResponse(l.arquivo.open('rb'), content_type=tipo)


# ─── Prestação de contas (ZIP) ───────────────────────────────────────────────

def _zip(cliente, inicio, fim):
    from . import prestacao
    arquivo = prestacao.pacote(cliente, inicio, fim)
    nome = f'prestacao_{prestacao._nome(cliente.nome).replace(" ", "_")}_{inicio:%Y%m%d}_{fim:%Y%m%d}.zip'
    return FileResponse(arquivo, as_attachment=True, filename=nome, content_type='application/zip')


def _periodo(request):
    from . import prestacao
    ini, fim = prestacao.semestre()
    return _data(request.GET.get('de'), ini), _data(request.GET.get('ate'), fim)


@login_required
def escola_prestacao(request):
    c = _cliente(request)
    inicio, fim = _periodo(request)
    return _zip(c, inicio, fim)


@requer('entregas.ver')
def prestacao_equipe(request):
    inicio, fim = _periodo(request)
    cliente = Cliente.objects.filter(pk=request.GET.get('cliente') or 0).first()
    if cliente and request.GET.get('baixar'):
        return _zip(cliente, inicio, fim)
    return render(request, 'entregas/prestacao.html', {**AREA, 'clientes': Cliente.objects.order_by('nome'),
                                                       'cliente': cliente, 'inicio': inicio, 'fim': fim})
