# COOPEMA — Sistema de Pedidos

Sistema web para os clientes da COOPEMA fazerem os pedidos semanais dentro do que contrataram.

Endereço: https://pedidos.bastosborges.adv.br

## Como funciona

| Quem | O que faz |
|---|---|
| Cliente | Vê seus produtos com quantidade contratada, consumida e saldo. Faz **um pedido por semana**, que pode alterar ou cancelar (com motivo) até quarta 22h. Baixa o recibo em PDF. |
| Admin | Painel da entrega (o que separar, quem não pediu), cadastros de clientes, produtos e equipe, pedidos de qualquer cliente (inclusive fora do prazo), relatórios em Excel, auditoria. |

Regras:
- Pedidos de **segunda 00h00 até quarta 22h00** (horário de Brasília). Admin não tem prazo.
- Entrega na **segunda-feira seguinte** ao pedido.
- Saldo = contratado − soma dos pedidos ativos. Cancelar devolve o saldo.
- Fora do prazo o cliente é orientado a escrever para coopemars@gmail.com com assunto PEDIDOS.

### Contratos e cotas
Cada colégio tem o seu **contrato** (número, vigência, PDF assinado) com as suas **cotas**: quanto pode pedir de
cada produto e a que preço. O saldo conta só os pedidos com entrega dentro da vigência.

Os contratos do mesmo edital ficam numa **chamada pública** (Cadastros → Contratos), onde se trabalha em lote:
1. **+ Chamada pública** com nome e vigência.
2. **Adicionar colégios**: marca os colégios e cria um contrato para cada um.
3. **Baixar planilha de cotas**: preencha no Excel o nº do contrato, as quantidades e o preço de cada produto.
   **Enviar planilha**: se houver erro, nada é alterado e o sistema lista o que corrigir.
4. **Produtos e preços**: muda o preço de um produto para todos os colégios da chamada.
5. No ano seguinte: **+ Chamada pública** com as novas datas e "Renovar a partir de" a chamada anterior.

O PDF do contrato assinado é anexado em "Editar" na tela do contrato.

### AF (Autorização de Fornecimento)
Opcional, por pedido. O colégio pode anexar ao fazer o pedido ou depois, em "Meus pedidos"; a COOPEMA também, na
tela de pedidos do colégio. O nº da AF aparece no recibo, na guia e na planilha.

### Guias de entrega
No Painel, **Guias de entrega** gera um PDF com uma página por escola da próxima entrega (ou 2 vias por escola),
para imprimir e colher a assinatura de quem recebe.

### Cadastrar um cliente novo
1. Cadastros → Produtos: confira se os produtos existem, com unidade e preço padrão.
2. Cadastros → Clientes → *+ Novo cliente*: preencha os dados, o usuário (a senha já vem sugerida)
   e marque os produtos com a quantidade contratada.
3. Na tela seguinte, envie o acesso pelo WhatsApp ou copie a mensagem.

### Importar produtos e clientes de planilha
Salve a planilha como texto separado por TAB (veja os modelos em `dados/`) e rode no servidor:
```bash
cd /opt/coopema-pedidos && sudo -u coopema bash -c 'set -a; . /etc/coopema-pedidos/env; .venv/bin/python manage.py importar_dados --produtos dados/produtos.tsv --clientes dados/clientes.tsv'
```
O que já existe (mesmo nome) não é alterado. Clientes novos recebem a senha provisória `pedidos0000`
e precisam criar a própria no primeiro acesso. O comando lista o usuário criado para cada cliente.

O `/admin/` do Django continua disponível para casos especiais, mas não é necessário no dia a dia.

## Portal do Cooperado

Base do Portal do Cooperado (Fase 1): cadastro dos cooperados e das
unidades produtivas, para depois distribuir os pedidos dos colégios entre os produtores.

| Quem | O que faz |
|---|---|
| Cooperado | Em **Meu cadastro**, vê os próprios dados, a unidade produtiva (CAF), propriedades, talhões e documentos. Nunca vê dados de outro cooperado. |
| Administrador | Tudo, inclusive a equipe e o `/admin/`. |
| Direção | Consulta cooperados e a auditoria; não altera o cadastro de cooperados. |
| Administrativo | Cadastra e altera cooperados; não mexe na equipe nem vê a auditoria. |

As permissões ficam todas em `pedidos/perfis.py` e são conferidas no servidor em cada tela.

### Pedidos aos cooperados (menu Fornecimentos)
Programas: **PNAE Estadual** (colégios estaduais, pedido semanal pelo sistema), **PNAE Municipal** (SMED Gravataí),
**GHC** e **CONAB PAA** (pedido por empenho, lançado pela equipe com o cronograma semanal).

0. Na ficha de cada cooperado, **Produtos comprometidos**: marque o que ele entrega em cada programa.
1. **Preços e grupos**: crie a tabela geral (vigência, taxa da COOPEMA e preço de venda de cada produto). Grupos de
   cooperados podem ter tabela própria; o grupo de cada um é escolhido na ficha dele.
2. **Programas e limites**: cadastre o limite por CAF de cada programa e exercício (sem valores prontos).
3. **Compradores e empenhos**: lance o empenho da SMED, GHC ou CONAB e o cronograma. Ajustes e cancelamentos
   da quarta-feira: mude a quantidade no cronograma (zero cancela) e informe o motivo.
4. **Distribuir entrega**: escolha a data e o programa e use **Ratear o que falta** (partes iguais entre quem
   marcou o produto; a sobra vai para quem recebeu menos no ano). Revise e envie.
5. O cooperado confirma, propõe outra quantidade ou recusa no portal. Depois de confirmado, só a equipe altera, com motivo.
6. Na tela de cada pedido: registrar a entrega (pode ser parcial) e conferir. Conferido, o valor entra no extrato.
7. **Notas fiscais**: conferir as notas que os cooperados enviaram.
8. **Extrato** (botão na ficha do cooperado): lançar repasses, adiantamentos, descontos e ajustes.

