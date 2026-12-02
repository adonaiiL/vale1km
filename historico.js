(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const fileInput = $("hist-file");
  const stationSelect = $("hist-station");
  const variableSelect = $("hist-variable");
  const aggregationSelect = $("hist-aggregation");
  const startInput = $("hist-start");
  const endInput = $("hist-end");
  const applyButton = $("hist-apply");
  const status = $("hist-status");
  const summary = $("hist-summary");
  const chart = $("hist-chart");
  const chartEmpty = $("hist-chart-empty");
  const tableBody = $("hist-rows");
  const tableEmpty = $("hist-table-empty");
  const exportButton = $("hist-export");
  const clearButton = $("hist-clear");
  const yearSelect = $("hist-year");
  const yearDownload = $("hist-year-download");
  let stations = [];
  let activeRows = [];
  let plottedRows = [];
  let activeVariable = "";
  let activeStation = null;

  const normalize = (value) => String(value || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toUpperCase().trim();
  const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;" }[c]));
  const setStatus = (message) => { status.textContent = message; };
  const pad = (value) => String(value).padStart(2, "0");

  function splitCsvLine(line, delimiter) {
    const cells = [];
    let cell = "";
    let quoted = false;
    for (let i = 0; i < line.length; i++) {
      const char = line[i];
      if (char === '"') {
        if (quoted && line[i + 1] === '"') { cell += '"'; i++; }
        else quoted = !quoted;
      } else if (char === delimiter && !quoted) {
        cells.push(cell.trim());
        cell = "";
      } else {
        cell += char;
      }
    }
    cells.push(cell.trim());
    return cells.map((item) => item.replace(/^\uFEFF/, ""));
  }

  function parseDate(value) {
    const raw = String(value || "").trim();
    let match = raw.match(/^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$/);
    if (match) return { year:+match[1], month:+match[2], day:+match[3] };
    match = raw.match(/^(\d{1,2})[/. -](\d{1,2})[/. -](\d{4})$/);
    if (match) return { year:+match[3], month:+match[2], day:+match[1] };
    return null;
  }

  function parseClock(value) {
    const raw = String(value || "").trim().replace(/UTC/ig, "").trim();
    if (!raw) return null;
    let match = raw.match(/^(\d{1,2}):(\d{2})/);
    if (match) return { hour:+match[1], minute:+match[2] };
    match = raw.match(/^(\d{3,4})$/);
    if (match) {
      const padded = match[1].padStart(4, "0");
      return { hour:+padded.slice(0, 2), minute:+padded.slice(2, 4) };
    }
    match = raw.match(/^(\d{1,2})$/);
    if (match) return { hour:+match[1], minute:0 };
    return null;
  }

  function parseNumber(value) {
    let raw = String(value ?? "").trim();
    if (!raw || raw === "-9999" || raw === "-9999.0" || raw === "-9999,0" || /^NA$/i.test(raw)) return null;
    raw = raw.replace(/\s/g, "");
    if (raw.includes(",") && raw.includes(".")) raw = raw.replace(/\./g, "").replace(",", ".");
    else if (raw.includes(",")) raw = raw.replace(",", ".");
    const number = Number(raw);
    return Number.isFinite(number) ? number : null;
  }

  function decodeBytes(bytes) {
    try { return new TextDecoder("windows-1252").decode(bytes); }
    catch (_) { return new TextDecoder("utf-8").decode(bytes); }
  }

  function parseStationCsv(text, fileName) {
    const lines = text.replace(/^\uFEFF/, "").split(/\r?\n/);
    let headerIndex = -1;
    let delimiter = ";";
    let headers = [];
    for (let i = 0; i < Math.min(lines.length, 40); i++) {
      const semi = (lines[i].match(/;/g) || []).length;
      const comma = (lines[i].match(/,/g) || []).length;
      const candidateDelimiter = semi >= comma ? ";" : ",";
      const cells = splitCsvLine(lines[i], candidateDelimiter);
      if (cells.some((cell) => normalize(cell).startsWith("DATA")) && cells.length > 1) {
        headerIndex = i;
        delimiter = candidateDelimiter;
        headers = cells;
        break;
      }
    }
    if (headerIndex < 0) throw new Error("Não encontrei uma linha de cabeçalho com a coluna Data.");
    const normalizedHeaders = headers.map(normalize);
    const dateIndex = normalizedHeaders.findIndex((name) => name.startsWith("DATA"));
    const timeIndex = normalizedHeaders.findIndex((name) => name.includes("HORA"));
    if (dateIndex < 0) throw new Error("CSV sem coluna de data reconhecível.");
    const isUtc = timeIndex >= 0 && normalizedHeaders[timeIndex].includes("UTC");
    const metadata = {};
    for (let i = 0; i < headerIndex; i++) {
      const match = lines[i].match(/^\s*([^:;]+?)\s*[:;]\s*(.*?)\s*$/);
      if (match) metadata[normalize(match[1])] = match[2].trim();
    }
    const name = metadata.ESTACAO || metadata.NOME || fileName.replace(/\.[^.]+$/, "");
    const code = metadata["CODIGO (WMO)"] || metadata.CODIGO || metadata.ID_ESTACAO || "";
    const valuesHeaders = headers.filter((_, index) => index !== dateIndex && index !== timeIndex);
    const records = [];
    for (let i = headerIndex + 1; i < lines.length; i++) {
      if (!lines[i].trim()) continue;
      const cells = splitCsvLine(lines[i], delimiter);
      const date = parseDate(cells[dateIndex]);
      if (!date || date.month < 1 || date.month > 12 || date.day < 1 || date.day > 31) continue;
      const clock = timeIndex >= 0 ? parseClock(cells[timeIndex]) : null;
      let timestamp;
      if (clock && isUtc) timestamp = Date.UTC(date.year, date.month - 1, date.day, clock.hour, clock.minute);
      else if (clock) timestamp = new Date(date.year, date.month - 1, date.day, clock.hour, clock.minute).getTime();
      else timestamp = new Date(date.year, date.month - 1, date.day, 12, 0, 0).getTime();
      if (!Number.isFinite(timestamp)) continue;
      const values = {};
      for (let j = 0; j < headers.length; j++) {
        if (j === dateIndex || j === timeIndex) continue;
        const number = parseNumber(cells[j]);
        if (number !== null) values[headers[j]] = number;
      }
      if (Object.keys(values).length) records.push({ time:timestamp, values });
    }
    if (!records.length) throw new Error("O arquivo não contém observações numéricas com datas válidas.");
    records.sort((a, b) => a.time - b.time);
    return {
      key: code || name,
      name,
      code,
      fileName,
      isUtc,
      resolution: timeIndex >= 0 ? "horária" : "diária",
      records,
      variables: [...new Set(records.flatMap((row) => Object.keys(row.values)))]
    };
  }

  function mergeStations(items) {
    const merged = new Map();
    for (const item of items) {
      const key = item.key || item.name;
      if (!merged.has(key)) merged.set(key, { ...item, records:[], variables:[] });
      const target = merged.get(key);
      const wasEmpty = target.records.length === 0;
      target.records.push(...item.records);
      target.variables = [...new Set([...target.variables, ...item.variables])];
      target.isUtc = target.isUtc || item.isUtc;
      if (wasEmpty) target.resolution = item.resolution;
    }
    return [...merged.values()].map((item) => {
      const unique = new Map();
      for (const row of item.records) {
        const existing = unique.get(row.time) || { time:row.time, values:{} };
        Object.assign(existing.values, row.values);
        unique.set(row.time, existing);
      }
      item.records = [...unique.values()].sort((a, b) => a.time - b.time);
      return item;
    });
  }

  async function loadFile(file) {
    if (!file) return;
    setStatus("Lendo arquivo local…");
    fileInput.disabled = true;
    try {
      const parsed = [];
      if (/\.zip$/i.test(file.name)) {
        if (!window.JSZip) throw new Error("A biblioteca de leitura ZIP não carregou. Atualize a página ou selecione o CSV extraído.");
        const zip = await window.JSZip.loadAsync(file);
        const entries = Object.values(zip.files).filter((entry) => !entry.dir && /\.csv$/i.test(entry.name));
        if (!entries.length) throw new Error("O ZIP não contém arquivos CSV.");
        const candidates = entries.filter((entry) => /_SC_/i.test(entry.name));
        const chosen = candidates.length ? candidates : entries;
        let processed = 0;
        for (const entry of chosen) {
          processed++;
          setStatus("Lendo " + processed + " de " + chosen.length + " arquivos CSV do ZIP…");
          try {
            const bytes = await entry.async("uint8array");
            const item = parseStationCsv(decodeBytes(bytes), entry.name.split("/").pop());
            const uf = normalize(item.fileName + " " + (item.name || ""));
            if (candidates.length && !/_SC_/i.test(item.fileName) && !uf.includes("SC")) continue;
            parsed.push(item);
          } catch (error) {
            if (!candidates.length && parsed.length === 0 && processed === chosen.length) throw error;
          }
        }
      } else {
        const bytes = new Uint8Array(await file.arrayBuffer());
        parsed.push(parseStationCsv(decodeBytes(bytes), file.name));
      }
      stations = mergeStations(parsed);
      stations = stations.filter((item) => item.records.length);
      if (!stations.length) throw new Error("Não encontrei séries válidas. Confira se o arquivo é um CSV de observações.");
      stationSelect.innerHTML = stations.map((station, index) =>
        '<option value="' + index + '">' + escapeHtml((station.code ? station.code + " · " : "") + station.name + " (" + station.records.length.toLocaleString("pt-BR") + " registros)") + "</option>"
      ).join("");
      stationSelect.disabled = false;
      aggregationSelect.disabled = false;
      activeStation = stations[0];
      configureStation();
      const total = stations.reduce((sum, item) => sum + item.records.length, 0);
      const first = Math.min(...stations.map((item) => item.records[0].time));
      const last = Math.max(...stations.map((item) => item.records[item.records.length - 1].time));
      setStatus(stations.length + " estação(ões) identificada(s), " + total.toLocaleString("pt-BR") +
        " observações. Período carregado: " + dateLabel(first) + " a " + dateLabel(last) +
        ". O arquivo foi processado localmente no navegador.");
    } catch (error) {
      stations = [];
      activeRows = [];
      resetResults();
      setStatus("Não foi possível ler o arquivo: " + error.message);
    } finally {
      fileInput.disabled = false;
    }
  }

  function toInputDate(timestamp) {
    const date = new Date(timestamp);
    return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate()) +
      "T" + pad(date.getHours()) + ":" + pad(date.getMinutes());
  }

  function dateLabel(timestamp) {
    const date = new Date(timestamp);
    return activeStation && activeStation.resolution === "diária"
      ? date.toLocaleDateString("pt-BR")
      : date.toLocaleString("pt-BR", { dateStyle:"short", timeStyle:"short" });
  }

  function configureStation() {
    const index = Number(stationSelect.value || 0);
    activeStation = stations[index];
    if (!activeStation) return;
    activeRows = activeStation.records;
    const variables = activeStation.variables.filter((variable) =>
      activeRows.some((row) => Number.isFinite(row.values[variable]))
    );
    variableSelect.innerHTML = variables.map((variable) =>
      '<option value="' + escapeHtml(variable) + '">' + escapeHtml(variable) + "</option>"
    ).join("");
    variableSelect.disabled = variables.length === 0;
    activeVariable = variables[0] || "";
    const preferred = variables.find((name) => /PRECIP|CHUVA/i.test(normalize(name))) ||
      variables.find((name) => /TEMPERATURA.*AR|BULBO SECO/i.test(normalize(name))) || variables[0];
    if (preferred) { variableSelect.value = preferred; activeVariable = preferred; }
    const first = activeRows[0].time;
    const last = activeRows[activeRows.length - 1].time;
    let firstInput = first, lastInput = last;
    const isDaily = activeStation.resolution === "diária";
    if (isDaily) {
      const firstDate = new Date(first); firstDate.setHours(0, 0, 0, 0); firstInput = firstDate.getTime();
      const lastDate = new Date(last); lastDate.setHours(23, 59, 0, 0); lastInput = lastDate.getTime();
    }
    startInput.value = toInputDate(firstInput);
    endInput.value = toInputDate(lastInput);
    const quickButtons = [...document.querySelectorAll(".history-quick button")];
    quickButtons.forEach((button) => { button.hidden = isDaily && Number(button.dataset.range) <= 24; });
    if (aggregationSelect.options && aggregationSelect.options.length) {
      aggregationSelect.options[0].textContent = isDaily ? "Original (diária)" : "Horária / original";
    }
    startInput.disabled = false;
    endInput.disabled = false;
    applyButton.disabled = false;
    exportButton.disabled = false;
    document.querySelectorAll(".history-quick button").forEach((button) => { button.disabled = false; });
    render();
  }

  function selectedRange() {
    const from = startInput.value ? new Date(startInput.value).getTime() : -Infinity;
    const to = endInput.value ? new Date(endInput.value).getTime() : Infinity;
    return { from, to };
  }

  function aggregateRows(rows, variable, mode) {
    const picked = rows.filter((row) => Number.isFinite(row.values[variable]));
    if (mode === "hour") return picked.map((row) => ({ time:row.time, value:row.values[variable] }));
    const grouped = new Map();
    for (const row of picked) {
      const date = new Date(row.time);
      let start = new Date(date.getFullYear(), date.getMonth(), date.getDate());
      if (mode === "week") {
        const weekday = (start.getDay() + 6) % 7;
        start.setDate(start.getDate() - weekday);
      }
      const key = start.getTime();
      if (!grouped.has(key)) grouped.set(key, []);
      grouped.get(key).push(row.values[variable]);
    }
    const label = normalize(variable);
    const method = /PRECIP|CHUVA/.test(label) ? "sum" : /\b(MAX|MAXIMA|MAXIMO)\b/.test(label) ? "max" : /\b(MIN|MINIMA|MINIMO)\b/.test(label) ? "min" : "mean";
    return [...grouped.entries()].sort((a, b) => a[0] - b[0]).map(([time, values]) => {
      const value = method === "sum" ? values.reduce((a, b) => a + b, 0) :
        method === "max" ? Math.max(...values) :
        method === "min" ? Math.min(...values) :
        values.reduce((a, b) => a + b, 0) / values.length;
      return { time, value };
    });
  }

  function render() {
    if (!activeStation || !activeVariable) return;
    const range = selectedRange();
    if (Number.isNaN(range.from) || Number.isNaN(range.to) || range.from > range.to) {
      setStatus("Intervalo inválido: confira a data e hora inicial e final.");
      return;
    }
    const filtered = activeRows.filter((row) => row.time >= range.from && row.time <= range.to);
    plottedRows = aggregateRows(filtered, activeVariable, aggregationSelect.value);
    drawChart(plottedRows);
    drawTable(plottedRows);
    const values = plottedRows.map((row) => row.value).filter(Number.isFinite);
    const min = values.length ? Math.min(...values) : null;
    const max = values.length ? Math.max(...values) : null;
    const mean = values.length ? values.reduce((a, b) => a + b, 0) / values.length : null;
    const unitMatch = activeVariable.match(/\(([^)]+)\)\s*$/);
    const unit = unitMatch ? unitMatch[1] : "";
    summary.hidden = !values.length;
    summary.innerHTML = values.length ? [
      '<span><b>' + values.length.toLocaleString("pt-BR") + '</b> pontos exibidos</span>',
      '<span><b>' + min.toLocaleString("pt-BR", { maximumFractionDigits:2 }) + (unit ? " " + escapeHtml(unit) : "") + '</b> mínimo</span>',
      '<span><b>' + max.toLocaleString("pt-BR", { maximumFractionDigits:2 }) + (unit ? " " + escapeHtml(unit) : "") + '</b> máximo</span>',
      '<span><b>' + mean.toLocaleString("pt-BR", { maximumFractionDigits:2 }) + (unit ? " " + escapeHtml(unit) : "") + '</b> média dos pontos</span>'
    ].join("") : "";
    setStatus(values.length
      ? activeStation.name + (activeStation.code ? " · " + activeStation.code : "") + " · " +
        activeStation.resolution + " · " + activeVariable + " · " + values.length.toLocaleString("pt-BR") +
        " ponto(s), de " + dateLabel(plottedRows[0].time) + " a " + dateLabel(plottedRows[plottedRows.length - 1].time) + "."
      : "Nenhuma observação válida dessa variável no intervalo selecionado. Isso pode indicar ausência de dados, falhas ou período fora da cobertura.");
    exportButton.disabled = !values.length;
  }

  function drawChart(points) {
    if (!points.length) {
      chart.hidden = true;
      chartEmpty.hidden = false;
      chartEmpty.textContent = "Não há observações válidas para este período e variável.";
      return;
    }
    chart.hidden = false;
    chartEmpty.hidden = true;
    const width = 1000, height = 340, left = 72, right = 24, top = 22, bottom = 54;
    const plotWidth = width - left - right, plotHeight = height - top - bottom;
    const values = points.map((point) => point.value);
    let min = Math.min(...values), max = Math.max(...values);
    if (min === max) { const padValue = Math.abs(min || 1) * .08; min -= padValue; max += padValue; }
    const x = (index) => left + (points.length === 1 ? plotWidth / 2 : index * plotWidth / (points.length - 1));
    const y = (value) => top + (max - value) * plotHeight / (max - min);
    let svg = "";
    for (let i = 0; i <= 4; i++) {
      const value = max - (max - min) * i / 4;
      const py = top + plotHeight * i / 4;
      svg += '<line class="gridline" x1="' + left + '" y1="' + py + '" x2="' + (width - right) + '" y2="' + py + '"></line>' +
        '<text class="axislabel" x="' + (left - 10) + '" y="' + (py + 4) + '" text-anchor="end">' + escapeHtml(value.toLocaleString("pt-BR", { maximumFractionDigits:2 })) + "</text>";
    }
    const path = points.map((point, index) => (index ? "L" : "M") + x(index).toFixed(1) + " " + y(point.value).toFixed(1)).join(" ");
    svg += '<path class="seriesline" d="' + path + '"></path>';
    if (points.length <= 120) {
      points.forEach((point, index) => {
        svg += '<circle class="seriesdot" cx="' + x(index) + '" cy="' + y(point.value) + '" r="3"><title>' +
          escapeHtml(dateLabel(point.time) + ": " + point.value) + "</title></circle>";
      });
    }
    const ticks = Math.min(5, points.length);
    for (let i = 0; i < ticks; i++) {
      const index = ticks === 1 ? 0 : Math.round(i * (points.length - 1) / (ticks - 1));
      const tickDate = new Date(points[index].time);
      const tickLabel = aggregationSelect.value === "hour" && activeStation.resolution !== "diária"
        ? tickDate.toLocaleString("pt-BR", { dateStyle:"short", timeStyle:"short" })
        : tickDate.toLocaleDateString("pt-BR");
      svg += '<text class="axislabel" x="' + x(index) + '" y="' + (height - 18) + '" text-anchor="middle">' +
        escapeHtml(tickLabel) + "</text>";
    }
    const unitMatch = activeVariable.match(/\(([^)]+)\)\s*$/);
    svg += '<text class="axislabel" x="' + left + '" y="14">' + escapeHtml(activeVariable + (unitMatch ? "" : "")) + "</text>";
    chart.innerHTML = svg;
  }

  function drawTable(points) {
    tableBody.innerHTML = "";
    const latest = points.slice(-150).reverse();
    tableEmpty.hidden = latest.length > 0;
    for (const point of latest) {
      const row = document.createElement("tr");
      const unit = (activeVariable.match(/\(([^)]+)\)\s*$/) || [,""])[1];
      row.innerHTML = "<td>" + escapeHtml(dateLabel(point.time)) + "</td><td><b>" +
        escapeHtml(point.value.toLocaleString("pt-BR", { maximumFractionDigits:3 })) + "</b></td><td>" +
        escapeHtml(unit || activeVariable) + "</td>";
      tableBody.appendChild(row);
    }
    if (points.length > latest.length) {
      const row = document.createElement("tr");
      row.innerHTML = '<td colspan="3" class="muted">Exibindo os 150 registros mais recentes de ' + points.length.toLocaleString("pt-BR") + " pontos. A exportação inclui a série filtrada completa.</td>";
      tableBody.appendChild(row);
    }
  }

  function resetResults() {
    summary.hidden = true;
    chart.hidden = true;
    chartEmpty.hidden = false;
    chartEmpty.textContent = "O gráfico aparecerá depois que uma série válida for carregada.";
    tableBody.innerHTML = "";
    tableEmpty.hidden = false;
    exportButton.disabled = true;
    stationSelect.disabled = true;
    variableSelect.disabled = true;
    aggregationSelect.disabled = true;
    [startInput, endInput, applyButton].forEach((element) => { element.disabled = true; });
    document.querySelectorAll(".history-quick button").forEach((button) => { button.disabled = true; });
  }

  function quickRange(hours) {
    if (!activeRows.length) return;
    const last = activeRows[activeRows.length - 1].time;
    const daily = activeStation && activeStation.resolution === "diária";
    const first = hours === "all" ? activeRows[0].time : last - Number(hours) * (daily ? 86400000 : 3600000);
    let firstValue = Math.max(first, activeRows[0].time), lastValue = last;
    if (daily) {
      const firstDate = new Date(firstValue); firstDate.setHours(0, 0, 0, 0); firstValue = firstDate.getTime();
      const lastDate = new Date(lastValue); lastDate.setHours(23, 59, 0, 0); lastValue = lastDate.getTime();
    }
    startInput.value = toInputDate(firstValue);
    endInput.value = toInputDate(lastValue);
    render();
  }

  function exportCsv() {
    if (!plottedRows.length || !activeVariable) return;
    const lines = ["data_hora;valor;variavel;estacao"];
    for (const row of plottedRows) {
      const date = new Date(row.time).toISOString();
      const value = String(row.value).replace(".", ",");
      lines.push([date, value, activeVariable.replace(/;/g, ","), activeStation.name.replace(/;/g, ",")].join(";"));
    }
    const blob = new Blob(["\uFEFF" + lines.join("\r\n")], { type:"text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "vale1km-serie-historica.csv";
    anchor.click();
    URL.revokeObjectURL(url);
  }

  fileInput.addEventListener("change", () => loadFile(fileInput.files && fileInput.files[0]));
  stationSelect.addEventListener("change", configureStation);
  variableSelect.addEventListener("change", () => { activeVariable = variableSelect.value; render(); });
  aggregationSelect.addEventListener("change", render);
  applyButton.addEventListener("click", render);
  document.querySelectorAll(".history-quick button").forEach((button) => {
    button.addEventListener("click", () => quickRange(button.dataset.range));
  });
  exportButton.addEventListener("click", exportCsv);
  function updateYearDownload() {
    if (yearSelect && yearDownload) yearDownload.href = "https://portal.inmet.gov.br/uploads/dadoshistoricos/" + yearSelect.value + ".zip";
  }
  if (yearSelect) yearSelect.addEventListener("change", updateYearDownload);
  updateYearDownload();

  clearButton.addEventListener("click", () => {
    fileInput.value = "";
    stations = [];
    activeRows = [];
    plottedRows = [];
    activeStation = null;
    activeVariable = "";
    stationSelect.innerHTML = '<option value="">Carregue um arquivo para listar as estações</option>';
    variableSelect.innerHTML = '<option value="">Aguardando dados</option>';
    resetResults();
    setStatus("Arquivo removido da memória desta página. Nenhum dado foi enviado ao servidor.");
  });
  resetResults();
})();