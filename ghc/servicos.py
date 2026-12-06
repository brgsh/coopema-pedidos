"""
GHC: sincronizar com o portal, transformar AFM em empenho e dar baixa nas notas pagas.

Regras:
- Do portal só se LÊ. AFM nova (com link em "AFMs") precisa ser aberta uma vez no portal por uma pessoa: o portal
  pede um formulário e marca como "visualizada". Depois disso ela vai para o arquivo e o sistema lê sozinho.
- AFM → empenho: a equipe escolhe a semana de entrega (segunda-feira) e confere o produto de cada item. Produto
  identificado pela regra única de nomes (nunca por "parecido"); a escolha da equipe vale para as próximas AFMs.
  Quantidades do mesmo produto somam. Preço da AFM diferente da tabela de venda gera aviso (não bloqueia).
- NF do portal ↔ NF-e do sistema: pelo número, entre as NF-e de venda autorizadas em produção para os compradores
  do GHC configurados. Valor diferente: liga, avisa e NÃO dá baixa.
- Paga no portal: com conta e responsável configurados, dá baixa na NF-e na data da ordem bancária (ou do
  pagamento) e lança a retenção (IR/CSLL/COFINS/PIS) como saída patrimonial "Tributos retidos na fonte", paga no
  mesmo dia. Assim o caixa fecha com o depósito (valor da nota − retido) e o resultado não muda.
"""
import logging
import re
import threading
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import close_old_connections, transaction
from django.utils import timezone

from . import portal as P
from .models import AFM, Comprovante, Configuracao, ItemAFM, NotaPortal, Sincronizacao

log = logging.getLogger(__name__)
ORIGEM_NOMES = 'ghc'
ORIGEM_RETENCAO = 'ghc_retencao'
CHAVE_RETIDOS = 'tributos_retidos'
CENTAVO = Decimal('0.01')
NOMES_UNIDADE = [(2, 'CRISTO REDENTOR'), (3, 'FEMINA'), (3, 'FÊMINA'), (6, 'BONSUCESSO'), (1, 'CONCEI')]


def _digitos(texto):
    return re.sub(r'\D', '', texto or '')


def unidade_da_afm(dados, config=None):
    """Hospital da AFM: pelo CNPJ do comprador configurado; senão pelo nome no emitente ou no local de entrega."""
    config = config or Configuracao.atual()
    cnpj = _digitos(dados.get('cnpj_emitente'))
    if cnpj:
        for emp in Configuracao.CAMPOS_UNIDADE:
            c = config.comprador_da_unidade(emp)
            if c is not None and _digitos(c.documento) == cnpj:
                return emp
    texto = f'{dados.get("emitente", "")} {dados.get("local_entrega", "")}'.upper()
    for emp, nome in NOMES_UNIDADE:
        if nome in texto:
            return emp
    return None


# ─── Sincronização ───────────────────────────────────────────────────────────

def em_andamento():
    limite = timezone.now() - timedelta(minutes=30)
    return Sincronizacao.objects.filter(situacao=Sincronizacao.ANDAMENTO, inicio__gte=limite).first()


def _gravar_afm(dados, id_portal, config):
    with transaction.atomic():
        afm = AFM.objects.create(
            id_portal=id_portal, numero=dados['numero'][:30], unidade=unidade_da_afm(dados, config),
            emitente=dados['emitente'][:200], cnpj_emitente=dados['cnpj_emitente'][:20], data=dados['data'],
            processo=dados['processo'][:30], contrato=dados['contrato'][:30], vigencia=dados['vigencia'][:40],
            empenho_numero=dados['empenho'][:40], grupo=dados['grupo'][:120], local_entrega=dados['local_entrega'][:250],
            recebimento=dados['recebimento'][:250], prazo_entrega=dados['prazo_entrega'][:120],
            condicoes_pagamento=dados['condicoes_pagamento'][:120], total=dados['total'], texto=dados['texto'])
        for i in dados['itens']:
            ItemAFM.objects.create(afm=afm, item=i['item'], especificacao=i['especificacao'], codigo=i['codigo'][:30],
                                   unidade=i['unidade'][:20], quantidade=i['quantidade'] or 0,
                                   valor_unitario=i['valor_unitario'], valor_total=i['valor_total'],
                                   marca=i['marca'][:120], obs=i['obs'])
    return afm


