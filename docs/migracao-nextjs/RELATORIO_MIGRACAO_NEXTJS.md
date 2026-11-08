# COOPEMA — primeira entrega da migração Next.js

**08/11/2026 · staging isolado · produção preservada.**

Há uma interface Next.js funcional integrada ao Django para autenticação e a primeira jornada de Recibos. Foram implementados consulta/conferência, filtros, paginação, pendências, produtos e origem do último ajuste, prévia, reimpressão e emissão de seleção explícita. O Django conserva as decisões fiscais, permissões, numeração e PDFs. A migração integral permanece organizada em lotes; os demais módulos e as operações do Admin ainda não têm paridade Next.js demonstrada.

## Ponto de partida e preservação

| Item | Conferido |
|---|---|
| Workspace anterior | `/home/pedro/coopema-pedidos`, branch `feat/decisoes-gestor-2026-11-01` |
| Aplicação ativa | `/opt/coopema-pedidos`, branch `main` |
| Commit ativo e do workspace anterior | `f93601f211dc57c560eef1175f702d46818f49d2` |
| Novo diretório | `/home/pedro/staging-coopema/frontend-nextjs-20261108` |
| Repositório novo | Subdiretório `backend`, branch `codex/frontend-nextjs-20261108` |
| Base integrada preservada | 536 hashes do candidato de 07/11 conferidos; base local `7ff15418d5869b53fefa0ac874f82b11480bf7f9` |
| Dependências do candidato | 88 migrações em staging; ativo continua com 86 |
| Interface | Next.js 16.4.5, React 19.3.1, TypeScript 5.9.3; Node 22.22.1 |

O workspace anterior mantém apenas os não rastreados já existentes `DIAGNOSTICO_COMPLETO_SISTEMA.md` e `error.log`. O ativo permanece sem alterações locais rastreadas. Aplicação, túnel e rede permaneceram ativos com os mesmos PIDs observados: 1216898, 311114 e 1549735. Não houve push, implantação, migração operacional, emissão real, nova consulta SEFAZ, alteração de rede ou ativação de agendamento.

O clone local herdou dois TSVs de cadastro já rastreados no commit original. Foram preservados sem alteração, não usados nos ensaios e excluídos do pacote. O executor bloqueia sua leitura, além de bloquear banco, anexos e configuração operacionais. As 536 entradas do manifesto de código não incluem esses dois arquivos; por isso contagem de arquivos do manifesto e contagem total do Git são conceitos distintos. Nenhum banco real foi copiado para esta tarefa.

Foram consultadas as propostas 07 e 08 e o inventário da auditoria de 03/11, os relatórios do controle e piloto de 06/11 e o relatório de pré-lançamento/R09/backup de 07/11. As duas propostas foram preservadas como referência em `docs`. O candidato integra as correções anteriores; esta tarefa não as apresenta como implantação realizada.

## Inventário vivo e paridade

O resolver ativo confirmou **784 rotas, sendo 520 do Django Admin**, exatamente como o CSV histórico de 03/11. São **73 modelos registrados no Admin**. O candidato desta entrega tem **795 rotas Django**: três acréscimos herdados do candidato integrado/R09 e oito novos contratos da interface. As quatro páginas Next.js são contadas separadamente. **Nenhuma rota anterior foi retirada.**

Os arquivos `MATRIZ_PARIDADE.csv` (795 linhas) e `ADMIN_OPERACOES_PENDENTES.csv` (73 modelos) registram módulo, rota, tarefa/nome, permissão, perfis conhecidos, chamadas de serviço e templates identificados, proposta de rota nova, validação e cobertura ainda necessária. O JSON do inventário também preserva as implementações de autorização do ModelAdmin. A extração foi feita sem conexão a banco ou execução de views.

Tipos como página/jornada, ação, download e auxiliar são uma classificação inicial por resolver e código. Uma URL parametrizada pode atender várias ações; um nome genérico não comprova seu uso real. Ainda é necessário fechar campos, inlines, formulários, permissões internas e uso por perfil na homologação de cada jornada. Não há evidência suficiente para remover uma função por suposto desuso. Nenhuma operação do Admin foi contada como migrada por ter apenas um link ao Django, e seu uso residual técnico não foi aprovado.

## O que já funciona no Next.js

