"""
Regras do financeiro: lançar, baixar, cancelar, parcelar, editar, saldos, resultado, orçamento e fluxo de caixa.

Tudo o que muda um `Movimento` passa por aqui (veja docs/FINANCEIRO_INTEGRIDADE.md). Cada função roda numa transação,
recarrega o lançamento do banco com trava antes de decidir (nunca confia na instância que a tela guardou) e deixa uma
linha no histórico com o autor e o motivo.
"""

import re
import unicodedata
import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.db.models.functions import Coalesce
from django.db.models.fields.files import FieldFile
from django.utils import timezone

from fornecimentos.models import Fornecimento
from fornecimentos.models import Lancamento as LancamentoDoExtrato
from pedidos.perfis import pode

from .models import Apuracao, Categoria, Conta, ItemOrcamento, LinhaExtrato, Movimento

ZERO = Decimal('0')
CENT = Decimal('0.01')

# Campos que a edição conhece. Depois da baixa ou da conciliação só os descritivos mudam (corrigir categoria, data,
# valor ou conta é estornar, ou o procedimento de retificação). A data do pagamento só muda por baixar/estornar.
FINANCEIROS = ('tipo', 'valor', 'categoria', 'data', 'emissao', 'vencimento', 'conta', 'conta_destino', 'autorizacao')
DESCRITIVOS = ('descricao', 'contraparte', 'documento', 'anexo', 'observacoes')
LIVRES_NA_ORIGEM = ('descricao', 'observacoes', 'anexo')
ORIGENS = {'nfe': 'uma NF-e', 'banco': 'o extrato do banco', 'extrato': 'o extrato de um cooperado',
           'capital': 'o capital social', 'frete': 'o frete das entregas (viagem do entregador)',
           'frete_smed': 'o frete da SMED (apuração da transportadora)',
           'ghc_retencao': 'a retenção na fonte informada pelo portal do GHC'}


def _gravar(movimento, motivo, usuario=None, campos=None):
    """Única porta de gravação (a marca `_servico_autorizado` libera o `save()` protegido do modelo)."""
    movimento._change_reason = motivo[:100]
    if usuario is not None and getattr(usuario, 'pk', None):
        movimento._history_user = usuario  # vale também fora de requisição (SEFAZ, rotinas)
    movimento._servico_autorizado = True
    try:
        movimento.save(update_fields=campos)
    finally:
        movimento._servico_autorizado = False
    return movimento


def _mais_meses(data, n):
    """A mesma data n meses depois (dia 31 vira o último dia do mês)."""
    mes = data.month - 1 + n
    ano, mes = data.year + mes // 12, mes % 12 + 1
    dia = data.day
    while True:
        try:
            return date(ano, mes, dia)
        except ValueError:
            dia -= 1


# ─── Situação, trava e versão ────────────────────────────────────────────────

def travar(movimento):
    """O lançamento como está no banco agora, travado até o fim da transação (chamar dentro de `atomic`)."""
    try:
        return Movimento.objects.select_for_update().get(pk=movimento.pk)
    except Movimento.DoesNotExist:
        raise ValidationError('Este lançamento não existe mais.')


def conciliado(movimento):
    """Consulta o banco (não o cache da relação): vale também logo depois de desfazer uma conciliação."""
    return LinhaExtrato.objects.filter(movimento_id=movimento.pk).exists()


def situacao(movimento):
    """'cancelado', 'conciliado', 'pago' ou 'aberto'."""
    if movimento.cancelado:
        return 'cancelado'
    if conciliado(movimento):
        return 'conciliado'
    return 'pago' if movimento.pago() else 'aberto'


def campos_travados(movimento):
    """Campos financeiros que a edição não aceita mais (vazio enquanto o lançamento está em aberto)."""
    if movimento.cancelado or movimento.pago() or movimento.origem:
        return set(FINANCEIROS) | ({'contraparte', 'documento'} if movimento.origem else set())
    return set()


def versao(movimento):
    """Marca da última mudança (id do histórico). A tela leva a marca; se mudou no meio do caminho, a edição é recusada."""
    ultimo = Movimento.history.filter(id=movimento.pk).order_by('-history_id').values_list('history_id', flat=True).first()
    return str(ultimo or '')


_versao_atual = versao


def _nota_do_movimento(movimento):
    try:
        return movimento.nota_fiscal
    except ObjectDoesNotExist:
        return None


