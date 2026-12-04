"""
Visão geral da gestão: o que está parado esperando a equipe (de todas as áreas) e os números do dinheiro.

Só lê: nada aqui grava. Cada pendência diz o que é, quantas são, para onde ir e se é urgente. Quem não tem
acesso a uma área não vê as pendências dela.
"""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Q
from django.urls import reverse
from django.utils import timezone

from assembleias import servicos as assembleias
from atendimento.models import Aviso, Solicitacao
from caderno.models import Ciclo
from cooperados import associados, capital
from cooperados.models import Admissao, Cooperado, Desligamento, DocumentoCooperado, Setor, UnidadeProdutiva
from fornecimentos import servicos as fornecimentos
from financeiro import analise as analise_financeira
from financeiro import servicos as financeiro
from financeiro.models import LinhaExtrato
from fornecimentos.models import Fornecimento, Lancamento, NotaFiscal, RegraLimite
from pedidos import cargos as cargos_do_estatuto
from pedidos import prazo
from pedidos.models import Cliente, Pedido
from pedidos.perfis import pode
from trator import servicos as trator
from trator.models import Equipamento, Servico

ZERO = Decimal('0')
URGENTE, ATENCAO, INFO = 'urgente', 'atencao', 'info'
# Quanto tempo um pedido pode ficar sem resposta do cooperado antes de virar alerta.
DIAS_SEM_RESPOSTA = 2


def _item(texto, n, url, gravidade=ATENCAO):
    return {'texto': texto, 'n': n, 'url': url, 'gravidade': gravidade}


def _plural(n, singular, plural):
    return singular if n == 1 else plural


def _pedidos_aos_cooperados(hoje):
    itens = []
    abertos = Fornecimento.objects.filter(status=Fornecimento.ATRIBUIDO)
    antigos = abertos.filter(criado_em__date__lte=hoje - timedelta(days=DIAS_SEM_RESPOSTA)).count()
    if antigos:
        itens.append(_item(f'pedido{"s" if antigos > 1 else ""} sem resposta do cooperado há '
                           f'{DIAS_SEM_RESPOSTA}+ dias', antigos, reverse('fornecimentos_lista') + '?situacao=atribuido',
                           URGENTE))
    ajustes = Fornecimento.objects.filter(status=Fornecimento.AJUSTE).count()
    if ajustes:
        itens.append(_item(f'ajuste{"s" if ajustes > 1 else ""} pedido{"s" if ajustes > 1 else ""} pelo cooperado, '
                           'esperando você', ajustes, reverse('fornecimentos_lista') + '?situacao=ajuste', URGENTE))
    a_conferir = Fornecimento.objects.filter(status=Fornecimento.ENTREGUE).count()
    if a_conferir:
        itens.append(_item(f'{_plural(a_conferir, "entrega", "entregas")} para conferir', a_conferir,
                           reverse('fornecimentos_lista') + '?situacao=entregue'))
    vencidos = Fornecimento.objects.filter(status=Fornecimento.CONFIRMADO, data_entrega__lt=hoje).count()
    if vencidos:
        itens.append(_item(f'{_plural(vencidos, "entrega confirmada", "entregas confirmadas")} com a data já '
                           'passada, sem registro de entrega', vencidos,
                           reverse('fornecimentos_lista') + '?situacao=confirmado', URGENTE))
    notas = NotaFiscal.objects.filter(status=NotaFiscal.ENVIADA).count()
    if notas:
        itens.append(_item(f'{_plural(notas, "nota fiscal", "notas fiscais")} para conferir', notas,
                           reverse('notas_lista')))
    return itens


def _limites(ano):
    """Unidades (CAF) que passaram do primeiro alerta de algum limite do ano."""
    em_alerta = []
    unidades = list(UnidadeProdutiva.objects.exclude(caf_numero=''))
    for regra in RegraLimite.objects.filter(exercicio=ano).select_related('programa'):
        for unidade in unidades:
            apuracao = fornecimentos.apurar(unidade, regra)
            if apuracao['nivel'] != 'ok':
                em_alerta.append({'unidade': unidade, **apuracao})
    ordem = {'excedido': 0, 'alerta_2': 1, 'alerta_1': 2}
    return sorted(em_alerta, key=lambda a: (ordem[a['nivel']], -a['percentual']))


