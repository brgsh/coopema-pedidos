# COOPEMA — arquitetura da migração Next.js

08/11/2026 · primeira entrega em staging · sem implantação em produção.

## Fronteiras

O navegador usa uma origem. Um roteador local encaminha `/app/` e `/_next/` ao Next.js, e os demais caminhos ao Django. Os processos são separados. Nesta cópia, as portas 19100 (entrada), 19101 (Django) e 19102 (Next.js) escutam apenas em 127.0.0.1. O mecanismo não altera o túnel ou os serviços operacionais.

```mermaid
flowchart LR
  N[Navegador autenticado] --> R[Mesma origem :19100]
  R -->|/app e /_next| F[Next.js :19102]
  R -->|/api/v1 e rotas atuais| D[Django :19101]
  D --> S[Serviços e permissões existentes]
  S --> B[SQLite e anexos fictícios isolados]
```

Next.js apresenta formulários, filtros e resultados. Não acessa SQLite, certificados, credenciais ou serviços da SEFAZ. Django decide autorização, vínculo de rede/objeto, conferência documental, reserva, numeração, emissão e integridade do PDF. A nova API chama `recibos.servicos`, `smed_servicos`, `AuthenticationForm` e `PasswordChangeForm`. Não há segunda implementação das regras no navegador.

## Sessão, dados pessoais e cache

O login cria a sessão nativa do Django, com rotação e CSRF. Logout é POST com CSRF. A troca de senha usa os validadores atuais, preserva a sessão pelo mecanismo do Django e encerra a obrigação de senha provisória do cadastro. Essa obrigação continua bloqueando as operações de negócio. Usuário inativo continua sem acesso.

O HTML de Next.js é uma estrutura estática sem informações pessoais. Nome, menu, permissões e resultados vêm de solicitações autenticadas `credentials: same-origin` e `cache: no-store`; não se usa cache de dados autenticados, renderização pessoal no servidor ou pré-carregamento de respostas por usuário. A entrada acrescenta `private, no-store, max-age=0` às páginas, APIs, downloads e telas antigas. Apenas os arquivos versionados em `/_next/static/` podem manter cache público. Esses cabeçalhos também abrangem erros da API. Links usam navegação normal, sem prefetch autenticado do Next.js.

As telas pessoais são desmontadas quando a aba fica em segundo plano e a sessão é verificada ao voltar. A troca de conta nas abas e na interface antiga usa o evento de autoria de R09, além do aviso da nova interface. O cliente confere a autoria retornada pelo servidor. Uma sessão expirada limpa o resultado e apresenta o login. Isso complementa a autorização em todas as chamadas; esconder um botão não concede nem retira permissão.

As permissões de Recibos continuam sendo as da matriz existente em `pedidos/perfis.py`. Atualmente os perfis autorizados têm acesso às redes do módulo: não existe uma restrição individual por rede no cadastro de equipe. A API verifica que modalidade, escola, rota, entrega e recibo pertencem à rede/data solicitadas. Essa verificação impede misturar objetos entre contextos; não deve ser descrita como segregação por rede que o sistema atual não possui. Criar tal segregação exigiria política e implementação próprias.

Na configuração futura de produção, manter HTTPS, cookies Secure/HttpOnly/SameSite, domínio permitido, origem CSRF e confiança exclusiva no roteador. O roteador de ensaio descarta cabeçalhos encaminhados pelo cliente e `x-middleware-subrequest`, valida Host e fixa o encaminhamento local. Não é configuração pronta para exposição pública: não há TLS ou operação permanente instalada neste lote.

## Contratos v1

| Método e caminho | Finalidade | Controle |
|---|---|---|
| GET `/api/v1/contexto/` | Nome, perfil, menu e permissões; inicialização CSRF | Sessão; 401 anônimo com token CSRF de inicialização |
| POST `/api/v1/auth/login/` | Autenticar com usuário/senha | CSRF e AuthenticationForm |
| POST `/api/v1/auth/logout/` | Encerrar sessão | Sessão e CSRF |
| POST `/api/v1/auth/senha/` | Trocar senha | Sessão, CSRF, senha atual e validadores Django |
| GET `/api/v1/recibos/` | Consulta/conferência | `recibos.ver` e contexto dos filtros |
| GET `/api/v1/recibos/previa.pdf` | Inspeção sem numeração | `recibos.ver`, modelo e seleção filtrada não vazia |
| GET `/api/v1/recibos/<id>/pdf/` | Reimprimir documento congelado | `recibos.ver`, rede/data/status e hash do snapshot |
| POST `/api/v1/recibos/emitir/` | Emitir seleção explícita | `recibos.emitir`, CSRF e revalidação transacional existente |

