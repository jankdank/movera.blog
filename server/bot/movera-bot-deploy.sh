#!/usr/bin/env bash
# Вызывается systemd после выкладки: доустанавливает зависимости (если изменился
# package-lock.json) и перезапускает бота.
set -euo pipefail
BOT_DIR=/opt/movera_bot
SERVICE=movera-bot
BOT_USER=movera
STATE=/var/lib/movera-bot-deploy
mkdir -p "$STATE"

if [[ -f "$BOT_DIR/package-lock.json" ]]; then
  new="$(sha256sum "$BOT_DIR/package-lock.json" | cut -d' ' -f1)"
  old="$(cat "$STATE/package-lock.sha" 2>/dev/null || true)"
  if [[ "$new" != "$old" ]]; then
    echo "package-lock.json изменился — устанавливаю зависимости"
    (cd "$BOT_DIR" && runuser -u "$BOT_USER" -- env HOME=/tmp npm ci --omit=dev --no-audit --no-fund)
    echo "$new" > "$STATE/package-lock.sha"
  fi
fi

systemctl restart "$SERVICE"
sleep 3
systemctl is-active --quiet "$SERVICE" && echo "Бот перезапущен: $(cat "$BOT_DIR/.deploy-stamp" 2>/dev/null)" \
  || { echo "Бот не запустился после выкладки" >&2; journalctl -u "$SERVICE" -n 30 --no-pager >&2; exit 1; }