def _semana_dos_colegios(hoje):
    """Entrega da semana: o prazo dos clientes está para fechar e quem ainda não pediu."""
    info = prazo.info_prazo()
    entrega = info['entrega']
    pedidos = Pedido.objects.filter(data_entrega=entrega, status=Pedido.ATIVO)
    sem_pedido = (Cliente.objects.filter(user__is_active=True, cotas__contrato__inicio__lte=entrega,
                                         cotas__contrato__fim__gte=entrega).exclude(pedidos__in=pedidos).distinct())
    return info, sem_pedido.count()


def _trator(hoje, user):
    itens = []
    novos = Servico.objects.filter(status=Servico.SOLICITADO)
    n = novos.count()
    if n:
        urgentes = novos.filter(prioridade='urgente').count()
        itens.append(_item(f'{_plural(n, "pedido de trator", "pedidos de trator")} para agendar'
                           + (f' ({urgentes} urgente{"s" if urgentes > 1 else ""})' if urgentes else ''), n,
                           reverse('trator'), URGENTE if urgentes else ATENCAO))
    a_conferir = Servico.objects.filter(status__in=Servico.A_CONFERIR).count()
    if a_conferir:
        divergentes = Servico.objects.filter(status=Servico.DIVERGENCIA).count()
        itens.append(_item(f'{_plural(a_conferir, "serviço executado", "serviços executados")} para conferir e cobrar'
                           + (f' ({divergentes} com divergência)' if divergentes else ''), a_conferir,
                           reverse('trator'), URGENTE if divergentes else ATENCAO))
    a_pagar = Servico.objects.filter(cobranca=Servico.A_PARTE).count()
    if a_pagar:
        itens.append(_item(f'{_plural(a_pagar, "serviço", "serviços")} do trator a receber (pagamento à parte)',
                           a_pagar, reverse('servicos_trator') + '?situacao=a_parte'))
    equipamentos = list(Equipamento.objects.filter(ativo=True))
    parados = [e for e in equipamentos if e.manutencao_aberta()]
    if parados:
        itens.append(_item('parado em manutenção: ' + ', '.join(str(e) for e in parados), len(parados),
                           reverse('equipamentos'), URGENTE))
    revisao = [e for e in equipamentos if e.revisao_vencida()]
    if revisao:
        itens.append(_item('revisão vencida: ' + ', '.join(str(e) for e in revisao), len(revisao),
                           reverse('equipamentos')))
    sem_vistoria = [v for v in trator.vistorias_do_dia(hoje) if v['estado'] == 'pendente']
    # Só vale cobrar a vistoria depois das 9h e em dia com serviço agendado: antes disso é cedo demais.
    if sem_vistoria and timezone.localtime().hour >= 9 and Servico.objects.filter(
            status__in=(Servico.AGENDADO, Servico.ANDAMENTO), data_agendada=hoje).exists():
        itens.append(_item('sem vistoria da manhã hoje: ' + ', '.join(str(v['equipamento']) for v in sem_vistoria),
                           len(sem_vistoria), reverse('vistoria')))
    reprovados = [v for v in trator.vistorias_do_dia(hoje) if v['estado'] == 'reprovada']
    if reprovados:
        itens.append(_item('reprovado na vistoria de hoje: ' + ', '.join(str(v['equipamento']) for v in reprovados),
                           len(reprovados), reverse('equipamentos'), URGENTE))
    return itens


def _atendimento(hoje):
    itens = []
    andamento = Solicitacao.objects.filter(status__in=Solicitacao.EM_ANDAMENTO)
    novas = andamento.filter(novidade_equipe=True).count()
    if novas:
        itens.append(_item(f'{_plural(novas, "solicitação", "solicitações")} com mensagem nova de cooperado', novas,
                           reverse('solicitacoes') + '?situacao=novidade'))
    atrasadas = andamento.filter(prazo__lt=hoje).count()
    if atrasadas:
        itens.append(_item(f'{_plural(atrasadas, "solicitação", "solicitações")} com prazo interno vencido', atrasadas,
                           reverse('solicitacoes'), URGENTE))
    sem_responsavel = andamento.filter(responsavel__isnull=True).count()
    if sem_responsavel:
        itens.append(_item(f'{_plural(sem_responsavel, "solicitação", "solicitações")} sem responsável',
                           sem_responsavel, reverse('solicitacoes')))
    return itens


