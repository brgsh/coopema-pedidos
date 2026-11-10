"""Presentation contracts v1. Business rules remain in the existing services."""
import json
from datetime import date
from decimal import Decimal
from functools import wraps

from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpResponse, JsonResponse
from django.utils.html import format_html, format_html_join
from django.middleware.csrf import get_token
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.csrf import csrf_failure as default_csrf_failure

from .middleware import cadastro_com_senha
from .perfis import NOMES, PERMISSOES, perfil, pode

PREFIX = '/api/v1/'


def erro(codigo, mensagem, status=400, campos=None):
    return JsonResponse({'versao': 1, 'erro': {'codigo': codigo, 'mensagem': mensagem,
                        'campos': campos or {}}}, status=status)


class ContratoInterface:
    """Runs before the legacy password middleware, without bypassing its policy."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        resposta = self.get_response(request)
        if request.path.startswith(PREFIX):
            if resposta.status_code >= 500:
                resposta = erro('indisponivel', 'Não foi possível concluir. Tente novamente mais tarde.', 500)
            documento=(request.path.startswith('/api/v1/financeiro/documentos/') or request.path.endswith('/xml/') or request.path.startswith('/api/v1/fornecimentos/comprovantes/') or '.pdf' in request.path or request.path.endswith(('/pdf/','/imprimir/','/arquivo/','/anexo/','/ata-assinada/','/edital/','/ata/','/presenca/')) or request.path.endswith('.xlsx'))
            if documento and request.method=='GET' and resposta.status_code>=400 and 'text/html' in request.headers.get('Accept',''):
                try:detalhe=json.loads(resposta.content)['erro']
                except (ValueError,KeyError):detalhe={'mensagem':'Não foi possível abrir o documento.','campos':{}}
                campos=[m for v in detalhe.get('campos',{}).values() for m in v]
                voltar='/app/recibos/controle-fiscal/' if 'controle-fiscal/' in request.path else ('/app/recibos/modelos/' if request.GET.get('modelo') else '/app/recibos/')
                if request.path.startswith('/api/v1/pedidos/'):voltar='/app/pedidos/'
                if request.path.startswith('/api/v1/fornecimentos/'):voltar='/app/fornecimentos/'
                if request.path.startswith('/api/v1/fiscal/'):voltar='/app/fiscal/notas/'
                if request.path.startswith('/api/v1/financeiro/'):voltar='/app/financeiro/'
                for dominio in ('cooperados','assembleias','atendimento'):
                    if request.path.startswith('/api/v1/'+dominio+'/'):voltar='/app/'+dominio+'/'
                conteudo=format_html('<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Documento indisponível — COOPEMA</title><main><h1>Não foi possível abrir o documento</h1><p>{}</p><ul>{}</ul><a href="{}">Voltar à conferência</a></main></html>',
                    detalhe['mensagem'],format_html_join('', '<li>{}</li>',((m,) for m in campos)),voltar+('?' + request.GET.urlencode() if request.GET else ''))
                resposta=HttpResponse(conteudo,status=resposta.status_code,content_type='text/html; charset=utf-8')
            resposta['Cache-Control'] = 'private, no-store, max-age=0'
            resposta['Vary'] = 'Cookie'
            resposta['X-Content-Type-Options'] = 'nosniff'
        return resposta

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not request.path.startswith(PREFIX):
            return None
        cadastro = cadastro_com_senha(request.user) if request.user.is_authenticated else None
        if cadastro and cadastro.trocar_senha and request.path not in (
                PREFIX + 'contexto/', PREFIX + 'auth/senha/', PREFIX + 'auth/logout/'):
            return erro('senha_provisoria', 'Troque a senha provisória para continuar.', 403)


def csrf_failure(request, reason=''):
    if request.path.startswith(PREFIX):
        return erro('csrf', 'A sessão de segurança expirou. Atualize a página e tente novamente.', 403)
    return default_csrf_failure(request, reason=reason)


def contrato(*, metodo='GET', permissao=None, publico=False):
    def decorar(func):
        @wraps(func)
        def view(request, *args, **kwargs):
            metodos = (metodo,) if isinstance(metodo, str) else metodo
            if request.method not in metodos:
                r = erro('metodo', 'Método não permitido.', 405)
                r['Allow'] = ', '.join(metodos)
                return r
            if not publico and not request.user.is_authenticated:
                return erro('sessao', 'Entre novamente para continuar.', 401)
            if permissao and not pode(request.user, permissao):
                return erro('permissao', 'Seu perfil não permite esta tarefa.', 403)
            try:
                return func(request, *args, **kwargs)
            except Http404:
                return erro('nao_encontrado', 'Registro ou filtro não encontrado neste contexto.', 404)
            except PermissionDenied:
                return erro('permissao', 'Seu perfil não permite esta tarefa neste contexto.', 403)
            except ValidationError as e:
                return erro('validacao', 'Confira as pendências antes de continuar.', 422,
                            {'geral': e.messages})
            except (ValueError, TypeError, ArithmeticError):
                return erro('validacao', 'Dados inválidos. Confira valores, datas e a fonte informada.', 422)
        return view
    return decorar


def corpo(request):
    if request.content_type != 'application/json':
        raise ValidationError('Envie um objeto JSON.')
    if len(request.body) > 32768:
        raise ValidationError('Solicitação muito grande.')
    try:
        dados = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        raise ValidationError('JSON inválido.')
    if not isinstance(dados, dict):
        raise ValidationError('Envie um objeto JSON.')
    return dados


def menu(user):
    grupos = [
        ('Meu trabalho', [('Gestão e pendências', 'visao_geral', 'gerencial.ver')]),
        ('Operação', [('Pedidos das escolas', 'admin_painel', 'pedidos'),
                     ('Fornecimentos', 'distribuir', 'fornecimentos.ver'),
                     ('Recibos de entrega', 'recibos', 'recibos.ver')]),
        ('Fiscal e financeiro', [('NF-e', 'fiscal_notas', 'fiscal.ver'),
                                ('Notas do produtor', 'notas_lista', 'fornecimentos.ver'),
                                ('Financeiro', 'financeiro', 'financeiro.ver')]),
        ('Cooperados e governança', [('Cooperados e capital', 'cooperados_lista', 'cooperados.ver'),
                                   ('Assembleias e atas', 'encontros', 'assembleias.ver'),
                                   ('Atendimento', 'solicitacoes', 'atendimento.ver')]),
        ('Campo e máquinas', [('Caderno de campo', 'caderno', 'caderno.ver'),
                             ('Trator', 'trator', 'trator.ver')]),
        ('Administração', [('Cadastros', 'clientes_lista', 'pedidos'),
                          ('Auditoria', 'auditoria', 'auditoria')]),
    ]
    saida = []
    for grupo, links in grupos:
        itens = [{'titulo': titulo, 'href': ('/app/recibos/' if nome == 'recibos' else '/app/pedidos/equipe/' if nome=='admin_painel' else '/app/pedidos/cadastros/clientes/' if nome=='clientes_lista' else '/app/auditoria/' if nome=='auditoria' else '/app/fornecimentos/distribuir/' if nome=='distribuir' else '/app/fornecimentos/notas/' if nome=='notas_lista' else '/app/fiscal/notas/' if nome=='fiscal_notas' else '/app/financeiro/' if nome=='financeiro' else '/app/cooperados/cooperados/' if nome=='cooperados_lista' else '/app/assembleias/assembleias/' if nome=='encontros' else '/app/atendimento/atendimento/' if nome=='solicitacoes' else '/app/caderno/caderno/' if nome=='caderno' else '/app/trator/trator/' if nome=='trator' else '/app/gestao/' if nome=='visao_geral' else reverse(nome)),
                  'interface': 'next' if nome in ('recibos','admin_painel','clientes_lista','auditoria','distribuir','notas_lista','fiscal_notas','financeiro','cooperados_lista','encontros','solicitacoes','caderno','trator','visao_geral') else 'atual'}
                 for titulo, nome, perm in links if pode(user, perm)]
        if itens:
            saida.append({'titulo': grupo, 'itens': itens})
    novos_portal={'meu_caderno':'/app/caderno/portal/caderno/','meus_servicos':'/app/trator/portal/trator/','meu_cadastro':'/app/cooperados/meu-cadastro/','minhas_solicitacoes':'/app/atendimento/minhas-solicitacoes/','meus_avisos':'/app/atendimento/avisos/'}
    novos_fornecimentos={'portal':'portal/','meus_fornecimentos':'meus/','minhas_notas':'minhas-notas/','meu_extrato':'meu-extrato/'}
    if perfil(user) == 'cooperado':
        saida = [{'titulo': 'Meu trabalho', 'itens': [
            {'titulo': titulo, 'href': '/app/fornecimentos/'+novos_fornecimentos[nome] if nome in novos_fornecimentos else novos_portal.get(nome,reverse(nome)), 'interface': 'next' if nome in novos_fornecimentos or nome in novos_portal else 'atual'}
            for titulo, nome in [('Início', 'portal'), ('Fornecimentos', 'meus_fornecimentos'),
                                ('Notas do produtor', 'minhas_notas'), ('Extrato', 'meu_extrato'),
                                ('Solicitações', 'minhas_solicitacoes'),
                                ('Caderno de campo', 'meu_caderno'), ('Trator', 'meus_servicos'),
                                ('Avisos', 'meus_avisos'), ('Meu cadastro', 'meu_cadastro')]]}]
    elif perfil(user) == 'cliente':
        saida = [{'titulo': 'Pedidos das escolas', 'itens': [
            {'titulo': titulo, 'href': '/app/pedidos/'+('escola/' if nome=='painel' else 'escola/historico/'), 'interface': 'next'}
            for titulo, nome in [('Fazer pedido', 'painel'), ('Meus pedidos', 'historico')]]}]
    from django.contrib import admin
    if user.is_staff and user.is_active and any(a.has_module_permission(type('R',(),{'user':user})()) and (a.has_view_permission(type('R',(),{'user':user})()) or a.has_add_permission(type('R',(),{'user':user})())) for a in admin.site._registry.values()):
        saida.append({'titulo':'Operações administrativas','itens':[{'titulo':'Cadastros e operações','href':'/app/administracao/','interface':'next'}]})
    return saida


@contrato(publico=True)
def contexto(request):
    token = get_token(request)
    if not request.user.is_authenticated:
        r = erro('sessao', 'Entre para acessar o sistema.', 401)
        # Bootstrap CSRF for login; only a masked token, never a credential.
        r['X-CSRFToken'] = token
        return r
    cadastro = cadastro_com_senha(request.user)
    return JsonResponse({'versao': 1, 'usuario': {'nome': request.user.get_full_name() or request.user.username,
                         'perfil': perfil(request.user), 'perfil_nome': NOMES.get(perfil(request.user), ''),'cooperado':hasattr(request.user,'cooperado')},
                         'csrf': token, 'trocar_senha': bool(cadastro and cadastro.trocar_senha),
                         'permissoes': [p for p in PERMISSOES if pode(request.user, p)],
                         'menu': menu(request.user)})


@contrato(metodo='POST', publico=True)
def entrar(request):
    dados = corpo(request)
    if any(not isinstance(dados.get(k), str) for k in ('username', 'password')):
        raise ValidationError('Informe usuário e senha.')
    form = AuthenticationForm(request, data=dados)
    if not form.is_valid():
        return erro('credenciais', 'Usuário ou senha inválidos.', 400)
    login(request, form.get_user())
    return JsonResponse({'versao': 1, 'ok': True})


@contrato(metodo='POST')
def sair(request):
    logout(request)
    return JsonResponse({'versao': 1, 'ok': True})


@contrato(metodo='POST')
def senha(request):
    dados = corpo(request)
    if any(not isinstance(dados.get(k), str) for k in ('old_password', 'new_password1', 'new_password2')):
        raise ValidationError('Preencha os três campos de senha.')
    form = PasswordChangeForm(request.user, data=dados)
    if not form.is_valid():
        return erro('validacao', 'Confira os campos de senha.', 422, dict(form.errors))
    user = form.save()
    update_session_auth_hash(request, user)
    cadastro = cadastro_com_senha(user)
    if cadastro is not None and cadastro.trocar_senha:
        cadastro.trocar_senha = False
        cadastro.save(update_fields=['trocar_senha'])
    return JsonResponse({'versao': 1, 'ok': True})


def inteiro(valor, nome):
    if not isinstance(valor, str) or not valor.isascii() or not valor.isdigit() or len(valor) > 19 or not 0 < int(valor) < 2**63:
        raise ValidationError(f'Filtro {nome} inválido.')
    return int(valor)


def selecao(request):
    from recibos.models import Entrega, Rede
    rede = get_object_or_404(Rede, codigo=request.GET.get('rede') or Rede.MUNICIPAL_GRAVATAI)
    texto = request.GET.get('data')
    if texto:
        try:
            dia = date.fromisoformat(texto)
            if dia.isoformat() != texto:
                raise ValueError
        except ValueError:
            raise ValidationError('Data inválida. Use AAAA-MM-DD.')
    else:
        dia = (Entrega.objects.filter(rede=rede).order_by('-data').values_list('data', flat=True).first()
               or timezone.localdate())
    filtros = {}
    for nome in ('modalidade', 'rota', 'escola', 'entrega'):
        if request.GET.get(nome):
            filtros[nome] = inteiro(request.GET[nome], nome)
    if 'modalidade' in filtros:
        get_object_or_404(rede.modalidades, pk=filtros['modalidade'])
    if 'rota' in filtros:
        get_object_or_404(rede.rotas, numero=filtros['rota'])
    if 'escola' in filtros:
        get_object_or_404(rede.escolas, pk=filtros['escola'])
    if 'entrega' in filtros:
        get_object_or_404(Entrega, pk=filtros['entrega'], rede=rede, data=dia)
    estado = request.GET.get('estado', '')
    if estado not in ('', 'pronto', 'pendente', 'emitido'):
        raise ValidationError('Estado inválido.')
    return rede, dia, filtros, estado


def esperados_filtrados(rede, dia, filtros, estado):
    from recibos.servicos import recibos_esperados
    esperado = recibos_esperados(rede, dia)
    lista = []
    for item in esperado['itens']:
        e = item['entrega']
        e.rede = rede  # Share the request-scoped conference cache across rows.
        atual = 'emitido' if item['recibo'] else ('pendente' if item['pendencias'] else 'pronto')
        if any([filtros.get('modalidade', e.modalidade_id) != e.modalidade_id,
                filtros.get('rota', item['dados']['rota']) != item['dados']['rota'],
                filtros.get('escola', e.escola_id) != e.escola_id,
                filtros.get('entrega', e.pk) != e.pk, estado and estado != atual]):
            continue
        lista.append((item, atual))
    return esperado, lista


def centavos(valor):
    return int(Decimal(valor) * 100)


def linha(item, estado):
    e, r, dados = item['entrega'], item['recibo'], item['dados']
    # Read the same two independent checks used by the legacy conference.
    from recibos.models import DocumentosSemana
    from recibos.smed_servicos import conferir_documentos
    cache = getattr(e.rede, '_api_conferencias', {})
    chave = (e.data, e.modalidade_id)
    if chave not in cache:
        doc = DocumentosSemana.objects.filter(rede=e.rede, data=e.data, modalidade_id=e.modalidade_id).first()
        conferencias = conferir_documentos(doc) if doc and doc.notas.strip() else []
        cache[chave] = {'cadastro_consistente': bool(conferencias) and all(c['cadastro_consistente'] for c in conferencias),
                        'documentacao_verificada': bool(conferencias) and all(c['documentacao_verificada'] for c in conferencias)}
        e.rede._api_conferencias = cache
    return {'id': e.pk, 'escola': {'id': e.escola_id, 'nome': e.escola.nome},
            'modalidade': {'id': e.modalidade_id, 'nome': e.modalidade.nome},
            'programa_fiscal': str(e.modalidade.programa_entrega) if e.modalidade.programa_entrega_id else None,
            'rota': dados['rota'], 'estado': estado,
            'total_centavos': None if item['pendencias'] else centavos(dados['total']),
            'subtotal_conhecido_centavos': centavos(dados['total']),
            'pendencias': item['pendencias'], 'avisos': item['avisos'],
            'conferencia': cache[chave],
            'origens': [{'produto': i.produto.nome, 'quantidade_original': str(i.quantidade_original),
                        'quantidade_ajustada': str(i.quantidade), 'unidade_fonte': i.unidade_fonte,
                        'quantidade_fonte': i.quantidade_fonte, 'fonte': i.fonte,
                        'multiplicador': i.multiplicador, 'motivo': i.motivo} for i in e.itens.all()],
            'empenhos': dados['empenhos'], 'notas': dados['notas'],
            'itens': [{'produto': i['produto'], 'unidade': i['unidade'], 'quantidade': i['quantidade'],
                       'preco_centavos': centavos(i['preco']) if i['preco'] is not None else None,
                       'total_centavos': centavos(i['total']) if i['total'] is not None else None} for i in dados['itens']],
            'recibo': {'id': r.pk, 'numero': r.numero, 'hash': r.hash,
                       'total_centavos': centavos(r.dados['total'])} if r else None}


@contrato(permissao='recibos.ver')
def recibos(request):
    from recibos.models import Entrega, Recibo, Rede
    rede, dia, filtros, estado = selecao(request)
    esperado, itens = esperados_filtrados(rede, dia, filtros, estado)
    pagina = inteiro(request.GET.get('pagina') or '1', 'pagina')
    tamanho = 20
    total = len(itens)
    paginas = max(1, (total + tamanho - 1) // tamanho)
    if pagina > paginas:
        raise ValidationError('Página fora do resultado. Volte à primeira página.')
    resumo = {k: sum(1 for _, est in itens if est == k) for k in ('pronto', 'pendente', 'emitido')}
    return JsonResponse({'versao': 1, 'rede': {'codigo': rede.codigo, 'nome': rede.nome}, 'data': dia.isoformat(),
        'opcoes': {'redes': list(Rede.objects.filter(Q(ativa=True) | Q(pk=rede.pk)).values('codigo', 'nome')),
                   'modalidades': list(rede.modalidades.values('id', 'nome')),
                   'rotas': list(rede.rotas.values('numero', 'nome')),
                   'escolas': list(rede.escolas.values('id', 'nome'))},
        'modelo': {'nome': str(esperado['modelo']), 'versao': esperado['modelo'].versao} if esperado['modelo'] else None,
        'erro_modelo': esperado['erro_modelo'], 'resumo_filtrado': resumo,
        'canceladas_na_data': Entrega.objects.filter(rede=rede, data=dia, status=Entrega.CANCELADA).count(),
        'anulados_na_data': Recibo.objects.filter(rede=rede, data=dia, status=Recibo.ANULADO).count(),
        'paginacao': {'pagina': pagina, 'paginas': paginas, 'tamanho': tamanho, 'total': total},
        'itens': [linha(i, est) for i, est in itens[(pagina-1)*tamanho:pagina*tamanho]]})


def pdf(conteudo, nome):
    r = HttpResponse(conteudo, content_type='application/pdf')
    r['Content-Disposition'] = f'inline; filename="{nome}"'
    return r


@contrato(permissao='recibos.ver')
def previa(request):
    from recibos import servicos
    from recibos.models import ModeloRecibo
    rede, dia, filtros, estado = selecao(request)
    _, itens = esperados_filtrados(rede, dia, filtros, estado)
    if not itens:
        raise ValidationError('Nenhuma entrega selecionada para prévia.')
    modelo = get_object_or_404(ModeloRecibo,pk=inteiro(request.GET['modelo'],'modelo'),rede=rede) if request.GET.get('modelo') else None
    return pdf(servicos.pdf_previa(rede, dia, entregas=[i['entrega'] for i, _ in itens],modelo=modelo), 'previa.pdf')


@contrato(permissao='recibos.ver')
def reimprimir(request, recibo_id):
    from recibos import servicos
    from recibos.models import Recibo
    rede, dia, _, _ = selecao(request)
    r = get_object_or_404(Recibo, pk=recibo_id, rede=rede, data=dia, status=Recibo.EMITIDO)
    return pdf(servicos.pdf_emitidos([r]), f'recibo-{r.numero}.pdf')


@contrato(metodo='POST', permissao='recibos.emitir')
def emitir(request):
    from recibos import servicos
    from recibos.models import Entrega
    rede, dia, _, _ = selecao(request)
    dados = corpo(request)
    ids = dados.get('entregas')
    if (not isinstance(ids, list) or not ids or len(ids) > 200 or
            any(type(i) is not int or not 0 < i < 2**63 for i in ids) or len(set(ids)) != len(ids)):
        raise ValidationError('Selecione explicitamente de 1 a 200 entregas distintas.')
    if type(dados.get('aceitar_variante_longa', False)) is not bool:
        raise ValidationError('Confirmação de variante longa inválida.')
    entregas = list(Entrega.objects.filter(pk__in=ids, rede=rede, data=dia, status=Entrega.PROGRAMADA))
    if len(entregas) != len(ids):
        raise Http404
    emitidos, pulados = servicos.emitir(rede, dia, request.user, entregas=entregas,
                                      aceitar_variante_longa=dados.get('aceitar_variante_longa', False))
    return JsonResponse({'versao': 1, 'emitidos': [{'id': r.pk, 'numero': r.numero} for r in emitidos],
                         'pendentes': [{'entrega': e.pk, 'motivo': m} for e, m in pulados]})
