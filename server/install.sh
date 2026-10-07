#!/usr/bin/env bash
# Установка сервиса заявок на сервер. Запускать от root на сервере:
#   bash install.sh <LEAD_CHAT_ID> [<LEAD_BOT_TOKEN>]
# Если токен не указан, берётся из /opt/movera_bot/.env (BOT_TOKEN / TELEGRAM_TOKEN / TOKEN).
set -euo pipefail
cd "$(dirname "$0")"

CHAT_ID="${1:-}"
TOKEN="${2:-}"
if [[ -z "$CHAT_ID" ]]; then
  echo "Укажите id чата для заявок: bash install.sh <LEAD_CHAT_ID>" >&2
  exit 1
fi
if [[ -z "$TOKEN" && -f /opt/movera_bot/.env ]]; then
  TOKEN="$(grep -E '^(BOT_TOKEN|TELEGRAM_TOKEN|TELEGRAM_BOT_TOKEN|TOKEN)=' /opt/movera_bot/.env | head -1 | cut -d= -f2- | tr -d '"'"'"' ')"
fi
if [[ -z "$TOKEN" ]]; then
  echo "Не нашёл токен бота — передайте его вторым аргументом" >&2
  exit 1
fi

# 1. файлы и пользователь
id movera-lead >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin movera-lead
install -d -m 755 /opt/movera-lead
install -m 644 lead_api.py /opt/movera-lead/lead_api.py
umask 077
cat > /etc/movera-lead.env <<ENV
LEAD_BOT_TOKEN=$TOKEN
LEAD_CHAT_ID=$CHAT_ID
LEAD_LOG=/var/lib/movera-lead/leads.jsonl
ENV
chown root:movera-lead /etc/movera-lead.env
chmod 640 /etc/movera-lead.env
umask 022

# 2. служба
install -m 644 movera-lead.service /etc/systemd/system/movera-lead.service
systemctl daemon-reload
systemctl enable --now movera-lead
systemctl restart movera-lead
sleep 1
systemctl --no-pager --lines=5 status movera-lead || true

# 3. nginx: подключить location /api/lead в конфиг сайта
install -m 644 nginx-movera-lead.conf /etc/nginx/snippets/movera-lead.conf
SITE_CONF="$(grep -Rl 'movera.blog' /etc/nginx/sites-enabled/ /etc/nginx/conf.d/ 2>/dev/null | head -1 || true)"
if [[ -z "$SITE_CONF" ]]; then
  echo "Не нашёл конфиг nginx для movera.blog — добавьте вручную в блок server: include snippets/movera-lead.conf;" >&2
  exit 1
fi
SITE_CONF="$(readlink -f "$SITE_CONF")"
if ! grep -q 'snippets/movera-lead.conf' "$SITE_CONF"; then
  cp "$SITE_CONF" "$SITE_CONF.bak-movera-lead"
  # после каждой строки "root /var/www/movera.blog;" (во всех server-блоках сайта)
  sed -i 's#^\(\s*\)root /var/www/movera.blog;#&\n\1include snippets/movera-lead.conf;#' "$SITE_CONF"
  if ! grep -q 'snippets/movera-lead.conf' "$SITE_CONF" || ! nginx -t; then
    echo "Не получилось подключить автоматически — возвращаю конфиг как был" >&2
    mv "$SITE_CONF.bak-movera-lead" "$SITE_CONF"
    nginx -t && systemctl reload nginx
    exit 1
  fi
fi
nginx -t && systemctl reload nginx

# 4. проверка
echo
curl -s http://127.0.0.1:8788/api/lead/health && echo
echo "Готово. Отправьте тестовую заявку с сайта — она должна прийти в Telegram."
echo "Журнал заявок: /var/lib/movera-lead/leads.jsonl, логи: journalctl -u movera-lead"
