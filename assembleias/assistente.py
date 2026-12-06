"""
Assistente nas atas: a secretaria cola as anotações (ou a transcrição) da reunião e o assistente distribui o que foi
dito pelos itens da pauta já cadastrados — o que foi tratado, a deliberação e os votos — e anota a mesa e a hora de
encerramento. A tela mostra a prévia; só ao clicar em "Aplicar" os itens são gravados, cada um pela mesma validação
do formulário da pauta e com histórico. O texto da ata continua saindo do modelo ("Gerar texto da ata"), que segue o
estatuto; o assistente não escreve a ata livremente.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404

from assistente import servico
from assistente.tarefas import registrar
from pedidos.perfis import pode

from .forms import ItemPautaForm
from .models import Encontro

TAREFA = 'assembleias.anotacoes'
TEXTO = {'type': ['string', 'null']}
VOTOS = {'type': ['integer', 'null'], 'minimum': 0}
HORA = {'type': ['string', 'null'], 'pattern': '^[0-2][0-9]:[0-5][0-9]$'}


def _encontro(request, params):
    if not pode(request.user, 'assembleias.editar'):
        raise PermissionDenied
    encontro = get_object_or_404(Encontro, pk=params.get('encontro') or 0)
    if encontro.travada():
        raise ValidationError('A ata está assinada e arquivada. Reabra com um motivo para mudar algo.')
    return encontro


def esquema(ids):
    item = {'type': 'object', 'required': ['item', 'discussao', 'deliberacao', 'favor', 'contra', 'abstencoes'],
            'properties': {'item': {'enum': ids}, 'discussao': TEXTO, 'deliberacao': TEXTO,
                           'favor': VOTOS, 'contra': VOTOS, 'abstencoes': VOTOS}}
    return {'type': 'object', 'required': ['itens', 'presidente_mesa', 'secretario_mesa', 'hora_fim', 'fora_da_pauta'],
            'properties': {'itens': {'type': 'array', 'items': item}, 'presidente_mesa': TEXTO,
                           'secretario_mesa': TEXTO, 'hora_fim': HORA,
                           'fora_da_pauta': {'type': 'array', 'items': {'type': 'string'}}}}


def instrucoes(encontro, pauta, presentes):
    itens = '\n'.join(f'- item {i.pk}: {i.titulo}' for i in pauta)
    nomes = ', '.join(presentes[:80]) or '(lista de presença ainda não registrada)'
    return f"""Você ajuda a secretaria da COOPEMA (cooperativa de agricultura familiar) a passar para o sistema as
anotações de uma reunião: {encontro.get_tipo_display()} de {encontro.data:%d/%m/%Y}.
Presentes ({len(presentes)}): {nomes}

Itens da pauta já cadastrados:
{itens}