def _cadastro(hoje):
    itens = []
    ativos = [c for c in Cooperado.objects.exclude(situacao=Cooperado.DESLIGADO)
              .prefetch_related('unidades', 'documentos')]
    vencidos = a_vencer = sem_caf = 0
    for c in ativos:
        for pendencia in c.pendencias(hoje):
            if 'vencid' in pendencia:
                vencidos += 1
            elif 'vence em' in pendencia:
                a_vencer += 1
            elif 'CAF não informada' in pendencia or 'sem unidade' in pendencia:
                sem_caf += 1
    if vencidos:
        itens.append(_item(f'{_plural(vencidos, "documento ou CAF vencido", "documentos ou CAFs vencidos")}',
                           vencidos, reverse('cooperados_lista'), URGENTE))
    if a_vencer:
        itens.append(_item(f'{_plural(a_vencer, "documento ou CAF vence", "documentos ou CAFs vencem")} nos próximos '
                           '30 dias', a_vencer, reverse('cooperados_lista')))
    if sem_caf:
        itens.append(_item(f'{_plural(sem_caf, "cooperado", "cooperados")} sem CAF ou sem unidade produtiva '
                           '(o limite do PNAE não é conferido)', sem_caf, reverse('cooperados_lista'), INFO))
    return itens


def _caderno(hoje):
    itens = []
    atrasados = Ciclo.objects.filter(status=Ciclo.PLANEJADO, plantio_previsto__lt=hoje).count()
    if atrasados:
        itens.append(_item(f'{_plural(atrasados, "plantio previsto", "plantios previstos")} que já passou e não foi '
                           'registrado no caderno', atrasados, reverse('caderno')))
    sem_rt = Ciclo.objects.filter(status__in=Ciclo.ATIVOS, responsavel_tecnico__isnull=True).count()
    if sem_rt:
        itens.append(_item(f'{_plural(sem_rt, "ciclo", "ciclos")} sem responsável técnico', sem_rt, reverse('caderno'),
                           INFO))
    return itens


def _financeiro(hoje):
    itens = []
    abertos = financeiro.totais_em_aberto(hoje)
    pagar, receber = abertos['pagar'], abertos['receber']
    if pagar['n_vencidos']:
        itens.append(_item(f'{_plural(pagar["n_vencidos"], "conta a pagar vencida", "contas a pagar vencidas")} '
                           f'(R$ {pagar["vencido"]:.2f})'.replace('.', ','), pagar['n_vencidos'],
                           reverse('lancamentos') + '?situacao=vencidos&tipo=despesa', URGENTE))
    if pagar['n_semana']:
        itens.append(_item(f'{_plural(pagar["n_semana"], "conta vence", "contas vencem")} nos próximos 7 dias '
                           f'(R$ {pagar["semana"]:.2f})'.replace('.', ','), pagar['n_semana'],
                           reverse('lancamentos') + '?situacao=abertos&tipo=despesa'))
    if receber['n_vencidos']:
        itens.append(_item(f'{_plural(receber["n_vencidos"], "valor a receber atrasado", "valores a receber atrasados")} '
                           f'(R$ {receber["vencido"]:.2f})'.replace('.', ','), receber['n_vencidos'],
                           reverse('lancamentos') + '?situacao=vencidos&tipo=receita'))
    conciliar = LinhaExtrato.objects.filter(movimento__isnull=True, ignorada=False).count()
    if conciliar:
        itens.append(_item(f'{_plural(conciliar, "linha do extrato do banco", "linhas do extrato do banco")} '
                           'para conciliar', conciliar, reverse('extrato_banco'), INFO))
    repasses = financeiro.repasses_nao_trazidos().count()
    if repasses:
        itens.append(_item(f'{_plural(repasses, "repasse aos cooperados", "repasses aos cooperados")} fora do financeiro',
                           repasses, reverse('financeiro'), INFO))
    previsao = analise_financeira.projetar(meses=3, hoje=hoje)
    if previsao['negativo']:
        itens.append(_item(f'o caixa deve ficar negativo em {previsao["menor"]["mes"]:%m/%Y}', 1,
                           reverse('projecao'), URGENTE))
    return itens


