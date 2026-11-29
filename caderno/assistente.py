"""
"Descreva o que você fez": o produtor escreve (ou dita no teclado do celular) e o modelo local devolve o rascunho
de um registro do caderno. A tela abre o formulário certo já preenchido; o produtor confere e registra pelo
caminho de sempre (fila do celular, validação do formulário, histórico). Nada é gravado aqui.
"""
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.utils import timezone

from assistente import servico

from .forms import AplicacaoForm, ColheitaForm, OcorrenciaForm, OperacaoForm, PlantioForm
from .models import Aplicacao, Ciclo, Ocorrencia, Operacao

TAREFA = 'caderno.registro'
DIAS = ['segunda-feira', 'terça-feira', 'quarta-feira', 'quinta-feira', 'sexta-feira', 'sábado', 'domingo']
FORMS = {'plantio': PlantioForm, 'aplicacao': AplicacaoForm, 'operacao': OperacaoForm, 'colheita': ColheitaForm,
         'ocorrencia': OcorrenciaForm}
DECIMAIS = {'aplicacao': {'area'}, 'operacao': {'horas'}, 'colheita': {'quantidade'}, 'plantio': {'area'}}
DATA = {'type': 'string', 'pattern': '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'}
TEXTO = {'type': ['string', 'null']}
NUMERO = {'type': ['number', 'null']}


def _opcoes(choices, sem=()):
    return [k for k, _ in choices if k and k not in sem]


def acoes_permitidas(ciclo):
    """Mesma regra da tela: plantio só antes de plantar; colheita só depois."""
    acoes = ['aplicacao', 'operacao', 'ocorrencia']
    if ciclo.status == Ciclo.PLANEJADO and not ciclo.plantio:
        acoes.insert(0, 'plantio')
    if ciclo.plantio:
        acoes.append('colheita')
    return acoes


def _objeto(propriedades):
    return {'type': ['object', 'null'], 'properties': propriedades, 'required': list(propriedades)}


def esquema(acoes):
    blocos = {
        'plantio': _objeto({'data': DATA, 'forma': {'enum': ['semente', 'muda', None]},
                            'origem_material': TEXTO, 'material_organico': {'type': ['boolean', 'null']},
                            'variedade': TEXTO, 'area': NUMERO}),
        'aplicacao': _objeto({'data': DATA, 'tipo': {'enum': _opcoes(Aplicacao.TIPOS)},
                              'produto': {'type': 'string'}, 'principio_ativo': TEXTO, 'dose': TEXTO,
                              'area': NUMERO, 'alvo': TEXTO, 'carencia': {'type': ['integer', 'null']},
                              'receituario': TEXTO, 'aplicador': TEXTO, 'observacoes': TEXTO}),
        'operacao': _objeto({'data': DATA, 'tipo': {'enum': _opcoes(Operacao.TIPOS, sem=('maquina',))},
                             'descricao': {'type': 'string'}, 'horas': NUMERO, 'observacoes': TEXTO}),
        'colheita': _objeto({'data': DATA, 'quantidade': NUMERO, 'destino': TEXTO, 'observacoes': TEXTO}),
        'ocorrencia': _objeto({'data': DATA, 'tipo': {'enum': _opcoes(Ocorrencia.TIPOS)},
                               'descricao': {'type': 'string'},
                               'intensidade': {'enum': _opcoes(Ocorrencia.INTENSIDADES) + [None]},
                               'observacoes': TEXTO}),
    }
    props = {'acao': {'enum': acoes}}
    props.update({a: blocos[a] for a in acoes})
    return {'type': 'object', 'properties': props, 'required': list(props)}