def _exigir_origem(movimento, acao, por_origem=None):
    """
    Lançamento que nasceu de outro módulo é corrigido lá. `por_origem` é o módulo dono chamando. Repasse do extrato e
    capital social ainda não têm reversão na origem: nada é travado para eles (docs/FINANCEIRO_INTEGRIDADE.md).
    """
    if not movimento.origem or por_origem == movimento.origem:
        return
    nome = ORIGENS.get(movimento.origem, movimento.origem)
    if acao == 'editar':
        raise ValidationError(f'Este lançamento nasceu de {nome}: só descrição, observações e anexo mudam aqui. '
                              'Corrija na origem.')
    if movimento.origem == 'banco':
        raise ValidationError('Este lançamento nasceu do extrato do banco: desfaça a conciliação em "Extrato do banco".')
    if movimento.origem == 'nfe' and acao == 'cancelar':
        nota = _nota_do_movimento(movimento)
        if nota is not None and nota.status not in ('cancelada', 'denegada', 'inutilizada'):
            raise ValidationError('Este lançamento é de uma NF-e em vigor: cancele a NF-e (ou emita a devolução) em vez '
                                  'de cancelar o lançamento.')


def _afeta_apuracao(movimento):
    """Mesmo critério da apuração das sobras: sem transferências nem categorias patrimoniais."""
    if movimento.tipo == Movimento.TRANSFERENCIA:
        return False
    return not (movimento.categoria_id and movimento.categoria.patrimonial)


def _exigir_exercicio_aberto(movimento, o_que, data=None):
    data = data or movimento.data
    if data and _afeta_apuracao(movimento) and Apuracao.objects.filter(ano=data.year, status=Apuracao.APROVADA).exists():
        raise ValidationError(f'O exercício de {data.year} já foi aprovado pela assembleia: não é possível {o_que}. '
                              'Correções depois do fechamento seguem o procedimento de retificação '
                              '(docs/FINANCEIRO_INTEGRIDADE.md).')


def _exigir_autorizacao(movimento, verificar=False):
    """Financiamento, imóvel e auditoria só com a assembleia que autorizou (art. 36, § 1º, g e i; art. 31, VI)."""
    exigencia = movimento.categoria.autorizacao
    if not exigencia or (movimento.pk and not verificar):
        return
    encontro = movimento.autorizacao
    if encontro is None:
        raise ValidationError(f'"{movimento.categoria}" exige autorização da assembleia geral: informe a assembleia que '
                              'autorizou (art. 36 do Estatuto).')
    from assembleias.models import Encontro
    if not encontro.assembleia() or encontro.status not in (Encontro.REALIZADA, Encontro.ASSINADA):
        raise ValidationError('A autorização precisa de uma assembleia geral já realizada.')
    if exigencia == Categoria.AGE and encontro.tipo != Encontro.AGE:
        raise ValidationError('Alienar ou onerar imóveis é matéria da assembleia geral extraordinária (art. 31, VI), '
                              'com 2/3 dos presentes.')
    if encontro.data > movimento.data:
        raise ValidationError(f'A assembleia de {encontro.data:%d/%m/%Y} é posterior ao lançamento: a autorização vem antes.')


def _validar(movimento, verificar_autorizacao=False):
    if movimento.tipo == Movimento.TRANSFERENCIA:
        if movimento.conta_id is None or movimento.conta_destino_id is None:
            raise ValidationError('Transferência: informe a conta de origem e a de destino.')
        if movimento.conta_id == movimento.conta_destino_id:
            raise ValidationError('A conta de origem e a de destino são a mesma.')
        movimento.categoria = None
    else:
        movimento.conta_destino = None
        if movimento.categoria_id is None:
            raise ValidationError('Escolha a categoria.')
        esperado = Categoria.RECEITA if movimento.tipo == Movimento.RECEITA else Categoria.DESPESA
        if movimento.categoria.tipo != esperado:
            raise ValidationError(f'A categoria "{movimento.categoria}" é de {movimento.categoria.get_tipo_display().lower()}, '
                                  f'não de {"receita" if esperado == Categoria.RECEITA else "despesa"}.')
        _exigir_autorizacao(movimento, verificar_autorizacao)
    if movimento.data_pagamento and movimento.conta_id is None:
        raise ValidationError('Para marcar como pago ou recebido, escolha a conta.')
    if movimento.data_pagamento and movimento.data_pagamento > timezone.localdate():
        raise ValidationError('A data do pagamento não pode ser no futuro.')


def _exigir_valor(valor):
    if valor is None or valor < CENT:
        raise ValidationError('O valor precisa ser de pelo menos R$ 0,01.')
    if valor != valor.quantize(CENT):
        raise ValidationError('O valor deve ter no máximo duas casas decimais.')


def _validar_datas(movimento):
    """O vencimento não vem antes da emissão (regra do MS2). Nenhum caso excepcional foi identificado."""
    if movimento.emissao and movimento.vencimento and movimento.vencimento < movimento.emissao:
        raise ValidationError(f'O vencimento ({movimento.vencimento:%d/%m/%Y}) é anterior à emissão '
                              f'({movimento.emissao:%d/%m/%Y}).')


# ─── Duplicidade ─────────────────────────────────────────────────────────────

