#!/bin/bash
# Instalação inicial no servidor (Ubuntu/Debian). Rodar uma vez, como root.
# Uso: instalar.sh <url do repositório git>
set -euo pipefail

REPO=${1:?Informe a URL do repositório, ex.: https://github.com/brgsh/coopema-pedidos.git}
[ "$(id -u)" -eq 0 ] || { echo "Rode como root (sudo -i)."; exit 1; }
APP=/opt/coopema-pedidos
DADOS=/var/lib/coopema-pedidos
PY=$(command -v python3)

apt-get install -y git python3-venv

id coopema &>/dev/null || useradd --system --home "$DADOS" --shell /usr/sbin/nologin coopema
install -d -o coopema -g coopema -m 750 "$DADOS" /var/backups/coopema-pedidos
install -d -m 750 -g coopema /etc/coopema-pedidos
chgrp coopema /etc/coopema-pedidos   # garante o grupo se a pasta já existia

if [ ! -d "$APP/.git" ]; then
    git clone "$REPO" "$APP"   # como root, que tem acesso ao repositório privado
fi
chown -R coopema:coopema "$APP"
# Permite ao root dar git pull numa pasta que pertence ao coopema.
git config --global --get-all safe.directory | grep -qx "$APP" || git config --global --add safe.directory "$APP"

if [ ! -f /etc/coopema-pedidos/env ]; then
    cat > /etc/coopema-pedidos/env <<EOF
DJANGO_SECRET_KEY=$("$PY" -c 'import secrets; print(secrets.token_urlsafe(50))')
DJANGO_ALLOWED_HOSTS=pedidos.bastosborges.adv.br,localhost,127.0.0.1
DJANGO_CSRF_TRUSTED_ORIGINS=https://pedidos.bastosborges.adv.br
DJANGO_DB_PATH=$DADOS/db.sqlite3
EOF
    chgrp coopema /etc/coopema-pedidos/env
    chmod 640 /etc/coopema-pedidos/env
fi

cd "$APP"
sudo -u coopema "$PY" -m venv .venv
sudo -u coopema .venv/bin/pip install -q -r requirements.txt
sudo -u coopema bash -c "set -a; . /etc/coopema-pedidos/env; .venv/bin/python manage.py migrate --noinput && .venv/bin/python manage.py collectstatic --noinput -v 0"

cp deploy/coopema-pedidos.service deploy/coopema-backup.service deploy/coopema-backup.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now coopema-pedidos coopema-backup.timer

echo
echo "Pronto. Falta:"
echo "  1. Criar o admin:  cd $APP && sudo -u coopema bash -c 'set -a; . /etc/coopema-pedidos/env; .venv/bin/python manage.py createsuperuser'"
echo "  2. Configurar o Cloudflare Tunnel (veja deploy/cloudflared.example.yml e o README)."
