#!/usr/bin/env python3
"""Приём заявок с сайта movera.blog и пересылка в Telegram.

Форма на сайте отправляет POST /api/lead с JSON:
  {name, contact, visa, message, consent, source, page}
nginx передаёт запрос сюда (127.0.0.1:8788). Сервис проверяет данные, пишет
заявку в журнал (на случай сбоя Telegram) и отправляет сообщение в служебный чат.

Настройки — переменные окружения (файл /etc/movera-lead.env):
  LEAD_BOT_TOKEN   токен Telegram-бота, от имени которого приходят заявки
  LEAD_CHAT_ID     id чата или группы, куда слать заявки
  LEAD_LOG         файл журнала (по умолчанию /var/lib/movera-lead/leads.jsonl)
  LEAD_PORT        порт (по умолчанию 8788)

Только стандартная библиотека Python 3.8+.
"""

import html
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = os.environ.get("LEAD_BOT_TOKEN", "")
CHAT_ID = os.environ.get("LEAD_CHAT_ID", "")
LOG = os.environ.get("LEAD_LOG", "/var/lib/movera-lead/leads.jsonl")
PORT = int(os.environ.get("LEAD_PORT", "8788"))
TG_API = os.environ.get("LEAD_TG_API", "https://api.telegram.org")
ALLOWED_ORIGINS = {"https://movera.blog", "https://www.movera.blog"} | set(
    filter(None, os.environ.get("LEAD_EXTRA_ORIGINS", "").split(",")))

VISAS = {
    "": "Пока не знает — нужна консультация",
    "o-1": "O-1 — рабочая виза для профессионалов",
    "eb-1a": "EB-1A — грин-карта за достижения",
    "eb-2-niw": "EB-2 NIW — грин-карта по национальному интересу",
    "eb-5": "EB-5 — грин-карта инвестора",
    "e-2": "E-2 — виза предпринимателя",
    "l-1": "L-1 — перевод в офис компании в США",
    "grin-karta": "Грин-карта — другие пути",
}
QUIZ = {
    "work": "переехать и работать", "gc": "сразу грин-карта", "biz": "бизнес в США",
    "achiever": "заметные достижения", "degree": "высшее образование", "capital": "капитал для инвестиций",
    "company": "работает в компании / бизнес за рубежом",
    "fast": "в течение года", "mid": "через 1–2 года", "explore": "пока изучает варианты",
}

# не больше 5 заявок с одного IP за 10 минут
RATE_WINDOW, RATE_MAX = 600, 5
_hits = {}
_lock = threading.Lock()


def rate_limited(ip):
    now = time.time()
    with _lock:
        hits = [t for t in _hits.get(ip, []) if now - t < RATE_WINDOW]
        limited = len(hits) >= RATE_MAX
        if not limited:
            hits.append(now)
        _hits[ip] = hits
        if len(_hits) > 10000:
            _hits.clear()
    return limited


def validate(d):
    if not isinstance(d, dict):
        return None, "Некорректная заявка"
    lead = {
        "name": str(d.get("name", "")).strip()[:100],
        "contact": str(d.get("contact", "")).strip()[:100],
        "visa": str(d.get("visa", "")).strip()[:40],
        "message": str(d.get("message", "")).strip()[:2000],
        "source": str(d.get("source", "")).strip()[:200],
        "page": str(d.get("page", "")).strip()[:200],
    }
    if len(lead["name"]) < 2:
        return None, "Укажите имя"
    digits = len(re.sub(r"\D", "", lead["contact"]))
    tg = re.fullmatch(r"@[A-Za-z0-9_]{4,32}", lead["contact"])
    phone = re.fullmatch(r"\+?[\d\s()-]+", lead["contact"]) and 7 <= digits <= 15
    if not (tg or phone):
        return None, "Укажите телефон или @username в Telegram"
    if d.get("consent") is not True:
        return None, "Нужно согласие на обработку данных"
    return lead, None


