#!/usr/bin/env bash
# Настройка сервера для автовыкладки бота. Запускать от root на сервере:
#   bash setup-server.sh "<публичный ключ для GitHub Actions>" [ADMIN_CHAT_ID]
set -euo pipefail
cd "$(dirname "$0")"
BOT_DIR=/opt/movera_bot
SERVICE=movera-bot
PUBKEY="${1:-}"
ADMIN_CHAT_ID="${2:-}"

[[ -n "$PUBKEY" ]] || { echo "Нужен публичный ключ первым аргументом" >&2; exit 1; }
[[ -d "$BOT_DIR" ]] || { echo "Нет папки $BOT_DIR" >&2; exit 1; }
systemctl cat "$SERVICE" >/dev/null || { echo "Нет службы $SERVICE" >&2; exit 1; }
command -v rrsync >/dev/null || { echo "Нет rrsync (пакет rsync)" >&2; exit 1; }
command -v setfacl >/dev/null || apt-get install -y -qq acl

# 1. пользователь deploy-bot: по ключу может только писать файлы в папку бота
id deploy-bot >/dev/null 2>&1 || useradd --create-home --shell /bin/bash deploy-bot
install -d -m 700 -o deploy-bot -g deploy-bot /home/deploy-bot/.ssh
echo "command=\"$(command -v rrsync) $BOT_DIR\",no-agent-forwarding,no-port-forwarding,no-pty,no-user-rc,no-X11-forwarding $PUBKEY" \
  > /home/deploy-bot/.ssh/authorized_keys
chown deploy-bot:deploy-bot /home/deploy-bot/.ssh/authorized_keys
chmod 600 /home/deploy-bot/.ssh/authorized_keys

# 2. права на запись в папку бота (владелец файлов не меняется), но не на .env
setfacl -R -m u:deploy-bot:rwX "$BOT_DIR"
find "$BOT_DIR" -type d -exec setfacl -d -m u:deploy-bot:rwX {} +
for f in "$BOT_DIR"/.env*; do
  if [[ -e "$f" ]]; then setfacl -x u:deploy-bot "$f"; chmod 600 "$f"; fi
done
# node_modules ставит сама служба (npm ci от пользователя бота), deploy-bot туда не пишет
for v in node_modules venv .venv; do
  if [[ -d "$BOT_DIR/$v" ]]; then setfacl -R -x u:deploy-bot "$BOT_DIR/$v"; setfacl -R -k "$BOT_DIR/$v"; fi
done

# 3. перезапуск после выкладки
install -m 755 movera-bot-deploy.sh /usr/local/bin/movera-bot-deploy
install -m 644 movera-bot-deploy.service movera-bot-deploy.path /etc/systemd/system/
touch "$BOT_DIR/.deploy-stamp"
# текущие зависимости уже установлены — первая выкладка не будет их переставлять
mkdir -p /var/lib/movera-bot-deploy
[[ -f "$BOT_DIR/package-lock.json" ]] && sha256sum "$BOT_DIR/package-lock.json" | cut -d' ' -f1 > /var/lib/movera-bot-deploy/package-lock.sha
chown deploy-bot:deploy-bot "$BOT_DIR/.deploy-stamp"
systemctl daemon-reload
systemctl enable --now movera-bot-deploy.path

# 4. куда бот пересылает заявки
if [[ -n "$ADMIN_CHAT_ID" ]]; then
  ENV="$BOT_DIR/.env"
  touch "$ENV"; chmod 600 "$ENV"
  if grep -q '^ADMIN_CHAT_ID=' "$ENV"; then
    sed -i "s/^ADMIN_CHAT_ID=.*/ADMIN_CHAT_ID=$ADMIN_CHAT_ID/" "$ENV"
  else
    echo "ADMIN_CHAT_ID=$ADMIN_CHAT_ID" >> "$ENV"
  fi
  systemctl restart "$SERVICE"
fi

echo "Готово. Проверка: systemctl status movera-bot-deploy.path; после пуша в GitHub — journalctl -u movera-bot-deploy -n 20"
