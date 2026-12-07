#!/bin/bash
# Coloca no ar a versão mais recente do GitHub.
# ANTIGO: era o modelo de /opt/coopema-pedidos (git pull). A produção hoje usa releases: use deploy/publicar.sh.
# Uso (como root): /opt/coopema-pedidos/deploy/atualizar.sh
set -euo pipefail

APP=/opt/coopema-pedidos
cd "$APP"
git config --global --add safe.directory "$APP" 2>/dev/null || true

antes=$(git rev-parse --short HEAD)
sudo -u coopema /usr/bin/python3 "$APP/deploy/backup.py" /var/lib/coopema-pedidos/db.sqlite3 /var/backups/coopema-pedidos

# O pull é feito pelo root, que tem acesso ao repositório privado.
git pull --ff-only
chown -R coopema:coopema "$APP"

sudo -u coopema .venv/bin/pip install -q -r requirements.txt
sudo -u coopema bash -c "set -a; . /etc/coopema-pedidos/env; .venv/bin/python manage.py migrate --noinput && .venv/bin/python manage.py collectstatic --noinput -v 0"
systemctl restart coopema-pedidos

depois=$(git rev-parse --short HEAD)
echo "$(date '+%F %T') atualizado $antes -> $depois" >> /var/lib/coopema-pedidos/deploys.log
echo "Atualizado de $antes para $depois:"
git log --oneline "$antes..$depois"
