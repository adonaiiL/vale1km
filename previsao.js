(() => {
"use strict";
const DATA_URL = "https://raw.githubusercontent.com/adonaiiL/vale1km/previsao/data/previsao.json";
const UPDATE_MS = 10 * 60 * 1000;
const ICONS = {
  clear:"☀️", night:"🌙", partly:"🌤️", mostly:"⛅", cloudy:"☁️",
  rain:"🌧️", drizzle:"🌦️", storm:"⛈️", fog:"🌫️", unknown:"—"
};
const LABELS = {
  clear:"Sol", night:"Céu limpo", partly:"Parcialmente nublado", mostly:"Muitas nuvens",
  cloudy:"Nublado", rain:"Chuva", drizzle:"Garoa", storm:"Tempestade", fog:"Neblina",
  unknown:"Sem dados"
};
const $ = id => document.getElementById(id);
const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
function clock(value) {
  if (!value) return "—";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? "—" : d.toLocaleTimeString("pt-BR",{hour:"2-digit",minute:"2-digit",timeZone:"America/Sao_Paulo"});
}
function ageLabel(minutes) {
  if (minutes === null || minutes === undefined || !Number.isFinite(Number(minutes))) return "horário não confirmado";
  const n = Math.max(0,Math.round(Number(minutes)));
  return n <= 1 ? "há 1 min" : "há " + n + " min";
}
function renderCity(id, city) {
  const root = $("timeline-" + id);
  const slots = Array.isArray(city?.slots) ? city.slots.slice(0,7) : [];
  if (!slots.length) {
    root.innerHTML = '<div class="skeleton">—</div>';
    return;
  }
  root.innerHTML = slots.map((slot,index) => {
    const icon = ICONS[slot.icon] || ICONS.unknown;
    const time = slot.time_label || (index === 0 ? "Agora" : "+" + index + " h");
    const label = LABELS[slot.icon] || LABELS.unknown;
    return '<div class="hour ' + (index === 0 ? "now" : "") + '" aria-label="' + esc(time + ": " + label) + '">' +
      '<time>' + esc(time) + '</time><span class="wx" role="img" aria-label="' + esc(label) + '">' + icon + '</span></div>';
  }).join("");
}
function renderSource(id, source) {
  const node = $("source-" + id);
  if (!source) return;
  const status = source.status || "unknown";
  node.className = "source " + (status === "fresh" ? "ok" : status === "stale" ? "warn" : status === "error" ? "bad" : "");
  const detail = source.detail || (source.age_min !== undefined ? ageLabel(source.age_min) : "sem observação recente");
  node.querySelector("span").textContent = detail;
}
async function refresh() {
  try {
    const response = await fetch(DATA_URL + "?v=" + Date.now(), {cache:"no-store"});
    if (!response.ok) throw new Error("HTTP " + response.status);
    const data = await response.json();
    if (!data || !data.cities) throw new Error("Formato de previsão inválido");
    renderCity("blumenau",data.cities.blumenau);
    renderCity("pomerode",data.cities.pomerode);
    renderSource("radar",data.sources?.radar);
    renderSource("satellite",data.sources?.satellite);
    renderSource("simepar",data.sources?.simepar);
    $("updated").innerHTML = '<span class="refresh-dot"></span>Atualizado às ' + clock(data.generated_at);
    $("next-update").textContent = "Dados observacionais: " + ageLabel(data.sources?.radar?.age_min) + " · nova consulta em até 10 min";
    $("error").hidden = false;
    $("error").textContent = data.status === "degraded"
      ? "Uma ou mais fontes estão indisponíveis ou atrasadas. A previsão usa somente os dados que passaram pela checagem de qualidade."
      : "";
    $("error").hidden = data.status !== "degraded";
  } catch (error) {
    $("error").hidden = false;
    $("error").textContent = "Não foi possível carregar uma atualização válida. Os dados anteriores não serão apresentados como atuais.";
    $("updated").textContent = "Dados indisponíveis";
    $("next-update").textContent = "Nova tentativa em até 10 minutos";
  }
}
function setupTheme() {
  const button = $("theme");
  const saved = localStorage.getItem("vale1km-theme");
  if (saved === "light") document.documentElement.dataset.theme = "light";
  button.textContent = saved === "light" ? "☾" : "☀";
  button.addEventListener("click",() => {
    const light = document.documentElement.dataset.theme !== "light";
    if (light) document.documentElement.dataset.theme = "light";
    else delete document.documentElement.dataset.theme;
    localStorage.setItem("vale1km-theme",light ? "light" : "dark");
    button.textContent = light ? "☾" : "☀";
  });
}
setupTheme();
refresh();
setInterval(refresh,UPDATE_MS);
})();