// Запись на диагностику: бутик → дата → время → имя/телефон.
// Логика — из Mini App (optics-bot/webapp/static/booking.js), без Telegram.

import { DEMO, getBoutiques, getSlots, createBooking, moscowToday } from "./booking-api.js?v=39";
import { reachGoal, goalSent } from "./metrika.js?v=46";
import { getSource } from "./source.js?v=39";

const WEEKDAYS = ["вс", "пн", "вт", "ср", "чт", "пт", "сб"];
const MONTHS = [
  "января", "февраля", "марта", "апреля", "мая", "июня",
  "июля", "августа", "сентября", "октября", "ноября", "декабря",
];
const WHERE = { moyka: "на Мойке", petrovsky: "на Петровском" };

// Те же разовые выходные, что в api/lib/bootstrap.php, в том числе для демо и старых ответов.
const CLOSED_DATES = ["2026-12-31", "2027-01-01", "2027-01-02"];

const state = {
  boutiques: [],
  boutiqueId: null,
  dates: [],
  date: null,
  time: null,
  name: "",
  phone: "",
  consent: false,
  marketingConsent: false,
  fitting: null,
  busy: false,
  error: "",
  success: null,
};

let root = null;
// Шаги записи уходят в Метрику один раз за запись; «Записаться ещё раз» начинает новую.
const flow = new Set();

function stepGoal(name, params) {
  if (flow.has(name)) return;
  flow.add(name);
  reachGoal(name, params);
}

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function dayLabel(iso) {
  const day = new Date(iso + "T12:00:00");
  return {
    weekday: WEEKDAYS[day.getDay()],
    day: String(day.getDate()),
    month: MONTHS[day.getMonth()],
  };
}

function humanDate(iso) {
  const label = dayLabel(iso);
  return `${label.day} ${label.month}, ${label.weekday}`;
}

function daysAhead(iso) {
  return Math.round((Date.parse(iso) - Date.parse(moscowToday())) / 86400000);
}

function phoneDigits(value) {
  return String(value).replace(/\D/g, "");
}

const SLOTS_ERROR = `<p class="booking__status">Не удалось загрузить расписание. Позвоните нам — запишем по&nbsp;телефону: <a href="tel:+78005005043" data-goal="phone_click">8 (800) 500-50-43</a>.</p>`;

function showSlotsError(error) {
  console.error(error);
  root.innerHTML = SLOTS_ERROR;
  reachGoal("slots_error", { boutique: state.boutiqueId || "" });
}

// Кто дошёл до формы без кнопки записи — по ссылке с #booking или прокруткой — тоже начинает воронку.
function watchOpen() {
  if (!("IntersectionObserver" in window)) return;
  const place = location.hash === "#booking" ? "link" : "scroll";
  const observer = new IntersectionObserver(
    (entries) => {
      if (!entries.some((entry) => entry.isIntersecting)) return;
      observer.disconnect();
      if (!goalSent("booking_open")) reachGoal("booking_open", { place });
    },
    { threshold: 0.25 }
  );
  observer.observe(root);
}

export async function mountBooking(element) {
  root = element;
  watchOpen();
  try {
    state.boutiques = await getBoutiques();
    if (!state.boutiqueId) state.boutiqueId = state.boutiques[0]?.id || null;
    await loadSlots();
  } catch (error) {
    showSlotsError(error);
  }
}

function leaveSuccess() {
  state.success = null;
  state.time = null;
  state.consent = false;
  state.marketingConsent = false;
  flow.clear();
}

// «Записаться сюда» в карточке бутика (via: "card"), «Записаться на примерку» в карточке товара ("product"),
// выбор в самой форме ("form", "hint").
export function selectBoutique(boutiqueId, via) {
  if (state.success) leaveSuccess();
  if (via) stepGoal("booking_boutique", { boutique: boutiqueId, via });
  if (!state.boutiques.some((item) => item.id === boutiqueId)) {
    state.boutiqueId = boutiqueId;
    return;
  }
  if (state.boutiqueId === boutiqueId && root.querySelector(".step")) return;
  state.boutiqueId = boutiqueId;
  state.date = null;
  state.time = null;
  loadSlots().catch(showSlotsError);
}

// Модель из карточки товара уходит вместе с записью; product — запись каталога (sku, title, stock).
export function setFitting(product) {
  if (state.success) leaveSuccess();
  state.fitting = product ? { sku: product.sku, title: product.title, stock: product.stock || {} } : null;
  if (root && root.querySelector(".step, .booking__success")) render();
}

async function loadSlots() {
  if (!state.boutiqueId) return;
  state.error = "";
  state.dates = (await getSlots(state.boutiqueId)).filter((day) => !CLOSED_DATES.includes(day.date));
  const day = state.dates.find((item) => item.date === state.date);
  if (!day) {
    state.date = state.dates[0]?.date || null;
    state.time = null;
  } else if (!day.times.some((item) => item.time === state.time)) {
    state.time = null;
  }
  render();
}

function selectedDate() {
  return state.dates.find((item) => item.date === state.date) || null;
}