def _entregas():
    from entregas import servicos as entregas
    from entregas.models import Ocorrencia
    itens = []
    n = entregas.contestacoes_sem_resposta().count()
    if n:
        itens.append(_item(f'{_plural(n, "ocorrência contestada", "ocorrências contestadas")} por escola, sem resposta',
                           n, reverse('entregas_ocorrencias') + '?filtro=contestadas', URGENTE))
    sem = Ocorrencia.objects.filter(ciencia_em__isnull=True).values('cliente').distinct().count()
    if sem:
        itens.append(_item(f'{_plural(sem, "escola com ocorrência", "escolas com ocorrências")} sem ciência (pedido travado)',
                           sem, reverse('entregas_ocorrencias') + '?filtro=pendentes', INFO))
    return itens


def _a_receber(hoje):
    from . import a_receber
    t = a_receber.situacao(hoje)['totais']
    itens = []
    if t['n_nao_faturado_15']:
        itens.append(_item(f'{_plural(t["n_nao_faturado_15"], "entrega sem nota", "entregas sem nota")} há mais de '
                           f'15 dias (R$ {t["nao_faturado_15"]:.2f})'.replace('.', ','), t['n_nao_faturado_15'],
                           reverse('gestao_a_receber'), URGENTE))
    atrasado = t['ate60'] + t['ate90'] + t['mais90']
    if atrasado:
        itens.append(_item(f'NF-e de venda com mais de 30 dias de atraso (R$ {atrasado:.2f})'.replace('.', ','), 1,
                           reverse('gestao_a_receber'), ATENCAO))
    return itens


NOMES_CARGOS = {'presidente': 'Presidente', 'vice_presidente': 'Vice-Presidente', 'tesoureiro': 'Tesoureiro',
                'secretario': 'Secretário'}


def _associados(hoje):
    """Entrada e saída de associados e setores (Estatuto, art. 3º a 15)."""
    itens = []
    destino = reverse('admissoes_lista')
    aguardando = Admissao.objects.filter(status=Admissao.REFERENDADA).count()
    if aguardando:
        itens.append(_item(f'{_plural(aguardando, "admissão aguarda", "admissões aguardam")} aprovação da assembleia',
                           aguardando, destino))
    abertas = Admissao.objects.filter(status=Admissao.PROPOSTA).count()
    if abertas:
        itens.append(_item(f'{_plural(abertas, "proposta de admissão sem", "propostas de admissão sem")} referendo do setor',
                           abertas, destino))
    destino = reverse('desligamentos_lista')
    em_andamento = Desligamento.objects.filter(status=Desligamento.ABERTO)
    if em_andamento.exists():
        itens.append(_item(f'{_plural(em_andamento.count(), "desligamento em andamento", "desligamentos em andamento")}',
                           em_andamento.count(), destino))
    total = associados.total_de_associados()
    if total and total < associados.MINIMO_DE_ASSOCIADOS:
        itens.append(_item(f'{total} associados: o estatuto exige no mínimo {associados.MINIMO_DE_ASSOCIADOS} (art. 3º, § 2º)',
                           1, reverse('cooperados_lista')))
    resumo = capital.resumo(hoje)
    if resumo['n_atrasados']:
        itens.append(_item(f'{_plural(resumo["n_atrasados"], "associado com parcela de capital atrasada", "associados com parcela de capital atrasada")} '
                           f'(R$ {resumo["em_atraso"]:.2f})', resumo['n_atrasados'], reverse('capital_painel')))
    if resumo['abaixo_do_minimo']:
        itens.append(_item('Capital realizado abaixo do mínimo do estatuto (R$ 3.000,00, art. 16)', 1,
                           reverse('capital_painel')))
    devolver = [l for l in resumo['linhas'] if l['cooperado'].situacao == Cooperado.DESLIGADO]
    if devolver:
        itens.append(_item(f'{_plural(len(devolver), "desligado com capital a restituir", "desligados com capital a restituir")}',
                           len(devolver), reverse('capital_painel')))
    if Setor.objects.filter(ativo=True).exists():
        sem_setor = Cooperado.objects.exclude(situacao=Cooperado.DESLIGADO).filter(setor__isnull=True).count()
        if sem_setor:
            itens.append(_item(f'{_plural(sem_setor, "associado sem setor", "associados sem setor")}', sem_setor,
                               reverse('cooperados_lista')))
    return itens