### GHC — portal do fornecedor (menu Pedidos e entregas → GHC, /ghc/)
O sistema lê o portal do fornecedor do GHC (web-app.ghc.com.br/fornecedor) às 7h40 e 13h40 e no botão
**Atualizar agora**. Só lê; nada é enviado ao GHC.
- **Acesso:** CNPJ e senha do portal ficam só no servidor (`GHC_CNPJ` e `GHC_SENHA` em `/etc/coopema-pedidos/env`).
- **Configuração** (/ghc/configuracao/): cada hospital (HNSC, Cristo Redentor, Fêmina, Bonsucesso) é ligado a um
  comprador do programa GHC (com o CNPJ do hospital); a conta onde o GHC deposita; baixa automática. Quem salva
  assina as baixas automáticas.
- **AFMs:** AFM nova no portal precisa ser aberta lá uma vez por uma pessoa (o portal pede um formulário e marca
  como visualizada); o painel avisa quais. Depois o sistema lê sozinho. Na tela da AFM a equipe confere o produto de
  cada item (regra única de nomes; a escolha vale para as próximas) e a semana de entrega (segunda-feira; sugerida
  pela data + prazo) e clica **Criar o empenho**: vira empenho do comprador com o cronograma, entra na demanda e no
  rateio do programa GHC e depois na nota do empenho. Preço da AFM diferente da tabela de venda aparece como aviso.
- **Notas:** as notas "a pagar" (com vencimento) e "pagas" (data, ordem bancária, retenções) são ligadas às NF-e pelo
  número. O vencimento do GHC entra nas contas a receber. Paga no portal: baixa na NF-e na data da OB, pela
  conta configurada, e a retenção (IR, CSLL, COFINS, PIS) vira saída patrimonial "Tributos retidos na fonte pelo
  comprador (a compensar)" no mesmo dia — o caixa fecha com o depósito e o resultado não muda. Valor diferente
  entre portal e NF-e: só avisa.
- **Comprovantes anuais de retenção** por hospital e ano, para a contadora; **tarefas do Workflow** do GHC.
- Visão geral: AFMs para conferir ou abrir no portal, tarefas, notas vencidas, notas sem ligação ou sem baixa e
  falha na leitura do portal.

### Protocolos na prefeitura (menu Fiscal e financeiro → Protocolos na prefeitura, /protocolos/)
Cada NF-e da SMED vira um processo no portal da Prefeitura de Gravataí (uma nota por processo, com os recibos
assinados escaneados e as certidões). O sistema prepara: texto do formulário (copiar), anexos, DANFE e certidões
válidas num ZIP, link do formulário; a pessoa protocola no portal e registra o nº do processo. Certidões:
cadastro com validade em /protocolos/certidoes/. Situação dos processos: o servidor lê o portal todo dia às 5h20
(timer `coopema-prefeitura`, login em PREFEITURA_LOGIN/PREFEITURA_SENHA no env; para se o portal pedir captcha) e no
botão "Atualizar agora". Reserva: `scripts/exportar_processos_prefeitura.py` no computador logado + importar o JSON.
"Encerrado" no portal não quer dizer pago: o que vale são os trâmites.

### Solicitações e avisos (menu Atendimento)
- **Solicitações à direção:** o cooperado abre pelo portal (menu Solicitações) e recebe um protocolo (0001/2026).
  A equipe também registra pedidos feitos por telefone. Situações: aberta, em análise, aguardando informações,
  aprovada, indeferida, executada e encerrada. Para *aguardando informações* ou *indeferida* é preciso escrever ao
  cooperado o que falta ou o motivo. Notas internas só a equipe vê. Responsável, prioridade e prazo interno ficam no
  histórico. Quando a COOPEMA esperava uma informação e o cooperado responde, a solicitação volta para análise.
  Indeferida ou encerrada, o cooperado não escreve mais (abre uma nova); a equipe pode reabrir.
- **Avisos, comunicados e convocações:** aparecem na página inicial do portal até serem retirados, para todos ou só
  para um grupo de cooperados. Com *pedir confirmação de ciência*, o cooperado clica em "Li e estou ciente"; a equipe
  vê quem confirmou e quem falta (com atalho de WhatsApp) e pode registrar a ciência dada por telefone.
- O número entre parênteses no menu mostra o que há de novo (mensagens dos cooperados, para a equipe; respostas e
  avisos a confirmar, para o cooperado).

### Financeiro (menu Financeiro — só administrador e direção)
Controle **gerencial** do caixa da cooperativa, para a direção decidir. Não é contabilidade: o balanço e a
escrituração fiscal continuam com o contador, que recebe os lançamentos em planilha ("Para o contador").

0. **Contas e categorias**: cadastre as contas (cada conta no banco e o caixa) com o saldo de hoje. O **plano de
   contas padrão** já vem pronto (receitas: vendas, taxa administrativa, trator, contribuições, subvenções;
   despesas: repasses aos cooperados, pessoal, combustível, manutenção, administração, impostos, FATES...) e é editável.
1. **Lançamentos**: receitas e despesas; sem data de pagamento ficam **a pagar / a receber** (e aparecem como vencidos).
   Dá para parcelar (um lançamento por mês), anexar o documento, pagar/receber, desfazer a baixa (com motivo) e
   cancelar (nada é apagado; o histórico guarda tudo). Transferência entre contas não conta como receita nem despesa.
2. **Extrato do banco**: importe o OFX (ou CSV/Excel com colunas Data, Descrição, Valor — ou Crédito e Débito). Importar
   duas vezes o mesmo extrato não duplica. Cada linha pode ser **conciliada** com um lançamento em aberto (o sistema
   sugere pelo valor e data), virar um **lançamento novo** já pago, ou ser ignorada. Conciliação pode ser desfeita.
3. **Repasses aos cooperados**: os repasses e adiantamentos lançados no extrato do cooperado podem ser trazidos para o
   financeiro com um botão (uma vez só cada um), como saída de caixa.
4. **Resultado** (DRE gerencial por mês ou ano, por competência ou só o pago) e **Fluxo de caixa** (entradas, saídas e
   saldo mês a mês).
5. **Orçamento** anual por categoria e mês, comparado com o realizado; dá para copiar o do ano anterior.
6. **Projeção do caixa** nos próximos meses em três cenários (pessimista, base, otimista), a partir do orçamento, dos
   lançamentos em aberto e da taxa dos pedidos em andamento; avisa se o saldo fica negativo.
7. **Viabilidade**: análise de projetos (equipamento, obra, nova linha de produto) com valor presente líquido, taxa
   interna de retorno e prazo para recuperar o investimento.

