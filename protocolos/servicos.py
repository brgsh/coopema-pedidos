"""
Protocolos na prefeitura: preparar o protocolo de cada NF-e da SMED, montar o pacote, importar os processos do
portal e dizer o que está parado.

Regras (combinadas com a COOPEMA, 2026-12):
- Uma NF-e por processo. Vão junto os recibos assinados escaneados e as certidões atualizadas.
- O texto segue o modelo do portal ("Nome da Empresa / Nº da Nota fiscal / Valor / Período / Contrato/ARP nº /
  Empenho nº / Observações").
- Quem protocola é uma pessoa, no portal, logada no navegador. O sistema nunca abre nem responde processo.
- Processos e trâmites chegam por importação de arquivo (JSON do script exportar_processos_prefeitura.py, ou o CSV
  simples). "Encerrado" no portal não é pagamento: mostramos o último trâmite e a data.
"""
import csv
import io
import json
import re
import zipfile
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import AnexoProtocolo, Certidao, Importacao, Processo, Protocolo, Tramite

PORTAL_PROTOCOLO = 'https://gravatai.atende.net/autoatendimento/servicos/e-notas-fiscais/detalhar/1'
PORTAL_CONSULTA = 'https://gravatai.atende.net/autoatendimento/servicos/consulta-de-processo-digital/detalhar/1'
SUBASSUNTO_SMED = 'NOTAS FISCAIS - SMED - EDUCAÇÃO'
DIAS_PARA_PROTOCOLAR = 3     # NF-e autorizada há mais que isto e sem processo vira pendência
DIAS_PARADO = 20             # processo tramitando sem trâmite novo há mais que isto
DIAS_CERTIDAO = 15           # aviso antes de a certidão vencer
DIAS_IMPORTACAO = 7          # aviso se a lista de processos não é atualizada


def _reais(valor):
    s = f'{valor:,.2f}'
    return 'R$ ' + s.replace(',', 'X').replace('.', ',').replace('X', '.')


# ─── NF-e da SMED ────────────────────────────────────────────────────────────

def compradores_smed():
    from recibos.models import Rede
    return list(Rede.objects.filter(codigo=Rede.MUNICIPAL_GRAVATAI, comprador__isnull=False)
                .values_list('comprador_id', flat=True))


def notas_smed():
    from fiscal.models import PRODUCAO, SAIDA, Nota
    return (Nota.objects.filter(tipo=SAIDA, ambiente=PRODUCAO, status=Nota.AUTORIZADA, numero__isnull=False,
                                participante__comprador_id__in=compradores_smed())
            .select_related('participante'))


def emissao(nota):
    from fiscal import nfe
    try:
        return nfe.dia_da_emissao(nota)
    except Exception:
        return timezone.localtime(nota.emissao).date() if nota.emissao else None


def para_protocolar(hoje=None):
    """NF-e da SMED sem processo: nem ligado por importação nem informado no protocolo."""
    ligadas = set(Processo.objects.filter(nota__isnull=False).values_list('nota_id', flat=True))
    com_processo = set(Protocolo.objects.exclude(processo='').values_list('nota_id', flat=True))
    saida = []
    for n in notas_smed().order_by('numero'):
        if n.pk in ligadas or n.pk in com_processo:
            continue
        saida.append(n)
    return saida


def _numeros(texto):
    return [x for x in re.split(r'[;,\s]+', texto or '') if x]


def modalidade_da_nota(nota):
    from recibos.models import Recibo, Rede
    numeros = [int(x) for x in _numeros(nota.recibos) if x.isdigit()]
    if numeros:
        r = (Recibo.objects.filter(rede__codigo=Rede.MUNICIPAL_GRAVATAI, numero__in=numeros)
             .select_related('modalidade').first())
        if r:
            return r.modalidade.nome
    if nota.informacoes and ' — ' in nota.informacoes:
        return nota.informacoes.split(' — ', 1)[0].strip()
    return nota.programa_entrega.nome if nota.programa_entrega_id else ''