def _governanca(hoje, user):
    """Cargos do estatuto: vagas e mandatos (Conselho de Administração: art. 33 e 34; Conselho Fiscal: art. 42)."""
    itens = []
    # Quem não cuida da equipe é levado às reuniões e assembleias (onde se prepara a eleição).
    destino = reverse('equipe_lista') if pode(user, 'equipe') else reverse('encontros')
    situacao = cargos_do_estatuto.situacao(hoje)
    if situacao['nenhum']:
        return [_item('Nenhuma pessoa cadastrada nos cargos do estatuto (presidente, vice-presidente, tesoureiro, '
                      'secretário e Conselho Fiscal). Cadastre em Cadastros → Equipe.', 1, destino, INFO)]
    if situacao['vagos']:
        itens.append(_item(f'{_plural(len(situacao["vagos"]), "cargo vago", "cargos vagos")} no Conselho de Administração: '
                           + ', '.join(NOMES_CARGOS[c] for c in situacao['vagos']), len(situacao['vagos']),
                           destino))
    if situacao['fiscal_faltam']:
        itens.append(_item(f'{_plural(situacao["fiscal_faltam"], "titular", "titulares")} a menos no Conselho Fiscal '
                           f'(são {cargos_do_estatuto.TITULARES_FISCAL})', situacao['fiscal_faltam'],
                           destino))
    for membro, dias in situacao['mandatos']:
        nome = membro.cooperado.nome if membro.cooperado else membro.user.get_full_name() or membro.user.username
        if dias < 0:
            itens.append(_item(f'mandato de {nome} ({membro.get_perfil_display()}) venceu em '
                               f'{membro.mandato_fim:%d/%m/%Y}: convoque a eleição', 1, destino, URGENTE))
        elif dias <= cargos_do_estatuto.AVISO_MANDATO_DIAS:
            itens.append(_item(f'mandato de {nome} ({membro.get_perfil_display()}) vence em {membro.mandato_fim:%d/%m/%Y}: '
                               'prepare a eleição na assembleia', 1, destino))
    for gravidade, texto in cargos_do_estatuto.conferencia():
        itens.append(_item(texto if gravidade == 'vaga' else ('Impedimento de parentesco: ' if gravidade == 'impedimento'
                                                              else 'Conferir parentesco: ') + texto,
                           1, reverse('conselhos'), URGENTE if gravidade == 'impedimento' else ATENCAO))
    destino_reunioes = reverse('encontros')
    for conselho in assembleias.reunioes_dos_conselhos(hoje):
        if conselho['atrasada']:
            quando = (f'a última foi em {conselho["ultima"]:%d/%m/%Y}' if conselho['ultima'] else 'nenhuma registrada')
            itens.append(_item(f'reunião mensal do {conselho["nome"]} sem registro ({quando})', 1, destino_reunioes))
    for f in assembleias.controle_de_faltas(hoje):
        quem = f['cooperado'].nome
        if f['perde_o_cargo']:
            itens.append(_item(f'{quem} atingiu o limite de faltas sem justificativa ({f["seguidas"]} seguidas, '
                               f'{f["no_ano"]} no ano): perde o cargo (art. 35)', 1, destino_reunioes, URGENTE))
        elif f['seguidas'] >= assembleias.FALTAS_SEGUIDAS - 1 or f['no_ano'] >= assembleias.FALTAS_NO_ANO - 2:
            itens.append(_item(f'{quem} tem {f["seguidas"]} falta(s) seguida(s) e {f["no_ano"]} no ano sem justificativa '
                               '(perde o cargo com 3 seguidas ou 6 no ano)', 1, destino_reunioes))
    return itens


