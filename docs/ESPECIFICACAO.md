# Sistema COOPEMA — especificação para reprodução

> Documento para um agente de IA (ou equipe) reconstruir o sistema de gestão da **COOPEMA — Cooperativa dos Pequenos
> Produtores de Morungava** (Gravataí/RS, CNPJ 18.028.147/0001-55). Descreve objetivo, arquitetura, módulos, regras de
> negócio, decisões já tomadas com o usuário e armadilhas encontradas. Não contém senhas nem segredos.

---

## 1. Contexto e princípios

- **Quem usa:** a equipe da cooperativa (direção, administrativo, tesoureiro, secretário, Conselho Fiscal, contadora,
  operador do trator, responsável técnico), os **cooperados** (agricultores familiares, pelo celular, às vezes sem
  internet) e os **compradores** (colégios estaduais, prefeitura, CONAB, GHC).
- **O que a cooperativa faz:** comercializa a produção dos associados para programas públicos (PNAE estadual e
  municipal, PAA/CONAB, GHC), presta serviço de trator, mantém caderno de campo, faz assembleias e atas, controla
  financeiro, capital social e emite NF-e.
- **Idioma:** tudo em português do Brasil (telas, mensagens, nomes de código, commits).
- **Regras de trabalho com o usuário:**
  - toda mudança vira **commit** com mensagem clara + entrada no **CHANGELOG.md** + atualização do **README.md**;
  - todo dado relevante tem **histórico de alterações** (quem, quando, o quê) — tela "Auditoria";
  - comandos de root no servidor são executados pelo usuário (o agente entrega scripts prontos, um por vez, porque
    colar vários comandos depois de `sudo -i` faz o shell engolir os seguintes);
  - **o Estatuto Social manda**: regras de governança, capital e sobras seguem os artigos (citados nas telas);
  - nada fiscal é "inventado": valores tributários iniciais ficam marcados "a conferir pela contadora".

## 2. Arquitetura

| Item | Escolha |
|---|---|
| Linguagem / framework | Python 3.14, **Django 5.2** (sem front-end SPA; templates do Django + JS pontual) |
| Banco | **SQLite** (escala pequena; decisão consciente de não migrar para PostgreSQL por ora) |
| Auditoria | `django-simple-history` em praticamente todos os modelos; `_change_reason` explica cada gravação |
| Servidor | gunicorn (3 workers, timeout padrão 30 s) atrás de **Cloudflare Tunnel**; WhiteNoise para estáticos |
| Planilhas / PDF | openpyxl (importar/exportar), reportlab (relatórios), **BrazilFiscalReport** (DANFE) |
| XML / certificados | lxml, cryptography, requests |
| Offline | **PWA**: manifest, service worker `/sw.js`, fila em IndexedDB, Background Sync (Android); usado no trator e no caderno de campo |
| Testes | `manage.py test` (~400 testes, ~1 min); hash de senha MD5 só nos testes para ficarem rápidos; Playwright/Chromium para conferir telas |

Estrutura: um projeto Django (`config/`) com apps: `pedidos` (núcleo, perfis, equipe, colégios), `cooperados`,
`fornecimentos`, `atendimento`, `trator`, `caderno`, `gerencial`, `assembleias`, `financeiro`, `fiscal`.

**Implantação** (servidor "comunaserver"): código em `/opt/coopema-pedidos` (usuário de sistema `coopema`), banco em
`/var/lib/coopema-pedidos`, segredos em `/etc/coopema-pedidos/env` (lido pelo systemd e pelos comandos), backup diário
(timer systemd), script `deploy/atualizar.sh` (backup → `git pull` → `pip install` → `migrate` → `collectstatic` →
reinício). Repositório privado no GitHub.

## 3. Perfis e permissões

Equipe (`MembroEquipe.perfil`): administrador, direção, administrativo, operador de máquinas, responsável técnico,
presidente, vice-presidente, tesoureiro, secretário, Conselho Fiscal, contador(a). Fora da equipe: **cooperado** e
**cliente** (colégio), cada um só enxerga os próprios dados.

- Permissões declaradas num só lugar (`pedidos/perfis.py`): dicionário `ação → conjunto de perfis`, decorator
  `@requer('acao')` nas views; templates recebem `permissoes`.
- Conjuntos: `GESTAO` = administrador, direção, presidente, vice; `CONSULTA` = Conselho Fiscal (lê tudo, não grava —
  art. 44 do estatuto); `CONTABIL` = contadora (lê financeiro, capital, vendas, atas e notas; configura regras fiscais).