Para CADA item da pauta que aparece nas anotações, devolva um objeto em "itens":
- item: o número do item (da lista acima).
- discussao: o que foi tratado, em texto corrido de ata, formal e impessoal ("Foi apresentado...", "O associado
  Fulano questionou..."), no passado. Mantenha nomes, números e valores exatamente como estão nas anotações.
- deliberacao: o que foi decidido, numa frase ("Aprovado por unanimidade o...", "Rejeitada a proposta de...").
  Se nada foi decidido (só informe ou discussão), null.
- favor, contra, abstencoes: cada número SÓ se as anotações disserem aquele número. Não deduza um do outro: "11 a
  favor e 1 abstenção" é favor 11, abstencoes 1 e contra null. "Unanimidade" = favor igual ao número de presentes
  ({len(presentes)}), contra 0, abstencoes 0. Aclamação, consenso ou sem votação: null nos três.
- A deliberação repete os números exatamente como as anotações dizem; não acrescente votos.
Itens que não aparecem nas anotações ficam FORA da lista.

Também:
- presidente_mesa e secretario_mesa: quem presidiu e quem secretariou, só se as anotações disserem; senão null.
- hora_fim: hora de encerramento em HH:MM, só se dita; senão null.
- fora_da_pauta: assuntos tratados que não correspondem a nenhum item da pauta, uma frase cada. Se a pauta tem um
  item de assuntos gerais (ou "outros assuntos", "informes"), esses assuntos vão NELE, e não aqui.

Não invente nada: o que não está nas anotações fica null."""


def _texto(v):
    return str(v).strip() if v not in (None, '') else None


def converter(saida, encontro, pauta, n_presentes):
    por_id = {i.pk: i for i in pauta}
    itens, avisos, vistos = [], [], set()
    for bruto in saida.get('itens') or []:
        item = por_id.get(bruto.get('item'))
        if item is None or item.pk in vistos:
            continue
        vistos.add(item.pk)
        votos = {k: bruto.get(k) for k in ('favor', 'contra', 'abstencoes')}
        votos = {k: (v if isinstance(v, int) and 0 <= v <= max(n_presentes, 1) * 2 else None) for k, v in votos.items()}
        soma = sum(v for v in votos.values() if v is not None)
        if n_presentes and soma > n_presentes:
            avisos.append(f'"{item.titulo}": {soma} votos para {n_presentes} presentes. Confira os números.')
        linha = {'item': item.pk, 'titulo': item.titulo, 'discussao': _texto(bruto.get('discussao')),
                 'deliberacao': _texto(bruto.get('deliberacao')), **votos}
        if not (linha['discussao'] or linha['deliberacao'] or soma):
            continue
        substitui = [r for r, campo in (('o que foi tratado', 'discussao'), ('a deliberação', 'deliberacao'))
                     if linha[campo] and getattr(item, campo)]
        if substitui:
            linha['substitui'] = f'Substitui {" e ".join(substitui)} já escrito(s) neste item.'
        itens.append(linha)
    faltam = [i.titulo for i in pauta if i.pk not in vistos]
    if faltam:
        avisos.append('Sem nada nas anotações para: ' + '; '.join(faltam) + '.')
    mesa = {k: _texto(saida.get(k)) for k in ('presidente_mesa', 'secretario_mesa', 'hora_fim')}
    fora = [str(f).strip() for f in (saida.get('fora_da_pauta') or []) if str(f).strip()][:10]
    if fora:
        avisos.append('Assuntos fora da pauta: inclua um item ("Assuntos gerais") se devem entrar na ata.')
    if not itens and not any(mesa.values()):
        raise servico.Indisponivel('O assistente não achou nas anotações nada dos itens da pauta.')
    previa = [{'titulo': i['titulo'], 'linhas': [x for x in (
        f'Tratado: {i["discussao"]}' if i['discussao'] else '', f'Deliberação: {i["deliberacao"]}' if i['deliberacao'] else '',
        'Votos: ' + ', '.join(f'{n} {r}' for n, r in ((i['favor'], 'a favor'), (i['contra'], 'contra'),
                                                      (i['abstencoes'], 'abstenções')) if n is not None)
        if any(i[k] is not None for k in ('favor', 'contra', 'abstencoes')) else '', i.get('substitui', '')) if x]}
        for i in itens]
    rotulos = {'presidente_mesa': 'Presidente da mesa', 'secretario_mesa': 'Secretário', 'hora_fim': 'Encerramento'}
    if any(mesa.values()):
        previa.append({'titulo': 'Mesa e encerramento',
                       'linhas': [f'{rotulos[k]}: {v}' for k, v in mesa.items() if v]})
    if fora:
        previa.append({'titulo': 'Fora da pauta (não será gravado)', 'linhas': fora})
    return {'encontro': encontro.pk, 'itens': itens, 'mesa': mesa, 'fora_da_pauta': fora, 'previa': previa,
            'avisos': avisos}


def pedir(request, texto, params):
    encontro = _encontro(request, params)
    pauta = list(encontro.pauta.all())
    if not pauta:
        raise ValidationError('Cadastre os itens da pauta antes: o assistente distribui as anotações por eles.')
    presentes = [p.nome for p in encontro.presencas.filter(presente=True)]
    ids = [i.pk for i in pauta]

    def preparar(s):
        return (instrucoes(encontro, pauta, presentes), esquema(ids),
                lambda saida: converter(saida, encontro, pauta, len(presentes)),
                {'max_tokens': 2500, 'timeout': 900})

    return servico.pedir(TAREFA, request.user, texto, {'encontro': encontro.pk}, preparar)


def aplicar(request, sugestao):
    saida = sugestao.saida or {}
    encontro = _encontro(request, {'encontro': saida.get('encontro')})
    gravados, problemas = 0, []
    for linha in saida.get('itens') or []:
        item = encontro.pauta.filter(pk=linha['item']).first()
        if item is None:
            problemas.append(f'"{linha["titulo"]}" saiu da pauta.')
            continue
        form = ItemPautaForm(instance=item)
        dados = {k: form.initial.get(k) for k in form.fields}
        for campo in ('discussao', 'deliberacao', 'favor', 'contra', 'abstencoes'):
            if linha.get(campo) is not None:
                dados[campo] = linha[campo]
        dados = {k: v for k, v in dados.items() if v is not None and v is not False}
        form = ItemPautaForm(dados, instance=item)
        if not form.is_valid():
            problemas.append(f'"{item.titulo}": ' + ' '.join(e for erros in form.errors.values() for e in erros))
            continue
        item = form.save(commit=False)
        item._change_reason, item._history_user = 'anotações lidas pelo assistente', request.user
        item.save()
        gravados += 1
    mesa = {k: v for k, v in (saida.get('mesa') or {}).items() if v}
    if mesa:
        from datetime import time
        if 'hora_fim' in mesa:
            try:
                mesa['hora_fim'] = time.fromisoformat(mesa['hora_fim'])
            except ValueError:
                mesa.pop('hora_fim')
        for campo, valor in mesa.items():
            setattr(encontro, campo, valor[:150] if isinstance(valor, str) else valor)
        encontro._change_reason, encontro._history_user = 'mesa/encerramento das anotações lidas pelo assistente', request.user
        encontro.save()
    if problemas and not gravados and not mesa:
        raise ValidationError(problemas)
    texto = f'{gravados} item(ns) da pauta preenchido(s) com as anotações.'
    if mesa:
        texto += ' Mesa e encerramento anotados.'
    if problemas:
        texto += ' Não gravados: ' + ' '.join(problemas)
    return texto + ' Confira cada item e depois clique em "Gerar texto da ata".'


def registrar_tarefas():
    registrar(TAREFA, pedir, aplicar, minimo=20, maximo=9000)
