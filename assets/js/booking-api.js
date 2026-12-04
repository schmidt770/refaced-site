// Источник данных записи — сервер сайта (api/*.php на хостинге Beget): слоты по шаблону недели
// минус занятые, запись в базу, письмо на info@refaced.ru.
// Демо без сервера — только на GitHub Pages и в локальном просмотре без PHP: слоты строятся
// в браузере по тому же шаблону (optics-bot/data/schedule_template.csv), запись никуда не уходит.

const API = "api/";

const BOUTIQUES = [
  { id: "moyka", name: "REFACED Мойка", short: "Мойка", address: "наб. реки Мойки, 58" },
  { id: "petrovsky", name: "REFACED Петровский", short: "Петровский", address: "Петровский пр., 22, корп. 2" },
];

// День недели (0 — воскресенье) → часы приёма. Воскресенье выходной.
const TEMPLATE = {
  moyka: { days: [1, 2, 3, 4, 5, 6], from: "11:00", to: "19:00", step: 30 },
  petrovsky: { days: [1, 2, 3, 4, 5, 6], from: "11:00", to: "19:00", step: 30 },
};

const DAYS_AHEAD = 14;

const FALLBACK_MESSAGE = "Не удалось записаться. Позвоните нам: 8 (800) 500-50-43.";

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

function isoDate(day) {
  const y = day.getFullYear();
  const m = String(day.getMonth() + 1).padStart(2, "0");
  const d = String(day.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function demoSlots(boutiqueId) {
  const rule = TEMPLATE[boutiqueId];
  if (!rule) return [];
  const now = new Date();
  const nowMinutes = now.getHours() * 60 + now.getMinutes();
  const dates = [];
  for (let offset = 0; offset < DAYS_AHEAD; offset += 1) {
    const day = new Date(now.getFullYear(), now.getMonth(), now.getDate() + offset);
    if (!rule.days.includes(day.getDay())) continue;
    const times = [];
    for (let t = toMinutes(rule.from); t < toMinutes(rule.to); t += rule.step) {
      if (offset === 0 && t <= nowMinutes) continue;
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
  if (data && typeof data.ok === "boolean") return data;
  return { ok: false, message: FALLBACK_MESSAGE };
}
