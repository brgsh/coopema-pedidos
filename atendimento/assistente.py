"""
Assistente no atendimento. Tudo vira rascunho num formulário da própria tela; quem pediu confere e envia pelo botão
de sempre (validação, protocolo, histórico e avisos seguem o caminho normal). Nada é gravado aqui.

- atendimento.abrir: o cooperado (ou a equipe, por ele) conta com as próprias palavras; o assistente escolhe a
  categoria, escreve o resumo, organiza a descrição e sugere a prioridade.
- atendimento.responder: a equipe diz em poucas palavras o que responder; o assistente escreve a resposta ao
  cooperado, educada e clara, e sugere a situação. Lê a conversa (inclusive as notas internas, que nunca vão para
  a resposta).
- atendimento.aviso: a equipe descreve o aviso; o assistente escreve título e texto.
"""
import re
import unicodedata
from datetime import datetime, timedelta

from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404
from django.utils import timezone

from assistente import servico
from assistente.tarefas import registrar
from pedidos.perfis import pode

from .models import Aviso, Solicitacao

DIAS = ['segunda-feira', 'terça-feira', 'quarta-feira', 'quinta-feira', 'sexta-feira', 'sábado', 'domingo']
STR = {'type': 'string'}
TEXTO_OU_NULO = {'type': ['string', 'null']}


def _limpo(valor, maximo):
    valor = ' '.join(str(valor or '').split()) if maximo <= 300 else str(valor or '').strip()
    return valor[:maximo]


def _escolha(valor, choices, padrao=None):
    return valor if valor in [k for k, _ in choices] else padrao


def _sem_acento(texto):
    return ''.join(c for c in unicodedata.normalize('NFD', texto.lower()) if unicodedata.category(c) != 'Mn')


def _hoje():
    hoje = timezone.localdate()
    return f'Hoje é {DIAS[hoje.weekday()]}, {hoje:%d/%m/%Y}.'


# ─── Abrir solicitação ──────────────────────────────────────────────────────

def _esquema_abrir():
    return {'type': 'object', 'required': ['categoria', 'assunto', 'descricao', 'prioridade'], 'properties': {
        'categoria': {'enum': [k for k, _ in Solicitacao.CATEGORIAS]},
        'assunto': STR, 'descricao': STR,
        'prioridade': {'enum': [k for k, _ in Solicitacao.PRIORIDADES]}}}


def _instrucoes_abrir():
    categorias = '\n'.join(f'- {k}: {v}' for k, v in Solicitacao.CATEGORIAS)
    return f"""Você ajuda um cooperado da COOPEMA (cooperativa de agricultura familiar de Gravataí/RS) a abrir uma
solicitação para a direção. Ele escreveu com as palavras dele (às vezes ditado no celular, com erros).
{_hoje()}

Devolva:
- categoria, uma destas:
{categorias}
  "trator" é pedido ou problema com o trator/serviço de máquina da cooperativa; "equipamento" é outro equipamento;
  "assistencia" é visita ou orientação técnica na lavoura; "financeiro" é pagamento, repasse, cota, nota;
  "documentacao" é CAF, DAP, cadastro, declarações; "sugestao" é ideia ou proposta para a cooperativa melhorar (mesmo
  que fale de equipamento, caixa ou trator: "sugiro", "seria bom", "a cooperativa podia").
- assunto: UMA frase curta (até 120 caracteres) que resume o pedido, na primeira pessoa. Ex.: "Preciso de visita
  técnica para a estufa de tomate".
- descricao: o texto dele organizado em português correto, na primeira pessoa, mantendo TODOS os fatos (o quê, onde,
  quando, quantidades). Não acrescente nada que ele não disse. Sem saudação nem assinatura.
- prioridade: urgente (perda de produção iminente, risco, prazo de hoje/amanhã), alta (prazo nesta semana), normal
  (o comum), baixa (sugestão, sem prazo)."""


def _converter_abrir(saida):
    campos = {
        'categoria': _escolha(saida.get('categoria'), Solicitacao.CATEGORIAS, 'outro'),
        'assunto': _limpo(saida.get('assunto'), 150),
        'texto': _limpo(saida.get('descricao'), 5000),
        'prioridade': _escolha(saida.get('prioridade'), Solicitacao.PRIORIDADES, 'normal'),
    }
    avisos = ['Confira a prioridade: ela ajuda a equipe a organizar a fila.'] if campos['prioridade'] == 'urgente' else []
    return {'campos': {k: v for k, v in campos.items() if v}, 'avisos': avisos}


