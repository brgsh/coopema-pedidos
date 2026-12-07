# Histórico de mudanças

Toda mudança que vai para o ar entra aqui, da mais nova para a mais antiga.
O detalhe de cada alteração no código está no histórico do Git (`git log`).

## [Não publicado]

### Organização: publicação por um script só
- `deploy/publicar.sh <commit>` substitui os scripts `publicar-<assunto>.sh` que ficavam na pasta pessoal: confere
  que a versão no ar está no histórico do commit (nada sai do ar sem querer), mostra commits, migrações e rotinas
  novas, pede confirmação, e instala sozinho serviços/rotinas novos de `deploy/`.
- `deploy/salvar-senha-ghc.sh` e `deploy/salvar-senha-prefeitura.sh` passam a ficar no repositório.

### Novo (não publicado): medição do assistente e tela "Uso do assistente"
- Cada sugestão do assistente agora guarda o que a pessoa fez com ela: **usada como veio**, **corrigida** (e quais
  campos mudou) ou **descartada**. Vale para atendimento, avisos, caderno de campo e contratos/AFs do Estado; as
  propostas da SMED já tinham aplicada/descartada.
- Tela **Uso do assistente** (`/assistente/uso/`, menu Administração, para quem vê os números da gestão): pedidos,
  erros, tempo típico, quanto foi usado como veio/corrigido/descartado e os campos mais corrigidos por tarefa;
  modelo e versão do llama.cpp no ar; últimos erros e pedidos.
- A caixa do assistente mostra o tempo típico daquela tarefa (pelos últimos pedidos), avisa no título da aba quando
  a sugestão fica pronta e lembra que dá para ditar pelo microfone do teclado. Na prévia ou no formulário
  preenchido, "Não usar esta sugestão" / "Descartar" registram o descarte.
- **Assistente mais rápido e sem travar:** a resposta agora sai primeiro sem a "gramática" do llama.cpp, com o
  formato conferido pelo sistema; a gramática fica só para a segunda tentativa. Ela travava no meio de textos com
  valores (ex.: "R$ 4.120,30") e gastava minutos: o resumo semanal caiu de ~220 s para ~55 s no teste. O llama.cpp
  mais novo (8b8662c, 07/12/2026) foi testado e trava igual, por isso não foi trocado.
- Atendimento: "sugestão" para a cooperativa (comprar caixas, por exemplo) não é mais classificada como equipamento.
- `manage.py avaliar_assistente [--url ...]`: bateria com textos reais (abrir solicitação, avisos) contra o modelo
  de verdade, para comparar versões do llama.cpp, do modelo ou das instruções antes de publicar.

### Novo (não publicado): assistente local no atendimento, nas atas e na Visão geral
- **Atendimento:** o cooperado (ou a equipe, por ele) conta o pedido com as próprias palavras e o assistente preenche
  categoria, resumo, descrição e prioridade no formulário "Abrir solicitação". Na solicitação, a equipe diz em poucas
  palavras o que responder e o assistente escreve a resposta e sugere a situação (lê a conversa; nunca cita as notas
  internas). Em "Novo aviso", escreve título e texto a partir de uma descrição curta; quando o texto cita um dia da
  semana, a data é calculada pelo sistema (o modelo erra o calendário) e o aviso diz que foi ajustada.
- **Atas:** no encontro, a secretaria cola as anotações da reunião e o assistente distribui o que foi dito pelos
  itens da pauta (o que foi tratado, deliberação, votos), a mesa e a hora de encerramento. Mostra a prévia, com
  alertas (votos acima dos presentes, item sem anotação, assunto fora da pauta); só grava ao clicar em "Aplicar",
  item por item pela validação do formulário da pauta e com histórico. O texto da ata continua saindo do modelo.
- **Resumo do dia e da semana** na Visão geral (para quem vê os números da gestão): os números vêm de consultas
  exatas (movimento do período, agenda e as pendências) e o assistente só escreve o texto e até 4 pontos de atenção.
  Os números usados ficam visíveis abaixo do texto. Rotina `coopema-resumo` todo dia às 6h05 (às segundas, também
  o semanal) e botão "Gerar agora". Se o modelo falhar, mostra o último texto e o motivo.
- Tudo é rascunho: nada é enviado ou gravado sem a pessoa conferir. Endpoint único `/api/v1/assistente/`; cada
  usuário só vê os próprios pedidos; a permissão é conferida pelo módulo no pedido e de novo ao aplicar.
- **Correção no núcleo do assistente (vale também para caderno, SMED e Estado):** a gramática de JSON do llama.cpp
  às vezes trava no meio de um texto em português e gasta todos os tokens sem escrever; a resposta cortada agora é
  detectada e o pedido é repetido uma vez sem a gramática, conferindo as chaves obrigatórias.

### Correção (não publicado): baixa de nota do GHC sem lançamento no financeiro
- Nota emitida pelo sistema que ficou sem lançamento ao ser autorizada: a baixa agora cria o lançamento na hora e
  segue. Se não der (operação sem categoria financeira, exercício já aprovado), a mensagem diz o motivo.
- Nota do sistema anterior (importada do XML): o botão "Dar baixa" some e a linha explica que não há lançamento
  aqui (o recebimento entra pelo extrato do banco).

### Novo (não publicado): leitura automática dos processos no portal da prefeitura
- O servidor entra no portal da Prefeitura de Gravataí com o login da COOPEMA (PREFEITURA_LOGIN/PREFEITURA_SENHA
  no servidor), do mesmo jeito que o navegador (senha em MD5 e cifrada com a chave da tela de login), lê os processos
  do ano atual e do anterior e os trâmites (dos encerrados só uma vez) e sai. Todo dia às 5h20 (timer
  `coopema-prefeitura`) e no botão "Atualizar agora". Só leitura.
- Se o portal pedir captcha ou código de verificação, a leitura para e avisa (tela e Visão geral); não contorna.
- A importação de arquivo continua como reserva.

### Novo (não publicado): protocolos das NF-e da SMED na prefeitura
- Novo módulo "Protocolos na prefeitura" (/protocolos/, menu Fiscal e financeiro). Uma NF-e por processo.
- Para protocolar: NF-e da SMED autorizadas sem processo. Preparar: texto do formulário do portal já preenchido
  (empresa, NF, valor, período, contrato do empenho da SMED, empenho, modalidade e data da NF), botão copiar,
  recibos assinados escaneados anexados, DANFE e certidões válidas num pacote ZIP, link para o formulário do portal
  e registro do nº do processo. O sistema não protocola sozinho: quem confirma é uma pessoa logada no portal.
- Certidões da COOPEMA (federal, FGTS, trabalhista, estadual, municipal, outras) com validade; aviso 15 dias antes.
- Processos e trâmites importados do portal por arquivo (scripts/exportar_processos_prefeitura.py roda no computador
  de quem está logado, devagar, e para sozinho se o portal pedir captcha; também aceita o CSV antigo). Ligação à
  NF-e pelo protocolo registrado ou pelo número/valor no texto do processo; "Encerrado" não é tratado como pago.
- Visão geral: processo pendente da COOPEMA, NF-e da SMED sem protocolo há 3+ dias, processo parado há 20+ dias,
  certidão vencida/vencendo, processo sem NF-e, lista desatualizada. Contas a receber: situação na prefeitura.
- Permissões `protocolos.ver` e `protocolos.gerir`.

### Novo (não publicado): modelo único de tabela em todo o sistema
- Um só estilo de tabela (pedidos/static/pedidos/tabelas.css) para as telas Django e a interface Next: linhas mais
  espaçadas, cabeçalho fixo ao rolar, situação em etiqueta colorida (verde concluído, amarelo pendente, vermelho
  vencido/cancelado), valores em R$ com milhar e números alinhados à direita.
- Telas Django (tabelas.js, sem mudar os templates): busca a partir de 8 linhas, filtro por situação, ordenar
  clicando no título, linha inteira abre o primeiro link, coluna sem nenhum valor some e coluna com o mesmo valor em
  todas as linhas vira resumo acima da tabela. Grades de digitação só ganham o visual.
- Interface Next: componente Tabela refeito (busca, filtro por situação, ordenação, colunas técnicas e vazias
  escondidas, 25 por página, sem rolagem lateral obrigatória); tabelas do financeiro com o mesmo visual.
- Celular (perfis de consulta): cada linha vira um cartão com rótulo e valor.
- GHC: a linha da AFM traz o resumo dos produtos (ex.: "Alface Crespa 20 kg · Banana Caturra 10 kg · +2").
- GHC: nota paga do sistema anterior (sem lançamento no financeiro) não gera aviso de "falta dar baixa".