- Cargos do estatuto exigem cooperado vinculado, mandato (CA 3 anos, CF 1 ano), idade mínima, sem acumular cargos.
- Início de sessão leva cada perfil à sua área (painel, visão geral, financeiro, trator ou caderno).

## 4. Módulos

### 4.1 Pedidos dos colégios (`pedidos`)
Colégios (clientes, com login) fazem pedidos semanais dentro de **contratos com cotas** por produto; AF anexada;
guias de entrega; importação de produtos/clientes por planilha.

### 4.2 Cooperados (`cooperados`)
Cadastro (CPF, matrícula, documentos com validade, representantes), **unidade produtiva = CAF** (família), propriedades
e talhões, setores (art. 3º), **admissão** (proposta → referendo do setor por 2 coordenadores → aprovação em
assembleia; cria o associado e subscreve a quota) e **desligamento** (demissão, eliminação com notificação e recurso de
30 dias, exclusão). **Capital social**: quota de R$ 150 = entrada R$ 15 + 9 parcelas; transferência limitada a 1/3;
restituição só após a AGO aprovar as contas do exercício (pode parcelar); chamada extraordinária; Livro de Matrícula.
Portal do cooperado: dados, extrato, pedidos.

### 4.3 Pedidos aos cooperados (`fornecimentos`)
Programas (PNAE Estadual, PNAE Municipal/SMED, CONAB PAA, GHC), **compradores** e **empenhos** com cronograma semanal,
tabelas de preço (preço − taxa administrativa %), **rateio** da demanda entre os produtores comprometidos (partes
iguais, sobra para quem recebeu menos no ano), ciclo do fornecimento (atribuído → confirmado → entregue → conferido),
limites por CAF/ano com alertas, NF do produtor anexada, **extrato** e lançamentos (repasse, adiantamento, desconto).

### 4.4 Atendimento (`atendimento`)
Solicitações com protocolo (cooperado ↔ direção) e **avisos** com confirmação de ciência.

### 4.5 Trator (`trator`)
Pedido com data e horário (08h–19h, sem 12h–14h), agenda, **ordem de serviço por dia**; cobrança = horas do horímetro ×
valor/hora do serviço + taxa de deslocamento (combustível é custo da cooperativa, sem cobrança de dia parado). Cada
etapa (saída, início, fim) exige **foto, horímetro, GPS e checklist** configurável; **vistoria diária** por equipamento
(reprovação deixa parado). Funciona **offline** (fila local sincroniza depois).

### 4.6 Caderno de campo (`caderno`)
Culturas-modelo definidas pela COOPEMA, reuniões de planejamento com **compromissos por produtor** (talhão ou
propriedade, quantidade a entregar), ciclos, aplicações, operações, colheitas, ocorrências, notas de insumo, lotes
ligados às entregas; carência só registrada. Responsável técnico só vê o caderno. Offline para o produtor.

### 4.7 Visão geral (`gerencial`)
Pendências de todas as áreas por gravidade (pedidos parados, NFs a conferir, CAF vencida, cargos vagos, mandatos,
reunião mensal dos conselhos, faltas, parcelas de capital atrasadas, livros, taxas sem ata…) e números do dinheiro.

### 4.8 Atas e assembleias (`assembleias`)
Dados da cooperativa (do estatuto), **modelos de edital e ata** com campos `[[...]]` para AGO, AGE, Conselho de
Administração, Conselho Fiscal, planejamento e reunião geral. Regras: edital com 10 dias, chamadas com 1 h de intervalo,
quórum (2/3, metade+1, mínimo 10; CA 3 de 4; CF 3), base = associados existentes na data do edital, coordenador da
prestação de contas (art. 25), 2/3 dos presentes nas matérias do art. 31, assinaturas do art. 27, reuniões
preparatórias dos setores, controle de faltas dos conselheiros, **livros do art. 47** (termos de abertura/encerramento),
convocação publicada no portal, ata assinada anexada (trava edição).

### 4.9 Financeiro (`financeiro`)
Contas, **plano de contas** com 74 categorias codificadas (1 receitas, 2 despesas, 3 patrimoniais), cada uma com
*operação* (comercialização, trator, outras, não associados), marca *patrimonial* (fora do resultado: capital,
financiamentos, imóveis, investimentos, uso do FATES) e exigência de **autorização da assembleia** (art. 36; imóveis →
AGE). Lançamentos a pagar/receber com parcelas, **importação de extrato** (OFX/CSV/XLSX) e conciliação, resultado (DRE),
fluxo de caixa, orçamento, projeção em 3 cenários, viabilidade (VPL/TIR), exportação para o contador.
**Sobras** (art. 50): resultado por operação, administrativas rateadas pela margem, ≥10% Reserva, ≥5% FATES, resto
decidido pela AGO e distribuído pelo movimento de cada associado (crédito no extrato); resultado de operações com não
associados vai todo ao FATES (Lei 5.764, art. 87); perdas cobertas pela Reserva e rateadas.