def contrato_da_nota(nota):
    from recibos.models import EmpenhoSmed
    for numero in _numeros(nota.empenho_numero):
        e = EmpenhoSmed.objects.filter(numero=numero).exclude(contrato='').first()
        if e:
            return e.contrato
    return ''


def texto_protocolo(nota):
    """O texto do formulário do portal, no mesmo formato dos processos que a COOPEMA já abriu."""
    dia = emissao(nota)
    modalidade = modalidade_da_nota(nota)
    obs = '. '.join(x for x in (modalidade.upper(), f'NF EM {dia:%d.%m.%Y}' if dia else '') if x)
    linhas = [
        'Nome da Empresa: COOPEMA',
        f'Nº da Nota fiscal: {nota.numero}',
        f'Valor da Nota fiscal: {_reais(nota.valor_total)}',
        f'Período: {nota.entrega_em:%d/%m/%Y}' if nota.entrega_em else 'Período: ',
        f'Contrato/ARP nº: {contrato_da_nota(nota)}',
        f'Empenho nº: {nota.empenho_numero}',
        f'Observações: {obs}',
    ]
    return '\n'.join(linhas)


# ─── Protocolo ───────────────────────────────────────────────────────────────

def protocolo_da_nota(nota, usuario):
    """O protocolo da nota; cria com o texto do modelo na primeira vez."""
    p = Protocolo.objects.filter(nota=nota).first()
    if p is None:
        if nota.pk not in set(notas_smed().values_list('pk', flat=True)):
            raise ValidationError('Só NF-e da SMED autorizada (produção) é protocolada aqui.')
        p = Protocolo(nota=nota, texto=texto_protocolo(nota), registrado_por=usuario)
        p._history_user = usuario
        p.save()
    return p


def salvar_texto(protocolo, texto, usuario):
    texto = (texto or '').strip()
    if len(texto) < 20:
        raise ValidationError('O texto do protocolo ficou curto demais.')
    protocolo.texto = texto
    protocolo._history_user = usuario
    protocolo.save(update_fields=['texto'])


def anexar(protocolo, arquivos, usuario, tipo=AnexoProtocolo.RECIBO):
    feitos = []
    for f in arquivos:
        a = AnexoProtocolo(protocolo=protocolo, tipo=tipo, arquivo=f, nome_original=f.name[:200], enviado_por=usuario)
        a.full_clean(exclude=['protocolo', 'enviado_por'])
        a.save()
        feitos.append(a)
    return feitos


NUMERO_PROCESSO = re.compile(r'^\s*(\d{1,7})\s*/\s*(\d{4})\s*$')


def registrar_processo(protocolo, numero, data, usuario):
    m = NUMERO_PROCESSO.match(numero or '')
    if not m:
        raise ValidationError('Informe o número do processo como o portal mostra: 179965/2026.')
    numero = f'{int(m.group(1))}/{m.group(2)}'
    outro = Protocolo.objects.filter(processo=numero).exclude(pk=protocolo.pk).first()
    if outro:
        raise ValidationError(f'O processo {numero} já está na NF-e {outro.nota.numero}.')
    with transaction.atomic():
        protocolo.processo, protocolo.protocolado_em = numero, data or timezone.localdate()
        protocolo._history_user = usuario
        protocolo.save(update_fields=['processo', 'protocolado_em'])
        proc = Processo.objects.filter(numero=numero).first()
        if proc and proc.nota_id != protocolo.nota_id:
            proc.nota, proc.ligacao, proc.aviso = protocolo.nota, 'protocolo', ''
            proc._history_user = usuario
            proc.save(update_fields=['nota', 'ligacao', 'aviso'])
    return protocolo


def certidoes_vigentes(dia=None):
    """A mais nova de cada tipo, se ainda valer no dia. 'Outra': todas as vigentes."""
    dia = dia or timezone.localdate()
    saida, vistos = [], set()
    for c in Certidao.objects.filter(validade__gte=dia).order_by('tipo', '-validade', '-emissao'):
        if c.tipo != Certidao.OUTRA and c.tipo in vistos:
            continue
        vistos.add(c.tipo)
        saida.append(c)
    return saida


