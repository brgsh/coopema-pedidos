# COOPEMA — Next.js, lote inicial de staging

Primeira entrega funcional da migração integral planejada. A produção continua no Django anterior; não houve implantação nem retirada de rotas.

- [Relatório e parecer por lote](docs/RELATORIO_MIGRACAO_NEXTJS.md)
- [Acesso protegido e reprodução](docs/ACESSO_STAGING.md)
- [Arquitetura, contratos, coexistência e retorno](docs/ARQUITETURA_E_CONTRATOS.md)
- [Roteiro dos módulos e janeiro de 2027](docs/ROTEIRO_POR_MODULO_E_JANEIRO.md)
- [Matriz de paridade — 795 rotas Django](docs/MATRIZ_PARIDADE.csv)
- [Operações de 73 modelos do Admin ainda pendentes](docs/ADMIN_OPERACOES_PENDENTES.csv)

Código em `backend`, branch local `codex/frontend-nextjs-20261108`. Base operacional f93601f; candidato integrado anterior preservado em commit local próprio. O patch de migração é aplicado sobre esse candidato, não diretamente no ativo. Versões/commits e preservação final em `evidencias/estado-final.json`; hashes do código entregue em `evidencias/release-interface.json` e de todos os arquivos em `SHA256SUMS`.

Já funcionam no Next.js: login/logout/senha, menu por permissão e primeira jornada de consulta/conferência/seleção/emissão fictícia de Recibos, com PDFs do Django. As outras tarefas ainda usam a interface atual e continuam pendentes na matriz. Provas incluem 14 testes da API, regressão de 146 testes, Chromium com duas contas, concorrência fictícia, acessibilidade automática e R09.

Staging somente em loopback, com encaminhamento SSH conforme o guia. Mantida a raiz antiga de Recibos no Django; `/app/recibos/` é a entrada nova. Não registrar segundo worker, apagar filas, restaurar banco anterior ou implantar este pacote com base apenas no ensaio visual.

O pacote exclui banco, anexos do runtime, `.env`, corpus herdado, certificados A1/chaves privadas, tokens, `.git`, `node_modules` e `.next`. É necessário instalar dependências e preparar uma fixture nova conforme o guia para reproduzir em outra cópia. As comprovações fictícias podem expirar e bloquear nova emissão; a reimpressão dos recibos já emitidos permanece disponível.

Caso fiscal real/15 minutos, legado offline/aparelho físico, custódia do backup/OAuth e reconciliação de 26/10 seguem em trilhas próprias. Não foram aprovados por esta migração visual.

Os certificados públicos da autoridade certificadora pública ICP-Brasil, já presentes no código original, integram a entrega como âncoras de confiança. Não são certificados A1 nem contêm chaves privadas.