class DuplicidadeProvavel(ValidationError):
    """O lançamento parece repetir outro já gravado. `candidatos`: [{'movimento', 'motivos'}]."""

    def __init__(self, candidatos):
        linhas = '; '.join(f'#{c["movimento"].pk} «{c["movimento"].descricao}» ({", ".join(c["motivos"])})'
                           for c in candidatos)
        super().__init__(f'Possível lançamento duplicado: {linhas}. Para lançar mesmo assim é preciso a autorização '
                         'da direção e uma justificativa.')
        self.candidatos = candidatos


def _alfanumerico(texto):
    texto = unicodedata.normalize('NFKD', texto or '').encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z0-9]', '', texto)


def _numero_do_documento(texto):
    return re.sub(r'\D', '', texto or '').lstrip('0')


def encontrar_duplicados(movimento):
    """
    Lançamentos ativos que provavelmente são este mesmo: mesmo tipo, valor, documento (ou só o número dele) e contraparte.
    O vencimento e a emissão NÃO afastam a suspeita (revisão pré-deploy de 01/11/2026): o mesmo documento lançado de novo
    com o vencimento ou a emissão digitados errado continua sendo duplicata. Eles só entram nos motivos, para quem decide
    ver se coincidem ou não. Sem documento ou sem contraparte não há o que comparar. O mesmo grupo de parcelas não conta
    (as parcelas de um título se distinguem pelo vencimento); recorrências sem documento também não. Lançamentos criados
    por outros módulos entram como candidatos. (Sistema de uma só cooperativa: não há "empresa" para comparar.)
    """
    documento, contraparte = _alfanumerico(movimento.documento), _alfanumerico(movimento.contraparte)
    if not documento or not contraparte:
        return []
    numero = _numero_do_documento(movimento.documento)
    candidatos = Movimento.objects.filter(tipo=movimento.tipo, valor=movimento.valor, cancelado=False)
    if movimento.pk:
        candidatos = candidatos.exclude(pk=movimento.pk)
    if movimento.grupo_parcelas:
        candidatos = candidatos.exclude(grupo_parcelas=movimento.grupo_parcelas)
    achados = []
    for c in candidatos.order_by('pk'):
        if _alfanumerico(c.contraparte) != contraparte:
            continue
        if _alfanumerico(c.documento) == documento:
            motivos = ['mesmo documento']
        elif numero and _numero_do_documento(c.documento) == numero:
            motivos = [f'mesmo número de documento ("{c.documento}")']
        else:
            continue
        motivos += ['mesma contraparte', 'mesmo valor']
        a, b = movimento.vence_em(), c.vence_em()
        motivos.append('mesmo vencimento' if a == b else
                       f'vencimento diferente ({_dia(a)} aqui, {_dia(b)} no #{c.pk})')
        if movimento.emissao and c.emissao:
            motivos.append('mesma emissão' if movimento.emissao == c.emissao else
                           f'emissão diferente ({_dia(movimento.emissao)} aqui, {_dia(c.emissao)} no #{c.pk})')
        if c.grupo_parcelas:
            motivos.append('o outro é parcela de um parcelamento')
        if c.origem:
            motivos.append(f'criado por {ORIGENS.get(c.origem, c.origem)}')
        achados.append({'movimento': c, 'motivos': motivos})
    return achados


def _dia(d):
    return f'{d:%d/%m/%Y}' if d else 'sem data'


def _sem_repetir(candidatos):
    """Um candidato por lançamento já gravado (vários itens de um parcelamento podem apontar o mesmo)."""
    vistos, unicos = set(), []
    for c in candidatos:
        if c['movimento'].pk not in vistos:
            vistos.add(c['movimento'].pk)
            unicos.append(c)
    return unicos


def _autorizar_duplicidade(candidatos, usuario, justificativa):
    """Texto a gravar no lançamento ('' se não houve candidato). Sem candidato, a justificativa recebida é ignorada."""
    if not candidatos:
        return ''
    justificativa = (justificativa or '').strip()
    if not justificativa:
        raise DuplicidadeProvavel(candidatos)
    if not pode(usuario, 'financeiro.autorizar'):
        raise ValidationError('Só a direção (autorização financeira) pode lançar mesmo havendo candidato a duplicata. '
                              'Peça a quem tem essa autorização.')
    if not 15 <= len(justificativa) <= 500:
        raise ValidationError('A justificativa precisa explicar o caso concreto, com 15 a 500 caracteres.')
    ids = sorted({c['movimento'].pk for c in candidatos})
    return f'{justificativa}\nCandidatos à duplicidade: ' + ', '.join(f'#{i}' for i in ids)


# ─── Lançar e parcelar ───────────────────────────────────────────────────────

