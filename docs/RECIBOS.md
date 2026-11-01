# Recibos de entrega às escolas (emissão)

App `recibos`, branch `feat/recibos-emissao`. Emissão apenas: gestão dos recibos assinados, escaneados e protocolados
é o módulo seguinte (G). **Nada foi publicado nem implantado**: o modelo municipal nasce em *rascunho* (só prévia).

## 1. Fontes usadas

| Fonte | Situação | Uso |
|---|---|---|
| PDF municipal (A4, 3 vias, semana 05/10/2026, recibo 6194, EMEF Professora Olenca Valente) | recebido nesta conversa | medidas do layout e comparação visual |
| `Recibos - 26-10.xlsx` (CRONOGRAMA, RECIBOS, EJA, PEDIDOS, PREÇO, CADASTROS) | recebido | regras, importação e **gabarito**: os 102 recibos emitidos no ensaio foram conferidos contra os blocos que o Excel calculou |
| XLSX individuais da SMED (um por produto e programa, com multiplicadores e cronograma; e-mails de 24/08 e 24/09/2026) | **não recebidos** | leitor não implementado |
| Documentos Word de cancelamento (ex.: semana 26/10) | não recebidos | lançados à mão na tela da entrega, com motivo e fonte |
| PDF/XLSX do recibo **estadual** | **não recebido** | modelo estadual fica *aguardando modelo* |
| PDF original de recibo EMEI e EJA | não recebido | só a EMEF tem comparação visual com o original |

## 2. O que já existia e foi reaproveitado

`pedidos.Produto` (itens), `fornecimentos.Comprador`/`Programa` (rede ↔ comprador/programa), `fiscal.ProgramaEntrega`
(consolidação para NF-e, opcional na modalidade), `pedidos.Cliente` (colégios estaduais: vínculo opcional da escola),
`simple_history` (auditoria), perfis de `pedidos/perfis.py`. Não existiam: escolas municipais (os 42 `Cliente` são
colégios estaduais com login), rotas, programação por escola, preços contratados por rede, numeração de recibos.
O `pedidos/recibo.py` antigo é o "recibo de pedido" do colégio e não foi alterado.

## 3. Campo do recibo → origem → validação

| Campo | Origem | Validação / bloqueio |
|---|---|---|
| Cabeçalho (COOPEMA … 18.028.147/0001-55) | `ModeloRecibo.configuracao.cabecalho` | fixo por versão do modelo |
| Número empenho e ano | `DocumentosSemana.empenhos` (rede, semana, modalidade) ← coluna "Nº EMPENHOS" da aba PEDIDOS | vazio → pendência, não emite |
| NF | `DocumentosSemana.notas` ← coluna "NOTAS FISCAIS" | vazio → pendência (nunca inventa número). **Gate fiscal (01/11/2026):** cada NF informada precisa estar conferida no sistema (`conferir_documentos`: existe, autorizada, destinatário, empenho e programa da NF-e da modalidade); senão é pendência e não emite. NF ausente do sistema (ex.: 32565541–46) bloqueia. |
| Semana / Data | `Entrega.data` ← "SEMANA" (DE4) | — |
| Rótulo da via | `configuracao.vias` (ESCOLA, SMED, EMPRESA) | — |
| Nº RECIBO | `Recibo.numero` (ver §5) | único por rede; nunca reaproveitado |
| Escola | `Escola.nome` (oficial) | nome da planilha só casa por nome exato ou alternativo **confirmado** |
| Endereço/fone | `Escola.endereco` ← CADASTROS col. C | — |
| Nº Rota | `Entrega.rota` (efetiva) ← rota do vínculo ou da escola | sem rota → pendência |
| Produtos (linhas) | produtos da semana na rede, na ordem da aba PEDIDOS | produto não cadastrado → pendência de importação |
| Marca X na coluna | `Modalidade.coluna_recibo` (nunca pelo nome da escola) | modalidade sem coluna → pendência |
| Quantidade | `ItemEntrega.quantidade` (ajustada; a original fica guardada) | > 0 gera recibo; zero não |
| Unidade e valor unitário | `PrecoRede` vigente na data | sem preço com quantidade → pendência |
| Total | quantidade × preço, `Decimal`, arredondamento meio-para-cima em centavos | — |
| Data, Ass., Carimbos, OBS | modelo | — |

## 4. Modelo de dados (migrations `recibos/0001` e `0002`, só tabelas novas)

Rede · Rota · Modalidade (coluna, rótulos de planilha, programa NF-e) · Escola · NomeAlternativo (confirmado por quem) ·
VinculoModalidade (N:N com validade, ordem no roteiro, rota da modalidade) · PrecoRede (vigência) · Importacao (arquivo,
SHA-256) · Entrega/ItemEntrega (original × ajustada, fonte, motivo) · DocumentosSemana · ModeloRecibo (versão, status,
renderizador, configuração) · SequenciaRecibo · NumeracaoSemana · Recibo (cópia congelada + hash).
A `0002` cria só: as duas redes, as seis modalidades do CADASTROS com a coluna que o recibo usa, o modelo municipal v1
**em rascunho** e o estadual v1 **aguardando modelo**. Escolas, preços, numeração e empenhos vêm das planilhas.