def _gravar_nota(emp, tipo, n):
    situacao = NotaPortal.PAGA if tipo == P.PAGAS else NotaPortal.A_PAGAR
    nota = NotaPortal.objects.filter(unidade=emp, processo=n['processo'][:30], nota_fiscal=n['nota_fiscal'][:30]).first()
    if nota is None:
        nota = NotaPortal(unidade=emp, processo=n['processo'][:30], nota_fiscal=n['nota_fiscal'][:30])
    elif nota.situacao == NotaPortal.PAGA and situacao == NotaPortal.A_PAGAR:
        return nota, False  # já vista como paga: a lista "a pagar" pode estar atrasada
    novo = nota.pk is None or nota.situacao != situacao
    nota.situacao = situacao
    for campo in ('vencimento', 'pagamento', 'valor_emitido', 'valor_pago', 'valor_retido', 'data_ob'):
        if n.get(campo) is not None:
            setattr(nota, campo, n[campo])
    nota.ob = (n.get('ob') or nota.ob)[:40]
    nota.retencoes = n.get('retencoes') or nota.retencoes
    nota.save()
    return nota, novo


def sincronizar(usuario=None, *, completo=True, sinc=None):
    """
    Lê o portal e grava. `completo=False` (botão "atualizar agora") lê as notas pagas só dos últimos 120 dias.
    Devolve a Sincronizacao. Nunca levanta exceção do portal: o erro fica gravado.
    """
    config = Configuracao.atual()
    sinc = sinc or Sincronizacao.objects.create(pedida_por=usuario)
    resumo = {'afms_novas': 0, 'notas_lidas': 0, 'notas_novas': 0, 'comprovantes': 0, 'erros': []}
    hoje = timezone.localdate()
    try:
        with P.Portal(getattr(settings, 'GHC_CNPJ', ''), getattr(settings, 'GHC_SENHA', ''),
                      pausa=getattr(settings, 'GHC_PAUSA', 1.0)) as portal:
            sinc.afms_no_portal = portal.afms_pendentes()
            for antiga in AFM.objects.filter(data__isnull=True):  # lidas antes de a data ser entendida
                antiga.data = P.data_da_afm(antiga.texto)
                if antiga.data:
                    antiga.save(update_fields=['data'])
            conhecidas = set(AFM.objects.values_list('id_portal', flat=True))
            for a in portal.arquivo_afms():
                if a['id'] in conhecidas:
                    continue
                try:
                    _gravar_afm(portal.afm(a['id']), a['id'], config)
                    resumo['afms_novas'] += 1
                except P.ErroPortal as e:
                    resumo['erros'].append(f'AFM {a["numero"]}: {e}')
            inicio_pagas = config.desde if completo else max(config.desde, hoje - timedelta(days=120))
            for emp in P.UNIDADES:
                for tipo, inicio, fim in ((P.PAGAS, inicio_pagas, hoje),
                                          (P.A_PAGAR, config.desde, hoje + timedelta(days=365))):
                    for n in portal.nfs(emp, tipo, inicio, fim):
                        _, novo = _gravar_nota(emp, tipo, n)
                        resumo['notas_lidas'] += 1
                        resumo['notas_novas'] += int(novo)
            try:
                sinc.tarefas = portal.tarefas()
            except P.ErroPortal as e:
                resumo['erros'].append(f'Workflow: {e}')
            if completo:
                for r in portal.retencoes():
                    if r['ano'] < hoje.year - 1 and Comprovante.objects.filter(unidade=r['emp'], ano=r['ano']).exists():
                        continue  # ano fechado e já lido
                    try:
                        dados = portal.comprovante(r['emp'], r['ano'])
                    except P.ErroPortal as e:
                        resumo['erros'].append(f'Comprovante {r["ano"]}: {e}')
                        continue
                    Comprovante.objects.update_or_create(unidade=r['emp'], ano=r['ano'],
                                                         defaults={'titulo': r['titulo'][:200], 'dados': dados})
                    resumo['comprovantes'] += 1
        resumo.update(conciliar())
        sinc.situacao = Sincronizacao.OK
    except P.ErroPortal as e:
        sinc.situacao, sinc.erro = Sincronizacao.ERRO, str(e)
    except Exception as e:  # nada de derrubar a rotina: fica gravado para a equipe ver
        log.exception('Sincronização com o GHC falhou')
        sinc.situacao, sinc.erro = Sincronizacao.ERRO, f'Erro inesperado: {e}'
    sinc.resumo, sinc.fim = resumo, timezone.now()
    sinc.save()
    return sinc


