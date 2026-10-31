# Financeiro: integridade depois da baixa, da conciliação e do fechamento

Regras que o código garante (branch `fix/financeiro-integridade-pos-baixa`), o que ficou de fora de propósito e os
procedimentos de correção. Complementa `docs/ESPECIFICACAO.md`.

## 1. Invariantes

| # | Invariante | Onde é garantida |
|---|---|---|
| I1 | O saldo da conta vem dos lançamentos pagos e não cancelados. Depois de pago, o que mexe no caixa não muda. | `servicos.editar`, `Movimento.save()` |
| I2 | Lançamento conciliado é pago, na conta e na data da linha do banco, com o mesmo valor e sentido. | `editar`, `estornar`, `cancelar`, `extrato.conciliar` |
| I3 | Cancelado é estado final. Só se cancela lançamento em aberto e não conciliado; quem já pagou desfaz a baixa antes. | `servicos.cancelar` |
| I4 | Efeito único: dois pedidos iguais e simultâneos produzem um efeito e um registro de histórico. | transação + trava + conferência no banco |
| I5 | Parcelas: soma exata do total, em centavos inteiros, nenhuma abaixo de R$ 0,01. | `servicos.dividir_em_parcelas` |
| I6 | Toda mudança deixa registro no histórico com autor e motivo; nada é apagado. | `_gravar`, `Movimento.delete()` |
| I7 | Lançamento criado por outro módulo é corrigido na origem (ver §3). | `_exigir_origem` |
| I8 | Lançamentos de exercício com apuração aprovada não são criados, editados nem cancelados. | `_exigir_exercicio_aberto` |

## 2. O que muda em cada situação

| Campo | Em aberto | Pago ou conciliado | Cancelado | Nasceu de outro módulo |
|---|---|---|---|---|
| tipo, valor, categoria, data (competência), conta, conta de destino, assembleia | livre | **imutável** | imutável | imutável |
| descrição, contraparte, documento, observações, anexo | livre | livre | imutável | só descrição, observações e anexo |
| data do pagamento, cancelado, motivo | só por pagar/desfazer baixa/cancelar | idem | — | idem |
| origem, nº de origem, grupo de parcelas, autor, criação | nunca | nunca | nunca | nunca |

Exercício aprovado (I8): nada de valor, categoria, data, tipo ou cancelamento nos lançamentos que entram na apuração
(sem transferências nem categorias patrimoniais, o mesmo critério de `financeiro/sobras.py`). Pagar, desfazer a baixa e
corrigir texto continuam permitidos, porque não mudam a apuração.

### Quem grava
Só `financeiro/servicos.py`: `lancar`, `lancar_de_origem`, `baixar`, `estornar`, `cancelar`, `editar`. Três camadas:

1. As funções rodam em `transaction.atomic()`, recarregam o lançamento com `select_for_update` e decidem pelo que está
   no banco, nunca pela instância velha da tela. (No SQLite, `transaction_mode: IMMEDIATE` faz a trava valer.)
2. `Movimento.save()` recusa, fora dos serviços, mudar estado e origem, e (depois de pago/cancelado) caixa e
   classificação. `Movimento.delete()` sempre recusa.
3. O Django Admin só edita texto, pelo mesmo serviço; não adiciona nem apaga. `LinhaExtrato` só fica visível.

Um teste (`test_arquitetura_so_o_servico_grava_movimento`) falha se aparecer `Movimento.objects...update/delete` ou
`financeiro._gravar/_validar` fora do financeiro. `QuerySet.update()` contorna o `save()`: o teste é a defesa.

**Edição com tela velha:** a tela leva a marca da última versão (`servicos.versao`, o id do histórico). Se outra pessoa
mexeu no meio do caminho, a edição é recusada e ninguém desfaz a baixa do outro sem querer.

## 3. Origens espelhadas (decisão D1) — o que foi ativado e o que não foi

D1: lançamento criado por outro módulo só é estornado, cancelado ou alterado depois de existir caminho seguro de correção
na origem. Situação:

| Origem | Caminho de correção na origem | Estorno/cancelamento manual no financeiro |
|---|---|---|
| `banco` (conciliação) | **Existe:** "Extrato do banco → Desfazer" (estorna e cancela em duas etapas, no mesmo ato). | **Bloqueado.** |
| `nfe` | **Existe:** cancelar a NF-e em 24 h (cancela o lançamento) ou emitir a devolução. | Cancelar à mão **bloqueado** enquanto a nota vale. Se a nota foi cancelada, libera (cobre o recebimento baixado antes). Estornar a baixa continua permitido: é correção do recebimento, não da nota. |
| `extrato` (repasse a cooperado) | **Não existe.** `fornecimentos.Lancamento` só tem "novo" e comprovante. | **Não bloqueado** (ver bloqueador B1). |
| `capital` (capital social) | **Não existe** estorno de pagamento de parcela nem de restituição. | **Não bloqueado** (ver bloqueador B2). |

Para todas as origens, a edição de valor, tipo, categoria, data e contas já está travada (lançamentos de repasse, capital e
banco nascem pagos; os da NF-e têm o valor da nota).

### Bloqueadores (dependem de decisão de negócio)
- **B1, repasse errado.** O dinheiro já saiu. Corrigir é devolução do cooperado, compensação no próximo repasse ou
  ajuste no extrato? Cada uma muda o saldo do cooperado e o caixa de um jeito. Até decidir, o financeiro ainda pode
  estornar/cancelar o lançamento do repasse, o que deixa o extrato do cooperado divergente do caixa.
