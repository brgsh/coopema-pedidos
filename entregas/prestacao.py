"""
Pacote de prestação de contas da escola (PNAE estadual): um ZIP com tudo do período, organizado por entrega.

    00-LEIA-ME.txt            o que tem, o que falta (sem nota, sem AF, sem recibo assinado, ocorrência sem ciência)
    01-extrato.pdf            o extrato da escola
    02-indice.csv             uma linha por entrega
    contrato/                 contrato(s) assinado(s) vigente(s) no período
    entregas/AAAA-MM-DD pedido N/   guia, AF, recibo assinado (páginas escaneadas)
    notas/                    XML e DANFE de cada NF-e (e o XML do cancelamento, se houver)

Montado na hora (nada fica guardado além do que já existe). Só lê.
"""
import csv
import io
import re
import tempfile
import zipfile
from datetime import date

from django.utils import timezone

from . import escola as ext


def _nome(texto):
    return re.sub(r'[^\w .()-]+', '_', str(texto), flags=re.UNICODE).strip()[:80] or 'arquivo'


def _ler(campo):
    with campo.open('rb') as f:
        return f.read()


def semestre(dia=None):
    dia = dia or timezone.localdate()
    if dia.month <= 6:
        return date(dia.year, 1, 1), date(dia.year, 6, 30)
    return date(dia.year, 7, 1), date(dia.year, 12, 31)


def pacote(cliente, inicio, fim):
    """Arquivo temporário (aberto, no começo) com o ZIP. Quem chama devolve como download."""
    from fiscal import leitura, sefaz
    from pedidos.guias import gerar_guias_pdf
    x = ext.extrato(cliente, inicio, fim)
    saida = tempfile.SpooledTemporaryFile(max_size=50 * 1024 * 1024)
    faltas, problemas = [], []
    with zipfile.ZipFile(saida, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('01-extrato.pdf', ext.pdf(x))
        contratos = {c.pk: c for c in cliente.contratos.filter(inicio__lte=fim, fim__gte=inicio)}
        for c in contratos.values():
            if c.arquivo:
                try:
                    z.writestr(f'contrato/{_nome(c.numero or c.pk)}.pdf', _ler(c.arquivo))
                except OSError:
                    problemas.append(f'Arquivo do contrato {c} não encontrado no servidor.')
            else:
                faltas.append(f'Contrato {c}: sem o arquivo assinado no sistema.')
        notas_vistas = set()
        indice = io.StringIO()
        planilha = csv.writer(indice, delimiter=';')
        planilha.writerow(['entrega', 'pedido', 'AF', 'valor pedido', 'situação da entrega', 'recebido por',
                           'NF-e', 'recibo assinado', 'ocorrências', 'ocorrências sem ciência'])
        for l in x['linhas']:
            p = l['pedido']
            pasta = f'entregas/{p.data_entrega:%Y-%m-%d} pedido {p.pk}'
            z.writestr(f'{pasta}/guia de entrega.pdf', gerar_guias_pdf([p]))
            if p.af_arquivo:
                try:
                    extensao = p.af_arquivo.name.rsplit('.', 1)[-1].lower()
                    z.writestr(f'{pasta}/AF {_nome(p.af_numero or "")}.{extensao}', _ler(p.af_arquivo))
                except OSError:
                    problemas.append(f'Arquivo da AF do pedido {p.pk} não encontrado no servidor.')
            elif not p.af_numero:
                faltas.append(f'Entrega {p.data_entrega:%d/%m/%Y} (pedido {p.pk}): sem AF.')
            for r in l['recibos']:
                try:
                    extensao = r.arquivo.name.rsplit('.', 1)[-1].lower()
                    z.writestr(f'{pasta}/recibo assinado p{r.numero}.{extensao}', _ler(r.arquivo))
                except OSError:
                    problemas.append(f'Página escaneada {r} não encontrada no servidor.')
            if not l['recibos']:
                faltas.append(f'Entrega {p.data_entrega:%d/%m/%Y} (pedido {p.pk}): sem recibo assinado escaneado.')
            if not l['notas']:
                faltas.append(f'Entrega {p.data_entrega:%d/%m/%Y} (pedido {p.pk}): sem nota fiscal.')
            for n in l['notas']:
                if n.pk in notas_vistas:
                    continue
                notas_vistas.add(n.pk)
                z.writestr(f'notas/{_nome(leitura.nome_do_arquivo(n, "xml"))}', n.xml_autorizado)
                try:
                    z.writestr(f'notas/{_nome(leitura.nome_do_arquivo(n, "pdf"))}', sefaz.danfe(n))
                except Exception:
                    problemas.append(f'DANFE da NF-e {n.numero} não pôde ser gerado (o XML está no pacote).')
                if n.xml_cancelamento:
                    z.writestr(f'notas/{_nome(leitura.nome_do_arquivo(n, "cancelamento.xml"))}', n.xml_cancelamento)
            sem_ciencia = [o for o in l['ocorrencias'] if not o.ciencia_em]
            if sem_ciencia:
                faltas.append(f'Entrega {p.data_entrega:%d/%m/%Y}: {len(sem_ciencia)} ocorrência(s) sem ciência da escola.')
            e = l['entrega']
            planilha.writerow([f'{p.data_entrega:%d/%m/%Y}', p.pk, p.af_numero, f'{l["valor"]:.2f}'.replace('.', ','),
                               e.get_status_display() if e else 'sem confirmação', e.recebedor if e else '',
                               ' '.join(str(n.numero) for n in l['notas']), 'sim' if l['recibos'] else 'não',
                               len(l['ocorrencias']), len(sem_ciencia)])
        z.writestr('02-indice.csv', '﻿' + indice.getvalue())
        leia = [f'Prestação de contas — {cliente.nome}', f'Período: {inicio:%d/%m/%Y} a {fim:%d/%m/%Y}',
                f'Gerado pelo sistema COOPEMA em {timezone.localtime():%d/%m/%Y %H:%M}.', '',
                f'{len(x["linhas"])} entrega(s), {len(notas_vistas)} nota(s) fiscal(is), {len(contratos)} contrato(s).', '',
                'O que falta:' if faltas else 'Nada faltando: todas as entregas têm nota, AF e recibo assinado.']
        leia += [f'  - {f}' for f in faltas]
        if problemas:
            leia += ['', 'Problemas ao montar o pacote (avise a COOPEMA):'] + [f'  - {p}' for p in problemas]
        z.writestr('00-LEIA-ME.txt', '\r\n'.join(leia))
    saida.seek(0)
    return saida
