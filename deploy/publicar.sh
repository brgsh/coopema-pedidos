#!/bin/bash
# Publica um commit do repositório no comunaserver (substitui os antigos publicar-<assunto>.sh, um por entrega).
#
# Uso, como root, a partir da cópia de trabalho que tem o commit:
#   sudo bash deploy/publicar.sh <commit>
#
# O que faz:
#  1. confere: a versão no ar é antecessora do commit (nada no ar fica de fora); dependências do frontend iguais;
#     interface Next compilada deste commit, se o frontend mudou;
#  2. monta /opt/coopema-releases/<data>-<commit8> com `git archive` do commit;
#  3. collectstatic, backup do banco, pip (se requirements.txt mudou), migrate;
#  4. troca /opt/coopema-current de uma vez (alguns segundos de manutenção) e reinicia os 3 serviços;
#  5. instala serviços/rotinas (deploy/*.service, *.timer) novos ou alterados; confere tudo.
#
# Compilar a interface antes (como pedro, só quando frontend/ mudou):
#   cd frontend && npm run build && git rev-parse HEAD > .next/COOPEMA_COMMIT
set -euo pipefail

[ "$(id -u)" = 0 ] || { echo "Rode como root: sudo bash $0 <commit>"; exit 1; }
[ $# -eq 1 ] || { echo "Uso: sudo bash $0 <commit>"; exit 1; }
REPO=$(cd "$(dirname "$0")/.." && pwd)
G() { git -c safe.directory="*" -C "$REPO" "$@"; }
COMMIT=$(G rev-parse --verify "$1^{commit}")
ID=$(date +%Y%m%d)-${COMMIT:0:8}
NOVA=/opt/coopema-releases/$ID
ATUAL=$(readlink -f /opt/coopema-current)
ANTES=${ATUAL##*-}
VENV=/opt/coopema-pedidos/.venv/bin/python
MANUT=/var/lib/coopema-pedidos/manutencao-frontend
ENV=/etc/coopema-pedidos/env
mudou() { G diff --name-only "$ANTES" "$COMMIT" -- "$@"; }

echo "== 1/7 conferências (no ar: $(basename "$ATUAL"); publicar: ${COMMIT:0:8})"
G cat-file -e "$ANTES^{commit}" 2>/dev/null || { echo "O commit da versão no ar ($ANTES) não está neste repositório. Parei."; exit 1; }
[ "$(G rev-parse "$ANTES")" != "$COMMIT" ] || { echo "Este commit já está no ar. Nada a fazer."; exit 0; }
G merge-base --is-ancestor "$ANTES" "$COMMIT" || { echo "A versão no ar ($ANTES) não está no histórico de ${COMMIT:0:8}: publicar tiraria algo do ar. Parei."; exit 1; }
[ ! -e "$NOVA" ] || { echo "$NOVA já existe. Parei."; exit 1; }
[ -z "$(mudou frontend/package.json frontend/package-lock.json)" ] || { echo "Dependências do frontend mudaram (npm): precisa de instalação à mão. Parei."; exit 1; }
FRONT=$(mudou frontend | grep -v '^frontend/\.next/' || true)
if [ -n "$FRONT" ]; then
  [ "$(cat "$REPO/frontend/.next/COOPEMA_COMMIT" 2>/dev/null)" = "$COMMIT" ] || {
    echo "O frontend mudou e o compilado em $REPO/frontend/.next não é deste commit. Compile antes (como pedro):"
    echo "  cd $REPO/frontend && npm run build && git rev-parse HEAD > .next/COOPEMA_COMMIT"; exit 1; }
fi
UNIDADES=$(mudou deploy | grep -E '\.(service|timer)$' || true)
MIGRACOES=$(G diff --name-only --diff-filter=A "$ANTES" "$COMMIT" -- '*/migrations/*.py' || true)
echo "Commits a publicar:"; G log --oneline "$ANTES..$COMMIT" | sed 's/^/  /'
[ -z "$MIGRACOES" ] || { echo "Migrações novas:"; echo "$MIGRACOES" | sed 's/^/  /'; }
[ -z "$UNIDADES" ] || { echo "Serviços/rotinas novos ou alterados:"; echo "$UNIDADES" | sed 's/^/  /'; }
read -r -p "Publicar? [s/N] " R; [ "${R,,}" = s ] || { echo "Nada mudou."; exit 0; }

echo "== 2/7 montando $NOVA"
mkdir -p "$NOVA"
G archive "$COMMIT" | tar -x -C "$NOVA"
rm -rf "$NOVA/migracao_nextjs"
cp -a "$ATUAL/frontend/node_modules" "$NOVA/frontend/"
if [ -n "$FRONT" ]; then cp -a "$REPO/frontend/.next" "$NOVA/frontend/.next"; else cp -a "$ATUAL/frontend/.next" "$NOVA/frontend/.next"; fi
rm -rf "$NOVA/frontend/.next/cache"
install -d -o coopema -g coopema /var/cache/coopema-next/$ID
ln -s /var/cache/coopema-next/$ID "$NOVA/frontend/.next/cache"
chown -R root:root "$NOVA"; chown -h root:root "$NOVA/frontend/.next/cache"

echo "== 3/7 arquivos estáticos"
(cd "$NOVA" && set -a && . $ENV && set +a && $VENV manage.py collectstatic --noinput -v 0)
chmod -R a+rX "$NOVA"

echo "== 4/7 backup do banco"
sudo -u coopema /usr/bin/python3 "$NOVA/deploy/backup.py" /var/lib/coopema-pedidos/db.sqlite3 /var/backups/coopema-pedidos

echo "== 5/7 dependências e migrate"
if [ -n "$(mudou requirements.txt)" ]; then sudo -u coopema $VENV -m pip install -q -r "$NOVA/requirements.txt"; fi
sudo -u coopema bash -c "cd '$NOVA' && set -a && . $ENV && set +a && $VENV manage.py migrate --noinput"

echo "== 6/7 troca de versão (manutenção de alguns segundos)"
touch $MANUT
ln -sfn "$NOVA" /opt/coopema-current.novo && mv -Tf /opt/coopema-current.novo /opt/coopema-current
sed -i "s/^COOPEMA_RELEASE=.*/COOPEMA_RELEASE=$ID/" /etc/coopema-pedidos/frontend.env
systemctl restart coopema-pedidos coopema-next coopema-interface
for i in $(seq 1 30); do curl -sf -o /dev/null http://127.0.0.1:8003/login/ && curl -sf -o /dev/null http://127.0.0.1:8002/app/login/ && break; sleep 2; done
rm -f $MANUT
for u in $UNIDADES; do
  [ -f "$NOVA/$u" ] || continue
  install -m 644 "$NOVA/$u" /etc/systemd/system/
  echo "instalado: $(basename "$u")"
done
if [ -n "$UNIDADES" ]; then
  systemctl daemon-reload
  for u in $UNIDADES; do case "$u" in *.timer) systemctl enable --now "$(basename "$u")";; esac; done
fi

echo "== 7/7 verificação"
for s in coopema-pedidos coopema-next coopema-interface coopema-llm; do printf '%s: %s\n' $s "$(systemctl is-active $s)"; done
curl -s -o /dev/null -w 'site externo: %{http_code}\n' --max-time 20 https://pedidos.bastosborges.adv.br/
echo "$(date '+%F %T') publicado $ID (antes: $ATUAL)" >> /var/lib/coopema-pedidos/deploys.log
echo
echo "Publicado: $NOVA"
echo "Para voltar à versão anterior:"
[ -z "$MIGRACOES" ] || echo "  (antes, desfazer as migrações novas com manage.py migrate <app> <anterior>, rodando em $NOVA)"
echo "  ln -sfn $ATUAL /opt/coopema-current && sed -i 's/^COOPEMA_RELEASE=.*/COOPEMA_RELEASE=$(basename "$ATUAL")/' /etc/coopema-pedidos/frontend.env && systemctl restart coopema-pedidos coopema-next coopema-interface"
