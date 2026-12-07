#!/bin/bash
# Guarda (ou troca) o login e a senha do portal da Prefeitura de Gravataí (gravatai.atende.net) em
# /etc/coopema-pedidos/env, como PREFEITURA_LOGIN e PREFEITURA_SENHA. Nada aparece na tela nem no histórico.
# Por enquanto o sistema NÃO usa esses dados (o servidor não entra no portal da prefeitura); ficam guardados
# para quando o login automático for possível.
# Rodar como root:  sudo bash deploy/salvar-senha-prefeitura.sh
set -euo pipefail
ENV=/etc/coopema-pedidos/env
[ "$(id -u)" = 0 ] || { echo "Rode como root: sudo bash $0"; exit 1; }
[ -f "$ENV" ] || { echo "$ENV não existe. Parei."; exit 1; }

read -r -p "Login do portal da prefeitura (CPF/CNPJ ou usuário): " LOGIN
read -r -s -p "Senha: " SENHA; echo
read -r -s -p "Repita a senha: " CONF; echo
[ -n "$LOGIN" ] && [ -n "$SENHA" ] || { echo "Login ou senha vazio. Nada mudou."; exit 1; }
[ "$SENHA" = "$CONF" ] || { echo "As senhas não conferem. Nada mudou."; exit 1; }
case "$LOGIN$SENHA" in *\'*|*\\*) echo "Aspas simples ou barra invertida não são aceitas pelo arquivo. Nada mudou."; exit 1;; esac

grep -v -e '^PREFEITURA_LOGIN=' -e '^PREFEITURA_SENHA=' "$ENV" > "$ENV.novo" || true
printf "PREFEITURA_LOGIN='%s'\nPREFEITURA_SENHA='%s'\n" "$LOGIN" "$SENHA" >> "$ENV.novo"
chown --reference="$ENV" "$ENV.novo"; chmod --reference="$ENV" "$ENV.novo"
mv -f "$ENV.novo" "$ENV"
unset SENHA CONF
echo "Login e senha da prefeitura guardados em $ENV (só root e o serviço leem)."