JSON tem `versao: 1`. Datas de negócio são `AAAA-MM-DD`; quantidades são strings decimais, valores monetários são inteiros em centavos. `null` significa valor ainda pendente, não zero confirmado. A conferência cadastral e a comprovação documental têm indicadores próprios. Mesmo positivas, elas não substituem os outros requisitos de emissão, como modelo, preço, rota e configuração.

Filtros opcionais vazios significam todas as opções daquele eixo. Uma opção explícita desconhecida ou de outra rede resulta em 404. Data malformada, página fora do resultado ou estado inválido resultam em 422. A página tem até 20 entregas; a chave da linha é a entrega, mantendo escola × modalidade separadas. Os três estados são pronto para conferência, pendente e emitido. O estado do recibo salvo é distinto de pendências atuais da programação.

Erros esperados usam `{versao: 1, erro: {codigo, mensagem, campos}}`, sem traceback. A API diferencia sessão (401), permissão/CSRF/senha provisória (403), contexto inexistente (404), método (405), validação (422) e indisponibilidade (500). Emissão pode retornar 200 com lista de pendências e nenhum emitido; o cliente deve ler o resultado e não supor sucesso fiscal pelo HTTP. O serviço existente não cria reserva quando não encontra elegível.

Na emissão, `entregas` é uma lista obrigatória de 1 a 200 IDs distintos, inteiros positivos. Lista vazia jamais significa todos. `aceitar_variante_longa` é booleano e exige opção explícita na interface. IDs de outra rede/data são rejeitados antes da chamada. O serviço revalida provas e numeração dentro da transação; reenvios de entregas emitidas não geram segunda emissão.

## Coexistência e retorno

`runtime/rotas.json` admite `recibos: atual|next`. A troca afeta apenas GET/HEAD de `/recibos/` no staging. `/app/recibos/` permanece uma entrada explícita da nova interface. `/legado/recibos/` chega ao painel Django por uma via preservada. PDFs, ações antigas, abas e APIs continuam no Django. Uma configuração inválida interrompe o roteamento com 503 para revisão; não escolhe um destino silenciosamente.

O retorno de interface consiste em selecionar `atual`, sem reinstalar código, restaurar banco ou perder emissões feitas na janela. Este lote não acrescenta migrações de esquema às 88 herdadas do candidato. A passagem do ativo de 86 para esse candidato é uma decisão de backend independente, com a composição já documentada; não se deve publicar a interface ignorando essa dependência.

Antes de uma publicação futura: obter captura coerente atual, testar o candidato exato, conferir sessão/cookies/CSRF sob HTTPS, verificar erros e tempo de resposta, acompanhar cada rota trocada e manter a via antiga. Se houver falha de interface, retornar por rota. Se houver problema de dados/backend, preservar o estado atual e investigar; restaurar um banco anterior exige conciliar emissões, reservas, anulações, snapshots, anexos e efeitos fiscais posteriores ao corte. Elevar a sequência ou reemitir documentos entregues não resolve essa reconciliação.

## Offline

Este lote mantém o único worker R09 v5 e os arquivos de fila/cifra do candidato de 07/11. Next.js não registra worker nem envia filas. O worker existente não armazena APIs ou telas pessoais novas de Recibos. Caderno e trator continuam no Django e usam sua fila cifrada, prova de autoria e deduplicação no servidor. O login/logout novo limpa somente a chave da sessão da aba, sem apagar ou atribuir a fila a outra conta.

O ensaio de convivência verifica duas contas na mesma origem, leitura e envio cruzados, retorno à fila A, reenvio sem duplicação e legado sem dono. Migrar campo/trator exigirá contrato próprio de fila e aceite físico antes de trocar suas telas. Não instalar segundo worker sobreposto. Qualquer evolução deve inventariar filas/rascunhos, manter os dados anteriores, definir versão compatível e testar atualização e retorno. Worker e banco do navegador não podem ser revertidos apagando filas. O legado sem autoria continua em conciliação com o responsável, sem migração automática.

## Referências

Os contratos seguem a [proteção CSRF do Django](https://docs.djangoproject.com/en/5.2/howto/csrf/) e a separação de apresentação prevista em [Server and Client Components](https://nextjs.org/docs/app/getting-started/server-and-client-components). O encaminhamento por caminhos preserva a coexistência descrita nas [rewrites do Next.js](https://nextjs.org/docs/app/api-reference/config/next-config-js/rewrites), embora este ensaio use um roteador local separado para tornar a troca e o retorno explícitos. Versões instaladas e dependências estão fixadas no package-lock; verificar atualizações e avisos novamente antes de qualquer publicação.
