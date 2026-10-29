"""Junta os registros históricos de todos os modelos numa linha do tempo única."""

from heapq import merge
from itertools import islice

from django.contrib.auth.models import User

from cooperados.models import (LancamentoCapital, ParcelaCapital, Admissao, Cooperado, Desligamento, Setor, DocumentoCooperado, GrupoCooperado, Propriedade, Representante, Talhao,
                                UnidadeProdutiva, VinculoUnidade)
from financeiro.models import Apuracao, RateioSobra, Categoria as CategoriaFinanceira, Conta, ItemOrcamento, LinhaExtrato, Movimento, Projeto
from assembleias.models import Cooperativa, Encontro, ItemPauta, Modelo, Presenca, Livro, ReuniaoPreparatoria
from fiscal.models import Configuracao as ConfiguracaoFiscal, ItemNota, Nota, Participante, ProdutoFiscal, RegraFiscal
from atendimento.models import Aviso, Ciencia, Mensagem, Solicitacao
from caderno.models import (Aplicacao, Ciclo, Colheita, Cultura, NotaInsumo, Ocorrencia, Operacao, OperacaoModelo,
                            ResponsavelTecnico, Reuniao, LoteEntregue)
from trator.models import (Configuracao, Equipamento, Manutencao, OrdemServico, PerguntaChecklist, Registro, Servico,
                           TipoServico, Vistoria)
from fornecimentos.models import (Comprador, Compromisso, Empenho, Fornecimento, ItemProgramado, Lancamento, NotaFiscal,
                                  PrecoProduto, Programa, RegraLimite, TabelaPreco)

from .models import Chamada, Cliente, ClienteProduto, Contrato, ItemPedido, MembroEquipe, Pedido, Produto

MODELOS = [Pedido, ItemPedido, ClienteProduto, Contrato, Chamada, Cliente, Produto, User, MembroEquipe,
           Cooperado, UnidadeProdutiva, VinculoUnidade, Propriedade, Talhao, Representante, DocumentoCooperado, GrupoCooperado,
           Fornecimento, NotaFiscal, Lancamento, TabelaPreco, PrecoProduto, Programa, RegraLimite,
           Compromisso, Comprador, Empenho, ItemProgramado, Solicitacao, Mensagem, Aviso, Ciencia,
           Servico, Equipamento, Manutencao, TipoServico, Configuracao,
           OrdemServico, Registro, PerguntaChecklist, Vistoria,
           Cultura, OperacaoModelo, Reuniao, Ciclo, Aplicacao, Operacao, Colheita, Ocorrencia, NotaInsumo,
           ResponsavelTecnico, LoteEntregue, Cooperativa, Encontro, ItemPauta, Modelo, Presenca,
           Setor, Admissao, Desligamento, ReuniaoPreparatoria, Livro, LancamentoCapital, ParcelaCapital,
           ConfiguracaoFiscal, RegraFiscal, ProdutoFiscal, Participante, Nota, ItemNota,
           Conta, CategoriaFinanceira, Apuracao, RateioSobra, Movimento, LinhaExtrato, ItemOrcamento, Projeto]
ACOES = {'+': 'Criou', '~': 'Alterou', '-': 'Removeu'}
LIMITE = 2000
# Campos que mudam sozinhos ou que não convém mostrar.
IGNORAR = {'password', 'last_login'}


def eventos_recentes(limite=LIMITE):
    fontes = [
        m.history.select_related('history_user').order_by('-history_date')[:limite]
        for m in MODELOS
    ]
    return list(islice(merge(*fontes, key=lambda r: r.history_date, reverse=True), limite))


def descrever(registro):
    """Texto legível de um registro: 'Alterou Pedido #0012: status: ativo → cancelado'."""
    modelo = registro.instance_type._meta.verbose_name
    alvo = f'{modelo} #{registro.id:04d}'
    try:
        alvo = f'{modelo} {registro.instance}'
    except Exception:
        pass

    detalhes = []
    if registro.history_type == '~' and registro.prev_record is not None:
        delta = registro.diff_against(registro.prev_record, excluded_fields=IGNORAR)
        for mudanca in delta.changes:
            detalhes.append(f'{mudanca.field}: {mudanca.old} → {mudanca.new}')
    elif registro.history_type == '+' and registro.instance_type is ItemPedido:
        detalhes.append(f'quantidade {registro.quantidade:g} a R$ {registro.preco:.2f}')

    if registro.history_change_reason:
        detalhes.insert(0, f'motivo: {registro.history_change_reason}')

    return {
        'quando': registro.history_date,
        'quem': registro.history_user,
        'acao': ACOES.get(registro.history_type, registro.history_type),
        'alvo': alvo,
        'detalhes': '; '.join(detalhes),
    }