### Correção (não publicada): primeira leitura real do portal do GHC
- A leitura parava nas notas: a data "ler notas desde" vinha como texto na configuração recém-criada.
- Data da AFM no formato do GHC (ano com dois dígitos, outros rótulos); as AFMs já lidas recuperam a data.
- "Ainda não houve leitura completa" no lugar de "mais de um dia sem leitura" quando nunca houve uma.

### Novo (não publicado): integração com o portal do fornecedor do GHC
- Novo módulo GHC (/ghc/, menu Pedidos e entregas): lê o portal do fornecedor do GHC duas vezes por dia (timer
  `coopema-ghc`) e no botão "Atualizar agora". Só leitura; CNPJ e senha só no servidor (GHC_CNPJ/GHC_SENHA).
- AFMs lidas com os itens; a equipe confere os produtos (origem "GHC" na tabela de nomes de produto) e a semana e
  transforma em empenho do comprador do hospital, com cronograma — entra na demanda, no rateio e na nota do
  empenho. Pode ignorar (com motivo) e reabrir. AFM nova que ainda precisa ser aberta no portal aparece no painel.
- Notas a pagar e pagas do portal ligadas às NF-e pelo número; vencimento do GHC nas contas a receber; baixa
  automática na data da ordem bancária e retenção na fonte como saída patrimonial (categoria nova 3.2.07
  "Tributos retidos na fonte pelo comprador (a compensar)"). Valor divergente só avisa.
- Comprovantes anuais de retenção, tarefas do Workflow, histórico das leituras e pendências na Visão geral.
- Permissões novas `ghc.ver` (gestão, Conselho Fiscal, contador, administrativo, tesoureiro) e `ghc.gerir` (gestão,
  administrativo, tesoureiro).

### Novo (não publicado): frete da SMED por kg entregue (transportadora terceirizada)
- Recibos → "Frete e romaneio" (/frete-smed/): por data, o romaneio de cada rota (escolas na ordem do roteiro, nº do
  recibo, kg por escola e total por produto para carregar) e o pacote para a transportadora (ZIP com, por rota, os
  recibos para imprimir e o romaneio); envio por e-mail para a transportadora. Só entregas com recibo emitido.
- kg: produto em KG conta a quantidade; nas demais unidades (UN, MC...), quantidade × kg por unidade do termo de
  referência da SMED, cadastrado em "Transportadora, preço e pesos" (produto sem peso aparece e impede fechar).