**Como registrar as vendas:** ou lance o valor bruto das vendas (categoria "Vendas") e os repasses, ou só a taxa
(categoria "Taxa administrativa"). Não use os dois ao mesmo tempo para a mesma venda, para não contar em dobro.

### Atas e assembleias (menu Atas e assembleias)
Convocação, lista de presença, pauta, deliberações e ata, com **modelos prontos conforme o Estatuto Social** (registrado
na Junta Comercial em 20/11/2024) para: assembleia geral ordinária e extraordinária, **Conselho de Administração**,
**Conselho Fiscal**, planejamento de plantio e reunião geral. Os dados da cooperativa (CNPJ, sede, município) já vêm do
estatuto; os modelos são editáveis em "Modelos de edital e ata". O que o estatuto manda para o **Regimento Interno**
(que ainda não existe) e os **setores** (que ainda não foram formados) ficam de fora até lá.

O que o sistema confere, com o artigo do estatuto:
- **Convocação (art. 18 e 19):** a assembleia é convocada pelo presidente após deliberação do Conselho de Administração
  (registre a data); o edital leva a expressão "Convocação de Assembleia Geral...", local, dia e hora de cada chamada
  com **intervalo mínimo de 1 hora** (o sistema recusa a publicação se não houver), a sequência das chamadas, a ordem do
  dia, o **número de associados existentes na data do edital** (base do quórum) e data e assinatura. Prazo de 10 dias.
- **Quórum (art. 20, 35 e 43):** assembleia 2/3, metade mais um e no mínimo 10; Conselho de Administração, maioria dos
  4 membros; Conselho Fiscal, no mínimo 3. Só encerra com o quórum.
- **Assembleia ordinária (art. 29):** pauta com os 5 itens do estatuto (sem item de honorários); mesa e ata (art. 22);
  coordenador escolhido pelo plenário para a prestação de contas, com a mesa fora (art. 25); impedimento de voto dos
  ocupantes de cargos (art. 24 e 29, § 1º); votação a descoberto ou secreta (art. 23).
- **Assembleia extraordinária (art. 31):** itens marcados "matéria do art. 31" exigem **2/3 dos associados presentes**;
  o sistema calcula, avisa e registra na ata se a deliberação foi ou não aprovada.
- **Ata (art. 27):** lavrada, lida, aprovada e assinada ao final pelos integrantes dos Conselhos presentes (com o
  cargo, tirados do cadastro da equipe), por uma comissão de associados designada e por quem quiser.
- **Conselhos (art. 35 a 44):** a lista de presença é dos conselheiros cadastrados; a ata sai com a situação financeira
  (saldos, contas a pagar e receber e extrato a conferir) e as assinaturas dos presentes. **Controle de faltas**: perde o
  cargo quem faltar sem justificativa a 3 reuniões ordinárias seguidas ou a 6 no ano, e a Visão geral avisa antes.
  Também avisa quando a reunião mensal de cada conselho não foi registrada.

### Setores, admissão e desligamento de associados (Cooperados → Setores, Admissões, Desligamentos)
Conforme os arts. 3º a 15 do estatuto. **Ainda não há setores formados nem Regimento Interno**: o cadastro de setores
(coordenador e auxiliares) fica pronto para quando existirem, e a admissão exige um setor ativo.
- **Admissão (art. 3º a 5º):** a proposta só é aceita com **CAF** válida, município da **área de ação** (Gravataí,
  Alvorada, Glorinha, Novo Hamburgo, Porto Alegre, Rolante, Santo Antônio da Patrulha, Taquara e Viamão), idade de 16 anos
  (de 16 a 18, assistido) e setor. Depois o **setor referenda**, com **2 membros da Coordenação** (coordenador e auxiliares do setor)
  assinando, e a **assembleia geral aprova**. Aprovada, vira associado ativo, com a matrícula seguinte, ligado à unidade
  produtiva da CAF (mesma CAF = membro da mesma família).
- **Desligamento (art. 10 a 15):** *demissão* a pedido, levada ao Conselho de Administração e averbada no Livro de
  Matrícula; *eliminação* só com **notificação reiterada**, **30 dias de recurso** (contados do recebimento) e decisão da
  assembleia; *exclusão* também decidida em assembleia. Ao abrir, o sistema lembra da dívida no extrato (exigível na hora,
  art. 14) e de que a restituição do capital só depois que a assembleia aprovar o balanço do exercício (art. 13, § 1º).
- **Reuniões preparatórias (art. 19):** na tela do encontro, cada setor ganha uma reunião antes da assembleia (10 dias de
  antecedência, até 1 mês antes); entram sozinhas no edital e o sistema avisa dos setores sem reunião marcada.
- A Visão geral avisa de admissões esperando a assembleia, desligamentos em andamento, menos de 20 associados (art. 3º, § 2º)
  e associados sem setor.

### Capital social e Livro de Matrícula (Cooperados → Capital social)
Conforme o art. 16 do estatuto (e o art. 13 na saída). Quem pode gravar: administrador, direção, presidente, vice,
tesoureiro e secretário; os demais só consultam.
- **Quotas de R$ 150.** A aprovação da admissão já subscreve a primeira quota e gera a **entrada de R$ 15** e **9 parcelas
  mensais de R$ 15**. Associados anteriores ao sistema: na tela do associado, "Subscrever quotas"; pagamentos antigos
  entram lançando cada parcela como recebida na data em que foi paga.
- **Pagamento de parcela:** registra no livro de quotas e no **caixa** (escolhe a conta onde entrou). Vai para categorias
  *patrimoniais* do financeiro: aparecem no saldo e no fluxo de caixa, mas **não** no resultado, no orçamento nem na viabilidade.
- **Transferência entre associados:** só de quotas já integralizadas, com o número do termo assinado por cedente, cessionário e
  Presidente; nenhum sócio passa de **1/3 do total de quotas** (a regra vale com 3 ou mais associados).
- **Restituição a desligado:** só depois de a assembleia ordinária **aprovar as contas do exercício em que ele saiu**
  (art. 13, § 1º); pode ser em parcelas (cada pagamento é um lançamento) e sai do caixa pela conta escolhida. A dívida do
  associado vence na saída (art. 14).
- **Aumento de capital** (chamada extraordinária, § 7º): deliberada em assembleia, lança as quotas e parcelas para todos os ativos.
- **Livro de Matrícula:** relatório imprimível (matrícula, CPF, admissão, quotas, valor pago, saída). O livro oficial continua
  sendo o encadernado, com termos de abertura e encerramento.
