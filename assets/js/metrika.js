// Яндекс Метрика. Пока номера счётчика нет, цели только пишутся в консоль.
// [PLACEHOLDER: пользователь] номер счётчика.

const COUNTER_ID = null;

let started = false;

export function metrikaStarted() {
  return started;
}

// Метрика ставит cookie, поэтому запускает её только cookie-consent.js — после «Принять».
export function initMetrika() {
  if (!COUNTER_ID || started) return;
  started = true;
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
  });
}

export function reachGoal(name) {
  if (started && window.ym) window.ym(COUNTER_ID, "reachGoal", name);
  else console.debug("[metrika] goal", name);
}

// Цели из разметки: data-goal="phone_click" | "map_click" | "booking_open" | "telegram_click"
export function bindGoals(root = document) {
  root.addEventListener("click", (event) => {
    const node = event.target.closest("[data-goal]");
    if (node) reachGoal(node.dataset.goal);
  });
}
