# COOPEMA — acesso protegido ao ensaio Next.js

O ensaio usa somente banco, documentos, contas, fotos e confiança de certificados fictícios. Não existe endereço público novo. A origem local é `http://127.0.0.1:19100/app/` no servidor. Login, senha e sessão são processados pelo Django isolado.

## Abrir de outro computador

Com acesso SSH já existente ao servidor, encaminhar a porta:

```bash
ssh -L 19100:127.0.0.1:19100 pedro@192.168.0.73
```

Manter essa sessão aberta e acessar `http://127.0.0.1:19100/app/` no navegador do computador. Não alterar firewall, túnel de produção ou bind para `0.0.0.0`. O IP é o endereço local já configurado anteriormente; esta tarefa não mudou a rede.

Contas exclusivas deste ensaio, todas com a senha **`Ensaio-ficticio-2026!`**:

| Conta | Perfil e uso |
|---|---|
| `equipe_demo` | Administrativo: consultar, prévia e emissão fictícia |
| `gestor_demo` | Administrador: menus completos conforme a matriz |
| `consulta_demo` | Conselho Fiscal: consulta e reimpressão, sem emissão |
| `operador_demo` | Operador: acesso negado a Recibos |
| `campo_a_demo`, `campo_b_demo` | Contas fictícias de campo/trator para convivência offline |

Essas credenciais são públicas de demonstração e não devem ser reutilizadas em ambiente com dados reais. No navegador, conferir o aviso “Validação · dados fictícios”. A data inicial da fixture é 26/10/2026 para reaproveitar os testes; nenhuma linha é uma comprovação do caso fiscal histórico dessa data.

## Iniciar e encerrar

Diretório do lote: `/home/pedro/staging-coopema/frontend-nextjs-20261108`.

```bash
cd /home/pedro/staging-coopema/frontend-nextjs-20261108
python3 backend/migracao_nextjs/controlar.py iniciar
python3 backend/migracao_nextjs/controlar.py parar
```

Executar com o mesmo usuário que tem custódia deste staging (neste ensaio, root). O controlador usa processos próprios e logs em `runtime`, sem criar serviços systemd. Ao parar, confere a identidade dos processos antes de encerrá-los. Não aciona os serviços operacionais. O relatório registra se o ensaio foi deixado em execução ao final.

Para testar a troca apenas da rota do painel:

```bash
python3 backend/migracao_nextjs/controlar.py recibos next
python3 backend/migracao_nextjs/controlar.py recibos atual
```

Em ambos os casos, `/app/recibos/` abre Next.js e `/legado/recibos/` permite acessar o painel Django. As outras abas continuam na interface atual. Isso não publica o lote em produção.

## Reproduzir em uma cópia nova

Pré-requisitos: Python com as dependências de `backend/requirements.txt`, Node.js compatível com `frontend/package.json`, npm e navegador de teste separado. O executor usa o Python já instalado em `/opt/coopema-pedidos/.venv/bin/python`, apenas como dependência de leitura. Para outra máquina, ajustar esse caminho no controlador, sem usar banco/configuração operacional.

```bash
cd /home/pedro/staging-coopema/frontend-nextjs-20261108/backend/frontend
npm ci --ignore-scripts
NEXT_TELEMETRY_DISABLED=1 npm run build
cd /home/pedro/staging-coopema/frontend-nextjs-20261108
/opt/coopema-pedidos/.venv/bin/python backend/migracao_nextjs/ambiente.py migrar
/opt/coopema-pedidos/.venv/bin/python backend/migracao_nextjs/ambiente.py preparar
python3 backend/migracao_nextjs/controlar.py iniciar
```

Executar os passos em sequência, aguardando a conclusão de cada um. `preparar` exige banco sem usuários. Não repetir na fixture já utilizada e não apagar seu banco para “tentar de novo”: criar outra cópia isolada quando quiser um ensaio novo.

O executor fixa o banco em `runtime/temp`, mídia em `runtime/midia`, segredo fictício próprio, chamadas oficiais desabilitadas e bloqueios de banco/arquivos operacionais, escrita fora do runtime e conexões externas. O pacote de entrega exclui o runtime. A primeira reprodução exige migrar/preparar sua própria fixture.

## Roteiro de demonstração

1. Entrar como administrativo e abrir Recibos. Conferir a mesma escola em modalidades diferentes, estado emitido, pendência de documento e origem do último ajuste.
2. Filtrar por rede, data, modalidade, rota, escola e estado; avançar páginas e abrir um link direto com filtros. Usar uma data sem programação e conferir a mensagem de vazio.
3. Abrir a prévia de uma entrega; reimprimir outra já emitida. O PDF é gerado pelo Django e conserva o documento congelado.
4. Selecionar uma entrega pronta, revisar a confirmação e emitir somente a fixture. Reenviar a mesma entrega não deve duplicar o recibo.
5. Entrar como Conselho Fiscal: consultar e reimprimir, sem botão de emissão. Entrar como operador: Recibos não aparece no menu e a rota direta é recusada.
6. Alternar contas em duas abas; voltar à aba anterior e conferir que nome, permissões e dados se atualizam. Testar perda de sessão.
7. Em campo/trator, usar a interface atual e o roteiro R09. A migração da fila antiga sem autoria requer conciliação; não atribuir automaticamente os registros ao usuário que abriu o aparelho.

Os testes automatizados deixam novas emissões e registros **fictícios** nesta cópia. Contagens vistas depois do ensaio podem diferir das 27 entregas iniciais (25 prontas, 1 pendente, 1 emitida). As evidências guardam o estado observado de cada teste.

As comprovações fictícias também respeitam a validade temporal do controle: ao envelhecer, podem bloquear novas emissões. Isso não invalida o recibo congelado nem exige consultar a SEFAZ para demonstrar a interface. Para um novo ensaio positivo, preparar outra cópia fictícia vazia, preservando a anterior; não afrouxar o prazo do controle nem renovar dados reais por esta tarefa.