| Jornada | Resultado e evidência | Limite |
|---|---|---|
| Login/logout | Sessão nativa Django, CSRF, troca em duas abas e limpeza ao expirar; navegador e API | HTTPS operacional ainda requer ensaio na futura configuração |
| Minha senha | Senha atual incorreta rejeitada; nova senha autentica; sessão mantida e senha fictícia restabelecida | Somente conta fictícia; obrigação de senha provisória coberta pela API |
| Navegação por perfil | Menu vem da matriz Django; grupos de tarefas; NF-e separado de Notas do produtor | Links dos demais módulos chegam às telas atuais e continuam pendentes |
| Consulta de Recibos | Rede/data, modalidade, rota, escola e estado; páginas de 20; mesmo prédio em modalidades distintas | Ainda não substitui todas as abas e relatórios do módulo |
| Conferência e fonte | Pendências do serviço; eixos cadastral/documental distintos; origem, quantidade original/ajustada e motivo do último ajuste | Trilha histórica completa e edição continuam na interface atual |
| Prévia/reimpressão | Serviço/PDF Django; reimpressão byte a byte igual à anterior; contexto de rede/data e hash verificados | Prévia não comprova emissão nem entrega; tabela mostra programação atual, PDF emitido usa dados preservados |
| Emissão | Seleção explícita; confirmação humana; revalidação transacional do serviço; ensaio fictício concorrente sem duplicação | Nenhuma elegibilidade fiscal real foi criada ou aprovada |

Abas de importação, SMED, alterações, documentos, configuração, modelos, trilha, anulação e controle fiscal continuam no Django. O painel oferece acesso preservado a elas; isso não constitui migração dessas operações. Canceladas e anulados têm contagens da rede/data completas e acesso à consulta antiga, identificadas separadamente do resumo filtrado.

A numeração e o snapshot não foram reimplementados no navegador. Lista vazia de emissão retorna 422 e não representa todos. Dados incompletos recebem pendências do serviço. O usuário pode abrir documentos/configuração/entrega conforme a permissão, mas precisa resolver a fonte correta; não existe botão para completar vínculos fiscais por inferência. Valor pendente não é apresentado como zero definitivo. Um recibo já emitido continua reimprimível por seus dados congelados mesmo que a programação atual tenha mudado.

## Validação realizada

| Verificação | Resultado | Arquivo de evidência |
|---|---|---|
| API nova | **14 testes passaram**; perfis, cliente/cooperado, CSRF, senha provisória, filtros vazios/inválidos, objetos entre redes, paginação, seleção, bloqueio sem reserva e snapshot/PDF | `testes-api-finais.log` |
| Regressão integrada | **146 testes passaram**, 80,518 s de execução; Recibos, fiscal relacionado, concorrência, campo/trator e R09 | `regressao-integrada.log` |
| Build e TypeScript | Build otimizado das quatro páginas e verificação de tipos concluídos | `next-build.log`, `typescript.log` |
| Dependências | Auditoria npm do lockfile: zero avisos no momento registrado | `npm-audit.json` |
| Navegador | Chromium 156.0.8078.4; login/logout, filtros, vazio/erro, PDF idêntico, emissão fictícia, duas requisições simultâneas, troca em duas abas e sessão expirada | `navegador-next.json` |
| Celular e teclado | 360/390/768 px sem overflow da página; menu e link de salto ao conteúdo; senha em 390 px com locale pt-BR | `navegador-next.json`, `senha-navegador.json` |
| Acessibilidade automática | axe-core 4.14.0 sem violações nas regras WCAG A/AA/2.1 AA exercitadas, com conferência carregada | `acessibilidade.json` |
| Roteamento e retorno | Django → Next → Django, sem reinício, preservando sessão, números/hashes e PDF; via legada sempre acessível | `troca-e-retorno-rotas.json` |
| Isolamento | Banco/configuração operacionais, corpus herdado, escrita externa, conexão externa e subprocesso recusados antes do acesso | `isolamento.json` |

As contagens de grupos não representam cobertura inédita somável: há heranças/sobreposição nos testes de regressão e nas rodadas anteriores. A suíte histórica completa de 814 testes não foi repetida nesta entrega. A execução dos testes não inclui aprovação humana de todas as tarefas nem prova de carga operacional.

As primeiras rodadas detectaram nomes acessíveis inadequados nos selects, corrigidos na interface. Houve também correções no ensaio de navegador para selecionar o título visível em vez da opção escondida e distinguir o alerta da aplicação do anunciador de rota do Next.js. A captura e o axe finais aguardaram a conferência carregar. A preparação foi repetida após a conclusão das migrações fictícias para resolver uma colisão inicial de sequência de inicialização; o controlador agora aguarda as portas antes de indicar prontidão. Esses problemas não afetaram produção.

## R09 e dados do navegador

