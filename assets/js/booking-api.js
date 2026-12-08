// Источник данных записи — сервер сайта (api/*.php на хостинге Beget): слоты по шаблону недели
// минус занятые, запись в базу, письмо на info@refaced.ru.
// Демо без сервера — только на GitHub Pages и в локальном просмотре без PHP: слоты строятся
// в браузере по тому же шаблону, что и SCHEDULE в api/lib/bootstrap.php, запись никуда не уходит.

const API = "api/";

const BOUTIQUES = [
  { id: "moyka", name: "REFACED Мойка", short: "Мойка", address: "наб. реки Мойки, 58" },
  { id: "petrovsky", name: "REFACED Петровский", short: "Петровский", address: "Петровский пр., 22, корп. 2" },
];

// Запись ежедневно (дни как getDay(), 0 — воскресенье); last — последнее время записи включительно.
const TEMPLATE = {
  moyka: { days: [0, 1, 2, 3, 4, 5, 6], from: "11:00", last: "20:30", step: 30 },
  petrovsky: { days: [0, 1, 2, 3, 4, 5, 6], from: "11:00", last: "20:30", step: 30 },
};

const DAYS_AHEAD = 14;

const FALLBACK_MESSAGE = "Не удалось записаться. Позвоните нам: 8 (800) 500-50-43.";

// Тип ошибки для цели booking_error — по коду ответа api/book.php.
const ERROR_TYPES = { 400: "validation", 409: "slot_taken", 429: "rate_limit" };

export let DEMO = false;

let modePromise = null;

// На боевом домене демо не включается никогда: ошибка сервера — это ошибка, а не «успешная» запись.
function mode() {
  if (!modePromise) {
    const host = location.hostname;
    const local = ["localhost", "127.0.0.1", "[::1]", "::1"].includes(host);
    if (host.endsWith("github.io") || location.protocol === "file:") {
      modePromise = Promise.resolve("demo");
    } else if (local) {
      modePromise = fetch(`${API}slots.php?boutique=${BOUTIQUES[0].id}`, { cache: "no-store" })
        .then((response) => (response.headers.get("content-type") || "").includes("application/json"))
        .catch(() => false)
        .then((hasServer) => (hasServer ? "live" : "demo"));
    } else {
      modePromise = Promise.resolve("live");
    }
    modePromise.then((value) => {
      DEMO = value === "demo";
    });
  }
  return modePromise;
}

function toMinutes(time) {
  const [h, m] = time.split(":").map(Number);
  return h * 60 + m;
}

function toTime(minutes) {
  const h = String(Math.floor(minutes / 60)).padStart(2, "0");
  const m = String(minutes % 60).padStart(2, "0");
  return `${h}:${m}`;
}

// Даты в UTC-полях: это календарный день по Москве, а не момент времени.
function isoDate(day) {
  const y = day.getUTCFullYear();
  const m = String(day.getUTCMonth() + 1).padStart(2, "0");
  const d = String(day.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

// Расписание бутиков — по московскому времени, как на сервере, в каком бы поясе ни был посетитель.
function moscowNow() {
  const parts = {};
  new Intl.DateTimeFormat("en-GB", {
    timeZone: "Europe/Moscow",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  })
    .formatToParts(new Date())
    .forEach(({ type, value }) => {
      parts[type] = Number(value);
    });
  return { year: parts.year, month: parts.month, day: parts.day, minutes: parts.hour * 60 + parts.minute };
}

export function moscowToday() {
  const now = moscowNow();
  return isoDate(new Date(Date.UTC(now.year, now.month - 1, now.day)));
}

function demoSlots(boutiqueId) {
  const rule = TEMPLATE[boutiqueId];
  if (!rule) return [];
  const now = moscowNow();
  const dates = [];
  for (let offset = 0; offset < DAYS_AHEAD; offset += 1) {
    const day = new Date(Date.UTC(now.year, now.month - 1, now.day + offset));
    if (!rule.days.includes(day.getUTCDay())) continue;
    const times = [];
    for (let t = toMinutes(rule.from); t <= toMinutes(rule.last); t += rule.step) {
      if (offset === 0 && t <= now.minutes) continue;
      times.push({ time: toTime(t) });
    }
    if (times.length) dates.push({ date: isoDate(day), times });
  }
  return dates;
}

export async function getBoutiques() {
  await mode();
  return BOUTIQUES;
}

export async function getSlots(boutiqueId) {
  if ((await mode()) === "demo") return demoSlots(boutiqueId);
  const response = await fetch(`${API}slots.php?boutique=${encodeURIComponent(boutiqueId)}`, { cache: "no-store" });
  const data = await response.json();
  if (!response.ok || !data.ok) throw new Error(data.message || `HTTP ${response.status}`);
  return data.dates;
}

// Поля: boutiqueId, date, time, name, phone, consent, marketingConsent, website, sku, source.
export async function createBooking(payload) {
  if ((await mode()) === "demo") {
    const boutique = BOUTIQUES.find((item) => item.id === payload.boutiqueId);
    return { ok: true, booking: { ...payload, boutiqueName: boutique ? boutique.name : "" } };
  }
  const response = await fetch(`${API}book.php`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (data && typeof data.ok === "boolean") {
    return data.ok ? data : { ...data, error: ERROR_TYPES[response.status] || "server" };
  }
  return { ok: false, message: FALLBACK_MESSAGE, error: "server" };
}