def pedir_abrir(request, texto, params):
    equipe = pode(request.user, 'atendimento.editar')
    if not equipe and not hasattr(request.user, 'cooperado'):
        raise PermissionDenied

    def preparar(s):
        return _instrucoes_abrir(), _esquema_abrir(), _converter_abrir

    return servico.pedir('atendimento.abrir', request.user, texto, {'pela_equipe': equipe}, preparar)


# ─── Rascunho de resposta da equipe ─────────────────────────────────────────

def _conversa(solicitacao, limite=12):
    linhas = []
    for m in list(solicitacao.mensagens.select_related('autor').order_by('-criada_em', '-pk')[:limite])[::-1]:
        quem = 'EQUIPE (nota interna, o cooperado não viu)' if m.interna else (
            'EQUIPE' if m.autor.is_staff else 'COOPERADO')
        mudou = f' [situação: {m.get_status_anterior_display()} → {m.get_status_novo_display()}]' if m.status_novo else ''
        if m.texto or mudou:
            linhas.append(f'{m.criada_em:%d/%m %H:%M} {quem}{mudou}: {m.texto.strip()[:800]}')
    return '\n'.join(linhas) or '(sem mensagens)'


def _esquema_responder():
    return {'type': 'object', 'required': ['resposta', 'situacao'], 'properties': {
        'resposta': STR, 'situacao': {'enum': [k for k, _ in Solicitacao.STATUS]}}}


def _instrucoes_responder(s):
    situacoes = '\n'.join(f'- {k}: {v}' for k, v in Solicitacao.STATUS)
    return f"""Você escreve, em nome da equipe da COOPEMA (cooperativa de agricultura familiar de Gravataí/RS), a
resposta a uma solicitação de um cooperado. {_hoje()}

Solicitação {s.protocolo()} de {s.cooperado.nome} — {s.get_categoria_display()}: {s.assunto}
Situação atual: {s.get_status_display()}.

Regras:
- A equipe diz o que responder (orientação). Siga a orientação; não prometa nada além dela (datas, valores,
  aprovações). Se a orientação não diz, não invente.
- Linguagem simples e cordial, frases curtas, como se fala com um agricultor. Trate pelo primeiro nome.
- Nunca repita nem cite o conteúdo das notas internas: elas são só para entender o caso.
- Sem assinatura (o sistema já mostra quem respondeu). Até 6 frases.
- situacao: a que combina com a resposta, entre:
{situacoes}
  Se a resposta pede algum dado ou documento ao cooperado: aguardando. Se diz que vai ser feito: aprovada. Se diz
  que não será possível: indeferida. Se informa que já foi feito: executada. Na dúvida, mantenha
  "{s.status}"."""


def _converter_responder(saida, atual):
    situacao = _escolha(saida.get('situacao'), Solicitacao.STATUS, atual)
    campos = {'texto': _limpo(saida.get('resposta'), 5000), 'status': situacao}
    avisos = []
    if situacao != atual:
        avisos.append(f'A situação sugerida muda para "{dict(Solicitacao.STATUS)[situacao]}". Confira antes de enviar.')
    return {'campos': {k: v for k, v in campos.items() if v}, 'avisos': avisos}


def pedir_responder(request, texto, params):
    if not pode(request.user, 'atendimento.editar'):
        raise PermissionDenied
    s = get_object_or_404(Solicitacao.objects.select_related('cooperado'), pk=params.get('solicitacao') or 0)
    entrada = f'ORIENTAÇÃO DA EQUIPE: {texto}\n\nCONVERSA ATÉ AGORA:\n{_conversa(s)}'
    atual = s.status

    def preparar(sug):
        return _instrucoes_responder(s), _esquema_responder(), lambda saida: _converter_responder(saida, atual)

    return servico.pedir('atendimento.responder', request.user, entrada, {'solicitacao': s.pk}, preparar)


# ─── Aviso ──────────────────────────────────────────────────────────────────