def situacao_certidoes(dia=None):
    """Para cada tipo principal: a vigente (ou None) e se vence logo."""
    dia = dia or timezone.localdate()
    vigentes = {c.tipo: c for c in certidoes_vigentes(dia) if c.tipo != Certidao.OUTRA}
    saida = []
    for tipo, nome in Certidao.TIPOS:
        if tipo == Certidao.OUTRA:
            continue
        c = vigentes.get(tipo)
        saida.append({'tipo': tipo, 'nome': nome, 'certidao': c,
                      'vence_logo': bool(c and c.validade <= dia + timedelta(days=DIAS_CERTIDAO))})
    return saida


def _nome(texto):
    return re.sub(r'[^\w .()-]+', '_', str(texto), flags=re.UNICODE).strip()[:90] or 'arquivo'


def pacote(protocolo):
    """ZIP com o texto, o DANFE, os recibos escaneados e as certidões vigentes. Devolve (bytes, avisos)."""
    from fiscal import sefaz
    nota = protocolo.nota
    avisos = []
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('0 - texto do protocolo.txt', protocolo.texto.replace('\n', '\r\n'))
        try:
            z.writestr(f'1 - NF {nota.numero} - DANFE.pdf', sefaz.danfe(nota))
        except Exception:
            avisos.append('O DANFE não pôde ser gerado: baixe pela tela da nota.')
        recibos = [a for a in protocolo.anexos.all()]
        if not any(a.tipo == AnexoProtocolo.RECIBO for a in recibos):
            avisos.append('Nenhum recibo escaneado anexado.')
        for i, a in enumerate(recibos, 1):
            ext = a.arquivo.name.rsplit('.', 1)[-1].lower()
            pasta = '2 - recibos assinados' if a.tipo == AnexoProtocolo.RECIBO else '4 - outros documentos'
            try:
                with a.arquivo.open('rb') as f:
                    z.writestr(f'{pasta}/{i:02d} - {_nome(a.nome_original.rsplit(".", 1)[0])}.{ext}', f.read())
            except OSError:
                avisos.append(f'Arquivo {a.nome_original} não encontrado no servidor.')
        certidoes = certidoes_vigentes()
        faltam = [s['nome'] for s in situacao_certidoes() if s['certidao'] is None]
        if faltam:
            avisos.append('Sem certidão válida: ' + ', '.join(faltam) + '.')
        for c in certidoes:
            ext = c.arquivo.name.rsplit('.', 1)[-1].lower()
            try:
                with c.arquivo.open('rb') as f:
                    z.writestr(f'3 - certidões/{_nome(str(c.descricao or c.get_tipo_display()))} - válida até '
                               f'{c.validade:%d-%m-%Y}.{ext}', f.read())
            except OSError:
                avisos.append(f'Arquivo da certidão {c} não encontrado no servidor.')
        if avisos:
            z.writestr('AVISOS.txt', '\r\n'.join(avisos))
    return saida.getvalue(), avisos


# ─── Importação dos processos ────────────────────────────────────────────────

def _quando(texto):
    texto = (texto or '').strip()
    for formato in ('%d/%m/%Y %H:%M:%S', '%d/%m/%Y %H:%M', '%d/%m/%Y', '%Y-%m-%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S',
                    '%Y-%m-%d'):
        try:
            d = datetime.strptime(texto[:19], formato)
            return timezone.make_aware(d) if timezone.is_naive(d) else d
        except ValueError:
            continue
    return None


def _dinheiro(texto):
    try:
        return Decimal(texto.replace('.', '').replace(',', '.'))
    except (InvalidOperation, AttributeError):
        return None


