"""
Resumo diário e semanal da cooperativa, escrito pelo assistente local para a direção.

Os números NUNCA vêm do modelo: `fatos()` levanta tudo por consulta exata (movimento do período, agenda e as mesmas
pendências da Visão geral) e o modelo só transforma essa lista num texto curto, sem acrescentar números. Os fatos
ficam guardados junto do texto (Sugestao.contexto), para conferir de onde veio cada frase; se o modelo estiver fora
do ar, a Visão geral mostra os fatos em lista.

Diário: o dia anterior + a agenda de hoje + pendências. Semanal (segunda-feira): a semana anterior (segunda a
domingo) + a agenda da semana + pendências. Gerado pela rotina coopema-resumo (manage.py resumo_ia) e pelo botão
"Gerar agora" da Visão geral. Só quem vê os números da gestão (gerencial.financeiro) vê o resumo, porque ele
inclui o financeiro.
"""
import logging
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.db.models import Sum
from django.utils import timezone

from assistente import servico
from assistente.models import Sugestao

log = logging.getLogger(__name__)
DIARIO, SEMANAL = 'gerencial.resumo_diario', 'gerencial.resumo_semanal'
TIPOS = {'diario': DIARIO, 'semanal': SEMANAL}
DIAS = ['segunda-feira', 'terça-feira', 'quarta-feira', 'quinta-feira', 'sexta-feira', 'sábado', 'domingo']


def _reais(v):
    v = Decimal(v or 0).quantize(Decimal('0.01'))
    inteiro, centavos = f'{v:,.2f}'.split('.')
    return f'R$ {inteiro.replace(",", ".")},{centavos}'


def _plural(n, um, varios):
    return f'{n} {um if n == 1 else varios}'


def _periodo(tipo, hoje):
    """(início, fim) do período que o resumo olha para trás e (início, fim) da agenda à frente."""
    if tipo == 'semanal':
        inicio = hoje - timedelta(days=hoje.weekday() + 7)
        return (inicio, inicio + timedelta(days=6)), (hoje, hoje + timedelta(days=6 - hoje.weekday()))
    ontem = hoje - timedelta(days=1)
    return (ontem, ontem), (hoje, hoje)


def _movimento(ini, fim):
    from atendimento.models import Solicitacao
    from entregas.models import EntregaEscola, Viagem
    from financeiro.models import Movimento
    from fiscal.models import PRODUCAO, Nota
    from pedidos.models import Pedido
    from trator.models import Servico

    linhas = []
    pedidos = Pedido.objects.filter(data__date__range=(ini, fim), status=Pedido.ATIVO)
    if pedidos.exists():
        linhas.append(f'{_plural(pedidos.count(), "pedido de colégio recebido", "pedidos de colégios recebidos")}.')
    viagens = Viagem.objects.filter(data__range=(ini, fim), status=Viagem.CONCLUIDA).count()
    entregues = EntregaEscola.objects.filter(confirmada_em__date__range=(ini, fim), status=EntregaEscola.ENTREGUE).count()
    falhas = EntregaEscola.objects.filter(confirmada_em__date__range=(ini, fim),
                                          status=EntregaEscola.NAO_ENTREGUE).count()
    if viagens or entregues or falhas:
        linhas.append(f'Entregas do Estado: {_plural(viagens, "viagem concluída", "viagens concluídas")}, '
                      f'{_plural(entregues, "escola atendida", "escolas atendidas")}'
                      + (f', {_plural(falhas, "escola não entregue", "escolas não entregues")}' if falhas else '') + '.')
    notas = Nota.objects.filter(ambiente=PRODUCAO, status=Nota.AUTORIZADA, autorizada_em__date__range=(ini, fim),
                                importada=False)
    if notas.exists():
        total = notas.aggregate(t=Sum('valor_total'))['t']
        linhas.append(f'{_plural(notas.count(), "NF-e autorizada", "NF-e autorizadas")}, somando {_reais(total)}.')
    pagos = Movimento.objects.filter(data_pagamento__range=(ini, fim), cancelado=False)
    for tipo, nome in ((Movimento.RECEITA, 'Recebido'), (Movimento.DESPESA, 'Pago')):
        q = pagos.filter(tipo=tipo)
        if q.exists():
            linhas.append(f'{nome} no financeiro: {_reais(q.aggregate(t=Sum("valor"))["t"])} '
                          f'em {_plural(q.count(), "lançamento", "lançamentos")}.')
    abertas = Solicitacao.objects.filter(aberta_em__date__range=(ini, fim)).count()
    if abertas:
        linhas.append(f'{_plural(abertas, "solicitação nova", "solicitações novas")} de cooperados no atendimento.')
    trator = Servico.objects.filter(executado_em__range=(ini, fim)).count()
    if trator:
        linhas.append(f'Trator: {_plural(trator, "serviço executado", "serviços executados")}.')
    return linhas


