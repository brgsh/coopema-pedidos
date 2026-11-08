"""
Regras da emissão de recibos. As telas só chamam estas funções.

- O modelo vem da REDE (nunca do nome da escola nem da modalidade) e precisa estar publicado: sem modelo, a rede não
  emite. Não existe "modelo padrão" de outra rede.
- Recibo esperado = entrega programada com ao menos um item com quantidade > 0. Entrega cancelada ou zerada não gera
  recibo (e isso não é "falta de recibo assinado").
- Emitir numera, congela os dados (snapshot + hash) e nunca recalcula depois: preço alterado depois não muda recibo emitido.
- Corrigir recibo emitido = anular (com motivo) e emitir de novo, com outro número.
"""

import hashlib
import json
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from . import render
from .models import (DocumentosSemana, Entrega, ItemEntrega, ModeloRecibo, NumeracaoSemana, PrecoRede, Recibo,
                     SequenciaRecibo, VinculoModalidade)

CENTAVO = Decimal('0.01')
VERSAO_DADOS = 1


class SemModelo(ValidationError):
    """A rede não tem modelo publicado para a data (ex.: modelo estadual aguardando o layout oficial)."""


# ─── Modelo ──────────────────────────────────────────────────────────────────

def modelos_vigentes(rede, data, status=ModeloRecibo.PUBLICADO):
    return (ModeloRecibo.objects.filter(rede=rede, status=status)
            .filter(Q(vigencia_inicio__isnull=True) | Q(vigencia_inicio__lte=data))
            .filter(Q(vigencia_fim__isnull=True) | Q(vigencia_fim__gte=data)))


def modelo_para(rede, data):
    """O único modelo publicado da rede vigente na data. Sem modelo ou com dois: erro (nunca usa o de outra rede)."""
    modelos = list(modelos_vigentes(rede, data))
    if not modelos:
        aguardando = ModeloRecibo.objects.filter(rede=rede, status=ModeloRecibo.AGUARDANDO).exists()
        raise SemModelo(f'{rede}: nenhum modelo de recibo publicado para {data:%d/%m/%Y}'
                        + (' (aguardando o modelo oficial da rede).' if aguardando else '.'))
    if len(modelos) > 1:
        raise SemModelo(f'{rede}: mais de um modelo publicado vale em {data:%d/%m/%Y} '
                        f'({", ".join(str(m) for m in modelos)}). Ajuste as vigências.')
    modelo = modelos[0]
    if not modelo.renderizador:
        raise SemModelo(f'{modelo}: publicado sem layout (renderizador). Não emite.')
    return modelo


def publicar_modelo(modelo, usuario):
    """Publica uma versão (a anterior da mesma rede com vigência que cruza deixa de valer: fica inativa)."""
    if not modelo.renderizador:
        raise ValidationError('Modelo sem layout não pode ser publicado (ex.: estadual aguardando o modelo oficial).')
    with transaction.atomic():
        for outro in modelos_vigentes(modelo.rede, modelo.vigencia_inicio or timezone.localdate()).exclude(pk=modelo.pk):
            outro.status = ModeloRecibo.INATIVO
            outro._change_reason = f'substituído por {modelo.codigo} v{modelo.versao}'
            outro.save()
        modelo.status, modelo.publicado_por, modelo.publicado_em = ModeloRecibo.PUBLICADO, usuario, timezone.now()
        modelo._change_reason = 'publicado'
        modelo.save()
    return modelo


# ─── Montagem dos dados ──────────────────────────────────────────────────────

def preco_vigente(rede, produto, data, modalidade=None):
    """Preço da modalidade (se houver) ou o geral da rede. Nunca o de OUTRA modalidade."""
    precos = (PrecoRede.objects.filter(rede=rede, produto=produto, inicio__lte=data)
              .filter(Q(fim__isnull=True) | Q(fim__gte=data)).order_by('-inicio'))
    if modalidade is not None:
        especifico = precos.filter(modalidade=modalidade).first()
        if especifico:
            return especifico
    return precos.filter(modalidade__isnull=True).first()


def catalogo_da_semana(rede, data):
    """Produtos da semana na ordem da planilha: as linhas de produto de todos os recibos da rede nessa data."""
    ordem = {}
    for item in (ItemEntrega.objects.filter(entrega__rede=rede, entrega__data=data, entrega__status=Entrega.PROGRAMADA,
                                            quantidade__gt=0).select_related('produto')):
        ordem[item.produto] = min(ordem.get(item.produto, item.ordem), item.ordem)
    return sorted(ordem, key=lambda p: (ordem[p], p.nome))