- A Visão geral avisa de parcelas atrasadas, de desligados com capital a restituir e de capital realizado abaixo de R$ 3.000
  (o art. 16 é ambíguo nesse ponto: confirme com a assessoria jurídica).

### Notas fiscais — NF-e (menu Notas fiscais)
A COOPEMA (credenciada como emissora na SEFAZ-RS desde 2022) emite NF-e modelo 55 direto na SEFAZ-RS, sem serviço
intermediário: **nota de venda** aos compradores e **nota de entrada** da produção recebida dos associados.

**Antes de começar (uma vez, como root no servidor):**
1. Copiar o certificado A1: `install -o root -g coopema -m 640 certificado.pfx /etc/coopema-pedidos/certificado.pfx`
2. Gravar a senha num arquivo só com ela, `/etc/coopema-pedidos/certificado.senha` (root:coopema, 640), e em
   `/etc/coopema-pedidos/env`: `FISCAL_CERTIFICADO=/etc/coopema-pedidos/certificado.pfx` e
   `FISCAL_CERTIFICADO_SENHA_ARQUIVO=/etc/coopema-pedidos/certificado.senha` (a senha em arquivo não sofre com aspas
   e barras do systemd e não fica no ambiente do processo; `FISCAL_CERTIFICADO_SENHA=` direto também funciona).
3. `/opt/coopema-pedidos/deploy/atualizar.sh` e conferir:
   `cd /opt/coopema-pedidos && sudo -u coopema bash -c "set -a; . /etc/coopema-pedidos/env; .venv/bin/python manage.py conferir_certificado --sefaz"`
   (titular, CNPJ, validade e status do serviço da SEFAZ, que deve ser 107). Na tela: Notas fiscais → Configuração →
   **"Testar conexão com a SEFAZ-RS"**.

**Organização.** Três abas: **Notas** (consulta), **+ Nova nota** e **Cadastros** (operações/regras fiscais, NCM dos
produtos, dados fiscais de compradores e cooperados, inutilização e configuração).
- **Um banco só:** as notas do sistema anterior foram importadas como notas normais (autorizadas ou canceladas), com
  itens, destinatário, operação e referências; aparecem na consulta, imprimem e podem ser devolvidas como qualquer outra.
- **Consulta:** filtros por cliente/produtor, tipo, operação, situação, período e número, chave ou documento; total
  em R$ dos filtrados.
- **Nova nota:** primeiro o tipo — **saída** (escolas e entidades) ou **entrada** (produtores; devolução de cliente). A
  operação lista só as do tipo e o destinatário segue a operação (CPF ou CNPJ). Atalhos: a partir de um pedido (saída)
  ou das entregas de um cooperado (entrada). **Uma nota pendente por vez:** com nota em preparação, assinada sem
  transmitir ou rejeitada, não se começa outra.
- **Na nota:** setas ◀ ▶ para a anterior e a seguinte; **Imprimir** (DANFE no navegador) e **Salvar PDF**/XML com o
  nome "número da NF - cliente - dd-mm-aaaa"; **Excluir** enquanto não foi à SEFAZ (se era o último número, ele volta;
  senão o sistema avisa para inutilizar); **Gerar devolução** de nota autorizada (tipo contrário, mesmos itens, nota
  original referenciada).
- **Financeiro:** cada operação tem a categoria do plano de contas; a nota autorizada vira lançamento em aberto (venda =
  a receber; devolução de venda = a pagar, em "Devoluções de vendas"); cancelada, o lançamento é cancelado. As entradas
  da produção não lançam (o pagamento ao associado já entra pelos repasses). Notas importadas não lançam.
- **Operações fiscais:** criadas das notas da COOPEMA, campos agrupados (identificação, destinatário esperado, ICMS,
  PIS/COFINS, IBS/CBS, compra governamental, pagamento, observações, entrada do produtor, financeiro), todas
  **"a conferir pela contadora"**; em produção não se emite com operação não conferida. As alíquotas de IBS/CBS do ano
  ficam na Configuração. Antes de assinar, a nota lista só o que impede (NCM, nota do produtor, IE...).
- **Nota da prefeitura (empenho):** Nova nota → Saída → **Nota do empenho**. Escolhe-se o empenho e o período; o
  sistema lista as entregas recebidas dos cooperados (marca-se o que entra), e pede o **programa** (EJA, EMEF, EMEI,
  FILANTROPICAS, QUILOMBOLAS — Cadastros → Programas da entrega), a data da entrega e os **recibos**. A nota soma as
  entregas por produto e as observações saem montadas, nesta ordem: o texto fixo da operação; "DEPOSITO EM FAVOR DESTE
  EMITENTE: [conta]. ... EMPENHO No ... Entrega em: ... Programa: ..."; "Recolhido IRPJ de 1,20% ... = R$ ..."
  (calculado); "RECIBOS: ..."; observações da nota; e **"PRODUTORES: nome (CAF ...)"** de quem entregou. O modelo do
  bloco, o IRPJ, os recibos e os produtores ficam na operação (Cadastros → Operações → Informações complementares) e a
  conta de depósito na Configuração.
- **DANFE** com o logo da COOPEMA, o emitente como no cadastro da SEFAZ (razão social, COOPEMA, RS 020 - KM 16) e a
  fatura/duplicata (as notas a prazo levam o grupo de cobrança no XML).
- **Cadastros a partir das notas:** a importação liga cada destinatário ao **comprador** (cria o que falta, com o programa
  deduzido da operação) e cria o **cooperado** de cada produtor das notas de entrada (nome, CPF, endereço, IE de produtor;
  a CAF e a unidade produtiva ficam para completar).
- Importar notas autorizadas de outro sistema (zips de XML), pelo terminal:
  `cd /opt/coopema-pedidos && sudo -u coopema bash -c "set -a; . /etc/coopema-pedidos/env; .venv/bin/python manage.py importar_notas_anteriores /caminho/*.zip"`

