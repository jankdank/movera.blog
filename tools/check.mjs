// Проверка сайта в Chromium: каждая страница открывается без ошибок гидратации React,
// переходы по ссылкам работают без перезагрузки (index.txt), форма отправляет заявку.
//
// Запуск из корня репозитория:
//   NODE_PATH=$(npm root -g) node tools/check.mjs            — все страницы
//   NODE_PATH=$(npm root -g) node tools/check.mjs /kontakty/ — отдельные страницы

import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), "..");
const TYPES = { ".html": "text/html; charset=utf-8", ".txt": "text/plain; charset=utf-8", ".js": "application/javascript",
  ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp",
  ".ico": "image/x-icon", ".woff2": "font/woff2", ".xml": "application/xml", ".json": "application/json" };

const leads = [];
let leadStatus = 200;

const server = http.createServer((req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname === "/api/lead") {
    let body = "";
    req.on("data", (c) => (body += c));
    req.on("end", () => {
      if (req.method !== "POST") { res.writeHead(405); return res.end(); }
      leads.push(JSON.parse(body));
      res.writeHead(leadStatus, { "content-type": "application/json" });
      res.end(leadStatus === 200 ? '{"ok":true}' : '{"error":"Сервер недоступен"}');
    });
    return;
  }
  let p = path.join(ROOT, decodeURIComponent(url.pathname));
  if (p.endsWith("/")) p += "index.html";
  if (!fs.existsSync(p) && fs.existsSync(p + "/index.html")) p += "/index.html";
  if (!p.startsWith(ROOT) || !fs.existsSync(p) || fs.statSync(p).isDirectory() || /\/(\.git|tools|server)\//.test(p)) {
    res.writeHead(404, { "content-type": TYPES[".html"] });
    return res.end(fs.readFileSync(path.join(ROOT, "404.html")));
  }
  res.writeHead(200, { "content-type": TYPES[path.extname(p)] || "application/octet-stream" });
  res.end(fs.readFileSync(p));
});
await new Promise((r) => server.listen(0, r));
const BASE = `http://127.0.0.1:${server.address().port}`;

function allPages() {
  const out = [];
  const walk = (d) => {
    for (const e of fs.readdirSync(d, { withFileTypes: true })) {
      if (!e.isDirectory() || e.name.startsWith(".") || ["_next", "tools", "server", "node_modules", "404"].includes(e.name)) continue;
      const full = path.join(d, e.name);
      if (fs.existsSync(path.join(full, "index.html"))) out.push("/" + path.relative(ROOT, full) + "/");
      walk(full);
    }
  };
  out.push("/");
  walk(ROOT);
  return out.sort();
}

const browser = await chromium.launch({ executablePath: "/opt/pw-browsers/chromium-1194/chrome-linux/chrome" }).catch(() => chromium.launch());
const problems = [];
const only = process.argv.slice(2);
const pages = only.length ? only : allPages();

function watch(page, label) {
  const errs = [];
  page.on("console", (m) => { if (m.type() === "error" && !/favicon|Failed to load resource.*(404|api\/lead)/.test(m.text())) errs.push(m.text()); });
  page.on("pageerror", (e) => errs.push("pageerror: " + e.message));
  page.on("response", (r) => { if (r.status() >= 400 && !r.url().includes("/api/lead")) errs.push(`HTTP ${r.status()} ${r.url()}`); });
  return () => errs.splice(0).map((e) => `${label}: ${e}`);
}

// 1. Прямое открытие каждой страницы (гидратация)
const h1 = {};
for (const url of pages) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await ctx.newPage();
  const errs = watch(page, url);
  await page.goto(BASE + url, { waitUntil: "networkidle" });
  await page.waitForTimeout(400);
  const ssr = await page.evaluate(() => document.querySelector("main")?.innerText.length ?? 0);
  h1[url] = await page.evaluate(() => document.querySelector("h1")?.innerText ?? "");
  const e = errs();
  if (!ssr) e.push(`${url}: пустой <main>`);
  problems.push(...e);
  console.log(`${e.length ? "✗" : "✓"} ${url}  — ${h1[url].slice(0, 60)}`);
  await ctx.close();
}

// 2. Переходы без перезагрузки: со страницы, где есть ссылка, кликаем по ней
const navCtx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
const nav = await navCtx.newPage();
const navErrs = watch(nav, "nav");
for (const url of pages) {
  const target = url === "/" ? "/" : url.replace(/\/$/, "");
  let from = null;
  for (const cand of ["/", "/vizy/", "/blog/", url.split("/").slice(0, -2).join("/") + "/"]) {
    if (cand === url) continue;
    await nav.goto(BASE + cand, { waitUntil: "networkidle" });
    const has = await nav.evaluate((t) => [...document.querySelectorAll("a[href]")].some((a) => {
      const h = a.getAttribute("href"); return (h === t || h === t + "/") && a.offsetParent !== null; }), target);
    if (has) { from = cand; break; }
  }
  if (!from) { console.log(`  (нет видимой ссылки на ${url} — переход не проверен)`); continue; }
  await nav.evaluate(() => (window.__soft = 1));
  await nav.evaluate((t) => [...document.querySelectorAll("a[href]")].find((a) => {
    const h = a.getAttribute("href"); return (h === t || h === t + "/") && a.offsetParent !== null; }).click(), target);
  await nav.waitForFunction((u) => location.pathname === u, url, { timeout: 8000 }).catch(() => {});
  await nav.waitForTimeout(700);
  const r = await nav.evaluate(() => ({ soft: window.__soft === 1, h1: document.querySelector("h1")?.innerText ?? "", path: location.pathname }));
  const ok = r.path === url && r.soft && r.h1 === h1[url];
  if (!ok) problems.push(`nav ${from} → ${url}: ${JSON.stringify(r)} (ожидался h1 ${JSON.stringify(h1[url])})`);
  console.log(`${ok ? "✓" : "✗"} переход ${from} → ${url}`);
}
problems.push(...navErrs());

// 3. Форма заявки: успешная отправка и ошибка сервера
if (!only.length || only.includes("/kontakty/")) {
  for (const status of [200, 500]) {
    leadStatus = status;
    const page = await navCtx.newPage();
    const errs = watch(page, `form ${status}`);
    await page.goto(BASE + "/kontakty/", { waitUntil: "networkidle" });
    const form = page.locator("main form").first();
    await form.locator('input[name="name"]').fill("Тест");
    await form.locator('input[name="contact"]').fill("@test_user");
    await form.locator('input[name="consent"]').check();
    await form.locator('button[type="submit"]').click();
    await page.waitForTimeout(1200);
    const text = await page.locator("main").innerText();
    const ok = status === 200 ? /Заявка принята/.test(text) : /Telegram/.test(await form.innerText().catch(() => text));
    if (!ok) problems.push(`форма (${status}): нет ожидаемого ответа`);
    problems.push(...errs().filter((e) => !/500/.test(e)));
    console.log(`${ok ? "✓" : "✗"} форма, ответ сервера ${status}`);
    await page.close();
  }
  console.log("  заявки, дошедшие до /api/lead:", JSON.stringify(leads));
}

await browser.close();
server.close();
if (problems.length) {
  console.log("\nПРОБЛЕМЫ:\n" + problems.join("\n"));
  process.exit(1);
}
console.log("\nВсё в порядке.");