def _total(quantidade, preco):
    return (quantidade * preco).quantize(CENTAVO, ROUND_HALF_UP)


def montar(entrega, modelo, catalogo, documentos):
    """(dados do recibo, pendências que bloqueiam, avisos). Só lê."""
    rede, data = entrega.rede, entrega.data
    pendencias, avisos = [], []
    config = (modelo.configuracao if modelo else {}) or {}
    quantidades = {i.produto_id: i.quantidade for i in entrega.itens.all() if i.quantidade > 0}
    unidades_fonte = {i.produto_id: i.unidade_fonte for i in entrega.itens.all() if i.quantidade > 0 and i.unidade_fonte}
    itens, total = [], Decimal('0')
    for produto in catalogo:
        preco = preco_vigente(rede, produto, data, entrega.modalidade)
        qtd = quantidades.get(produto.pk)
        linha = {'produto': produto.nome.upper(), 'unidade': preco.unidade if preco else '',
                 'preco': str(preco.preco) if preco else None,
                 'quantidade': str(qtd) if qtd is not None else None, 'total': None}
        if qtd is not None:
            fonte = unidades_fonte.get(produto.pk)
            if preco is None:
                pendencias.append(f'{produto}: sem preço contratado vigente em {data:%d/%m/%Y} para {entrega.modalidade} '
                                  '(nem preço geral da rede).')
            elif fonte and fonte != preco.unidade.upper() and fonte not in [u.upper() for u in (preco.unidades_aceitas or [])]:
                pendencias.append(f'{produto}: a planilha da SMED está em {fonte} e o preço em {preco.unidade}. '
                                  f'Declare a equivalência no preço (unidades aceitas) ou corrija a unidade.')
            else:
                linha['total'] = str(_total(qtd, preco.preco))
                total += _total(qtd, preco.preco)
        itens.append(linha)
    provas_documentais = []
    doc = documentos.get(entrega.modalidade_id)
    if not doc or not doc.empenhos.strip():
        pendencias.append(f'{entrega.modalidade}: falta o nº do empenho da semana.')
    if not doc or not doc.notas.strip():
        pendencias.append(f'{entrega.modalidade}: falta o nº da NF da semana.')
    else:
        # O mesmo controle cadastral e documental da conferência é refeito aqui.
        # emitir() chama montar() dentro da transação, antes do numerador (F03).
        for c in _conferencia(doc):
            if c['conferida']:
                provas_documentais.append(c['documental']['evidencia'])
            else:
                pendencias.append(f'{entrega.modalidade}: NF {c["numero"]} não conferida ({"; ".join(c["problemas"])}).')
    if entrega.rota_id is None:
        pendencias.append('Sem rota efetiva.')
    if not entrega.modalidade.coluna_recibo:
        pendencias.append(f'A modalidade "{entrega.modalidade}" não tem coluna definida no recibo.')
    if not entrega.escola.ativa:
        pendencias.append('Escola inativa.')
    if modelo and not render.cabe_numa_folha(len(itens), config):
        avisos.append(f'{len(itens)} produtos: as três vias não cabem numa folha (variante de tabela longa). '
                      'Confira a prévia antes de imprimir.')
    dados = {
        'versao_dados': VERSAO_DADOS, 'rede': rede.codigo,
        'comprovacao_documental': provas_documentais,
        'modelo': {'codigo': modelo.codigo, 'versao': modelo.versao, 'renderizador': modelo.renderizador} if modelo else None,
        'cabecalho': config.get('cabecalho', ''), 'numero': None,
        'semana': data.isoformat(), 'data': data.isoformat(),
        'empenhos': doc.empenhos.strip() if doc else '', 'notas': doc.notas.strip() if doc else '',
        'escola': entrega.escola.nome, 'endereco': entrega.escola.endereco,
        'rota': entrega.rota.numero if entrega.rota_id else None,
        'modalidade': entrega.modalidade.nome, 'coluna': entrega.modalidade.coluna_recibo,
        'itens': itens, 'total': str(total.quantize(CENTAVO)), 'observacoes': '',
    }
    return dados, pendencias, avisos


def _conferencia(doc):
    """Conferência das NFs do documento da semana, guardada no próprio objeto (montar roda uma vez por escola)."""
    if getattr(doc, '_conferencia', None) is None:
        from .smed_servicos import conferir_documentos
        doc._conferencia = conferir_documentos(doc)
    return doc._conferencia


