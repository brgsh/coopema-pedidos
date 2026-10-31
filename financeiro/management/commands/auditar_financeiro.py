"""
Relatório SOMENTE LEITURA das violações das invariantes do financeiro (docs/FINANCEIRO_INTEGRIDADE.md).

Só faz consultas: não grava, não corrige, não apaga. Rode sobre uma CÓPIA do banco (DJANGO_DB_PATH) ou com a conta de
leitura da produção, nunca para "arrumar" dados: cada achado é decisão da tesouraria.

    python manage.py auditar_financeiro            # texto
    python manage.py auditar_financeiro --json     # JSON no stdout
"""

import json
from decimal import Decimal

from lxml import etree

from django.core.management.base import BaseCommand
from django.utils import timezone

from financeiro.models import Apuracao, LinhaExtrato, Movimento
from financeiro.servicos import encontrar_duplicados

TITULOS = {
    'A01': 'Lançamento pago e cancelado ao mesmo tempo',
    'A02': 'Conciliação inconsistente com a linha do banco',
    'A03': 'Pagamento sem conta, no futuro ou antes do saldo inicial da conta',
    'A04': 'Valor zero, negativo ou com mais de duas casas',
    'A05': 'Transferência sem as duas contas ou com contas iguais',
    'A06': 'Categoria ausente ou de tipo diferente do lançamento',
    'A07': 'Lançamento de origem (extrato, capital, NF-e, banco) divergente do registro de origem',
    'A08': 'Lançamento de exercício aprovado alterado depois da aprovação',
    'A09': 'Valor, tipo, conta, categoria ou data mudados depois de pago',
    'A10': 'Vencimento anterior à emissão',
    'A11': 'Provável lançamento duplicado, sem justificativa autorizada',
    'A12': 'Lançamento de NF-e diferente do XML (vNF, vDup ou vencimento da duplicata)',
}
CAMPOS_A09 = ('tipo', 'valor', 'conta_id', 'conta_destino_id', 'categoria_id', 'data')
CAMPOS_A08 = CAMPOS_A09 + ('cancelado',)


def _achados():
    hoje = timezone.localdate()
    out = []

    def achou(codigo, m, detalhe):
        out.append({'codigo': codigo, 'titulo': TITULOS[codigo], 'lancamento': m.pk if m else None,
                    'descricao': str(m) if m else '', 'detalhe': detalhe})

    movimentos = list(Movimento.objects.select_related('categoria', 'conta', 'conta_destino').order_by('pk'))
    for m in movimentos:
        if m.cancelado and m.data_pagamento:
            achou('A01', m, f'pago em {m.data_pagamento:%d/%m/%Y} e cancelado ("{m.motivo_cancelamento}")')
        if m.pago():
            if m.conta_id is None:
                achou('A03', m, 'pago sem conta')
            else:
                if m.data_pagamento > hoje:
                    achou('A03', m, f'pagamento no futuro ({m.data_pagamento:%d/%m/%Y})')
                if m.data_pagamento <= m.conta.data_saldo and not m.cancelado:
                    achou('A03', m, f'pago em {m.data_pagamento:%d/%m/%Y}, na data do saldo inicial da conta '
                                    f'({m.conta.data_saldo:%d/%m/%Y}) ou antes: não entra no saldo')
        if m.valor is None or m.valor <= 0 or m.valor != m.valor.quantize(m.valor.__class__('0.01')):
            achou('A04', m, f'valor {m.valor}')
        if m.emissao and m.vencimento and m.vencimento < m.emissao:
            achou('A10', m, f'vence em {m.vencimento:%d/%m/%Y}, emitido em {m.emissao:%d/%m/%Y}')
        if not m.cancelado and not m.justificativa_duplicidade:
            for c in encontrar_duplicados(m):
                if c['movimento'].pk < m.pk:
                    achou('A11', m, f'parece repetir #{c["movimento"].pk} «{c["movimento"].descricao}» '
                                    f'({", ".join(c["motivos"])})')
        if m.tipo == Movimento.TRANSFERENCIA:
            if m.conta_id is None or m.conta_destino_id is None or m.conta_id == m.conta_destino_id:
                achou('A05', m, f'origem {m.conta_id}, destino {m.conta_destino_id}')
        elif m.categoria_id is None:
            achou('A06', m, 'sem categoria')
        elif m.categoria.tipo != ('receita' if m.tipo == Movimento.RECEITA else 'despesa'):
            achou('A06', m, f'{m.get_tipo_display()} na categoria "{m.categoria}" ({m.categoria.tipo})')

    for linha in LinhaExtrato.objects.filter(movimento__isnull=False).select_related('movimento', 'conta'):
        m = linha.movimento
        if not m.pago():
            achou('A02', m, f'linha {linha.pk} do banco ligada a lançamento não pago')
            continue
        if m.cancelado:
            achou('A02', m, f'linha {linha.pk} do banco ligada a lançamento cancelado')
        if m.conta_id != linha.conta_id:
            achou('A02', m, f'conta do lançamento ({m.conta_id}) ≠ conta da linha {linha.pk} ({linha.conta_id})')
        if m.data_pagamento != linha.data:
            achou('A02', m, f'pago em {m.data_pagamento:%d/%m/%Y}, linha {linha.pk} em {linha.data:%d/%m/%Y}')
        if abs(linha.valor) != m.valor:
            achou('A02', m, f'valor {m.valor} ≠ linha {linha.pk} ({abs(linha.valor)})')
        if (linha.valor > 0) != (m.tipo == Movimento.RECEITA):
            achou('A02', m, f'sentido diferente da linha {linha.pk}')

    _origens(movimentos, achou)
    _historico(movimentos, achou)
    return out, len(movimentos)


