// Картинки-превью 1200×630 для ссылок (og:image) в фирменном стиле сайта.
//
//   NODE_PATH=$(npm root -g) node tools/og.mjs tools/og-pages.json
//
// og-pages.json: [{"file": "og/blog-slug.jpg", "eyebrow": "Блог", "title": "Заголовок", "tags": "O-1 · EB-1A"}]

import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), "..");
const list = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));

const css = fs.readdirSync(path.join(ROOT, "_next/static/css")).filter((f) => f.endsWith(".css"))
  .map((f) => fs.readFileSync(path.join(ROOT, "_next/static/css", f), "utf8")).join("\n")
  .replaceAll("url(/_next/static/media/", `url(file://${ROOT}/_next/static/media/`);
const fontClass = (fs.readFileSync(path.join(ROOT, "index.html"), "utf8").match(/<html lang="ru" class="([^"]+)"/) || [])[1] || "";

const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
// коды виз (O-1, EB-1A, EB-2) не переносим по дефису
const nowrap = (s) => esc(s).replace(/\b([A-Z]{1,3}-\d[A-Z0-9]*)\b/g, '<span style="white-space:nowrap">$1</span>');

function html({ eyebrow, title, tags }) {
  const size = title.length > 70 ? 54 : title.length > 45 ? 62 : 72;
  return `<!doctype html><html class="${fontClass}"><head><meta charset="utf-8"><style>${css}
  html,body{margin:0;width:1200px;height:630px;overflow:hidden}
  .og{position:relative;width:1200px;height:630px;box-sizing:border-box;padding:64px 72px;color:#fff;
      background:radial-gradient(1000px 520px at 100% 0%,rgba(28,112,99,.55),transparent 60%),linear-gradient(135deg,#0d3833 0%,#082422 70%);
      font-family:var(--font-manrope),system-ui,sans-serif;display:flex;flex-direction:column}
  .curve{position:absolute;inset:0;width:100%;height:100%;opacity:.22}
  .logo{display:flex;align-items:center;gap:14px;font-size:34px;font-weight:800;letter-spacing:-.02em}
  .eyebrow{margin-top:auto;font-size:22px;font-weight:800;letter-spacing:.16em;text-transform:uppercase;color:#f5b544}
  .title{margin-top:18px;font-size:${size}px;line-height:1.08;font-weight:800;letter-spacing:-.025em;max-width:1000px;text-wrap:balance}
  .foot{margin-top:40px;display:flex;justify-content:space-between;align-items:center;font-size:24px;font-weight:600;color:rgba(239,247,245,.72)}
  .tags{color:#fff;font-weight:700}
  </style></head><body><div class="og">
  <svg class="curve" viewBox="0 0 1200 630" preserveAspectRatio="none"><path d="M-20 560 C 260 420, 480 610, 760 380 S 1120 120, 1240 170" fill="none" stroke="#f5b544" stroke-width="3" stroke-dasharray="14 18"/></svg>
  <div class="logo"><svg viewBox="0 0 32 32" width="56" height="56"><rect width="32" height="32" rx="9" fill="#155A50"/><path d="M8.5 23C11 15.5 15.5 12 23 11" fill="none" stroke="#F5B544" stroke-width="3" stroke-linecap="round"/><path d="M19 6.8 23.2 11 19 15.2" fill="none" stroke="#F5B544" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/><circle cx="8.5" cy="23" r="2.6" fill="#fff"/></svg>movera</div>
  <div class="eyebrow">${esc(eyebrow)}</div>
  <div class="title">${nowrap(title)}</div>
  <div class="foot"><span>movera.blog</span><span class="tags">${esc(tags || "Визы и грин-карта США")}</span></div>
  </div></body></html>`;
}

const browser = await chromium.launch({ executablePath: "/opt/pw-browsers/chromium-1194/chrome-linux/chrome" }).catch(() => chromium.launch());
const page = await browser.newPage({ viewport: { width: 1200, height: 630 } });
const tmp = path.join(ROOT, "tools/.og-tmp.html");
for (const item of list) {
  fs.writeFileSync(tmp, html(item));
  await page.goto("file://" + tmp, { waitUntil: "load" });
  await page.evaluate(() => document.fonts.ready);
  const out = path.join(ROOT, item.file);
  fs.mkdirSync(path.dirname(out), { recursive: true });
  await page.screenshot({ path: out, type: "jpeg", quality: 86 });
  console.log("✓", item.file);
}
fs.unlinkSync(tmp);
await browser.close();