def _ordenar(entregas):
    """Ordem do roteiro: posição do vínculo escola–modalidade (a ordem do cadastro da SMED), depois nome."""
    ordem = {}
    for e in entregas:
        vinculo = e.escola.vinculos.filter(modalidade=e.modalidade).first()
        ordem[e.pk] = (vinculo.ordem if vinculo else 10 ** 6, e.escola.nome, e.modalidade.ordem)
    return sorted(entregas, key=lambda e: ordem[e.pk])


def recibos_esperados(rede, data):
    """
    Lista do que se espera emitir na data: [{entrega, dados, pendencias, avisos, recibo (já emitido) ou None}].
    `erro_modelo` vem preenchido quando a rede não tem modelo publicado (nada pode ser emitido).
    """
    try:
        modelo, erro_modelo = modelo_para(rede, data), ''
    except SemModelo as erro:
        modelo, erro_modelo = None, erro.messages[0]
    catalogo = catalogo_da_semana(rede, data)
    documentos = {d.modalidade_id: d for d in DocumentosSemana.objects.filter(rede=rede, data=data)}
    entregas = (Entrega.objects.filter(rede=rede, data=data, status=Entrega.PROGRAMADA, itens__quantidade__gt=0)
                .distinct().select_related('escola', 'modalidade', 'rota').prefetch_related('itens'))
    emitidos = {r.entrega_id: r for r in Recibo.objects.filter(rede=rede, data=data, status=Recibo.EMITIDO)}
    lista = []
    for entrega in _ordenar(list(entregas)):
        dados, pendencias, avisos = montar(entrega, modelo, catalogo, documentos)
        if erro_modelo:
            pendencias.insert(0, erro_modelo)
        lista.append({'entrega': entrega, 'dados': dados, 'pendencias': pendencias, 'avisos': avisos,
                      'recibo': emitidos.get(entrega.pk)})
    return {'modelo': modelo, 'erro_modelo': erro_modelo, 'itens': lista}


def consolidacoes(esperados):
    """Totais por modalidade e por rota efetiva, somados dos itens (não de células). As somas fecham com o total geral."""
    por_modalidade, por_rota, geral = defaultdict(Decimal), defaultdict(Decimal), Decimal('0')
    por_programa_nfe, alertas = defaultdict(Decimal), []
    fisico = defaultdict(Decimal)   # quantidade por produto e unidade (kg e unidade nunca somados juntos)
    for e in esperados:
        valor = Decimal(e['dados']['total'])
        por_modalidade[e['dados']['modalidade']] += valor
        por_rota[e['dados']['rota']] += valor
        geral += valor
        programa = e['entrega'].modalidade.programa_entrega
        if programa is None:
            if e['dados']['modalidade'] not in alertas:
                alertas.append(e['dados']['modalidade'])
        por_programa_nfe[str(programa) if programa else 'sem programa da NF-e'] += valor
        for item in e['dados']['itens']:
            if item['quantidade'] is not None:
                fisico[(item['produto'], item['unidade'])] += Decimal(item['quantidade'])
    if not (sum(por_modalidade.values(), Decimal('0')) == geral == sum(por_rota.values(), Decimal('0'))):
        raise ValidationError('As somas por modalidade e por rota não fecham com o total geral.')
    if sum(por_programa_nfe.values(), Decimal('0')) != geral:
        raise ValidationError('A soma por programa da NF-e não fecha com o total geral.')
    alertas = [f'Modalidade "{m}" sem programa da NF-e: o agrupamento fiscal dela não está definido.' for m in alertas]
    return {'por_modalidade': dict(por_modalidade), 'por_rota': dict(por_rota), 'geral': geral, 'fisico': dict(fisico),
            'por_programa_nfe': dict(por_programa_nfe), 'alertas': alertas}


# ─── Emitir, anular, imprimir ────────────────────────────────────────────────