### 4.10 Notas fiscais — NF-e modelo 55 (`fiscal`)
Emissão **direto na SEFAZ-RS** (sem intermediário), cooperativa credenciada desde 2022, regime normal (CRT 3),
IE 0570371996. Abas: **Notas** (consulta), **+ Nova nota**, **Cadastros**.

- **Um banco só:** as notas do sistema anterior (XMLs autorizados) foram importadas como notas normais.
- **Consulta:** filtros por cliente/produtor, tipo, operação, situação, período, número/chave/documento; total em R$.
- **Nova nota:** primeiro o tipo — *saída* (escolas, entidades) ou *entrada* (produtores; devolução de cliente). Atalhos:
  a partir de pedido de colégio, das entregas de um cooperado (entrada; referencia as notas de produtor anexadas) ou do
  **empenho** (prefeitura/GHC/CONAB: soma as entregas do período por produto, programa da entrega, recibos).
- **Uma nota pendente por vez** (rascunho, assinada sem transmitir ou rejeitada); **excluir** antes de ir à SEFAZ (o
  último número volta; senão avisa para inutilizar); **devolução** gerada a partir da nota autorizada.
- **Nota em abas:** Principal, Itens, Observações, Impostos, Referências, SEFAZ; setas ◀ ▶ entre notas; **Imprimir** e
  **Salvar PDF/XML** com nome `número da NF - cliente - dd-mm-aaaa`.
- **Operações (regras fiscais)** criadas a partir das notas antigas, campos agrupados: identificação (natureza, CFOP,
  finalidade, consumidor final), destinatário esperado (CPF/CNPJ, indIEDest), ICMS (CST, alíquota, cBenef, **observação
  do ICMS** → `infAdFisco`), PIS/COFINS, **IBS/CBS** (CST 200, cClassTrib 200020, redução 100% em 2026), compra
  governamental, pagamento e fatura, **informações complementares**, entrada do produtor (nota referenciada, FUNRURAL),
  categoria do financeiro, "conferida pela contadora" (em produção só emite com operação conferida).
- **Informações complementares** montadas nesta ordem: texto fixo da operação → bloco preenchido pela nota (modelo com
  `[[banco]] [[empenho]] [[entrega]] [[programa]]`) → "Recolhido IRPJ de X% … = R$ …" → FUNRURAL → "RECIBOS: …" →
  observações da nota → "PRODUTORES: nome (CAF …)" das entregas da nota. Para a prefeitura de Gravataí o texto fixo é
  (verbatim, inclusive "Lei,4"): *"Sociedade Cooperativa cfe Lei no 5.764/1971 Art. 3o. Isencao de CSLL cfe Lei,4 Art.
  39. Isencao de IRPJ cfe Lei no 9.580/2018 Art. 193. Mercadoria oriunda 100% de cooperado destinados ao Programa de
  Aquisicao de Alimentos - PAA. Nao incidencia de retencao de PIS/Pasep, COFINS e CSLL, conforme estabelecido no Art. 25
  da IN RFB 1.234, de 11 de janeiro de 2012."* e o bloco: *"DEPOSITO EM FAVOR DESTE EMITENTE: [conta]. AQUISICAO DE
  ALIMENTO ESCOLAR PARA ESCOLAS MUNICIPAIS CONFORME EMPENHO No [n]. Entrega em: [data]. Programa: [programa]."*; IRPJ 1,20%.
- **Programas da entrega** (cadastro): EJA, EMEF, EMEI, FILANTROPICAS, QUILOMBOLAS (base dos futuros recibos).
- **Ciclo SEFAZ:** numerar → montar XML 4.00 (pacote PL_010) → **assinar** → validar no XSD oficial → transmitir
  (síncrono) → autorizada (guarda `nfeProc`) / rejeitada (volta a editar, mesmo número) / denegada; sem resposta → **não
  reassina** (a chave mudaria): consulta pela chave; duplicidade (204) resolvida pela consulta. Cancelamento (24 h),
  carta de correção (até 20, texto de condição de uso exato do XSD), inutilização. DANFE via BrazilFiscalReport com logo.