def _origens(movimentos, achou):
    from cooperados.models import LancamentoCapital
    from fiscal.models import Nota
    from fornecimentos.models import Lancamento

    for m in movimentos:
        if not m.origem or m.origem_id is None:
            continue
        ativo = not m.cancelado
        if m.origem == 'extrato':
            l = Lancamento.objects.filter(pk=m.origem_id).first()
            if l is None:
                achou('A07', m, f'repasse {m.origem_id} do extrato do cooperado não existe')
            elif l.valor != m.valor:
                achou('A07', m, f'valor {m.valor} ≠ repasse {l.pk} do cooperado ({l.valor})')
            elif not (m.pago() and ativo):
                achou('A07', m, f'repasse {l.pk} continua registrado no extrato do cooperado, mas o lançamento no caixa '
                                f'está {"cancelado" if m.cancelado else "não pago"}')
        elif m.origem == 'capital':
            l = LancamentoCapital.objects.filter(pk=m.origem_id).first()
            if l is None or l.movimento_id != m.pk:
                achou('A07', m, f'lançamento de capital {m.origem_id} não existe ou aponta para outro lançamento')
            elif not (m.pago() and ativo):
                achou('A07', m, f'capital {l.pk} continua registrado, mas o lançamento no caixa está '
                                f'{"cancelado" if m.cancelado else "não pago"}')
        elif m.origem == 'nfe':
            n = Nota.objects.filter(pk=m.origem_id).first()
            if n is None or n.movimento_id != m.pk:
                achou('A07', m, f'NF-e {m.origem_id} não existe ou aponta para outro lançamento')
            else:
                if n.status == Nota.CANCELADA and ativo:
                    achou('A07', m, f'{n} está cancelada, mas o lançamento segue ativo')
                if n.valor_total != m.valor:
                    achou('A07', m, f'valor {m.valor} ≠ valor da nota ({n.valor_total})')
                _conferir_xml(n, m, achou)
        elif m.origem == 'banco':
            l = LinhaExtrato.objects.filter(pk=m.origem_id).first()
            if l is None:
                achou('A07', m, f'linha {m.origem_id} do extrato do banco não existe')
            elif ativo and l.movimento_id != m.pk:
                achou('A07', m, f'linha {l.pk} do banco não está mais ligada a este lançamento ativo')