def dividir_em_parcelas(total, n):
    """
    Divide `total` em `n` parcelas em centavos inteiros: todas iguais e o resto da divisão vai para a última. A soma é
    exatamente o total e nenhuma parcela fica abaixo de R$ 0,01.
    """
    _exigir_valor(total)
    centavos = int((total * 100).to_integral_exact())
    if n > centavos:
        raise ValidationError(f'R$ {str(total).replace(".", ",")} não pode ser dividido em {n} parcelas '
                              'de pelo menos R$ 0,01.')
    base, resto = divmod(centavos, n)
    valores = [Decimal(base) / 100] * n
    valores[-1] = Decimal(base + resto) / 100
    return [v.quantize(CENT) for v in valores]


def _parcelas_livres(total, vencimentos):
    """[(vencimento, valor)] em ordem de vencimento (empate: ordem de entrada); soma exata, nenhuma abaixo de R$ 0,01."""
    itens = list(vencimentos)
    if not itens:
        raise ValidationError('Informe ao menos uma parcela.')
    if len(itens) > 120:
        raise ValidationError('O número de parcelas vai de 1 a 120.')
    limpos = []
    for dia, valor in itens:
        valor = Decimal(str(valor))
        if valor < CENT:
            raise ValidationError('Cada parcela precisa ser de pelo menos R$ 0,01.')
        if valor != valor.quantize(CENT):
            raise ValidationError('O valor da parcela deve ter no máximo duas casas decimais.')
        limpos.append((dia, valor))
    soma = sum((v for _, v in limpos), ZERO)
    if soma != total:
        raise ValidationError(f'A soma das parcelas (R$ {str(soma).replace(".", ",")}) não é igual ao valor do lançamento '
                              f'(R$ {str(total).replace(".", ",")}).')
    return sorted(limpos, key=lambda i: i[0])


def lancar(movimento, usuario, *, parcelas=1, a_cada_meses=1, vencimentos=None, justificativa_duplicidade=''):
    """
    Grava o lançamento. `parcelas` > 1 cria parcelas iguais a cada `a_cada_meses` (a primeira no vencimento informado);
    `vencimentos` [(data, valor)] cria parcelas livres (soma = valor do lançamento). Só a primeira pode vir já paga, tudo ou
    nada. Lançamento manual que pareça repetir outro é recusado (`DuplicidadeProvavel`), a menos que quem tem a autorização
    financeira informe a justificativa; a checagem roda dentro da transação. Devolve a lista de lançamentos criados.
    """
    try:
        parcelas, a_cada_meses = int(parcelas), int(a_cada_meses)
    except (TypeError, ValueError):
        raise ValidationError('Parcelas e intervalo precisam ser números inteiros.')
    if parcelas < 1 or parcelas > 120:
        raise ValidationError('O número de parcelas vai de 1 a 120.')
    if a_cada_meses < 1 or a_cada_meses > 12:
        raise ValidationError('O intervalo entre as parcelas vai de 1 a 12 meses.')
    if vencimentos is not None and parcelas != 1 and parcelas != len(list(vencimentos)):
        raise ValidationError('Use vencimentos livres ou parcelas iguais, não os dois.')
    movimento.criado_por = usuario
    _exigir_valor(movimento.valor)
    _validar(movimento)
    _validar_datas(movimento)
    base, grupo = movimento, uuid.uuid4().hex[:12]
    if vencimentos is not None:     # (competência, vencimento, valor): cada parcela cai no mês da própria data
        plano = [(dia, dia, valor) for dia, valor in _parcelas_livres(base.valor, vencimentos)]
    elif parcelas > 1:              # a competência das parcelas iguais segue como sempre (decisão E4)
        plano = [(_mais_meses(base.data, n * a_cada_meses),
                  _mais_meses(base.vencimento, n * a_cada_meses) if base.vencimento else None, valor)
                 for n, valor in enumerate(dividir_em_parcelas(base.valor, parcelas))]
    else:
        plano = None
    with transaction.atomic():
        if plano is None:
            itens = [base]
        else:
            itens = []
            for n, (dia, venc, valor) in enumerate(plano):
                sufixo = f' ({n + 1}/{len(plano)})'
                m = Movimento(tipo=base.tipo, descricao=base.descricao[:250 - len(sufixo)] + sufixo,
                              categoria=base.categoria, valor=valor, data=dia, emissao=base.emissao, vencimento=venc,
                              conta=base.conta, contraparte=base.contraparte, documento=base.documento,
                              observacoes=base.observacoes, autorizacao=base.autorizacao, grupo_parcelas=grupo,
                              criado_por=usuario, data_pagamento=base.data_pagamento if n == 0 else None)
                _validar(m)
                _validar_datas(m)
                itens.append(m)
        for m in itens:
            _exigir_exercicio_aberto(m, 'lançar')
        candidatos = []
        if not base.origem:     # lançamento de outro módulo tem a própria chave de origem (única) e a conciliação
            for m in itens:
                candidatos += encontrar_duplicados(m)
        texto = _autorizar_duplicidade(_sem_repetir(candidatos), usuario, justificativa_duplicidade)
        criados = []
        for m in itens:
            m.justificativa_duplicidade = texto
            criados.append(_gravar(m, 'lançado' if plano is None else 'lançado em parcelas', usuario))
    return criados


