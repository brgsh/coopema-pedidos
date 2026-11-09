"""
Regras dos encontros: criar com pauta e lista de presença, preencher edital e ata, convocar pelo portal e controlar o
que o Estatuto Social exige (quórum de cada órgão, prazo e intervalo das chamadas, 2/3 na assembleia extraordinária,
faltas dos conselheiros, reuniões mensais dos conselhos).
"""

import re
from datetime import datetime, time, timedelta
from decimal import Decimal as D

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from atendimento.models import Aviso
from cooperados.models import Cooperado

from pedidos import cargos, perfis
from pedidos.formatos import reais
from pedidos.models import MembroEquipe

from .models import (ANTECEDENCIA_EDITAL, CONSELHEIROS_ADMINISTRACAO, INTERVALO_CHAMADAS, MINIMO_FISCAL, ORDINAIS,
                     PRIMEIRA, SEGUNDA, TERCEIRA, Cooperativa, Encontro, ItemPauta, Modelo, Presenca, quorum_minimo)

BRANCO = '________________'
MESES = ['', 'janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro',
         'novembro', 'dezembro']
DIAS = ['segunda-feira', 'terça-feira', 'quarta-feira', 'quinta-feira', 'sexta-feira', 'sábado', 'domingo']
CAMPOS = [
    ('cooperativa', 'Denominação da cooperativa'), ('cnpj', 'CNPJ'), ('sede', 'Endereço da sede'),
    ('municipio', 'Município e estado'), ('tipo', 'Tipo do encontro'), ('tipo_maiusculo', 'Tipo do encontro, em maiúsculas'),
    ('natureza', 'Ordinária ou extraordinária (conselhos)'), ('data', 'Data por extenso'),
    ('dia_semana', 'Dia da semana'), ('hora', 'Hora de início'), ('hora_fim', 'Hora de encerramento'),
    ('local', 'Local'), ('convocacao', 'Chamada em que foi instalada (primeira, segunda, terceira)'),
    ('convocacoes', 'As três chamadas com horário e quórum (edital)'),
    ('aptos', 'Associados existentes na data do edital'), ('quorum', 'Quórum exigido'),
    ('presentes', 'Número de presentes'), ('lista_presentes', 'Nomes dos presentes'), ('ausentes', 'Ausentes, com a justificativa'),
    ('membros', 'Número de membros do conselho'),
    ('presidente_mesa', 'Presidente da mesa (relator, no Conselho Fiscal)'), ('secretario_mesa', 'Secretário'),
    ('convocada_por', 'Quem convoca'), ('ca_texto', 'Deliberação do Conselho de Administração que convocou'),
    ('edital_data', 'Data do edital'), ('jornal', 'Publicação do edital em jornal'),
    ('pauta', 'Pauta numerada'), ('deliberacoes', 'Discussão e deliberação de cada item'),
    ('exclusivas_texto', 'Aviso dos 2/3 nas matérias do art. 31 (extraordinária)'),
    ('coordenador_contas', 'Coordenador da prestação de contas'), ('secretario_contas', 'Secretário do coordenador'),
    ('assinam_conselhos', 'Linhas de assinatura dos conselheiros presentes'),
    ('assinam_comissao', 'Linhas de assinatura da comissão de associados'),
    ('assinam_todos', 'Linhas de assinatura de todos os presentes (conselhos)'),
    ('resumo_financeiro', 'Situação financeira (saldos, contas a pagar e receber, extrato)'),
    ('data_resumo', 'Data do resumo financeiro'), ('exercicio', 'Exercício (ano)'),
    ('compromissos', 'Compromissos de plantio da reunião de planejamento'),
    ('preparatorias', 'Reuniões preparatórias por setor (quando houver setores)'),
    ('resultado_exercicio', 'Resultado apurado do exercício, com Fundo de Reserva, FATES e sobras (art. 50)'),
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
    regras = {PRIMEIRA: f'com a presença de 2/3 (dois terços) dos associados, no mínimo {quorum_minimo(PRIMEIRA, aptos)}',
              SEGUNDA: f'com a presença de metade mais um dos associados, no mínimo {quorum_minimo(SEGUNDA, aptos)}',
              TERCEIRA: f'com a presença de, no mínimo, {quorum_minimo(TERCEIRA, aptos)} '
                        f'({"dez" if quorum_minimo(TERCEIRA, aptos) == 10 else quorum_minimo(TERCEIRA, aptos)}) associados'}
    return '\n'.join(f'{n}ª chamada: às {_hora(horas[n])}, {regras[n]};' if n < TERCEIRA
                     else f'{n}ª chamada: às {_hora(horas[n])}, {regras[n]}.' for n in (PRIMEIRA, SEGUNDA, TERCEIRA))


def dois_tercos(presentes):
    """Mínimo de votos favoráveis para os 2/3 dos associados presentes (art. 31, parágrafo único)."""
    return -(-presentes * 2 // 3)


def _resultado_exclusivo(item, presentes):
    """(texto, atingiu) do resultado de uma matéria do art. 31; None se não houver votos registrados."""
    if not item.exclusiva or item.favor is None or not presentes:
        return None
    minimo = dois_tercos(presentes)
    if item.favor >= minimo:
        return (f'Resultado: {item.favor} votos a favor, atingindo os 2/3 dos associados presentes ({minimo} de '
                f'{presentes}) exigidos pelo art. 31, parágrafo único, do Estatuto.'), True
    return (f'Resultado: {item.favor} votos a favor, abaixo dos 2/3 dos associados presentes ({minimo} de {presentes}) '
            'exigidos pelo art. 31, parágrafo único, do Estatuto. DELIBERAÇÃO NÃO APROVADA.'), False


def _deliberacoes(encontro):
    blocos, presentes = [], encontro.presentes()
    for n, item in enumerate(encontro.pauta.all(), 1):
        linhas = [f'Item {n} — {item.titulo}.']
        if item.discussao.strip():
            linhas.append(item.discussao.strip())
        linhas.append(f'Deliberação: {item.deliberacao.strip() or BRANCO}')
        votos = [f'{v} {r}' for v, r in ((item.favor, 'a favor'), (item.contra, 'contra'),
                                          (item.abstencoes, 'abstenção(ões)')) if v is not None]
        if votos:
            linhas[-1] += f' (votos: {", ".join(votos)}.)'
        if item.secreta:
            linhas[-1] += ' Votação secreta.'
        resultado = _resultado_exclusivo(item, presentes)
        if resultado:
            linhas.append(resultado[0])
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


def _texto_exclusivas(encontro):
    if not encontro.pauta.filter(exclusiva=True).exists():
        return ''
    presentes = encontro.presentes()
    return ('Nas matérias de competência exclusiva da assembleia geral extraordinária (art. 31 do Estatuto), a validade '
            f'da deliberação exige os votos de 2/3 dos associados presentes ({dois_tercos(presentes)} de {presentes}).')


def exercicio_da(data):
    """Ano do exercício que a assembleia ordinária examina: o anterior, se for nos primeiros meses do ano."""
    fim_mes = Cooperativa.atual().fim_exercicio_mes
    return data.year - 1 if data.month <= fim_mes and fim_mes == 12 else data.year


def _cargo_de(presenca):
    """O cargo do estatuto (Presidente, Tesoureiro...) de quem tem cadastro de cargo em Equipe, ou ''."""
    membro = getattr(presenca.cooperado, 'cargo', None) if presenca.cooperado_id else None
    return membro.get_perfil_display() if membro and membro.perfil in perfis.CARGOS else ''


def _linhas_de_assinatura(presencas, com_cargo=True):
    linhas = []
    for p in presencas:
        cargo = _cargo_de(p) if com_cargo else ''
        linhas.append(f'_______________________________\n{p.nome}{" — " + cargo if cargo else ""}')
    return '\n'.join(linhas)


def _ausentes(encontro):
    texto = [f'{p.nome} ({"ausência justificada: " + p.justificativa.strip() if p.justificativa.strip() else "sem justificativa"})'
             for p in encontro.presencas.all() if not p.presente and p.cooperado_id]
    return '; '.join(texto) + '.' if texto else 'nenhum.'


def resumo_financeiro(hoje=None):
    """Situação financeira para a reunião dos conselhos: saldos, contas a pagar e a receber, extrato a conciliar."""
    from financeiro import servicos as financeiro
    from financeiro.models import LinhaExtrato
    hoje = hoje or timezone.localdate()
    contas, total = financeiro.saldos()
    if not contas:
        return BRANCO
    abertos = financeiro.totais_em_aberto(hoje)
    pagar, receber = abertos['pagar'], abertos['receber']
    conciliar = LinhaExtrato.objects.filter(movimento__isnull=True, ignorada=False).count()
    detalhe = '; '.join(f'{c}: {reais(saldo)}' for c, saldo in contas)
    return '\n'.join([
        f'- Saldo em caixa e nos bancos: {reais(total)} ({detalhe}).',
        f'- Contas a pagar: {reais(pagar["total"])}, das quais {reais(pagar["vencido"])} vencidas.',
        f'- A receber: {reais(receber["total"])}, dos quais {reais(receber["vencido"])} em atraso.',
        f'- Linhas do extrato bancário ainda não conferidas com a escrituração: {conciliar}.'])


def _texto_resultado(encontro):
    """Sobras ou perdas do exercício examinado, da apuração feita em Financeiro → Sobras e fundos (art. 50)."""
    from financeiro.models import Apuracao
    ano = exercicio_da(encontro.data)
    apuracao = Apuracao.objects.filter(ano=ano).first()
    if apuracao is None:
        return (f'Demonstrativo das sobras ou perdas do exercício de {ano}: {BRANCO}\n'
                '(apure o exercício em Financeiro → Sobras e fundos para preencher sozinho).')
    linhas = [f'Resultado apurado do exercício de {ano}, por natureza das operações (art. 50 do Estatuto):']
    for d in apuracao.detalhe:
        linhas.append(f'- {d["nome"]}: resultado de {reais(D(d["resultado"]))} '
                      f'(receitas {reais(D(d["receitas"]))}, despesas diretas {reais(D(d["diretas"]))}, administrativas '
                      f'rateadas {reais(D(d["rateio"]))}).')
    if apuracao.sobras:
        linhas.append(f'Sobras de {reais(apuracao.sobras)}: Fundo de Reserva {reais(apuracao.reserva)} '
                      f'({apuracao.perc_reserva.normalize():f}%), FATES {reais(apuracao.fates)} ({apuracao.perc_fates.normalize():f}%) e '
                      f'{reais(apuracao.restante)} à disposição da assembleia, a ser distribuído entre os associados '
                      'na proporção do movimento de cada um.')
    if apuracao.perdas:
        linhas.append(f'Perdas de {reais(apuracao.perdas)}: {reais(apuracao.perda_coberta)} cobertas pelo Fundo de Reserva e '
                      f'{reais(apuracao.perda_rateada)} rateadas entre os associados na proporção das operações de cada um.')
    if not apuracao.sobras and not apuracao.perdas:
        linhas.append('Não houve sobras nem perdas.')
    return '\n'.join(linhas)


ANTECEDENCIA_PREPARATORIA = 10  # dias, art. 19
JANELA_PREPARATORIA = 30  # até um mês antes da assembleia


def _texto_preparatorias(encontro):
    """Parágrafo do edital com as reuniões preparatórias dos setores (art. 19); vazio se não houver setores."""
    if not encontro.assembleia():
        return ''
    linhas = [f'- Setor {r.setor}: {por_extenso(r.data)}{f", às {_hora(r.hora)}" if r.hora else ""}'
              f'{f", em {r.local}" if r.local else ""}.' for r in encontro.preparatorias.select_related('setor')]
    if not linhas:
        return ''
    return ('REUNIÕES PREPARATÓRIAS DOS SETORES (sem caráter deliberativo, com a mesma ordem do dia):\n'
            + '\n'.join(linhas) + '\n')


def avisos_das_preparatorias(encontro):
    """Reuniões preparatórias (art. 19): 10 dias de antecedência, até 1 mês antes da assembleia, uma por setor."""
    from cooperados.models import Setor
    avisos = []
    if not encontro.assembleia():
        return avisos
    feitas = {r.setor_id: r for r in encontro.preparatorias.all()}
    for r in feitas.values():
        if encontro.edital_em and (r.data - encontro.edital_em).days < ANTECEDENCIA_PREPARATORIA:
            avisos.append(f'A reunião preparatória do setor {r.setor} ({r.data:%d/%m/%Y}) precisa ser convocada com '
                          f'{ANTECEDENCIA_PREPARATORIA} dias de antecedência (art. 19): o edital é de {encontro.edital_em:%d/%m/%Y}.')
        if r.data >= encontro.data:
            avisos.append(f'A reunião preparatória do setor {r.setor} deve ser antes da assembleia.')
        elif (encontro.data - r.data).days > JANELA_PREPARATORIA:
            avisos.append(f'A reunião preparatória do setor {r.setor} está a mais de um mês da assembleia (art. 19).')
    faltam = Setor.objects.filter(ativo=True).exclude(pk__in=feitas)
    if faltam.exists():
        avisos.append('Sem reunião preparatória marcada para: ' + ', '.join(str(x) for x in faltam)
                      + '. O estatuto prevê reunião preparatória por setor antes da assembleia (art. 19).')
    return avisos


def contexto(encontro):
    """Os valores dos [[campos]]. O que não foi informado vira um espaço em branco para preencher à mão."""
    cooperativa = Cooperativa.atual()
    presentes = list(encontro.presencas.filter(presente=True).select_related('cooperado'))
    exercicio = exercicio_da(encontro.data)
    valores = {
        'cooperativa': cooperativa.razao_social, 'cnpj': cooperativa.cnpj, 'sede': cooperativa.sede,
        'municipio': cooperativa.municipio, 'tipo': encontro.get_tipo_display(),
        'tipo_maiusculo': encontro.get_tipo_display().upper(),
        'natureza': 'extraordinária' if encontro.extraordinaria else 'ordinária',
        'natureza_maiuscula': 'EXTRAORDINÁRIA' if encontro.extraordinaria else 'ORDINÁRIA',
        'data': por_extenso(encontro.data), 'dia_semana': DIAS[encontro.data.weekday()],
        'hora': _hora(encontro.hora), 'hora_fim': _hora(encontro.hora_fim), 'local': encontro.local,
        'convocacao': ORDINAIS[encontro.convocacao], 'convocacoes': _quorum_textos(encontro),
        'aptos': str(encontro.total_aptos()), 'quorum': str(encontro.quorum()),
        'presentes': str(encontro.presentes()), 'presidente_mesa': encontro.presidente_mesa,
        'secretario_mesa': encontro.secretario_mesa, 'convocada_por': encontro.convocada_por,
        'edital_data': por_extenso(encontro.edital_em),
        'jornal': (f'publicado no jornal {cooperativa.jornal_edital},' if cooperativa.jornal_edital
                   else 'publicado em jornal de circulação local,'),
        'ca_texto': (f', após deliberação do Conselho de Administração de {por_extenso(encontro.ca_deliberou_em)}'
                     if encontro.ca_deliberou_em else ''),
        'pauta': _numerada([i.titulo for i in encontro.pauta.all()]), 'deliberacoes': _deliberacoes(encontro),
        'exercicio': str(exercicio), 'compromissos': _compromissos(encontro),
        'coordenador_contas': encontro.coordenador_contas, 'secretario_contas': encontro.secretario_contas,
        'lista_presentes': ', '.join(p.nome for p in presentes) or BRANCO,
        'ausentes': _ausentes(encontro),
        'membros': str(CONSELHEIROS_ADMINISTRACAO if encontro.tipo == Encontro.ADMINISTRACAO else MINIMO_FISCAL),
        'assinam_conselhos': _linhas_de_assinatura(p for p in presentes if _cargo_de(p)) or '_______________________________\n_______________________________',
        'assinam_comissao': '\n'.join(f'_______________________________\n{n.strip()}'
                                      for n in encontro.comissao_ata.splitlines() if n.strip())
                            or '_______________________________\n_______________________________',
        'assinam_todos': _linhas_de_assinatura(presentes) or '_______________________________',
        'resumo_financeiro': resumo_financeiro() if encontro.tipo in Encontro.CONSELHOS else BRANCO,
        'data_resumo': por_extenso(encontro.data),
        'exclusivas_texto': _texto_exclusivas(encontro),
        'preparatorias': _texto_preparatorias(encontro),
        'resultado_exercicio': _texto_resultado(encontro),
    }
    # Campos de texto longo já trazem o próprio espaço em branco; os curtos, se vazios, viram uma linha para escrever.
    longos = ('convocacoes', 'pauta', 'deliberacoes', 'compromissos', 'ausentes', 'assinam_conselhos', 'assinam_comissao',
              'assinam_todos', 'resumo_financeiro', 'ca_texto', 'preparatorias', 'resultado_exercicio', 'exclusivas_texto', 'lista_presentes')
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
    valores = _com_campos_nos_itens(contexto(encontro))
    return preencher(modelo_de(Modelo.EDITAL, encontro.tipo).corpo, valores)


def _com_campos_nos_itens(valores):
    """Os itens da pauta (e as deliberações) também podem ter [[campos]], como o ano do exercício."""
    for chave in ('pauta', 'deliberacoes'):
        valores[chave] = preencher(valores[chave], valores)
    return valores


def gerar_ata(encontro):
    valores = _com_campos_nos_itens(contexto(encontro))
    return preencher(modelo_de(Modelo.ATA, encontro.tipo).corpo, valores)


def _conselheiros(tipo):
    """Associados que ocupam hoje os cargos do órgão: Conselho de Administração ou Conselho Fiscal."""
    perfis_do_orgao = perfis.CARGOS_ADMINISTRACAO if tipo == Encontro.ADMINISTRACAO else (perfis.CONSELHO_FISCAL,)
    return [m.cooperado for m in MembroEquipe.objects.filter(perfil__in=perfis_do_orgao, user__is_active=True,
                                                             cooperado__isnull=False).select_related('cooperado')
            .order_by('perfil', 'mandato_inicio')]


def criar_encontro(*, usuario, tipo, data, hora=None, local='', titulo='', planejamento=None, extraordinaria=False):
    """
    Cria o encontro com a pauta padrão e a lista de presença: os conselheiros nas reuniões dos conselhos; todos os
    associados (menos os desligados) nas demais.
    """
    if tipo not in dict(Encontro.TIPOS):
        raise ValidationError('Tipo de encontro inválido.')
    cooperativa = Cooperativa.atual()
    # Quem ocupa o cargo hoje (cadastrado em Equipe, com mandato) vale mais do que o nome digitado nos dados da cooperativa.
    presidente = cargos.nome_do_titular('presidente') or cooperativa.presidente
    secretario = cargos.nome_do_titular('secretario') or cooperativa.secretario
    fiscal = tipo == Encontro.FISCAL  # o relator é escolhido pelos fiscais na primeira reunião (art. 43, § 1º)
    associados = Cooperado.objects.exclude(situacao=Cooperado.DESLIGADO)
    with transaction.atomic():
        encontro = Encontro.objects.create(
            tipo=tipo, data=data, hora=hora, local=local or cooperativa.sede, titulo=titulo, criado_por=usuario,
            presidente_mesa='' if fiscal else presidente, secretario_mesa='' if fiscal else secretario,
            convocada_por='' if fiscal or not presidente else f'seu presidente, {presidente}',
            planejamento=planejamento, extraordinaria=extraordinaria,
            aptos=associados.count() or None if tipo in Encontro.ASSEMBLEIAS else None)
        modelo = Modelo.objects.filter(finalidade=Modelo.ATA, tipo=tipo, ativo=True).first()
        if modelo:
            for ordem, linha in enumerate((l.strip() for l in modelo.pauta_padrao.splitlines()), 1):
                if linha:
                    titulo = preencher(linha, {'exercicio': str(exercicio_da(data))})
                    ItemPauta.objects.create(encontro=encontro, ordem=ordem, titulo=titulo)
        quem = _conselheiros(tipo) if tipo in Encontro.CONSELHOS else associados
        Presenca.objects.bulk_create([Presenca(encontro=encontro, cooperado=c, nome=c.nome) for c in quem])
    return encontro


def registrar_presencas(encontro, ids_presentes, convidados=(), justificativas=None):
    """Marca quem está presente (ids de Presenca), anota a justificativa de quem faltou e acrescenta convidados."""
    ids = {int(i) for i in ids_presentes}
    if ids-set(encontro.presencas.values_list('pk',flat=True)):
        raise ValidationError('Há presença de outra reunião na seleção. Atualize a lista antes de registrar.')
    justificativas = justificativas or {}
    with transaction.atomic():
        for presenca in encontro.presencas.all():
            marcado = presenca.pk in ids
            justificativa = (justificativas.get(presenca.pk) or '').strip()[:200] if not marcado else ''
            if presenca.presente != marcado or presenca.justificativa != justificativa:
                presenca.presente, presenca.justificativa = marcado, justificativa
                presenca.save()
        for nome in (n.strip() for n in convidados):
            if nome:
                Presenca.objects.create(encontro=encontro, nome=nome, presente=True)


def _horarios(encontro):
    return [h for h in (encontro.hora, encontro.hora_segunda, encontro.hora_terceira) if h is not None]


def intervalo_das_chamadas_ok(encontro):
    """As chamadas têm intervalo mínimo de uma hora entre uma e outra (Estatuto, art. 19, § 4º, c)."""
    base = datetime(2000, 1, 1)
    horarios = [datetime.combine(base, h) for h in _horarios(encontro)]
    return all(b - a >= INTERVALO_CHAMADAS for a, b in zip(horarios, horarios[1:]))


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
    if not intervalo_das_chamadas_ok(encontro):
        avisos.append('As chamadas precisam ter intervalo mínimo de uma hora entre uma e outra (Estatuto, art. 19, § 4º, c).')
    avisos += avisos_das_preparatorias(encontro)
    if encontro.ca_deliberou_em is None:
        avisos.append('A assembleia é convocada pelo Presidente após deliberação do Conselho de Administração (Estatuto, '
                      'art. 18): registre a data dessa deliberação e guarde a ata do conselho.')
    if encontro.aptos is None:
        avisos.append('Número de associados existentes na data do edital não informado: o quórum está sendo calculado '
                      'pelos associados cadastrados hoje (ativos e afastados).')
    fim = Cooperativa.atual().fim_exercicio_mes
    if encontro.tipo == Encontro.AGO and fim == 12 and encontro.data.month > 3:
        avisos.append('A assembleia geral ordinária deve ocorrer nos três primeiros meses após o fim do exercício '
                      'social (art. 29 do Estatuto).')
    return avisos


def avisos_da_ata(encontro):
    """Matérias do art. 31 sem os 2/3 dos presentes e quórum, para revisar antes de assinar a ata."""
    avisos = []
    presentes = encontro.presentes()
    for n, item in enumerate(encontro.pauta.all(), 1):
        resultado = _resultado_exclusivo(item, presentes)
        if resultado and not resultado[1]:
            avisos.append(f'Item {n}: {item.favor} votos a favor não atingem os 2/3 dos presentes '
                          f'({dois_tercos(presentes)} de {presentes}): a deliberação não é válida (art. 31).')
        elif item.exclusiva and item.favor is None and item.deliberacao.strip():
            avisos.append(f'Item {n}: matéria do art. 31; informe os votos a favor para conferir os 2/3 dos presentes.')
    if encontro.exige_quorum() and encontro.presentes() and not encontro.instalada():
        avisos.append(f'Sem quórum: {encontro.presentes()} presentes, são necessários {encontro.quorum()}.')
    return avisos


def convocar_no_portal(encontro, usuario):
    """Publica a convocação no portal dos cooperados (aviso com confirmação de ciência)."""
    if encontro.aviso_id:
        raise ValidationError('Esta convocação já está no portal.')
    if encontro.status not in (Encontro.RASCUNHO, Encontro.CONVOCADA):
        raise ValidationError('Só dá para convocar um encontro que ainda não foi realizado.')
    if encontro.assembleia() and not intervalo_das_chamadas_ok(encontro):
        raise ValidationError('Corrija os horários: as chamadas precisam ter intervalo mínimo de uma hora entre uma e '
                              'outra (Estatuto, art. 19, § 4º, c).')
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
    """Realizada: confere o quórum do órgão, gera o texto da ata (se ainda não houver) e aguarda a assinatura."""
    if encontro.exige_quorum() and not encontro.instalada():
        extra = (' Registre a presença, ou passe para a chamada seguinte.' if encontro.assembleia()
                 else ' Registre a presença dos conselheiros.')
        raise ValidationError(f'Não há quórum: {encontro.presentes()} presentes, são necessários {encontro.quorum()} '
                              f'({encontro.regra_do_quorum()}).{extra}')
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


# ─── Controles do estatuto ───────────────────────────────────────────────────

REUNIAO_MENSAL_DIAS = 35  # os conselhos se reúnem ordinariamente uma vez por mês (art. 35, I e art. 43)
FALTAS_SEGUIDAS = 3       # perde o cargo quem faltar a 3 reuniões ordinárias seguidas...
FALTAS_NO_ANO = 6         # ...ou a 6 intercaladas no ano, sem justificativa (art. 35, parágrafo único)


def controle_de_faltas(hoje=None):
    """Conselheiros de administração com faltas sem justificativa nas reuniões ordinárias: seguidas e no ano."""
    hoje = hoje or timezone.localdate()
    reunioes = list(Encontro.objects.filter(tipo=Encontro.ADMINISTRACAO, extraordinaria=False,
                                            status__in=(Encontro.REALIZADA, Encontro.ASSINADA)).order_by('data', 'pk'))
    presencas = {(p.encontro_id, p.cooperado_id): p for p in Presenca.objects.filter(
        encontro__in=reunioes, cooperado__isnull=False)}
    resultado = []
    for cooperado in _conselheiros(Encontro.ADMINISTRACAO):
        faltas = []
        for r in reunioes:
            p = presencas.get((r.pk, cooperado.pk))
            if p is not None:
                faltas.append((r.data, not p.presente and not p.justificativa.strip()))
        seguidas = 0
        for _, faltou in reversed(faltas):
            if not faltou:
                break
            seguidas += 1
        no_ano = sum(1 for d, faltou in faltas if faltou and d.year == hoje.year)
        if seguidas or no_ano:
            resultado.append({'cooperado': cooperado, 'seguidas': seguidas, 'no_ano': no_ano,
                              'perde_o_cargo': seguidas >= FALTAS_SEGUIDAS or no_ano >= FALTAS_NO_ANO})
    return resultado


def reunioes_dos_conselhos(hoje=None):
    """Última reunião ordinária realizada de cada conselho e há quantos dias foi (None se nunca houve)."""
    hoje = hoje or timezone.localdate()
    situacao = []
    for tipo, nome in ((Encontro.ADMINISTRACAO, 'Conselho de Administração'), (Encontro.FISCAL, 'Conselho Fiscal')):
        ultima = (Encontro.objects.filter(tipo=tipo, extraordinaria=False,
                                          status__in=(Encontro.REALIZADA, Encontro.ASSINADA)).order_by('-data').first())
        situacao.append({'tipo': tipo, 'nome': nome, 'ultima': ultima.data if ultima else None,
                         'dias': (hoje - ultima.data).days if ultima else None,
                         'atrasada': ultima is None or (hoje - ultima.data).days > REUNIAO_MENSAL_DIAS})
    return situacao