def _hash(dados):
    return hashlib.sha256(json.dumps(dados, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _vinculos_da_semana(rede, data):
    return list(VinculoModalidade.objects.filter(modalidade__rede=rede)
                .filter(Q(inicio__isnull=True) | Q(inicio__lte=data)).filter(Q(fim__isnull=True) | Q(fim__gte=data))
                .order_by('ordem', 'pk'))


class _Numerador:
    """
    Modo ROTEIRO: na primeira emissão da semana reserva um bloco do tamanho do roteiro (todas as linhas escola–modalidade
    válidas), a partir do próximo número livre; o recibo de cada linha recebe início + posição. Linha sem entrega deixa o
    número vago. Número já usado (reemissão depois de anular) ou linha que não estava no roteiro: próximo livre, depois do
    bloco. Modo SEQUENCIAL: próximo livre, um a um.
    """

    def __init__(self, rede, data, sequencia):
        self.rede, self.sequencia, self.bloco = rede, sequencia, None
        if sequencia.modo == SequenciaRecibo.ROTEIRO:
            self.bloco = NumeracaoSemana.objects.filter(rede=rede, data=data).first()
            if self.bloco is None:
                vinculos = _vinculos_da_semana(rede, data)
                self.bloco = NumeracaoSemana.objects.create(
                    rede=rede, data=data, inicio=sequencia.proximo, quantidade=len(vinculos),
                    posicoes={str(v.pk): i for i, v in enumerate(vinculos)})
                sequencia.proximo += len(vinculos)

    def numero(self, entrega):
        if self.bloco is not None:
            vinculo = entrega.escola.vinculos.filter(modalidade=entrega.modalidade).first()
            posicao = self.bloco.posicoes.get(str(vinculo.pk)) if vinculo else None
            if posicao is not None:
                candidato = self.bloco.inicio + posicao
                if not Recibo.objects.filter(rede=self.rede, numero=candidato).exists():
                    return candidato
        while Recibo.objects.filter(rede=self.rede, numero=self.sequencia.proximo).exists():
            self.sequencia.proximo += 1
        numero = self.sequencia.proximo
        self.sequencia.proximo += 1
        return numero


def emitir(rede, data, usuario, *, entregas=None, aceitar_variante_longa=False):
    """
    Emite os recibos esperados da data (ou só das `entregas` indicadas), na ordem do roteiro, com números seguidos.
    Já emitido fica como está (repetir não duplica). Pendência bloqueia só o recibo dela. Devolve (emitidos, pulados).
    """
    with transaction.atomic():
        sequencia = SequenciaRecibo.objects.select_for_update().filter(rede=rede).first()
        if sequencia is None:
            raise ValidationError(f'{rede}: configure o próximo número de recibo antes de emitir.')
        esperado = recibos_esperados(rede, data)
        if esperado['erro_modelo']:
            raise SemModelo(esperado['erro_modelo'])
        modelo = esperado['modelo']
        # Revalidar dentro da transação antes de reservar. O bloco só nasce
        # ao encontrar o primeiro recibo elegível, preservando o roteiro todo.
        numerador = None
        alvo = {e.pk for e in entregas} if entregas is not None else None
        emitidos, pulados = [], []
        for e in esperado['itens']:
            entrega = e['entrega']
            if alvo is not None and entrega.pk not in alvo:
                continue
            if e['recibo'] is not None:
                pulados.append((entrega, f'já emitido (nº {e["recibo"].numero})'))
                continue
            if e['pendencias']:
                pulados.append((entrega, '; '.join(e['pendencias'])))
                continue
            if e['avisos'] and not aceitar_variante_longa:
                pulados.append((entrega, '; '.join(e['avisos']) + ' Confirme a variante longa para emitir.'))
                continue
            # A versão/hash e o frescor são checados novamente imediatamente
            # antes da reserva, inclusive se a montagem usou cache da semana.
            from .documentos import conferir
            from fiscal.models import Nota
            provas = e['dados'].get('comprovacao_documental', [])
            atuais = [conferir(Nota.objects.get(pk=p['nota_id']), rede) for p in provas]
            if not provas or any(not c['aprovada'] or c['evidencia'] != p for c,p in zip(atuais,provas)):
                pulados.append((entrega,'Prova documental mudou/expirou antes da reserva; equipe fiscal deve conferir novamente.'))
                continue
            if numerador is None:
                numerador = _Numerador(rede, data, sequencia)
            numero = numerador.numero(entrega)
            dados = dict(e['dados'], numero=numero)
            try:
                with transaction.atomic():
                    recibo = Recibo(rede=rede, numero=numero, entrega=entrega, data=data, escola=entrega.escola,
                                    modalidade=entrega.modalidade, modelo=modelo, dados=dados, hash=_hash(dados),
                                    emitido_por=usuario)
                    recibo._change_reason = 'emitido'
                    recibo._history_user = usuario
                    recibo.save()
            except IntegrityError:
                raise ValidationError(f'O número {numero} ou a entrega de {entrega.escola} já tem recibo '
                                      'emitido (outra emissão ao mesmo tempo?). Nada foi emitido; tente de novo.')
            emitidos.append(recibo)
        if emitidos:
            sequencia._change_reason = f'{len(emitidos)} recibo(s) emitido(s) em {data:%d/%m/%Y}'
            sequencia.save()
    return emitidos, pulados


def anular(recibo, usuario, motivo):
    motivo = (motivo or '').strip()
    if len(motivo) < 15:
        raise ValidationError('Explique por que o recibo é anulado (ao menos 15 caracteres).')
    with transaction.atomic():
        atual = Recibo.objects.select_for_update().get(pk=recibo.pk)
        if atual.status != Recibo.EMITIDO:
            raise ValidationError('Este recibo já está anulado.')
        atual.status, atual.anulado_por, atual.anulado_em, atual.motivo_anulacao = (
            Recibo.ANULADO, usuario, timezone.now(), motivo[:250])
        atual._change_reason = f'anulado: {motivo}'[:100]
        atual._history_user = usuario
        atual.save()
    recibo.refresh_from_db()
    return recibo


def pdf_emitidos(recibos):
    """Reimpressão: usa a cópia congelada e o layout da versão do modelo que emitiu. Confere a integridade antes."""
    recibos = list(recibos)
    if not recibos:
        raise ValidationError('Nenhum recibo selecionado.')
    for r in recibos:
        if _hash(r.dados) != r.hash:
            raise ValidationError(f'Recibo {r.numero}: os dados gravados não conferem com o hash. Não imprimo.')
    modelos = {r.modelo_id: r.modelo for r in recibos}
    if len(modelos) > 1:
        raise ValidationError('Os recibos selecionados foram emitidos em modelos diferentes: imprima por modelo.')
    modelo = next(iter(modelos.values()))
    return render.gerar_pdf(modelo.renderizador, [r.dados for r in recibos], modelo.configuracao)


def pdf_previa(rede, data, *, entregas=None, modelo=None):
    """Prévia (marca d'água, sem número) do que seria emitido. `modelo` permite ver um rascunho antes de publicar."""
    esperado = recibos_esperados(rede, data)
    modelo = modelo or esperado['modelo']
    if modelo is None:
        raise SemModelo(esperado['erro_modelo'])
    if modelo.rede_id != rede.pk:
        raise SemModelo('O modelo escolhido é de outra rede.')
    if not modelo.renderizador:
        raise SemModelo(f'{modelo}: sem layout (aguardando o modelo oficial).')
    alvo = {e.pk for e in entregas} if entregas is not None else None
    lista = []
    for e in esperado['itens']:
        if alvo is None or e['entrega'].pk in alvo:
            dados, _, _ = montar(e['entrega'], modelo, catalogo_da_semana(rede, data),
                                 {d.modalidade_id: d for d in DocumentosSemana.objects.filter(rede=rede, data=data)})
            lista.append(dados)
    if not lista:
        raise ValidationError('Nenhum recibo esperado com esses filtros.')
    return render.gerar_pdf(modelo.renderizador, lista, modelo.configuracao, previa=True)


# ─── Ajustes da programação (cancelamentos e reduções da semana) ─────────────

def _exigir_sem_recibo(entrega):
    if entrega.recibos.filter(status=Recibo.EMITIDO).exists():
        raise ValidationError(f'{entrega}: já tem recibo emitido. Anule o recibo antes de alterar a entrega.')


def _motivo(motivo):
    motivo = (motivo or '').strip()
    if len(motivo) < 10:
        raise ValidationError('Informe o motivo e a fonte da alteração (ex.: e-mail da SMED de 24/10).')
    return motivo[:250]


def ajustar_item(item, quantidade, motivo, usuario):
    motivo = _motivo(motivo)
    quantidade = Decimal(str(quantidade))
    if quantidade < 0:
        raise ValidationError('Quantidade negativa.')
    with transaction.atomic():
        _exigir_sem_recibo(item.entrega)
        item.quantidade, item.motivo = quantidade, motivo
        item._change_reason, item._history_user = f'ajuste: {motivo}'[:100], usuario
        item.save()
    return item


def cancelar_entrega(entrega, motivo, usuario):
    motivo = _motivo(motivo)
    with transaction.atomic():
        _exigir_sem_recibo(entrega)
        entrega.status, entrega.motivo = Entrega.CANCELADA, motivo
        entrega._change_reason, entrega._history_user = f'cancelada: {motivo}'[:100], usuario
        entrega.save()
    return entrega


def trocar_rota(entrega, rota, motivo, usuario):
    """Rota efetiva só desta entrega (a rota-padrão da escola não muda)."""
    motivo = _motivo(motivo)
    if rota.rede_id != entrega.rede_id:
        raise ValidationError('A rota é de outra rede.')
    with transaction.atomic():
        _exigir_sem_recibo(entrega)
        entrega.rota, entrega.motivo = rota, motivo
        entrega._change_reason, entrega._history_user = f'rota {rota.numero}: {motivo}'[:100], usuario
        entrega.save()
    return entrega