def instrucoes(ciclo, cooperado, hoje, acoes):
    ontem = hoje - timedelta(days=1)
    unidade = ciclo.cultura.unidade()
    descricao = {
        'plantio': 'plantio — semeadura ou transplante de mudas desta lavoura',
        'aplicacao': ('aplicacao — produto aplicado. tipo: agrotoxico (veneno químico com receita), biologico '
                      '(Bacillus thuringiensis/Bt como Dipel, Trichoderma, Beauveria, Metarhizium, Bacillus), '
                      'alternativo (permitido em orgânico: calda bordalesa, calda sulfocálcica, óleo de neem, '
                      'extratos, biofertilizante foliar), fertilizante (adubo, esterco, cama de aviário, composto, '
                      'NPK, ureia), corretivo (calcário, gesso)'),
        'operacao': ('operacao — trato cultural. tipo: preparo (preparo do solo, canteiro, encanteirar), capina '
                     '(capina, roçada, carpida), irrigacao, conducao (tutoramento, amarrio, estaquear, desbrota, '
                     'poda, raleio), outro'),
        'colheita': f'colheita — quantidade colhida, na unidade da lavoura ({unidade})',
        'ocorrencia': ('ocorrencia — algo que aconteceu. tipo: praga (inseto, lagarta, pulgão, ácaro, '
                       'lesma, formiga), doenca (fungo, míldio, podridão, mancha, murcha), clima (geada, granizo, '
                       'seca, chuva forte, alagamento, vento), outro'),
    }
    lavoura = f'{ciclo.cultura}{f" {ciclo.variedade}" if ciclo.variedade else ""} — {ciclo.local()}'
    return f"""Você preenche o caderno de campo de uma cooperativa de agricultura familiar (COOPEMA).
O produtor {cooperado.nome} escreveu, com as palavras dele, o que fez na lavoura: {lavoura}.
Hoje é {DIAS[hoje.weekday()]}, {hoje.isoformat()}. Ontem foi {ontem.isoformat()}.

Escolha UM tipo de registro (acao) entre:
{chr(10).join('- ' + descricao[a] for a in acoes)}

Regras:
- Preencha só o objeto da acao escolhida; os outros ficam null.
- data em AAAA-MM-DD. "hoje" = {hoje.isoformat()}; "ontem" = {ontem.isoformat()}; um dia da semana ("terça",
  "sexta") é o mais recente ANTES de hoje; sem data no texto, use hoje.
- dose sempre com a unidade, como foi dita (ex.: "300 mL em 20 L", "1 L/ha", "4 sacos").
- alvo é a praga, doença ou planta daninha combatida. Nunca uma pessoa.
- aplicador: quem aplicou. Se foi o próprio produtor ("eu", "fui eu"), escreva "{cooperado.nome}".
- intensidade: alta ("muito", "bastante", "forte", "feio", perda grande); media; baixa ("pouco", "pouca perda").
- quantidade e area são números; área em hectares só se foi dita.
- Não invente: o que não foi dito fica null."""


def _texto(valor, maximo):
    if valor is None:
        return None
    valor = ' '.join(str(valor).split())
    return valor[:maximo] if maximo else valor


def _decimal(valor):
    try:
        d = Decimal(str(valor)).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError):
        return None
    if d <= 0:
        return None
    return format(d.normalize(), 'f').replace('.', ',')


def converter(saida, acoes, hoje):
    """Resposta do modelo -> {'acao', 'campos': {nome_do_campo_no_formulário: valor}, 'avisos'}."""
    acao = saida.get('acao')
    if acao not in acoes:
        raise servico.Indisponivel('O assistente não entendeu o tipo de registro.')
    dados = saida.get(acao) or {}
    form = FORMS[acao](prefix=acao)
    campos, avisos = {}, []
    for nome, valor in dados.items():
        if nome not in form.fields or valor in (None, ''):
            continue
        campo = form.fields[nome]
        if nome == 'data':
            if str(valor) > hoje.isoformat():
                avisos.append('A data entendida ficou no futuro; foi trocada por hoje. Confira.')
                valor = hoje.isoformat()
        elif nome in DECIMAIS.get(acao, ()):
            valor = _decimal(valor)
        elif isinstance(valor, bool):
            pass
        elif nome == 'carencia':
            valor = int(valor) if isinstance(valor, (int, float)) and 0 <= valor <= 365 else None
        elif getattr(campo, 'choices', None) is not None and not hasattr(campo, 'queryset'):
            valor = valor if valor in [k for k, _ in campo.choices] else None
        else:
            valor = _texto(valor, getattr(campo, 'max_length', None))
        if valor not in (None, ''):
            campos[form.add_prefix(nome)] = valor
    if acao == 'aplicacao' and campos.get('aplicacao-tipo') == 'agrotoxico' and 'aplicacao-receituario' not in campos:
        avisos.append('Agrotóxico: informe o número do receituário ou tire a foto dele.')
    return {'acao': acao, 'campos': campos, 'avisos': avisos}


def pedir(usuario, cooperado, ciclo, texto):
    hoje = timezone.localdate()
    acoes = acoes_permitidas(ciclo)

    def preparar(sugestao):
        return instrucoes(ciclo, cooperado, hoje, acoes), esquema(acoes), lambda s: converter(s, acoes, hoje)

    return servico.pedir(TAREFA, usuario, texto, {'ciclo': ciclo.pk}, preparar)