**Fluxo da nota:** gerar (de um pedido, das entregas de um cooperado ou avulsa) → conferir as abas Principal, Itens,
Observações, Impostos, Referências e **Conferência** → **Numerar, assinar e
validar** → **Transmitir à SEFAZ-RS** → autorizada: **DANFE** (PDF) e **XML autorizado** para baixar. Depois, se preciso:
**cancelar** (até 24 horas, justificativa de 15 a 255 caracteres) ou **carta de correção** (até 20; não corrige valores,
impostos, partes nem datas). Números que não serão usados: **Inutilização**.
- **Sem resposta da SEFAZ** (queda de rede, demora): a nota **não** é assinada de novo (a chave mudaria e o número seria
  usado duas vezes). Use **Consultar na SEFAZ**: se estiver autorizada, o sistema recupera o protocolo; se "não consta",
  pode transmitir de novo. Duplicidade (código 204) é resolvida sozinha pela consulta.
- **Rejeitada:** a nota volta a poder ser corrigida e reassinada com o mesmo número.
- **Homologação × produção:** comece em homologação (teste, sem valor fiscal, o destinatário sai com o nome de teste) e
  troque para produção na Configuração. Em produção só se emite com **regra fiscal conferida pela contadora**.
- **Cadastros:** configuração do emitente e numeração; regras fiscais (CFOP, CST e alíquotas de ICMS/PIS/COFINS, cBenef,
  pagamento) — as duas iniciais vêm **"a conferir"** e só a contadora ou o administrador as alteram; NCM dos produtos;
  endereço fiscal de compradores e cooperados. A nota de entrada referencia sozinha as notas de produtor que o cooperado anexou.

**Segurança e técnica:**
- O certificado fica **só no servidor** (nunca no banco nem na tela). A conexão com a SEFAZ **exige o certificado
  ICP-Brasil do servidor** (raiz v10, em `fiscal/certificados/`, com a impressão digital conferida) e confere o nome do
  servidor: conexão com servidor falso é recusada. O sistema nunca reenvia sozinho.
- XML no leiaute 4.00 (pacote PL_010, com os grupos da reforma tributária disponíveis), assinatura XMLDSig RSA-SHA1 feita
  pelo próprio sistema e verificada nos testes, e tudo (nota, nota autorizada, cancelamento, carta de correção,
  inutilização) validado contra os **esquemas oficiais** em `fiscal/schemas/`.
- Bibliotecas do ERP Brasil avaliadas: o DANFE usa a **BrazilFiscalReport**. O cliente SOAP da nfelib não é usado porque
  depende da xsdata < 26, que não funciona no Python 3.14 do servidor; endereços e SOAPAction da SEFAZ-RS foram conferidos
  com ela. A erpbrasil.assinatura não instala no Python 3.14.
- Ainda não feito: contingência (SVC-RS) para quando a SEFAZ-RS estiver fora do ar, e envio automático do XML e do
  DANFE ao destinatário por e-mail (por enquanto, baixar e enviar).
- Permissões: ver — gestão, Conselho Fiscal, contadora, administrativo e tesoureiro; emitir, transmitir, cancelar,
  corrigir e inutilizar — gestão, administrativo e tesoureiro; configuração e regras — administrador e contadora.

### Plano de contas (Financeiro → Contas e categorias)
Plano gerencial completo, com código, em três blocos: **1 Receitas**, **2 Despesas** e **3 Movimentos patrimoniais** (entram e
saem do caixa mas não são receita nem despesa: capital social, financiamentos, imóveis, máquinas e obras, uso do FATES).
- **Receitas:** vendas separadas por programa (PNAE Estadual, PNAE Municipal, PAA, GHC e contratos, vendas diretas e outras), taxa
  administrativa, serviços de trator (horas, deslocamento, aluguel de implementos), contribuições, projetos e convênios, receitas
  financeiras, operações com não associados e outras.
- **Despesas:** comercialização (repasses, fretes, combustível e manutenção das entregas, embalagens, certificação, Funrural),
  máquinas e trator, pessoal, administração (contador, auditoria, cartório e registro de atas, editais, OCB/OCERGS...), impostos,
  despesas financeiras, compras de não associados e outras.
- **Ligação de cada categoria:** a **operação** (onde entra na apuração das sobras; despesa sem operação é administrativa e é
  rateada), se é **patrimonial** (fora do resultado) e se **exige autorização da assembleia** (auditoria, financiamentos, compra de
  imóveis; venda ou oneração de imóveis exige extraordinária).
- **Operações com não associados** (Lei 5.764/71, arts. 85 a 87): o resultado positivo vai **todo ao FATES**, sem distribuição.
- O uso do FATES tem três contas (assistência técnica, educação cooperativista, assistência social, art. 52) e todas baixam o saldo do fundo.
- Ao atualizar, as categorias antigas são aproveitadas (pela chave ou pelo nome) e ganham código e ligação; **nada é apagado**.
  Categorias criadas pela equipe ficam sem código e a tela avisa, para que se informe código e operação.
- A exportação para o contador leva o código da categoria. **O contador deve conferir** o plano e a correspondência com o plano
  contábil oficial (NBC ITG 2004, ato cooperativo e não cooperativo).

### Sobras, perdas e fundos (Financeiro → Sobras e fundos)
Conforme os arts. 49 a 52 do estatuto. Quem pode apurar: administrador, direção, presidente, vice e tesoureiro; o Conselho Fiscal consulta.
- **Resultado por natureza da operação (art. 50):** cada categoria do plano de contas tem uma *operação* (comercialização,
  serviços de trator ou outras); sem operação, a despesa é administrativa e é **rateada** entre as operações pela margem de cada
  uma. O estatuto não diz qual a medida da "proporção das operações": esta é uma escolha a **confirmar com o contador**.
  Capital social, financiamentos, imóveis e gastos do FATES (categorias *patrimoniais*) ficam fora do resultado.
- **Sobras:** no mínimo **10% ao Fundo de Reserva** e **5% ao FATES** (o sistema recusa menos); o restante fica à disposição da
  assembleia, que decide quanto distribuir, reforçar a Reserva ou manter. A distribuição entre os associados é proporcional ao
  **movimento** de cada um no ano (vendas conferidas mais serviços de trator cobrados).
- **Perdas:** cobertas primeiro pelo Fundo de Reserva; o que faltar é rateado pelo movimento (art. 7º, e; art. 50, § 3º).
- Ao registrar a decisão da **AGO que examinou o exercício**, a parte distribuída entra como crédito e as perdas rateadas como
  desconto no extrato de cada associado. Os saldos da Reserva e do FATES são acumulados das apurações aprovadas (o FATES desconta o
  que foi gasto na categoria própria). O texto da **ata da AGO** traz o resultado apurado sozinho.

