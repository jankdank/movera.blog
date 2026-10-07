# Репозиторий и автовыкладка для бота @MoveraRelocateBot

Цель: код бота живёт в приватном репозитории `jankdank/movera-bot`, и любой пуш в
`main` сам выкладывается на VPS (`/opt/movera_bot`) и перезапускает бота — так же,
как это устроено у сайта.

Всё делается **с Mac** (там есть SSH-ключ к серверу и вход в GitHub через `gh`).
Из облачной сессии это сделать нельзя: облако не видит сервер и не может создавать
новые репозитории.

## Как устроено

- GitHub Actions (`deploy.yml`) по пушу в `main` заливает файлы через rsync под
  пользователем `deploy-bot`. Его ключ ограничен rrsync: он может только писать в
  `/opt/movera_bot` и не может выполнять команды.
- `.env` (токен и настройки), `node_modules`, базы данных и логи при
  выкладке **не трогаются**. Удалённые из репозитория файлы на сервере остаются
  (на случай, если бот хранит там данные) — их удаляют вручную.
- В конце выкладки обновляется файл `.deploy-stamp`. systemd на сервере
  (`movera-bot-deploy.path`) замечает это, при изменении `package-lock.json`
  доустанавливает зависимости (`npm ci`) и перезапускает службу `movera-bot`.

## Шаги (один раз)

Команды выполняются в терминале на Mac. `SITE` — папка репозитория сайта.

```bash
SITE=~/github/movera.blog/movera-site-upload
cd "$SITE" && git pull

# 1. Забрать код бота с сервера (без секретов, окружения, баз и логов)
mkdir -p ~/github/movera-bot && cd ~/github/movera-bot
rsync -av --exclude='.env*' --exclude='node_modules' --exclude='venv' --exclude='.venv' --exclude='__pycache__' \
  --exclude='*.db' --exclude='*.sqlite*' --exclude='*.log' \
  root@64.188.124.169:/opt/movera_bot/ ./
cp "$SITE/server/bot/gitignore" .gitignore

# 2. Проверить, что в коде нет токенов (должно быть пусто)
grep -rnE '[0-9]{8,10}:[A-Za-z0-9_-]{35}' . || echo "токенов в коде нет"

# 3. Создать приватный репозиторий и залить код
git init -b main && git add -A && git commit -m "Код бота с сервера"
gh repo create jankdank/movera-bot --private --source=. --push

# 4. Ключ для выкладки: закрытый — в секрет GitHub, открытый — на сервер
ssh-keygen -t ed25519 -N "" -C "github-actions movera-bot" -f ~/.ssh/movera_bot_deploy
gh secret set BOT_DEPLOY_SSH_KEY --repo jankdank/movera-bot < ~/.ssh/movera_bot_deploy
scp -r "$SITE/server/bot" root@64.188.124.169:/root/movera-bot-setup
ssh root@64.188.124.169 "bash /root/movera-bot-setup/setup-server.sh '$(cat ~/.ssh/movera_bot_deploy.pub)' 529590207"

# 5. Включить автовыкладку
mkdir -p .github/workflows && cp "$SITE/server/bot/deploy.yml" .github/workflows/deploy.yml
git add -A && git commit -m "Автовыкладка на сервер" && git push
gh run watch --repo jankdank/movera-bot
```

Шаг 4 заодно прописывает боту `ADMIN_CHAT_ID=529590207` — заявки из бота начнут
приходить владельцу. Перед этим стоит заглянуть в код бота и убедиться, что
переменная называется именно `ADMIN_CHAT_ID`.

## Проверка

- В GitHub → Actions у последнего запуска зелёная галочка.
- На сервере: `journalctl -u movera-bot-deploy -n 20` — строка «Бот перезапущен».
- Бот отвечает в Telegram.

## Дальше

Правите код бота в `~/github/movera-bot` (или просите Claude), делаете
`git push` — через полминуты новая версия работает на сервере. Если бот после
выкладки не запустился, `movera-bot-deploy` покажет ошибку в журнале, а прошлую
версию можно вернуть через `git revert` и пуш.
