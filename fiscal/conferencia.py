"""
Conferência: a regra fiscal (e a nota) batem com o tipo de venda? Compara com o que a COOPEMA de fato emitiu nessa
operação no sistema anterior, com o destinatário, com a reforma tributária do ano e com o que a SEFAZ exige.

Cada aviso: {'nivel': 'ok' | 'atencao' | 'erro', 'texto': ...}.
"""

from decimal import Decimal, ROUND_HALF_UP

from django.utils import timezone

from .models import PRODUCAO, Configuracao, Participante, RegraFiscal

ROTULOS = {'cfop': 'CFOP', 'cst_icms': 'CST do ICMS', 'cst_pis': 'CST do PIS', 'cst_cofins': 'CST da COFINS',
           'cst_ibscbs': 'CST do IBS/CBS', 'classificacao_tributaria': 'classificação tributária do IBS/CBS',
           'pagamento': 'forma de pagamento', 'consumidor_final': 'consumidor final', 'finalidade': 'finalidade',
           'destinatario_tipo': 'tipo de destinatário'}
NOMES_IE = dict((str(k), v) for k, v in Participante.INDICADORES_IE)


REFORMA = ('cst_ibscbs', 'classificacao_tributaria')


def _maiuscula(texto):
    return texto[:1].upper() + texto[1:]


def _aviso(nivel, texto):
    return {'nivel': nivel, 'texto': texto}


def _valor_da_regra(regra, campo):
    valor = getattr(regra, campo)
    if campo == 'consumidor_final':
        return '1' if valor else '0'
    return str(valor)


def _descrever(campo, valor):
    if campo == 'consumidor_final':
        return 'sim' if valor == '1' else 'não'
    if campo == 'pagamento':
        return dict(RegraFiscal.PAGAMENTOS).get(valor, valor)
    if campo == 'destinatario_tipo':
        return valor.upper() or 'qualquer'
    return valor or '(vazio)'


def distribuicao(regra):
    """[(campo, rótulo, valor da regra, [(valor, %, é o da regra)])] do histórico, para a tela."""
    campos = (regra.historico or {}).get('campos', {})
    linhas = []
    for campo, rotulo in ROTULOS.items():
        contagem = dict(campos.get(campo) or {})
        if campo in REFORMA:  # notas de antes da reforma não têm o grupo IBS/CBS
            contagem.pop('', None)
        if not contagem:
            continue
        total = sum(contagem.values())
        atual = _valor_da_regra(regra, campo)
        valores = sorted(contagem.items(), key=lambda kv: -kv[1])
        linhas.append((campo, rotulo, _descrever(campo, atual),
                       [(_descrever(campo, v), round(100 * n / total), v == atual) for v, n in valores]))
    return linhas


def da_regra(regra):
    avisos = []
    historico = regra.historico or {}
    if not historico.get('notas'):
        avisos.append(_aviso('atencao', 'Não há notas desta operação no sistema anterior para comparar: confira com a '
                                        'contadora campo a campo.'))
    else:
        iguais = []
        for campo, rotulo, atual, valores in distribuicao(regra):
            nosso = next((p for v, p, e in valores if e), 0)
            outros = ', '.join(f'{v} em {p}%' for v, p, e in valores if not e)
            base = 'notas com IBS/CBS' if campo in REFORMA else 'notas'
            if nosso == 0:
                avisos.append(_aviso('atencao', f'{_maiuscula(rotulo)} "{atual}" nunca foi usado nas {base} desta '
                                                f'operação (usaram {outros}).'))
            elif nosso < 50:
                avisos.append(_aviso('atencao', f'{_maiuscula(rotulo)} "{atual}" foi usado em só {nosso}% das {base} '
                                                f'desta operação (as outras: {outros}).'))
            elif nosso < 100:
                avisos.append(_aviso('ok', f'{_maiuscula(rotulo)} "{atual}" em {nosso}% das {base} (também houve {outros}).'))
            else:
                iguais.append(rotulo)
        if iguais:
            avisos.insert(0, _aviso('ok', f'Igual a 100% das {historico["notas"]} notas desta operação (até '
                                          f'{historico.get("ultima", "")}): ' + ', '.join(iguais) + '.'))
    # Coerência interna
    entrada = regra.tipo == 0
    if entrada and regra.cfop[:1] not in '123':
        avisos.append(_aviso('erro', f'CFOP {regra.cfop} é de saída, mas a regra é de entrada.'))
    if not entrada and regra.cfop[:1] not in '567':
        avisos.append(_aviso('erro', f'CFOP {regra.cfop} é de entrada, mas a regra é de saída.'))
    if regra.cst_icms == '00' and not regra.aliquota_icms:
        avisos.append(_aviso('erro', 'ICMS tributado (CST 00) sem alíquota.'))
    if regra.cst_icms != '00' and regra.aliquota_icms:
        avisos.append(_aviso('atencao', f'Alíquota de ICMS {regra.aliquota_icms}% não tem efeito no CST {regra.cst_icms}.'))
    if regra.cst_icms in ('40', '41', '50', '51') and not regra.observacao_icms:
        avisos.append(_aviso('atencao', 'Operação sem ICMS e sem o texto legal (observação do ICMS) que a justifica.'))
    if regra.pagamento == '99' and not regra.descricao_pagamento:
        avisos.append(_aviso('erro', 'Forma de pagamento "Outros" exige a descrição.'))
    if entrada and regra.funrural == 0 and regra.destinatario_tipo == 'cpf':
        avisos.append(_aviso('atencao', 'Entrada de produtor pessoa física sem o FUNRURAL informado.'))
    cfg = Configuracao.atual()
    ano = timezone.localdate().year
    if not cfg.informar_ibscbs:
        avisos.append(_aviso('atencao', 'As notas estão saindo sem o grupo IBS/CBS da reforma tributária (Configuração).'))
    elif cfg.reforma_ano != ano:
        avisos.append(_aviso('erro', f'As alíquotas de IBS/CBS da Configuração são de {cfg.reforma_ano}: atualize para {ano}.'))
    if not regra.conferida:
        avisos.append(_aviso('atencao', 'Regra ainda não conferida pela contadora: só vale em homologação (teste).'))
    return avisos