def dados_da_nota_no_texto(texto):
    """Lê o bloco "Nº da Nota fiscal / Valor / Período / Contrato / Empenho" do texto do processo."""
    texto = texto or ''
    def campo(rotulo):
        m = re.search(rotulo + r'\s*:\s*([^\n]+)', texto, re.I)
        return m.group(1).strip() if m else ''
    nf = re.search(r'Nota fiscal\s*:\s*0*(\d+)', texto, re.I)
    valor = re.search(r'Valor da Nota fiscal\s*:\s*R\$\s*([\d.,]+)', texto, re.I)
    return {'nf_numero': int(nf.group(1)) if nf else None, 'nf_valor': _dinheiro(valor.group(1)) if valor else None,
            'periodo': campo('Período')[:40], 'contrato': campo(r'Contrato/ARP n\S*')[:60],
            'empenho': campo(r'Empenho n\S*')[:40]}


def _verdade(v):
    return str(v).strip().lower() in ('1', 't', 'true', 's', 'sim')


def _ler_arquivo(conteudo, nome):
    texto = conteudo.decode('utf-8-sig', errors='replace')
    if nome.lower().endswith('.json') or texto.lstrip().startswith('{'):
        try:
            dados = json.loads(texto)
        except ValueError as e:
            raise ValidationError(f'O arquivo não é um JSON válido: {e}')
        processos = dados.get('processos') if isinstance(dados, dict) else dados
        if not isinstance(processos, list):
            raise ValidationError('O JSON não tem a lista "processos".')
        return processos, _quando(str(dados.get('gerado_em', ''))) if isinstance(dados, dict) else None
    linhas = list(csv.DictReader(io.StringIO(texto)))
    if not linhas or 'ano_numero_ordena' not in linhas[0]:
        raise ValidationError('A planilha precisa da coluna "ano_numero_ordena" (como sai do exportar.py).')
    return linhas, None


def _tramites(processo, historico):
    novos = 0
    ultimo = None
    for h in historico or []:
        try:
            seq = int(h.get('sequencia'))
        except (TypeError, ValueError):
            continue
        quando = _quando(str(h.get('data_hora') or f'{h.get("data", "")} {h.get("hora", "")}'))
        descricao = ''
        for chave in ('observacao', 'descricao', 'movobservacao', 'despacho', 'parecer', 'texto'):
            if h.get(chave):
                descricao = str(h[chave])
                break
        tipo = str(h.get('Movimento.tipoTramite') or h.get('tipo') or '')[:120]
        _, criado = Tramite.objects.update_or_create(processo=processo, sequencia=seq, defaults={
            'data_hora': quando, 'tipo': tipo, 'descricao': descricao, 'dados': h})
        novos += int(criado)
        if quando and (ultimo is None or quando > ultimo):
            ultimo = quando
    return novos, ultimo


def importar(conteudo, nome, usuario):
    """Grava/atualiza os processos do arquivo e liga às NF-e. Devolve a Importacao."""
    linhas, gerado_em = _ler_arquivo(conteudo, nome)
    resumo = gravar_processos(linhas, usuario)
    return Importacao.objects.create(por=usuario, arquivo=nome[:200], gerado_em=gerado_em, resumo=resumo)


