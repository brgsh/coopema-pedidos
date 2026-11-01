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
| TESTADO | ver §5 (rodada de 01/11) |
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


## 5. Rodada de validação operacional (01/11/2026)

### O que mudou
- **Conferência do lote:** a escolha de coluna não tem valor pré-selecionado; para cada data pendente a tela mostra, por
  escola, a célula, o valor bruto e o inteiro mais próximo (proposta), com totais bruto, arredondado e anunciado.
  A diferença aparece; nunca é redistribuída entre escolas.
- **Arredondamento** por escola só é aceito para produto em UN (KG e MOLHO recusados no serviço). Critério da proposta:
  meio para cima (`ROUND_HALF_UP`), registrado na decisão; não é regra permanente.
- **Sugestões de escola:** palavras distintivas (não "EMEF", "Santo", "Professora"…) e prioridade para escolas que já
  recebem na modalidade da planilha; mostra id, modalidades, endereço, nota e **risco de homônimo**. No corpus real a
  1ª sugestão acertou 75 de 75 (inclusive "CEI Santo Aníbal" → "CEI Rocacionista - Padre Aníbal"); continua exigindo
  confirmação.
- **Decisões pendentes** (tela, permissão nova `recibos.configurar` = gestão): grupo da planilha → modalidade (com
  sugestão e o aviso "confira o contrato"), modalidade → programa da NF-e, preço contratado (opcionalmente por modalidade;
  o preço de uma modalidade nunca é usado em outra) e equivalência de unidade por preço (KG nunca convertido).
  Tudo com autor e motivo no histórico.
- **Trilha da semana** (tela e CSV): SMED bruto → opção humana → alterações → programado final → recibo.
- **Prévia:** item com quantidade e sem preço mostra "SEM PREÇO" nas três vias.
- Migração `0004` (preço por modalidade) e correção do nome da `0002`.

### Resultados com o corpus real (`/home/pedro/analises/recibos_fontes_smed_2026-10`, somente leitura)
- 28 planilhas, 6 grupos, 57 datas: 54 automáticas, 3 pendentes (alface EMEFS).
- Programação de 26/10 = consolidado (180 linhas, 0 diferenças). 102 recibos esperados em **5 rotas efetivas**
  (26/18/20/18/20); 96 emitidos com a numeração do Excel; 6 da EJA bloqueados por falta de preço de TEMPERO VERDE.
- EMEF Antônio Aires de Almeida: **6591 = linha EMEF, rota 3**; **6607 = linha EJA, rota 4** — exatamente como o
  CADASTROS; as linhas antigas do roteiro usam só rota 3 (confirmar a rota 4 do EJA).
- PDF: grade igual ao gabarito do corpus (45 + 11 linhas, desvio ≤ 0,6 pt), texto ≤ 0,34 pt na vertical, sem cortes;
  lote de 96 recibos com 96 páginas, três vias e número único (repetido nas três vias) em cada; prévia com marca d'água.
- Corrida real (`scripts/verificar_concorrencia_recibos.py`, 3 execuções): aprovar o mesmo lote duas vezes → um efeito;
  emitir a mesma semana duas vezes → números únicos.
- Artefatos em `/home/pedro/analises/recibos_validacao_2026-11-01/` (trilha CSV, consolidações e pendências, PDFs).

### Preço do TEMPERO VERDE (investigação, só leitura)
Não há preço para a SMED no sistema. Existem: contrato estadual R$ 3,16 (colégios), NF-e para Porto Alegre R$ 29/kg, e
na planilha da COOPEMA a aba PREÇO tem "TEMPERO" UN R$ 3,72 (nome diferente). As NF-e da semana de 26/10 (32565541+)
ainda não estão no banco. Nenhum desses valores foi usado: o preço precisa ser informado com a fonte.

### Decisões que dependem da COOPEMA
1. **Alface EMEFS:** confirmar arredondamento por escola (inteiro mais próximo, meio para cima) ou outra regra.
2. **Rótulos:** EMEFS→EMEF, EMEIS→EMEI, ABEMGRA→Filantrópica I, FILANTRÓPICAS II→Filantrópica II (conferir contrato).
3. **Programa da NF-e** de cada modalidade (hoje nenhuma tem; consolidação fiscal mostra "sem programa").
4. **Unidade:** ESPINAFRE e TEMPERO em MOLHO × preço em UN (as NF-e já emitidas para Gravataí faturam espinafre em UN).
5. **Preço do TEMPERO VERDE** para a SMED (valor, unidade, vigência, fonte).
6. **Rota 4** do EJA da EMEF Antônio Aires de Almeida.
7. **Empenhos e NFs** da semana (não estão nas planilhas da SMED).
8. **Validação impressa** do modelo municipal e decisões D1–D8 de `docs/RECIBOS.md`.

### Erros de software encontrados e corrigidos nesta rodada
- Migração de dados gravada como `0002.py` (nome corrigido; nunca aplicada fora de bancos temporários).
- Sugestão errada para "CEI Santo Aníbal" (algoritmo de sugestão refeito).
- Prévia sem indicação de item sem preço.


## 6. Fechamento operacional (01/11/2026, segunda rodada)