def lancar_de_origem(movimento, usuario, motivo, *, validar=True):
    """Porta dos outros módulos (capital social, repasses do extrato): cria o lançamento já com a origem preenchida."""
    movimento.criado_por = usuario
    if validar:
        _validar(movimento)
    _exigir_exercicio_aberto(movimento, 'lançar')
    with transaction.atomic():
        return _gravar(movimento, motivo, usuario)


# ─── Baixar, estornar, cancelar ──────────────────────────────────────────────

def baixar(movimento, usuario, *, data, conta=None):
    """Marca como pago/recebido."""
    with transaction.atomic():
        m = travar(movimento)
        if m.cancelado:
            raise ValidationError('Lançamento cancelado.')
        if m.pago():
            raise ValidationError('Este lançamento já está pago.')
        m.data_pagamento, m.conta = data, conta or m.conta
        _validar(m)
        _gravar(m, f'pago em {data:%d/%m/%Y}', usuario)
    movimento.refresh_from_db()
    return movimento


def estornar(movimento, usuario, motivo, *, por_origem=None):
    """Desfaz a baixa (voltou a ficar em aberto). O histórico guarda a versão paga e o motivo."""
    motivo = (motivo or '').strip()
    with transaction.atomic():
        m = travar(movimento)
        if m.cancelado:
            raise ValidationError('Lançamento cancelado.')
        if not m.pago():
            raise ValidationError('Este lançamento não está pago.')
        _exigir_origem(m, 'estornar', por_origem)
        if conciliado(m):
            raise ValidationError('Este lançamento está conciliado com o extrato do banco. Desfaça a conciliação antes.')
        if not motivo:
            raise ValidationError('Informe o motivo.')
        m.data_pagamento = None
        _gravar(m, f'baixa desfeita: {motivo}', usuario)
    movimento.refresh_from_db()
    return movimento


def cancelar(movimento, usuario, motivo, *, por_origem=None):
    """Cancela um lançamento em aberto. Estado final: nada é apagado e não há como reabrir."""
    motivo = (motivo or '').strip()
    if not motivo:
        raise ValidationError('Informe o motivo do cancelamento.')
    with transaction.atomic():
        m = travar(movimento)
        if m.cancelado:
            raise ValidationError('Lançamento já cancelado.')
        if conciliado(m):
            raise ValidationError('Este lançamento está conciliado com o extrato do banco. Desfaça a conciliação antes.')
        if m.pago():
            raise ValidationError('Este lançamento está pago. Desfaça a baixa (botão "Desfazer baixa") antes de cancelar.')
        _exigir_origem(m, 'cancelar', por_origem)
        _exigir_exercicio_aberto(m, 'cancelar este lançamento')
        m.cancelado, m.motivo_cancelamento = True, motivo[:250]
        _gravar(m, f'cancelado: {motivo}', usuario)
    movimento.refresh_from_db()
    return movimento


# ─── Editar ──────────────────────────────────────────────────────────────────

def _mudou(m, campo, novo):
    atual = getattr(m, campo)
    if campo == 'anexo':
        if novo is None:
            return False
        if novo is False:
            return bool(atual)
        if isinstance(novo, FieldFile):
            return novo.name != atual.name
        return True  # arquivo novo
    if campo in ('categoria', 'conta', 'conta_destino', 'autorizacao'):
        return getattr(m, campo + '_id') != (novo.pk if novo is not None else None)
    if campo == 'valor':
        return Decimal(str(novo)) != atual
    if isinstance(atual, str):
        return (novo or '') != atual
    return novo != atual


def _exigir_grupo_editavel(m):
    """O valor de uma parcela só muda enquanto todo o grupo está em aberto: depois, a soma deixa de fechar com o título."""
    if not m.grupo_parcelas:
        return
    for irmao in Movimento.objects.filter(grupo_parcelas=m.grupo_parcelas).exclude(pk=m.pk):
        if (irmao.cancelado or irmao.pago() or conciliado(irmao) or (
                _afeta_apuracao(irmao) and Apuracao.objects.filter(ano=irmao.data.year, status=Apuracao.APROVADA).exists())):
            raise ValidationError('Esta parcela faz parte de um grupo de parcelas que já tem parcela paga, conciliada, '
                                  'cancelada ou de exercício aprovado: o valor não muda mais (só pelo procedimento de '
                                  'retificação). A data de vencimento pode ser renegociada.')


CAMPOS_DA_DUPLICIDADE = ('tipo', 'valor', 'documento', 'contraparte', 'vencimento', 'emissao', 'data')