@transaction.atomic
def gravar_processos(linhas, usuario=None):
    resumo = {'lidos': 0, 'novos': 0, 'atualizados': 0, 'tramites_novos': 0, 'ignorados': 0, 'ligados': 0}
    for p in linhas:
        numero = str(p.get('ano_numero_ordena') or '').strip()
        m = NUMERO_PROCESSO.match(numero)
        if not m:
            resumo['ignorados'] += 1
            continue
        numero = f'{int(m.group(1))}/{m.group(2)}'
        resumo['lidos'] += 1
        texto = str(p.get('observacao_ultimo_tramite') or '')
        proc = Processo.objects.filter(numero=numero).first()
        novo = proc is None
        proc = proc or Processo(numero=numero)
        proc.procodigo = int(p['procodigo']) if str(p.get('procodigo') or '').isdigit() else proc.procodigo
        proc.assunto = str(p.get('assunto') or proc.assunto)[:150]
        proc.subassunto = str(p.get('subassunto') or proc.subassunto)[:250]
        proc.situacao = str(p.get('situacao_formatado') or proc.situacao)[:40]
        proc.abertura = _quando(str(p.get('data_abertura') or '')) or proc.abertura
        proc.encerramento = _quando(str(p.get('data_encerramento') or '')) or proc.encerramento
        proc.pendente_requerente = _verdade(p.get('pendenteRequerenteResponsavel'))
        if texto:
            proc.ultimo_tramite = texto
        lidos = dados_da_nota_no_texto(texto)
        for campo, valor in lidos.items():
            if valor not in (None, '') and (getattr(proc, campo) in (None, '') or campo in ('nf_numero', 'nf_valor')):
                setattr(proc, campo, valor)
        proc.dados = {k: v for k, v in p.items() if k != 'historico'}
        proc._history_user = usuario
        proc.save()
        if 'historico' in p:
            n, ultimo = _tramites(proc, p['historico'])
            resumo['tramites_novos'] += n
            if ultimo and ultimo != proc.ultimo_tramite_em:
                proc.ultimo_tramite_em = ultimo
                proc.save(update_fields=['ultimo_tramite_em'])
        resumo['novos' if novo else 'atualizados'] += 1
    resumo['ligados'] = ligar_todos()
    return resumo


# ─── Leitura automática do portal ────────────────────────────────────────────

def leitura_em_andamento():
    limite = timezone.now() - timedelta(minutes=40)
    return Importacao.objects.filter(situacao=Importacao.ANDAMENTO, quando__gte=limite).first()


def sincronizar(usuario=None, *, imp=None, anos=None):
    """
    Entra no portal com o login do servidor, lê os processos (ano atual e anterior) e os trâmites dos que não estão
    encerrados (e dos encerrados que ainda não têm trâmite gravado), e grava. Nunca levanta erro do portal: fica
    gravado na Importacao. Se o portal pedir captcha ou código de verificação, para.
    """
    import logging
    from django.conf import settings
    from . import portal as P
    imp = imp or Importacao.objects.create(por=usuario, arquivo='portal', situacao=Importacao.ANDAMENTO)
    hoje = timezone.localdate()
    anos = anos or [hoje.year - 1, hoje.year]
    try:
        with P.Prefeitura(getattr(settings, 'PREFEITURA_LOGIN', ''), getattr(settings, 'PREFEITURA_SENHA', ''),
                          pausa=getattr(settings, 'PREFEITURA_PAUSA', 3.0)) as pref:
            linhas = []
            for ano in anos:
                linhas += pref.todos(ano)
            com_tramite = set(Processo.objects.filter(tramites__isnull=False).values_list('numero', flat=True))
            lidos = 0
            for p in linhas:
                numero = str(p.get('ano_numero_ordena') or '').strip()
                encerrado = str(p.get('situacao_formatado') or '').lower() == 'encerrado'
                if encerrado and numero in com_tramite:
                    continue
                if not str(p.get('procodigo') or '').isdigit():
                    continue
                p['historico'] = pref.historico(p['procodigo'])
                lidos += 1
        resumo = gravar_processos(linhas, usuario)
        resumo['tramites_lidos_de'] = lidos
        imp.situacao, imp.resumo = Importacao.OK, resumo
    except P.ErroPortal as e:
        imp.situacao, imp.erro = Importacao.ERRO, str(e)
    except Exception as e:
        logging.getLogger(__name__).exception('Leitura do portal da prefeitura falhou')
        imp.situacao, imp.erro = Importacao.ERRO, f'Erro inesperado: {e}'
    imp.gerado_em = timezone.now()
    imp.save()
    return imp


