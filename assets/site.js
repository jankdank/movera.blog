/*
 * Общий скрипт movera.blog: кнопка Telegram, веб-аналитика и уведомление о cookie.
 *
 * Аналитика: чтобы включить Яндекс Метрику, впишите номер счётчика в METRIKA_ID
 * (например, 12345678) и поменяйте ?v= у подключения site.js во всех index.html,
 * чтобы браузеры загрузили новую версию. Пока номер не указан, аналитика и
 * уведомление о cookie не показываются.
 *
 * Цели для Метрики (создайте их в настройках счётчика как «JavaScript-событие»):
 *   lead            — отправлена заявка с сайта (параметры: source, visa)
 *   quiz_complete   — пройден тест подбора визы
 *   telegram_click  — клик по ссылке на Telegram
 */
(function () {
  "use strict";

  var METRIKA_ID = 0;
  var TG_URL = "https://t.me/MoveraRelocateBot";
  var CONSENT_KEY = "mv-consent";

  function store(key, value) {
    try {
      if (value === undefined) return window.localStorage.getItem(key);
      window.localStorage.setItem(key, value);
    } catch (e) {
      return null;
    }
  }

  // ------------------------------------------------------------ аналитика

  var queue = [];
  var ready = false;

  function goal(name, params) {
    if (!METRIKA_ID) return;
    if (ready && window.ym) window.ym(METRIKA_ID, "reachGoal", name, params || {});
    else queue.push([name, params]);
  }

  function loadMetrika() {
    if (!METRIKA_ID || ready) return;
    (function (m, e, t, r, i, k, a) {
      m[i] = m[i] || function () { (m[i].a = m[i].a || []).push(arguments); };
      m[i].l = 1 * new Date();
      k = e.createElement(t); a = e.getElementsByTagName(t)[0];
      k.async = 1; k.src = r; a.parentNode.insertBefore(k, a);
    })(window, document, "script", "https://mc.yandex.ru/metrika/tag.js", "ym");
    window.ym(METRIKA_ID, "init", { clickmap: true, trackLinks: true, accurateTrackBounce: true, defer: true });
    window.ym(METRIKA_ID, "hit", location.href, { title: document.title, referer: document.referrer });
    ready = true;
    queue.splice(0).forEach(function (q) { goal(q[0], q[1]); });

    // переходы по сайту без перезагрузки страницы
    var last = location.href;
    function track() {
      setTimeout(function () {
        if (location.href === last) return;
        window.ym(METRIKA_ID, "hit", location.href, { title: document.title, referer: last });
        last = location.href;
      }, 300);
    }
    ["pushState", "replaceState"].forEach(function (fn) {
      var orig = history[fn];
      history[fn] = function () { var r = orig.apply(this, arguments); track(); return r; };
    });
    window.addEventListener("popstate", track);
  }

  function consentBanner() {
    if (!METRIKA_ID) return;
    var choice = store(CONSENT_KEY);
    if (choice === "yes") return loadMetrika();
    if (choice === "no") return;
    var box = document.createElement("div");
    box.className = "mv-consent";
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-label", "Cookie и аналитика");
    box.innerHTML =
      'Мы используем cookie для веб-аналитики, чтобы понимать, какие страницы полезны. ' +
      '<a href="/privacy/">Подробнее</a>' +
      '<div><button type="button" data-accept>Разрешить</button><button type="button" data-decline>Отказаться</button></div>';
    box.addEventListener("click", function (e) {
      var t = e.target;
      if (!(t instanceof HTMLElement)) return;
      if (t.hasAttribute("data-accept")) { store(CONSENT_KEY, "yes"); box.remove(); loadMetrika(); }
      if (t.hasAttribute("data-decline")) { store(CONSENT_KEY, "no"); box.remove(); }
    });
    document.body.appendChild(box);
  }

  // ------------------------------------------------------------ кнопка Telegram

  function telegramButton() {
    if (document.querySelector(".mv-tg")) return;
    var a = document.createElement("a");
    a.className = "mv-tg";
    a.href = TG_URL;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    a.setAttribute("aria-label", "Написать в Telegram");
    a.innerHTML =
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<path d="M14.536 21.686a.5.5 0 0 0 .937-.024l6.5-19a.496.496 0 0 0-.635-.635l-19 6.5a.5.5 0 0 0-.024.937l7.93 3.18a2 2 0 0 1 1.112 1.11z"/>' +
      '<path d="m21.854 2.147-10.94 10.939"/></svg>' +
      "<span>Написать в Telegram</span>";
    document.body.appendChild(a);
  }

  // ------------------------------------------------------------ события сайта

  window.addEventListener("movera:lead", function (e) {
    var d = (e && e.detail) || {};
    goal("lead", { source: d.source || "", visa: d.visa || "" });
  });
  window.addEventListener("movera:quiz", function (e) {
    goal("quiz_complete", (e && e.detail) || {});
  });
  document.addEventListener("click", function (e) {
    var t = e.target;
    var link = t && t.closest ? t.closest('a[href^="https://t.me/"]') : null;
    if (link) goal("telegram_click", { place: link.classList.contains("mv-tg") ? "button" : location.pathname });
  }, true);

  // ------------------------------------------------------------ запуск после гидратации React

  var started = false;
  function start() {
    if (started) return;
    started = true;
    telegramButton();
    consentBanner();
  }
  if (window.__moveraHydrated) start();
  else {
    window.addEventListener("movera:hydrated", start, { once: true });
    // если JS страницы не загрузился — всё равно показать кнопку
    window.addEventListener("load", function () { setTimeout(start, 6000); });
  }
})();
