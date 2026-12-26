(() => {
"use strict";

const API = "https://api.open-meteo.com/v1/forecast";
const STAC_ROOT = "https://data.inpe.br/bdc/stac/v1";
const SIMEPAR_IMAGE_URL = "https://lb01.simepar.br/riak/pgw-radar/product1.jpeg";
const RADAR_COLLECTION = "br-weather-radar-cappi-1";
const GOES_COLLECTION = "GOES19-L2-CMI-1";
const RADAR_FRESH_MIN = 22;
const SATELLITE_FRESH_MIN = 25;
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

function parseObservationTime(item) {
  const value = item?.properties?.datetime || item?.datetime;
  const timestamp = Date.parse(value || "");
  return Number.isFinite(timestamp) ? timestamp : null;
}

function ageMinutes(timestamp) {
  return timestamp === null ? null : Math.max(0, (Date.now() - timestamp) / 60000);
}

function ageText(age) {
  if (age === null || !Number.isFinite(age)) return "idade não confirmada";
  const minutes = Math.max(0, Math.round(age));
  if (minutes < 60) return minutes <= 1 ? "há 1 min" : "há " + minutes + " min";
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest ? "há " + hours + " h " + rest + " min" : "há " + hours + " h";
}

function localDateTime(timestamp) {
  return new Intl.DateTimeFormat("pt-BR", {
    timeZone: TIME_ZONE, day: "2-digit", month: "2-digit", year: "numeric",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23"
  }).format(new Date(timestamp)) + " BRT";
}

function setSource(key, status, detail) {
  const node = $("source-" + key);
  if (!node) return;
  node.className = "source " + (
    status === "fresh" ? "ok" :
    status === "stale" ? "warn" :
    status === "error" || status === "unavailable" ? "bad" : ""
  );
  node.querySelector("span").textContent = detail;
}

function normalizeName(value) {
  return String(value || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "")
    .toLowerCase().replace(/[^a-z0-9]/g, "");
}

async function fetchStacItems(collection, now, minutesBack, limit) {
  const url = new URL(
    STAC_ROOT + "/collections/" + encodeURIComponent(collection) + "/items"
  );
  url.searchParams.set("bbox", "-51,-29.5,-47,-25");
  url.searchParams.set(
    "datetime",
    new Date(now - minutesBack * 60000).toISOString() + "/" + new Date(now).toISOString()
  );
  url.searchParams.set("limit", String(limit));
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 18000);
  try {
    const response = await fetch(url.toString(), {
      method: "GET",
      cache: "no-store",
      signal: controller.signal
    });
    if (!response.ok) throw new Error("Catálogo INPE respondeu HTTP " + response.status);
    const data = await response.json();
    if (Array.isArray(data.features)) return data.features;
    if (Array.isArray(data.items)) return data.items;
    return [];
  } finally {
    clearTimeout(timeout);
  }
}

const RADARS = [
  { key: "lontras", aliases: ["lontras"], label: "Lontras", owner: ["sdcsc", "defesacivildesantacatarina"] },
  { key: "morroigreja", aliases: ["morroigreja", "morrodaigreja"], label: "Morro da Igreja", owner: ["decea"] },
  { key: "joinville", aliases: ["joinville"], label: "Joinville", owner: ["sdcsc", "defesacivildesantacatarina"] }
];

function radarItemMatches(item, radar) {
  const properties = item?.properties || {};
  const owner = normalizeName(properties.owner);
  const name = normalizeName(properties.radar || properties.station || item?.id);
  const assetNames = Object.keys(item?.assets || {}).map(normalizeName);
  return radar.aliases.some(alias => name.includes(alias)) &&
    radar.owner.includes(owner) &&
    assetNames.some(name => ["cappi3km", "cappi15l", "thumbnail"].includes(name));
}

async function loadRadarMetadata() {
  try {
    const now = Date.now();
    const items = await fetchStacItems(RADAR_COLLECTION, now, 180, 200);
    const latest = RADARS.map(radar => {
      const match = items.filter(item => radarItemMatches(item, radar))
        .map(item => ({ timestamp: parseObservationTime(item) }))
        .filter(item => item.timestamp !== null)
        .sort((a, b) => b.timestamp - a.timestamp)[0];
      return { ...radar, timestamp: match?.timestamp ?? null };
    });
    const details = latest.map(item => {
      if (item.timestamp === null) return item.label + ": sem varredura catalogada na janela";
      const age = ageMinutes(item.timestamp);
      return item.label + ": " + localDateTime(item.timestamp) + " (" + ageText(age) + ")";
    });
    const present = latest.filter(item => item.timestamp !== null);
    if (!present.length) {
      setSource("radar", "unavailable", "Nenhuma varredura dos três radares encontrada nos últimos 180 min.");
      return;
    }
    const freshestAge = Math.min(...present.map(item => ageMinutes(item.timestamp)));
    const status = freshestAge <= RADAR_FRESH_MIN ? "fresh" : "stale";
    setSource("radar", status, details.join(" · "));
  } catch (error) {
    setSource(
      "radar", "error",
      "Falha ao consultar o catálogo STAC do INPE. O snapshot antigo não será usado como atual. (" +
        (error?.name === "AbortError" ? "tempo esgotado" : error.message) + ")"
    );
  }
}

async function loadSatelliteMetadata() {
  try {
    const now = Date.now();
    const items = await fetchStacItems(GOES_COLLECTION, now, 180, 48);
    const latest = items
      .filter(item => Object.keys(item?.assets || {}).some(key => normalizeName(key) === "b13"))
      .map(item => parseObservationTime(item))
      .filter(timestamp => timestamp !== null)
      .sort((a, b) => b - a)[0] ?? null;
    if (latest === null) {
      setSource("satellite", "unavailable", "Nenhuma imagem GOES-19 com canal B13 encontrada nos últimos 180 min.");
      return;
    }
    const age = ageMinutes(latest);
    const status = age <= SATELLITE_FRESH_MIN ? "fresh" : "stale";
    setSource(
      "satellite", status,
      "Último GOES-19 B13: " + localDateTime(latest) + " (" + ageText(age) + "). Canal infravermelho para temperatura do topo das nuvens."
    );
  } catch (error) {
    setSource(
      "satellite", "error",
      "Falha ao consultar o catálogo GOES-19 do INPE. O snapshot antigo não será usado como atual. (" +
        (error?.name === "AbortError" ? "tempo esgotado" : error.message) + ")"
    );
  }
}

function loadSimeparImage() {
  const image = $("simepar-image");
  const status = $("simepar-image-status");
  image.addEventListener("load", () => {
    setSource(
      "simepar", "unknown",
      "Imagem recebida ao abrir a página. A hora da varredura está impressa no rodapé da imagem."
    );
    status.textContent =
      "Imagem carregada diretamente do SIMEPAR. O carimbo no canto inferior esquerdo indica o horário da varredura em Brasília, não o horário de download.";
  }, { once: true });
  image.addEventListener("error", () => {
    setSource("simepar", "error", "Não foi possível carregar a imagem atual do SIMEPAR.");
    status.textContent = "Imagem indisponível nesta consulta. Consulte a página oficial do SIMEPAR.";
  }, { once: true });
  image.src = SIMEPAR_IMAGE_URL + "?v=" + Date.now();
}

async function loadObservations() {
  setSource("radar", "", "Consultando horários das varreduras diretamente no INPE…");
  setSource("satellite", "", "Consultando a última aquisição GOES-19 diretamente no INPE…");
  setSource("simepar", "", "Carregando mosaico atual…");
  loadSimeparImage();
  await Promise.all([loadRadarMetadata(), loadSatelliteMetadata()]);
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