- **B2, capital social.** Estornar pagamento de quota mexe no livro de matrícula/quotas e em regras do estatuto
  (art. 13). Precisa da definição da secretaria e do contador.

O relatório de auditoria (`A07`) lista as divergências que isso gerar, para a tesouraria acompanhar. Quando B1/B2 forem
decididos, basta criar o fluxo na origem e incluir `extrato`/`capital` em `_exigir_origem`.

## 4. Parcelas (D4)

Centavos inteiros: `base = centavos // n`, `resto = centavos % n`; todas as parcelas valem `base` e a última `base + resto`.
Recusa total com mais de duas casas, e `n` maior que o número de centavos ("não pode ser dividido em N parcelas de pelo
menos R$ 0,01"). `n` de 1 a 120; intervalo de 1 a 12 meses; tudo ou nada; a descrição cabe nos 250 caracteres.
Muda só quando o arredondamento antigo errava: R$ 100 em 6 vezes era 16,67 ×5 + 16,65 e agora é 16,66 ×5 + 16,70.

## 5. Procedimentos de correção (a implementar depois da aprovação — nada disto foi implementado)

### 5.1 Lançamento pago/conciliado com categoria, competência, valor ou conta errados, exercício aberto (D3)

**Hoje, sem código novo** (a mesma linha do lançamento; cada passo fica no histórico com autor e motivo):
Extrato do banco → desfazer a conciliação, se houver → Lançamentos → "Desfazer baixa" com motivo → Editar → "Pagar/Receber"
→ conciliar de novo. Serve, mas reescreve a linha viva.

**Proposto: `servicos.retificar(movimento, usuario, motivo, **correções)`** — preserva o original e liga o novo a ele:

1. Dentro de uma transação, com trava: estorna a baixa do original (se pago), cancela o original com o motivo
   `"retificado por #<novo>: <motivo>"`.
2. Cria o lançamento correto com `origem='retificacao'`, `origem_id=<pk do original>` (a restrição única
   `(origem, origem_id)` já impede duas retificações do mesmo original), pago na mesma data e conta se o original estava pago.
3. Se havia linha do banco, a conciliação passa para o novo lançamento (desfazer + conciliar, no mesmo ato).
4. Exige motivo, só perfil de direção/tesouraria (permissão nova `financeiro.retificar`), registra o autor, e as duas pontas
   mostram o vínculo na tela.

Pendente de decisão: o contador aceita "cancelar e relançar" no lugar de um lançamento de estorno? Qual perfil retifica?

### 5.2 Correção em exercício com apuração aprovada (D2)

Nenhum lançamento do ano aprovado muda. O erro é corrigido **no exercício aberto**, por um lançamento de ajuste:

1. Lançamento novo na data de hoje (exercício corrente), com `origem='ajuste_exercicio'`,
   `origem_id=<pk do lançamento do ano fechado>`, descrição `"Ajuste do exercício AAAA (lançamento #N): <motivo>"`.
2. `autorizacao` = a assembleia (AGO/AGE) que aprovou o ajuste, ou ata do conselho — a definir.
3. O relatório de resultado do ano corrente mostra os ajustes em linha própria ("ajustes de exercícios anteriores").
4. A apuração aprovada continua intacta.

Pendente de decisão: tratamento contábil dos ajustes (resultado do exercício corrente ou outra conta) e quem autoriza.
**Consequência hoje:** como o sistema não reabre apuração aprovada, lançamento errado de ano fechado só se corrige por
este procedimento, que ainda não existe. Repasses com data em ano aprovado ficam de fora do "Trazer repasses" (a tela avisa).

## 6. Auditoria somente leitura

```bash
# sobre uma CÓPIA do banco (nunca editar a produção):
DJANGO_DB_PATH=/caminho/da/copia.sqlite3 .venv/bin/python manage.py auditar_financeiro
DJANGO_DB_PATH=/caminho/da/copia.sqlite3 .venv/bin/python manage.py auditar_financeiro --json > auditoria.json
```
Só faz consultas. Códigos: A01 pago e cancelado; A02 conciliação inconsistente; A03 pagamento sem conta, futuro ou
fora do saldo; A04 valor inválido; A05 transferência inválida; A06 categoria incompatível; A07 origem divergente;
A08 exercício aprovado alterado depois da aprovação; A09 caixa alterado depois de pago.
Nada é corrigido automaticamente. Cada achado é decisão da tesouraria.

## 7. Implantação (sem migração)

Esta mudança **não tem migração** (`makemigrations --check` não acusa nada). Só código, template e um comando novo.
Antes de qualquer deploy:

1. **Backup externo íntegro e restauração testada.** O backup diário de `deploy/backup.py` fica no mesmo servidor
   (`/var/backups/coopema-pedidos`); arquivo comprimido ou cópia no Google Drive não prova nada. Fazer: copiar o `.gz` mais novo
   para fora do servidor, trazer de volta, `gunzip`, rodar `PRAGMA integrity_check;` e `PRAGMA foreign_key_check;`, subir uma
   instância isolada apontando `DJANGO_DB_PATH` para essa cópia (porta e domínio de teste), e conferir login, lista de
   lançamentos, saldos e extrato de um cooperado.
2. Rodar `auditar_financeiro` na cópia restaurada e guardar o relatório (antes de ligar a nova regra).
3. Avisar a equipe: lançamento pago não se edita mais; corrige-se desfazendo a baixa.
4. `deploy/atualizar.sh` (faz backup, `git pull`, `migrate` sem migrações novas, reinicia).
5. Reversão: voltar o código ao commit anterior e reiniciar. Não há mudança de dados para desfazer.
