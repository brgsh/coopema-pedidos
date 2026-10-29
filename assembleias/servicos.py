"""Regras dos encontros: criar com pauta e lista de presença, preencher edital e ata, convocar pelo portal."""

import re
from datetime import datetime, time

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from atendimento.models import Aviso
from cooperados.models import Cooperado

from pedidos import cargos

from .models import (ANTECEDENCIA_EDITAL, ORDINAIS, PRIMEIRA, SEGUNDA, TERCEIRA, Cooperativa, Encontro, ItemPauta,
                     Modelo, Presenca, quorum_minimo)

BRANCO = '________________'
MESES = ['', 'janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro',
         'novembro', 'dezembro']
DIAS = ['segunda-feira', 'terça-feira', 'quarta-feira', 'quinta-feira', 'sexta-feira', 'sábado', 'domingo']
CAMPOS = [
    ('cooperativa', 'Denominação da cooperativa'), ('cnpj', 'CNPJ'), ('sede', 'Endereço da sede'),
    ('municipio', 'Município e estado'), ('tipo', 'Tipo do encontro'), ('data', 'Data por extenso'),
    ('dia_semana', 'Dia da semana'), ('hora', 'Hora de início'), ('hora_fim', 'Hora de encerramento'),
    ('local', 'Local'), ('convocacao', 'Convocação em que foi instalada (primeira, segunda, terceira)'),
    ('convocacoes', 'As três convocações com horário e quórum (edital)'), ('aptos', 'Associados em condições de votar'),
    ('quorum', 'Quórum de instalação'), ('presentes', 'Número de presentes'),
    ('presidente_mesa', 'Presidente da mesa'), ('secretario_mesa', 'Secretário'),
    ('convocada_por', 'Quem convoca'), ('edital_data', 'Data do edital'), ('jornal', 'Jornal do edital'),
    ('pauta', 'Pauta numerada'), ('deliberacoes', 'Discussão e deliberação de cada item'),
    ('exercicio', 'Exercício (ano)'), ('compromissos', 'Compromissos de plantio da reunião de planejamento'),
]


def por_extenso(data):
    return f'{data.day} de {MESES[data.month]} de {data.year}' if data else BRANCO


def _hora(hora):
    return f'{hora:%H}h{hora:%M}' if hora else BRANCO


def _numerada(titulos):
    return '\n'.join(f'{n}. {t}' for n, t in enumerate(titulos, 1)) or BRANCO


def _quorum_textos(encontro):
    aptos = encontro.total_aptos()
    horas = {PRIMEIRA: encontro.hora, SEGUNDA: encontro.hora_segunda, TERCEIRA: encontro.hora_terceira}
    regras = {PRIMEIRA: f'com a presença de 2/3 (dois terços) dos associados em condições de votar, '
                        f'no mínimo {quorum_minimo(PRIMEIRA, aptos)}',
              SEGUNDA: f'com a presença de metade mais um dos associados em condições de votar, '
                       f'no mínimo {quorum_minimo(SEGUNDA, aptos)}',
              TERCEIRA: f'com a presença de, no mínimo, {quorum_minimo(TERCEIRA, aptos)} '
                        f'({"dez" if quorum_minimo(TERCEIRA, aptos) == 10 else quorum_minimo(TERCEIRA, aptos)}) associados'}
    return '\n'.join(f'{n}ª convocação: às {_hora(horas[n])}, {regras[n]};' if n < TERCEIRA
                     else f'{n}ª convocação: às {_hora(horas[n])}, {regras[n]}.' for n in (PRIMEIRA, SEGUNDA, TERCEIRA))


def _deliberacoes(encontro):
    blocos = []
    for n, item in enumerate(encontro.pauta.all(), 1):
        linhas = [f'Item {n} — {item.titulo}.']
        if item.discussao.strip():
            linhas.append(item.discussao.strip())
        linhas.append(f'Deliberação: {item.deliberacao.strip() or BRANCO}')
        votos = [f'{v} {r}' for v, r in ((item.favor, 'a favor'), (item.contra, 'contra'),
                                          (item.abstencoes, 'abstenção(ões)')) if v is not None]
        if votos:
            linhas[-1] += f' (votos: {", ".join(votos)}.)'
        blocos.append('\n'.join(linhas))
    return '\n\n'.join(blocos) or BRANCO


def _numero(valor):
    """600.00 → 600; 0.50 → 0.5 (Decimal formatado sem zeros à direita)."""
    return format(valor.normalize(), 'f')