def _livros_e_taxas(hoje):
    """Livros do art. 47, taxas sem assembleia (art. 7º, a) e restituições parceladas vencidas."""
    from assembleias.models import Livro
    from cooperados.models import ParcelaCapital
    from fornecimentos.models import TabelaPreco
    itens = []
    livros = list(Livro.objects.all())
    sem_livro = [nome for tipo, nome in Livro.TIPOS if not any(l.tipo == tipo and l.em_uso() for l in livros)]
    irregulares = [l for l in livros if l.em_uso() and not l.regular()]
    destino = reverse('assembleias_livros')
    if sem_livro:
        itens.append(_item(f'{_plural(len(sem_livro), "livro obrigatório", "livros obrigatórios")} sem registro no sistema '
                           '(art. 47): ' + ', '.join(sem_livro), len(sem_livro), destino, INFO))
    if irregulares:
        itens.append(_item(f'{_plural(len(irregulares), "livro", "livros")} sem termo de abertura ou autenticação: '
                           + ', '.join(str(l) for l in irregulares), len(irregulares), destino))
    for t in TabelaPreco.objects.filter(inicio__lte=hoje, fim__gte=hoje, taxa__gt=0, aprovada_em__isnull=True):
        itens.append(_item(f'a taxa de {t.taxa:g}% da tabela "{t}" não tem a assembleia que a aprovou (art. 7º, a)', 1,
                           reverse('tabelas_lista')))
    vencidas = ParcelaCapital.objects.filter(devolucao=True, pago_em__isnull=True, vencimento__lt=hoje).count()
    if vencidas:
        itens.append(_item(f'{_plural(vencidas, "parcela de restituição de capital vencida", "parcelas de restituição de capital vencidas")}',
                           vencidas, reverse('capital_painel'), URGENTE))
    return itens


def _ghc(hoje):
    from ghc import servicos as ghc
    p = ghc.pendencias(hoje)
    url = reverse('ghc_painel')
    itens = []
    if p['afms']:
        itens.append(_item(f'{_plural(p["afms"], "AFM do GHC", "AFMs do GHC")} para conferir e virar empenho', p['afms'],
                           url, URGENTE))
    if p['abrir_no_portal']:
        n = len(p['abrir_no_portal'])
        itens.append(_item(f'{_plural(n, "AFM nova", "AFMs novas")} no portal do GHC para abrir lá uma vez', n, url,
                           URGENTE))
    if p['tarefas']:
        itens.append(_item(f'{_plural(len(p["tarefas"]), "tarefa", "tarefas")} no Workflow do GHC', len(p['tarefas']),
                           url))
    if p['vencidas']:
        itens.append(_item(f'{_plural(p["vencidas"], "nota vencida", "notas vencidas")} a receber do GHC',
                           p['vencidas'], url, URGENTE))
    if p['com_aviso']:
        itens.append(_item(f'{_plural(p["com_aviso"], "nota do portal", "notas do portal")} do GHC sem ligação com a '
                           'NF-e ou sem baixa', p['com_aviso'], url))
    ultima = p['ultima']
    if ultima is not None and ultima.erro:
        itens.append(_item(f'a última leitura do portal do GHC falhou: {ultima.erro[:120]}', 1, url, URGENTE))
    elif p['sem_leitura'] and ultima is not None:
        itens.append(_item('o portal do GHC não é lido há mais de um dia', 1, url))
    return itens


