// Источник перехода для записи (consent.html, п. 2; privacy.html, пп. 3.1 и 9.3): метки utm_source / utm_medium /
// utm_campaign, домен сайта, с которого пришёл посетитель (без адреса страницы), и страница входа.
// Хранится в sessionStorage до закрытия вкладки и уходит на сервер только вместе с записью.
// Новая ссылка с метками заменяет сохранённый источник; переходы внутри сайта его не меняют.

const KEY = "refaced-source";
const UTM = ["utm_source", "utm_medium", "utm_campaign"];

function clean(value) {
  return String(value || "")
    .replace(/[^A-Za-z0-9_.-]/g, "")
    .slice(0, 64);
}

function referrerHost() {
  try {
    const host = new URL(document.referrer).hostname.toLowerCase();
    return host && host !== location.hostname ? host.replace(/[^a-z0-9.-]/g, "").slice(0, 253) : "";
  } catch {
    return "";
  }
}

function read() {
  try {
    const value = JSON.parse(sessionStorage.getItem(KEY));
    return value && typeof value === "object" ? value : null;
  } catch {
    return null;
  }
}

function capture() {
  const query = new URLSearchParams(location.search);
  const utm = {};
  UTM.forEach((key) => {
    const value = clean(query.get(key));
    if (value) utm[key] = value;
  });
  if (!Object.keys(utm).length && read()) return;
  const source = { ...utm, referrer: referrerHost(), landing: location.pathname.slice(0, 100) };
  try {
    sessionStorage.setItem(KEY, JSON.stringify(source));
  } catch {
    // Хранилище недоступно — запись уйдёт без источника.
  }
}

export function getSource() {
  const stored = read() || {};
  const source = {};
  [...UTM, "referrer", "landing"].forEach((key) => {
    if (typeof stored[key] === "string" && stored[key]) source[key] = stored[key];
  });
  return source;
}

capture();