def sincronizar_em_segundo_plano(usuario):
    """Botão "atualizar agora": responde na hora e lê o portal numa linha de execução à parte."""
    if em_andamento():
        raise ValidationError('Já há uma leitura do portal em andamento. Aguarde alguns minutos.')
    sinc = Sincronizacao.objects.create(pedida_por=usuario)

    def rodar():
        try:
            sincronizar(usuario, completo=False, sinc=sinc)
        finally:
            close_old_connections()

    threading.Thread(target=rodar, daemon=True, name='ghc-sincronizar').start()
    return sinc


# ─── NF do portal ↔ NF-e e baixa ─────────────────────────────────────────────

def _notas_candidatas(config):
    from fiscal.models import PRODUCAO, SAIDA, Nota
    notas = Nota.objects.filter(tipo=SAIDA, ambiente=PRODUCAO, status__in=(Nota.AUTORIZADA, Nota.CANCELADA),
                                numero__isnull=False).select_related('participante', 'movimento')
    compradores = config.compradores()
    if compradores:
        return notas.filter(participante__comprador__in=compradores)
    return notas.filter(participante__comprador__programa__sigla='GHC')


def _ligar(np, config):
    numero = np.numero()
    if numero is None:
        return 'número da NF ilegível no portal'
    achadas = [n for n in _notas_candidatas(config).filter(numero=numero)]
    if not achadas:
        return f'NF-e {numero} não encontrada entre as notas do GHC no sistema'
    if len(achadas) > 1:
        return f'mais de uma NF-e {numero} no sistema (séries diferentes?): ligue à mão'
    np.nota = achadas[0]
    return ''


def _categoria_retidos():
    from financeiro.models import Categoria
    return Categoria.objects.filter(chave=CHAVE_RETIDOS, ativa=True).first()


def _lancamento_da_nota(nota, usuario):
    """O lançamento da NF-e no financeiro; cria agora se a nota do sistema ficou sem ele ao ser autorizada."""
    from fiscal import lancamento
    if nota.movimento_id:
        return nota.movimento
    if nota.importada:
        raise ValidationError(f'A NF-e {nota.numero} é do sistema anterior: não tem lançamento no financeiro '
                              'daqui e não há o que baixar. O recebimento entra pelo extrato do banco.')
    motivo = lancamento.lancar(nota, usuario)
    nota.refresh_from_db(fields=['movimento'])
    if nota.movimento_id is None:
        motivo = motivo or (f'a operação "{nota.regra.nome}" não tem categoria financeira '
                            '(ajuste a regra fiscal da operação)')
        raise ValidationError(f'A NF-e {nota.numero} não tem lançamento no financeiro e não deu para criar: {motivo}.')
    return nota.movimento


def baixar(np, usuario, config=None):
    """Dá baixa na NF-e de uma nota paga no portal e lança a retenção. Levanta ValidationError com o motivo."""
    from financeiro import servicos as financeiro
    from financeiro.models import Movimento
    from fiscal.models import Nota
    config = config or Configuracao.atual()
    if np.situacao != NotaPortal.PAGA:
        raise ValidationError('O GHC ainda não pagou esta nota.')
    if np.nota is None or np.nota.status != Nota.AUTORIZADA:
        raise ValidationError('A nota do portal não está ligada a uma NF-e autorizada.')
    m = _lancamento_da_nota(np.nota, usuario)
    if m.cancelado:
        raise ValidationError('O lançamento da NF-e está cancelado.')
    if config.conta is None:
        raise ValidationError('Escolha na configuração do GHC a conta onde o GHC deposita.')
    data = np.data_ob or np.pagamento
    if data is None:
        raise ValidationError('O portal não informa a data do pagamento.')
    emitido = (np.valor_emitido or Decimal('0')).quantize(CENTAVO)
    if emitido and abs(emitido - m.valor) > CENTAVO:
        raise ValidationError(f'O valor no portal (R$ {emitido}) difere do lançamento da NF-e (R$ {m.valor}).')
    retido = (np.valor_retido or Decimal('0')).quantize(CENTAVO)
    categoria = _categoria_retidos() if retido > 0 else None
    if retido > 0 and categoria is None:
        raise ValidationError('Falta a categoria "Tributos retidos na fonte" no plano de contas.')
    with transaction.atomic():
        if not m.pago():
            financeiro.baixar(m, usuario, data=data, conta=config.conta)
        if retido > 0 and np.retencao_movimento_id is None:
            siglas = ', '.join(f'{k} {v}' for k, v in (np.retencoes or {}).items() if k != '%RET' and v and v != '0')
            r = Movimento(tipo=Movimento.DESPESA, categoria=categoria, valor=retido, data=data, emissao=data,
                          vencimento=data, data_pagamento=data, conta=config.conta,
                          contraparte=(np.nota.participante.nome or 'GHC')[:200],
                          descricao=f'Retenção na fonte do GHC — NF-e {np.nota.numero}'[:250],
                          documento=f'OB {np.ob}'[:60] if np.ob else f'NF-e {np.nota.numero}',
                          observacoes=f'Retido pelo {np.nome_unidade} (processo {np.processo}): {siglas or "sem detalhe"}. '
                                      'Crédito a compensar; não é despesa do exercício.',
                          origem=ORIGEM_RETENCAO, origem_id=np.pk)
            np.retencao_movimento = financeiro.lancar_de_origem(r, usuario, 'retenção na fonte informada pelo GHC')
        np.baixada_em, np.aviso = timezone.now(), ''
        np.save(update_fields=['nota', 'baixada_em', 'aviso', 'retencao_movimento'])
    return np