O ensaio usou duas contas fictícias de campo/trator na mesma origem e login/logout pela nova interface. O worker, a cifra e o contrato de autoria do candidato anterior foram mantidos; Next.js não criou um segundo worker nem consumiu a fila.

| Cenário | Resultado observado |
|---|---|
| B lê fila, rascunho ou página em cache de A | Não leu |
| Chave de A retida na sessão de B | Não retida; IndexedDB sem texto de A em claro |
| Envio forçado com prova A sob sessão B | HTTP 403 |
| Retorno a A | Fila e rascunho recuperados; recarregamento offline funcionou |
| Envio e replay nos dois fluxos | Autoria A; um registro em caderno e um em trator, sem perda/duplicação |
| Registro antigo v1 sem autoria | Preservado, sem atribuição automática; novas gravações bloqueadas para conciliação |

Evidência: `r09-convivencia-next.json`. Isso valida a convivência em Chromium e perfil controlado; não encerra o saneamento de aparelhos com filas antigas. Permanecem pendentes Android físico, câmera/GPS reais, retomada após encerramento prolongado pelo sistema, outros navegadores e impressão física. O resultado automático de acessibilidade não substitui leitor de tela e teste humano. Campo e trator continuam na interface atual até a migração e o aceite próprios.

## Parecer por lote

| Lote | Classificação | Condições |
|---|---|---|
| N0 — estrutura, autenticação e navegação | **Apto para aceite em staging** | Homologar encontrabilidade por perfil e verificar HTTPS/cookies/cabeçalhos na configuração de publicação |
| N1 — primeira jornada de Recibos | **Apto para demonstração em staging; condicionado para promoção** | Aceite do operador, composição exata do backend, caso real elegível e decisões fiscais próprias; demais abas seguem pendentes |
| R09 — convivência com interface nova | **Condicionado** | Prova técnica passou; legado e aparelhos físicos continuam pendentes |
| Demais módulos e operações do Admin | **Pendentes de implementação e validação Next.js** | Usar roteiro e matriz, manter interface anterior disponível |
| Troca em produção/retirada de telas | **Não executada** | Decisão de publicação por lote, captura coerente atual, observação e retorno ensaiado |

O código de API deste lote depende do candidato integrado de Recibos, não apenas do ativo f93601f. As duas migrações aditivas e o controle fiscal/R09 herdados continuam sujeitos ao aceite de backend documentado anteriormente. Não se deve aplicar o patch de interface sozinho ao ativo e presumir compatibilidade demonstrada.

## Próximos aceites e entrega

O ambiente pode ser acessado por encaminhamento SSH conforme `ACESSO_STAGING.md`. O roteamento final mantém a raiz antiga de Recibos no Django; `/app/recibos/` é a entrada de validação. Há instruções para iniciar/parar somente os três processos locais e reproduzir as fixtures em outra cópia.

O roteiro por módulo apresenta faixas de esforço, critérios para retirar cada tela e proposta de ensaios em 14/12 e 21/12. As janelas 04/01 ou 11/01/2027, 08h–09h de Brasília, continuam propostas. Janeiro pode abrir com lotes aprovados no Next.js e as tarefas ainda não validadas na interface atual. Não há promessa demonstrada de cobertura integral até essa data.

Continuam em trilhas próprias: caso fiscal real representativo e confiança documental independente; decisão sobre os 15 minutos; conciliação offline e aceite físico; custódia externa das chaves/OAuth dedicado para o novo backup diário. A resposta anterior “Não sei confirmar” sobre custódia continua impedindo ativar esse agendamento. A rotina legada permanece como estava. A reconciliação de 26/10 depende de XMLs, vínculo oficial do empenho e comprovantes; esta migração não alterou dados históricos.

O pacote final contém código, documentação, matriz, evidências e manifesto. Exclui bancos, anexos do runtime, corpus herdado, `.env`, certificados A1/chaves privadas, tokens, `.git`, dependências instaladas e builds. O resumo final de versão e estado dos processos fica em `evidencias/estado-final.json`.

As provas fictícias têm idade e podem expirar durante a demonstração prolongada. Por isso o último ensaio de consulta registra sua própria contagem de pendências, sem presumir as 25 entregas prontas do início. Não houve renovação automática de consulta ou redução do prazo para conservar um estado verde. O histórico das emissões fictícias permanece preservado, e a reimpressão continua baseada no snapshot.

Os certificados públicos da autoridade certificadora pública ICP-Brasil, já presentes no código original, integram a entrega como âncoras de confiança. Não são certificados A1 nem contêm chaves privadas.