def format_message(lead):
    e = html.escape
    contact = lead["contact"]
    if contact.startswith("@"):
        contact_html = f'<a href="https://t.me/{e(contact[1:])}">{e(contact)}</a>'
    else:
        tel = re.sub(r"[^\d+]", "", contact)
        contact_html = f'<a href="tel:{e(tel)}">{e(contact)}</a>'
    lines = ["<b>Новая заявка с сайта</b>", "",
             f"<b>Имя:</b> {e(lead['name'])}",
             f"<b>Контакт:</b> {contact_html}",
             f"<b>Интересует:</b> {e(VISAS.get(lead['visa'], lead['visa']))}"]
    src = lead["source"]
    if src.startswith("quiz:"):
        answers = [QUIZ.get(x.strip(), x.strip()) for x in src[5:].split("/")]
        lines.append(f"<b>Тест подбора визы:</b> {e('; '.join(a for a in answers if a))}")
    if lead["message"]:
        lines += ["", f"<b>О себе:</b> {e(lead['message'])}"]
    lines += ["", f"<i>Страница: {e(lead['page'] or '—')} · форма: {e(src or '—')}</i>"]
    return "\n".join(lines)


def send_telegram(text):
    if not TOKEN or not CHAT_ID:
        raise RuntimeError("LEAD_BOT_TOKEN или LEAD_CHAT_ID не заданы")
    body = json.dumps({"chat_id": CHAT_ID, "text": text, "parse_mode": "HTML",
                       "disable_web_page_preview": True}).encode()
    req = urllib.request.Request(f"{TG_API}/bot{TOKEN}/sendMessage", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        res = json.load(r)
    if not res.get("ok"):
        raise RuntimeError(f"Telegram: {res}")


def write_log(record):
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as err:
        print("log error:", err, file=sys.stderr)


class Handler(BaseHTTPRequestHandler):
    server_version = "movera-lead"

    def reply(self, status, obj):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.rstrip("/") == "/api/lead/health":
            return self.reply(200, {"ok": True, "configured": bool(TOKEN and CHAT_ID)})
        self.reply(405, {"error": "Метод не поддерживается"})

    def do_POST(self):
        if self.path.split("?")[0].rstrip("/") != "/api/lead":
            return self.reply(404, {"error": "Не найдено"})
        origin = self.headers.get("Origin")
        if origin and origin not in ALLOWED_ORIGINS:
            return self.reply(403, {"error": "Запрос с чужого сайта"})
        ip = self.headers.get("CF-Connecting-IP") or self.headers.get("X-Real-IP") or self.client_address[0]
        if rate_limited(ip):
            return self.reply(429, {"error": "Слишком много заявок. Попробуйте позже или напишите в Telegram."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 20000:
                raise ValueError
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return self.reply(400, {"error": "Некорректная заявка"})
        lead, err = validate(data)
        if err:
            return self.reply(400, {"error": err})
        record = dict(lead, time=time.strftime("%Y-%m-%dT%H:%M:%S%z"), ip=ip, sent=False)
        try:
            send_telegram(format_message(lead))
            record["sent"] = True
        except (OSError, RuntimeError, urllib.error.URLError) as e:
            print("telegram error:", e, file=sys.stderr)
        write_log(record)
        if not record["sent"]:
            # заявка сохранена в журнале, но до менеджеров не дошла — честно говорим об этом
            return self.reply(502, {"error": "Не удалось отправить заявку."})
        self.reply(200, {"ok": True})

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.headers.get("CF-Connecting-IP") or self.client_address[0], fmt % args))


def main():
    if not TOKEN or not CHAT_ID:
        print("ВНИМАНИЕ: LEAD_BOT_TOKEN или LEAD_CHAT_ID не заданы — заявки будут только в журнале", file=sys.stderr)
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"movera-lead слушает 127.0.0.1:{PORT}", file=sys.stderr)
    srv.serve_forever()


if __name__ == "__main__":
    main()