### Autorização da assembleia, taxas e livros
- **Financiamentos, imóveis, auditoria (art. 36, § 1º, g e i; art. 31, VI):** categorias marcadas como "exige autorização" só aceitam
  lançamento novo com a **assembleia que autorizou** (já realizada e anterior ao lançamento); alienar ou onerar imóvel exige
  **assembleia extraordinária**. O plano de contas já traz as categorias de auditoria, financiamentos recebidos e pagos, compra e
  venda de imóveis.
- **Taxa em ata (art. 7º, a):** a tabela de preços registra a assembleia que aprovou a taxa; a Visão geral avisa de tabela vigente
  com taxa sem ata (não há Regimento Interno que a substitua).
- **Livros (art. 47, Reuniões e assembleias → Livros):** controle de matrícula, presença, atas das assembleias e dos conselhos
  (termos de abertura e encerramento pelo Presidente) e dos livros fiscais e contábeis (autenticação), com formato encadernado,
  folhas soltas, fichas ou informatizado.
- **Restituição parcelada (art. 13, § 2º):** no capital do desligado, parcelas iguais e mensais a partir do exercício seguinte ao do
  desligamento; cada pagamento sai do caixa e baixa o capital.

### Cargos do estatuto (Cadastros → Equipe)
Além de Administrador, Direção, Administrativo, Operador e Responsável técnico, a equipe tem os cargos do estatuto
(art. 33 e 42). Quem ocupa é **associado**, com **mandato**: ao cadastrar, escolhe-se o perfil, o associado e o início
do mandato (o fim sai sozinho: 3 anos no Conselho de Administração, 1 ano no Conselho Fiscal).

| Cargo | O que vê e faz |
|---|---|
| **Presidente** e **Vice-Presidente** | Gestão como a Direção: pedidos, financeiro, atas, trator, auditoria. Não cuidam da equipe. |
| **Tesoureiro** | Financeiro (lança, concilia, orçamento), repasses aos cooperados, números; consulta cooperados, atas e entregas. |
| **Secretário** | Atas e assembleias (inclusive modelos), cadastro dos cooperados (Livro de Matrícula), atendimento e avisos. |
| **Contador(a)** | Só consulta, sem gravar nada: financeiro inteiro (lançamentos, extrato do banco, resultado, sobras e fundos, fluxo, orçamento, plano de contas e a exportação para o contador), capital social e Livro de Matrícula, cooperados, vendas e repasses (Fornecimentos) e as atas. Entra direto no Financeiro. Não precisa ser associado nem tem mandato. |
| **Conselho Fiscal** | **Só consulta, em tudo** (financeiro, extratos e conciliação, atas, cooperados, entregas, trator, caderno, auditoria); não altera nada. |

Regras conferidas no cadastro: uma pessoa por cargo do Conselho de Administração; 3 titulares no Conselho Fiscal;
ninguém acumula os dois conselhos; idade mínima (21 anos no Conselho de Administração, 18 no Fiscal, se a data de
nascimento estiver no cadastro do cooperado). A Visão geral avisa de cargo vago, de Conselho Fiscal incompleto e de
mandato vencido ou perto de vencer (90 dias). As atas e editais passam a usar o nome de quem ocupa a presidência e a
secretaria. O parentesco até o 2º grau entre os conselheiros (art. 33 e 42) o sistema não consegue conferir.

### Visão geral da gestão (menu Visão geral)
Uma tela só com **o que está parado esperando a equipe**, de todas as áreas a que o perfil tem acesso, com o
número, o link direto e a marcação de urgente: pedidos sem resposta do cooperado há 2+ dias, ajustes pedidos,
entregas a conferir, entregas confirmadas com data passada, notas fiscais, CAFs perto ou acima do limite do
PNAE/PAA, colégios que não pediram, trator (pedidos a agendar, serviços a conferir, equipamento parado ou com
revisão vencida, vistoria da manhã), solicitações (mensagem nova, prazo vencido, sem responsável), documentos e
CAFs vencidos, plantios atrasados no caderno. Somem sozinhas quando resolvidas.
**Números** (só administrador e direção): vendido, taxa da COOPEMA, devido aos cooperados, a repassar (soma dos
extratos), a caminho, trator descontado e a receber; mês a mês, por programa, por produto e por cooperado, e os
cooperados com saldo negativo no extrato.

### Trator (menu Trator)
Cobrança: **horas do horímetro × valor por hora do serviço + taxa de deslocamento**. Dia parado não é cobrado;
combustível é custo da COOPEMA (fica registrado para o controle de custos, não entra na cobrança).

0. **Serviços e preços** (administrador): cadastre os serviços (lavração, gradagem, roçada…) com o valor por hora e
   a taxa de deslocamento. **Equipamentos e custos**: cadastre o trator (horímetro atual, revisão a cada X horas) e os
   implementos.
1. O cooperado pede pelo portal (Trator → Pedir serviço): serviço, propriedade/talhão, área, **data desejada e
   horário de início** (de 30 em 30 minutos dentro do expediente — padrão 08h às 19h, sem atendimento das 12h às
   14h, configurável em Serviços e preços), "pode ser até" (se aceitar outro dia) e observações. Pode pedir para
   qualquer data futura. A equipe também registra pedidos feitos por telefone.
   A propriedade ganha a localização sozinha pelo GPS do operador no primeiro início de serviço lá (base para,
   no futuro, o sistema organizar a agenda e as rotas).
2. A equipe aprova e agenda: data, horário, trator, implemento e operador (avisa se ficar fora do que o produtor
   pediu). O valor por hora e a taxa daquele dia ficam
   gravados no serviço. Equipamento em manutenção não pode ser agendado; dois serviços no mesmo trator e dia geram aviso.
