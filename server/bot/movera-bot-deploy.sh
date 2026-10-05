#!/usr/bin/env bash
# Вызывается systemd после выкладки: доустанавливает зависимости (если изменился
# requirements.txt) и перезапускает бота.
set -euo pipefail
BOT_DIR=/opt/movera_bot
SERVICE=movera-bot
STATE=/var/lib/movera-bot-deploy
mkdir -p "$STATE"

if [[ -f "$BOT_DIR/requirements.txt" ]]; then
  new="$(sha256sum "$BOT_DIR/requirements.txt" | cut -d' ' -f1)"
  old="$(cat "$STATE/requirements.sha" 2>/dev/null || true)"
  if [[ "$new" != "$old" ]]; then
    PY=""
    for v in venv .venv; do
      if [[ -x "$BOT_DIR/$v/bin/python" ]]; then PY="$BOT_DIR/$v/bin/python"; break; fi
    done
    if [[ -n "$PY" ]]; then
      echo "requirements.txt изменился — устанавливаю зависимости"
      "$PY" -m pip install --quiet -r "$BOT_DIR/requirements.txt"
      echo "$new" > "$STATE/requirements.sha"
    else
      echo "Виртуальное окружение не найдено — зависимости не обновлены" >&2
    fi
  fi
fi

systemctl restart "$SERVICE"
sleep 3
systemctl is-active --quiet "$SERVICE" && echo "Бот перезапущен: $(cat "$BOT_DIR/.deploy-stamp" 2>/dev/null)" \
  || { echo "Бот не запустился после выкладки" >&2; journalctl -u "$SERVICE" -n 30 --no-pager >&2; exit 1; }