def editar(movimento, usuario, dados, *, versao=None, justificativa_duplicidade=''):
    """
    Muda os campos de `dados` ({campo: valor}, só os que a tela envia). Em aberto, tudo que a edição conhece muda. Pago,
    conciliado, cancelado ou nascido de outro módulo: só o que é descritivo. Campo igual ao do banco não conta como mudança
    (nada é gravado). `versao` é a marca que a tela recebeu (`servicos.versao`). Edição que faça o lançamento parecer
    repetir outro (documento, contraparte, valor...) passa pela mesma checagem do lançamento novo.
    """
    for campo in dados:
        if campo == 'data_pagamento':
            raise ValidationError('A data do pagamento não muda por aqui: use "Pagar/Receber" ou "desfazer baixa".')
        if campo not in FINANCEIROS + DESCRITIVOS:
            raise ValidationError(f'O campo "{campo}" não pode ser alterado por aqui.')
    with transaction.atomic():
        m = travar(movimento)
        if m.cancelado:
            raise ValidationError('Lançamento cancelado não se edita.')
        if versao is not None and str(versao) != _versao_atual(m):
            raise ValidationError('Este lançamento foi alterado por outra pessoa depois que você abriu a tela. '
                                  'Recarregue a página e confira antes de salvar.')
        mudancas = {c: v for c, v in dados.items() if _mudou(m, c, v)}
        if not mudancas:
            movimento.refresh_from_db()
            return movimento
        financeiros = [c for c in mudancas if c in FINANCEIROS]
        if m.origem:
            if [c for c in mudancas if c not in LIVRES_NA_ORIGEM]:
                _exigir_origem(m, 'editar')
        elif financeiros and (m.pago() or conciliado(m)):
            raise ValidationError(
                f'{", ".join(financeiros)}: não podem ser alterados depois da baixa ou da conciliação. Desfaça a baixa '
                '(e a conciliação, se houver) para corrigir; o histórico guarda tudo.')
        if 'valor' in mudancas:
            _exigir_grupo_editavel(m)
        antes = Movimento(tipo=m.tipo, categoria_id=m.categoria_id, data=m.data)
        for campo, novo in mudancas.items():
            setattr(m, campo, '' if campo == 'anexo' and novo is False else novo)
        if financeiros:
            _exigir_valor(m.valor)
            _exigir_exercicio_aberto(antes, 'alterar este lançamento')
            _exigir_exercicio_aberto(m, 'alterar este lançamento')
        _validar(m, verificar_autorizacao=any(c in mudancas for c in ('categoria', 'autorizacao', 'data')))
        _validar_datas(m)
        if not m.origem and any(c in mudancas for c in CAMPOS_DA_DUPLICIDADE):
            texto = _autorizar_duplicidade(encontrar_duplicados(m), usuario, justificativa_duplicidade)
            if texto:
                m.justificativa_duplicidade = texto
        _gravar(m, f'editado: {", ".join(mudancas)}', usuario)
    movimento.refresh_from_db()
    return movimento


# ─── Saldos ──────────────────────────────────────────────────────────────────

def saldo_da_conta(conta, ate=None):
    """Saldo inicial + o que entrou − o que saiu (só lançamentos pagos, não cancelados) até a data."""
    ate = ate or timezone.localdate()
    pagos = Movimento.objects.filter(cancelado=False, data_pagamento__isnull=False, data_pagamento__gt=conta.data_saldo,
                                     data_pagamento__lte=ate)
    entradas = pagos.filter(Q(tipo=Movimento.RECEITA, conta=conta) | Q(tipo=Movimento.TRANSFERENCIA, conta_destino=conta))
    saidas = pagos.filter(Q(tipo=Movimento.DESPESA, conta=conta) | Q(tipo=Movimento.TRANSFERENCIA, conta=conta))
    soma = lambda qs: qs.aggregate(t=Sum('valor'))['t'] or ZERO
    return conta.saldo_inicial + soma(entradas) - soma(saidas)


def saldos():
    """[(conta, saldo)] das contas ativas e o total."""
    lista = [(c, saldo_da_conta(c)) for c in Conta.objects.filter(ativa=True)]
    return lista, sum((s for _, s in lista), ZERO)


def em_aberto(tipo, hoje=None, dias=None):
    """Lançamentos de receita ou despesa ainda não pagos (vencidos e a vencer), dentro de `dias` se informado. Vale o vencimento."""
    hoje = hoje or timezone.localdate()
    abertos = (Movimento.objects.filter(tipo=tipo, cancelado=False, data_pagamento__isnull=True)
               .select_related('categoria').annotate(vence=Coalesce('vencimento', 'data')))
    if dias is not None:
        abertos = abertos.filter(vence__lte=hoje + timedelta(days=dias))
    return abertos.order_by('vence', 'pk')