def _esquema_aviso():
    return {'type': 'object', 'required': ['tipo', 'titulo', 'texto', 'quando', 'local'], 'properties': {
        'tipo': {'enum': [k for k, _ in Aviso.TIPOS]}, 'titulo': STR, 'texto': STR,
        'quando': {'type': ['string', 'null'], 'pattern': '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}$'},
        'local': TEXTO_OU_NULO}}


def _calendario(hoje, dias=14):
    """Os próximos dias já com o dia da semana: o modelo erra ao contar no calendário."""
    return '\n'.join(f'- {DIAS[d.weekday()]}{" (amanhã)" if i == 1 else ""}: {d:%Y-%m-%d}'
                     for i, d in ((i, hoje + timedelta(days=i)) for i in range(1, dias + 1)))


def _instrucoes_aviso():
    hoje = timezone.localdate()
    return f"""Você escreve avisos da COOPEMA (cooperativa de agricultura familiar de Gravataí/RS) para o portal dos
cooperados. A equipe descreveu o aviso em poucas palavras. {_hoje()} ({hoje:%Y-%m-%d})
Próximos dias (copie a data daqui; "sexta" = a PRIMEIRA sexta-feira da lista):
{_calendario(hoje)}

Devolva:
- tipo: convocacao (chamada para reunião ou assembleia), comunicado (informação oficial da direção) ou aviso (o
  resto: lembretes, mudanças de rotina).
- titulo: curto (até 80 caracteres), sem ponto final.
- texto: claro e cordial, frases curtas, para agricultores. Use só as informações dadas; não invente datas,
  horários, valores nem nomes. Até 8 frases. Sem assinatura.
- quando: data e hora do evento em AAAA-MM-DDTHH:MM, só se o texto disse. A data vem da lista acima. Sem hora
  dita: null.
- local: onde, só se foi dito; senão null."""


def _converter_aviso(saida, texto_original=''):
    campos = {'tipo': _escolha(saida.get('tipo'), Aviso.TIPOS, 'aviso'), 'titulo': _limpo(saida.get('titulo'), 150),
              'texto': _limpo(saida.get('texto'), 5000), 'local': _limpo(saida.get('local'), 200)}
    quando = saida.get('quando')
    avisos = []
    if quando:
        campos['evento_em'] = quando
        try:
            dia = datetime.strptime(quando, '%Y-%m-%dT%H:%M').date()
        except ValueError:
            dia = None
        if dia is not None and texto_original:
            citados = [i for i, nome in enumerate(DIAS) if _sem_acento(nome.split('-')[0]) in _sem_acento(texto_original)]
            com_data = re.search(r'\b\d{1,2}/\d{1,2}\b|\bdia \d{1,2}\b', texto_original)
            if len(citados) == 1 and not com_data and dia.weekday() != citados[0]:
                # O modelo erra a conta do calendário; a próxima ocorrência do dia citado é exata.
                hoje = timezone.localdate()
                certo = next(hoje + timedelta(days=i) for i in range(1, 8)
                             if (hoje + timedelta(days=i)).weekday() == citados[0])
                campos['evento_em'] = f'{certo:%Y-%m-%d}' + quando[10:]
                avisos.append(f'Data ajustada para {DIAS[certo.weekday()]}, {certo:%d/%m} (a próxima). Confira.')
            elif citados and dia.weekday() not in citados:
                avisos.append(f'A data entendida ({dia:%d/%m}) é {DIAS[dia.weekday()]}, mas o texto fala em '
                              f'{DIAS[citados[0]]}. Confira a data.')
        if quando[:10] < timezone.localdate().isoformat():
            avisos.append('A data entendida ficou no passado. Confira.')
    elif campos['tipo'] == 'convocacao':
        avisos.append('Convocação precisa de data e hora: preencha antes de publicar.')
    return {'campos': {k: v for k, v in campos.items() if v}, 'avisos': avisos}


def pedir_aviso(request, texto, params):
    if not pode(request.user, 'atendimento.editar'):
        raise PermissionDenied

    def preparar(s):
        return _instrucoes_aviso(), _esquema_aviso(), lambda saida: _converter_aviso(saida, texto)

    return servico.pedir('atendimento.aviso', request.user, texto, {}, preparar)


def registrar_tarefas():
    registrar('atendimento.abrir', pedir_abrir, maximo=3000)
    registrar('atendimento.responder', pedir_responder, minimo=3, maximo=1000)
    registrar('atendimento.aviso', pedir_aviso, maximo=1500)
