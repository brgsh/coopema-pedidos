# COOPEMA — roteiro de migração e abertura de janeiro de 2027

08/11/2026 · proposta revisável após aceites de cada lote.

A meta permanece janeiro de 2027. O código inspecionado tem 264 rotas fora do Admin e 73 modelos no Admin. Rotas incluem downloads, ações, integrações e páginas parametrizadas; não são 264 telas. É possível abrir janeiro com uma composição de módulos validados no Next.js e módulos preservados no Django. A cobertura integral não tem prazo demonstrado para uma troca única em janeiro.

## Lotes e estimativa inicial

Estimativas em dias úteis de implementação e validação por pessoa dedicada. São faixas de planejamento, não prazo contratado: dependem de entrevista com usuários, campos e ações dos formulários, integração e homologação. As operações de Admin que já possuem tela de negócio entram no respectivo módulo; a linha Admin abaixo é somente o trabalho adicional após cruzar essa cobertura, sem somar todos os CRUDs duas vezes. A matriz completa permanece a fonte de escopo.

| Ordem/lote | Rotas atuais fora do Admin | Faixa inicial | Dependências e aceite |
|---|---:|---:|---|
| 0. Sessão, navegação e componentes | Parte das 45 de pedidos | 3–5 | Login/logout/senha, CSRF, cache e menus; primeira implementação neste lote |
| 1. Recibos | 16 no ativo; 18 no candidato | 8–14 | Primeira consulta/emissão já implementada em staging; faltam importações, documentos, configuração, modelos, anulação e controle fiscal em Next |
| 2. Pedidos das escolas e cadastros | 45, incluindo autenticação | 10–18 | Cliente vê apenas seus contratos/pedidos; cotas, cancelamento, AFs, anexos, guias, exportação, equipe e acessos |
| 3. Fornecimentos e notas do produtor | 35 | 8–14 | Distribuição/recebimento e extrato por cooperado; anexos e repasses; manter separado de NF-e |
| 4. NF-e | 23 | 10–18 | Preparação, documentos, certificado e chamadas oficiais no servidor; sem inferir novas autorizações de consumo |
| 5. Financeiro | 24 | 10–18 | Lançamentos, conciliação, duplicidade, permissões de consulta/edição e exportação |
| 6. Cooperados e capital | 40 | 12–20 | Livro, parcelas, admissão/desligamento, acessos e isolamento por titular |
| 7. Gestão e pendências | 2 | 3–5 | Depende dos contratos dos módulos, inclusive separação de acesso financeiro |
| 8. Assembleias e governança | 13 | 5–9 | Atas, livros, cargos, documentos e permissões de consulta/edição |
| 9. Atendimento e avisos | 13 | 4–7 | Solicitações/respostas, anexos, notificações e confirmação por titular |
| 10. Caderno de campo | 24 | 10–16 | Contratos da fila, autoria/cifra, ciclos, câmera/GPS e ensaio físico |
| 11. Trator | 28 | 12–20 | Agenda/OS, sequência de execução, vistorias, fotos/GPS, fila e valores |
| 12. Lacunas de negócio do Admin | 520 rotas para 73 modelos | A estimar por operação; reservar 15–30 inicialmente | Inventariar campos, ações, inlines, permissões de objeto, histórico e exportações. Reserva pode crescer; não é aceite de 73 equivalentes |

Há ainda um redirecionamento genérico identificado no resolver. Os números das linhas não devem ser somados com as rotas do Admin nem com os novos contratos JSON para estimar quantidade de telas. Um link para o Django preserva continuidade e continua pendente na matriz Next.js.

## Cadência proposta

- **Novembro:** aceitar a primeira fatia de Recibos; entrevistar um representante de cada perfil; priorizar as abas restantes, pedidos e fornecimentos. Manter matriz por operação e registrar dúvidas antes de retirar telas.
- **Até 11/12:** escolher quais lotes têm evidência suficiente para a abertura e congelar seu escopo. Validar aparelhos, impressão e recuperação operacional necessários a esses lotes. Os demais módulos continuam na interface atual.
- **14/12:** ensaio completo da composição candidata exata, com dados fictícios e perfis permitidos/negados. Medir tarefas, erros, sessão, impressão e retorno por rotas.
- **21/12:** repetir os cenários corrigidos, registrar responsáveis e pendências; manter tempo para retorno se o aceite falhar.
- **Janeiro:** janela proposta de **04/01/2027, 08h–09h**, com alternativa de **11/01, 08h–09h**, no horário de Brasília. As datas ainda dependem da confirmação do gestor e da decisão de publicação por lote. Escolher uma janela não executa implantação.

Não encaixar artificialmente todo o roteiro nessas datas. Se uma jornada não estiver validada, seu acesso continua no Django e sua substituta permanece em staging. Depois da abertura, avançar nos lotes remanescentes até a paridade integral, com revisão da estimativa a cada aceite.

## Critério para retirar uma tela antiga

O equivalente Next.js deve cobrir a tarefa inteira, com os mesmos dados e efeitos: acesso e permissão por objeto/titular/rede, campos, validações, filtros vazios, links diretos, paginação, anexos, uploads, exportações, erros, teclado, celular e impressão. Ações de negócio precisam de teste permitido e negado; consulta não comprova edição. A evidência deve indicar a versão e a fixture. Operações usadas apenas no Admin continuam pendentes até existir equivalente funcional.

O aceite exige demonstração pelo perfil responsável e verificação de que não depende de um link à antiga para concluir a própria tarefa. Manter o acesso anterior até esse ponto. Uso residual do Django Admin só pode ser restrito a ferramenta técnica depois de decisão explícita e inventário das operações remanescentes; não foi aprovado neste lote.

## Decisões concretas do gestor

| Decisão | Efeito | Estado |
|---|---|---|
| Representantes de equipe, cooperados, escolas e administração; operações realmente usadas no Admin | Define prioridade e evita retirar tarefas usadas | Pendente; não há telemetria/entrevista suficiente |
| Aceitar a taxonomia do menu e os estados da conferência | Consolida linguagem e encontrabilidade | Proposta implementada para ensaio; validar por perfil |
| Lotes de abertura e janela de janeiro | Define publicação gradual e responsáveis pelo retorno | Pendente |
| Caso fiscal real representativo, fontes e confiança independente | Pré-condição da liberação do controle fiscal real | Pendente, separado da evolução visual |
| Política de frescor de 15 minutos | Capacidade e comportamento de consulta em operação | Continua proposta, sem aprovação inferida |
| Conciliação das filas antigas sem autoria e aparelho/navegador alvo | Permite promover o offline com segurança de autoria | Legado preservado; aceite físico pendente |
| Custódia externa recuperável das chaves e OAuth dedicado do backup | Permite ativar o novo agendamento após nova prova | Não confirmados; rotina nova continua desativada |

A reconciliação fiscal de **26/10** mantém trilha própria: XMLs, vínculo oficial do empenho por modalidade, comprovantes e decisão específica. Os dados fictícios com essa data não resolvem nem aprovam o caso real. Nenhum ajuste histórico, consulta externa adicional ou ativação de backup faz parte deste lote visual.