def totais_em_aberto(hoje=None):
    hoje = hoje or timezone.localdate()
    resumo = {}
    for tipo, nome in ((Movimento.DESPESA, 'pagar'), (Movimento.RECEITA, 'receber')):
        abertos = list(em_aberto(tipo, hoje))
        vencidos = [m for m in abertos if m.vence_em() < hoje]
        proximos = [m for m in abertos if hoje <= m.vence_em() <= hoje + timedelta(days=7)]
        resumo[nome] = {'total': sum((m.valor for m in abertos), ZERO), 'n': len(abertos),
                        'vencido': sum((m.valor for m in vencidos), ZERO), 'n_vencidos': len(vencidos),
                        'semana': sum((m.valor for m in proximos), ZERO), 'n_semana': len(proximos)}
    return resumo


# ─── Resultado (DRE gerencial) ───────────────────────────────────────────────

def movimentos_do_resultado(inicio, fim, so_pagos=False):
    movimentos = (Movimento.objects.filter(cancelado=False, data__range=(inicio, fim))
                  .exclude(tipo=Movimento.TRANSFERENCIA).exclude(categoria__patrimonial=True))
    return movimentos.filter(data_pagamento__isnull=False) if so_pagos else movimentos


def resultado(inicio, fim, so_pagos=False):
    """Receitas e despesas por competência, com opção de considerar somente os movimentos baixados."""
    movimentos = movimentos_do_resultado(inicio, fim, so_pagos)
    por_categoria = defaultdict(lambda: ZERO)
    for m in movimentos.select_related('categoria'):
        por_categoria[m.categoria] += m.valor
    grupos = {Categoria.RECEITA: defaultdict(list), Categoria.DESPESA: defaultdict(list)}
    for categoria, valor in sorted(por_categoria.items(), key=lambda i: (i[0].grupo, -i[1])):
        grupos[categoria.tipo][categoria.grupo or 'Sem grupo'].append({'categoria': categoria, 'valor': valor})
    montar = lambda tipo: [{'grupo': g, 'itens': itens, 'total': sum((i['valor'] for i in itens), ZERO)}
                           for g, itens in grupos[tipo].items()]
    receitas, despesas = montar(Categoria.RECEITA), montar(Categoria.DESPESA)
    total_r = sum((g['total'] for g in receitas), ZERO)
    total_d = sum((g['total'] for g in despesas), ZERO)
    return {'receitas': receitas, 'despesas': despesas, 'total_receitas': total_r, 'total_despesas': total_d,
            'resultado': total_r - total_d}


def resultado_por_mes(ano, so_pagos=False):
    """Receitas, despesas e resultado de cada mês do ano."""
    meses = []
    for mes in range(1, 13):
        inicio = date(ano, mes, 1)
        fim = _mais_meses(inicio, 1) - timedelta(days=1)
        r = resultado(inicio, fim, so_pagos)
        meses.append({'mes': mes, 'receitas': r['total_receitas'], 'despesas': r['total_despesas'],
                      'resultado': r['resultado']})
    return meses


def movimentos_do_fluxo(ano):
    return Movimento.objects.filter(cancelado=False, data_pagamento__year=ano).exclude(tipo=Movimento.TRANSFERENCIA)


def fluxo_de_caixa(ano):
    """Entradas e saídas efetivamente pagas em cada mês do ano (regime de caixa) e o saldo acumulado."""
    pagos = movimentos_do_fluxo(ano)
    entradas, saidas = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
    for m in pagos:
        (entradas if m.tipo == Movimento.RECEITA else saidas)[m.data_pagamento.month] += m.valor
    saldo_inicial_ano = sum((saldo_da_conta(c, date(ano - 1, 12, 31)) for c in Conta.objects.filter(ativa=True)), ZERO)
    acumulado, linhas = saldo_inicial_ano, []
    for mes in range(1, 13):
        acumulado += entradas[mes] - saidas[mes]
        linhas.append({'mes': mes, 'entradas': entradas[mes], 'saidas': saidas[mes],
                       'liquido': entradas[mes] - saidas[mes], 'saldo': acumulado})
    return saldo_inicial_ano, linhas


# ─── Orçamento ───────────────────────────────────────────────────────────────

def orcamento(ano):
    """Grade por categoria e mês: orçado × realizado (competência)."""
    orcado = {(i.categoria_id, i.mes): i.valor for i in ItemOrcamento.objects.filter(ano=ano)}
    realizado = defaultdict(lambda: ZERO)
    for m in (Movimento.objects.filter(cancelado=False, data__year=ano).exclude(tipo=Movimento.TRANSFERENCIA)
              .exclude(categoria__patrimonial=True)):
        realizado[(m.categoria_id, m.data.month)] += m.valor
    linhas = []
    for categoria in Categoria.objects.filter(ativa=True):
        meses = [{'mes': mes, 'orcado': orcado.get((categoria.pk, mes), ZERO),
                  'realizado': realizado.get((categoria.pk, mes), ZERO)} for mes in range(1, 13)]
        total_o, total_r = sum((m['orcado'] for m in meses), ZERO), sum((m['realizado'] for m in meses), ZERO)
        if total_o or total_r:
            linhas.append({'categoria': categoria, 'meses': meses, 'orcado': total_o, 'realizado': total_r,
                           'diferenca': total_r - total_o})
    return linhas