- Apuração por período: kg por rota × R$/kg vigente + ajustes acertados com a transportadora (kg ou R$, + ou −,
  com motivo: as ocorrências da SMED). Fechar grava a apuração e lança a conta a pagar no financeiro ("Transporte e
  fretes", origem frete_smed); cancelar (se ainda não paga) desfaz e reabre os ajustes. Não fecha período já apurado.
- Recibo com problema de integridade não entra no pacote: a rota leva um aviso.

### Novo (não publicado): suplentes do Conselho Fiscal e parentesco nos conselhos
- Tela "Conselhos e parentesco" (/conselhos/, no menu Cooperativa): composição do Conselho de Administração, titulares
  e os 3 suplentes do Conselho Fiscal (Lei 5.764/71, art. 56), com mandato (padrão 1 ano), "assumiu como titular" e
  "saiu". Suplente não tem acesso ao sistema até assumir (aí é cadastrado em Equipe).
- Parentesco entre associados registrado no cadastro (nos dois sentidos). Parentes até o 2º grau em linha reta ou
  colateral (pais/filhos, avós/netos, irmãos) BLOQUEIAM o cadastro no mesmo Conselho de Administração, e no Fiscal
  com membros da Administração ou entre si (arts. 51, par. único, e 56, § 1º). Cônjuge, afinidade, "outro" e mesma
  unidade familiar (CAF) aparecem como "conferir". Suplente não entra no Conselho de Administração.
- Visão geral: impedimento de parentesco (urgente), pontos a conferir e suplentes faltando.

### Novo (não publicado): frete do entregador no financeiro; nota pelo que foi entregue
- Viagem concluída vira conta a pagar ao entregador no financeiro (categoria "Transporte e fretes", vencimento no
  dia da entrega, origem "frete": corrige-se pela entrega, não à mão). "Pagar fretes" na ficha do entregador:
  marca as viagens, escolhe a conta e a data; cada conta a pagar é baixada e o total entra no extrato dele.
  Viagens concluídas antes desta versão são lançadas na hora do pagamento.
- Nota do pedido (e de várias entregas) usa as quantidades que o entregador confirmou na escola (entregue zero sai
  da nota); a tela avisa as diferenças em relação ao pedido. O pedido não muda. Contas a receber do Estado também
  passam a usar o confirmado.

### Novo (não publicado): prestação de contas, aviso por e-mail à escola e contestação de ocorrências
- Pacote de prestação de contas (ZIP) por escola e período (padrão: o semestre): extrato em PDF, contrato
  assinado, por entrega a guia, a AF e o recibo assinado escaneado, as notas (XML, DANFE e cancelamento) e uma
  planilha-índice; o LEIA-ME lista o que falta (sem nota, sem AF, sem recibo assinado, ocorrência sem ciência). A
  escola baixa o dela em "Extrato e documentos"; a equipe, de qualquer escola em Entregas do Estado → Prestação de
  contas. Montado na hora.
- Aviso por e-mail: quando uma NF-e de escola é autorizada (produção), o XML e o DANFE vão sozinhos para o e-mail da
  escola (cadastro fiscal ou, sem ele, o do acesso), uma vez, com o link do extrato. Só depois que a autorização
  está gravada; falha fica registrada nos envios da nota. Liga/desliga em Notas fiscais → Configuração → Avisos.
  Precisa do e-mail do servidor configurado.
- Contestação: ao dar ciência, a escola escolhe "Estou ciente" ou "Estou ciente, mas não concordo" (com
  explicação). As duas liberam o próximo pedido. A contestação vai para Entregas do Estado → Ocorrências
  ("Contestadas sem resposta") e para a Visão geral (urgente); a resposta da COOPEMA aparece para a escola e no
  extrato. (O Atendimento é só de cooperados; por isso a fila das escolas fica nas Entregas.)

### Novo (não publicado): uma nota fiscal para várias entregas da mesma escola
- Notas fiscais → Nova nota (saída) → "Várias entregas de uma escola" (/nota-dos-pedidos/; também pelo "Faturar"
  em Gestão → A receber): escolhe a escola, marca as entregas ainda sem nota e cria o rascunho com os itens somados
  por produto e preço; nas informações, cada pedido com a data de entrega e a AF. Pedido já em nota (sozinho ou
  juntado) não entra de novo; não mistura escolas.
- Contas a receber, extrato da escola (baixar DANFE/XML), trava de "levar quantidades ao pedido" e a lista de
  pedidos da nova nota passam a reconhecer a nota agrupada.

### Novo (não publicado): área da escola e recibos assinados escaneados
- Escola (colégio estadual) → "Extrato e documentos": por período, cada pedido com o que foi entregue (confirmado
  pelo entregador), AF, notas fiscais (baixar DANFE e XML), guia de entrega e recibo assinado, e as ocorrências
  com a ciência e a observação da escola; saldo do contrato por produto. Extrato em PDF. A escola só vê o que é dela.
- Equipe → Entregas do Estado → "Recibos assinados": envia o PDF do scanner (ou fotos do celular). O original fica
  guardado como veio (SHA-256; o mesmo arquivo não entra duas vezes); cada página vira um arquivo próprio. O QR de
  cada página é lido no navegador (jsQR; tenta o canto do QR, a página inteira, tamanhos e a página de ponta-cabeça)
  e mostra a escola e a data para conferir com o papel; o servidor confere a assinatura do código ao anexar. Página
  sem QR legível é ligada ao pedido à mão; página em branco é descartada com motivo. Tudo com histórico; o papel
  continua arquivado na COOPEMA.
- O recibo assinado aparece na entrega (equipe) e no extrato da escola.

### Novo (não publicado): entregas às escolas estaduais — rotas, entregadores e QR da guia
- Guia de entrega do Estado com QR ÚNICO por pedido (código "E<pedido>-<assinatura>", que ninguém consegue
  inventar). Sozinho o QR não mostra nada: quem lê precisa estar logado e ter acesso ao pedido.
- Rotas fixas montadas pela equipe (escolas e ordem), valem até a equipe mudar; escola sem pedido na semana sai só
  daquela viagem. Uma escola fica em uma rota só. Frete por viagem configurado na rota.
- Perfil novo "entregador" (frete terceirizado, um por rota): vê só as rotas dele. Na escola lê o QR da guia
  (câmera, foto do QR ou código digitado), confere as quantidades, marca ocorrências (falta, avaria, recusa,
  escola fechada, ninguém para receber, atraso, outra), nome de quem recebeu e foto. Funciona sem internet (fila do
  celular, como o trator). QR de outra escola ou de outra rota é recusado.
- Localização: termo no primeiro acesso; se aceitar, o GPS é lido SÓ no momento de cada confirmação e só a equipe
  vê (nunca aparece no celular dele). Sem aceite ou sem GPS, entrega segue, com a ocorrência "Confirmação sem
  localização". Entregue menos que o pedido vira ocorrência de falta automaticamente.
- Equipe (Entregas do Estado): acompanhamento por data com mapa (posição da última confirmação), situação de cada
  escola, ocorrências, foto e "levar as quantidades entregues ao pedido" (antes da nota fiscal). Cadastro de
  entregadores, extrato de fretes (viagens concluídas × pagamentos, também em PDF) e registro de pagamentos.
- Escola: precisa dar ciência das ocorrências da entrega anterior antes do novo pedido (a equipe pode lançar em
  nome dela). Aviso na tela do pedido; histórico das ocorrências com a observação da escola.
- Biblioteca jsQR 1.4.0 (Apache 2.0) guardada no sistema para ler QR sem internet.

### Novo (não publicado): uma contranota para várias notas do mesmo produtor
- Notas fiscais → nota de entrada do cooperado → "Uma contranota para várias notas do produtor": marca as notas
  do produtor aprovadas na conferência e ainda sem contranota; a contranota leva as entregas conferidas ligadas a
  elas e referencia cada nota (NF-e pela chave; talão modelo 04 por série e número, com CPF e IE do cadastro
  fiscal). Avisa se a soma das notas não bate com a das entregas. Nota sem entrega ligada, não aprovada ou já em
  outra contranota não entra.
- Na nota de entrada feita pelas entregas, as notas de talão anexadas (aprovadas) também passam a entrar como
  referência automaticamente (antes, só as de chave de 44 números).

### Novo (não publicado): rateio pela previsão de colheita do caderno de campo
- O rateio dos pedidos entre os produtores comprometidos passa a olhar o caderno: quanto cada um deve colher do
  produto nos 7 dias que terminam no dia da entrega (produção do ciclo dividida pelos dias de colheita, como na
  previsão semanal), menos o que ele já tem para entregar nesses dias. Partes iguais, mas ninguém passa da sua
  previsão; o que um não comporta vai para os outros. O que passa da previsão de todos vai para quem não registra o
  produto no caderno; sem ninguém assim, fica sem produtor, com aviso. Se nenhum comprometido usa o caderno para o
  produto, vale a regra de antes (partes iguais). Limites PNAE/PAA continuam valendo. Coluna "Colheita prevista".

### Novo (não publicado): contingência SVC-AN da NF-e
- Quando a SEFAZ-RS estiver fora: Notas fiscais → Configuração → "Ligar a contingência SVC-AN" (motivo de 15 a 256
  caracteres). As notas assinadas a partir daí saem com tipo de emissão 6, dhCont e xJust, e vão para a SVC-AN
  (Ambiente Nacional), em modo assíncrono com consulta pela chave. Endereços conferidos em 29/11/2026 na Relação de
  Serviços Web do Portal Nacional (www/hom.sefazvirtual.fazenda.gov.br); o certificado desses servidores é SERPRO
  sob a raiz GlobalSign Root R46, fixada só para eles (fiscal/certificados). "Testar conexão com a SVC-AN".
- Travas: nota assinada no modo errado não transmite ("Assinar de novo" mantém o número e troca a chave, só se nunca
  foi transmitida); nota enviada sem resposta não muda de modo; não encerra a contingência com nota da SVC-AN sem
  resposta. Cancelamento, carta de correção e inutilização continuam só pela SEFAZ-RS.
- A prova de origem das respostas (recepção oficial) aceita os dois autorizadores oficiais e registra qual foi.
- (Correção de anotação antiga: o RS usa a SVC-AN; a SVC-RS atende outros estados.)

### Novo (não publicado): nota fiscal a partir das entregas; envio por e-mail
- Nota da SMED a partir dos recibos (/nota-da-smed/, link em Nova nota → saída e em Gestão → A receber): escolhe
  modalidade e período, marca os recibos emitidos que ainda não estão em NF-e e cria o rascunho com os itens somados
  por produto e preço vigente da rede, os números dos recibos, o programa da modalidade e os empenhos informados na
  semana. Recibo já listado numa NF-e ativa não entra de novo. Produto sem preço impede criar (diz qual).
- A nota do pedido do colégio (Estado) já existia e leva o número da AF; a do empenho também.
- Enviar XML e DANFE por e-mail na tela da nota autorizada (ou cancelada, com o XML do cancelamento): para o e-mail
  do destinatário ou outros (até 5). Cada envio fica registrado, inclusive falhas. Precisa de EMAIL_HOST,
  EMAIL_HOST_USER, EMAIL_HOST_PASSWORD e DEFAULT_FROM_EMAIL em /etc/coopema-pedidos/env; sem isso o botão explica.

### Novo (não publicado): contas a receber dos compradores
- Tela Gestão → A receber (/gestao/a-receber/, para direção e administrador): (1) entregue e não faturado — pedidos
  dos colégios já entregues sem NF-e e semanas/modalidades da SMED com recibo emitido sem NF em "Empenhos e NFs da
  semana" (valor pelo preço vigente da rede; avisa produto sem preço e pedido sem AF); (2) faturado e não recebido —
  NF-e de venda autorizadas com lançamento em aberto no financeiro (ou sem lançamento), com vencimento e atraso;
  (3) total por comprador nas faixas a vencer, 1–30, 31–60, 61–90 e mais de 90 dias. Só lê.
- Visão geral: alerta "entregas sem nota há mais de 15 dias" (urgente) e "NF-e com mais de 30 dias de atraso".

### Novo (não publicado): correspondência fixa de produtos dos compradores
- Regra ÚNICA (pedidos/nomes_produto.py) para achar o produto em planilhas e e-mails da SMED, empenhos e contratos/AFs
  do Estado: nome confirmado > igual ao cadastro > plural > nome do cadastro seguido só de qualificadores ("Aipim
  descascado", "Alface un"). Nunca por "parecido": "Couve Flor" não vira "Couve", "Morango" não vira "Moranga". Os
  parecidos aparecem só como sugestão.
- A escolha da pessoa fica gravada e vale das próximas vezes: no Estado, ao gravar as cotas com outro produto
  (tabela nova "Nomes de produto dos compradores", por origem); na SMED, pelo botão "Corrigir produto" nas propostas
  do assistente (tabela "Nomes de produto nas planilhas", por rede). Corrigir uma proposta que ficou "só registrar"
  por falta de produto volta ao tipo que o documento pedia (guardado em "o que o documento pedia").
- Tela /nomes-de-produto/ (links em Pedidos e Recibos): lista, troca e remove correspondências, com teste de nome.

### Novo (não publicado): SMED — alterações da semana lidas pelo assistente e saldo dos empenhos
- Alterações da semana: ao receber o documento (.doc, .docx, .pdf, e-mail salvo ou texto do e-mail em .txt), o
  assistente local lê cada frase e cria as determinações como PROPOSTAS (origem "assistente"), com o trecho e os
  pontos a conferir. Nada é aplicado sozinho. Escola e produto pelo cadastro (nome exato ou alternativo confirmado;
  semelhança só com aviso); abreviações ("Nsa Sra", "Prof.") e "Especial"/"Cívico Militar" não atrapalham.
  Regras da gestão (29/11/2026): "entregar X kg" substitui a quantidade programada e, sem programação, acrescenta;
  só soma quando o documento diz "aumentar"; "EMEI Nossa Senhora" é a EMEI Nossa Senhora dos Anjos.
- Tipos novos de determinação: aumentar e diminuir uma quantidade; reduzir todas as planilhas da escola (sem
  produto); ordem para um grupo inteiro vira uma proposta por escola do grupo com o produto programado; semana e
  período próprios ("até"), com aviso quando a frase fala de outra semana (cópia do documento anterior). A
  determinação vale para as entregas da escola na semana inteira (cuca e bolo da quarta inclusos).
- Andamento ao vivo da leitura na situação do documento ("Lendo… 7 de ~12 frase(s) em 2 min 10 s; faltam ~1 min"),
  atualizado a cada 5 segundos enquanto o modelo escreve (resposta em stream); no fim, o tempo total. A tela da
  alteração (interface nova) se atualiza sozinha a cada 5 s enquanto o documento está na fila ou sendo lido, sem
  piscar, e para quando as propostas chegam.
- A atualização ao vivo não apaga o que está sendo feito: na tela da alteração só mudam situação, propostas e
  histórico (formulários abertos e texto digitado ficam); em /documentos-estado/ sai o recarregamento da página
  inteira e só o quadro do documento que terminou é trocado.
- Resposta mais enxuta do assistente nas alterações (campos raros só quando ditos, sem a unidade): ~40% mais
  rápido nos documentos reais, com as mesmas propostas do formato anterior. Por regra, no servidor: data
  "dd.mm.aaaa" da frase diferente da semana do documento sempre gera aviso; "planilha em anexo" vira aviso de
  planilha nova; grupo lido do texto ("EMEFS", "Filantrópicas I e II") quando falta; "reduzir 5 kg" sem fator vira
  diminuir. O formato completo continua disponível (ASSISTENTE_FORMATO_ALTERACOES=completo).
- Links na interface nova: "Empenhos e saldo" (Recibos → preparação) e "Ler contratos e AFs com o assistente"
  (Pedidos → chamada).
- Ensaio com 12 documentos reais de 2026 e 3 e-mails contra o modelo do servidor e o cadastro real de escolas:
  cerca de 160 propostas conferidas uma a uma; 2 a 10 minutos por documento, em segundo plano.
- Empenhos da SMED (tela /empenhos-smed/, do Django): PDF da nota de empenho lido por regra (soma dos itens
  conferida com o valor do empenho; os 16 PDFs reais de 2026 batem), grupo e trimestre pelo histórico, e o saldo
  empenhado × programado por grupo, trimestre e produto, com aviso a partir de 90%. Dependência nova: olefile
  (leitura do .doc do Word 97).

### Novo (não publicado): Estado — contratos e AFs lidos pelo assistente
- Tela /documentos-estado/ (do Django, perfis com "pedidos"): o contrato do colégio vira rascunho das cotas
  (produto, quantidade, preço), conferido pela soma × valor do contrato; gravar cria o contrato na chamada, se
  preciso, e guarda o PDF. A AF vira rascunho com número, emissão e itens, comparada com o pedido do colégio
  naquela entrega; anexar põe número e arquivo da AF no pedido sem mudar as quantidades.


### Novo (não publicado): assistente local no caderno de campo — "descreva com suas palavras"
- App `assistente`: conversa com o modelo de linguagem que roda no próprio servidor (serviço `coopema-llm`,
  llama.cpp + Gemma 4 E4B; endereço em `ASSISTENTE_URL`). Nada sai do servidor. Resposta sempre em formato fixo
  (JSON Schema), processada em segundo plano (o modelo leva 20 s–1 min no processador, mais que o limite do
  gunicorn) e uma de cada vez no servidor inteiro, para não prender os workers do site. Cada pedido fica registrado
  (`Sugestao`: quem pediu, texto, sugestão, tempo), só leitura no admin.
- Caderno, "Registrar no campo": depois de escolher a lavoura, o produtor pode escrever ou ditar o que fez. O
  formulário certo (aplicação, trato, ocorrência, colheita ou plantio) abre preenchido, com o aviso para conferir;
  o registro segue pela fila do celular como sempre. A sugestão nunca grava nada sozinha. Sem internet, os botões.
- Datas relativas ("ontem", "terça") resolvidas pela data do servidor; data no futuro vira hoje com aviso; opções
  fora das listas do caderno são descartadas; agrotóxico sem receituário continua exigindo o número ou a foto.
- Ensaio com 10 relatos reais de campo contra o modelo do servidor: 41/41 campos certos, ~33 s por registro.

### Novo (não publicado): importação direta das planilhas da SMED e alterações da semana
- Recibos: lê as planilhas que a SMED envia (uma por grupo × produto, colunas "n X" e cronograma), em lote ou .zip,
  com hash, versões, comparação original × corrigida e escopo; a coluna de cada data só é automática quando soma
  exatamente o total — o resto fica pendente para uma pessoa decidir (coluna e arredondamento registrados).
- Alterações da semana (documento da SMED): determinações lançadas à mão como propostas e aplicadas com aprovação.
- Ensaio com outubro/2026: programação de 26/10 idêntica ao consolidado da COOPEMA; detalhes em `docs/RECIBOS_SMED.md`.

### Novo (não publicado, modelo em rascunho): emissão de recibos de entrega às escolas
- App `recibos`: redes, escolas (nomes alternativos só com confirmação), modalidades com a coluna do recibo, rotas
  (padrão e efetiva por entrega), preços contratados com vigência, entregas com quantidade original e ajustada.
- Importação da planilha consolidada da COOPEMA (abas PEDIDOS e CADASTROS) com SHA-256, plano, diferenças e motivo.
- Emissão numerada pela posição no roteiro (como a planilha), cópia congelada com hash, reimpressão idêntica, anulação.
- Modelo SMED Gravataí: três vias na mesma folha A4, medido do PDF original; nasce em rascunho (só prévia).
  Modelo estadual aguardando o layout oficial: a rede estadual não emite e nunca usa o municipal.
- Ensaio com a planilha de 26/10: 102 recibos iguais aos calculados pelo Excel. Decisões pendentes em `docs/RECIBOS.md`.

### Novo: emissão, vencimento, parcelas livres e bloqueio de duplicidade no financeiro
- O lançamento ganha **emissão** e **vencimento** (opcionais). `data` passa a ser só a competência (resultado, orçamento,
  sobras, exercício aprovado); atraso, painel, projeção e sugestão do banco usam o vencimento. Lançamento antigo, sem
  vencimento, se comporta como antes. Vencimento não pode ser anterior à emissão.
- NF-e: o contas a receber vence na emissão + prazo da regra (o mesmo da duplicata do XML); a competência é o dia local da emissão
  (antes era o dia em UTC e podia mudar de exercício). Painel "Para resolver" lista NF-e cancelada com lançamento ainda ativo.
- Parcelas com datas e valores livres (soma exata, ordem por vencimento). O valor de uma parcela não muda mais se o grupo
  já tem parcela paga, conciliada, cancelada ou de exercício aprovado.
- Lançamento manual que pareça repetir outro (documento, contraparte, valor, vencimento) é bloqueado, mostrando o candidato;
  só quem tem a nova permissão `financeiro.autorizar` (gestão) lança mesmo assim, com justificativa gravada.
- `auditar_financeiro` ganha A10 (vencimento < emissão), A11 (provável duplicidade) e A12 (lançamento × XML da NF-e).
- Migração `0007` aditiva e reversível. Detalhes e decisões pendentes: `docs/FINANCEIRO_VENCIMENTOS.md`.

### Corrigido: integridade do financeiro depois da baixa, da conciliação e do fechamento
- Lançamento pago ou conciliado não muda mais tipo, valor, categoria, data nem conta: corrige-se desfazendo a baixa
  (e a conciliação). Descrição, contraparte, documento, observações e anexo continuam editáveis. Cancelar exige que o
  lançamento não esteja pago; o cancelamento de lançamento pago, que sumia do saldo sem estorno, deixou de ser possível.
- Parcelas em centavos inteiros (resto na última): nenhuma parcela zero ou negativa e a soma é sempre o total.
  R$ 100 em 6 vezes passa de 16,67 ×5 + 16,65 para 16,66 ×5 + 16,70.
- Baixa, estorno, cancelamento, conciliação e edição rodam em transação e conferem o banco antes de decidir; edição com a
  tela aberta antes de outra pessoa mexer é recusada; o histórico guarda o autor também fora de requisição.
- Trocar a categoria de um lançamento em aberto passa a exigir a autorização da assembleia, como na criação.
- Exercício com apuração aprovada: lançamentos desse ano não são criados, editados nem cancelados.
  "Trazer repasses" deixa de fora os de data em exercício aprovado e avisa.
- Lançamento do extrato do banco e de NF-e em vigor não se estorna/cancela à mão; desfazer conciliação estorna e cancela em
  duas etapas. Repasses a cooperados e capital social seguem como antes (sem fluxo de reversão na origem).
- Django Admin: lançamento só edita texto, sem adicionar nem apagar; linha do extrato só leitura.
- `manage.py auditar_financeiro`: relatório somente leitura das violações. Sem migração.
- Detalhes, bloqueadores e procedimentos de correção: `docs/FINANCEIRO_INTEGRIDADE.md`.

### Novo: especificação do sistema
- `docs/ESPECIFICACAO.md`: objetivo, arquitetura, módulos, regras, decisões e armadilhas, para reproduzir o sistema.

### Novo: nota da prefeitura de Gravataí, DANFE no modelo e cadastros a partir das notas
- Nota do empenho: entregas do período somadas por produto, programa da entrega (5, tirados das notas), recibos e
  observações automáticas na ordem da COOPEMA (texto fixo, depósito/empenho/entrega/programa, IRPJ calculado, recibos,
  produtores com a CAF).
- DANFE com logo, emitente como na SEFAZ e fatura/duplicata (grupo de cobrança no XML).
- Importação cria e liga compradores e cooperados, grava o emitente, a conta de depósito e os programas.

### Mudou: notas fiscais num banco só, consulta, devolução, impressão e financeiro
- Notas do sistema anterior viram notas do sistema (sem área separada); consulta com filtros por cliente, tipo,
  operação, situação, período e número.
- Nova nota por tipo (saída: escolas e entidades; entrada: produtores), uma pendente por vez, exclusão antes da SEFAZ,
  devolução a partir da nota autorizada, setas entre notas, imprimir e salvar PDF/XML com nome padrão.
- Lançamento automático no financeiro ao autorizar (e cancelamento junto); categoria "Devoluções de vendas" no plano.
- Cadastros (operações, NCM, dados fiscais, inutilização, configuração) num grupo à parte; conferência fora da tela da operação.

### Mudou: NF-e no modelo do sistema anterior, com operações conferíveis e a reforma tributária
- Importação das notas do sistema anterior (`manage.py importar_notas_anteriores`): consulta, operações fiscais criadas a
  partir do que foi emitido, destinatários, NCM sugerido e numeração continuando após a última nota.
- Regra fiscal agrupada (identificação, destinatário esperado, ICMS, PIS/COFINS, IBS/CBS, compra governamental, pagamento,
  textos, entrada do produtor) com **conferência** contra o histórico; nota em abas (Principal, Itens, Observações,
  Impostos, Referências, Conferência, SEFAZ).
- XML como o que a SEFAZ aceitava da COOPEMA: grupo IBS/CBS por item e total (alíquotas do ano na Configuração),
  observação do ICMS em infAdFisco, ICMS 51 e 90 completos, nota de produtor modelo 04 (refNFP), compra governamental,
  FUNRURAL, indicador de pagamento a prazo.

### Novo: senha do certificado em arquivo e conferência pelo terminal
- `FISCAL_CERTIFICADO_SENHA_ARQUIVO`: a senha do A1 fica num arquivo próprio (sem problemas de aspas do systemd).
- `manage.py conferir_certificado [--sefaz]`: mostra titular, CNPJ e validade e testa a conexão com a SEFAZ-RS.

### Novo: NF-e etapa 2 — transmissão à SEFAZ-RS
- Transmitir (autorização síncrona), consultar pela chave (recupera autorização perdida e duplicidade), cancelar (24 h),
  carta de correção (até 20) e inutilizar numeração; DANFE em PDF (BrazilFiscalReport) e XML autorizado, do cancelamento
  e das cartas para baixar; botão para testar a conexão (status do serviço).
- Conexão com a SEFAZ exige o certificado ICP-Brasil do servidor (raiz v10 no projeto, impressão digital conferida),
  apresenta o A1 da cooperativa e não reenvia sozinha. Envelopes SOAP próprios (a nfelib não funciona no Python 3.14).
- Todo documento enviado e guardado é validado contra os esquemas oficiais. Nova dependência: BrazilFiscalReport.

### Novo: emissão de NF-e, etapa 1 (preparar, assinar e validar)
- App `fiscal`: configuração do emitente e numeração, certificado A1 lido do servidor, regras fiscais (conferidas pela
  contadora antes de valer em produção), NCM dos produtos, destinatários, nota de venda a partir do pedido e de entrada a
  partir das entregas (com referência às notas de produtor), XML 4.00 assinado e validado contra o esquema oficial (PL_010).
- Novas dependências: lxml, cryptography e requests. Falta a etapa 2: transmissão à SEFAZ-RS, DANFE, cancelamento,
  inutilização e carta de correção.

### Novo: perfil Contador(a)
- Acesso só de consulta ao financeiro (com a exportação), capital e Livro de Matrícula, cooperados, vendas e repasses e atas.
  Cadastra-se em Cadastros → Equipe, com o perfil "Contador(a)"; ao entrar, cai direto no Financeiro.

### Novo: plano de contas completo e ligado
- 74 categorias com código (1 receitas, 2 despesas, 3 patrimoniais), operação, marca patrimonial e exigência de assembleia.
  Vendas separadas por programa; despesas de comercialização, trator, pessoal, administração, impostos e financeiras; contas de
  uso do FATES.
- Operações com não associados: resultado positivo vai inteiro ao FATES (Lei 5.764/71, art. 87).
- Categorias antigas aproveitadas e religadas sem apagar nada; aviso das categorias fora do plano; código na exportação ao contador.
- "Compra de equipamentos e obras" passou a ser patrimonial (investimento não é despesa do exercício).

### Novo: sobras e fundos, autorização da assembleia, livros e restituição parcelada
- **Sobras e fundos** (arts. 49 a 52): resultado por natureza da operação, administrativas rateadas, 10% Reserva e 5% FATES
  (mínimos), restante decidido pela assembleia, distribuição e perdas pelo movimento de cada associado, lançadas nos extratos.
  O resultado entra no texto da ata da AGO.
- **Autorização da assembleia** em lançamentos de auditoria, financiamentos e imóveis (art. 36 e 31, VI), com categorias novas.
- **Taxa aprovada em ata** na tabela de preços (art. 7º, a) e aviso na Visão geral.
- **Livros** do art. 47 (termos de abertura e encerramento, autenticação) e alertas.
- **Restituição de capital em parcelas** (art. 13, § 2º).
- Categorias do plano de contas ganham operação, autorização e marca "patrimonial"; o gasto do FATES não conta como despesa.

### Novo: capital social, quotas e Livro de Matrícula
- Quotas de R$ 150 (entrada de R$ 15 e 9 parcelas de R$ 15), subscritas na aprovação da admissão ou à mão para associados
  antigos; pagamento de parcela no livro e no caixa; transferência entre associados (termo, quotas integralizadas, limite
  de 1/3 por sócio); restituição ao desligado só depois da assembleia que aprova as contas do exercício; aumento de capital
  por chamada extraordinária; Livro de Matrícula para imprimir.
- Financeiro: categorias *patrimoniais* (capital social e restituição) entram no caixa mas ficam fora do resultado, do orçamento
  e da viabilidade. Novas permissões "capital.editar" (tesoureiro e secretário incluídos).
- Visão geral: parcelas atrasadas, capital a restituir e capital abaixo do mínimo.

### Novo: setores, admissão e desligamento de associados, reuniões preparatórias
- **Setores** (coordenador e auxiliares) e o setor de cada associado. Não há setores formados ainda; a admissão só
  funciona depois que existir um setor ativo.
- **Admissão** (arts. 3º a 5º do estatuto): proposta com CAF, área de ação e idade conferidas; referendo do setor com 2
  membros da Coordenação; aprovação em assembleia geral, que cria o associado (matrícula seguinte, unidade produtiva da CAF).
- **Desligamento** (arts. 10 a 15): demissão (Conselho de Administração e averbação), eliminação (notificação reiterada,
  recurso em 30 dias e assembleia) e exclusão, com aviso da dívida e da restituição do capital.
- **Reuniões preparatórias** dos setores (art. 19) no encontro e no texto do edital, com avisos de prazo e de setor sem reunião.
- Alertas na Visão geral e histórico de alterações dos novos cadastros. README: removida cópia antiga duplicada das seções
  Financeiro e Atas.

### Mudou: edital, atas e reuniões conforme o Estatuto Social
- Modelos de edital e de ata corrigidos conforme o estatuto: base do quórum = associados existentes na data do edital;
  pauta da ordinária com os 5 itens do art. 29 (sai o item de honorários); expressão e intervalo mínimo de 1 hora entre
  as chamadas (art. 19); registro da deliberação do Conselho de Administração que convocou (art. 18); coordenador da
  prestação de contas (art. 25); impedimentos de voto (art. 24); assinaturas da ata (art. 27); 2/3 dos presentes nas
  matérias do art. 31 da extraordinária.
- Atas do Conselho de Administração (quórum de 3 dos 4 membros, voto de desempate) e do Conselho Fiscal (mínimo de 3,
  relator), com a lista de presença dos conselheiros cadastrados e a situação financeira pré-preenchida.
- Controle de faltas dos conselheiros de administração (3 seguidas ou 6 no ano sem justificativa) e aviso de reunião
  mensal dos conselhos sem registro, na Visão geral.
- Dados da cooperativa preenchidos com o estatuto (CNPJ, sede, município, denominação). Modelos antigos são trocados pelos
  corrigidos, menos os que alguém já editou.

### Novo: perfis dos cargos do estatuto
- Perfis **Presidente**, **Vice-Presidente**, **Tesoureiro**, **Secretário** e **Conselho Fiscal** (este só consulta, em
  tudo, conforme o art. 44, § 1º do estatuto), com o cadastro de quem ocupa cada cargo: associado, início e fim do
  mandato (3 anos no Conselho de Administração, 1 ano no Fiscal) e as regras do estatuto na hora de cadastrar.
- A Visão geral avisa de cargos vagos, Conselho Fiscal incompleto e mandatos vencidos ou perto de vencer; atas e editais
  usam o nome de quem ocupa a presidência e a secretaria. Cada cargo cai na página inicial certa.
- Quem só consulta (Conselho Fiscal) não tira mais a marca de "mensagem nova" das solicitações ao abri-las.

### Novo: financeiro gerencial completo
- Contas (banco e caixa), plano de contas padrão, lançamentos a pagar e a receber (com parcelas, anexo, baixa,
  estorno e cancelamento com motivo) e transferências entre contas.
- Importação do extrato do banco (OFX, CSV, Excel) e conciliação com os lançamentos; repasses dos cooperados trazidos
  do extrato deles.
- Resultado gerencial, fluxo de caixa, orçamento anual × realizado e projeção do caixa em três cenários.
- Análise de viabilidade de projetos (VPL, TIR, retorno) e planilha de lançamentos para o contador (Excel/CSV).
- A Visão geral passou a mostrar contas vencidas, a vencer, extrato por conciliar e caixa previsto negativo.
- Só administrador e direção têm acesso.

### Novo: reuniões, assembleias e atas
- Convocação (edital), lista de presença, pauta, deliberações e ata, com modelos prontos e editáveis para
  assembleia ordinária e extraordinária, conselho de administração, conselho fiscal, planejamento de plantio e
  reunião geral (Lei 5.764/71). Quórum calculado (art. 40), aviso de prazo do edital, convocação no portal com
  confirmação de ciência, ata assinada arquivada e travada.
- Testes ~30× mais rápidos (hash de senha leve só durante os testes).

### Novo: visão geral da gestão
- Tela única com tudo o que está esperando a equipe (todas as áreas, conforme o perfil), com links e urgência.
- Números do dinheiro para administrador e direção: vendido, taxa, devido e a repassar aos cooperados, trator,
  mês a mês, por programa, produto e cooperado, e saldos negativos no extrato.

### Mudou: compromisso de plantio com vários produtos, local e quantidade a entregar
- Na reunião, escolhe-se o produtor e lançam-se vários produtos de uma vez (tudo ou nada); cada linha tem cultura,
  talhão **ou a propriedade toda**, **quantidade que se comprometeu a entregar** e/ou área, e plantio previsto.
  "Registrar e ir para o próximo produtor" agiliza a reunião.
- Compromisso na propriedade toda: o talhão é escolhido ao registrar o plantio; até lá, o lote leva o código da
  propriedade (P…).
- A previsão de colheita e os totais da reunião usam a quantidade comprometida.

### Novo: lote da entrega e caderno de campo sem internet
- **Lote → entrega**: a equipe (na tela da entrega) ou o produtor (em Pedidos, "informar lote") marca de quais
  lotes saiu cada entrega à COOPEMA. O caderno mostra para onde foi cada lote, também no caderno impresso, e
  buscar o código do lote leva ao ciclo de origem.
- **Caderno sem internet** para o produtor ("📱 Registrar no campo"): plantio, insumos, tratos, colheitas e
  ocorrências guardados no celular e enviados sozinhos quando houver sinal; fotos e campos sobrevivem a
  recarregar a página; o código do lote aparece na hora da colheita.

### Novo: caderno de campo (Fase 2)
- Caderno por produtor e talhão, com o mínimo da rastreabilidade (INC 02/2018) e dos orgânicos (Portaria 52/2021):
  identificação, ciclos, plantio e origem das sementes/mudas, aplicações de insumos (receituário obrigatório para
  agrotóxico; carência só como registro), tratos culturais, colheitas com código de lote, ocorrências e notas de
  compra de insumos. Versão para imprimir para a fiscalização.
- Culturas com modelo da COOPEMA (ciclo, colheita, produtividade, operações de trator e dias antes do plantio).
- Reuniões de planejamento: o compromisso de cada produtor abre o ciclo e pede o trator automaticamente; reprogramar
  ou cancelar leva os pedidos junto. Serviços de trator executados entram sozinhos no caderno.
- Previsão de colheita por semana e cultura.
- Perfil **Responsável técnico**: só acessa o caderno de campo, como administrador dele.
- Propriedade ganha o campo CCIR.

### Novo: vistoria da manhã do trator e dos implementos
- Todo dia, ao chegar no trator e em cada implemento (mesmo sem serviço), o operador faz a vistoria: foto do
  equipamento, horímetro e foto do horímetro (trator), GPS e checklist. Uma por equipamento por dia.
- Perguntas do checklist por equipamento: novo momento "vistoria da manhã", para todos, só tratores, só
  implementos ou equipamentos escolhidos.
- Sem vistoria aprovada no dia, a saída e o início dos serviços ficam bloqueados (também sem internet). Serviço
  que continua no dia seguinte com o trator na propriedade não tem checklist de deslocamento, só o de início —
  mas a vistoria da manhã é feita de novo.
- Resposta que "impede de continuar" reprova o equipamento: abre manutenção e ele fica parado até a equipe
  liberar; liberado, o operador refaz a vistoria.
- Agenda mostra a situação das vistorias do dia; a tela do equipamento mostra o histórico com fotos e respostas.

### Novo: data e horário nos pedidos do trator
- O produtor escolhe a **data desejada** e o **horário de início** (de 30 em 30 minutos, das 08h às 19h, sem
  atendimento das 12h às 14h) e, se tiver folga, até quando pode ser. Pode pedir com antecedência para qualquer
  data futura. Expediente e intervalo configuráveis em Trator → Serviços e preços.
- O agendamento da equipe passa a ter horário, com aviso quando fica fora da data pedida; a agenda segue a ordem
  de data e horário, e os pedidos a agendar a ordem da data desejada.
- As propriedades ganham latitude/longitude, preenchidas pelo GPS do operador no primeiro início de serviço no
  local — base para a organização automática da agenda e das rotas no futuro.
- Migração que faltava da lista de perfis (Operador de máquinas): some o aviso do `atualizar.sh`.

### Novo: app instalável no celular
- O sistema pode ser instalado como app no Android (botão "Instalar") e no iPhone ("Adicionar à Tela de
  Início"), com ícone da COOPEMA e tela cheia. Atualiza sozinho.
- No Android, os registros do trator guardados sem internet são enviados quando o sinal volta, mesmo com o app
  fechado; ao registrar, o envio também continua se o app for fechado logo em seguida.
- Sem internet, páginas não guardadas mostram um aviso da COOPEMA em vez do erro do navegador.
- O celular é orientado a não apagar os registros guardados quando faltar espaço.

### Novo: execução do trator sem internet
- Tela nova do operador ("Iniciar/Continuar" na agenda): registra saída, início e fim **mesmo sem sinal**. Os
  registros ficam numa fila no celular e são enviados sozinhos, na ordem, quando houver internet; a OS usa a hora
  do celular. Reenvio não duplica. A tela abre sem sinal se tiver sido aberta antes (service worker).
- Fotos e campos digitados ficam guardados no celular assim que preenchidos: se o iPhone recarregar a página ao
  abrir a câmera, a foto não se perde. O botão de foto deixa escolher entre câmera e fotos do aparelho.
- Na OS aparece quando o registro foi feito e, se chegou depois, quando foi recebido.

### Novo: ordem de serviço diária do trator, com fotos, GPS e checklist
- O registro da execução passou a ser feito pelo operador, no celular, em etapas: **saída** (antes de se deslocar),
  **início** no local e **fim do dia** — cada uma com foto do trator, horímetro, localização GPS e checklist;
  início e fim também com foto do horímetro. O formulário manual de execução saiu.
- **Uma OS por dia**: no fim do dia o operador indica se o serviço continua no dia seguinte com o trator na
  propriedade; o sistema abre a OS do dia seguinte (que começa direto no início). Cada OS pode ser impressa,
  com fotos, localização, respostas do checklist e espaço para assinaturas.
- Horas cobradas = soma das horas de cada dia (do início ao fim); o deslocamento não conta. Combustível somado dos
  dias. Nova situação do serviço: **em andamento**.
- **Checklist configurável** (Trator → Checklist): perguntas sim/não, número ou texto, por momento (saída, início,
  fim) e por serviço; resposta esperada gera alerta ou impede de continuar. Respostas guardadas como foram dadas.
- O operador só registra os serviços em que é o operador. Fotos reduzidas no celular antes do envio.

### Novo: trator e serviços da cooperativa (Fase 2)
- **Pedido de serviço** pelo portal (menu Trator): escolha do serviço, propriedade/talhão, área, período e
  observações; a equipe também registra pedidos por telefone. Protocolo próprio (T0001/2026).
- **Agenda**: aprovar, agendar (data, trator, implemento, operador), reagendar, recusar ou cancelar com motivo.
  Equipamento em manutenção não pode ser agendado; conflito de trator ou operador no mesmo dia gera aviso.
- **Execução** registrada pelo operador: horímetro inicial/final, área, dias na propriedade, combustível, foto.
  O horímetro do trator é atualizado.
- **Cobrança**: horas do horímetro × valor por hora do serviço + taxa de deslocamento; sem cobrança por dia parado;
  combustível é custo da COOPEMA. Preço e taxa ficam gravados no agendamento.
- **Confirmação do cooperado** (ou divergência) e **conferência** pela equipe: ajuste de horas/taxa com motivo,
  desconto no extrato, pagamento à parte (marcar pago) ou sem cobrança. Comprovante para imprimir no portal.
- **Equipamentos e custos**: tratores e implementos, manutenção/revisão/conserto (sem fim = parado), alerta de
  revisão por horímetro, resumo anual de horas, combustível, manutenção, custo por hora e valor cobrado.
- **Perfil Operador de máquinas**: só acessa o trator (agenda e registro da execução). As telas de pedidos dos
  colégios e cadastros passaram a exigir a permissão `pedidos` (administrador, direção e administrativo).

### Novo: solicitações à direção e avisos (Fase 2)
- **Solicitações** (portal do cooperado → Solicitações; equipe → Atendimento): pedido de assistência, equipamento,
  trator, documentação, produção, financeiro, reclamação ou sugestão, com protocolo anual, prioridade, anexos e
  conversa com a equipe. Situações: aberta, em análise, aguardando informações, aprovada, indeferida, executada,
  encerrada; *aguardando* e *indeferida* exigem mensagem ao cooperado. Notas internas da equipe não aparecem para o
  cooperado. Responsável e prazo interno, com filtros de "com mensagem nova", "sob minha responsabilidade" e contagem
  de prazos vencidos. A equipe pode registrar solicitação feita por telefone.
- **Avisos, comunicados e convocações** com confirmação de ciência ("Li e estou ciente"), para todos ou para um grupo.
  A equipe acompanha quem confirmou e quem falta, avisa pelo WhatsApp, registra ciência dada por telefone e retira o
  aviso. O texto publicado não muda.
- Página inicial do portal mostra os avisos a confirmar e as respostas novas; o menu mostra a contagem de novidades.
- Novos perfis de permissão: `atendimento.ver` e `atendimento.editar` (administrador, direção e administrativo).

### Novo: quatro programas, produtos comprometidos, empenhos e rateio
- **Programas da COOPEMA**: PNAE Estadual (colégios estaduais), PNAE Municipal (SMED Gravataí), GHC e CONAB PAA,
  cada um com os seus limites por CAF. O antigo "PNAE" virou PNAE Estadual e o "PAA" virou CONAB PAA, com o que
  já estava cadastrado neles. Todos os clientes atuais (colégios) ficaram no PNAE Estadual; o programa de cada
  cliente aparece no cadastro dele.
- **Produtos comprometidos** (botão na ficha do cooperado): grade produto × programa com caixas de seleção dos
  produtos que o cooperado se compromete a entregar em cada programa. O cooperado vê os dele em "Meu cadastro".
- **Compradores e empenhos** (Fornecimentos): SMED, GHC e CONAB não pedem pelo sistema; a equipe lança cada empenho
  (nº, período, documento) e o cronograma semanal — uma linha por produto, uma coluna por segunda-feira.
  Os ajustes e cancelamentos da quarta-feira são feitos no cronograma e exigem motivo; zero cancela o item. O
  histórico de ajustes aparece na tela do empenho.
- **Distribuir entrega por programa**: a demanda de cada programa soma os pedidos semanais dos colégios (PNAE
  Estadual) e os cronogramas dos empenhos (demais programas).
- **Rateio** ("Ratear o que falta"): divide cada produto em partes iguais entre os cooperados ativos que o
  marcaram no programa. A sobra da divisão vai para quem recebeu menos daquele produto no ano; quem não tem preço
  de tabela ou estouraria um limite que bloqueia fica de fora, com aviso. A equipe revisa as quantidades e envia;
  tudo ou nada.
- Pedido feito à mão a um cooperado que não marcou o produto no programa gera aviso.

### Novo: pedidos aos cooperados, notas fiscais, extrato e limites PNAE/PAA
- **Painel do cooperado** (página inicial do portal): o que responder, próximas entregas, valor a receber,
  previsto, vendido no ano, consumo dos limites PNAE/PAA da CAF, notas a corrigir, entregas sem nota e
  pendências do cadastro. Menu do cooperado: Início, Pedidos, Notas fiscais, Extrato, Meu cadastro.
- **Distribuir entrega** (menu Fornecimentos): para cada data, o que os colégios pediram por produto, quanto já
  foi pedido aos cooperados e quanto falta. Também aceita demanda avulsa (PAA, feira).
- **Pedido ao cooperado**: ele confirma, propõe outra quantidade ou recusa, com motivo. Depois de confirmado,
  só a equipe muda a quantidade, sempre com motivo. Quantidades separadas: solicitada, proposta, confirmada,
  entregue (pode ser parcial) e aceita na conferência (aceitar menos que o entregue exige motivo). Cancelamento com
  motivo. Todo passo fica no histórico do pedido e na auditoria, com quem fez e o motivo.
- **Tabelas de preços**: preço de venda por produto e taxa administrativa (%) da COOPEMA; o cooperado recebe o
  preço menos a taxa. Tabela geral para todos e tabela própria por **grupo de cooperados** (o produto que não estiver
  na do grupo usa o preço da geral). O preço e a taxa ficam gravados em cada pedido: mudar a tabela não altera o
  que já foi pedido.
- **Notas fiscais do produtor**: o cooperado emite em outro sistema e envia o PDF, XML, foto ou link, marcando as
  entregas que a nota cobre (por enquanto não é obrigatória). A equipe confere: aprovada, pendente de correção
  ou rejeitada, com observação que o cooperado vê. Chave de acesso repetida é recusada.
- **Extrato**: vendas conferidas (bruto, taxa e líquido), repasses, adiantamentos, descontos e ajustes lançados
  pela equipe, com comprovante opcional, e o saldo a receber.
- **Limites por CAF**: programa, exercício, modalidade (opcional), valor, dois alertas (%) e a opção de bloquear
  ou só avisar acima do limite, com a norma aplicada. Nenhum valor vem pronto. Apuração por unidade produtiva:
  realizado (conferido) e comprometido (pedido e ainda não conferido), sem contar duas vezes. PNAE e PAA
  separados. PNAE e PAA já vêm cadastrados como programas.
- Perfis: Direção consulta tudo isso sem alterar; Administrativo pede, confere e lança; só o Administrador
  mexe em preços, grupos, programas e limites.

### Novo: Portal do Cooperado — base da Fase 1
- **Cooperados** (menu Cooperados): nome, CPF (com conferência dos dígitos), matrícula, código no MS2, contatos,
  situação (ativo, afastado, desligado), datas de admissão e desligamento.
- **Unidade produtiva** (a unidade familiar da CAF): nº e validade da CAF, município e localidade. Um cooperado pode
  estar em mais de uma unidade e uma unidade pode ter vários cooperados (titular ou membro da família).
  Uma CAF não pode estar em duas unidades.
- **Propriedades** de cada unidade (área, condição de posse, CAR) e os seus **talhões**. Talhão desativado continua
  no histórico.
- **Documentos** do cooperado (extrato da CAF, identidade, comprovante de residência, certificações, outros) com
  validade. Um documento novo do mesmo tipo substitui o anterior, que continua guardado. Ficam fora de pasta pública:
  só a equipe e o próprio cooperado abrem. Entram no backup diário.
- **Representantes autorizados** do cooperado.
- **Pendências** calculadas na hora: sem CPF, sem unidade, CAF não informada, vencida ou vencendo em 30 dias,
  documento vencido ou vencendo. Filtro "Só com pendências" na lista.
- **Importar planilha** de cooperados (Excel ou CSV; só a coluna NOME é obrigatória). Tudo ou nada: com qualquer
  erro, nada é gravado e o sistema lista o que corrigir. Pode enviar de novo sem duplicar (mesmo CPF ou, sem CPF,
  mesmo nome). Cria as unidades produtivas pela coluna UNIDADE ou CAF. Planilha modelo para baixar.
- **Acesso ao portal**: criado na ficha do cooperado, com senha provisória que ele troca no primeiro acesso e
  mensagem pronta para o WhatsApp. Na tela **Meu cadastro** o cooperado vê os próprios dados, unidade, propriedades,
  talhões e documentos, e nada de outros cooperados.

### Novo: perfis da equipe
- Cada membro da equipe tem um perfil (Cadastros → Equipe):
  **Administrador** (tudo, inclusive equipe e /admin/), **Direção** (consulta cooperados e auditoria, sem editar
  cooperados) e **Administrativo** (cadastra cooperados; sem equipe e auditoria).
  Pedidos, colégios, contratos e produtos continuam abertos a toda a equipe, como antes.
- Quem já era da equipe virou Administrador. Ninguém consegue tirar o próprio perfil de administrador.
- A auditoria passa a registrar também contratos, chamadas públicas, perfis da equipe e todo o cadastro de cooperados.

### Mudou: um contrato por colégio
- Cada colégio tem o seu contrato: número, vigência, PDF do contrato assinado (opcional) e as suas cotas.
  Um colégio não pode ter dois contratos com datas sobrepostas.
- **Chamada pública** agrupa os contratos do mesmo edital e concentra o trabalho em lote: criar contratos para
  vários colégios de uma vez, planilha de cotas (agora com a coluna "Nº do contrato"), preço por produto para
  todos e renovação para o período seguinte (copia colégios, cotas e preços).
- Os contratos que já existiam viraram chamadas públicas, e cada colégio ganhou um contrato próprio com as mesmas
  datas e cotas.
- **AF por pedido** (opcional): número e arquivo (PDF ou foto), enviados pelo colégio ao pedir ou depois, ou pela
  COOPEMA. Aparece no recibo, na guia de entrega e na planilha.
- Contratos assinados e AFs não ficam em pasta pública: só a COOPEMA e o próprio colégio conseguem abrir.
  Entram no backup diário.
- Aviso em Cadastros → Contratos quando há colégios com acesso mas sem contrato vigente.

### Novo
- **Contratos com vigência** (Cadastros → Contratos): nome, início e fim. As cotas pertencem a um contrato e o
  saldo conta só os pedidos com entrega dentro da vigência. Sem contrato vigente, a escola não consegue pedir.
  Uma escola não pode ter cotas em dois contratos com datas sobrepostas. Renovação copiando as cotas de outro
  contrato. As cotas que já existiam foram para o "Contrato 2026" (01/01 a 31/12/2026).
- **Cotas em lote por planilha Excel:** baixar a grade escolas × produtos já preenchida, editar e enviar de volta.
  Tudo ou nada: com qualquer erro, nada é alterado e o sistema lista o que corrigir. Abas de consulta
  "Já pedido" e "Saldo".
- **Preços em lote:** na tela do contrato, um preço por produto para todas as escolas. Mostra também o uso (%) de
  cada produto no contrato.
- **Guias de entrega em PDF:** uma página por escola com quantidade pedida, coluna "quantidade entregue",
  observações e assinatura de quem recebeu. Todas da entrega de uma vez (1 ou 2 vias) ou por pedido.
- Senha provisória: cliente criado pelo admin, importado ou que recebeu "nova senha" é levado direto
  para criar a própria senha no primeiro acesso, e não usa o sistema antes disso.
- Comando `importar_dados` para cadastrar produtos e clientes a partir de planilhas (pasta `dados/`).
  Pode rodar mais de uma vez sem duplicar.
- Cadastro inicial: 40 produtos e 41 escolas (`dados/produtos.tsv`, `dados/clientes.tsv`).

### Corrigido
- Sair do sistema dava erro 500.
- Depois de uma atualização, o navegador podia continuar com o visual antigo guardado em cache
  (agora o nome dos arquivos de estilo e imagem muda a cada versão).
- Logos recortadas (sem a margem branca) e em tamanho certo no computador, no celular, no recibo e na planilha.

## 1.1.0 — 2026-10-20

### Cadastros (menu "Cadastros", sem precisar do /admin/)
- **Clientes numa tela só:** nome, telefone/WhatsApp, e-mail, CPF/CNPJ, endereço de entrega, observações,
  usuário e senha, e os produtos com cota e preço. Busca por nome, usuário, telefone ou documento.
- Senha sugerida pelo sistema, fácil de ditar (ex.: Tomate4821). Depois de criar, uma tela mostra o acesso
  uma única vez, com mensagem pronta para copiar ou enviar pelo WhatsApp.
- Gerar nova senha e bloquear/liberar o acesso de um cliente.
- **Produtos** com unidade (kg, maço, caixa…), preço padrão e opção de desativar.
  O preço padrão vem preenchido ao vincular o produto a um cliente.
- **Equipe:** cadastro de administradores, nova senha e bloqueio (ninguém bloqueia a si mesmo).
- Todo usuário pode trocar a própria senha em "Minha senha".

### Visual
- Novo visual com a identidade da COOPEMA, pensado para celular (menu recolhível, tabelas que cabem na tela).
- Tela de pedido com botões + e −, valor de cada produto e total ao vivo, e confirmação antes de enviar.
- Painel do admin com o resumo da entrega: o que separar por produto, quem ainda não pediu
  (com lembrete pelo WhatsApp e atalho para fazer o pedido) e os pedidos da semana.
- Recibo e planilhas mostram a unidade dos produtos; o recibo traz CPF/CNPJ, telefone e endereço do cliente.

## 1.0.0 — 2026-10-20

Sistema refeito do zero, a partir das versões anteriores (junho e outubro de 2026).

### Funcionalidades
- Login de clientes e administradores.
- Cliente faz o pedido da semana dentro do limite contratado de cada produto (saldo).
- Um pedido por cliente por entrega; enquanto o prazo está aberto, o cliente pode alterá-lo.
- Prazo: segunda 00h00 até quarta 22h00. Fora do prazo, aviso com o e-mail coopemars@gmail.com (assunto PEDIDOS).
- Entrega na segunda-feira seguinte ao pedido.
- Cancelamento com motivo obrigatório (15 a 250 caracteres); o saldo volta automaticamente.
- Recibo em PDF e relatórios em Excel (geral, por entrega e por cliente), com aba de resumo por produto.
- Administrador: painel da semana, cotas e preços por cliente, pedido em nome do cliente fora do prazo,
  cancelamento de qualquer pedido.
- Auditoria: tudo o que é criado, alterado ou removido fica registrado com usuário e horário (tela "Auditoria").
- Backup diário do banco, mantendo 30 dias.

### Correções em relação às versões anteriores
- Remover produto de um cliente não apaga mais o vínculo se houver pedidos ativos.
- Erro em um produto ao salvar cotas não grava os demais pela metade.
- Horários no Excel saem no fuso de Brasília (antes saíam em UTC, 3 horas adiantados).
- Motivo de cancelamento com `<` ou `&` não quebra mais o PDF.
- Limite de 250 caracteres no motivo também quando o admin cancela.
- Cliente não consegue cancelar um pedido de semana já entregue.
- Dois pedidos enviados ao mesmo tempo não conseguem passar do saldo.
- Sair do sistema exige POST (evita logout por link).
- Chave secreta fora do código.