- **Ao autorizar**, lança no financeiro (venda = a receber na categoria da operação; devolução de venda = a pagar);
  cancelada → lançamento cancelado. Notas importadas e entradas da produção não lançam (o pagamento ao produtor já entra
  pelos repasses).
- **Comandos:** `importar_notas_anteriores <zips>` (idempotente: notas, operações, destinatários ligados a compradores e
  cooperados — cria os que faltam —, NCM, emitente como na SEFAZ, conta de depósito, programas, numeração);
  `conferir_certificado --sefaz` (titular, CNPJ, validade, status do serviço = 107).

## 5. Decisões técnicas da NF-e (e por quê)

- **Assinatura XMLDSig feita à mão** (RSA-SHA1, digest SHA1, C14N inclusiva, `Signature` sem prefixo, irmã da
  `infNFe`). A biblioteca `signxml` gerava assinatura inválida ao trocar o prefixo `ds:`; o teste confere a assinatura
  do zero (digest + RSA) e que adulterar o XML a invalida.
- **SOAP 1.1 próprio** para a SEFAZ-RS (endereços e SOAPAction conferidos com a `nfelib`). O cliente SOAP da `nfelib`
  depende da `xsdata < 26`, que **não funciona no Python 3.14**; a `erpbrasil.assinatura` não instala no 3.14.
- **TLS verificado** com a raiz **ICP-Brasil v10** guardada no projeto (o servidor da SEFAZ-RS usa AC SERPRO SSLv1); a
  sessão usa a mesma raiz no contexto e no `verify` (o `requests` soma o `verify` ao contexto — teste com CA falsa).
  Nunca reenvia sozinho.
- **Certificado A1 só no servidor** (`/etc/coopema-pedidos/certificado.pfx`, root:coopema 640), senha num arquivo
  próprio (`FISCAL_CERTIFICADO_SENHA_ARQUIVO`) para não sofrer com aspas do systemd nem ficar no ambiente.
- **Esquemas oficiais** no projeto (`fiscal/schemas`, PL_010 com IBS/CBS; eventos de cancelamento e CC-e).
- **Numeração** continua após a última nota do sistema anterior (série 1, 32.565.541).
- **Texto** limitado ao Latin-1 do XSD (travessão vira hífen), sem quebras nem espaços duplos.

## 6. Armadilhas já encontradas

- `values_list(...).distinct()` com `ordering` padrão no modelo inclui o campo da ordenação → use `.order_by()` vazio.
- `Counter.update()` **soma** — não use para gravar texto num resumo.
- XMLs reais: zip corrompido inteiro (refazer download), notas de homologação trazem o nome obrigatório de teste no
  destinatário (não gravar como nome), textos com espaços múltiplos e grafias diferentes (normalizar: "EMEFs", "QUILOMBILAS").
- Importação por tela estoura o timeout do gunicorn (30 s): importar pelo terminal.
- `pkill -f padrão` mata o próprio shell que contém o padrão; use `pgrep -f 'padr[ã]o'`.
- Migrações de dados devem **congelar** listas (não importar `padroes.py` vivo).

## 7. Pendências conhecidas

- Recibos de entrega dentro do sistema (por programa), alimentando a nota do empenho.
- CAF e unidade produtiva dos 25 produtores criados a partir das notas.
- Contingência SVC-RS; envio automático de XML/DANFE por e-mail; NFS-e (trator).
- Contadora conferir as operações fiscais (casos a decidir: PAA com ICMS 12% desde mar/2026; vendas a escolas com forma
  de pagamento "cartão de débito"; CST 40 × 50) e a base do rateio das sobras.
- DANFE: valor por extenso e fonte sem serifa (o MS2 tinha; a biblioteca não).
- Organizar a agenda/rotas do trator a partir do caderno de campo (pedido futuro do usuário).

## 8. Como reproduzir com outro agente

1. Criar o projeto Django com os apps acima e o modelo de perfis/permissões (seção 3) antes de qualquer tela.
2. Implementar módulo a módulo na ordem: pedidos → cooperados → fornecimentos → atendimento → trator (com offline) →
   caderno → gerencial → assembleias → financeiro → fiscal; cada um com testes, histórico e entrada no CHANGELOG.
3. Para a NF-e, começar pelos esquemas oficiais e pelos XMLs reais da cooperativa (base das operações e da numeração);
   validar tudo no XSD; testar assinatura de forma independente; só então transmitir em homologação.
4. Sempre consultar o **Estatuto Social** e a contadora; não presumir tributação.