def _conferir_xml(nota, m, achou):
    """Compara o lançamento com o XML da nota (vNF, vDup e dVenc). Só lê: não altera nem o XML nem o lançamento."""
    texto = nota.xml_autorizado or nota.xml
    if not texto:
        return
    try:
        raiz = etree.fromstring(texto.encode())
    except etree.XMLSyntaxError:
        achou('A12', m, 'XML da nota ilegível')
        return

    def achar(*caminho):
        return raiz.findtext('.//' + '/'.join(f'{{*}}{parte}' for parte in caminho))

    for rotulo, caminho in (('vNF', ('ICMSTot', 'vNF')), ('vDup', ('dup', 'vDup'))):
        valor = achar(*caminho)
        if valor is not None and Decimal(valor) != m.valor:
            achou('A12', m, f'lançamento {m.valor} ≠ {rotulo} do XML ({valor})')
    vencimento = achar('dup', 'dVenc')
    if vencimento is not None and m.vence_em().isoformat() != vencimento:
        achou('A12', m, f'vencimento do lançamento ({m.vence_em():%d/%m/%Y}) ≠ dVenc da duplicata no XML ({vencimento})')


def _historico(movimentos, achou):
    aprovadas = {}
    for a in Apuracao.objects.filter(status=Apuracao.APROVADA):
        registro = a.history.filter(status=Apuracao.APROVADA).order_by('history_id').first()
        aprovadas[a.ano] = registro.history_date if registro else None
    for m in movimentos:
        versoes = list(m.history.order_by('history_id'))
        for anterior, atual in zip(versoes, versoes[1:]):
            if anterior.data_pagamento is not None and atual.data_pagamento is not None:
                mudou = [c.removesuffix('_id') for c in CAMPOS_A09 if getattr(anterior, c) != getattr(atual, c)]
                if mudou:
                    achou('A09', m, f'{", ".join(mudou)} mudou(aram) em {atual.history_date:%d/%m/%Y %H:%M} '
                                    f'por {atual.history_user or "autor desconhecido"}, com o lançamento já pago')
        ano_aprovado = aprovadas.get(m.data.year) if m.data else None
        if ano_aprovado and m.tipo != Movimento.TRANSFERENCIA and not (m.categoria_id and m.categoria.patrimonial):
            if versoes and versoes[0].history_date > ano_aprovado:
                achou('A08', m, f'criado em {versoes[0].history_date:%d/%m/%Y} depois da aprovação do exercício '
                                f'{m.data.year}')
            for anterior, atual in zip(versoes, versoes[1:]):
                if atual.history_date > ano_aprovado and any(getattr(anterior, c) != getattr(atual, c) for c in CAMPOS_A08):
                    achou('A08', m, f'alterado em {atual.history_date:%d/%m/%Y %H:%M} depois da aprovação do exercício '
                                    f'{m.data.year}')


class Command(BaseCommand):
    help = 'Relatório somente leitura das violações das invariantes do financeiro (não corrige nada).'

    def add_arguments(self, parser):
        parser.add_argument('--json', action='store_true', help='imprime o relatório em JSON')

    def handle(self, *args, **opcoes):
        achados, total = _achados()
        if opcoes['json']:
            self.stdout.write(json.dumps({'gerado_em': timezone.now().isoformat(), 'lancamentos': total,
                                          'violacoes': achados}, ensure_ascii=False, indent=2))
            return
        self.stdout.write(f'Auditoria do financeiro (somente leitura): {total} lançamentos examinados.')
        if not achados:
            self.stdout.write('Nenhuma violação encontrada.')
            return
        por_codigo = {}
        for a in achados:
            por_codigo.setdefault(a['codigo'], []).append(a)
        for codigo in sorted(por_codigo):
            self.stdout.write(f'\n{codigo} — {TITULOS[codigo]}: {len(por_codigo[codigo])}')
            for a in por_codigo[codigo]:
                self.stdout.write(f'  #{a["lancamento"]} {a["descricao"]}: {a["detalhe"]}')
        self.stdout.write(f'\n{len(achados)} violação(ões). Nada foi alterado.')