3. **Vistoria da manhã** (Trator → Vistoria da manhã): todo dia, ao chegar no trator e em cada implemento, o
   operador registra foto do equipamento, horímetro e foto dele (trator), GPS e o checklist daquele equipamento —
   inclusive em dia sem serviço. Sem a vistoria aprovada do dia, a saída e o início dos serviços ficam
   bloqueados. Resposta marcada "impede de continuar" **reprova** o equipamento: abre uma manutenção e ele fica
   parado (não pode ser agendado nem usado) até a equipe liberar; depois o operador refaz a vistoria. Funciona
   sem internet. O histórico com fotos fica na tela de cada equipamento.
   O **operador** abre a **ordem de serviço (OS) do dia** pelo celular (botão Iniciar/Continuar na agenda) e
   registra, cada vez com foto do trator, horímetro, localização GPS e o checklist daquele momento:
   - **Saída**, antes de se deslocar (a foto do horímetro é opcional aqui);
   - **Início**, no local, antes de começar (com foto do horímetro);
   - **Fim do dia** (com foto do horímetro e o combustível abastecido). Ao terminar, o operador escolhe
     "serviço concluído" ou "continua no dia seguinte (o trator fica na propriedade)"; neste caso o sistema abre a
     OS do dia seguinte, que começa direto no início. Cada dia tem a sua OS para imprimir (T0001/2026-1, -2…).
   - Horas cobradas = soma, de cada dia, do horímetro do início ao do fim (o deslocamento não entra).
   - **Checklist** (Trator → Checklist): a COOPEMA cadastra as perguntas (sim/não, número ou texto), em que momento
     aparecem e para quais serviços. Resposta diferente da esperada gera alerta; se marcada "impede de continuar",
     o operador não consegue seguir e é orientado a avisar a COOPEMA. As respostas ficam gravadas como foram dadas.
   - **Funciona sem internet.** O operador abre a tela do serviço ainda na COOPEMA (com sinal). Cada foto e cada
     campo ficam guardados no celular na hora (se o iPhone recarregar a página ao abrir a câmera, nada se perde).
     Cada registro entra numa fila no celular e é enviado sozinho, na ordem, quando houver sinal — com a hora e o
     GPS do momento em que foi feito. A tela abre mesmo sem sinal (service worker em `/sw.js`). Um aviso no topo
     mostra quantos registros esperam internet. Reenviar não duplica (cada registro tem uma chave única). Se o
     servidor recusar um registro (ex.: horímetro errado), o operador vê o motivo e pode descartar e refazer.
   - As fotos são reduzidas no celular antes do envio. O GPS funciona sem internet, mas precisa estar liberado
     para o site no navegador.
4. O cooperado confirma no portal ou aponta divergência; ele vê as OS de cada dia, com fotos e localização.
5. A equipe confere: pode ajustar horas ou taxa (com motivo) e escolhe **descontar no extrato**, **pagar à parte**
   (marcar como pago depois) ou **não cobrar** (com motivo). Conferir sem confirmação ou com divergência exige motivo.
6. O comprovante fica disponível no portal do cooperado para imprimir.

Perfil **Operador de máquinas** (em Cadastros → Equipe): entra direto na agenda do trator, vê os serviços dele e
registra as OS (só dos serviços em que ele é o operador). Não vê pedidos dos colégios, cadastros, cooperados nem valores de outras áreas.

### Importar os cooperados
Cooperados → **Importar planilha**: Excel (.xlsx) ou CSV com os títulos na primeira linha. Só **NOME** é
obrigatória; as demais (CPF, MATRICULA, CODIGO_MS2, TELEFONE, EMAIL, NASCIMENTO, ADMISSAO, ENDERECO, UNIDADE, CAF,
CAF_VALIDADE, OBSERVACOES) são opcionais. Com qualquer erro nada é gravado. Quem já existe (mesmo CPF ou, sem CPF,
mesmo nome) é mantido. O acesso ao portal é criado depois, na ficha de cada cooperado.

### Caderno de campo (menu Caderno de campo)
Atende o mínimo da rastreabilidade de vegetais frescos (INC MAPA/Anvisa 02/2018, alterada pela INC 01/2019) e,
para orgânicos, a Portaria MAPA 52/2021. Nada é apagado (guarda de 18 meses / 3 anos).

0. **Culturas** (responsável técnico ou administrador): modelo de cada cultura — sigla (vai no lote), dias até a
   colheita, dias de colheita, produtividade por ha, produto vendido e as **operações de trator** com quantos dias
   antes do plantio e a folga.
1. **Reunião de planejamento**: escolhe-se o produtor e lançam-se os compromissos dele de uma vez, um produto por
   linha: cultura, **talhão ou propriedade toda** (o talhão é dito depois, no plantio), **quantidade a entregar**
   (na unidade do produto) e/ou área, e plantio previsto. Cada linha abre um **ciclo** no caderno do produtor e já
   pede o trator conforme o modelo da cultura (janela de datas). A previsão de colheita usa a quantidade
   comprometida (ou, sem ela, área × produtividade).
   Reprogramar o plantio leva junto os pedidos ainda não agendados; cancelar o compromisso cancela os pedidos.
2. O produtor (pelo portal) ou o responsável técnico/equipe registra: **plantio** (data, forma, origem das
   sementes/mudas, se orgânicas), **aplicações de insumos** (produto, tipo, dose, área, alvo, carência — só
   registro —, receituário obrigatório para agrotóxico), **tratos culturais**, **colheitas** (geram o **lote**:
   produtor-cultura-talhão-data) e **ocorrências**. Os serviços do trator executados entram sozinhos.
   **Sem internet:** no portal, "📱 Registrar no campo" abre uma tela que fica guardada no celular (abrir com sinal
   antes de ir à lavoura). Plantio, insumos (com foto do receituário), tratos, colheitas e ocorrências vão para a
   fila do celular e são enviados quando houver sinal. Na colheita, o código do lote aparece na hora para anotar na
   caixa; se o código já tiver sido usado, o servidor gera o próximo e avisa.
3. **Lote → entrega:** na tela de cada entrega (equipe) ou em "Pedidos" no portal (produtor), marca-se de quais
   lotes saiu a entrega (mesmo produtor e produto, colhidos até 30 dias antes). Buscar o código do lote no caderno
   leva direto ao ciclo de origem (talhão, insumos aplicados).
4. **Previsão de colheita** por semana e cultura, pelos ciclos ativos.
5. **Caderno para fiscalização**: versão para imprimir por produtor e período (padrão: últimos 18 meses), com
   identificação, responsável técnico, ciclos, registros, lotes e notas de compra de insumos.

Perfil **Responsável técnico** (Cadastros → Equipe): só vê o caderno de campo, onde é administrador. O registro
profissional (CREA/CFTA) e quem ele atende ficam em Caderno de campo → Responsáveis técnicos.

