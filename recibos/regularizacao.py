"""Trilha complementar. Não emite NF, não movimenta estoque/financeiro e não reescreve recibos."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import json
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from pedidos.perfis import pode
from fiscal.models import Nota, ItemNota, AjusteMetadados
from fiscal import consultas
from .models import (ReferenciaNota, RegularizacaoFiscal, AlocacaoFiscal, HistoricoRegularizacao,
                     Recibo, DocumentosSemana, PrecoRede, normalizar)
from .documentos import conferir, _ler, NS
from .servicos import _hash, preco_vigente


def exigir(ok, texto):
    if not ok:
        raise ValidationError(texto)


def autorizar(usuario, acao, rede, nota=None):
    if not pode(usuario, 'recibos.fiscal.' + acao):
        raise PermissionDenied
    # Os perfis internos existentes têm abrangência sobre todas as redes.
    # Um objeto enviado para outra rede nunca autoriza a associação cruzada.
    if nota and (not rede.comprador_id or nota.participante.comprador_id != rede.comprador_id):
        raise PermissionDenied('NF pertence a outro comprador/rede.')


def fonte(arquivo):
    exigir(arquivo and 0 < arquivo.size <= 5*1024*1024, 'Anexe fonte documental de até 5 MB.')
    bruto = arquivo.read()
    exigir(len(bruto) == arquivo.size, 'Fonte documental incompleta.')
    arquivo.seek(0)
    return hashlib.sha256(bruto).hexdigest()


def fonte_integra(campo, digest):
    try:
        with campo.open('rb') as f:
            bruto=f.read(5*1024*1024+1)
        return len(bruto)<=5*1024*1024 and hashlib.sha256(bruto).hexdigest()==digest
    except OSError:
        return False


def motivo_valido(motivo):
    exigir(len(motivo.strip()) >= 15, 'Descreva motivo e fonte oficial (ao menos 15 caracteres).')


def referenciar(doc_id, nota_id, chave, arquivo, motivo, usuario):
    with transaction.atomic():
        doc = DocumentosSemana.objects.select_for_update().get(pk=doc_id)
        nota = Nota.objects.get(pk=nota_id)
        autorizar(usuario, 'fornecer', doc.rede, nota)
        motivo_valido(motivo)
        exigir(nota.chave == chave and re.fullmatch(r'[0-9]{44}', chave), 'Chave não corresponde à NF selecionada.')
        exigir(str(nota.numero) in re.split(r'[;,\s]+', doc.notas), 'NF não consta no texto legado da semana; confira a referência.')
        existentes = doc.referencias_fiscais.filter(nota__numero=nota.numero)
        exigir(not existentes.exclude(nota=nota).exists(), 'Número já vinculado a outra identidade; revisão fiscal necessária.')
        existente = existentes.filter(nota=nota).first()
        if existente:
            exigir(existente.chave == chave, 'Referência existente divergente.')
            return existente
        ref = ReferenciaNota.objects.create(documentos=doc, nota=nota, chave=chave, fonte_hash=fonte(arquivo),
            fonte=arquivo, motivo=motivo, autor=usuario)
        consultas.programar(nota)
        return ref


def ajustar_metadados(nota_id, rede, programa_id, empenho_id, arquivo, motivo, usuario):
    """Somente programa/empenho cadastrais, com fonte e histórico; XML/identidade/valores intocados."""
    from fiscal.models import ProgramaEntrega
    from fornecimentos.models import Empenho
    with transaction.atomic():
        nota = Nota.objects.select_for_update().get(pk=nota_id)
        autorizar(usuario, 'aprovar', rede, nota)
        motivo_valido(motivo)
        exigir(nota.status == Nota.AUTORIZADA, 'Ajuste permitido somente nos metadados da NF autorizada.')
        programa = ProgramaEntrega.objects.get(pk=programa_id)
        empenho = Empenho.objects.get(pk=empenho_id)
        exigir(empenho.comprador_id == rede.comprador_id, 'Empenho pertence a outro comprador.')
        antes = {'programa': nota.programa_entrega_id, 'empenho': nota.empenho_id, 'numero': nota.empenho_numero}
        depois = {'programa': programa.pk, 'empenho': empenho.pk, 'numero': empenho.numero}
        ajuste = AjusteMetadados.objects.create(nota=nota, autor=usuario, motivo=motivo, fonte=arquivo,
            fonte_hash=fonte(arquivo), antes=antes, depois=depois)
        nota.programa_entrega, nota.empenho, nota.empenho_numero = programa, empenho, empenho.numero
        nota._history_user = usuario
        nota._change_reason = 'Ajuste documental auditado #' + str(ajuste.pk)
        nota.save(update_fields=['programa_entrega', 'empenho', 'empenho_numero'])
        consultas._pendencias(nota, 'Metadados alterados após emissão: responsável fiscal deve revisar vínculos.',
                             hashlib.sha256(consultas.serial(depois)).hexdigest())
        return ajuste


def fornecer_xml(nota_id, rede, arquivo, motivo, usuario):
    """Suprir documento ausente; nunca substituir silenciosamente um XML existente."""
    import copy
    from fiscal import nfe
    from lxml import etree
    from .documentos import _data
    with transaction.atomic():
        nota=Nota.objects.select_for_update().get(pk=nota_id)
        autorizar(usuario,'fornecer',rede,nota);motivo_valido(motivo)
        digest=fonte(arquivo)
        texto=arquivo.read().decode('utf-8-sig');arquivo.seek(0)
        exigir(not nota.xml_autorizado,'Já existe XML autorizado. Preservar o original e encaminhar divergência ao fiscal.')
        candidato=copy.copy(nota);candidato.xml_autorizado=texto
        raiz,_=_ler(texto)
        exigir(raiz.tag=='{%s}nfeProc'%nfe.NS,'Forneça o XML nfeProc original com protocolo.')
        prot=raiz.find('n:protNFe/n:infProt',NS)
        exigir(prot is not None,'Protocolo documental ausente.')
        if not candidato.protocolo:candidato.protocolo=prot.findtext('n:nProt',namespaces=NS) or ''
        if candidato.autorizada_em is None:candidato.autorizada_em=_data(prot.findtext('n:dhRecbto',namespaces=NS) or '')
        resultado=conferir(candidato,rede)
        exigir(resultado['estrutura'] and resultado['correspondencia'], '; '.join(resultado['problemas']))
        antes={'xml_autorizado_sha256':hashlib.sha256(nota.xml_autorizado.encode()).hexdigest(),
               'protocolo':nota.protocolo,'autorizada_em':str(nota.autorizada_em)}
        depois={'xml_autorizado_sha256':hashlib.sha256(texto.encode()).hexdigest(),
                'protocolo':candidato.protocolo,'autorizada_em':str(candidato.autorizada_em)}
        ajuste=AjusteMetadados.objects.create(nota=nota,autor=usuario,motivo=motivo,fonte=arquivo,
            fonte_hash=digest,antes=antes,depois=depois)
        nota.xml_autorizado=texto;nota.protocolo=candidato.protocolo;nota.autorizada_em=candidato.autorizada_em
        nota._history_user=usuario;nota._change_reason='Documento ausente suprido; consulta pendente #'+str(ajuste.pk)
        nota.save(update_fields=['xml_autorizado','protocolo','autorizada_em'])
        consultas.programar(nota)
        consultas._pendencias(nota,'Documento suprido após emissão: responsável fiscal deve revisar o vínculo.',consultas.hash_documento(nota))
        return ajuste


def propor(recibo_id, original_id, natureza, motivo, arquivo, usuario, idempotencia):
    with transaction.atomic():
        r = Recibo.objects.select_for_update().get(pk=recibo_id)
        n = Nota.objects.get(pk=original_id)
        autorizar(usuario, 'fornecer', r.rede, n)
        motivo_valido(motivo)
        exigir(r.hash == _hash(r.dados), 'Snapshot original corrompido.')
        exigir(natureza in ('documental', 'mercadoria'), 'Declare devolução efetiva ou regularização documental.')
        exigir(bool(re.fullmatch(r'[A-Za-z0-9_-]{16,64}', idempotencia)), 'Identificador de repetição inválido.')
        provas = r.dados.get('comprovacao_documental', [])
        exigir(any(p.get('chave') == n.chave and p.get('xml_sha256') == hashlib.sha256(n.xml_autorizado.encode()).hexdigest()
                   and p.get('nota_id',n.pk) == n.pk for p in provas),
               'Recibo legado sem identidade fiscal comprovada: inventariar XML/vínculo com o fiscal antes da regularização.')
        anterior = RegularizacaoFiscal.objects.filter(idempotencia=idempotencia).first()
        digest = fonte(arquivo)
        if anterior:
            exigir((anterior.recibo_id, anterior.original_id, anterior.natureza, anterior.motivo, anterior.fonte_hash)
                   == (r.pk, n.pk, natureza, motivo, digest), 'Repetição com conteúdo diferente.')
            return anterior
        caso = RegularizacaoFiscal.objects.create(recibo=r, original=n, natureza=natureza, motivo=motivo,
                  fonte=arquivo, fonte_hash=digest, autor=usuario, idempotencia=idempotencia)
        HistoricoRegularizacao.objects.create(regularizacao=caso, autor=usuario, estado='pendente', motivo=motivo)
        consultas.programar(n)
        return caso


def alocar(caso_id, linha, original_id, devolucao_id, nova_id, quantidade, usuario):
    with transaction.atomic():
        caso = RegularizacaoFiscal.objects.select_for_update().get(pk=caso_id)
        autorizar(usuario, 'fornecer', caso.recibo.rede)
        exigir(caso.estado == 'pendente', 'Somente proposta pendente aceita itens; revisão é congelada.')
        try:
            q = Decimal(str(quantidade))
            exigir(q.is_finite() and q > 0 and q == q.quantize(Decimal('.0001')), 'Quantidade positiva com até 4 casas decimais.')
        except (InvalidOperation, ValueError):
            raise ValidationError('Quantidade inválida.')
        itens = [ItemNota.objects.get(pk=i) for i in (original_id, devolucao_id, nova_id)]
        for item in itens:
            autorizar(usuario, 'fornecer', caso.recibo.rede, item.nota)
        exigir(itens[0].nota_id == caso.original_id, 'Item original não pertence à NF original.')
        exigir(len({i.nota_id for i in itens}) == 3, 'Cadeia circular ou NF usada em dois papéis.')
        exigir(itens[0].nota.tipo == itens[2].nota.tipo == 1, 'Original e nova NF devem ser de saída.')
        raiz, _ = _ler(itens[1].nota.xml_autorizado)
        exigir(raiz.findtext('n:NFe/n:infNFe/n:ide/n:finNFe', namespaces=NS) == '4',
               'NF de devolução deve ter finalidade documental 4; fiscal deve fornecer XML correto.')
        ref = raiz.findall('n:NFe/n:infNFe/n:ide/n:NFref/n:refNFe', NS)
        exigir(caso.original.chave in [e.text for e in ref], 'XML de devolução não referencia a NF original.')
        a, criada = AlocacaoFiscal.objects.get_or_create(regularizacao=caso, linha_recibo=linha, original=itens[0],
            devolucao=itens[1], nova=itens[2], defaults={'quantidade': q})
        exigir(a.quantidade == q, 'Repetição de alocação com quantidade diferente.')
        for item in itens:
            consultas.programar(item.nota)
        validar(caso)
        if criada:
            caso.revisao += 1
            caso.save(update_fields=['revisao'])
            HistoricoRegularizacao.objects.create(regularizacao=caso,autor=usuario,estado='pendente',
                motivo='Alocação por item registrada',prova={'linha':linha,'original':original_id,
                    'devolucao':devolucao_id,'nova':nova_id,'quantidade':str(q),'revisao':caso.revisao})
        return a


def _total_usado(campo, item_id, caso):
    return (AlocacaoFiscal.objects.filter(**{campo+'_id': item_id}, regularizacao__estado='concluida')
        .exclude(regularizacao=caso).aggregate(q=Sum('quantidade'))['q'] or Decimal('0'))


def validar(caso):
    r = caso.recibo
    exigir(r.hash == _hash(r.dados), 'Snapshot original divergente.')
    exigir(fonte_integra(caso.fonte,caso.fonte_hash), 'Fonte documental ausente/alterada: recuperar original com o responsável fiscal.')
    alocacoes = list(caso.alocacoes.select_related('original__nota', 'devolucao__nota', 'nova__nota'))
    exigir(alocacoes, 'Inclua ao menos uma alocação por item.')
    grupos, linhas, divergencias, notas, equivalencias = {}, {}, [], {caso.original_id: caso.original}, {}
    for a in alocacoes:
        exigir(a.linha_recibo < len(r.dados['itens']), 'Linha do recibo inexistente.')
        linha = r.dados['itens'][a.linha_recibo]
        exigir(linha.get('quantidade') and Decimal(linha['quantidade']) > 0, 'Linha sem entrega no snapshot.')
        produtos = {i.produto_id for i in (a.original, a.devolucao, a.nova)}
        exigir(len(produtos) == 1 and None not in produtos, 'Produtos diferentes: decisão de retificar/anular/reemitir necessária.')
        exigir(normalizar(a.original.produto.nome) == normalizar(linha['produto']), 'Produto difere do snapshot original.')
        exigir(a.devolucao.nota.tipo == 0, 'Este fluxo cobre devolução de entrada emitida pela cooperativa; NF de terceiro exige perfil fiscal próprio.')
        from pedidos.models import Produto
        exigir(sum(normalizar(p.nome) == normalizar(linha['produto']) for p in Produto.objects.all()) == 1,
               'Identidade legada do produto ambígua: revisão fiscal necessária.')
        preco = preco_vigente(r.rede, a.original.produto, r.data, r.modalidade)
        exigir(preco is not None and preco.unidade.upper() == linha['unidade'].upper(), 'Equivalência de unidade não comprovada.')
        unidades = {preco.unidade.upper(), *[u.upper() for u in preco.unidades_aceitas]}
        equivalencias[str(preco.pk)]={'produto':preco.produto_id,'unidade':preco.unidade,
            'unidades_aceitas':preco.unidades_aceitas,'preco':str(preco.preco)}
        for campo in ('original', 'devolucao', 'nova'):
            item = getattr(a, campo)
            exigir(item.unidade_fiscal().upper() in unidades, 'Unidade sem equivalência 1:1 aprovada no preço da rede.')
            notas[item.nota_id] = item.nota
            chave = (campo, item.pk)
            grupos[chave] = grupos.get(chave, Decimal('0')) + a.quantidade
            exigir(grupos[chave] + _total_usado(campo, item.pk, caso) <= item.quantidade, 'Cobertura excede quantidade do item fiscal.')
        linhas[a.linha_recibo] = linhas.get(a.linha_recibo, Decimal('0')) + a.quantidade
        usado = (AlocacaoFiscal.objects.filter(regularizacao__recibo=r, regularizacao__estado='concluida', linha_recibo=a.linha_recibo)
                 .exclude(regularizacao=caso).aggregate(q=Sum('quantidade'))['q'] or Decimal('0'))
        exigir(linhas[a.linha_recibo] + usado <= Decimal(linha['quantidade']), 'Cobertura duplicada/excedente no recibo.')
        valores = [(a.quantidade * i.valor_unitario).quantize(Decimal('.01'), ROUND_HALF_UP) for i in (a.original,a.devolucao,a.nova)]
        if len(set(valores)) > 1 or (a.quantidade * Decimal(linha['preco'])).quantize(Decimal('.01'), ROUND_HALF_UP) != valores[2]:
            divergencias.append({'linha': a.linha_recibo, 'valores_nf': list(map(str, valores)), 'encaminhamento': 'responsável fiscal: avaliar retificação ou anulação/reemissão; não automática'})
    # Grafo global aprovado + proposta atual. Não basta proibir apenas A→A.
    grafo = {}
    for a in AlocacaoFiscal.objects.filter(regularizacao__estado='concluida').exclude(regularizacao=caso):
        grafo.setdefault(a.original.nota_id,set()).add(a.devolucao.nota_id)
        grafo.setdefault(a.devolucao.nota_id,set()).add(a.nova.nota_id)
    for a in alocacoes:
        grafo.setdefault(a.original.nota_id,set()).add(a.devolucao.nota_id)
        grafo.setdefault(a.devolucao.nota_id,set()).add(a.nova.nota_id)
    def visitar(no, pilha, vistos):
        exigir(no not in pilha, 'Referência circular na cadeia fiscal.')
        if no in vistos:return
        for filho in grafo.get(no, ()):
            visitar(filho, pilha | {no}, vistos)
        vistos.add(no)
    vistos=set()
    for no in grafo:visitar(no,set(),vistos)
    return {'cobertura_proposta': {str(k):str(v) for k,v in linhas.items()}, 'divergencias': divergencias,
            'equivalencias':equivalencias}, notas


def transicionar(caso_id, acao, motivo, usuario):
    exigir(acao in ('conferir', 'aprovar'), 'Ação inválida.')
    with transaction.atomic():
        caso = RegularizacaoFiscal.objects.select_for_update().get(pk=caso_id)
        autorizar(usuario, acao, caso.recibo.rede)
        motivo_valido(motivo)
        alvo = 'em_analise' if acao == 'conferir' else 'concluida'
        if caso.estado == alvo:
            return caso
        exigir(caso.estado == ('pendente' if acao=='conferir' else 'em_analise'), 'Estado incompatível com a ação.')
        exigir(caso.autor_id != usuario.pk, 'Conferência/aprovação exige responsável diferente do proponente.')
        prova, notas = validar(caso)
        exigir(not prova['divergencias'] or acao != 'aprovar',
               'Divergência de valor: fiscal/gestão deve decidir retificação ou anulação/reemissão; conclusão bloqueada.')
        documentos = {}
        for n in notas.values():
            c = conferir(n, caso.recibo.rede, cadeia=True)
            exigir(c['aprovada'], '; '.join(c['problemas']))
            if n.pk != caso.original_id:
                exigir(n.programa_entrega_id == caso.original.programa_entrega_id and
                       n.empenho_numero == caso.original.empenho_numero and n.empenho_id == caso.original.empenho_id,
                       'Programa/empenho da cadeia divergente: fornecer vínculo oficial e regularizar metadados.')
            documentos[str(n.pk)] = c['evidencia']
        prova['documentos'] = documentos
        prova['snapshot_original_hash'] = caso.recibo.hash
        prova['fonte_hash'] = caso.fonte_hash
        if acao == 'aprovar':
            exigir(caso.prova == prova, 'Dados/evidências mudaram após conferência: refazer análise.')
        caso.estado, caso.prova = alvo, prova
        caso.save(update_fields=['estado','prova'])
        HistoricoRegularizacao.objects.create(regularizacao=caso, autor=usuario, estado=alvo, motivo=motivo, prova=prova)
        return caso


def reabrir(caso_id, motivo, usuario):
    with transaction.atomic():
        caso=RegularizacaoFiscal.objects.select_for_update().get(pk=caso_id)
        autorizar(usuario,'conferir',caso.recibo.rede)
        motivo_valido(motivo)
        exigir(caso.estado=='em_analise','Somente análise pode ser devolvida para revisão.')
        caso.estado='pendente';caso.save(update_fields=['estado'])
        HistoricoRegularizacao.objects.create(regularizacao=caso,autor=usuario,estado='pendente',motivo=motivo)
        return caso