function stepLabel(number, title) {
  return `<div class="step__label"><i>${number}</i>${escapeHtml(title)}</div>`;
}

function fittingHtml() {
  if (!state.fitting) return "";
  return `
    <div class="fitting">
      <p class="fitting__text">Примерка: <b>${escapeHtml(state.fitting.title)}</b></p>
      <button type="button" class="fitting__remove" id="booking-fitting-remove" aria-label="Убрать модель из записи">Убрать</button>
    </div>`;
}

function fittingHint() {
  const fitting = state.fitting;
  if (!fitting || (fitting.stock[state.boutiqueId] || 0) > 0) return "";
  const other = state.boutiques.find((item) => item.id !== state.boutiqueId && (fitting.stock[item.id] || 0) > 0);
  if (!other) return "";
  return `<p class="fitting__hint">Этой модели нет ${WHERE[state.boutiqueId] || "в этом бутике"}&nbsp;— она есть ${
    WHERE[other.id] || `в бутике ${escapeHtml(other.short)}`
  }. <button type="button" class="fitting__switch" data-boutique-switch="${escapeHtml(other.id)}">Выбрать ${escapeHtml(
    other.short
  )}</button></p>`;
}

function renderSuccess() {
  const booking = state.success;
  root.innerHTML = `
    <div class="booking__success">
      <p class="eyebrow">Запись подтверждена</p>
      <h3>До встречи в&nbsp;REFACED</h3>
      <p class="booking__when">${escapeHtml(booking.boutiqueName)}<br>${escapeHtml(
        humanDate(booking.date)
      )}, ${escapeHtml(booking.time)}</p>
      ${booking.title ? `<p>Примерка: ${escapeHtml(booking.title)}</p>` : ""}
      <p class="ym-hide-content">${escapeHtml(booking.name)} · ${escapeHtml(booking.phone)}</p>
      ${DEMO ? `<p class="booking__empty">Демо-режим: запись не отправлена.</p>` : ""}
      <button class="btn btn--line" type="button" id="booking-again">Записаться ещё раз</button>
    </div>`;
  root.querySelector("#booking-again").onclick = () => {
    leaveSuccess();
    state.fitting = null;
    loadSlots().catch(showSlotsError);
  };
}

function render() {
  if (state.success) {
    renderSuccess();
    return;
  }

  const today = moscowToday();
  const showHolidayNotice = today >= "2026-12-18" && today <= CLOSED_DATES[CLOSED_DATES.length - 1];
  const times = selectedDate()?.times || [];
  const month = state.date ? dayLabel(state.date).month : "";
  root.innerHTML = `
    ${fittingHtml()}
    <div class="step">
      ${stepLabel("01", "Бутик")}
      <div class="places">
        ${state.boutiques
          .map(
            (item) => `<button type="button" class="place${
              item.id === state.boutiqueId ? " is-active" : ""
            }" data-boutique="${escapeHtml(item.id)}"><b>${escapeHtml(
              item.short || item.name
            )}</b><span>${escapeHtml(item.address)}</span></button>`
          )
          .join("")}
      </div>
      ${fittingHint()}
    </div>

    <div class="step">
      ${stepLabel("02", month ? `Дата · ${month}` : "Дата")}
      ${
        state.dates.length
          ? `<div class="days">${state.dates
              .map((item) => {
                const label = dayLabel(item.date);
                return `<button type="button" class="day${
                  item.date === state.date ? " is-active" : ""
                }" data-date="${item.date}"><small>${label.weekday}</small><b>${label.day}</b></button>`;
              })
              .join("")}</div>`
          : `<p class="booking__empty">На ближайшие дни свободного времени нет — позвоните нам.</p>`
      }
      ${showHolidayNotice
        ? `<p class="booking__status">С&nbsp;31&nbsp;декабря по&nbsp;2&nbsp;января оба бутика закрыты. С&nbsp;3&nbsp;января работаем в&nbsp;обычном режиме.</p>`
        : ""}
    </div>

    <div class="step">
      ${stepLabel("03", "Время")}
      ${
        times.length
          ? `<div class="times">${times
              .map(
                (item) => `<button type="button" class="time${
                  item.time === state.time ? " is-active" : ""
                }" data-time="${item.time}">${escapeHtml(item.time)}</button>`
              )
              .join("")}</div>`
          : `<p class="booking__empty">Выберите дату.</p>`
      }
    </div>

    <div class="step">
      ${stepLabel("04", "Контакты")}
      <div class="fields">
        <label class="field">
          <span>Имя</span>
          <input type="text" id="booking-name" class="ym-disable-keys" autocomplete="name" placeholder="Как к вам обращаться" />
        </label>
        <label class="field">
          <span>Телефон</span>
          <input type="tel" id="booking-phone" class="ym-disable-keys" autocomplete="tel" inputmode="tel" placeholder="+7" />
        </label>
        <label class="booking__trap" aria-hidden="true">
          <span>Сайт</span>
          <input type="text" id="booking-website" tabindex="-1" autocomplete="off" />
        </label>
      </div>
      <label class="consent">
        <input type="checkbox" id="booking-consent" ${state.consent ? "checked" : ""} />
        <span>Соглашаюсь на&nbsp;<a href="consent.html" target="_blank" rel="noopener">обработку персональных данных</a> в&nbsp;соответствии с&nbsp;<a href="privacy.html" target="_blank" rel="noopener">политикой конфиденциальности</a></span>
      </label>
      <label class="consent">
        <input type="checkbox" id="booking-marketing" ${state.marketingConsent ? "checked" : ""} />
        <span>Соглашаюсь получать <a href="marketing-consent.html" target="_blank" rel="noopener">рекламные и&nbsp;информационные рассылки</a> REFACED&nbsp;— о&nbsp;новых коллекциях, событиях и&nbsp;специальных предложениях</span>
      </label>
    </div>

    ${state.error ? `<p class="booking__error">${escapeHtml(state.error)}</p>` : ""}

    <button class="btn btn--brass booking__submit" type="button" id="booking-submit" ${state.busy ? "disabled" : ""}>
      ${state.busy ? "Записываем…" : "Записаться"}
    </button>`;

  root.querySelectorAll("[data-boutique]").forEach((button) => {
    button.onclick = () => selectBoutique(button.dataset.boutique, "form");
  });
  root.querySelectorAll("[data-boutique-switch]").forEach((button) => {
    button.onclick = () => selectBoutique(button.dataset.boutiqueSwitch, "hint");
  });
  const removeFitting = root.querySelector("#booking-fitting-remove");
  if (removeFitting) {
    removeFitting.onclick = () => {
      state.fitting = null;
      render();
    };
  }
  root.querySelectorAll("[data-date]").forEach((button) => {
    button.onclick = () => {
      state.date = button.dataset.date;
      state.time = null;
      stepGoal("booking_date", { boutique: state.boutiqueId, days_ahead: daysAhead(state.date) });
      render();
    };
  });
  root.querySelectorAll("[data-time]").forEach((button) => {
    button.onclick = () => {
      state.time = button.dataset.time;
      stepGoal("booking_time", { boutique: state.boutiqueId });
      render();
    };
  });
  // Значения — свойством, не атрибутом: имя и телефон не попадают в разметку страницы (и в Вебвизор).
  const name = root.querySelector("#booking-name");
  const phone = root.querySelector("#booking-phone");
  const consent = root.querySelector("#booking-consent");
  const marketing = root.querySelector("#booking-marketing");
  name.value = state.name;
  phone.value = state.phone;
  name.oninput = () => (state.name = name.value);
  phone.oninput = () => (state.phone = phone.value);
  name.onfocus = phone.onfocus = () => stepGoal("booking_form_start", { boutique: state.boutiqueId });
  consent.onchange = () => (state.consent = consent.checked);
  marketing.onchange = () => (state.marketingConsent = marketing.checked);
  root.querySelector("#booking-submit").onclick = submit;
}