def conciliar(usuario=None):
    """Liga as notas do portal às NF-e e dá baixa nas pagas (se a configuração permitir). Devolve contagens."""
    config = Configuracao.atual()
    ligadas = baixadas = 0
    automatico = config.baixa_automatica and config.conta_id and config.responsavel_id
    usuario = usuario or config.responsavel
    for np in NotaPortal.objects.filter(baixada_em__isnull=True).select_related('nota__movimento'):
        aviso = ''
        if np.nota_id is None:
            aviso = _ligar(np, config)
            if np.nota_id:
                ligadas += 1
        if np.nota_id and np.situacao == NotaPortal.PAGA and np.nota.importada and np.nota.movimento_id is None:
            np.aviso = ''  # nota do sistema anterior, sem lançamento aqui: não há o que baixar
            np.save(update_fields=['nota', 'aviso'])
            continue
        if np.nota_id and np.situacao == NotaPortal.PAGA:
            if automatico:
                try:
                    baixar(np, usuario, config)
                    baixadas += 1
                    continue
                except ValidationError as e:
                    aviso = ' '.join(e.messages)
            else:
                aviso = 'paga no GHC: falta dar baixa (baixa automática desligada ou sem conta/responsável)'
        if np.nota_id and not aviso and np.valor_emitido is not None \
                and abs(np.valor_emitido - np.nota.valor_total) > CENTAVO:
            aviso = f'valor no portal (R$ {np.valor_emitido}) difere da NF-e (R$ {np.nota.valor_total})'
        np.aviso = aviso[:250]
        np.save(update_fields=['nota', 'aviso'])
    return {'ligadas': ligadas, 'baixadas': baixadas}




# ─── AFM → empenho ───────────────────────────────────────────────────────────

def segunda_de(dia):
    return dia - timedelta(days=dia.weekday())


def semana_sugerida(afm):
    """Segunda-feira da semana de entrega: a data da AFM mais o prazo em dias (se o prazo trouxer um número)."""
    base = afm.data or timezone.localdate()
    m = re.search(r'(\d+)\s*DIA', (afm.prazo_entrega or '').upper())
    if m:
        base += timedelta(days=int(m.group(1)))
    segunda = segunda_de(base)
    return segunda if segunda >= base else segunda + timedelta(days=7)


def conferencia(afm):
    """Para a tela: cada item com o produto identificado (ou sugestões) e o aviso de preço."""
    from fornecimentos.models import PrecoProduto
    from pedidos.nomes_produto import achar
    linhas = []
    for item in afm.itens.all():
        r = achar(ORIGEM_NOMES, item.especificacao)
        aviso = r.aviso or ''
        if r.produto is not None and item.valor_unitario is not None:
            dia = afm.data or timezone.localdate()
            preco = (PrecoProduto.objects.filter(produto=r.produto, tabela__grupo__isnull=True,
                                                 tabela__inicio__lte=dia, tabela__fim__gte=dia)
                     .order_by('-tabela__inicio').first())
            if preco is not None and abs(preco.preco - item.valor_unitario) >= CENTAVO:
                aviso = (aviso + ' ' if aviso else '') + (f'Preço da AFM R$ {item.valor_unitario:.2f} ≠ tabela de venda '
                                                           f'R$ {preco.preco:.2f}.')
        linhas.append({'item': item, 'produto': r.produto, 'como': r.como, 'sugestoes': r.sugestoes, 'aviso': aviso})
    return linhas


