'use strict';
(() => {
  const $ = (selector) => document.querySelector(selector);
  const state = {
    manifest: null,
    signature: '',
    version: Date.now(),
    tab: 'mapa',
    product: 'rf',
    point: 'A',
    timeIndex: 0,
    currentFile: null,
    currentUrl: null,
    grade: null,
    gradeNome: '',
    gradeError: null,
    loading: false,
    lastChecked: null,
    pick: null,
    showingPoint: false,
    runBase: '',
    archives: [],
    eventLive: false,
    eventCheck: 0,
    eventErro: null,
    pointWatch: null,
  };

  const PRODUCT_DEFAULTS = [
    ['rf', 'Refletividade'], ['ws', 'Ventos'], ['gust', 'Rajada máxima'], ['t2', 'Temperatura'],
    ['rh', 'Umidade'], ['pr', 'Precipitação acumulada'], ['pr1', 'Precipitação 1h'],
    ['td', 'Ponto de orvalho'], ['fr', 'Geada'],
    ['ml', 'MLCAPE'], ['mu', 'MUCAPE'], ['mc', 'MLCIN'], ['uc', 'MUCIN'],
    ['sr1', 'SRH 0–1 km'], ['sr3', 'SRH 0–3 km'],
    ['sc', 'SCP fixo'], ['brnsh', 'BRN shear'], ['vo', 'Vorticidade'], ['wu', 'Corrente ascendente'], ['wd', 'Corrente descendente'],
    ['wm', 'W vertical média'], ['gr', 'Graupel integrado'], ['hail', 'Granizo estimado'], ['sn', 'Neve'],
    ['sh', 'Cisalhamento'], ['hd', 'Hodomapa'],
  ];
  const POINT_DEFAULTS = { A: 'Adonai', F: 'Fabrício', K: 'Kelvin', Ko: 'Komprão' };
  const GROUPS = [
    ['Convecção', ['rf', 'ml', 'mu', 'mc', 'uc', 'sc', 'brnsh', 'wu', 'wd', 'wm', 'gr', 'hail']],
    ['Cinemática', ['sr1', 'sr3', 'sh', 'hd', 'vo']],
    ['Superfície', ['t2', 'td', 'rh', 'ws', 'gust', 'fr']],
    ['Precipitação', ['pr', 'pr1', 'sn']],
  ];
  const MAPA_FALLBACK = {
    w: 2295, h: 1904, ax: [20, 196, 1985, 1521.08],
    ext: [-49.560245, -48.689875, -27.131733, -26.536598],
  };
  const POLL_MS = 60_000;
  const PROGRESS_MS = 90_000;

  const esc = (value) => String(value ?? '');
  const repoName = () => $('#repo').value.trim()
    .replace(/^https:\/\/github\.com\//i, '')
    .replace(/\/$/, '')
    .replace(/\.git$/i, '') || 'adonaiiL/vale1km';
  const repoValido = (repo) => /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(repo);
  const fmtDate = (isoHour) => {
    const date = parseHour(isoHour);
    if (!date) return esc(isoHour);
    return new Intl.DateTimeFormat('pt-BR', { timeZone: 'UTC', day: '2-digit', month: '2-digit' }).format(date);
  };
  const parseHour = (value) => {
    if (typeof value !== 'string' || !value.trim()) return null;
    let normalized = value.trim();
    if (/^\d{4}-\d{2}-\d{2}T\d{2}$/.test(normalized)) normalized += ':00:00Z';
    else if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(normalized)) normalized += ':00Z';
    else if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?$/.test(normalized)) normalized += 'Z';
    const date = new Date(normalized);
    return Number.isNaN(date.getTime()) ? null : date;
  };
  const utcHour = (value) => {
    const date = parseHour(value);
    return date ? String(date.getUTCHours()).padStart(2, '0') : '--';
  };
  const localLabel = (value) => {
    const date = parseHour(value);
    if (!date) return '--';
    return new Intl.DateTimeFormat('pt-BR', {
      timeZone: 'America/Sao_Paulo', day: '2-digit', month: '2-digit',
      hour: '2-digit', minute: '2-digit', hour12: false,
    }).format(date);
  };
  const isoHour = (date) => date.toISOString().slice(0, 13);
  const fileUrl = (name, version = Date.now()) => {
    const clean = String(name || '').split(/[\\/]/).pop();
    if (state.runBase) return state.runBase + encodeURIComponent(clean);
    return `resultados/${encodeURIComponent(clean)}?v=${encodeURIComponent(version)}`;
  };
  const setStatus = (text) => { $('#result-status').textContent = text; };
  const showEmpty = (text) => {
    $('#resultado-img').removeAttribute('src');
    $('#shot').hidden = true;
    $('#empty-state').hidden = false;
    $('#empty-state').textContent = text;
    $('#open-image').hidden = true;
    $('#open-image').removeAttribute('href');
    $('#pin').hidden = true;
    const tag = $('#valor-tag');
    if (tag) tag.hidden = true;
    const valor = $('#ponto-valor');
    if (valor) valor.textContent = '';
    $('#fig').classList.remove('sond');
    state.currentFile = null;
    state.currentUrl = null;
  };
  const currentTime = () => {
    const times = state.manifest?.tempos || [];
    if (!times.length) return null;
    state.timeIndex = Math.max(0, Math.min(state.timeIndex, times.length - 1));
    return times[state.timeIndex];
  };
  const availableProducts = () => {
    const times = state.manifest?.tempos || [];
    const keys = new Set();
    for (const t of times) for (const [k, v] of Object.entries(t.mapas || {})) if (v) keys.add(k);
    const manifestLabels = new Map((state.manifest?.parametros || []).map(p => [p.chave, p.rotulo]));
    const known = PRODUCT_DEFAULTS.filter(([k]) => keys.has(k))
      .map(([k, label]) => [k, manifestLabels.get(k) || label || k]);
    // Produtos futuros declarados no manifesto também aparecem sem exigir nova edição do visualizador.
    const knownKeys = new Set(known.map(([k]) => k));
    const extras = [...keys].filter(k => !knownKeys.has(k)).sort()
      .map(k => [k, manifestLabels.get(k) || k]);
    return [...known, ...extras];
  };
  const soundingPoints = () => {
    const configured = state.manifest?.pontos || {};
    const keys = new Set();
    for (const t of state.manifest?.tempos || []) for (const [k, v] of Object.entries(t.sondagens || {})) if (v) keys.add(k);
    return [...keys].map(k => [k, configured[k]?.nome || POINT_DEFAULTS[k] || k]);
  };
  const renderChips = (container, items, chosen, dataAttribute, callback) => {
    const element = $(container);
    element.replaceChildren();
    for (const [key, label] of items) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = `chip${key === chosen ? ' on' : ''}`;
      button.dataset[dataAttribute] = key;
      button.textContent = label;
      element.appendChild(button);
    }
    element.onclick = (event) => {
      const button = event.target.closest('button');
      if (!button || !button.dataset[dataAttribute]) return;
      callback(button.dataset[dataAttribute]);
    };
  };
  const countProducts = (manifest) => (manifest.tempos || []).reduce((sum, t) =>
    sum + Object.values(t.mapas || {}).filter(Boolean).length + Object.values(t.sondagens || {}).filter(Boolean).length, 0);
  const mapaGeom = () => {
    const g = state.manifest?.geom;
    if (g && g.lon0 != null && g.lon1 != null) {
      return { w: g.W, h: g.H, ax: [g.x0, g.y0, g.w, g.h], ext: [g.lon0, g.lon1, g.lat0, g.lat1] };
    }
    if (state.manifest?.mapa?.ext) return state.manifest.mapa;
    return MAPA_FALLBACK;
  };
  const clickable = () => state.tab === 'mapa' && !state.showingPoint;

  const LEITURA = {
    rf: [['rf', 'Refletividade', 'dBZ', 0]],
    ws: [['ws', 'Vento instantâneo 10 m', 'kt', 0]],
    gust: [['gust', 'Vento máximo 10 m', 'kt', 0]],
    wu: [['wu', 'Corrente ascendente máxima', 'm/s', 1]],
    wd: [['wd', 'Corrente descendente máxima', 'm/s', 1]],
    wm: [['wm', 'W vertical média', 'm/s', 2]],
    gr: [['gr', 'Graupel integrado', 'kg/m²', 2]],
    hail: [['hail', 'Diâmetro máximo estimado', 'mm', 1]],
    t2: [['t2', 'Temperatura', '°C', 1]],
    rh: [['rh', 'Umidade', '%', 0]],
    pr: [['pr', 'Precipitação', 'mm', 1]],
    td: [['td', 'Ponto de orvalho', '°C', 1]],
    fr: [['fr', 'Tmín', '°C', 1]],
    ml: [['ml', 'MLCAPE', 'J/kg', 0]],
    mu: [['mu', 'MUCAPE', 'J/kg', 0]],
    mc: [['mc', 'MLCIN', 'J/kg', 0]],
    uc: [['uc', 'MUCIN', 'J/kg', 0]],
    sr1: [['sr1', 'SRH 0–1 km', 'm²/s²', 0]],
    sr3: [['sr3', 'SRH 0–3 km', 'm²/s²', 0]],
    pr1: [['pr1', 'Precipitação na última hora', 'mm', 2]],
    sc: [['sc', 'SCP fixo', '', 2]],
    brnsh: [['brnsh', 'BRN shear', 'm²/s²', 1]],
    vo: [['vo', 'Vorticidade', '×10⁻⁵/s', 1]],
    hd: [['hd', 'MUCAPE', 'J/kg', 0]],
    sn: [['neve', 'Neve total', 'cm', 2], ['nev1', 'Última hora', 'cm', 2], ['t2', 'Temperatura', '°C', 1], ['z0', 'Isoterma 0 °C', 'm', 0]],
    sh: [['sh01', '0–1 km', 'kt', 0], ['sh03', '0–3 km', 'kt', 0], ['sh06', '0–6 km', 'kt', 0]],
  };

  function caixaDoPonto() {
    const mapa = mapaGeom();
    const paineis = state.manifest?.paineis?.[state.product];
    if (paineis?.length) {
      const i = Math.max(0, Math.min(state.pick?.panel || 0, paineis.length - 1));
      return { mapa, box: paineis[i] };
    }
    return { mapa, box: mapa.ax };
  }

  function placePin() {
    const pin = $('#pin');
    const tag = $('#valor-tag');
    if (!state.pick || !clickable()) {
      pin.hidden = true;
      if (tag) tag.hidden = true;
      return;
    }
    const { mapa, box } = caixaDoPonto();
    const [lon0, lon1, lat0, lat1] = mapa.ext;
    const [x, y, w, h] = box;
    const fx = (state.pick.lon - lon0) / (lon1 - lon0);
    const fy = (lat1 - state.pick.lat) / (lat1 - lat0);
    if (fx < 0 || fx > 1 || fy < 0 || fy > 1 || !w || !h) {
      pin.hidden = true;
      if (tag) tag.hidden = true;
      return;
    }
    pin.hidden = false;
    pin.style.left = `${((x + fx * w) / mapa.w) * 100}%`;
    pin.style.top = `${((y + fy * h) / mapa.h) * 100}%`;
    if (tag) {
      tag.style.left = pin.style.left;
      tag.style.top = pin.style.top;
    }
  }

  const fmtNum = (value, casas) => {
    if (value == null || !Number.isFinite(Number(value))) return '—';
    return Number(value).toLocaleString('pt-BR', { minimumFractionDigits: casas, maximumFractionDigits: casas });
  };

  function indiceMaisProximo(grade, lat, lon) {
    const la = grade?.lat;
    const lo = grade?.lon;
    if (!Array.isArray(la) || !Array.isArray(lo) || !la.length || la.length !== lo.length) return -1;
    const cos = Math.cos(lat * Math.PI / 180);
    let best = Infinity;
    let bi = -1;
    for (let k = 0; k < la.length; k++) {
      const dy = la[k] - lat;
      const dx = (lo[k] - lon) * cos;
      if (!Number.isFinite(dy) || !Number.isFinite(dx)) continue;
      const d = dy * dy + dx * dx;
      if (d < best) { best = d; bi = k; }
    }
    return bi;
  }

  function linhasDoPonto(grade, indice) {
    const spec = LEITURA[state.product] || [[state.product, state.product, '', 2]];
    return spec.map(([chave, nome, unidade, casas]) => {
      const bruto = grade.c?.[chave]?.[indice];
      const texto = fmtNum(bruto, casas);
      return unidade ? `${nome} ${texto} ${unidade}` : `${nome} ${texto}`;
    });
  }

  let valorToken = 0;
  async function atualizarValor() {
    const tag = $('#valor-tag');
    const box = $('#ponto-valor');
    const token = ++valorToken;
    if (!tag || !box) return;
    if (!state.pick || state.tab !== 'mapa' || state.showingPoint) {
      tag.hidden = true;
      box.textContent = '';
      return;
    }
    const entry = currentTime();
    const nome = entry?.grade || (entry?.utc ? `grade_${String(entry.utc).replace(/[-T:]/g, '')}.json` : '');
    if (!nome) { tag.hidden = true; box.textContent = ''; return; }
    if (state.gradeNome !== nome) {
      const falhaRecente = state.gradeError?.nome === nome && Date.now() - state.gradeError.at < 30000;
      if (falhaRecente) {
        tag.hidden = false;
        tag.textContent = 'valores indisponíveis';
        box.textContent = 'A grade ainda não pôde ser carregada. Tente novamente em alguns segundos.';
        placePin();
        return;
      }
      tag.hidden = false;
      tag.textContent = 'lendo…';
      box.textContent = 'Lendo o valor neste ponto…';
      placePin();
      const controller = new AbortController();
      const timer = window.setTimeout(() => controller.abort(), 15000);
      try {
        const res = await fetch(fileUrl(nome, state.version),
          { cache: 'no-store', signal: controller.signal });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const grade = await res.json();
        if (!Array.isArray(grade.lat) || !Array.isArray(grade.lon) || !grade.c) {
          throw new Error('formato da grade inválido');
        }
        state.grade = grade;
        state.gradeNome = nome;
        state.gradeError = null;
      } catch (error) {
        if (token !== valorToken) return;
        state.grade = null;
        state.gradeNome = '';
        state.gradeError = { nome, at: Date.now() };
        tag.textContent = 'valores indisponíveis';
        box.textContent = `Não foi possível ler a grade (${error.name === 'AbortError' ? 'tempo limite' : error.message}). Tente novamente em alguns segundos.`;
        placePin();
        return;
      } finally {
        window.clearTimeout(timer);
      }
    }
    if (token !== valorToken || !state.grade?.c) return;
    const i = indiceMaisProximo(state.grade, state.pick.lat, state.pick.lon);
    const linhas = i < 0 ? ['sem dado'] : linhasDoPonto(state.grade, i);
    tag.hidden = false;
    tag.textContent = linhas[0];
    box.textContent = linhas.join(' · ');
    placePin();
  }

  function render() {
    const manifest = state.manifest;
    if (!manifest || !Array.isArray(manifest.tempos) || !manifest.tempos.length) {
      showEmpty('O manifesto foi lido, mas ainda não há horários de previsão para exibir.');
      $('#tb').replaceChildren();
      renderParams([], []);
      fillGifSelects();
      requestAnimationFrame(fitFigure);
      return;
    }
    const products = availableProducts();
    if (state.tab === 'mapa' && products.length && !products.some(([key]) => key === state.product)) state.product = products[0][0];
    const points = soundingPoints();
    if (state.tab === 'sondagem' && points.length && !points.some(([key]) => key === state.point)) state.point = points[0][0];

    $('#tabs').querySelectorAll('button[data-tab]').forEach(btn => {
      const selected = btn.dataset.tab === state.tab;
      btn.classList.toggle('on', selected);
      btn.setAttribute('aria-selected', String(selected));
      btn.setAttribute('aria-pressed', String(selected));
    });
    const mostrarDownloadSondagem = state.tab === 'sondagem' || state.showingPoint;
    $('#download-sounding').hidden = !mostrarDownloadSondagem;
    $('#download-sounding-format-wrap').hidden = !mostrarDownloadSondagem;
    $('#download-all-soundings').hidden = state.tab !== 'sondagem';
    $('#download-current').hidden = state.tab === 'sondagem' || state.showingPoint;
    $('#voltar-mapa').hidden = !state.showingPoint;
    $('#download-current').textContent = state.tab === 'sondagem' ? 'Baixar sondagem' : 'Baixar imagem';
    syncPontoBox();
    fillGifSelects();
    $('#fig').classList.toggle('sond', !!state.showingPoint);
    $('#product-heading').textContent = state.showingPoint
      ? 'Sondagem do ponto'
      : (state.tab === 'mapa' ? 'Mapa' : `Sondagem: ${points.find(p => p[0] === state.point)?.[1] || state.point}`);
    renderParams(products, points);

    const timeButtons = $('#tb');
    timeButtons.replaceChildren();
    let lastDay = '';
    manifest.tempos.forEach((entry, index) => {
      const day = fmtDate(entry.utc);
      if (day !== lastDay) {
        lastDay = day;
        const label = document.createElement('span');
        label.className = 'dia';
        label.textContent = day;
        timeButtons.appendChild(label);
      }
      const button = document.createElement('button');
      button.type = 'button';
      button.dataset.index = String(index);
      button.className = index === state.timeIndex ? 'chip on' : 'chip';
      button.setAttribute('aria-pressed', String(index === state.timeIndex));
      const b = document.createElement('b');
      b.textContent = `${utcHour(entry.utc)}Z`;
      const small = document.createElement('small');
      small.textContent = localLabel(entry.utc).split(' ').slice(-1)[0] || '';
      button.append(b, small);
      timeButtons.appendChild(button);
    });
    const activeChip = timeButtons.querySelector('button.chip.on');
    if (activeChip) activeChip.scrollIntoView({ inline: 'center', block: 'nearest' });

    const entry = currentTime();
    const atual = $('#hora-atual');
    atual.replaceChildren();
    const titulo = document.createElement('b');
    titulo.textContent = entry ? `${fmtDate(entry.utc)} ${utcHour(entry.utc)}Z` : '—';
    const sub = document.createElement('small');
    sub.textContent = entry ? `${localLabel(entry.utc)} Brasília` : 'horário válido';
    atual.append(titulo, sub);

    if (state.showingPoint && state.pick?.url) {
      const image = $('#resultado-img');
      $('#shot').hidden = false;
      $('#empty-state').hidden = true;
      image.hidden = false;
      image.style.cursor = 'default';
      image.alt = `Sondagem em ${state.pick.lat.toFixed(3)}, ${state.pick.lon.toFixed(3)}`;
      image.onerror = () => showEmpty('A imagem da sondagem não abriu. Gere de novo; o arquivo precisa estar na branch sondagens.');
      image.src = state.pick.url;
      $('#pin').hidden = true;
      state.currentFile = null;
      state.currentUrl = state.pick.url;
      $('#open-image').hidden = false;
      $('#open-image').href = state.pick.url;
      $('#figure-caption').textContent = `Sondagem avulsa · ${state.pick.lat.toFixed(4)}, ${state.pick.lon.toFixed(4)} · ${entry?.utc || ''} UTC`;
      $('#ponto-coord').textContent = `${state.pick.lat.toFixed(4)} , ${state.pick.lon.toFixed(4)}`;
      requestAnimationFrame(fitFigure);
      return;
    }

    const file = state.tab === 'mapa' ? entry?.mapas?.[state.product] : entry?.sondagens?.[state.point];
    if (!file) {
      const selected = state.tab === 'mapa' ? products.find(p => p[0] === state.product)?.[1] || state.product : points.find(p => p[0] === state.point)?.[1] || state.point;
      showEmpty(`O produto “${selected}” não foi gerado para ${entry?.utc || 'este horário'}. Escolha outro horário ou variável.`);
      $('#figure-caption').textContent = `Horário válido: ${entry?.utc || 'indisponível'} UTC.`;
      requestAnimationFrame(fitFigure);
      return;
    }
    const url = fileUrl(file, `${state.version}-${entry.utc}-${state.tab}-${state.product}-${state.point}`);
    const image = $('#resultado-img');
    $('#shot').hidden = false;
    $('#empty-state').hidden = true;
    image.hidden = false;
    image.style.cursor = clickable() ? 'crosshair' : 'default';
    image.alt = state.tab === 'mapa' ? `Mapa ${state.product}, válido ${entry.utc} UTC` : `Sondagem ${state.point}, válida ${entry.utc} UTC`;
    image.onerror = () => showEmpty(`Não foi possível carregar “${file}”. A publicação pode ainda estar sendo atualizada; clique em “Verificar agora” em alguns instantes.`);
    image.src = url;
    state.currentFile = file;
    state.currentUrl = url;
    $('#open-image').hidden = false;
    $('#open-image').href = url;
    $('#figure-caption').textContent = `Válido: ${entry.utc} UTC · ${entry.brt ? `${entry.brt.replace('T', ' ')} Brasília` : `${localLabel(entry.utc)} Brasília`} · ${file}`;
    $('#ponto-hint').textContent = 'Toque no mapa para ver o valor nesse ponto. A sondagem usa a última rodada e leva alguns minutos.';
    if (state.pick) {
      $('#ponto-coord').textContent = `${state.pick.lat.toFixed(4)} , ${state.pick.lon.toFixed(4)}`;
      $('#ponto-lat').value = state.pick.lat.toFixed(4);
      $('#ponto-lon').value = state.pick.lon.toFixed(4);
    }
    placePin();
    atualizarValor();
    requestAnimationFrame(fitFigure);
  }

  function renderParams(products, points) {
    const root = $('#params');
    root.replaceChildren();
    const addGroup = (title, items, attr, chosen) => {
      if (!items.length) return;
      const section = document.createElement('section');
      section.className = 'pgroup';
      const heading = document.createElement('h3');
      heading.textContent = title;
      const box = document.createElement('div');
      box.className = 'pbtns';
      for (const [key, label] of items) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = `pbtn${key === chosen ? ' on' : ''}`;
        button.dataset[attr] = key;
        button.setAttribute('aria-pressed', String(key === chosen));
        button.textContent = label;
        box.appendChild(button);
      }
      section.append(heading, box);
      root.appendChild(section);
    };
    if (state.tab === 'sondagem') {
      addGroup('Pontos', points, 'point', state.point);
      if (!points.length) root.innerHTML = '<p class="params-note">Sem sondagens nesta rodada.</p>';
      return;
    }
    const labels = new Map(products);
    const used = new Set();
    for (const [title, keys] of GROUPS) {
      const items = keys.filter(key => labels.has(key)).map(key => [key, labels.get(key)]);
      items.forEach(([key]) => used.add(key));
      addGroup(title, items, 'product', state.product);
    }
    const rest = products.filter(([key]) => !used.has(key));
    if (rest.length) addGroup('Outros', rest, 'product', state.product);
    if (!products.length) root.innerHTML = '<p class="params-note">Os parâmetros aparecem quando a rodada publicar os mapas.</p>';
  }

  function fitFigure() {
    const fig = $('#fig');
    const img = $('#resultado-img');
    if (!fig || !img) return;
    if (fig.classList.contains('sond')) {
      img.style.maxHeight = 'none';
      img.style.maxWidth = '100%';
      return;
    }
    const h = fig.clientHeight;
    const w = fig.clientWidth;
    if (h < 20 || w < 20) return;
    img.style.maxHeight = `${Math.floor(h)}px`;
    img.style.maxWidth = `${Math.floor(w)}px`;
  }

  function formatDur(ms) {
    if (!Number.isFinite(ms)) return '';
    const s = Math.max(0, Math.round(ms / 1000));
    if (s < 45) return 'menos de 1 min';
    const m = Math.round(s / 60);
    if (m < 60) return `${m} min`;
    const h = Math.floor(m / 60);
    const rm = m % 60;
    return rm ? `${h} h ${rm} min` : `${h} h`;
  }

  function rotuloEta(ms, certo) {
    const dur = formatDur(ms);
    if (!dur) return '';
    if (dur === 'menos de 1 min') return 'menos de 1 min';
    return certo ? `resta ${dur}` : `cerca de ${dur}`;
  }

  function lerEtaStore() {
    try { return JSON.parse(sessionStorage.getItem('vale1km-eta') || '{}'); }
    catch { return {}; }
  }

  function estimarRodada(data) {
    if (!data || data.status === 'concluido' || data.status === 'erro') return { texto: '', ms: null, certo: false };
    const now = Date.now();
    const run = String(data.run || data.init || 'rodada');
    const store = lerEtaStore();
    if (store.run !== run) { store.run = run; store.samples = []; }
    const msg = String(data.msg || '');
    const wrf = msg.match(/WRF rodando:\s*(\d+)\s+de\s+(\d+)\s*h/i);
    const mapas = msg.match(/\((\d+)\s+de\s+(\d+)\)/);
    const fase = wrf ? 'wrf' : /mapa|sondagem/i.test(msg) && mapas ? 'mapas' : 'outro';
    const sample = {
      t: now,
      pct: Number(data.pct) || 0,
      wrfT: wrf ? Number(wrf[2]) : null,
      mapT: fase === 'mapas' && mapas ? Number(mapas[2]) : null,
      mapN: fase === 'mapas' && mapas ? Number(mapas[1]) : null,
      fase,
    };
    const samePhase = (store.samples || []).filter(item => item.fase === fase && now - item.t < 8 * 3600000);
    const last = samePhase[samePhase.length - 1];
    if (!last || now - last.t > 15000 || Math.abs(last.pct - sample.pct) >= 0.2 || last.mapN !== sample.mapN) samePhase.push(sample);
    const others = (store.samples || []).filter(item => item.fase !== fase && now - item.t < 8 * 3600000);
    store.samples = others.concat(samePhase).slice(-48);
    try { sessionStorage.setItem('vale1km-eta', JSON.stringify(store)); } catch { /* aba sem storage */ }
    const plotMs = (horas) => (Math.max(1, horas) + 1) * 2.5 * 60000 + 2 * 60000;
    if (fase === 'wrf' && sample.wrfT) {
      const a = samePhase[0];
      const b = samePhase[samePhase.length - 1];
      const dp = b.pct - a.pct;
      const dt = b.t - a.t;
      const cauda = plotMs(sample.wrfT);
      if (dp >= 0.4 && dt > 40000) {
        return { texto: '', ms: Math.max(0, 85 - b.pct) * (dt / dp) + cauda, certo: true };
      }
      const frac = Math.max(0, (85 - sample.pct) / 57);
      return { texto: '', ms: frac * sample.wrfT * 8.5 * 60000 + cauda, certo: false };
    }
    if (fase === 'mapas' && sample.mapT) {
      const a = samePhase[0];
      const b = samePhase[samePhase.length - 1];
      const dn = (b.mapN || 0) - (a.mapN || 0);
      const dt = b.t - a.t;
      const por = dn >= 1 && dt > 20000 ? dt / dn : 2.5 * 60000;
      const faltam = Math.max(0, sample.mapT - (sample.mapN || 0));
      return { texto: '', ms: faltam * por + 60000, certo: dn >= 1 };
    }
    if (samePhase.length >= 2) {
      const a = samePhase[0];
      const b = samePhase[samePhase.length - 1];
      const dp = b.pct - a.pct;
      const dt = b.t - a.t;
      if (dp >= 1 && dt > 20000 && b.pct < 100) return { texto: '', ms: (100 - b.pct) * (dt / dp), certo: true };
    }
    if (sample.pct > 0 && sample.pct < 100) return { texto: 'estimando o tempo…', ms: null, certo: false };
    return { texto: '', ms: null, certo: false };
  }

  function telaEstreita() {
    return window.matchMedia('(max-width: 980px)').matches;
  }

  function syncPontoBox() {
    const box = $('#ponto-box');
    if (!box) return;
    const noMapa = state.tab === 'mapa';
    const marcado = !!(state.pick || state.pointWatch || state.showingPoint);
    box.hidden = !noMapa;
    box.classList.toggle('aberto', noMapa && marcado);
    if (telaEstreita() && !marcado) {
      const note = $('#sondagem-status');
      if (note) note.hidden = true;
    }
  }

  function idadeTexto(ms) {
    if (!Number.isFinite(ms) || ms < 0) return '';
    if (ms < 5000) return 'agora';
    if (ms < 60000) return `há ${Math.max(1, Math.round(ms / 1000))} s`;
    const m = Math.round(ms / 60000);
    if (m < 60) return `há ${m} min`;
    return `há ${Math.floor(m / 60)} h ${m % 60} min`;
  }

  function pintarEtas() {
    const runBox = $('#run-progress');
    const runEta = $('#run-progress-eta');
    if (runEta && runBox && !runBox.hidden && !runBox.classList.contains('ok') && !runBox.classList.contains('bad') && state.runEtaAt && state.runEtaMs != null) {
      const left = state.runEtaMs - (Date.now() - state.runEtaAt);
      runEta.textContent = left <= 20000 ? 'menos de 1 min' : rotuloEta(left, state.runEtaCerto);
    }
    const msg = $('#run-progress-msg');
    if (msg && state.progressBase && state.progressStamp) {
      msg.textContent = `${state.progressBase} · ${idadeTexto(Date.now() - state.progressStamp)}`;
    }
    const sondBox = $('#sond-progress');
    const sondEta = $('#sond-progress-eta');
    if (sondEta && sondBox && !sondBox.hidden && !sondBox.classList.contains('ok') && !sondBox.classList.contains('bad') && state.sondEtaAt && state.sondEtaMs != null) {
      const left = state.sondEtaMs - (Date.now() - state.sondEtaAt);
      sondEta.textContent = left <= 20000 ? 'menos de 1 min' : rotuloEta(left, state.sondEtaCerto);
    }
  }

  function showSondProgress(pct, msg, kind, eta) {
    const box = $('#sond-progress');
    box.hidden = false;
    box.classList.toggle('ok', kind === 'ok');
    box.classList.toggle('bad', kind === 'bad');
    const n = Math.max(0, Math.min(100, Math.round(pct)));
    $('#sond-progress-fill').style.width = `${n}%`;
    $('#sond-progress-track').setAttribute('aria-valuenow', String(n));
    $('#sond-progress-pct').textContent = `${n}%`;
    $('#sond-progress-label').textContent = kind === 'bad' ? 'Sondagem falhou' : kind === 'ok' ? 'Sondagem pronta' : 'Sondagem do ponto';
    const etaEl = $('#sond-progress-eta');
    if (kind) {
      state.sondEtaMs = null;
      if (etaEl) etaEl.textContent = '';
    } else if (eta && eta.ms != null) {
      state.sondEtaMs = eta.ms;
      state.sondEtaAt = Date.now();
      state.sondEtaCerto = !!eta.certo;
      if (etaEl) etaEl.textContent = rotuloEta(eta.ms, eta.certo);
    } else if (etaEl) {
      state.sondEtaMs = null;
      etaEl.textContent = eta && eta.texto ? eta.texto : '';
    }
    const etaTxt = etaEl ? etaEl.textContent : '';
    $('#sond-progress-track').setAttribute('aria-valuetext', etaTxt ? `${n}%, ${etaTxt}` : `${n}%`);
    $('#sond-progress-msg').textContent = msg || '';
    const note = $('#sondagem-status');
    note.hidden = false;
    note.textContent = etaTxt ? `${n}% — ${msg || ''} · ${etaTxt}` : `${n}% — ${msg || ''}`;
    requestAnimationFrame(fitFigure);
  }

  async function loadManifest({ quiet = false } = {}) {
    if (state.loading) return;
    state.loading = true;
    if (!quiet && !state.manifest) setStatus('Carregando resultados publicados…');
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(state.runBase
        ? `${state.runBase}manifest.json?_=${Date.now()}`
        : `resultados/manifest.json?_=${Date.now()}`, {
        cache: 'no-store', credentials: 'same-origin', signal: controller.signal,
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const manifest = await response.json();
      if (!manifest || !Array.isArray(manifest.tempos)) throw new Error('Formato do manifesto inesperado');
      if (!manifest.tempos.every(item => item && typeof item.utc === 'string' && parseHour(item.utc))) {
        throw new Error('Há horários inválidos no manifesto.');
      }
      manifest.tempos = [...manifest.tempos].sort((a, b) => parseHour(a.utc) - parseHour(b.utc));
      const signature = JSON.stringify({
        init: manifest.init, tempos: manifest.tempos, falhas: manifest.falhas,
        geom: manifest.geom, mapa: manifest.mapa, paineis: manifest.paineis,
        parametros: manifest.parametros, pontos: manifest.pontos,
      });
      const changed = signature !== state.signature;
      if (changed) {
        const oldUtc = currentTime()?.utc;
        state.manifest = manifest;
        state.signature = signature;
        state.version = Date.now();
        state.grade = null;
        state.gradeNome = '';
        state.gradeError = null;
        const preservedIndex = oldUtc ? manifest.tempos.findIndex(t => t.utc === oldUtc) : -1;
        state.timeIndex = preservedIndex >= 0 ? preservedIndex : Math.max(0, manifest.tempos.length - 1);
        render();
      } else if (!state.manifest) {
        state.manifest = manifest;
        render();
      }
      state.lastChecked = new Date();
      const latest = manifest.tempos.at(-1)?.utc || 'horário não informado';
      setStatus(`Dados atualizados ${state.lastChecked.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })}`);
      const fonte = manifest.fonte === 'ERA5' ? 'ERA5' : 'ICON';
      const onde = state.runBase ? ' · rodada salva' : '';
      $('#result-meta').textContent = `${fonte === 'ERA5' ? 'Evento ERA5' : 'Inicialização ICON'}: ${manifest.init || 'não informada'} UTC · ${manifest.tempos.length} horários · ${countProducts(manifest)} produtos · Último: ${latest} UTC${onde}${changed ? ' · novos dados' : ''}`;
      $('#auto-status').textContent = changed ? 'Nova publicação detectada' : 'Consulta automática a cada 60 s';
    } catch (error) {
      console.error('Falha lendo resultados Vale1Km:', error);
      if (!state.manifest) showEmpty('Não foi possível encontrar resultados publicados. Confira se a pasta resultados/ contém manifest.json.');
      setStatus(`Não foi possível atualizar (${error.message}).`);
      $('#auto-status').textContent = 'Nova tentativa automática em 60 s';
    } finally {
      window.clearTimeout(timer);
      state.loading = false;
    }
  }

  function showProgress(data) {
    const box = $('#run-progress');
    if (!data || typeof data.pct !== 'number') { box.hidden = true; return; }
    box.hidden = false;
    box.classList.toggle('ok', data.status === 'concluido');
    box.classList.toggle('bad', data.status === 'erro');
    const pct = Math.max(0, Math.min(100, data.pct));
    $('#run-progress-fill').style.width = `${pct}%`;
    $('#run-progress-track').setAttribute('aria-valuenow', String(Math.round(pct)));
    $('#run-progress-pct').textContent = `${Math.round(pct)}%`;
    const label = data.rotulo || (data.status === 'erro' ? 'Rodada falhou' : data.status === 'concluido' ? 'Rodada concluída' : 'Rodada no GitHub');
    $('#run-progress-label').textContent = label;
    const etaEl = $('#run-progress-eta');
    const estimativa = estimarRodada(data);
    if (data.status === 'concluido' || data.status === 'erro' || estimativa.ms == null && !estimativa.texto) {
      state.runEtaMs = null;
      if (etaEl) etaEl.textContent = '';
    } else if (estimativa.ms != null) {
      state.runEtaMs = estimativa.ms;
      state.runEtaAt = Date.now();
      state.runEtaCerto = estimativa.certo;
      if (etaEl) etaEl.textContent = rotuloEta(estimativa.ms, estimativa.certo);
    } else if (etaEl) {
      state.runEtaMs = null;
      etaEl.textContent = estimativa.texto;
    }
    const etaTxt = etaEl ? etaEl.textContent : '';
    $('#run-progress-track').setAttribute('aria-valuetext', etaTxt ? `${Math.round(pct)}%, ${etaTxt}` : `${Math.round(pct)}%`);
    state.progressBase = data.msg || 'Sem mensagem';
    state.progressStamp = Date.parse(data.atualizado || '') || Date.now();
    $('#run-progress-msg').textContent = `${state.progressBase} · ${idadeTexto(Date.now() - state.progressStamp)}`;
    requestAnimationFrame(fitFigure);
  }

  async function releaseDe(tag, headers, signal) {
    const response = await fetch(`https://api.github.com/repos/${repoName()}/releases/tags/${tag}?_=${Date.now()}`, {
      headers, cache: 'no-store', signal,
    });
    if (response.status === 403 || response.status === 429) return { limite: true };
    if (!response.ok) return { data: null };
    try {
      const release = await response.json();
      const data = JSON.parse(release.body || '');
      return { data: data && typeof data === 'object' ? data : null };
    } catch {
      return { data: null };
    }
  }

  async function loadProgress(opcoes = {}) {
    const repo = repoName();
    if (!repoValido(repo)) return;
    const headers = { Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28' };
    const token = $('#token').value.trim();
    if (token) headers.Authorization = `Bearer ${token}`;
    const ctrl = new AbortController();
    const timer = window.setTimeout(() => ctrl.abort(), 12000);
    try {
      const agora = Date.now();
      const checarEvento = opcoes.evento || state.eventLive || !state.eventCheck || agora - state.eventCheck > 180000;
      if (checarEvento) {
        state.eventCheck = agora;
        const evento = await releaseDe('vale1km-evento', headers, ctrl.signal);
        if (evento.limite) { state.progressBackoff = Date.now() + 120000; return; }
        state.eventLive = !!(evento.data && evento.data.status === 'rodando');
        state.eventErro = evento.data && evento.data.status === 'erro' ? evento.data : null;
        if (state.eventLive) {
          showProgress({ ...evento.data, rotulo: 'Evento ERA5' });
          return;
        }
      }
      const diaria = await releaseDe('vale1km', headers, ctrl.signal);
      if (diaria.limite) { state.progressBackoff = Date.now() + 120000; return; }
      state.progressBackoff = 0;
      const tErro = Date.parse(state.eventErro?.atualizado || '') || 0;
      const tDia = Date.parse(diaria.data?.atualizado || '') || 0;
      if (state.eventErro && tErro >= tDia) showProgress({ ...state.eventErro, rotulo: 'Evento falhou' });
      else if (diaria.data) showProgress(diaria.data);
      else if (!state.eventErro) $('#run-progress').hidden = true;
    } catch {
      /* release ainda sem JSON, rede lenta ou limite da API: mantém o último estado */
    } finally {
      window.clearTimeout(timer);
    }
  }

  const downloadFile = (file) => {
    if (!file) return;
    const link = document.createElement('a');
    link.href = fileUrl(file, `${state.version}-${Date.now()}`);
    link.download = String(file).split(/[\\/]/).pop();
    link.rel = 'noopener';
    document.body.appendChild(link);
    link.click();
    link.remove();
  };
  const activeEntry = () => currentTime();
  $('#download-current').addEventListener('click', () => {
    const entry = activeEntry(); downloadFile(entry?.mapas?.[state.product]);
  });
  function avisoDownloadSondagem(mensagem) {
    const box = $('#sondagem-status');
    box.hidden = false;
    box.textContent = mensagem;
  }
  function downloadExternal(url, filename) {
    if (!url) return false;
    const link = document.createElement('a');
    link.href = url;
    link.download = filename || '';
    link.rel = 'noopener';
    document.body.appendChild(link);
    link.click();
    link.remove();
    return true;
  }
  $('#download-sounding').addEventListener('click', () => {
    const formato = $('#download-sounding-format').value;
    if (state.showingPoint) {
      const completo = formato === 'csv-completo';
      const url = formato === 'png' ? state.pick?.url
        : (completo ? state.pick?.csvCompletoUrl : state.pick?.csvUrl);
      const sufixo = formato === 'png' ? ".png" : (completo ? "_completo.csv" : ".csv");
      const lat = Number.isFinite(state.pick?.lat) ? state.pick.lat.toFixed(4) : 'ponto';
      const lon = Number.isFinite(state.pick?.lon) ? state.pick.lon.toFixed(4) : '';
      if (!downloadExternal(url, `vale1km_sondagem_${lat}_${lon}${sufixo}`)) {
        avisoDownloadSondagem(formato === 'png'
          ? 'A imagem desta sondagem ainda não está disponível.'
          : 'O CSV selecionado ainda não está disponível. Confira se a execução terminou e publicou os arquivos.');
      }
      return;
    }
    const entry = activeEntry();
    const arquivo = formato === 'png' ? entry?.sondagens?.[state.point]
      : (formato === 'csv-completo'
        ? entry?.sondagens_csv_completo?.[state.point]
        : entry?.sondagens_csv?.[state.point]);
    if (!arquivo) {
      avisoDownloadSondagem(formato === 'png'
        ? 'Não há imagem de sondagem para este ponto/horário.'
        : (formato === 'csv-completo'
          ? 'Não há CSV completo publicado para este ponto/horário.'
          : 'Não há CSV compatível publicado para este ponto/horário. Atualize os resultados ou selecione outro horário.'));
      return;
    }
    downloadFile(arquivo);
  });
  $('#download-all-soundings').addEventListener('click', () => {
    const entry = activeEntry();
    const formato = $('#download-sounding-format').value;
    const grupo = formato === 'png' ? entry?.sondagens
      : (formato === 'csv-completo' ? entry?.sondagens_csv_completo : entry?.sondagens_csv);
    const files = Object.values(grupo || {}).filter(Boolean);
    if (!files.length) {
      avisoDownloadSondagem(formato === 'png'
        ? 'Não há imagens de sondagem para este horário.'
        : (formato === 'csv-completo'
          ? 'Não há CSVs completos para este horário nesta publicação.'
          : 'Não há CSVs compatíveis para este horário nesta publicação.'));
      return;
    }
    files.forEach((file, index) => window.setTimeout(() => downloadFile(file), index * 400));
  });
  $('#check-refresh').addEventListener('click', () => { loadArchiveIndex(); loadManifest(); loadProgress(); });
  $('#tabs').addEventListener('click', (event) => {
    const button = event.target.closest('button[data-tab]');
    if (!button) return;
    state.tab = button.dataset.tab;
    state.showingPoint = false;
    render();
  });
  $('#tb').addEventListener('click', (event) => {
    const button = event.target.closest('button[data-index]');
    if (!button) return;
    state.timeIndex = Number(button.dataset.index);
    state.showingPoint = false;
    render();
  });
  const shiftTime = (delta) => {
    const times = state.manifest?.tempos || [];
    if (!times.length) return;
    state.timeIndex = Math.max(0, Math.min(times.length - 1, state.timeIndex + delta));
    state.showingPoint = false;
    render();
  };
  $('#hora-prev').addEventListener('click', () => shiftTime(-1));
  $('#hora-next').addEventListener('click', () => shiftTime(1));
  $('#voltar-mapa').addEventListener('click', () => { state.showingPoint = false; render(); });
  $('#params').addEventListener('click', (event) => {
    const button = event.target.closest('button[data-product], button[data-point]');
    if (!button) return;
    if (button.dataset.product) { state.product = button.dataset.product; state.showingPoint = false; }
    if (button.dataset.point) { state.point = button.dataset.point; state.showingPoint = false; }
    render();
  });

  function limparMarcacao() {
    if (state.showingPoint || state.pointWatch || !state.pick) return;
    state.pick = null;
    const pin = $('#pin');
    const tag = $('#valor-tag');
    if (pin) pin.hidden = true;
    if (tag) { tag.hidden = true; tag.textContent = ''; }
    const valor = $('#ponto-valor');
    if (valor) valor.textContent = '';
    const coord = $('#ponto-coord');
    if (coord) coord.textContent = 'Nenhum ponto';
    const lat = $('#ponto-lat');
    const lon = $('#ponto-lon');
    if (lat) lat.value = '';
    if (lon) lon.value = '';
    syncPontoBox();
  }

  $('#resultado-img').addEventListener('click', (event) => {
    if (!clickable()) return;
    const mapa = mapaGeom();
    const rect = event.currentTarget.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const px = ((event.clientX - rect.left) / rect.width) * mapa.w;
    const py = ((event.clientY - rect.top) / rect.height) * mapa.h;
    const paineis = state.manifest?.paineis?.[state.product];
    let box = mapa.ax;
    let panel = 0;
    if (paineis?.length) {
      const hit = paineis.findIndex(([x, y, w, h]) => px >= x && px <= x + w && py >= y && py <= y + h);
      if (hit < 0) { limparMarcacao(); return; }
      panel = hit;
      box = paineis[hit];
    }
    const [x, y, w, h] = box;
    if (px < x || px > x + w || py < y || py > y + h) { limparMarcacao(); return; }
    const [lon0, lon1, lat0, lat1] = mapa.ext;
    const lon = lon0 + ((px - x) / w) * (lon1 - lon0);
    const lat = lat1 - ((py - y) / h) * (lat1 - lat0);
    state.pick = { lat, lon, url: null, panel };
    state.showingPoint = false;
    $('#ponto-coord').textContent = `${lat.toFixed(4)} , ${lon.toFixed(4)}`;
    $('#ponto-lat').value = lat.toFixed(4);
    $('#ponto-lon').value = lon.toFixed(4);
    placePin();
    atualizarValor();
    syncPontoBox();
  });

  document.addEventListener('click', (event) => {
    if (event.target.closest('#resultado-img, #ponto-box')) return;
    limparMarcacao();
  });

  function populateHours() {
    const hours = Array.from({ length: 24 }, (_, h) => String(h).padStart(2, '0'));
    const select = $('#start-hour');
    select.replaceChildren(...hours.map(hour => {
      const option = document.createElement('option'); option.value = hour; option.textContent = `${hour}Z`; return option;
    }));
    select.value = '15';
    const eventHour = $('#event-hour');
    if (eventHour) {
      eventHour.replaceChildren(...hours.map(hour => {
        const option = document.createElement('option'); option.value = hour; option.textContent = `${hour}Z`; return option;
      }));
      eventHour.value = '12';
    }
  }
  const dateValue = (date) => `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, '0')}-${String(date.getUTCDate()).padStart(2, '0')}`;
  function durationHours() {
    if ($('#duracao').value === 'custom') {
      const n = Number($('#duracao-custom').value);
      if (!Number.isFinite(n)) throw new Error('Informe a duração em horas.');
      return n;
    }
    return Number($('#duracao').value);
  }
  function selectedWindow() {
    const date = $('#valid-date').value;
    if (!date) throw new Error('Informe o início da janela válida.');
    const [year, month, day] = date.split('-').map(Number);
    const startHour = Number($('#start-hour').value);
    const step = Number($('#step-hour').value);
    const hours = durationHours();
    if (hours < 3 || hours > 120) throw new Error('A duração precisa ficar entre 3 e 120 horas.');
    const start = Date.UTC(year, month - 1, day, startHour);
    const end = start + hours * 3600000;
    const initDate = $('#run-date').value;
    if (!initDate) throw new Error('Informe a inicialização do ICON.');
    const [iy, im, id] = initDate.split('-').map(Number);
    const init = Date.UTC(iy, im - 1, id, Number($('#run-hour').value));
    if (start < init) throw new Error('A janela começa antes da inicialização do ICON.');
    const lead = (end - init) / 3600000;
    const limite = Number($('#run-hour').value) % 12 === 0 ? 180 : 120;
    if (lead > limite) throw new Error(`Essa janela termina em +${lead.toFixed(0)} h, e o ICON das ${$('#run-hour').value}Z só vai até +${limite} h.`);
    if (step <= 0 || hours / step > 120) throw new Error('São horários demais para plotar. Aumente o intervalo dos mapas.');
    return { start: isoHour(new Date(start)), end: isoHour(new Date(end)), step, hours };
  }
  function refreshWindowSummary() {
    const el = $('#janela-resumo');
    try {
      const window = selectedWindow();
      const maps = Math.floor(window.hours / window.step) + 1;
      const aviso = window.hours >= 36 ? ' O GitHub pode encerrar a rodada ao completar 6 h de execução.' : '';
      el.textContent = `De ${window.start.replace('T', ' ')}Z até ${window.end.replace('T', ' ')}Z (${window.hours} h, ${maps} mapas).${aviso}`;
    } catch (error) {
      el.textContent = error.message;
    }
  }
  async function dispatchRun(mode, extraInputs = {}) {
    const output = mode === 'sondagem' ? $('#sondagem-status') : $('#run-output');
    output.hidden = false;
    const repo = repoName();
    const token = $('#token').value.trim();
    const date = $('#run-date').value;
    const hour = $('#run-hour').value;
    if (!repoValido(repo)) { output.textContent = 'Informe um repositório válido no formato usuario/repositorio.'; return false; }
    if (!token) { output.textContent = 'Cole o token do GitHub na caixa Nova rodada. Ele não é guardado pela página.'; return false; }
    if (!date && mode !== 'sondagem') { output.textContent = 'Informe a data de inicialização do ICON.'; return false; }
    let window;
    try { window = selectedWindow(); }
    catch (error) {
      if (mode === 'sondagem' && state.manifest?.init) {
        const tempos = state.manifest.tempos || [];
        window = { start: tempos[0]?.utc || state.manifest.init, end: tempos.at(-1)?.utc || state.manifest.init, step: 1 };
      } else { output.textContent = error.message; return false; }
    }
    const init = state.manifest?.init && mode === 'sondagem' ? state.manifest.init : `${date}T${hour}`;
    // Mantém o payload alinhado ao workflow_dispatch de vale1km.yml.
    // Campos antigos enviados por páginas em cache (ex.: "dominio") não devem
    // chegar à API, que rejeita entradas não declaradas com HTTP 422.
    const allowedInputs = new Set(['modo', 'init', 'janela_ini', 'janela_fim', 'passo_h', 'spinup_h']);
    const inputs = {
      modo: mode, init,
      janela_ini: window.start, janela_fim: window.end, passo_h: String(window.step), spinup_h: '0',
    };
    for (const [key, value] of Object.entries(extraInputs || {})) {
      if (allowedInputs.has(key) && value !== undefined && value !== null) inputs[key] = String(value);
    }
    const payload = { ref: 'main', inputs };
    output.textContent = 'Enviando a solicitação ao GitHub Actions…';
    try {
      const response = await fetch(`https://api.github.com/repos/${repo}/actions/workflows/vale1km.yml/dispatches`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}`, Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (response.status === 204) {
        if (mode !== 'sondagem') {
          output.textContent = `Rodada enviada (${window.hours || ''} h). A barra no topo acompanha o andamento; os mapas entram aqui quando a publicação terminar.`;
          loadProgress();
        }
        return true;
      }
      const detail = await response.text();
      if (response.status === 422 && /Unexpected inputs provided/i.test(detail)) {
        output.textContent = 'O visualizador tentou enviar um campo que o workflow atual não aceita. Atualize a página para carregar a versão sincronizada e tente novamente.\n' + detail.slice(0, 500);
      } else {
        output.textContent = `O GitHub respondeu HTTP ${response.status}. Confira os campos enviados e, se necessário, as permissões do token.\n${detail.slice(0, 700)}`;
      }
      return false;
    } catch (error) {
      output.textContent = `Não foi possível enviar a solicitação: ${error.message}.`;
      return false;
    }
  }

  async function pollPointSounding(pedido) {
    const repo = repoName();
    const token = $('#token').value.trim();
    const finalizar = () => {
      state.pointWatch = null;
      $('#gerar-sondagem').disabled = false;
    };
    const headers = { Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28' };
    if (token) headers.Authorization = `Bearer ${token}`;
    const tick = async () => {
      if (state.pointWatch !== pedido.id) return;
      if (Date.now() - pedido.t0 > 20 * 60 * 1000) {
        finalizar();
        showSondProgress(100, 'A sondagem ultrapassou 20 minutos sem imagem. Verifique a execução no GitHub Actions.', 'bad');
        return;
      }
      try {
        const decorrido = Date.now() - pedido.t0;
        if (!pedido.proximaChecagemRelease || Date.now() >= pedido.proximaChecagemRelease) {
          pedido.proximaChecagemRelease = Date.now() + 15000;
          const releaseRes = await fetch(`https://api.github.com/repos/${repo}/releases/tags/vale1km?_=${Date.now()}`,
            { headers, cache: 'no-store' });
          if (releaseRes.status === 403 || releaseRes.status === 429) {
            pedido.proximaChecagemRelease = Date.now() + 60000;
          } else if (releaseRes.ok) {
            const release = await releaseRes.json();
            const assets = release.assets || [];
            const png = assets.find(asset => asset.name === `${pedido.nome}.png`);
            const csv = assets.find(asset => asset.name === `${pedido.nome}.csv`);
            const csvCompleto = assets.find(asset => asset.name === `${pedido.nome}_completo.csv`);
            if (png?.browser_download_url && csv?.browser_download_url && csvCompleto?.browser_download_url) {
              state.pick = {
                lat: pedido.lat, lon: pedido.lon,
                url: png.browser_download_url,
                csvUrl: csv.browser_download_url,
                csvCompletoUrl: csvCompleto.browser_download_url,
              };
              state.showingPoint = true;
              finalizar();
              showSondProgress(100, 'Sondagem pronta. PNG, CSV importável e CSV completo publicados.', 'ok');
              render();
              $('#fig').scrollIntoView({ block: 'start', behavior: 'smooth' });
              return;
            }
          }
        }
        let pct = Math.min(88, 8 + Math.round((Date.now() - pedido.t0) / 1600));
        let msg = 'Na fila do GitHub';
        let eta = { texto: 'estimando o tempo…', ms: null, certo: false };
        const runsRes = await fetch(`https://api.github.com/repos/${repo}/actions/workflows/sondagem.yml/runs?per_page=8&event=workflow_dispatch`, { headers, cache: 'no-store' });
        if (runsRes.ok) {
          const runs = await runsRes.json();
          const run = (runs.workflow_runs || []).find(item => Date.parse(item.created_at) >= pedido.t0 - 20000);
          if (run) {
            if (run.status === 'completed' && run.conclusion && run.conclusion !== 'success') {
              finalizar();
              showSondProgress(100, `A sondagem falhou (${run.conclusion}). Veja o log no GitHub Actions.`, 'bad');
              return;
            }
            if (run.status === 'completed' && run.conclusion === 'success') {
              const acabou = Date.parse(run.updated_at || run.created_at);
              if (Number.isFinite(acabou) && Date.now() - acabou > 180000) {
                finalizar();
                showSondProgress(100, 'O job terminou, mas os arquivos PNG/CSV não apareceram no release. Veja o passo "Publicar no release" no log.', 'bad');
                return;
              }
              pct = 96;
              msg = 'Job concluído. Esperando a imagem aparecer no site…';
              eta = { ms: 30000, certo: false };
            } else if (run.status === 'queued' || run.status === 'waiting' || run.status === 'pending') {
              pct = 8;
              msg = 'Na fila do GitHub';
              eta = { texto: 'na fila', ms: null, certo: false };
            } else {
              const jobsRes = await fetch(`https://api.github.com/repos/${repo}/actions/runs/${run.id}/jobs`, { headers, cache: 'no-store' });
              if (jobsRes.ok) {
                const jobs = await jobsRes.json();
                const steps = (jobs.jobs || [])[0]?.steps || [];
                if (steps.length) {
                  const done = steps.filter(step => step.status === 'completed').length;
                  const current = steps.find(step => step.status === 'in_progress');
                  const avanco = done + (current ? 0.5 : 0);
                  pct = Math.min(96, Math.round(avanco / steps.length * 100));
                  msg = current?.name || 'Gerando a sondagem';
                  if (avanco >= 1) eta = { ms: Math.max(20000, (steps.length - avanco) * (decorrido / avanco)), certo: done >= 1 };
                  else eta = { ms: Math.max(30000, 4 * 60000 - decorrido), certo: false };
                } else {
                  pct = Math.max(pct, 18);
                  msg = 'Iniciando a sondagem';
                  eta = { ms: Math.max(30000, 4 * 60000 - decorrido), certo: false };
                }
              }
            }
          } else if (decorrido > 20000) {
            eta = { ms: Math.max(30000, 4 * 60000 - decorrido), certo: false };
          }
        }
        showSondProgress(pct, msg, '', eta);
      } catch (error) {
        showSondProgress(Math.min(88, 8 + Math.round((Date.now() - pedido.t0) / 1600)), `Ainda lendo o GitHub (${error.message})`, '');
      }
      window.setTimeout(tick, 8000);
    };
    window.setTimeout(tick, 4000);
  }

  const lerCoordenada = (raw, nome, minimo, maximo) => {
    const texto = String(raw ?? '').trim().replace(',', '.');
    if (!texto) return null;
    const numero = Number(texto);
    if (!Number.isFinite(numero) || numero < minimo || numero > maximo) {
      throw new Error(`${nome} inválida. Use um valor entre ${minimo} e ${maximo}.`);
    }
    return numero;
  };

  $('#gerar-sondagem').addEventListener('click', async () => {
    const latTexto = $('#ponto-lat').value;
    const lonTexto = $('#ponto-lon').value;
    const temLat = latTexto.trim() !== '';
    const temLon = lonTexto.trim() !== '';
    const status = $('#sondagem-status');
    if (temLat !== temLon) {
      status.hidden = false;
      status.textContent = 'Preencha latitude e longitude juntas, ou selecione um ponto no mapa.';
      return;
    }
    if (temLat && temLon) {
      try {
        const latN = lerCoordenada(latTexto, 'Latitude', -90, 90);
        const lonN = lerCoordenada(lonTexto, 'Longitude', -180, 180);
        state.pick = { ...(state.pick || {}), lat: latN, lon: lonN, url: null };
      } catch (error) {
        status.hidden = false;
        status.textContent = error.message;
        return;
      }
    }
    if (!state.pick || !Number.isFinite(state.pick.lat) || !Number.isFinite(state.pick.lon)) {
      status.hidden = false;
      status.textContent = 'Toque no mapa ou digite a latitude e a longitude.';
      return;
    }
    const entry = currentTime();
    if (!entry?.utc) { $('#sondagem-status').hidden = false; $('#sondagem-status').textContent = 'Não há horário válido selecionado.'; return; }
    const box = $('#sondagem-status');
    const repo = repoName();
    const token = $('#token').value.trim();
    if (!repoValido(repo)) { box.hidden = false; box.textContent = 'Informe um repositório válido no formato usuario/repositorio.'; return; }
    if (!token) { box.hidden = false; box.textContent = 'Cole o token do GitHub na seção Nova rodada. Ele não será salvo pelo visualizador.'; return; }
    const sourceRunId = String(state.manifest?.source_run_id ?? '');
    if (!/^\d+$/.test(sourceRunId)) {
      box.hidden = false;
      box.textContent = 'O manifesto ainda não identifica a execução WRF deste horário. Atualize os resultados do site antes de gerar uma sondagem de ponto.';
      return;
    }
    const tempo = entry.utc.replace(/\D/g, '').slice(0, 10);
    const lat = state.pick.lat.toFixed(4);
    const lon = state.pick.lon.toFixed(4);
    const nome = `sond_${tempo}_${lat}_${lon}_${Date.now().toString(36)}`;
    const botaoSondagem = $('#gerar-sondagem');
    botaoSondagem.disabled = true;
    showSondProgress(4, 'Enviando o pedido…', '');
    $('#fig').scrollIntoView({ block: 'start', behavior: 'smooth' });
    try {
      const response = await fetch(`https://api.github.com/repos/${repo}/actions/workflows/sondagem.yml/dispatches`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}`, Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', 'Content-Type': 'application/json' },
        body: JSON.stringify({ ref: 'main', inputs: { lat, lon, tempo, init: state.manifest?.init || '', source_run_id: sourceRunId, nome } }),
      });
      if (response.status !== 204) {
        const detail = await response.text();
        box.hidden = false;
        showSondProgress(100, 'O pedido não foi aceito.', 'bad');
        box.textContent = `O GitHub respondeu HTTP ${response.status}. Confira o token e se sondagem.yml está na branch main.\n${detail.slice(0, 400)}`;
        botaoSondagem.disabled = false;
        return;
      }
    } catch (error) {
      box.hidden = false;
      showSondProgress(100, 'Não foi possível enviar.', 'bad');
      box.textContent = `Não foi possível enviar a sondagem: ${error.message}.`;
      botaoSondagem.disabled = false;
      return;
    }
    const pedido = { id: Date.now(), lat: Number(lat), lon: Number(lon), tempo, nome, t0: Date.now() };
    state.pointWatch = pedido.id;
    showSondProgress(8, `Pedido enviado para ${lat}, ${lon}. A barra acompanha o GitHub.`, '');
    pollPointSounding(pedido);
  });

  $('#download-icon').addEventListener('click', () => dispatchRun('baixar'));
  $('#run-wrf').addEventListener('click', () => dispatchRun('baixar_e_rodar'));
  function eventDuration() {
    if ($('#event-duracao').value === 'custom') {
      const n = Number($('#event-duracao-custom').value);
      if (!Number.isFinite(n)) throw new Error('Informe a duração do evento em horas.');
      return n;
    }
    return Number($('#event-duracao').value);
  }
  function selectedEvent() {
    const date = $('#event-date').value;
    if (!date) throw new Error('Informe o início do evento.');
    const [year, month, day] = date.split('-').map(Number);
    const hours = eventDuration();
    const spinup = Number($('#event-spinup').value);
    const step = Number($('#event-step').value);
    if (hours < 3 || hours > 36) throw new Error('A duração do evento precisa ficar entre 3 e 36 horas.');
    if (![0, 3, 6, 12].includes(spinup)) throw new Error('O spin-up precisa ser 0, 3, 6 ou 12 horas.');
    const start = Date.UTC(year, month - 1, day, Number($('#event-hour').value));
    const end = start + hours * 3600000;
    if (hours + spinup > 36) throw new Error(`Com o spin-up são ${hours + spinup} h. O limite é 36 h para caber no GitHub.`);
    if (end > Date.now() - 6 * 86400000) throw new Error('O ERA5 atrasa cerca de 5 dias. Escolha um evento mais antigo.');
    if (start < Date.UTC(1940, 0, 1)) throw new Error('O ERA5 deste fluxo começa em 1940.');
    if (step <= 0 || hours / step > 120) throw new Error('São horários demais para plotar. Aumente o intervalo dos mapas.');
    return { start: isoHour(new Date(start)), end: isoHour(new Date(end)), step, hours, spinup };
  }
  function refreshEventSummary() {
    const el = $('#event-resumo');
    if (!el) return;
    try {
      const evento = selectedEvent();
      const maps = Math.floor(evento.hours / evento.step) + 1;
      el.textContent = `Evento de ${evento.start.replace('T', ' ')}Z até ${evento.end.replace('T', ' ')}Z (${evento.hours} h, ${maps} mapas, spin-up ${evento.spinup} h). O WRF em si não muda.`;
    } catch (error) {
      el.textContent = error.message;
    }
  }
  async function dispatchEvento() {
    const output = $('#event-output');
    output.hidden = false;
    const repo = repoName();
    const token = $('#token').value.trim();
    if (!repoValido(repo)) { output.textContent = 'Informe um repositório válido no formato usuario/repositorio.'; return; }
    if (!token) { output.textContent = 'Cole o token do GitHub na caixa Nova rodada. Ele não é guardado pela página.'; return; }
    let evento;
    try { evento = selectedEvent(); }
    catch (error) { output.textContent = error.message; return; }
    output.textContent = 'Enviando o evento ao GitHub Actions…';
    try {
      const response = await fetch(`https://api.github.com/repos/${repo}/actions/workflows/evento-era5.yml/dispatches`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}`, Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', 'Content-Type': 'application/json' },
        body: JSON.stringify({ ref: 'main', inputs: { ini: evento.start, fim: evento.end, passo_h: String(evento.step), spinup_h: String(evento.spinup) } }),
      });
      if (response.status === 204) {
        output.textContent = `Evento enviado (${evento.start}Z até ${evento.end}Z). A barra no topo acompanha este evento, sem trocar a previsão do dia. Quando terminar, ele aparece em Eventos salvos.`;
        state.eventLive = true;
        loadProgress({ evento: true });
        return;
      }
      const detail = await response.text();
      output.textContent = `O GitHub respondeu HTTP ${response.status}. Confira o token e se o segredo CDS_API_KEY está cadastrado.\n${detail.slice(0, 700)}`;
    } catch (error) {
      output.textContent = `Não foi possível enviar o evento: ${error.message}.`;
    }
  }
  $('#event-run').addEventListener('click', dispatchEvento);
  $('#duracao').addEventListener('change', () => {
    $('#duracao-custom').hidden = $('#duracao').value !== 'custom';
    refreshWindowSummary();
  });
  $('#event-duracao').addEventListener('change', () => {
    $('#event-duracao-custom').hidden = $('#event-duracao').value !== 'custom';
    refreshEventSummary();
  });
  for (const id of ['run-date', 'run-hour', 'valid-date', 'start-hour', 'duracao-custom', 'step-hour']) {
    $(`#${id}`).addEventListener('input', refreshWindowSummary);
    $(`#${id}`).addEventListener('change', refreshWindowSummary);
  }
  for (const id of ['event-date', 'event-hour', 'event-duracao-custom', 'event-step', 'event-spinup']) {
    $(`#${id}`).addEventListener('input', refreshEventSummary);
    $(`#${id}`).addEventListener('change', refreshEventSummary);
  }

  populateHours();
  refreshEventSummary();
  const runSettings = $('#run-settings');
  if (runSettings) runSettings.open = !telaEstreita();
  const remember = (key, value) => {
    try { return value === undefined ? sessionStorage.getItem(key) : sessionStorage.setItem(key, value); }
    catch { return null; }
  };
  // Limpa credencial legada salva pela versão anterior do visualizador nesta aba.
  try { sessionStorage.removeItem('tk'); } catch { /* storage pode estar bloqueado */ }
  const fromHost = location.hostname.endsWith('github.io')
    ? `${location.hostname.split('.')[0]}/${(location.pathname.split('/').filter(Boolean)[0] || '')}` : '';
  $('#repo').value = remember('rp') || (repoValido(fromHost) ? fromHost : 'adonaiiL/vale1km');
  // O token nunca é gravado em sessionStorage/localStorage; fica só na memória desta página.
  $('#token').value = '';
  $('#repo').addEventListener('change', () => remember('rp', $('#repo').value.trim()));
  const applyTheme = (theme) => {
    document.documentElement.dataset.theme = theme;
    $('#theme').textContent = theme === 'light' ? '☾' : '☀';
    $('#theme').title = theme === 'light' ? 'Tema escuro' : 'Tema claro';
    $('#theme').setAttribute('aria-label', theme === 'light' ? 'Ativar tema escuro' : 'Ativar tema claro');
    const themeMeta = document.querySelector('meta[name="theme-color"]');
    if (themeMeta) themeMeta.content = theme === 'light' ? '#eef1f4' : '#101923';
    remember('theme', theme);
  };
  $('#theme').addEventListener('click', () => applyTheme(document.documentElement.dataset.theme === 'light' ? 'dark' : 'light'));
  applyTheme(remember('theme') || 'dark');
  const today = new Date();
  $('#run-date').value = dateValue(today);
  const valid = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate() + 1));
  $('#valid-date').value = dateValue(valid);
  refreshWindowSummary();
  async function loadArchiveIndex() {
    const sel = $('#run-archive');
    if (!sel) return;
    try {
      const response = await fetch(`rodadas/indice.json?_=${Date.now()}`, { cache: 'no-store', credentials: 'same-origin' });
      if (!response.ok) return;
      const doc = await response.json();
      state.archives = (Array.isArray(doc.rodadas) ? doc.rodadas : []).filter(run => run && run.fonte === 'ERA5' && run.base);
    } catch { return; }
    const escolhida = sel.value;
    sel.replaceChildren();
    const atual = document.createElement('option');
    atual.value = '';
    atual.textContent = 'Previsão do dia';
    sel.appendChild(atual);
    for (const run of state.archives) {
      if (!run || !run.id || !run.base) continue;
      const option = document.createElement('option');
      option.value = run.id;
      option.textContent = run.rotulo || run.id;
      sel.appendChild(option);
    }
    if ([...sel.options].some(option => option.value === escolhida)) sel.value = escolhida;
  }
  $('#run-archive').addEventListener('change', () => {
    const run = state.archives.find(item => item.id === $('#run-archive').value);
    state.runBase = run && run.base ? run.base : '';
    state.signature = '';
    state.grade = null;
    state.gradeNome = '';
    state.showingPoint = false;
    loadManifest();
  });
  loadArchiveIndex();
  loadManifest();
  const acordar = () => {
    if (document.visibilityState === 'hidden') return;
    const agora = Date.now();
    if (state.acordou && agora - state.acordou < 8000) return;
    state.acordou = agora;
    loadManifest({ quiet: true });
    loadProgress();
  };
  const scheduleProgress = () => {
    const tick = async () => {
      const visible = document.visibilityState === 'visible';
      const esperando = state.progressBackoff && Date.now() < state.progressBackoff;
      if (visible && !esperando) await loadProgress();
      const token = $('#token').value.trim();
      const barra = $('#run-progress');
      const ativa = barra && !barra.hidden && !barra.classList.contains('ok') && !barra.classList.contains('bad');
      let wait = token ? 12000 : ativa ? 30000 : 60000;
      if (!visible) wait = Math.max(wait, 30000);
      if (esperando) wait = Math.max(wait, state.progressBackoff - Date.now());
      window.setTimeout(tick, wait);
    };
    tick();
  };
  scheduleProgress();
  window.setInterval(() => { if (document.visibilityState === 'visible') pintarEtas(); }, 1000);
  window.addEventListener('resize', () => { fitFigure(); syncPontoBox(); });
  if (window.ResizeObserver) new ResizeObserver(() => fitFigure()).observe($('#fig'));
  $('#resultado-img').addEventListener('load', () => {
    fitFigure();
    if (state.showingPoint) $('#sond-progress').hidden = true;
  });
  window.setInterval(() => { if (document.visibilityState === 'visible') loadManifest({ quiet: true }); }, POLL_MS);
  document.addEventListener('visibilitychange', acordar);
  window.addEventListener('pageshow', acordar);
  window.addEventListener('focus', acordar);

  const GIF_BITS = 12;
  const GIF_HSIZE = 5003;
  const GIF_MASKS = [0, 1, 3, 7, 15, 31, 63, 127, 255, 511, 1023, 2047, 4095, 8191, 16383, 32767, 65535];
  function lzwBytes(pixels, colorDepth) {
    const initCodeSize = Math.max(2, colorDepth);
    const gInit = initCodeSize + 1;
    const htab = new Int32Array(GIF_HSIZE);
    const codetab = new Int32Array(GIF_HSIZE);
    htab.fill(-1);
    const out = [initCodeSize];
    const accum = new Uint8Array(256);
    let curAcc = 0;
    let curBits = 0;
    let aCount = 0;
    let nBits = gInit;
    let maxcode = (1 << nBits) - 1;
    const clearCode = 1 << (gInit - 1);
    const eoi = clearCode + 1;
    let freeEnt = clearCode + 2;
    let clearFlg = false;
    let hshift = 0;
    for (let fcode = GIF_HSIZE; fcode < 65536; fcode *= 2) hshift += 1;
    hshift = 8 - hshift;
    const flush = (n) => {
      out.push(n);
      for (let i = 0; i < n; i += 1) out.push(accum[i]);
    };
    const output = (code) => {
      curAcc &= GIF_MASKS[curBits];
      if (curBits > 0) curAcc |= code << curBits;
      else curAcc = code;
      curBits += nBits;
      while (curBits >= 8) {
        accum[aCount] = curAcc & 255;
        aCount += 1;
        if (aCount >= 254) { flush(aCount); aCount = 0; }
        curAcc >>= 8;
        curBits -= 8;
      }
      if (freeEnt > maxcode || clearFlg) {
        if (clearFlg) {
          nBits = gInit;
          maxcode = (1 << nBits) - 1;
          clearFlg = false;
        } else {
          nBits += 1;
          maxcode = nBits === GIF_BITS ? (1 << nBits) : (1 << nBits) - 1;
        }
      }
      if (code === eoi) {
        while (curBits > 0) {
          accum[aCount] = curAcc & 255;
          aCount += 1;
          if (aCount >= 254) { flush(aCount); aCount = 0; }
          curAcc >>= 8;
          curBits -= 8;
        }
        if (aCount > 0) { flush(aCount); aCount = 0; }
      }
    };
    output(clearCode);
    let ent = pixels[0];
    for (let idx = 1; idx < pixels.length; idx += 1) {
      const c = pixels[idx];
      const fcode = (c << GIF_BITS) + ent;
      let i = ((c << hshift) ^ ent) % GIF_HSIZE;
      if (i < 0) i += GIF_HSIZE;
      if (htab[i] === fcode) { ent = codetab[i]; continue; }
      const disp = i === 0 ? 1 : GIF_HSIZE - i;
      while (htab[i] >= 0) {
        i -= disp;
        if (i < 0) i += GIF_HSIZE;
        if (htab[i] === fcode) { ent = codetab[i]; break; }
      }
      if (htab[i] === fcode) continue;
      output(ent);
      ent = c;
      if (freeEnt < (1 << GIF_BITS)) {
        codetab[i] = freeEnt;
        freeEnt += 1;
        htab[i] = fcode;
      } else {
        htab.fill(-1);
        freeEnt = clearCode + 2;
        clearFlg = true;
        output(clearCode);
      }
    }
    output(ent);
    output(eoi);
    out.push(0);
    return out;
  }
  function quantize(rgba, maxColors) {
    const hist = new Map();
    for (let i = 0; i < rgba.length; i += 4) {
      const r = rgba[i] & 248;
      const g = rgba[i + 1] & 248;
      const b = rgba[i + 2] & 248;
      const key = (r << 16) | (g << 8) | b;
      hist.set(key, (hist.get(key) || 0) + 1);
    }
    let colors = [];
    for (const [k, c] of hist) colors.push({ r: (k >> 16) & 255, g: (k >> 8) & 255, b: k & 255, c });
    if (!colors.length) colors = [{ r: 0, g: 0, b: 0, c: 1 }];
    const rangeOf = (box) => {
      let r0 = 255, r1 = 0, g0 = 255, g1 = 0, b0 = 255, b1 = 0, n = 0;
      for (const p of box) {
        if (p.r < r0) r0 = p.r;
        if (p.r > r1) r1 = p.r;
        if (p.g < g0) g0 = p.g;
        if (p.g > g1) g1 = p.g;
        if (p.b < b0) b0 = p.b;
        if (p.b > b1) b1 = p.b;
        n += p.c;
      }
      const rs = r1 - r0, gs = g1 - g0, bs = b1 - b0;
      let ch = 'r', span = rs;
      if (gs >= span) { ch = 'g'; span = gs; }
      if (bs >= span) { ch = 'b'; span = bs; }
      return { ch, span, n };
    };
    const boxes = [colors];
    while (boxes.length < maxColors) {
      let bi = -1, best = -1;
      for (let i = 0; i < boxes.length; i += 1) {
        if (boxes[i].length < 2) continue;
        const info = rangeOf(boxes[i]);
        const score = info.span * info.n;
        if (score > best) { best = score; bi = i; }
      }
      if (bi < 0) break;
      const box = boxes.splice(bi, 1)[0];
      const ch = rangeOf(box).ch;
      box.sort((p, q) => p[ch] - q[ch]);
      let total = 0;
      for (const p of box) total += p.c;
      let half = 0;
      let mid = box.length - 1;
      for (let i = 0; i < box.length - 1; i += 1) {
        half += box[i].c;
        if (half >= total / 2) { mid = i + 1; break; }
      }
      boxes.push(box.slice(0, mid), box.slice(mid));
    }
    const pal = [];
    for (const box of boxes) {
      let r = 0, g = 0, b = 0, c = 0;
      for (const p of box) { r += p.r * p.c; g += p.g * p.c; b += p.b * p.c; c += p.c; }
      pal.push([Math.round(r / c), Math.round(g / c), Math.round(b / c)]);
    }
    while (pal.length < maxColors) pal.push(pal[pal.length - 1] || [0, 0, 0]);
    return pal;
  }
  function applyPalette(rgba, pal) {
    const cache = new Map();
    const idx = new Uint8Array(rgba.length >> 2);
    let p = 0;
    for (let i = 0; i < rgba.length; i += 4) {
      const key = (rgba[i] << 16) | (rgba[i + 1] << 8) | rgba[i + 2];
      let c = cache.get(key);
      if (c === undefined) {
        let best = 0;
        let bestd = Infinity;
        const r = rgba[i], g = rgba[i + 1], b = rgba[i + 2];
        for (let j = 0; j < pal.length; j += 1) {
          const dr = r - pal[j][0], dg = g - pal[j][1], db = b - pal[j][2];
          const d = dr * dr + dg * dg + db * db;
          if (d < bestd) { bestd = d; best = j; if (!d) break; }
        }
        c = best;
        cache.set(key, c);
      }
      idx[p] = c;
      p += 1;
    }
    return idx;
  }
  function gifFrameBytes(rgba, w, h, delayCs) {
    const pal = quantize(rgba, 256);
    const idx = applyPalette(rgba, pal);
    const a = [
      0x21, 0xf9, 0x04, 0x08, delayCs & 255, (delayCs >> 8) & 255, 0, 0,
      0x2c, 0, 0, 0, 0, w & 255, (w >> 8) & 255, h & 255, (h >> 8) & 255, 0x87,
    ];
    for (const [r, g, b] of pal) a.push(r, g, b);
    for (const byte of lzwBytes(idx, 8)) a.push(byte);
    return Uint8Array.from(a);
  }
  function gifHeader(w, h) {
    return Uint8Array.from([
      0x47, 0x49, 0x46, 0x38, 0x39, 0x61,
      w & 255, (w >> 8) & 255, h & 255, (h >> 8) & 255, 0, 0, 0,
      0x21, 0xff, 0x0b,
      0x4e, 0x45, 0x54, 0x53, 0x43, 0x41, 0x50, 0x45, 0x32, 0x2e, 0x30,
      0x03, 0x01, 0, 0, 0,
    ]);
  }
  function concatBytes(parts) {
    let n = 0;
    for (const part of parts) n += part.length;
    const all = new Uint8Array(n);
    let offset = 0;
    for (const part of parts) { all.set(part, offset); offset += part.length; }
    return all;
  }
  async function loadBitmap(url) {
    const response = await fetch(url, { cache: 'force-cache', credentials: 'same-origin' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const blob = await response.blob();
    if (typeof createImageBitmap === 'function') return createImageBitmap(blob);
    const img = new Image();
    const objectUrl = URL.createObjectURL(blob);
    try {
      await new Promise((resolve, reject) => {
        img.onload = resolve;
        img.onerror = () => reject(new Error('imagem inválida'));
        img.src = objectUrl;
      });
    } finally {
      URL.revokeObjectURL(objectUrl);
    }
    return img;
  }
  function sequenceFrames() {
    const times = state.manifest?.tempos || [];
    return times.map((entry, index) => {
      const file = state.tab === 'sondagem' ? entry?.sondagens?.[state.point] : entry?.mapas?.[state.product];
      return file ? { index, file, label: `${fmtDate(entry.utc)} ${utcHour(entry.utc)}Z` } : null;
    }).filter(Boolean);
  }
  function fillGifSelects() {
    const ini = $('#gif-ini');
    const fim = $('#gif-fim');
    if (!ini || !fim) return;
    const prevIni = ini.value;
    const prevFim = fim.value;
    const frames = sequenceFrames();
    ini.replaceChildren();
    fim.replaceChildren();
    for (const frame of frames) {
      for (const select of [ini, fim]) {
        const option = document.createElement('option');
        option.value = String(frame.index);
        option.textContent = frame.label;
        select.appendChild(option);
      }
    }
    if (!frames.length) return;
    ini.value = [...ini.options].some((option) => option.value === prevIni) ? prevIni : String(frames[0].index);
    fim.value = [...fim.options].some((option) => option.value === prevFim) ? prevFim : String(frames[frames.length - 1].index);
  }
  async function downloadGif() {
    const status = $('#gif-status');
    const button = $('#gif-go');
    const frames = sequenceFrames();
    if (!frames.length) { status.textContent = 'Não há imagens deste parâmetro para animar.'; return; }
    let start = Number($('#gif-ini').value);
    let end = Number($('#gif-fim').value);
    if (!Number.isFinite(start) || !Number.isFinite(end)) { status.textContent = 'Escolha a imagem inicial e a final.'; return; }
    if (end < start) [start, end] = [end, start];
    const chosen = frames.filter((frame) => frame.index >= start && frame.index <= end);
    if (!chosen.length) { status.textContent = 'Não há imagens entre esses horários.'; return; }
    const seconds = Number($('#gif-delay').value);
    if (!Number.isFinite(seconds) || seconds < 0.1 || seconds > 5) {
      status.textContent = 'O tempo por imagem fica entre 0,1 e 5 segundos.';
      return;
    }
    const delayCs = Math.max(2, Math.min(500, Math.round(seconds * 100)));
    button.disabled = true;
    $('#gif-toggle').disabled = true;
    try {
      const first = await loadBitmap(fileUrl(chosen[0].file, state.version));
      const scale = Math.min(1, 640 / Math.max(first.width, first.height));
      const w = Math.max(1, Math.round(first.width * scale));
      const h = Math.max(1, Math.round(first.height * scale));
      const canvas = document.createElement('canvas');
      canvas.width = w;
      canvas.height = h;
      const ctx = canvas.getContext('2d', { willReadFrequently: true });
      const parts = [gifHeader(w, h)];
      const paint = (bitmap) => {
        ctx.drawImage(bitmap, 0, 0, w, h);
        return ctx.getImageData(0, 0, w, h).data;
      };
      status.textContent = `Montando o GIF… 1/${chosen.length}`;
      parts.push(gifFrameBytes(paint(first), w, h, delayCs));
      first.close?.();
      for (let i = 1; i < chosen.length; i += 1) {
        status.textContent = `Montando o GIF… ${i + 1}/${chosen.length}`;
        await new Promise((resolve) => setTimeout(resolve, 0));
        const bitmap = await loadBitmap(fileUrl(chosen[i].file, state.version));
        parts.push(gifFrameBytes(paint(bitmap), w, h, delayCs));
        bitmap.close?.();
      }
      parts.push(Uint8Array.of(0x3b));
      const blob = new Blob([concatBytes(parts)], { type: 'image/gif' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      const tag = state.tab === 'sondagem' ? state.point : state.product;
      link.href = url;
      link.download = `vale1km_${tag}.gif`;
      link.rel = 'noopener';
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 8000);
      const tempo = seconds.toLocaleString('pt-BR', { maximumFractionDigits: 1 });
      status.textContent = `GIF baixado: ${chosen.length} ${chosen.length === 1 ? 'imagem' : 'imagens'}, ${tempo} s cada.`;
    } catch (error) {
      status.textContent = `Não foi possível montar o GIF (${error.message}).`;
    } finally {
      button.disabled = false;
      $('#gif-toggle').disabled = false;
    }
  }
  $('#gif-toggle').addEventListener('click', () => {
    const box = $('#gifbox');
    box.hidden = !box.hidden;
    const open = !box.hidden;
    $('#gif-toggle').setAttribute('aria-expanded', String(open));
    $('#gif-toggle').classList.toggle('on', open);
    if (open) fillGifSelects();
  });
  $('#gif-go').addEventListener('click', () => { if (!$('#gif-go').disabled) downloadGif(); });

})();