def _agenda(ini, fim):
    from assembleias.models import Encontro
    from entregas.models import Viagem
    from financeiro.models import Movimento
    from trator.models import Servico

    linhas = []
    viagens = Viagem.objects.filter(data__range=(ini, fim)).exclude(status=Viagem.CONCLUIDA).count()
    if viagens:
        linhas.append(f'{_plural(viagens, "viagem de entrega programada", "viagens de entrega programadas")}.')
    trator = Servico.objects.filter(data_agendada__range=(ini, fim), status__in=(Servico.AGENDADO, Servico.ANDAMENTO))
    if trator.exists():
        linhas.append(f'Trator: {_plural(trator.count(), "serviço agendado", "serviços agendados")}.')
    for e in Encontro.objects.filter(data__range=(ini, fim)).exclude(status=Encontro.ASSINADA):
        hora = f' às {e.hora:%H:%M}' if e.hora else ''
        linhas.append(f'{e.get_tipo_display()} em {e.data:%d/%m}{hora}.')
    vencem = Movimento.objects.filter(vencimento__range=(ini, fim), data_pagamento__isnull=True, cancelado=False)
    for tipo, nome in ((Movimento.RECEITA, 'A receber'), (Movimento.DESPESA, 'A pagar')):
        q = vencem.filter(tipo=tipo)
        if q.exists():
            linhas.append(f'{nome} com vencimento no período: {_reais(q.aggregate(t=Sum("valor"))["t"])} '
                          f'({_plural(q.count(), "lançamento", "lançamentos")}).')
    return linhas


class _Direcao:
    """Quem vê tudo, para as pendências da cooperativa inteira (o resumo é da direção, não de um usuário)."""
    is_authenticated = is_active = is_staff = is_superuser = True
    pk = id = None
    equipe = None


def _pendencias():
    from .servicos import pendencias
    linhas = []
    for g in pendencias(_Direcao()):
        for i in g['itens']:
            urgente = ' (URGENTE)' if i['gravidade'] == 'urgente' else ''
            n = i['n'] if isinstance(i['n'], int) and i['n'] > 1 and str(i['n']) not in i['texto'] else None
            linhas.append(f'{g["area"]}: {i["texto"].rstrip(". ")}{f" ({n})" if n else ""}{urgente}.')
    return linhas


def fatos(tipo, hoje=None):
    hoje = hoje or timezone.localdate()
    (ini, fim), (agenda_ini, agenda_fim) = _periodo(tipo, hoje)
    secoes = []
    for titulo, funcao in (
            (f'O que aconteceu {"ontem" if tipo == "diario" else "na semana passada"} '
             f'({ini:%d/%m}{"" if ini == fim else f" a {fim:%d/%m}"})', lambda: _movimento(ini, fim)),
            ('Agenda de hoje' if tipo == 'diario' else f'Agenda desta semana (até {agenda_fim:%d/%m})',
             lambda: _agenda(agenda_ini, agenda_fim)),
            ('Pendências', _pendencias)):
        try:
            linhas = funcao()
        except Exception:  # uma fonte com problema não derruba o resumo
            log.exception('Resumo: falha ao levantar "%s"', titulo)
            linhas = ['(não foi possível levantar esta parte)']
        secoes.append({'titulo': titulo, 'linhas': linhas or ['Nada a registrar.']})
    return {'tipo': tipo, 'data': hoje.isoformat(), 'inicio': ini.isoformat(), 'fim': fim.isoformat(),
            'secoes': secoes}