def importar(afm, usuario, *, semana, produtos):
    """
    Cria o empenho do comprador do hospital com o cronograma da semana. `produtos` = {item_afm.pk: Produto}
    (os escolhidos na tela; os não informados usam o identificado). Escolha diferente da identificação vira
    correspondência confirmada para as próximas AFMs.
    """
    from fornecimentos.models import Empenho
    from fornecimentos.servicos import salvar_cronograma
    from pedidos.nomes_produto import achar, confirmar
    if afm.situacao != AFM.NOVA:
        raise ValidationError('Esta AFM já foi resolvida.')
    config = Configuracao.atual()
    comprador = config.comprador_da_unidade(afm.unidade)
    if comprador is None:
        raise ValidationError(f'Ligue o {afm.nome_unidade} a um comprador na configuração do GHC.')
    if semana.weekday() != 0:
        raise ValidationError('A semana de entrega é indicada pela segunda-feira.')
    quantidades, faltando = {}, []
    for item in afm.itens.all():
        escolhido = produtos.get(item.pk)
        identificado = achar(ORIGEM_NOMES, item.especificacao).produto
        produto = escolhido or identificado
        if produto is None:
            faltando.append(f'item {item.item}')
            continue
        if escolhido is not None and (identificado is None or identificado.pk != escolhido.pk):
            confirmar(ORIGEM_NOMES, item.especificacao, escolhido, usuario)
        chave = (semana, produto.pk)
        quantidades[chave] = quantidades.get(chave, Decimal('0')) + item.quantidade
    if faltando:
        raise ValidationError('Escolha o produto do ' + ', '.join(faltando) + '.')
    if not quantidades:
        raise ValidationError('A AFM não tem itens.')
    with transaction.atomic():
        empenho = Empenho(comprador=comprador, numero=f'AFM {afm.numero}'[:50], inicio=semana,
                          fim=semana + timedelta(days=6), criado_por=usuario,
                          observacoes='\n'.join(x for x in (
                              f'Importada do portal do GHC ({afm.nome_unidade}).',
                              f'Empenho {afm.empenho_numero}' if afm.empenho_numero else '',
                              f'Contrato {afm.contrato}, vigência {afm.vigencia}' if afm.contrato else '',
                              f'Processo {afm.processo}' if afm.processo else '',
                              f'Local de entrega: {afm.local_entrega}' if afm.local_entrega else '',
                              f'Prazo: {afm.prazo_entrega}' if afm.prazo_entrega else '') if x))
        empenho._history_user = usuario
        empenho.save()
        salvar_cronograma(empenho, {k: v.quantize(CENTAVO) for k, v in quantidades.items()})
        afm.situacao, afm.empenho = AFM.IMPORTADA, empenho
        afm.resolvida_por, afm.resolvida_em = usuario, timezone.now()
        afm._history_user = usuario
        afm.save()
    return empenho


def ignorar(afm, usuario, motivo):
    motivo = ' '.join((motivo or '').split())
    if len(motivo) < 5:
        raise ValidationError('Diga o motivo (ao menos 5 letras).')
    if afm.situacao != AFM.NOVA:
        raise ValidationError('Esta AFM já foi resolvida.')
    afm.situacao, afm.motivo = AFM.IGNORADA, motivo[:250]
    afm.resolvida_por, afm.resolvida_em = usuario, timezone.now()
    afm._history_user = usuario
    afm.save()


def reabrir(afm, usuario):
    if afm.situacao != AFM.IGNORADA:
        raise ValidationError('Só uma AFM ignorada pode voltar para conferência.')
    afm.situacao, afm.motivo, afm.resolvida_por, afm.resolvida_em = AFM.NOVA, '', None, None
    afm._history_user = usuario
    afm.save()


# ─── Pendências (Visão geral e painel) ───────────────────────────────────────

def pendencias(hoje=None):
    hoje = hoje or timezone.localdate()
    ultima = Sincronizacao.objects.exclude(situacao=Sincronizacao.ANDAMENTO).first()
    ok = Sincronizacao.objects.filter(situacao=Sincronizacao.OK).first()
    return {
        'ultima': ultima,
        'nunca_leu': ok is None,
        'sem_leitura': ok is not None and ok.inicio < timezone.now() - timedelta(days=1),
        'afms': AFM.objects.filter(situacao=AFM.NOVA).count(),
        'abrir_no_portal': ultima.novas_no_portal() if ultima else [],
        'tarefas': ultima.tarefas if ultima else [],
        'vencidas': NotaPortal.objects.filter(situacao=NotaPortal.A_PAGAR, vencimento__lt=hoje).count(),
        'com_aviso': NotaPortal.objects.filter(baixada_em__isnull=True).exclude(aviso='').count(),
    }
