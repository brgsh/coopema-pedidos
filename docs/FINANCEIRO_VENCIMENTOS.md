# Financeiro: competência, emissão, vencimento, parcelas livres e duplicidade

Complementa `docs/FINANCEIRO_INTEGRIDADE.md` (branch `feat/financeiro-vencimentos-parcelas`).

## 1. Datas do lançamento

| Campo | Significa | Quem usa |
|---|---|---|
| `data` | **Competência**: mês a que o fato pertence | resultado, orçamento, sobras, exportação ao contador, trava de exercício aprovado, autorização da assembleia |
| `emissao` (opcional) | emissão do documento | validação do vencimento, detector de duplicidade |
| `vencimento` (opcional) | quando vence; `vence_em()` devolve `vencimento` ou, se vazio, `data` | contas a pagar/receber, atraso, painel, projeção de caixa, sugestão de conciliação, filtros e ordem da lista |

- Lançamento antigo (sem `vencimento`) se comporta exatamente como antes.
- `vencimento >= emissao` quando os dois existem (regra do MS2). **Não foi identificado nenhum caso excepcional**; a regra vale sempre (decisão pendente P3 se surgir um).
- Depois da baixa ou da conciliação, `emissao` e `vencimento` travam como o resto da classe financeira (mudança A). O exercício aprovado tem precedência sobre qualquer edição de data.

## 2. NF-e

- Vencimento = emissão + `RegraFiscal.prazo_pagamento`, para **saída a prazo com forma de pagamento diferente de "90"**; nos demais casos (à vista, forma 90, nota de entrada) vence na emissão. A mesma função (`fiscal.nfe.vencimento_da_fatura`) alimenta a duplicata do XML (`cobr/dup/dVenc`) e o lançamento: não há como divergirem.
- A competência é o **dia local** da emissão (como o XML). Antes usava o dia em UTC: uma nota emitida às 22h30 de 31/12 em Brasília caía em 01/01, no exercício seguinte.
- Conferência monetária: no fluxo atual `vNF`, `vDup`, `vLiq` e `valor_total` são o mesmo número (`total_produtos`); não há retenção nem IBS/CBS somados ao total. Nada foi alterado no XML. `auditar_financeiro` (A12) compara lançamento × `vNF`/`vDup`/`dVenc` e aponta divergência.
- **Atenção:** notas de NF-e já lançadas antes desta mudança têm `vencimento` vazio (vence na emissão). O auditor (A12) vai apontá-las se o XML tiver duplicata a prazo; corrigir é decisão da tesouraria (não é automático).

## 3. Parcelas

- **Iguais** (como antes): centavos inteiros, resto na última; a competência (`data`) de cada parcela anda um intervalo, como sempre (E4); o vencimento, quando informado, anda junto.
- **Livres** (`vencimentos=[(data, valor), …]` / textarea "Parcelas com datas e valores livres"): soma exatamente igual ao valor do lançamento, cada parcela ≥ R$ 0,01 e no máximo duas casas, 1 a 120 parcelas, tudo ou nada. São numeradas por ordem de vencimento (empate: ordem de entrada), então a ordem digitada não importa. Cada parcela é um lançamento do mesmo `grupo_parcelas`; o título não é lançado à parte, então a contabilização não duplica.
- Depois que o grupo tem parcela paga, conciliada, cancelada ou de exercício aprovado, o **valor** das demais não muda (a soma deixaria de fechar com o título); só pelo futuro procedimento de retificação. Renegociar o vencimento de uma parcela em aberto continua permitido.
- Pagamento parcial **não** foi implementado: a baixa quita o valor inteiro (testado).

## 4. Duplicidade (criação manual)

**Chave (revista em 01/11/2026, antes do deploy):** mesmo tipo, valor, documento (ou só o número dele: "NF-e 123" = "123") e contraparte. **Vencimento e emissão não afastam a suspeita**: o mesmo documento relançado com uma data digitada errado é duplicata. As datas entram nos motivos mostrados ("mesmo vencimento" ou "vencimento diferente (… aqui, … no #12)", idem emissão) para quem decide. Ignora maiúsculas, acentos e pontuação. Não verifica quando falta documento ou contraparte, nem lançamentos cancelados, nem o mesmo grupo de parcelas. A **edição** que mude tipo, valor, documento, contraparte, competência, emissão ou vencimento passa pela mesma checagem (antes só a criação passava).

Casos limite:
- Parcelas do mesmo título criadas pelo parcelamento (mesmo grupo): **não** acusam entre si.
- Parcelas do mesmo documento lançadas uma a uma, fora de um grupo: **acusam**; a direção lança com justificativa (antes da revisão, passavam por terem vencimentos diferentes).
- Parcelamento novo contra um lançamento avulso do mesmo documento: acusa; cada candidato aparece uma vez só.
- Recorrências (aluguel mensal) sem documento: **não** acusam.
- Reenviar o mesmo formulário: **acusa**, também no parcelamento (um candidato por parcela repetida).
- Documentos "NF 123" e "REC 123" do mesmo fornecedor, valor e vencimento: acusa (comparação pelo número). Quem autoriza afasta o falso positivo.
- Lançamentos criados por outros módulos (NF-e, repasse, banco, capital) **entram como candidatos**, mas eles próprios não passam pelo detector: têm chave de origem única (`origem`+`origem_id`, idempotente) e a conciliação cuida do banco.
- O sistema tem uma só cooperativa: não existe "empresa" para comparar.

