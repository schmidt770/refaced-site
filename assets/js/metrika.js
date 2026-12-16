// Яндекс Метрика, счётчик 114999865 (заказчик, 11.12.2026).
// Вебвизор в коде запрошен, но записывает сессии только если он включён в настройках счётчика.
// В параметры целей не попадают имя, телефон и другой текст, который вводит посетитель
// (кроме поискового запроса без цифр телефона и e-mail — catalog_search_empty в main.js).

const COUNTER_ID = 114999865;
// Пять целей из рекомендации. В кабинете Метрики их нужно завести как «JavaScript-событие»
// с этими идентификаторами: phone_click, telegram_click (Telegram и WhatsApp),
// booking_open, contacts_view, boutique_open.
// Демо на GitHub Pages и локальный просмотр не пишут статистику в счётчик сайта.
const HOSTS = ["refaced.ru", "www.refaced.ru"];

let started = false;
const sent = new Set();

export function metrikaStarted() {
  return started;
}

// Метрика ставит cookie, поэтому запускает её только cookie-consent.js — после «Принять».
export function initMetrika() {
  if (!COUNTER_ID || started || !HOSTS.includes(location.hostname)) return;
  started = true;
  window.dataLayer = window.dataLayer || [];
  window.ym =
    window.ym ||
    function () {
      (window.ym.a = window.ym.a || []).push(arguments);
    };
  window.ym.l = Date.now();
  const script = document.createElement("script");
  script.async = true;
  script.src = "https://mc.yandex.ru/metrika/tag.js";
  document.head.append(script);
  window.ym(COUNTER_ID, "init", {
    clickmap: true,
    trackLinks: true,
    accurateTrackBounce: true,
    webvisor: true,
    ecommerce: "dataLayer",
  });
}

export function reachGoal(name, params) {
  sent.add(name);
  if (started) window.ym(COUNTER_ID, "reachGoal", name, params);
  else console.debug("[metrika] goal", name, params || "");
}

export function goalSent(name) {
  return sent.has(name);
}

// Электронная коммерция: просмотр карточки товара.
export function viewProduct(product) {
  const data = { ecommerce: { currencyCode: "RUB", detail: { products: [product] } } };
  if (started) window.dataLayer.push(data);
  else console.debug("[metrika] ecommerce", data);
}

const LEAD_VIA = { phone_click: "phone", telegram_click: "telegram", map_click: "map", email_click: "email" };
const EXT_BOUTIQUE = { 1: "moyka", 2: "petrovsky" };

function linkGoal(node) {
  if (node.dataset.goal) return node.dataset.goal;
  const href = node.getAttribute("href") || "";
  if (href.startsWith("tel:")) return "phone_click";
  if (href.startsWith("mailto:")) return "email_click";
  if (/^https:\/\/(t\.me\/|wa\.me\/|api\.whatsapp\.com\/)/.test(href)) return "telegram_click";
  if (/^https:\/\/(yandex\.ru\/maps|2gis\.ru)\//.test(href)) return "map_click";
  return null;
}

function goalParams(node) {
  const params = { place: node.closest("[data-place]")?.dataset.place || "other" };
  const ext = (node.getAttribute("href") || "").match(/^tel:[^,]*,(\d)/);
  const boutique = node.dataset.boutique || node.dataset.book || (ext && EXT_BOUTIQUE[ext[1]]);
  if (boutique) params.boutique = boutique;
  if (node.dataset.sku) params.sku = node.dataset.sku;
  return params;
}

// Цели кликов на всех страницах: кнопки записи (data-goal="booking_open") и контакты — телефон, почта,
// Telegram, карты, с разметкой data-goal или без неё. Перехват на погружении: booking_open уходит раньше,
// чем шаги записи из обработчиков самих кнопок.
function bindGoals() {
  document.addEventListener(
    "click",
    (event) => {
      const node = event.target.closest("[data-goal], a[href]");
      const goal = node && linkGoal(node);
      if (!goal) return;
      const params = goalParams(node);
      reachGoal(goal, params);
      if (LEAD_VIA[goal]) reachGoal("lead", { via: LEAD_VIA[goal], place: params.place });
      if (goal === "map_click" && params.boutique) {
        reachGoal("boutique_open", { boutique: params.boutique, place: params.place });
      }
    },
    true
  );
}

// Просмотр блока бутиков — один раз за визит. В Метрике это цель contacts_view.
function watchContacts() {
  const section = document.querySelector("#boutiques");
  if (!section || !("IntersectionObserver" in window)) return;
  const observer = new IntersectionObserver(
    (entries) => {
      if (!entries.some((entry) => entry.isIntersecting)) return;
      reachGoal("contacts_view", { place: "boutiques" });
      observer.disconnect();
    },
    { threshold: 0.3 }
  );
  observer.observe(section);
}

bindGoals();
watchContacts();