## 5. Numeração (regra encontrada no Excel)

O número é a **posição da linha escola–modalidade no roteiro**: cada semana reserva um bloco do tamanho do roteiro (104
linhas em 26/10: 6505 a 6608); escola sem entrega deixa o número vago. Confere com o PDF de 05/10 (6194 = 6506 − 3 × 104).
Modo `roteiro` é o padrão; `sequencial` existe como alternativa. Recibo anulado não libera o número: o novo vai para
depois do bloco (decisão pendente D3).

## 6. Resultado do ensaio com a planilha real (banco temporário, nada em produção)

- 104 linhas do roteiro importadas (98 escolas: 6 escolas recebem também EJA, confirmadas como a mesma escola).
- 77 nomes da aba PEDIDOS não batem com o CADASTROS (abreviados: "E.M.E.F. Antônio A. de Almeida"). A 1ª sugestão
  acertou 76; a errada ("CEI Santo Aníbal" → sugeriu "CEI Recanto Encantado"; certo: "CEI Rocacionista - Padre Aníbal")
  mostra por que a confirmação humana é obrigatória.
- 102 recibos emitidos e comparados campo a campo com os blocos RECIBOS/EJA do Excel: número, rota, empenho, escola,
  produtos, quantidades, colunas e totais **iguais**. Diferenças restantes são do Excel: TEMPERO VERDE com preço `#N/A`
  (a aba PREÇO chama "TEMPERO") e a NF da EMEF Bilíngue para Surdos (ver D5). As 3 linhas sem entrega não geraram recibo.

## 7. Comparação visual (EMEF, semana 05/10)

Mesmos dados do PDF original, renderizados pelo `municipal_gravatai_v1`: as 45 linhas horizontais e 11 verticais da
grade coincidem (desvio ≤ 0,6 pt); posição vertical de todo texto ≤ 0,34 pt; nenhum texto cortado; uma folha A4 retrato
com as três vias. Diferenças conhecidas:
- **Fonte:** o original usa Trebuchet MS Bold (não existe no servidor e não pode ser copiada do PDF). Usada a
  Helvetica-Bold comprimida a 94%; larguras ficam até ~5% diferentes. Com licença da Trebuchet, basta apontar o TTF em
  `configuracao.fonte_ttf` (ou `RECIBOS_FONTE_TTF`).
- **Logo:** `pedidos/static/pedidos/logo-completa.jpg` no mesmo retângulo do original.
- **"Nº RECIBO" na VIA EMPRESA:** o original não imprime o rótulo na 3ª via; aqui as três vias são iguais (exceto o
  rótulo da via), como pedido. Confirmar (L1).
- EMEI e EJA: sem PDF original; gerados com o mesmo layout e conferidos contra os valores do Excel.

## 8. Decisões que dependem da COOPEMA (nada disto foi presumido em produção)

- **D1 — rótulos da aba PEDIDOS:** "ABEMGRA" = Filantrópica I? (as 8 escolas do grupo estão como Filantrópica I no
  CADASTROS), "FILANTÓPICAS II" (com erro de digitação) = Filantrópica II, "EMEIS" e "FILANTRÓPICAS" na coluna de
  empenhos. Cadastrar em *rótulos nas planilhas* de cada modalidade.
- **D2 — rotas:** o CADASTROS tem 6 rotas (a 6ª com 14 linhas), não 5.
- **D3 — numeração:** confirmar a regra do bloco por roteiro e o número do recibo reemitido depois de anulação.
- **D4 — nome no recibo EJA:** o Excel imprime "EMEF X - EJA"; o sistema imprime o nome oficial da escola e marca EJA.
- **D5 — EMEF Bilíngue para Surdos:** no Excel sai marcada QUILOMBOLA com a NF da EMEF; o sistema usa a NF da modalidade.
- **D6 — TEMPERO VERDE:** a aba PREÇO o chama "TEMPERO"; sem preço confirmado o recibo fica pendente.
- **D7 — unidade:** o recibo usa a unidade do preço contratado (BRÓCOLIS KG, ESPINAFRE UN), não a do cadastro de produtos.
- **D8 — permissões:** emitir/importar/preparar = administrador e administrativo; anular = gestão; publicar modelo =
  administrador; ver = gestão, conselho fiscal, administrativo, tesoureiro.
- **L1 — validação visual:** a COOPEMA confere a prévia impressa (EMEF, EMEI, EJA) antes de publicar o modelo.

## 9. O que NÃO foi feito

Leitor das planilhas individuais da SMED (multiplicadores e cronograma por data), parser de Word, layout estadual,
gestão de recibos assinados/escaneados, protocolo e cobrança. Tabela longa: variante controlada (vias inteiras, nunca
partidas, aviso e confirmação explícita antes de emitir), ainda não validada com o operador.

## 10. Ativar quando aprovado (não feito)

1. Backup restaurável; `migrate` (só cria tabelas); 2. importar CADASTROS e confirmar os nomes parecidos; 3. cadastrar
preços (PrecoRede), rótulos (D1), numeração (próximo número e modo); 4. importar a semana e conferir pendências;
5. **validar a prévia impressa** e só então publicar o modelo municipal v1.
