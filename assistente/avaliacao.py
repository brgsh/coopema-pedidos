"""
Bateria de avaliação do assistente com o MODELO REAL (não roda nos testes automáticos): casos escritos como os
cooperados e a equipe escrevem, com o que se espera de cada campo. Serve para comparar versões do llama.cpp, do
modelo ou das instruções antes de publicar:  manage.py avaliar_assistente [--url http://127.0.0.1:8091]

Cada caso: (texto, {campo: esperado}). Esperado é um valor exato ou uma função que recebe o valor e diz se serve.
Só tarefas que não dependem de dados do banco (as outras dependem da solicitação, da assembleia etc.).
"""
from datetime import datetime

from atendimento import assistente as at

from . import servico


def _dia_semana(n, hora=None):
    def ok(v):
        try:
            d = datetime.strptime(v, '%Y-%m-%dT%H:%M')
        except (TypeError, ValueError):
            return False
        return d.weekday() == n and (hora is None or d.strftime('%H:%M') == hora)
    return ok


def _tem(*palavras):
    return lambda v: all(p in (v or '').lower() for p in palavras)


def _um_de(*opcoes):
    return lambda v: v in opcoes


ABRIR = [
    ('o trator nao veio na terca e eu preciso gradear o aipim antes da chuva de sexta', {
        'categoria': 'trator', 'prioridade': _um_de('alta', 'urgente')}),
    ('bom dia queria saber quando vai cair o pagamento das entregas de outubro pros colegios', {
        'categoria': 'financeiro', 'prioridade': _um_de('normal', 'baixa')}),
    ('meu tomate na estufa ta com umas manchas pretas nas folhas e ta se espalhando rapido, preciso de alguem pra '
     'olhar urgente senao perco tudo', {'categoria': 'assistencia', 'prioridade': 'urgente'}),
    ('preciso da declaração de produtor pra renovar o CAF, vence mes que vem', {
        'categoria': 'documentacao', 'prioridade': _um_de('normal', 'alta')}),
    ('sugiro que a cooperativa compre caixas plásticas novas, as de madeira estão estragando a alface', {
        'categoria': 'sugestao', 'prioridade': _um_de('baixa', 'normal')}),
    ('a roçadeira emprestada quebrou a correia, quem conserta? preciso devolver até quinta', {
        'categoria': 'equipamento', 'prioridade': _um_de('alta', 'normal')}),
    ('reclamação: a entrega de ontem no colégio voltou porque o motorista não esperou, perdi 40 kg de bergamota', {
        'categoria': 'reclamacao'}),
    ('quero plantar mais moranga na próxima safra, a cooperativa tem compromisso de compra? quantos kg?', {
        'categoria': 'producao'}),
]

AVISO = [
    ('reunião de núcleo sexta às 19h no galpão da cooperativa, pauta: plano de safra e cotas do PNAE', {
        'tipo': _um_de('convocacao', 'aviso'), 'evento_em': _dia_semana(4, '19:00'), 'local': _tem('galp')}),
    ('lembrar que as caixas vazias tem que ser devolvidas até quarta, senão não tem caixa pra próxima entrega', {
        'tipo': 'aviso', 'texto': _tem('caixa')}),
    ('assembleia geral ordinária segunda que vem às 18h30 na sede, prestação de contas e eleição do conselho '
     'fiscal; atenção à ação de regularização das quotas e à opção de parcelamento', {
        'tipo': 'convocacao', 'evento_em': _dia_semana(0, '18:30'), 'local': _tem('sede')}),
    ('a direção informa que a partir de dezembro o pagamento das notas da SMED vai sair só depois do protocolo na '
     'prefeitura', {'tipo': 'comunicado', 'texto': _tem('protocolo')}),
]

TAREFAS = {
    'atendimento.abrir': (at._instrucoes_abrir, at._esquema_abrir, lambda saida, texto: at._converter_abrir(saida), ABRIR),
    'atendimento.aviso': (at._instrucoes_aviso, at._esquema_aviso, at._converter_aviso, AVISO),
}


def avaliar(tarefas=None, ao_caso=None):
    """Roda os casos no modelo. Devolve um resumo por tarefa: campos certos, falhas de formato, tempos."""
    import time
    resultado = {}
    for nome, (instrucoes, esquema, converter, casos) in TAREFAS.items():
        if tarefas and nome not in tarefas:
            continue
        r = resultado[nome] = {'certos': 0, 'campos': 0, 'falhas': 0, 'repeticoes': 0, 'tempos': [], 'casos': []}
        for texto, esperado in casos:
            antes, inicio = servico.REPETICOES, time.monotonic()
            try:
                campos = converter(servico.chamar(instrucoes(), texto, esquema()), texto)['campos']
                erro = ''
            except servico.Indisponivel as e:
                campos, erro = {}, str(e)
                r['falhas'] += 1
            segundos = round(time.monotonic() - inicio, 1)
            r['tempos'].append(segundos)
            r['repeticoes'] += servico.REPETICOES - antes
            errados = [c for c, e in esperado.items() if not (e(campos.get(c)) if callable(e) else campos.get(c) == e)]
            r['certos'] += len(esperado) - len(errados)
            r['campos'] += len(esperado)
            caso = {'texto': texto, 'segundos': segundos, 'errados': errados, 'erro': erro,
                    'campos': {c: campos.get(c) for c in esperado}}
            r['casos'].append(caso)
            if ao_caso:
                ao_caso(nome, caso)
    return resultado