def salvar_orcamento(ano, valores):
    """`valores` = {(id da categoria, mês): Decimal}. Zero apaga o item; nada de outro ano é mexido."""
    with transaction.atomic():
        for (categoria_id, mes), valor in valores.items():
            if not 1 <= mes <= 12:
                raise ValidationError('Mês inválido.')
            if valor < 0:
                raise ValidationError('O orçamento não pode ser negativo.')
            if valor == 0:
                ItemOrcamento.objects.filter(ano=ano, categoria_id=categoria_id, mes=mes).delete()
            else:
                ItemOrcamento.objects.update_or_create(ano=ano, categoria_id=categoria_id, mes=mes,
                                                       defaults={'valor': valor})


def copiar_orcamento(de_ano, para_ano):
    """Leva o orçamento de um ano para o seguinte (não sobrescreve o que já existe no destino)."""
    if ItemOrcamento.objects.filter(ano=para_ano).exists():
        raise ValidationError(f'{para_ano} já tem orçamento.')
    itens = list(ItemOrcamento.objects.filter(ano=de_ano))
    if not itens:
        raise ValidationError(f'{de_ano} não tem orçamento para copiar.')
    ItemOrcamento.objects.bulk_create([ItemOrcamento(ano=para_ano, categoria_id=i.categoria_id, mes=i.mes,
                                                     valor=i.valor) for i in itens])
    return len(itens)


# ─── Ligação com o resto do sistema ──────────────────────────────────────────

def repasses_nao_trazidos():
    """Repasses e adiantamentos do extrato dos cooperados que ainda não viraram lançamento no financeiro."""
    trazidos = Movimento.objects.filter(origem='extrato').values_list('origem_id', flat=True)
    return (LancamentoDoExtrato.objects.filter(tipo__in=(LancamentoDoExtrato.REPASSE, LancamentoDoExtrato.ADIANTAMENTO))
            .exclude(pk__in=trazidos).select_related('cooperado').order_by('data'))


def _anos_aprovados():
    return set(Apuracao.objects.filter(status=Apuracao.APROVADA).values_list('ano', flat=True))


def repasses_em_exercicio_encerrado():
    """Repasses ainda não trazidos cuja data cai num exercício já aprovado pela assembleia: não entram sozinhos."""
    return repasses_nao_trazidos().filter(data__year__in=_anos_aprovados())


def trazer_repasses(conta, usuario):
    """
    Cria uma despesa paga (categoria "Repasses aos cooperados") para cada repasse/adiantamento do extrato. O que cai em
    exercício aprovado fica de fora (veja `repasses_em_exercicio_encerrado`): entra pelo procedimento de retificação.
    """
    categoria = Categoria.objects.filter(chave='repasses').first()
    if categoria is None:
        raise ValidationError('A categoria "Repasses aos cooperados" não existe mais. Recrie-a (chave "repasses").')
    n, fechados = 0, _anos_aprovados()
    with transaction.atomic():
        for l in repasses_nao_trazidos():
            if l.data.year in fechados:
                continue
            lancar_de_origem(
                Movimento(tipo=Movimento.DESPESA, descricao=f'{l.get_tipo_display()}: {l.cooperado} — {l.descricao}'[:250],
                          categoria=categoria, valor=l.valor, data=l.data, data_pagamento=l.data, conta=conta,
                          contraparte=l.cooperado.nome, origem='extrato', origem_id=l.pk),
                usuario, 'trazido do extrato do cooperado', validar=False)
            n += 1
    return n


def notas_canceladas_com_lancamento_ativo():
    """
    NF-e cancelada cujo lançamento no financeiro continua ativo (em geral porque o recebimento já tinha sido baixado). Nada é
    desfeito sozinho: a tesouraria estorna a baixa e cancela o lançamento, e só então o caso sai da lista.
    """
    from fiscal.models import Nota
    return (Nota.objects.filter(status=Nota.CANCELADA, movimento__isnull=False, movimento__cancelado=False)
            .select_related('participante', 'movimento').order_by('-cancelada_em', '-pk'))


def taxa_prevista_por_mes(ano):
    """Taxa da COOPEMA dos pedidos aos cooperados ainda em andamento (confirmados, entregues): entra no caixa
    quando a venda é conferida e paga; aqui, por mês da entrega."""
    previsto = defaultdict(lambda: ZERO)
    for f in Fornecimento.objects.filter(status__in=(Fornecimento.CONFIRMADO, Fornecimento.ENTREGUE),
                                         data_entrega__year=ano):
        previsto[f.data_entrega.month] += f.valor_taxa()
    return previsto