## Tabelas (modelo único)
Todas as listas usam o mesmo modelo (`pedidos/static/pedidos/tabelas.css`, nas telas Django e na interface Next).
Nas telas Django o `tabelas.js` melhora qualquer `<table>` sozinho: etiqueta na coluna Situação/Status, R$ com
milhar, busca (8+ linhas), filtro por situação, ordenação pelo título, linha clicável, coluna vazia escondida,
coluna repetida vira resumo e cartões no celular. Para deixar uma tabela de fora: `<table data-tc="nao">`.
Grades com campos de digitação só recebem o visual. No Next, use o componente `Tabela` de `recibos-comum.tsx`.

## App no celular
O sistema pode ser instalado como app (sem loja), para todos os perfis:
- **Android (Chrome):** aparece a faixa "Instale o app da COOPEMA" → **Instalar** (ou menu ⋮ → Instalar app).
- **iPhone (Safari):** Compartilhar → **Adicionar à Tela de Início** (o sistema mostra a dica).

O app abre em tela cheia, com o ícone da COOPEMA, e se atualiza sozinho a cada mudança no sistema. No Android,
os registros do trator guardados sem internet são enviados quando o sinal volta **mesmo com o app fechado**
(no iPhone, só com o app aberto). Sem internet, páginas que não foram guardadas mostram um aviso em vez do erro
do navegador. Arquivos: `trator/templates/trator/sw.js` (service worker), `manifest.webmanifest`,
`pedidos/static/pedidos/app.js` (instalação), `fila-nucleo.js` (fila usada pela página e pelo service worker).

## Registro de alterações

- **No código:** cada mudança é um commit no GitHub. As que vão para o ar entram no [CHANGELOG.md](CHANGELOG.md).
  Cada atualização do servidor fica anotada em `/var/lib/coopema-pedidos/deploys.log`.
- **Nos dados:** pedidos, itens, cotas, clientes, produtos e usuários têm histórico completo
  (quem, quando, valor antigo → novo). Veja em **Auditoria** no menu do admin, ou no botão
  *Histórico* de cada registro em `/admin/`.

## Estrutura

Visão completa do sistema, decisões e pendências: [`docs/ESPECIFICACAO.md`](docs/ESPECIFICACAO.md).

```
config/            configurações do Django
cooperados/        cadastro de cooperados, unidades produtivas, documentos e o Portal do Cooperado
  importacao.py    planilha de cooperados
atendimento/       solicitações à direção (protocolo, mensagens) e avisos com confirmação de ciência
caderno/           caderno de campo: culturas, reuniões, ciclos, insumos, colheitas/lotes, previsão
trator/            serviços de trator: pedido, agenda, horímetro, conferência/cobrança, equipamentos e custos
fornecimentos/     pedidos aos cooperados, tabelas de preço, notas fiscais, extrato e limites PNAE/PAA
  servicos.py      regras: preço de tabela, limites, ciclo do pedido, extrato
pedidos/
  models.py        Cliente, Produto, ClienteProduto (cota), Pedido, ItemPedido
  prazo.py         regras de calendário (prazo e data de entrega)
  servicos.py      regras de pedido, cancelamento e cotas
  views.py         telas de pedido, painel e relatórios
  cadastros.py     telas de cadastro (clientes, produtos, equipe)
  forms.py         formulários de cadastro
  recibo.py        PDF do recibo
  relatorios.py    planilhas Excel
  auditoria.py     linha do tempo da auditoria
  perfis.py        perfis de acesso e o que cada um pode fazer
  tests.py         testes automáticos
deploy/            arquivos do servidor (systemd, backup, Cloudflare Tunnel)
```

## Desenvolvimento

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
echo "DJANGO_DEBUG=1" > .env
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createsuperuser
.venv/bin/python manage.py runserver
.venv/bin/python manage.py test              # rodar os testes
```

## Servidor

Arquitetura: `internet → Cloudflare (HTTPS) → cloudflared → gunicorn 127.0.0.1:8001 → Django`.
Não há portas abertas nem certificado para renovar; o Cloudflare cuida do HTTPS.

| O quê | Onde |
|---|---|
| Código | `/opt/coopema-pedidos` (usuário `coopema`) |
| Banco | `/var/lib/coopema-pedidos/db.sqlite3` |
| Contratos assinados, AFs, documentos, notas e comprovantes dos cooperados | `/var/lib/coopema-pedidos/arquivos/` |
| Configuração e segredos | `/etc/coopema-pedidos/env` |
| Backups (30 dias, todo dia às 3h) | `/var/backups/coopema-pedidos/` |

### Instalação (uma vez, como root)
```bash
sudo -i
gh auth setup-git    # o git passa a usar o login do gh para o repositório privado
git clone https://github.com/brgsh/coopema-pedidos.git /opt/coopema-pedidos
/opt/coopema-pedidos/deploy/instalar.sh https://github.com/brgsh/coopema-pedidos.git
```
Depois, o túnel:
```bash
cloudflared tunnel login
cloudflared tunnel create servidor
cloudflared tunnel route dns servidor pedidos.bastosborges.adv.br
# criar /etc/cloudflared/config.yml a partir de deploy/cloudflared.example.yml
cloudflared service install
```
No painel do Cloudflare, ative **SSL/TLS → Edge Certificates → Always Use HTTPS**.

### Atualizar
```bash
/opt/coopema-pedidos/deploy/atualizar.sh   # backup, git pull, migrate, reinicia
```

### Comandos úteis
```bash
systemctl status coopema-pedidos
journalctl -u coopema-pedidos -f                       # logs em tempo real
ls /var/backups/coopema-pedidos                        # backups
cd /opt/coopema-pedidos && sudo -u coopema bash -c 'set -a; . /etc/coopema-pedidos/env; .venv/bin/python manage.py changepassword USUARIO'
```

### Restaurar um backup
```bash
systemctl stop coopema-pedidos
gunzip -c /var/backups/coopema-pedidos/db-AAAAMMDD-HHMM.sqlite3.gz > /var/lib/coopema-pedidos/db.sqlite3
rm -f /var/lib/coopema-pedidos/db.sqlite3-wal /var/lib/coopema-pedidos/db.sqlite3-shm
chown coopema:coopema /var/lib/coopema-pedidos/db.sqlite3
systemctl start coopema-pedidos
```