def da_nota(nota):
    """Avisos da regra mais os do destinatário, itens e referências desta nota."""
    regra, p = nota.regra, nota.participante
    avisos = [a for a in da_regra(regra) if a['nivel'] != 'ok']
    if nota.ambiente == PRODUCAO and not regra.conferida:
        avisos = [a if 'não conferida' not in a['texto'] else _aviso('erro', a['texto']) for a in avisos]
    aceitos = [c.strip() for c in regra.destinatario_ie.split(',') if c.strip()]
    if aceitos and str(p.indicador_ie) not in aceitos:
        esperado = ' ou '.join(NOMES_IE.get(c, c) for c in aceitos)
        avisos.append(_aviso('atencao', f'{p} está como "{NOMES_IE.get(str(p.indicador_ie))}", mas nesta operação o '
                                        f'destinatário costuma ser: {esperado}. Confira o cadastro ou a operação.'))
    if regra.destinatario_tipo == 'cpf' and p.cnpj() or regra.destinatario_tipo == 'cnpj' and not p.cnpj():
        avisos.append(_aviso('atencao', f'A operação é para {regra.destinatario_tipo.upper()}, e {p} tem '
                                        f'{"CNPJ" if p.cnpj() else "CPF"}.'))
    if p.indicador_ie == Participante.CONTRIBUINTE and not p.ie:
        avisos.append(_aviso('erro', f'{p} é contribuinte do ICMS e está sem inscrição estadual.'))
    if p.uf != Configuracao.atual().uf and not regra.cfop_interestadual:
        avisos.append(_aviso('erro', f'Destinatário de {p.uf}: a regra não tem CFOP para outro estado.'))
    sem_ncm = [str(i.produto) for i in nota.itens.select_related('produto') if not hasattr(i.produto, 'fiscal')]
    if sem_ncm:
        avisos.append(_aviso('erro', 'Produto sem NCM: ' + ', '.join(sem_ncm)))
    if not nota.itens.exists():
        avisos.append(_aviso('erro', 'A nota não tem itens.'))
    if regra.exige_referencia and not nota.lista_de_referencias() and not nota.referencias_produtor.exists():
        avisos.append(_aviso('erro', 'Falta a nota do produtor referenciada (aba Referências).'))
    if not avisos:
        avisos.append(_aviso('ok', 'Nada a observar: a nota bate com a operação e com o histórico.'))
    return avisos


def _q(valor):
    return Decimal(valor).quantize(Decimal('0.01'), ROUND_HALF_UP)


def impostos(nota):
    """Resumo dos tributos da nota, como no demonstrativo (sem montar o XML)."""
    regra, cfg = nota.regra, Configuracao.atual()
    total = sum((i.valor_total() for i in nota.itens.all()), Decimal('0'))
    fator = (100 - regra.reducao_ibscbs) / 100
    tributado = regra.cst_icms == '00'
    return {
        'total': total,
        'base_icms': total if tributado else Decimal('0'),
        'valor_icms': _q(total * regra.aliquota_icms / 100) if tributado else Decimal('0'),
        'isentas_icms': total if regra.cst_icms in ('40', '41', '50') else Decimal('0'),
        'outras_icms': total if regra.cst_icms in ('51', '90') else Decimal('0'),
        'pis': _q(total * regra.aliquota_pis / 100) if regra.cst_pis in ('01', '49', '99') else Decimal('0'),
        'cofins': _q(total * regra.aliquota_cofins / 100) if regra.cst_cofins in ('01', '49', '99') else Decimal('0'),
        'ibscbs': cfg.informar_ibscbs, 'base_ibscbs': total, 'reducao': regra.reducao_ibscbs,
        'ibs_uf': (cfg.aliquota_ibs_uf, _q(total * cfg.aliquota_ibs_uf * fator / 100)),
        'ibs_mun': (cfg.aliquota_ibs_mun, _q(total * cfg.aliquota_ibs_mun * fator / 100)),
        'cbs': (cfg.aliquota_cbs, _q(total * cfg.aliquota_cbs * fator / 100)),
        'cst_ibscbs': regra.cst_ibscbs, 'classificacao': regra.classificacao_tributaria, 'ano': cfg.reforma_ano,
    }
