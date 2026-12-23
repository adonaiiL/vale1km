(() => {
"use strict";

const API = "https://api.open-meteo.com/v1/forecast";
const OBSERVATIONS_URL = "https://raw.githubusercontent.com/adonaiiL/vale1km/previsao/data/previsao.json";
const HALF_HOUR_MS = 30 * 60 * 1000;
const SLOT_COUNT = 13;
const TIME_ZONE = "America/Sao_Paulo";
const CITIES = {
  blumenau: { name: "Blumenau", latitude: -26.9194, longitude: -49.0661 },
  pomerode: { name: "Pomerode", latitude: -26.7406, longitude: -49.1769 }
};
const ICONS = {
  "clear-day": "☀️", "clear-night": "🌙",
  "partly-day": "🌤️", "partly-night": "☁️🌙",
  "mostly-day": "🌥️", "mostly-night": "☁️🌙",
  cloudy: "☁️",
  "drizzle-day": "🌦️", "drizzle-night": "🌧️🌙",
  "rain-day": "🌧️", "rain-night": "🌧️🌙",
  "storm-day": "⛈️", "storm-night": "⛈️🌙",
  fog: "🌫️", snow: "🌨️", unknown: "—"
};
const LABELS = {
  "clear-day": "Céu limpo", "clear-night": "Céu limpo à noite",
  "partly-day": "Parcialmente nublado", "partly-night": "Parcialmente nublado à noite",
  "mostly-day": "Muitas nuvens", "mostly-night": "Muitas nuvens à noite",
  cloudy: "Nublado", "drizzle-day": "Garoa", "drizzle-night": "Garoa à noite",
  "rain-day": "Chuva", "rain-night": "Chuva à noite",
  "storm-day": "Tempestade", "storm-night": "Tempestade à noite",
  fog: "Neblina", snow: "Neve", unknown: "Sem dados"
};
const $ = id => document.getElementById(id);
const escapeHtml = value => String(value ?? "").replace(/[&<>"']/g, c => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
}[c]));

function parseLocalModelTime(value, utcOffsetSeconds) {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/.exec(value);
  if (!m) return NaN;
  const localAsUtc = Date.UTC(
    Number(m[1]), Number(m[2]) - 1, Number(m[3]),
    Number(m[4]), Number(m[5]), Number(m[6] || 0)
  );
  return localAsUtc - utcOffsetSeconds * 1000;
}

function formatTime(timestamp) {
  return new Intl.DateTimeFormat("pt-BR", {
    timeZone: TIME_ZONE, hour: "2-digit", minute: "2-digit", hourCycle: "h23"
  }).format(new Date(timestamp));
}

function numericAt(values, index) {
  if (!Array.isArray(values) || index < 0 || index >= values.length || values[index] === null) return null;
  const value = Number(values[index]);
  return Number.isFinite(value) ? value : null;
}

function interpolate(hourly, key, before, after, fraction, fallback) {
  const a = numericAt(hourly[key], before.index);
  const b = numericAt(hourly[key], after.index);
  if (a === null && b === null) return fallback;
  if (a === null) return b;
  if (b === null) return a;
  return a + (b - a) * fraction;
}

function weatherSymbol(codeValue, precipitation, probability, rain, showers, cloud, isDay) {
  const code = codeValue === null ? -1 : Number(codeValue);
  const p = Number(precipitation) || 0;
  const pr = Number(probability) || 0;
  const r = Number(rain) || 0;
  const sh = Number(showers) || 0;
  const cc = Number(cloud) || 0;
  const day = Boolean(isDay);
  if ([95, 96, 99].includes(code)) return day ? "storm-day" : "storm-night";
  if ([71, 73, 75, 77, 85, 86].includes(code)) return "snow";
  if (p >= 0.2 || r >= 0.15 || sh >= 0.15 ||
      (pr >= 70 && [51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82].includes(code))) {
    return day ? "rain-day" : "rain-night";
  }
  if ([51, 53, 55, 56, 57].includes(code)) return day ? "drizzle-day" : "drizzle-night";
  if ([61, 63, 65, 66, 67, 80, 81, 82].includes(code)) return day ? "rain-day" : "rain-night";
  if ([45, 48].includes(code)) return "fog";
  if (cc >= 82 || code === 3) return "cloudy";
  if (cc >= 55 || code === 2) return day ? "mostly-day" : "mostly-night";
  if (cc >= 25 || code === 1) return day ? "partly-day" : "partly-night";
  return day ? "clear-day" : "clear-night";
}

function buildSlots(payload) {
  const hourly = payload.hourly || {};
  const times = Array.isArray(hourly.time) ? hourly.time : [];
  const offset = Number.isFinite(Number(payload.utc_offset_seconds))
    ? Number(payload.utc_offset_seconds) : -10800;
  const points = times.map((value, index) => ({
    timestamp: parseLocalModelTime(value, offset), index
  })).filter(point => Number.isFinite(point.timestamp)).sort((a, b) => a.timestamp - b.timestamp);
  if (points.length < 2) throw new Error("A API não retornou dados horários suficientes.");

  const start = Math.ceil(Date.now() / HALF_HOUR_MS) * HALF_HOUR_MS;
  const slots = [];
  for (let step = 0; step < SLOT_COUNT; step++) {
    const target = start + step * HALF_HOUR_MS;
    let before = null;
    let after = null;
    for (const point of points) {
      if (point.timestamp <= target) before = point;
      if (point.timestamp >= target) { after = point; break; }
    }
    if (!before || !after) {
      slots.push({ time_label: formatTime(target), icon: "unknown" });
      continue;
    }
    const span = after.timestamp - before.timestamp;
    const fraction = span > 0 ? (target - before.timestamp) / span : 0;
    const nearest = fraction < 0.5 ? before : after;
    const dayValue = numericAt(hourly.is_day, nearest.index);
    const isDay = dayValue === null ? true : dayValue === 1;
    const icon = weatherSymbol(
      numericAt(hourly.weather_code, nearest.index),
      interpolate(hourly, "precipitation", before, after, fraction, 0),
      interpolate(hourly, "precipitation_probability", before, after, fraction, 0),
      interpolate(hourly, "rain", before, after, fraction, 0),
      interpolate(hourly, "showers", before, after, fraction, 0),
      interpolate(hourly, "cloud_cover", before, after, fraction, 0),
      isDay
    );
    slots.push({ time_label: formatTime(target), valid_time: new Date(target).toISOString(), icon });
  }
  return slots;
}

async function fetchCityForecast(key, city) {
  const params = new URLSearchParams({
    latitude: String(city.latitude),
    longitude: String(city.longitude),
    hourly: "weather_code,precipitation_probability,precipitation,rain,showers,cloud_cover,is_day",
    forecast_days: "2",
    timezone: TIME_ZONE
  });
  const response = await fetch(API + "?" + params.toString(), { cache: "no-store" });
  if (!response.ok) throw new Error("Open-Meteo respondeu HTTP " + response.status);
  return { key, slots: buildSlots(await response.json()) };
}

function renderCity(key, slots) {
  const root = $("timeline-" + key);
  if (!slots || !slots.length) {
    root.innerHTML = '<div class="skeleton">Previsão indisponível.</div>';
    return;
  }
  root.innerHTML = slots.map(slot => {
    const iconKey = ICONS[slot.icon] ? slot.icon : "unknown";
    const label = LABELS[iconKey] || LABELS.unknown;
    const time = slot.time_label || "—";
    return '<div class="hour" aria-label="' + escapeHtml(time + ": " + label) + '">' +
      '<time>' + escapeHtml(time) + '</time>' +
      '<span class="wx" role="img" aria-label="' + escapeHtml(label) + '">' + ICONS[iconKey] + '</span>' +
      '</div>';
  }).join("");
}

function ageMinutes(source, generatedAt) {
  if (!source) return null;
  const observedAt = Date.parse(source.observed_at || "");
  if (Number.isFinite(observedAt)) return Math.max(0, (Date.now() - observedAt) / 60000);
  const savedAge = Number(source.age_min);
  const generated = Date.parse(generatedAt || "");
  if (Number.isFinite(savedAge) && Number.isFinite(generated)) {
    return Math.max(0, savedAge + (Date.now() - generated) / 60000);
  }
  return null;
}

function ageText(age) {
  if (age === null || !Number.isFinite(age)) return "idade não confirmada";
  const minutes = Math.max(0, Math.round(age));
  return minutes <= 1 ? "há 1 min" : "há " + minutes + " min";
}

function renderSource(key, source, generatedAt, maxAge) {
  const node = $("source-" + key);
  if (!source) {
    node.className = "source bad";
    node.querySelector("span").textContent = "Nenhuma análise armazenada.";
    return;
  }
  const age = ageMinutes(source, generatedAt);
  let status = source.status || "unknown";
  if (status === "fresh" && maxAge !== null && (age === null || age > maxAge)) status = "stale";
  node.className = "source " + (
    status === "fresh" ? "ok" :
    status === "stale" ? "warn" :
    status === "error" || status === "unavailable" ? "bad" : ""
  );
  let detail = source.detail || "Estado da fonte não confirmado.";
  if (status === "fresh") detail = "Observação recente · " + ageText(age);
  else if (status === "stale") detail = "Dados atrasados (" + ageText(age) + "); descartados como condição atual.";
  node.querySelector("span").textContent = detail;
}

async function loadObservations() {
  try {
    const response = await fetch(OBSERVATIONS_URL + "?v=" + Date.now(), { cache: "no-store" });
    if (!response.ok) throw new Error("HTTP " + response.status);
    const data = await response.json();
    renderSource("radar", data.sources && data.sources.radar, data.generated_at, 22);
    renderSource("satellite", data.sources && data.sources.satellite, data.generated_at, 25);
    renderSource("simepar", data.sources && data.sources.simepar, data.generated_at, null);
  } catch (_) {
    renderSource("radar", null, null, 22);
    renderSource("satellite", null, null, 25);
    renderSource("simepar", null, null, null);
  }
}

function setupTheme() {
  const button = $("theme");
  let saved = "dark";
  try { saved = localStorage.getItem("vale1km-theme") || "dark"; } catch (_) {}
  if (saved === "light") document.documentElement.dataset.theme = "light";
  button.textContent = saved === "light" ? "☾" : "☀";
  button.addEventListener("click", () => {
    const light = document.documentElement.dataset.theme !== "light";
    if (light) document.documentElement.dataset.theme = "light";
    else delete document.documentElement.dataset.theme;
    try { localStorage.setItem("vale1km-theme", light ? "light" : "dark"); } catch (_) {}
    button.textContent = light ? "☾" : "☀";
  });
}

async function loadPage() {
  $("updated").textContent = "Consultando previsão…";
  $("next-update").textContent = "Uma consulta ao abrir; sem atualização em segundo plano.";
  const observationsPromise = loadObservations();
  const outcomes = await Promise.all(Object.entries(CITIES).map(async entry => {
    const key = entry[0];
    const city = entry[1];
    try {
      const result = await fetchCityForecast(key, city);
      renderCity(key, result.slots);
      return { ok: true, name: city.name };
    } catch (error) {
      renderCity(key, []);
      return { ok: false, name: city.name, error: error.message };
    }
  }));
  await observationsPromise;
  const succeeded = outcomes.filter(result => result.ok).length;
  $("updated").innerHTML = '<span class="refresh-dot"></span>Consultado às ' +
    new Intl.DateTimeFormat("pt-BR", { timeZone: TIME_ZONE, hour: "2-digit", minute: "2-digit" }).format(new Date());
  $("next-update").textContent = "13 horários · intervalos de 30 min · recarregue para consultar novamente";
  const failed = outcomes.filter(result => !result.ok);
  if (failed.length) {
    $("error").hidden = false;
    $("error").textContent = failed.map(result => result.name + ": " + result.error).join(" · ");
  } else {
    $("error").hidden = true;
  }
  if (succeeded === 0) $("updated").textContent = "Previsão indisponível";
}

setupTheme();
loadPage();
})();