**Exceção (E3):** só com a permissão `financeiro.autorizar` (perfis de gestão: administrador, direção, presidente, vice-presidente; **não** tesoureiro, administrativo, contador, conselho fiscal) e justificativa de 15 a 500 caracteres. Sem permissão, nega por padrão, no serviço, na tela e no Admin (o Admin não cria lançamentos). A permissão não foi atribuída a nenhum usuário: ela vem do perfil já existente de cada pessoa.

**Registro:** campo novo `Movimento.justificativa_duplicidade` (necessário porque a observação do histórico guarda só 100 caracteres). Guarda o texto da direção e os números dos candidatos (`#12, #15`); só é gravado quando havia candidato, não muda depois (modelo, serviço e Admin), e o histórico do lançamento guarda a mesma coluna. **Quem autorizou** é o autor do registro no histórico (a exceção só passa se o próprio autor tem a permissão).

**Corrida:** a checagem e a gravação ficam na mesma transação. No SQLite com `transaction_mode: IMMEDIATE` a segunda transação espera a primeira e enxerga o lançamento dela. Verificado em corrida real com `scripts/verificar_concorrencia_financeiro.py` (banco temporário em arquivo; 3 execuções seguidas). O teste de unidade só prova que a checagem roda dentro da transação, porque o banco de teste (SQLite em memória) não suporta threads. Em outro banco (PostgreSQL) seria preciso um bloqueio consultivo/restrição própria: **limite conhecido**.

## 5. Painel "Para resolver"

NF-e cancelada cujo lançamento segue **ativo** (em geral o recebimento já estava baixado): aparece no painel do financeiro para quem tem `financeiro.ver`. Nada é desfeito sozinho. Sai da lista apenas quando a tesouraria estorna a baixa **e** cancela o lançamento (o cancelamento manual só é liberado porque a nota já está cancelada). Estornar sozinho não resolve. Nunca trata o recebimento do órgão como repasse ao cooperado.

## 6. Decisões pendentes (registradas, não presumidas)

- **P1 — competência das parcelas livres.** Segui a convenção das parcelas iguais: cada parcela cai no mês da própria data. Se o contador preferir a competência única do título, é uma mudança pontual em `lancar`.
- **P2 — renegociar vencimento de parcela em grupo.** Permitido enquanto a parcela está em aberto. Se a política for travar a estrutura inteira, incluir `vencimento` em `_exigir_grupo_editavel`.
- **P3 — exceção a `vencimento >= emissão`.** Nenhuma identificada.
- **P4 — NF-e de valor zero** não gera lançamento (a regra `valor >= 0,01` vale para todo lançamento); o motivo vai para o texto da nota. Confirmar que não há operação fiscal de valor zero que precise do lançamento.
- **P5 — retificação** de lançamento pago/fechado: continua só especificada (`FINANCEIRO_INTEGRIDADE.md` §5).
- **P6 — notas já lançadas** sem vencimento (ver §2).

## 7. Verificação local (sem produção)

```bash
export DJANGO_SECRET_KEY=teste DJANGO_DEBUG=1 DJANGO_DB_PATH=/tmp/banco-de-teste.sqlite3
.venv/bin/python manage.py makemigrations --check --dry-run      # nada pendente
.venv/bin/python manage.py test                                  # suíte inteira (série)
.venv/bin/python scripts/verificar_concorrencia_financeiro.py    # corrida real, banco temporário (sem DJANGO_DB_PATH)
DJANGO_DB_PATH=/caminho/da/COPIA.sqlite3 .venv/bin/python manage.py auditar_financeiro   # somente leitura
```

## 8. Pendências antes do deploy

1. **Revisão da detecção de duplicidades — feita no código em 01/11/2026.** A chave deixou de depender do vencimento e da
   emissão, e a edição passou pela mesma checagem (§4), com testes de regressão. O erro possível agora é o falso positivo
   (pede justificativa da direção), não a duplicata silenciosa. Fica com a direção e a tesouraria, sem bloquear: conferir
   com casos reais os falsos positivos, os falsos negativos (sem documento ou sem contraparte não é conferido), o texto
   mostrado e quem recebe `financeiro.autorizar`.
2. P1–P6 (§6) seguem em aberto; nenhuma bloqueia o código, mas P1, P4 e P6 dependem do contador/tesouraria.
3. Backup externo restaurável testado (`FINANCEIRO_INTEGRIDADE.md` §7) e `auditar_financeiro` na cópia restaurada.

## 9. Implantação (não feita)

A migração `0007` só adiciona colunas nulas/vazias (`emissao`, `vencimento`, `justificativa_duplicidade`) em `Movimento` e no histórico; é reversível (`migrate financeiro 0006`). No SQLite o Django reconstrói as duas tabelas ao adicionar a coluna de texto: com poucos lançamentos é instantâneo, mas **faça backup restaurável antes** e rode `deploy/atualizar.sh` só depois da aprovação.