def _protocolos(hoje):
    from protocolos import servicos as protocolos
    p = protocolos.pendencias(hoje)
    url = reverse('protocolos_painel')
    itens = []
    if p['pendentes_coopema']:
        itens.append(_item(f'{_plural(p["pendentes_coopema"], "processo", "processos")} na prefeitura esperando a COOPEMA',
                           p['pendentes_coopema'], url, URGENTE))
    if p['protocolar']:
        itens.append(_item(f'{_plural(p["protocolar"], "NF-e da SMED", "NF-e da SMED")} sem protocolo na prefeitura há '
                           f'{protocolos.DIAS_PARA_PROTOCOLAR}+ dias', p['protocolar'], url, URGENTE))
    if p['parados']:
        itens.append(_item(f'{_plural(p["parados"], "processo parado", "processos parados")} há '
                           f'{protocolos.DIAS_PARADO}+ dias na prefeitura', p['parados'], url))
    for s in p['certidoes']:
        texto = (f'certidão vence em {s["certidao"].validade:%d/%m}: {s["nome"]}' if s['certidao']
                 else f'sem certidão válida: {s["nome"]}')
        itens.append(_item(texto, 1, reverse('protocolos_certidoes'), ATENCAO if s['certidao'] else URGENTE))
    if p['sem_nota']:
        itens.append(_item(f'{_plural(p["sem_nota"], "processo", "processos")} da prefeitura sem NF-e ligada',
                           p['sem_nota'], url + '?ver=sem_nota', INFO))
    if p['erro_leitura']:
        itens.append(_item(f'a leitura do portal da prefeitura falhou: {p["erro_leitura"][:120]}', 1, url, URGENTE))
    elif p['importacao_velha']:
        itens.append(_item('a lista de processos da prefeitura está desatualizada', 1, url, INFO))
    return itens


def pendencias(user):
    """Grupos [{area, itens}] só com o que há para fazer e que o usuário pode ver. Mais urgente primeiro."""
    hoje = timezone.localdate()
    grupos = []

    def grupo(area, itens):
        if itens:
            grupos.append({'area': area, 'itens': sorted(itens, key=lambda i: i['gravidade'] != URGENTE)})

    if pode(user, 'fornecimentos.ver'):
        grupo('Pedidos aos cooperados', _pedidos_aos_cooperados(hoje))
        alertas = _limites(hoje.year)
        excedidos = [a for a in alertas if a['nivel'] == 'excedido']
        itens = []
        if excedidos:
            itens.append(_item(f'{_plural(len(excedidos), "CAF passou", "CAFs passaram")} do limite de venda do ano',
                               len(excedidos), reverse('cotas'), URGENTE))
        proximos = len(alertas) - len(excedidos)
        if proximos:
            itens.append(_item(f'{_plural(proximos, "CAF perto", "CAFs perto")} do limite de venda', proximos,
                               reverse('cotas')))
        grupo('Limites PNAE / PAA', itens)
    if pode(user, 'pedidos'):
        info, faltam = _semana_dos_colegios(hoje)
        itens = []
        if faltam and info['aberto']:
            itens.append(_item(f'{_plural(faltam, "colégio ainda não pediu", "colégios ainda não pediram")} para a '
                               f'entrega de {info["entrega"]:%d/%m}', faltam, reverse('admin_painel'),
                               ATENCAO))
        grupo('Pedidos dos colégios', itens)
    if pode(user, 'assembleias.ver'):
        grupo('Cargos do estatuto', _governanca(hoje, user) + _livros_e_taxas(hoje))
    if pode(user, 'financeiro.ver'):
        grupo('Financeiro', _financeiro(hoje))
    if pode(user, 'gerencial.financeiro'):
        grupo('Contas a receber', _a_receber(hoje))
    if pode(user, 'entregas.ver'):
        grupo('Entregas do Estado', _entregas())
    if pode(user, 'ghc.ver'):
        grupo('GHC', _ghc(hoje))
    if pode(user, 'protocolos.ver'):
        grupo('Protocolos na prefeitura', _protocolos(hoje))
    if pode(user, 'trator.gerir'):
        grupo('Trator', _trator(hoje, user))
    if pode(user, 'atendimento.ver'):
        grupo('Atendimento', _atendimento(hoje))
    if pode(user, 'cooperados.ver'):
        grupo('Cadastro dos cooperados', _cadastro(hoje))
        grupo('Associados e setores', _associados(hoje))
    if pode(user, 'caderno.ver'):
        grupo('Caderno de campo', _caderno(hoje))
    return grupos