### Mudanças
- Marca d'água da prévia: **"PRÉVIA — NÃO VÁLIDO"**; "SEM PREÇO" em vermelho sobre fundo rosado nas três vias.
  Recibo pendente não sai por emitir nem por imprimir (só emitidos); a prévia marcada continua disponível.
- **Empenhos e NFs** (tela nova, `recibos.preparar` registra): por semana e modalidade, com fonte e autor. Cada NF é
  conferida contra as notas do sistema (existe, autorizada, empenho, programa da NF-e); NF não localizada fica
  **pendente**; programa não é igualado por nome. Migração `0005` (campos `fonte` e `registrado_por`).
- Simulação da alface com a coluna **consolidado histórico** (da planilha da semana recebida, aplicada ou não).
- **Rotas a conferir:** vínculos cuja rota difere da rota da escola. Regra: rota do vínculo escola + modalidade;
  a entrega pode trocar só naquela data. A lista não afirma erro.

### Resultados (corpus real, banco temporário)
- 26/10: **102 recibos esperados** (102 entregas escola × modalidade; 98 escolas físicas, 6 delas com EJA), **96 emitidos**
  com números iguais ao Excel, **6 EJA bloqueados** só por "TEMPERO VERDE: sem preço contratado".
- Conferência de NFs de 26/10: as 6 NFs da planilha (32565541–32565546) **não estão no sistema** (o maior número
  importado é 32565540) → pendentes, não tratadas como conferidas.
- Prévias A4: EMEF (1 folha) e EJA (6 folhas, "SEM PREÇO" nas três vias de cada).
- Testes do corpus executados como usuário `pedro` (não root): o processo não consegue escrever no corpus
  (verificado: escrita negada); manifesto 32/32 antes e depois.
- Evidências de preço e unidade: `/home/pedro/analises/recibos_validacao_2026-11-01/EVIDENCIAS_PRECO_E_UNIDADE.md`.

### Comparação visual com o PDF original (EMEF 05/10)
Igual: folha A4 retrato, três vias por folha, 45 linhas horizontais e 11 verticais (desvio ≤ 0,6 pt), posição vertical
de todo texto (≤ 0,34 pt), Data/Ass/OBS/Carimbos (≤ 0,3 pt), menor corpo de letra 6,2 pt, nenhum texto cortado,
uma página por recibo. Diferenças concretas:
1. Fonte Helvetica comprimida a 94% no lugar da Trebuchet MS: larguras de palavra entre −13% e +9% ("18,0" mais
   estreito; "BETERRABA" mais largo); o título centralizado começa em x = 116 em vez de 108.
2. Traço da assinatura um pouco mais escuro/espesso.
3. Logo: arquivo do sistema, não a imagem embutida no PDF original.
4. A 3ª via (EMPRESA) mostra o rótulo "Nº RECIBO" (no original só o número).
5. Legibilidade após impressão física não foi verificada (só em tela, 300 dpi): depende da COOPEMA imprimir a prévia.

## 7. Decisões do gestor de 01/11/2026 (o que foi implementado e onde)

| Decisão | Implementação | Escopo / o que NÃO faz |
|---|---|---|
| Alface EMEFS: coluna 1 X, inteiro por escola, meio para cima | `smed_servicos.aplicar_regra_alface_emefs(importacao, usuario)`: grava `DecisaoColuna` (1 X, `INTEIRO`, motivo citando a decisão, operador) nas datas pendentes e nas automáticas da 1 X com fração. O item guarda o bruto (`quantidade_fonte`) e o arredondado (`quantidade`). | Só planilha ALFACE do grupo EMEFS, ainda não aplicada. Data automática em outra coluna (2 X) fica como está. Nada é redistribuído; recibo emitido não muda. |
| Rótulos de grupo → modalidade | `manage.py aplicar_decisoes_gestor` (simulação por padrão; `--executar --usuario`) via `confirmar_rotulo`, com histórico. | Mapeamento operacional. **Não** define programa fiscal da NF-e (segue vazio e bloqueia a emissão). |
| 1 MOLHO = 1 UN | `EQUIVALENCIAS_APROVADAS` (rede SMED Gravataí × ESPINAFRE, TEMPERO VERDE); `aceitar_unidade` recusa qualquer outro par/produto/rede. | Vale só sobre preço já cadastrado; não cria nem supre preço (TEMPERO VERDE segue sem preço). |
| Antônio Aires: rota 3 em EMEF e EJA | `smed_servicos.definir_rota_do_vinculo` (histórico; entregas sem recibo que seguiam a rota antiga acompanham; emitidas e trocas manuais ficam) e o mesmo comando com `--escola-aires=ID` (chave interna; sem ID só lista candidatas). | Rota-padrão da escola e as demais escolas não mudam. Reimportar o cadastro não volta a rota (o vínculo existente não é sobrescrito). |
| Numeração sem volta | `SequenciaRecibo.save` recusa "próximo" ≤ maior número emitido/anulado ou reservado em bloco de semana. | O início real não foi escolhido: o Excel de 26/10 usou 6505–6608 (RECIBOS 6505–6602, EJA 6603–6608, sem repetição nem lacuna); falta confirmar o último número impresso depois de 26/10. |
| Modelo municipal 3 vias A4 | Sem mudança: prévia disponível; modelo segue **rascunho** até a conferência física. | Modelo estadual não existe. |
