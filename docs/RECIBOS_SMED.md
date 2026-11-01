# Importação das planilhas originais da SMED

Continuação do módulo `recibos` (branch `feat/recibos-emissao`). A planilha consolidada da COOPEMA (`PEDIDOS` +
`CADASTROS`) continua aceita como alternativa; o caminho principal passa a ser o que a SMED manda por e-mail.

## 1. Regras: arquivo → grupo → produto → unidade → coluna → datas → escolas → destino

| Etapa | Regra (`recibos/smed.py`, `recibos/smed_servicos.py`) |
|---|---|
| Arquivo | .xlsx avulso ou dentro de .zip (só .xlsx; sem caminhos; sem zip dentro de zip; ≤ 80 planilhas, 8 MB cada, 60 MB no total, compressão ≤ 60:1). Guardado como veio, com SHA-256. O mesmo arquivo de novo não é importado (nem dentro do lote). |
| Grupo | Célula ao lado de "PRODUTO" (EMEIS, EMEFS, EJA, ABEMGRA, FILANTRÓPICAS II, QUILOMBOLAS). O título "Planilha de Entrega de Gêneros …" só é conferido (no `EJA TEMPERO VERDE` o título diz EMEFS: vale a tabela, com aviso). Grupo → modalidade só pelos *rótulos nas planilhas* cadastrados; sem rótulo = pendência (ABEMGRA não vira Filantrópica I sozinha). |
| Produto | Célula abaixo de "PRODUTO" → cadastro de produtos por nome exato ou nome confirmado (`NomeProduto`). |
| Unidade | "QUANTIDADE (KG / UNIDADE / UNIDADES / MOLHO / MOLHOS)" → KG, UN, MOLHO. Sem unidade no cabeçalho: a do cronograma, com aviso. Desconhecida: pendência. No recibo vale a unidade do preço; unidade da SMED diferente só passa com equivalência explícita no preço (`unidades aceitas`). |
| Coluna | Linha logo acima do cabeçalho com "n X". Cada coluna tem valores **próprios** por escola; lê-se a célula, nunca se multiplica. |
| Datas | "CRONOGRAMA DE ENTREGA": cada data com "ENTREGA DE <total> <unidade>". A coluna da data é a ÚNICA cuja soma bate exatamente (±0,005) com o total. Duas colunas, nenhuma, só por arredondamento (±1) ou quantidade fracionada em produto contado → **PENDENTE DE CONFERÊNCIA**: a pessoa escolhe coluna e arredondamento (valor armazenado ou inteiro mais próximo), com motivo, e a decisão fica registrada. Data fora da competência do lote: pendência. |
| Escolas | Nome exato ou nome alternativo confirmado. Sugestões (nome parecido) só para a pessoa conferir. Escola sem vínculo com a modalidade: pendência. |
| Destino | Prévia: linhas (data, escola, modalidade, produto, quantidade, unidade, coluna, célula, arquivo, versão) e diferença com a programação (novo / alterado / inalterado / excluído). Aplicar (permissão `recibos.aprovar`) grava `Entrega`/`ItemEntrega` com quantidade original = ajustada e a origem estruturada (importação, multiplicador, unidade e valor armazenado da planilha). |
| Revisão | Planilha do mesmo grupo × produto × competência = nova versão. A comparação mostra o escopo por data. Ao aplicar: só as datas da planilha nova (padrão) ou o cronograma inteiro (datas que sumiram são zeradas). Exige motivo. Entrega com recibo emitido ou com ajuste manual não é sobrescrita (conflito). |
| Alterações da semana | Documento guardado com hash; cada determinação lançada à mão (cancelar produto, reduzir por fator, quantidade fixa, cancelar a escola, só observar), proposta até aplicar; descartar não tem efeito. Original preservado em `quantidade_original`. |

## 2. Validação com os anexos reais (outubro/2026)

Feita num banco temporário (nenhum dado de produção). Script: teste `PontaAPontaRealTests` (roda com
`RECIBOS_SMED_FONTES=<pasta extraída do pacote>`). Hash dos 32 arquivos conferidos contra o `MANIFESTO_SHA256.txt`.