function validationError() {
  if (!state.boutiqueId || !state.date || !state.time) return ["slot", "Выберите бутик, дату и время."];
  if (!state.name.trim()) return ["name", "Укажите имя."];
  if (phoneDigits(state.phone).length < 10) return ["phone", "Проверьте номер телефона."];
  if (!state.consent) return ["consent", "Нужно согласие на обработку персональных данных."];
  return null;
}

async function submit() {
  state.error = "";
  const invalid = validationError();
  if (invalid) {
    const [field, message] = invalid;
    state.error = message;
    if (!flow.has(`error:${field}`)) {
      flow.add(`error:${field}`);
      reachGoal("booking_error", { type: "validation", field });
    }
    render();
    return;
  }

  const fitting = state.fitting;
  reachGoal("booking_submit", { boutique: state.boutiqueId, fitting: Boolean(fitting) });
  state.busy = true;
  render();
  let result;
  try {
    result = await createBooking({
      boutiqueId: state.boutiqueId,
      date: state.date,
      time: state.time,
      name: state.name.trim(),
      phone: state.phone.trim(),
      consent: state.consent,
      marketingConsent: state.marketingConsent,
      website: root.querySelector("#booking-website")?.value || "",
      sku: fitting ? fitting.sku : "",
      source: getSource(),
    });
  } catch (error) {
    console.error(error);
    state.busy = false;
    state.error = "Сеть недоступна. Попробуйте ещё раз.";
    reachGoal("booking_error", { type: "network" });
    render();
    return;
  }
  state.busy = false;
  if (!result.ok) {
    reachGoal("booking_error", { type: result.error || "server" });
    const message = result.message || "Это время уже заняли. Выберите другое.";
    try {
      await loadSlots();
    } catch (error) {
      console.error(error);
    }
    state.error = message;
    render();
    return;
  }
  const title = DEMO ? fitting?.title : result.booking.title;
  state.success = { ...result.booking, title: title || "" };
  const params = { boutique: state.boutiqueId, fitting: Boolean(title) };
  if (title) params.sku = DEMO ? fitting.sku : result.booking.sku;
  reachGoal("booking_success", params);
  reachGoal("lead", { via: "booking", place: "booking" });
  render();
}
