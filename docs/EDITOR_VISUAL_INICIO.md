# Editor visual da página inicial

Primeira entrega do editor de montagem interno da COOPEMA, restrito à página inicial. O acesso aparece em **Página inicial → Editar tela** para o perfil Administrador. Não existe editor para as demais páginas nesta entrega.

A biblioteca contém boas-vindas, cartão real de prioridade, tarefas, cartões de acesso, textos, formas e ícones. Elementos permitidos podem ser selecionados pelas camadas, movidos, redimensionados, alinhados horizontalmente, ordenados ou removidos. Setas ajustam posição; Shift + setas ajusta tamanho. Boas-vindas é obrigatório para manter a identificação da página. Posições de computador e celular são independentes.

A grade impede a sobreposição entre blocos de conteúdo. Formas são decorativas, ficam atrás do conteúdo e não recebem ações. O texto é literal; não aceita HTML executável. A paleta de texto acompanha os temas claro/escuro. Componentes, propriedades, coordenadas, tamanhos e destinos são validados no Django. Não há HTML/CSS/JavaScript livre ou URLs arbitrárias.

## Dados e permissões

`layout.editar` e `layout.publicar` são capacidades exclusivas do perfil Administrador no Django. Uma conta comum não consulta o editor nem salva/publica/reverte pela API. Os dados continuam vindo das APIs e do escopo da conta autenticada. O modelo armazena referências a componentes, nunca cópias de dados de uma conta ou permissão de negócio.

A prévia de outro perfil usa blocos de estrutura, sem personificar ou consultar outra conta. Os cartões publicados resolvem os dados e acessos da sessão real. Menu, cabeçalho, conta, avisos e fila do aparelho permanecem fora da área editável.

## Persistência e concorrência

O app `editor_visual` possui uma migração inicial aditiva, com duas tabelas: estado/rascunho por tela e perfil e versões publicadas. O histórico conserva autor, nome à época, instante, ação, versão de origem e documento publicado. Reversão e retorno ao padrão criam novas versões e preservam o rascunho salvo.

Toda gravação exige a revisão conhecida do estado. Uma revisão obsoleta ou concorrência de escrita recebe HTTP 409 sem sobrescrever a outra edição. Os ajustes locais permanecem disponíveis para baixar e comparar antes de recarregar. Rascunhos só são persistidos quando o Administrador os salva.

A proteção existente que limpa o DOM de abas ocultas foi preservada. Um checkpoint volátil de apresentação, vinculado à identidade da conta, permite retomar ajustes locais na mesma conta; não é salvo em localStorage, sessionStorage ou na fila. Logout, troca de identidade e anúncio de troca de conta descartam esse checkpoint. O conflito conserva sua revisão original mesmo após ocultar/retomar a aba.

## Publicar e voltar

Escolha o perfil, ajuste computador/celular, salve e confira o rascunho. **Publicar para o perfil** exige confirmação. As contas daquele perfil passam a receber a composição após consultar novamente sua página inicial. O histórico oferece **Voltar à versão** e **Restaurar padrão original**.

Publicar o código apenas disponibiliza o editor: a migração não cria layouts nem rascunhos. A página atual continua como padrão até uma publicação explícita pelo Administrador. Falha ao consultar/validar um layout personalizado usa a página padrão.

O retorno operacional troca o código e conserva o banco corrente. As tabelas adicionadas permanecem no banco e são ignoradas pela versão anterior. Não execute migração reversa nem restaure um banco antigo sobre emissões/gravações posteriores. O ensaio de migração e retorno usa somente cópias fictícias.
