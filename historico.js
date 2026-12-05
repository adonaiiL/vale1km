(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const dateInput = $("hist-date");
  const variableSelect = $("hist-variable");
  const status = $("hist-status");
  const stationInfo = $("hist-station-info");
  const summary = $("hist-summary");
  const chart = $("hist-chart");
  const chartEmpty = $("hist-chart-empty");
  const tableBody = $("hist-rows");
  const tableEmpty = $("hist-table-empty");
  const basePath = "data/historico/inmet/";
  const epagriBasePath = "data/historico/epagri/";

  let manifest = null;
  let map = null;
  let markers = null;
  let activeStationId = null;
  let activeYear = null;
  let activeSeries = null;

  const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[char]));

  function setStatus(message) {
    status.textContent = message;
  }

  function setEmptyChart(message) {
    chart.hidden = true;
    chartEmpty.hidden = false;
    chartEmpty.textContent = message;
    summary.hidden = true;
    tableBody.innerHTML = "";
    tableEmpty.hidden = false;
  }

  function clearSelection(message) {
    activeStationId = null;
    activeYear = null;
    activeSeries = null;
    variableSelect.innerHTML = '<option value="">Selecione uma estação no mapa</option>';
    variableSelect.disabled = true;
    stationInfo.innerHTML = "<strong>Nenhuma estação selecionada.</strong> " + escapeHtml(message || "Escolha um marcador no mapa para consultar as observações.");
    setEmptyChart("Selecione uma estação no mapa para visualizar as observações disponíveis.");
  }

  function entryHasDate(entry, dateValue) {
    if (Array.isArray(entry.days)) return entry.days.includes(dateValue);
    const bitmap = entry.day_bitmap;
    if (typeof bitmap !== "string" || !/^[0-9a-f]{92}$/i.test(bitmap)) return false;
    const parts = dateValue.split("-").map(Number);
    if (parts.length !== 3 || parts.some((part) => !Number.isInteger(part))) return false;
    const dayIndex = Math.floor((Date.UTC(parts[0], parts[1] - 1, parts[2]) - Date.UTC(parts[0], 0, 1)) / 86400000);
    if (dayIndex < 0 || dayIndex > 365) return false;
    const nibble = Number.parseInt(bitmap[Math.floor(dayIndex / 4)], 16);
    return Boolean(nibble & (1 << (3 - (dayIndex % 4))));
  }

  function availableEntries(dateValue) {
    if (!manifest || !dateValue) return [];
    const year = dateValue.slice(0, 4);
    return manifest.stations.flatMap((station) => {
      const entry = station.years && station.years[year];
      if (!entry || !entryHasDate(entry, dateValue)) return [];
      if (!Number.isFinite(Number(entry.lat)) || !Number.isFinite(Number(entry.lon))) return [];
      return [{ station, entry, year }];
    });
  }

  function renderMap() {
    if (!markers || !dateInput.value) return;
    markers.clearLayers();
    const entries = availableEntries(dateInput.value);
    for (const item of entries) {
      const { station, entry, year } = item;
      const daily = entry.frequency === "daily";
      const epagri = station.network === "epagri";
      const codeLabel = epagri ? "Código Epagri/Ciram: " : "Código INMET: ";
      const codeValue = epagri ? (station.code || station.id) : station.id;
      const networkLabel = epagri ? "Epagri/Ciram" : (station.network === "convencional" ? "INMET convencional (BDMEP)" : "INMET automática");
      const resolutionLabel = daily ? "diária" : (epagri ? "horária (hora indicada no CSV; fuso não informado)" : "horária (UTC)");
      const markerColor = epagri ? "#237a55" : (daily ? "#9a6a12" : "#125b8d");
      const markerFill = epagri ? "#63d6a2" : (daily ? "#efbd63" : "#58b8ff");
      const marker = L.circleMarker([Number(entry.lat), Number(entry.lon)], {
        radius: 7,
        color: markerColor,
        weight: 2,
        fillColor: markerFill,
        fillOpacity: 0.9
      });
      marker.bindPopup(
        "<b>" + escapeHtml(entry.name || station.name) + "</b>" +
        "<br>" + codeLabel + escapeHtml(codeValue) +
        "<br>Rede: " + networkLabel +
        "<br>Resolução: " + resolutionLabel +
        (entry.status || station.status ? "<br>Situação: " + escapeHtml(entry.status || station.status) : "") +
        "<br>Altitude: " + (entry.altitude_m === null || entry.altitude_m === undefined ? "não informada" : escapeHtml(entry.altitude_m + " m")) +
        "<br>Registros válidos no ano: " + Number(entry.record_count || 0).toLocaleString("pt-BR")
      );
      marker.on("click", () => loadStation(item));
      marker.addTo(markers);
    }
    if (entries.length === 1) {
      map.setView([Number(entries[0].entry.lat), Number(entries[0].entry.lon)], 9);
    } else if (entries.length > 1) {
      map.fitBounds(
        entries.map((item) => [Number(item.entry.lat), Number(item.entry.lon)]),
        { padding: [20, 20], maxZoom: 8 }
      );
    }
    setStatus(entries.length.toLocaleString("pt-BR") + " estação(ões) com observações em " + dateInput.value + ". Azul: INMET automática; dourado: INMET convencional; verde: Epagri/Ciram.");
  }

  async function fetchCompressedJson(relativePath, entry, stationId) {
    if (!relativePath || relativePath.includes("..") || relativePath.startsWith("/")) {
      throw new Error("Caminho de dados inválido no catálogo.");
    }
    if (typeof DecompressionStream !== "function") {
      throw new Error("Este navegador não oferece suporte à leitura dos arquivos históricos compactados. Atualize o navegador.");
    }
    const version = encodeURIComponent(manifest.generated_at_utc || "1");
    const dataBasePath = entry && entry.storage === "epagri" ? epagriBasePath : basePath;
    const response = await fetch(dataBasePath + relativePath + "?v=" + version, { cache: "force-cache" });
    if (!response.ok) throw new Error("Falha ao carregar a série histórica (HTTP " + response.status + ").");
    const compressed = await response.arrayBuffer();
    const stream = new Blob([compressed]).stream().pipeThrough(new DecompressionStream("gzip"));
    const decoded = await new Response(stream).text();
    if (entry && entry.format === "csv-gzip") {
      const lines = decoded.trimEnd().split(/\r?\n/);
      if (lines.length < 2) throw new Error("Arquivo diário BDMEP vazio ou inválido.");
      const header = lines[0].split(";");
      if (header[0] !== "date") throw new Error("Cabeçalho inesperado no arquivo diário BDMEP.");
      const variables = Array.isArray(entry.variables) ? entry.variables : [];
      const indexes = variables.map((variable) => header.indexOf(variable.id));
      if (!variables.length || indexes.some((index) => index < 1)) throw new Error("As variáveis do catálogo não correspondem ao CSV diário.");
      const records = [];
      for (const line of lines.slice(1)) {
        if (!line) continue;
        const cells = line.split(";");
        const milliseconds = Date.parse((cells[0] || "") + "T12:00:00Z");
        if (!Number.isFinite(milliseconds)) continue;
        records.push([Math.floor(milliseconds / 1000), ...indexes.map((index) => {
          const raw = cells[index];
          if (raw === undefined || raw.trim() === "") return null;
          const value = Number(raw);
          return Number.isFinite(value) ? value : null;
        })]);
      }
      return { schema_version: 1, station_id: stationId, variables, records, frequency: "daily" };
    }
    return JSON.parse(decoded);
  }

  async function loadStation(item) {
    const { station, entry, year } = item;
    activeStationId = station.id;
    activeYear = year;
    activeSeries = null;
    variableSelect.disabled = true;
    variableSelect.innerHTML = '<option value="">Carregando variáveis…</option>';
    const daily = entry.frequency === "daily";
    const epagri = station.network === "epagri";
    const first = entry.first_date || entry.first_utc || "—";
    const last = entry.last_date || entry.last_utc || "—";
    const codeLabel = epagri ? "Código Epagri/Ciram: " : "Código INMET: ";
    const codeValue = epagri ? (station.code || station.id) : station.id;
    const resolutionLabel = daily ? "diária (sem horário)" : (epagri ? (entry.time_label || "horária; fuso não indicado pela fonte") : "horária (UTC)");
    stationInfo.innerHTML = "<strong>" + escapeHtml(entry.name || station.name) + "</strong><br>" + codeLabel +
      escapeHtml(codeValue) + "<br>Período com observações: " + escapeHtml(first) + " a " +
      escapeHtml(last) + "<br>Resolução: " + resolutionLabel +
      (entry.status || station.status ? "<br>Situação: " + escapeHtml(entry.status || station.status) : "") +
      (entry.source ? "<br>Fonte: " + escapeHtml(entry.source) : "");
    setEmptyChart("Carregando as observações da estação…");
    setStatus("Carregando a série de " + (entry.name || station.name) + "…");

    try {
      const document = await fetchCompressedJson(entry.file, entry, station.id);
      if (document.schema_version !== 1 || document.station_id !== station.id || !Array.isArray(document.records)) {
        throw new Error("A série recebida não corresponde ao catálogo desta estação.");
      }
      if (activeStationId !== station.id || activeYear !== year) return;
      activeSeries = { document, entry, station, year };
      const variables = Array.isArray(document.variables) ? document.variables : [];
      variableSelect.innerHTML = variables.map((variable) =>
        '<option value="' + escapeHtml(variable.id) + '">' +
        escapeHtml(variable.label + (variable.unit ? " (" + variable.unit + ")" : "")) + "</option>"
      ).join("");
      variableSelect.disabled = variables.length === 0;
      const preferred = variables.find((variable) => variable.id === "precipitation_mm") ||
        variables.find((variable) => variable.id === "air_temperature_mean_compensated_c") ||
        variables.find((variable) => variable.id === "air_temperature_c") || variables[0];
      if (preferred) variableSelect.value = preferred.id;
      renderSeries();
    } catch (error) {
      if (activeStationId !== station.id || activeYear !== year) return;
      activeSeries = null;
      setEmptyChart("Não foi possível carregar esta série.");
      setStatus("Erro ao abrir " + (entry.name || station.name) + ": " + error.message);
    }
  }

  function dateLabel(seconds, frequency, entry) {
    const date = new Date(seconds * 1000);
    const timeZone = entry && entry.timezone ? entry.timezone : "UTC";
    if (frequency === "daily") return date.toLocaleDateString("pt-BR", { timeZone: "UTC" });
    return date.toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short", timeZone });
  }

  function renderSeries() {
    if (!activeSeries || !dateInput.value) return;
    const document = activeSeries.document;
    const variableIndex = document.variables.findIndex((variable) => variable.id === variableSelect.value);
    if (variableIndex < 0) {
      setEmptyChart("Esta estação não possui a variável selecionada.");
      return;
    }
    const variable = document.variables[variableIndex];
    const rows = document.records.filter((row) =>
      Array.isArray(row) &&
      new Date(Number(row[0]) * 1000).toISOString().slice(0, 10) === dateInput.value &&
      Number.isFinite(row[variableIndex + 1])
    ).map((row) => ({ time: Number(row[0]), value: Number(row[variableIndex + 1]) }));

    if (!rows.length) {
      setEmptyChart("Não há valores válidos dessa variável nesta data. Isso pode representar falha de observação ou ausência de medição.");
      const noValueTimeLabel = activeSeries.entry.frequency === "daily" ? " (data diária, sem horário)." : " (" + (activeSeries.entry.time_label || (activeSeries.entry.storage === "epagri" ? "hora do CSV; fuso não informado" : "UTC")) + ").";
      setStatus((activeSeries.entry.name || activeSeries.station.name) + " · " + variable.label + " · sem valores válidos em " + dateInput.value + noValueTimeLabel);
      return;
    }

    drawChart(rows, variable);
    drawTable(rows, variable);
    const values = rows.map((row) => row.value);
    const min = Math.min(...values);
    const max = Math.max(...values);
    const mean = values.reduce((sum, value) => sum + value, 0) / values.length;
    summary.hidden = false;
    if (activeSeries.entry.frequency === "daily") {
      summary.innerHTML = "<span><b>" + values[0].toLocaleString("pt-BR", { maximumFractionDigits: 3 }) + " " + escapeHtml(variable.unit) + "</b> valor diário observado</span>";
    } else {
      summary.innerHTML = [
        "<span><b>" + values.length.toLocaleString("pt-BR") + "</b> observações</span>",
        "<span><b>" + min.toLocaleString("pt-BR", { maximumFractionDigits: 2 }) + " " + escapeHtml(variable.unit) + "</b> mínimo</span>",
        "<span><b>" + max.toLocaleString("pt-BR", { maximumFractionDigits: 2 }) + " " + escapeHtml(variable.unit) + "</b> máximo</span>",
        "<span><b>" + mean.toLocaleString("pt-BR", { maximumFractionDigits: 2 }) + " " + escapeHtml(variable.unit) + "</b> média</span>"
      ].join("");
    }
    const timeLabel = activeSeries.entry.frequency === "daily" ? " (data diária, sem horário)" : " (" + (activeSeries.entry.time_label || (activeSeries.entry.storage === "epagri" ? "hora do CSV; fuso não informado" : "UTC")) + ")";
    setStatus((activeSeries.entry.name || activeSeries.station.name) + " · " + variable.label +
      " · " + rows.length.toLocaleString("pt-BR") + " observação(ões) em " + dateInput.value + timeLabel + ".");
  }

  function drawChart(points, variable) {
    chart.hidden = false;
    chartEmpty.hidden = true;
    const width = 1000, height = 340, left = 76, right = 24, top = 22, bottom = 54;
    const plotWidth = width - left - right;
    const plotHeight = height - top - bottom;
    const values = points.map((point) => point.value);
    let min = Math.min(...values), max = Math.max(...values);
    if (min === max) {
      const padding = Math.abs(min || 1) * 0.08;
      min -= padding;
      max += padding;
    }
    const x = (index) => left + (points.length === 1 ? plotWidth / 2 : index * plotWidth / (points.length - 1));
    const y = (value) => top + (max - value) * plotHeight / (max - min);
    let svg = "";
    for (let i = 0; i <= 4; i++) {
      const value = max - (max - min) * i / 4;
      const py = top + plotHeight * i / 4;
      svg += '<line class="gridline" x1="' + left + '" y1="' + py + '" x2="' + (width - right) + '" y2="' + py + '"></line>' +
        '<text class="axislabel" x="' + (left - 10) + '" y="' + (py + 4) + '" text-anchor="end">' +
        escapeHtml(value.toLocaleString("pt-BR", { maximumFractionDigits: 2 })) + "</text>";
    }
    const line = points.map((point, index) =>
      (index ? "L" : "M") + x(index).toFixed(1) + " " + y(point.value).toFixed(1)
    ).join(" ");
    svg += '<path class="seriesline" d="' + line + '"></path>';
    if (points.length <= 120) {
      points.forEach((point, index) => {
        svg += '<circle class="seriesdot" cx="' + x(index) + '" cy="' + y(point.value) + '" r="3"><title>' +
          escapeHtml(dateLabel(point.time, activeSeries && activeSeries.entry.frequency, activeSeries && activeSeries.entry) + ": " + point.value + " " + variable.unit) + "</title></circle>";
      });
    }
    const tickCount = Math.min(5, points.length);
    for (let i = 0; i < tickCount; i++) {
      const index = tickCount === 1 ? 0 : Math.round(i * (points.length - 1) / (tickCount - 1));
      const daily = activeSeries && activeSeries.entry.frequency === "daily";
      const label = daily
        ? new Date(points[index].time * 1000).toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit", year: "2-digit", timeZone: "UTC" })
        : new Date(points[index].time * 1000).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", timeZone: (activeSeries && activeSeries.entry.timezone) || "UTC" });
      svg += '<text class="axislabel" x="' + x(index) + '" y="' + (height - 18) + '" text-anchor="middle">' +
        escapeHtml(label) + "</text>";
    }
    svg += '<text class="axislabel" x="' + left + '" y="14">' +
      escapeHtml(variable.label + " (" + variable.unit + ")") + "</text>";
    chart.innerHTML = svg;
  }

  function drawTable(points, variable) {
    tableBody.innerHTML = "";
    const latest = points.slice(-150).reverse();
    tableEmpty.hidden = latest.length > 0;
    for (const point of latest) {
      const row = document.createElement("tr");
      row.innerHTML = "<td>" + escapeHtml(dateLabel(point.time, activeSeries && activeSeries.entry.frequency, activeSeries && activeSeries.entry)) + "</td><td><b>" +
        escapeHtml(point.value.toLocaleString("pt-BR", { maximumFractionDigits: 3 })) +
        "</b></td><td>" + escapeHtml(variable.label + " (" + variable.unit + ")") + "</td>";
      tableBody.appendChild(row);
    }
    if (points.length > latest.length) {
      const row = document.createElement("tr");
      row.innerHTML = '<td colspan="3" class="muted">Exibindo as 150 observações mais recentes de ' +
        points.length.toLocaleString("pt-BR") + " registros.</td>";
      tableBody.appendChild(row);
    }
  }

  function setLatestDate() {
    let latest = "";
    for (const station of manifest.stations) {
      for (const item of Object.values(station.years || {})) {
        const day = String(item.last_date || item.last_utc || "").slice(0, 10);
        if (day && day > latest) latest = day;
      }
    }
    if (latest) dateInput.value = latest;
  }

  async function initialize() {
    if (window.L) {
      map = L.map("history-map", { scrollWheelZoom: false }).setView([-26.98, -49.45], 9);
      L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 18,
        attribution: "© OpenStreetMap contributors"
      }).addTo(map);
      markers = L.layerGroup().addTo(map);
    } else {
      $("history-map").hidden = true;
      $("history-map-fallback").hidden = false;
    }

    try {
      const response = await fetch(basePath + "manifest.json?v=" + Date.now(), { cache: "no-store" });
      if (!response.ok) throw new Error("HTTP " + response.status);
      manifest = await response.json();
      if (manifest.schema_version !== 1 || !Array.isArray(manifest.stations) || !manifest.stations.length) {
        throw new Error("A base histórica ainda não contém estações processadas.");
      }
      window.dispatchEvent(new CustomEvent("vale1km:historical-manifest", { detail: manifest }));
      setLatestDate();
      dateInput.disabled = false;
      dateInput.addEventListener("change", () => {
        renderMap();
        const remains = availableEntries(dateInput.value).some((item) =>
          item.station.id === activeStationId && item.year === activeYear
        );
        if (!remains) clearSelection("Nenhum registro da estação selecionada nesta data. Escolha outro marcador.");
        else renderSeries();
      });
      variableSelect.addEventListener("change", renderSeries);
      renderMap();
      setEmptyChart("Selecione uma estação no mapa para visualizar as observações disponíveis.");
    } catch (error) {
      dateInput.disabled = true;
      setStatus("A base histórica ainda não foi preenchida (" + error.message + "). A importação inicial pode ser iniciada no GitHub Actions.");
      $("hist-chart-empty").innerHTML =
        'Aguardando a primeira coleta. <a href="https://github.com/adonaiiL/vale1km/actions/workflows/atualizar-historico-inmet.yml" target="_blank" rel="noopener">Abrir workflow de coleta no GitHub</a>.';
      clearSelection("A primeira coleta histórica ainda não foi executada.");
    }
  }

  initialize();
})();
