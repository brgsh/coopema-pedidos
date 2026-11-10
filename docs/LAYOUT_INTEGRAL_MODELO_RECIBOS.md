# Identidade integral da interface COOPEMA

O modelo aprovado de Conferência de Recibos passa a ser a identidade compartilhada da interface: cabeçalho, símbolo, menu lateral de 175 px, área de trabalho verde, tipografia, cartões, filtros, tabelas, formulários e estados públicos. Em telas de até 740 px, os menus usam abertura por botão, fechamento por Escape e retorno do foco. A paleta acompanha o tema claro/escuro.

## Abrangência

| Superfície | Integração |
| --- | --- |
| Início, conta, senha e fila do aparelho | `frontend/components/workspace.tsx` |
| Pedidos, Fornecimentos e Recibos, incluindo detalhes e ações contextuais | Mesmo Workspace, componentes especializados e identidade compartilhada |
| NF-e, Financeiro, Cooperados/Capital, Assembleias, Atendimento, Caderno e Trator | Workspace e `dominios.tsx`; valores simples em cartões e listas completas em painéis responsivos |
| Gestão, Auditoria, Administração e Cadastros gerais | Mesmo Workspace; permissões e contratos recebidos do Django |
| Páginas nativas Django | `pedidos/base.html`, herdado por 151 templates de páginas |
| Login nativo, offline e erros 400/403/404/500/CSRF | Templates próprios com a mesma identidade |
| Administração técnica Django | `templates/admin/base_site.html`; preserva widgets, filtros, ações, histórico, popups e confirmações nativos |
| Indisponibilidade e manutenção do gateway | Mesmo CSS; preserva códigos HTTP e respostas de API |
| Erros, indisponibilidade e página ausente Next.js | Componentes públicos e limites de erro próprios |

O CSS canônico é `pedidos/static/pedidos/modelo-global.css`, importado pelo Next.js e servido pelo Django. Os adaptadores nativo e administrativo complementam esse arquivo. Ícones vetoriais existentes e Lucide mantêm suas licenças.

## Contratos preservados

Menus nativos mantêm os destinos anteriores e suas condições de perfil/permissão. Formulários continuam usando os mesmos campos, destinos, CSRF e serviços. A alteração de configuração limita-se à procura de templates do projeto para personalizar páginas administrativas e de erro.

Não há alteração de modelos, migrações, URLs, regras fiscais, permissões de servidor, contratos de API ou geradores de PDF oficial. O worker recebe somente a apresentação do aviso e os arquivos públicos de estilo/ícones; nomes dos caches cifrado e estático, fila, chaves, autoria e política de envio permanecem os anteriores.

## Validação e publicação

Implementação preparada em cópia isolada, com dados fictícios. A entrega inclui inventário, matriz de navegador e evidências de testes. Cobertura estrutural de templates não significa a execução de cada combinação possível de filtros, objetos e ações.

A publicação desta alteração global deve usar uma nova versão, seu próprio aceite e os procedimentos operacionais existentes. Esta implementação não executa deploy, push, restauração ou ajuste de dados históricos.