def sincronizar_em_segundo_plano(usuario):
    import threading
    from django.db import close_old_connections
    if leitura_em_andamento():
        raise ValidationError('Já há uma leitura do portal da prefeitura em andamento. Aguarde alguns minutos.')
    imp = Importacao.objects.create(por=usuario, arquivo='portal', situacao=Importacao.ANDAMENTO)

    def rodar():
        try:
            sincronizar(usuario, imp=imp)
        finally:
            close_old_connections()

    threading.Thread(target=rodar, daemon=True, name='prefeitura-sincronizar').start()
    return imp


def ligar(proc):
    """Liga o processo à NF-e: pelo protocolo registrado; senão pelo número da NF no texto (conferindo o valor)."""
    from fiscal.models import PRODUCAO, SAIDA, Nota
    p = Protocolo.objects.filter(processo=proc.numero).first()
    if p:
        proc.nota, proc.ligacao, proc.aviso = p.nota, 'protocolo', ''
        return True
    if not proc.nf_numero:
        if 'NOTAS FISCAIS' in (proc.subassunto or '').upper():
            proc.aviso = 'o texto do processo não traz o número da NF: ligue à mão'
        return False
    notas = list(Nota.objects.filter(tipo=SAIDA, ambiente=PRODUCAO, numero=proc.nf_numero)
                 .exclude(status=Nota.RASCUNHO))
    if not notas:
        proc.aviso = f'NF {proc.nf_numero} não encontrada no sistema'
        return False
    if len(notas) > 1:
        proc.aviso = f'mais de uma NF-e {proc.nf_numero} no sistema: ligue à mão'
        return False
    nota = notas[0]
    if proc.nf_valor is not None and abs(proc.nf_valor - nota.valor_total) > Decimal('0.01'):
        proc.aviso = f'valor do processo ({_reais(proc.nf_valor)}) difere da NF-e ({_reais(nota.valor_total)})'
    else:
        proc.aviso = ''
    proc.nota, proc.ligacao = nota, 'numero'
    return True


def ligar_todos():
    n = 0
    for proc in Processo.objects.filter(nota__isnull=True):
        if ligar(proc):
            n += 1
        proc.save(update_fields=['nota', 'ligacao', 'aviso'])
    return n


def ligar_a_mao(proc, nota, usuario):
    proc.nota, proc.ligacao, proc.aviso = nota, 'manual', ''
    proc._history_user = usuario
    proc.save(update_fields=['nota', 'ligacao', 'aviso'])


# ─── Situação e pendências ───────────────────────────────────────────────────

def parados(hoje=None):
    hoje = hoje or timezone.localdate()
    limite = timezone.make_aware(datetime.combine(hoje - timedelta(days=DIAS_PARADO), datetime.min.time()))
    return [p for p in Processo.objects.exclude(situacao__iexact='Encerrado')
            if p.ultima_movimentacao and p.ultima_movimentacao < limite]


def pendencias(hoje=None):
    hoje = hoje or timezone.localdate()
    protocolar = [n for n in para_protocolar() if (emissao(n) or hoje) <= hoje - timedelta(days=DIAS_PARA_PROTOCOLAR)]
    ultima = Importacao.objects.exclude(situacao=Importacao.ANDAMENTO).first()
    return {
        'erro_leitura': ultima.erro if ultima and ultima.situacao == Importacao.ERRO else '',
        'protocolar': len(protocolar),
        'pendentes_coopema': Processo.objects.filter(pendente_requerente=True).exclude(situacao__iexact='Encerrado').count(),
        'parados': len(parados(hoje)),
        'sem_nota': Processo.objects.filter(nota__isnull=True).exclude(aviso='').count(),
        # Só cobra certidão quando o módulo está em uso: já há certidão cadastrada ou nota para protocolar.
        'certidoes': ([s for s in situacao_certidoes(hoje) if s['certidao'] is None or s['vence_logo']]
                      if Certidao.objects.exists() or protocolar else []),
        'importacao_velha': bool(ultima and ultima.quando.date() < hoje - timedelta(days=DIAS_IMPORTACAO)),
        'ultima_importacao': ultima,
    }