def _compromissos(encontro):
    if not encontro.planejamento_id:
        return BRANCO
    linhas = []
    for c in encontro.planejamento.ciclos.exclude(status='cancelado').select_related(
            'cooperado', 'cultura', 'propriedade', 'talhao').order_by('cooperado__nome', 'cultura__nome'):
        quantidade = f', entregar {_numero(c.quantidade_comprometida)} {c.cultura.unidade()}' \
            if c.quantidade_comprometida else ''
        area = f', {_numero(c.area)} ha' if c.area else ''
        linhas.append(f'- {c.cooperado}: {c.cultura}{(" " + c.variedade) if c.variedade else ""}, {c.local()}'
                      f'{area}{quantidade}, plantio previsto {c.plantio_previsto:%d/%m/%Y}.')
    return '\n'.join(linhas) or BRANCO


def contexto(encontro):
    """Os valores dos [[campos]]. O que não foi informado vira um espaço em branco para preencher à mão."""
    cooperativa = Cooperativa.atual()
    fim_mes = cooperativa.fim_exercicio_mes
    exercicio = encontro.data.year - 1 if encontro.data.month <= fim_mes and fim_mes == 12 else encontro.data.year
    valores = {
        'cooperativa': cooperativa.razao_social, 'cnpj': cooperativa.cnpj, 'sede': cooperativa.sede,
        'municipio': cooperativa.municipio, 'tipo': encontro.get_tipo_display(),
        'data': por_extenso(encontro.data), 'dia_semana': DIAS[encontro.data.weekday()],
        'hora': _hora(encontro.hora), 'hora_fim': _hora(encontro.hora_fim), 'local': encontro.local,
        'convocacao': ORDINAIS[encontro.convocacao], 'convocacoes': _quorum_textos(encontro),
        'aptos': str(encontro.total_aptos()), 'quorum': str(encontro.quorum()),
        'presentes': str(encontro.presentes()), 'presidente_mesa': encontro.presidente_mesa,
        'secretario_mesa': encontro.secretario_mesa, 'convocada_por': encontro.convocada_por,
        'edital_data': por_extenso(encontro.edital_em),
        'jornal': f'no jornal {cooperativa.jornal_edital},' if cooperativa.jornal_edital else 'em jornal,',
        'pauta': _numerada([i.titulo for i in encontro.pauta.all()]), 'deliberacoes': _deliberacoes(encontro),
        'exercicio': str(exercicio), 'compromissos': _compromissos(encontro),
    }
    # Campos de texto longo já trazem o próprio espaço em branco; os curtos, se vazios, viram uma linha para escrever.
    longos = ('convocacoes', 'pauta', 'deliberacoes', 'compromissos')
    return {k: v if k in longos else (v.strip() or BRANCO) for k, v in valores.items()}


def preencher(texto, valores):
    """Troca [[campo]] pelo valor; campo desconhecido fica como está (para o erro aparecer na revisão)."""
    return re.sub(r'\[\[(\w+)\]\]', lambda m: valores.get(m.group(1), m.group(0)), texto)


def modelo_de(finalidade, tipo):
    modelo = Modelo.objects.filter(finalidade=finalidade, tipo=tipo, ativo=True).first()
    if modelo is None:
        raise ValidationError(f'Não há modelo de {finalidade} ativo para este tipo de encontro.')
    return modelo


def gerar_edital(encontro):
    valores = contexto(encontro)
    # A pauta do edital e da ata preenche [[exercicio]] etc. também dentro dos itens.
    valores['pauta'] = preencher(valores['pauta'], valores)
    return preencher(modelo_de(Modelo.EDITAL, encontro.tipo).corpo, valores)


def gerar_ata(encontro):
    valores = contexto(encontro)
    valores['pauta'] = preencher(valores['pauta'], valores)
    return preencher(modelo_de(Modelo.ATA, encontro.tipo).corpo, valores)


def criar_encontro(*, usuario, tipo, data, hora=None, local='', titulo='', planejamento=None):
    """Cria o encontro com a pauta padrão e a lista de presença com todos os cooperados ativos."""
    if tipo not in dict(Encontro.TIPOS):
        raise ValidationError('Tipo de encontro inválido.')
    cooperativa = Cooperativa.atual()
    # Quem ocupa o cargo hoje (cadastrado em Equipe, com mandato) vale mais do que o nome digitado nos dados da cooperativa.
    presidente = cargos.nome_do_titular('presidente') or cooperativa.presidente
    secretario = cargos.nome_do_titular('secretario') or cooperativa.secretario
    with transaction.atomic():
        encontro = Encontro.objects.create(
            tipo=tipo, data=data, hora=hora, local=local or cooperativa.sede, titulo=titulo, criado_por=usuario,
            presidente_mesa=presidente, secretario_mesa=secretario,
            convocada_por=f'seu presidente, {presidente}' if presidente else '',
            planejamento=planejamento, aptos=Cooperado.objects.filter(situacao=Cooperado.ATIVO).count() or None)
        modelo = Modelo.objects.filter(finalidade=Modelo.ATA, tipo=tipo, ativo=True).first()
        if modelo:
            for ordem, linha in enumerate((l.strip() for l in modelo.pauta_padrao.splitlines()), 1):
                if linha:
                    ItemPauta.objects.create(encontro=encontro, ordem=ordem, titulo=linha)
        Presenca.objects.bulk_create([
            Presenca(encontro=encontro, cooperado=c, nome=c.nome)
            for c in Cooperado.objects.filter(situacao=Cooperado.ATIVO)])
    return encontro


