// Уведомление о cookie на всех страницах. Cookie ставит только Яндекс Метрика, поэтому она
// загружается только после «Принять». Выбор хранится в localStorage (privacy.html, пп. 9.3–9.4).
// Класс cookie-open на <html> до отрисовки ставит скрипт в <head>: по нему CSS заранее оставляет
// место под уведомление, и при его появлении страница не сдвигается.
import { initMetrika, metrikaStarted } from "./metrika.js?v=37";

const KEY = "refaced-cookie-consent";
const CHOICES = ["accepted", "rejected"];
const CHOICE_TEXT = {
  accepted: "Ваш выбор сейчас: «Принять».",
  rejected: "Ваш выбор сейчас: «Отказаться».",
};

const root = document.documentElement;
let memoryChoice = null;
let banner = null;
let returnFocus = null;

function readChoice() {
  try {
    const value = localStorage.getItem(KEY);
    return CHOICES.includes(value) ? value : memoryChoice;
  } catch {
    return memoryChoice;
  }
}

function saveChoice(value) {
  memoryChoice = value;
  try {
    localStorage.setItem(KEY, value);
  } catch {
    // Хранилище недоступно (приватный режим): выбор действует до перезагрузки страницы.
  }
}

function clearMetrikaTraces() {
  const host = location.hostname.replace(/^www\./, "");
  document.cookie
    .split(";")
    .map((part) => part.split("=")[0].trim())
    .filter((name) => name.startsWith("_ym"))
    .forEach((name) => {
      ["", `; domain=${host}`, `; domain=.${host}`].forEach((domain) => {
        document.cookie = `${name}=; Max-Age=0; path=/${domain}`;
      });
    });
  try {
    Object.keys(localStorage)
      .filter((key) => key.startsWith("_ym"))
      .forEach((key) => localStorage.removeItem(key));
  } catch {
    // нечего чистить
  }
}

function build() {
  banner = document.createElement("section");
  banner.className = "cookie-banner";
  banner.hidden = true;
  banner.setAttribute("aria-labelledby", "cookie-banner-title");
  banner.innerHTML = `
    <div class="cookie-banner__body">
      <p class="cookie-banner__title" id="cookie-banner-title">Файлы cookie</p>
      <p class="cookie-banner__text">Файлы cookie на&nbsp;сайте использует только Яндекс Метрика для статистики посещений&nbsp;— и&nbsp;только с&nbsp;вашего согласия. Без согласия сайт и&nbsp;запись работают так&nbsp;же. Подробнее&nbsp;— в&nbsp;<a href="privacy.html#cookies">политике конфиденциальности</a>.</p>
      <p class="cookie-banner__choice" hidden></p>
    </div>
    <div class="cookie-banner__actions">
      <button class="btn btn--brass btn--small" type="button" data-cookie-choice="accepted">Принять</button>
      <button class="btn btn--line btn--small" type="button" data-cookie-choice="rejected">Отказаться</button>
    </div>`;
  banner.addEventListener("click", (event) => {
    const button = event.target.closest("[data-cookie-choice]");
    if (button) choose(button.dataset.cookieChoice);
  });
  banner.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && readChoice()) close();
  });
  document.body.prepend(banner);
}

function open(fromSettings) {
  if (!banner) build();
  const choice = readChoice();
  const choiceNode = banner.querySelector(".cookie-banner__choice");
  choiceNode.hidden = !choice;
  choiceNode.textContent = choice ? CHOICE_TEXT[choice] : "";
  root.classList.add("cookie-open");
  banner.hidden = false;
  if (fromSettings) banner.querySelector("[data-cookie-choice]").focus();
}

function close() {
  const hadFocus = banner.contains(document.activeElement);
  banner.hidden = true;
  root.classList.remove("cookie-open");
  if (hadFocus && returnFocus?.isConnected) returnFocus.focus({ preventScroll: true });
  returnFocus = null;
}

function choose(value) {
  const previous = readChoice();
  saveChoice(value);
  close();
  if (value === "accepted") {
    initMetrika();
    return;
  }
  clearMetrikaTraces();
  // Уже загруженную Метрику не выгрузить — перезагрузка, после неё она не запускается.
  if (previous === "accepted" && metrikaStarted()) location.reload();
}

function init() {
  const choice = readChoice();
  root.classList.toggle("cookie-open", !choice);
  if (choice === "accepted") initMetrika();
  if (!choice) open(false);
  document.addEventListener("click", (event) => {
    const trigger = event.target.closest("[data-cookie-settings]");
    if (!trigger) return;
    returnFocus = trigger;
    open(true);
  });
}

init();
