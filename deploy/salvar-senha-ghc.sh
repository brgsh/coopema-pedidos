#!/bin/bash
# Guarda (ou troca) a senha do portal do fornecedor do GHC em /etc/coopema-pedidos/env.
# A senha não aparece na tela nem fica no histórico do terminal.
# Rodar como root:  sudo bash deploy/salvar-senha-ghc.sh
set -euo pipefail
ENV=/etc/coopema-pedidos/env
[ "$(id -u)" = 0 ] || { echo "Rode como root: sudo bash $0"; exit 1; }
[ -f "$ENV" ] || { echo "$ENV não existe. Parei."; exit 1; }

read -r -s -p "Senha do portal do GHC (CNPJ 18.028.147/0001-55): " SENHA; echo
read -r -s -p "Repita a senha: " CONF; echo
[ -n "$SENHA" ] || { echo "Senha vazia. Nada mudou."; exit 1; }
[ "$SENHA" = "$CONF" ] || { echo "As senhas não conferem. Nada mudou."; exit 1; }
case "$SENHA" in *\'*|*\\*) echo "A senha tem aspas simples ou barra invertida, que o arquivo não aceita. Nada mudou."; exit 1;; esac

cp -p "$ENV" "$ENV.antes-ghc"
grep -v -e '^GHC_SENHA=' -e '^GHC_CNPJ=' "$ENV.antes-ghc" > "$ENV.novo" || true
printf "GHC_CNPJ=18.028.147/0001-55\nGHC_SENHA='%s'\n" "$SENHA" >> "$ENV.novo"
chown --reference="$ENV" "$ENV.novo"; chmod --reference="$ENV" "$ENV.novo"
mv -f "$ENV.novo" "$ENV"
rm -f "$ENV.antes-ghc"
unset SENHA CONF
echo "Senha guardada em $ENV."

# O sistema lê o arquivo ao iniciar: reinicia para o botão "Atualizar agora" já usar a senha nova.
systemctl restart coopema-pedidos && echo "coopema-pedidos reiniciado: $(systemctl is-active coopema-pedidos)"

# Testa a senha agora, se a rotina do GHC já estiver instalada (depois de publicar a versão com o GHC).
if systemctl cat coopema-ghc.service >/dev/null 2>&1; then
  echo "Testando no portal (pode levar alguns minutos)..."
  systemctl start coopema-ghc.service && echo "Portal do GHC: senha aceita e leitura feita." \
    || { echo "A leitura falhou:"; journalctl -u coopema-ghc -n 10 --no-pager; }
else
  echo "A rotina do GHC ainda não está instalada: a senha será usada depois de publicar a versão com o GHC."
fi