def registrar_presencas(encontro, ids_presentes, convidados=()):
    """Marca quem está presente (ids de Presenca) e acrescenta convidados pelo nome."""
    ids = {int(i) for i in ids_presentes}
    with transaction.atomic():
        for presenca in encontro.presencas.all():
            marcado = presenca.pk in ids
            if presenca.presente != marcado:
                presenca.presente = marcado
                presenca.save()
        for nome in (n.strip() for n in convidados):
            if nome:
                Presenca.objects.create(encontro=encontro, nome=nome, presente=True)


def avisos_da_convocacao(encontro):
    """Problemas que invalidam ou fragilizam a assembleia (lista de textos; vazia se estiver tudo certo)."""
    avisos = []
    if not encontro.assembleia():
        return avisos
    if encontro.edital_em is None:
        avisos.append('Informe a data do edital: a convocação precisa ser feita com pelo menos '
                      f'{ANTECEDENCIA_EDITAL} dias de antecedência (art. 38 da Lei 5.764/71).')
    elif not encontro.edital_no_prazo():
        avisos.append(f'O edital de {encontro.edital_em:%d/%m/%Y} está fora do prazo: deveria sair até '
                      f'{encontro.prazo_do_edital():%d/%m/%Y} ({ANTECEDENCIA_EDITAL} dias antes). '
                      'Assembleia convocada fora do prazo pode ser anulada.')
    if encontro.aptos is None:
        avisos.append('Número de associados em condições de votar não informado: o quórum está sendo calculado '
                      'pelos cooperados ativos.')
    fim = Cooperativa.atual().fim_exercicio_mes
    if encontro.tipo == Encontro.AGO and fim == 12 and encontro.data.month > 3:
        avisos.append('A assembleia geral ordinária deve ocorrer nos três primeiros meses após o fim do exercício '
                      'social (art. 44 da Lei 5.764/71).')
    return avisos


def convocar_no_portal(encontro, usuario):
    """Publica a convocação no portal dos cooperados (aviso com confirmação de ciência)."""
    if encontro.aviso_id:
        raise ValidationError('Esta convocação já está no portal.')
    if encontro.status not in (Encontro.RASCUNHO, Encontro.CONVOCADA):
        raise ValidationError('Só dá para convocar um encontro que ainda não foi realizado.')
    texto = gerar_edital(encontro)
    with transaction.atomic():
        aviso = Aviso.objects.create(
            tipo='convocacao', titulo=f'Convocação: {encontro}', texto=texto, local=encontro.local,
            evento_em=timezone.make_aware(datetime.combine(encontro.data, encontro.hora or time(0, 0))),
            pede_ciencia=True, publicado_por=usuario)
        encontro.aviso, encontro.status = aviso, Encontro.CONVOCADA
        encontro._change_reason = 'convocação publicada no portal'
        encontro.save()
    return aviso


def encerrar(encontro, usuario):
    """Realizada: gera o texto da ata (se ainda não houver) e passa a aguardar a assinatura."""
    if encontro.assembleia() and not encontro.instalada():
        raise ValidationError(
            f'Não há quórum: {encontro.presentes()} presentes, são necessários {encontro.quorum()} na '
            f'{ORDINAIS[encontro.convocacao]} convocação (art. 40 da Lei 5.764/71). Registre a presença, ou '
            'passe para a convocação seguinte.')
    if not encontro.texto.strip():
        encontro.texto = gerar_ata(encontro)
    encontro.status = Encontro.REALIZADA
    encontro._change_reason = 'realizada'
    encontro.save()
    return encontro


def arquivar_assinada(encontro, usuario, arquivo):
    if not arquivo:
        raise ValidationError('Anexe a foto ou o PDF da ata assinada.')
    if not encontro.texto.strip():
        raise ValidationError('A ata está sem texto.')
    encontro.arquivo, encontro.status = arquivo, Encontro.ASSINADA
    encontro._change_reason = 'ata assinada e arquivada'
    encontro.save()
    return encontro


def reabrir(encontro, usuario, motivo):
    motivo = (motivo or '').strip()
    if not motivo:
        raise ValidationError('Informe o motivo para reabrir a ata assinada.')
    encontro.status = Encontro.REALIZADA
    encontro._change_reason = f'reaberta: {motivo}'[:100]
    encontro.save()
    return encontro