- **28 planilhas**, 6 grupos (ABEMGRA 4, EJA 6, EMEFS 4, EMEIS 5, FILANTRÓPICAS II 4, QUILOMBOLAS 5); 57 datas de
  cronograma, **54 com coluna automática** (soma exata). Pendentes: as 3 datas de `EMEFS ALFACE` (1 X soma 914,667;
  cronograma anuncia 915; 50 escolas com valores fracionados como 35,555…).
- `EMEIS BRÓCOLIS` 26/10: coluna `2 X`, total 114 kg; Barnabé **7 kg**, Favo de Mel **15 kg** (não 8×2).
- `EJA TEMPERO VERDE`: 6 escolas, **30 molhos**, só 26/10; título diz "EMEFS" (aviso).
- `Filantrópicas II BETERRABA`: cabeçalho sem unidade; tirada do cronograma (KG).
- `EMEFS BATATA DOCE`: o original tem a data **04/05/2026** (dia e mês trocados); a correção de 30/09 traz
  **05/10/2026**, com as mesmas 56 escolas e quantidades. A correção é da data, de um cronograma de uma data só: não
  há outras datas a preservar. O original fica pendente (data fora de outubro) e é descartado com motivo; a correção
  entra como versão 2 com a comparação "04/05 removida, 05/10 nova".
- Nomes: 75 nomes das planilhas não batem com o cadastro (abreviados); a 1ª sugestão acertou 74. A errada,
  "CEI Santo Aníbal" → "CEI Recanto Encantado" (certo: "CEI Rocacionista - Padre Aníbal"), confirma que a ligação é humana.
- **Programação de 26/10 depois do documento de 21/10: 180 linhas, idênticas ao `Recibos - 26-10.xlsx`.** As
  diferenças entre a importação direta (184 linhas) e o consolidado são, todas: (a) ALFACE das EMEFs — a COOPEMA
  arredondou cada escola ao inteiro mais próximo (35,56→36; 8,89→9; 3,56→4); (b) as 10 determinações do documento
  (7 cancelamentos, 1 redução à metade, 3 quantidades fixas: Mercedes 3 kg de beterraba, João Goulart e N. S. Aparecida
  0,5 kg de brócolis). Nenhum valor foi forçado.
- Emissão em seguida: 96 recibos com **números iguais aos do Excel**; os 6 da EJA ficam pendentes por falta de preço de
  TEMPERO VERDE (a aba PREÇO só tem "TEMPERO"). Bonsucesso e Jerônimo não recebem recibo (alface cancelada).

## 3. Situação

| | |
|---|---|
| IMPLEMENTADO | leitor das planilhas da SMED; lote (upload/zip, hash, revisão, descarte, decisão de coluna, confirmação de escola e produto, prévia com diferenças e escopo, aprovação); alterações da semana; unidade × preço; consolidação por programa da NF-e com alertas; migração `recibos/0003` (aditiva) |
| TESTADO | 35 testes novos (29 sintéticos, sempre; 6 com os anexos reais, quando `RECIBOS_SMED_FONTES` aponta a pasta) — suíte completa: 617, todos passando |
| APROVADO PELO OPERADOR | **não**: nada foi conferido pela COOPEMA |
| INTEGRADO | não: branch `feat/recibos-emissao`, sem merge na `main` |
| EM PRODUÇÃO | **não** |

## 4. Pendências para a COOPEMA

- **ALFACE (EMEFS):** confirmar a regra de arredondamento (o consolidado usa o inteiro mais próximo; nada é aplicado sem
  a decisão registrada por data).
- **Rótulos dos grupos:** EMEFS→EMEF, EMEIS→EMEI, ABEMGRA→Filantrópica I, FILANTRÓPICAS II→Filantrópica II (no ensaio,
  configurados à mão; em produção, só depois da confirmação).
- **Unidade MOLHO × UN** (espinafre, tempero): declarar a equivalência no preço ou mudar a unidade do recibo.
- **Preço do TEMPERO VERDE** e programas da NF-e por modalidade (hoje nenhuma modalidade tem programa: alerta).
- Empenhos e NFs da semana continuam sendo lançados (não estão nas planilhas da SMED).
- Validação da impressão municipal (modelo ainda em rascunho) e as decisões D1–D8 de `docs/RECIBOS.md`.