ESQUEMA = {'type': 'object', 'required': ['texto', 'atencao'], 'properties': {
    'texto': {'type': 'string'}, 'atencao': {'type': 'array', 'items': {'type': 'string'}, 'maxItems': 4}}}


def instrucoes(dados):
    hoje = date.fromisoformat(dados['data'])
    quando = 'do dia' if dados['tipo'] == 'diario' else 'da semana'
    return f"""Você escreve o resumo {quando} da COOPEMA (cooperativa de agricultura familiar de Gravataí/RS) para a
diretoria. Hoje é {DIAS[hoje.weekday()]}, {hoje:%d/%m/%Y}. Você recebe uma lista de fatos levantados pelo sistema.

Regras:
- texto: {'um parágrafo de 3 a 6 frases' if dados['tipo'] == 'diario' else 'dois parágrafos curtos (o que aconteceu; o que vem pela frente)'},
  direto, em português simples, como um secretário conta à diretoria. Comece pelo mais importante.
- Use SÓ os fatos dados. Não invente, não calcule nem some números; copie números e valores exatamente como estão.
- Não repita toda a lista: agrupe e destaque. Se um período não teve nada, diga em poucas palavras.
- atencao: de 0 a 4 frases curtas com o que pede ação da diretoria hoje (prioridade para o que está marcado
  URGENTE). Cada uma começa por um verbo ("Conferir...", "Dar baixa..."). Sem números que não estejam nos fatos."""


def _entrada(dados):
    return '\n\n'.join(s['titulo'].upper() + ':\n' + '\n'.join('- ' + l for l in s['linhas']) for s in dados['secoes'])


def _converter(saida):
    texto = str(saida.get('texto') or '').strip()
    if len(texto) < 20:
        raise servico.Indisponivel('O assistente devolveu um resumo vazio.')
    atencao = [str(a).strip() for a in (saida.get('atencao') or []) if str(a).strip()][:4]
    return {'texto': texto[:3000], 'atencao': atencao}


def gerar(tipo, usuario=None, hoje=None, sincrono=False):
    """Levanta os fatos e pede o texto ao assistente (em segundo plano). Devolve a Sugestao."""
    dados = fatos(tipo, hoje)

    def preparar(s):
        return instrucoes(dados), ESQUEMA, _converter, {'max_tokens': 700, 'timeout': 600}

    usuario = usuario or User.objects.filter(is_superuser=True, is_active=True).order_by('pk').first()
    return servico.pedir(TIPOS[tipo], usuario, _entrada(dados), dados, preparar, sincrono=sincrono)


def gerando(tipo):
    s = Sugestao.objects.filter(tarefa=TIPOS[tipo]).order_by('-criado_em').first()
    return s is not None and servico.situacao(s) == Sugestao.PENDENTE


def ultimo(tipo):
    s = Sugestao.objects.filter(tarefa=TIPOS[tipo]).order_by('-criado_em').first()
    if s is None:
        return None
    status = servico.situacao(s)
    pronto = Sugestao.objects.filter(tarefa=TIPOS[tipo], status=Sugestao.PRONTA).order_by('-criado_em').first()
    base = pronto if status != Sugestao.PRONTA else s
    r = {'tipo': tipo, 'gerando': status == Sugestao.PENDENTE, 'erro': s.erro if status == Sugestao.ERRO else '',
         'gerado_em': s.criado_em, 'fatos': s.contexto.get('secoes', [])}
    if base is not None:
        r.update({'texto': base.saida.get('texto', ''), 'atencao': base.saida.get('atencao', []),
                  'texto_de': base.criado_em, 'referente': base.contexto.get('data')})
    return r