# ─── Números ─────────────────────────────────────────────────────────────────

def _soma(fornecimentos_, campo):
    return sum((getattr(f, campo)() for f in fornecimentos_), ZERO)


def numeros(ano, mes=None):
    """
    Dinheiro do período: vendido (conferido), taxa da COOPEMA, o que é devido aos cooperados, o que está a caminho
    e o que o trator tem a receber. `mes` None = o ano todo.
    """
    conferidos = Fornecimento.objects.filter(status=Fornecimento.CONFERIDO, data_entrega__year=ano)
    if mes:
        conferidos = conferidos.filter(data_entrega__month=mes)
    conferidos = list(conferidos.select_related('programa', 'cooperado', 'produto'))

    por_programa = defaultdict(lambda: {'bruto': ZERO, 'taxa': ZERO, 'liquido': ZERO, 'entregas': 0})
    por_cooperado = defaultdict(lambda: {'bruto': ZERO, 'liquido': ZERO, 'entregas': 0})
    por_produto = defaultdict(lambda: {'bruto': ZERO, 'quantidade': ZERO, 'unidade': ''})
    meses = defaultdict(lambda: {'bruto': ZERO, 'taxa': ZERO})
    for f in conferidos:
        bruto, taxa = f.valor_bruto(), f.valor_taxa()
        p = por_programa[f.programa]
        p['bruto'] += bruto
        p['taxa'] += taxa
        p['liquido'] += bruto - taxa
        p['entregas'] += 1
        c = por_cooperado[f.cooperado]
        c['bruto'] += bruto
        c['liquido'] += bruto - taxa
        c['entregas'] += 1
        pr = por_produto[f.produto]
        pr['bruto'] += bruto
        pr['quantidade'] += f.quantidade()
        pr['unidade'] = f.produto.unidade
        meses[f.data_entrega.month]['bruto'] += bruto
        meses[f.data_entrega.month]['taxa'] += taxa

    bruto = sum((p['bruto'] for p in por_programa.values()), ZERO)
    taxa = sum((p['taxa'] for p in por_programa.values()), ZERO)

    a_caminho = list(Fornecimento.objects.filter(status__in=(Fornecimento.CONFIRMADO, Fornecimento.ENTREGUE),
                                                 data_entrega__year=ano))
    # A repassar: saldo de cada cooperado no extrato (vendas conferidas − repasses, adiantamentos e descontos).
    a_repassar = ZERO
    devedores = []
    for cooperado in Cooperado.objects.exclude(situacao=Cooperado.DESLIGADO):
        resumo = fornecimentos.extrato(cooperado)[1]
        if resumo['a_receber'] > 0:
            a_repassar += resumo['a_receber']
        elif resumo['a_receber'] < 0:
            devedores.append({'cooperado': cooperado, 'saldo': resumo['a_receber']})
    trator_a_receber = sum((s.valor_total() or ZERO for s in Servico.objects.filter(cobranca=Servico.A_PARTE)), ZERO)
    trator_no_extrato = sum((s.valor_total() or ZERO for s in Servico.objects.filter(
        cobranca=Servico.EXTRATO, conferido_em__year=ano, **({'conferido_em__month': mes} if mes else {}))), ZERO)

    return {
        'bruto': bruto, 'taxa': taxa, 'liquido': bruto - taxa, 'entregas': len(conferidos),
        'a_caminho': sum((f.valor_bruto() for f in a_caminho), ZERO), 'n_a_caminho': len(a_caminho),
        'a_repassar': a_repassar, 'devedores': sorted(devedores, key=lambda d: d['saldo']),
        'trator_a_receber': trator_a_receber, 'trator_no_extrato': trator_no_extrato,
        'por_programa': sorted(por_programa.items(), key=lambda i: -i[1]['bruto']),
        'por_cooperado': sorted(por_cooperado.items(), key=lambda i: -i[1]['bruto'])[:10],
        'por_produto': sorted(por_produto.items(), key=lambda i: -i[1]['bruto'])[:10],
        'meses': [{'mes': m, **meses[m]} for m in range(1, 13)] if not mes else [],
    }
