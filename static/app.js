const palette = {
  population: "#1976a3",
  cumulative: "#e5622d",
  deaths: "#263b34",
  grid: "#dedbd2",
  axis: "#8d938d",
  ink: "#15211d",
  projection: "#e5622d",
};

const state = {
  population: [],
  models: [],
  trajectory: [],
  fits: [],
  modelId: "prb_2022",
  visible: { population: true, cumulative: true, deaths: true },
  logarithmic: false,
  bounds: { xMin: -10000, xMax: 2100, yMin: 0, yMax: 130_000_000_000 },
  pointer: null,
  dragging: false,
  dragStart: null,
};

const presets = {
  deep: [-300000, 2100],
  civilization: [-10000, 2100],
  modern: [1800, 2030],
  future: [2022, 2100],
};

const canvas = document.querySelector("#graph");
const frame = document.querySelector("#graph-frame");
const context = canvas.getContext("2d");
const tooltip = document.querySelector("#tooltip");
const modelSelect = document.querySelector("#model-select");
const loadingState = document.querySelector("#loading");
let loadingTrack = loadingState?.querySelector(".loading-track") || null;
let loadingProgress = loadingState?.querySelector("#loading-progress") || null;
let loadingMessage = loadingState?.querySelector("#loading-message") || null;
let completedLoads = 0;

function ensureLoadingElements() {
  if (!loadingState || (loadingTrack && loadingProgress)) return;

  loadingTrack = document.createElement("div");
  loadingTrack.className = "loading-track";
  loadingTrack.setAttribute("role", "progressbar");
  loadingTrack.setAttribute("aria-label", "Loading population data");
  loadingTrack.setAttribute("aria-valuemin", "0");
  loadingTrack.setAttribute("aria-valuemax", "100");
  loadingTrack.setAttribute("aria-valuenow", "8");

  loadingProgress = document.createElement("i");
  loadingProgress.id = "loading-progress";
  loadingTrack.append(loadingProgress);
  loadingState.append(loadingTrack);
}

function setLoadingProgress(value, message) {
  ensureLoadingElements();
  const bounded = Math.max(0, Math.min(100, value));
  if (loadingProgress) loadingProgress.style.width = `${bounded}%`;
  if (loadingTrack) loadingTrack.setAttribute("aria-valuenow", String(bounded));
  if (message && loadingMessage) loadingMessage.textContent = message;
}

async function fetchDataset(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`Data API unavailable (${response.status})`);
  const payload = await response.json();
  completedLoads += 1;
  setLoadingProgress(8 + completedLoads * 21, `Loading datasets… ${completedLoads} of 4`);
  return payload;
}

function formatYear(year) {
  if (year < 0) return `${Math.abs(Math.round(year)).toLocaleString()} BCE`;
  if (year === 0) return "Year 0*";
  return `${Math.round(year).toLocaleString()} CE`;
}

function compactNumber(value) {
  if (value == null || Number.isNaN(value)) return "—";
  const absolute = Math.abs(value);
  if (absolute >= 1e9) return `${(value / 1e9).toFixed(absolute >= 1e11 ? 1 : 2)}B`;
  if (absolute >= 1e6) return `${(value / 1e6).toFixed(1)}M`;
  if (absolute >= 1e3) return `${(value / 1e3).toFixed(1)}K`;
  return Math.round(value).toLocaleString();
}

function selectedModel() {
  return state.models.find((model) => model.model_id === state.modelId) || state.models[0];
}

function modelSeries(metric) {
  let points = selectedModel()?.points || [];
  if (state.modelId === "prb_2022") {
    points = points.filter((point) => point.source_status !== "projection");
  }
  const key = metric === "cumulative" ? "cumulative_births" : "cumulative_deaths";
  return points.filter((point) => point[key] != null).map((point) => ({
    year: point.year,
    value: point[key],
    status: point.source_status,
    dateLabel: point.date_label,
    raw: point,
  }));
}

function selectedFit(quantity, modelId = state.modelId) {
  return state.fits.find((fit) => fit.quantity === quantity && fit.model_id === modelId);
}

function evaluateSegment(segment, year) {
  const t = (year - segment.start_year) / (segment.end_year - segment.start_year);
  return segment.coefficient_a
    + segment.coefficient_b * t
    + segment.coefficient_c * t * t
    + segment.coefficient_d * t * t * t;
}

function sampleFit(fit, subdivisions = 10) {
  if (!fit) return [];
  const points = [];
  fit.segments.forEach((segment, segmentIndex) => {
    for (let step = segmentIndex === 0 ? 0 : 1; step <= subdivisions; step += 1) {
      const year = segment.start_year + (segment.end_year - segment.start_year) * step / subdivisions;
      points.push({ year, value: evaluateSegment(segment, year), status: "historical_function" });
    }
  });
  return points;
}

function fitSeries(quantity) {
  const fit = selectedFit(quantity);
  const rawMetric = quantity === "cumulative_births" ? "cumulative" : "deaths";
  const fitPoints = sampleFit(fit);
  return {
    points: fitPoints.length ? fitPoints : modelSeries(rawMetric),
    anchorYears: fit?.anchor_years,
    markers: modelSeries(rawMetric),
  };
}

function trajectorySeries(metric) {
  const key = metric === "cumulative" ? "cumulative_births" : "cumulative_deaths";
  return state.trajectory.map((point) => ({ year: point.year, value: point[key], status: point.population_status, raw: point }));
}

function visibleSeries() {
  const series = [];
  if (state.visible.population) {
    const populationFit = state.fits.find((fit) => fit.quantity === "population" && fit.model_id == null);
    const historical = sampleFit(populationFit, 4);
    series.push({
      id: "population",
      color: palette.population,
      width: 2.4,
      points: historical.length ? historical : state.population,
      anchorYears: populationFit?.anchor_years,
    });
    if (populationFit) {
      const future = state.population.filter((point) => point.year >= populationFit.end_year);
      series.push({ id: "population-future", color: palette.population, width: 2, points: future, dashed: true });
    }
  }
  if (state.visible.cumulative) {
    const fitted = fitSeries("cumulative_births");
    series.push({ id: "cumulative", color: palette.cumulative, width: 2.6, ...fitted });
    if (state.modelId === "prb_2022") series.push({ id: "cumulative-future", color: palette.cumulative, width: 2.2, points: trajectorySeries("cumulative"), dashed: true });
  }
  if (state.visible.deaths) {
    const fitted = fitSeries("cumulative_deaths");
    series.push({ id: "deaths", color: palette.deaths, width: 2.1, ...fitted });
    if (state.modelId === "prb_2022") series.push({ id: "deaths-future", color: palette.deaths, width: 1.8, points: trajectorySeries("deaths"), dashed: true });
  }
  return series;
}

function activeDataYears() {
  const years = new Set();
  visibleSeries().forEach((series) => {
    if (series.anchorYears) {
      series.anchorYears.forEach((year) => years.add(year));
    } else {
      series.points.forEach((point) => {
        if (Number.isFinite(point.year) && Number.isFinite(point.value)) years.add(point.year);
      });
    }
  });

  // Keep navigation usable if every expression has been switched off.
  if (years.size < 2) {
    state.population.forEach((point) => years.add(point.year));
  }
  return [...years].sort((left, right) => left - right);
}

function constrainXBounds(proposedMin, proposedMax) {
  const years = activeDataYears();
  if (years.length < 2) return [proposedMin, proposedMax];

  const dataMin = years[0];
  const dataMax = years[years.length - 1];
  const dataSpan = dataMax - dataMin;
  let xMin = proposedMin;
  let xMax = proposedMax;
  let span = xMax - xMin;

  if (!Number.isFinite(span) || span <= 0 || span >= dataSpan) return [dataMin, dataMax];

  if (xMin < dataMin) {
    xMax += dataMin - xMin;
    xMin = dataMin;
  }
  if (xMax > dataMax) {
    xMin -= xMax - dataMax;
    xMax = dataMax;
  }
  xMin = Math.max(dataMin, xMin);
  xMax = Math.min(dataMax, xMax);

  const visibleYears = years.filter((year) => year >= xMin && year <= xMax);
  if (visibleYears.length >= 2) return [xMin, xMax];

  // Find the nearest adjacent pair to the intended viewport center. This pair
  // defines the tightest meaningful horizontal view for the loaded series.
  const center = (xMin + xMax) / 2;
  let insertion = years.findIndex((year) => year >= center);
  if (insertion === -1) insertion = years.length - 1;

  const candidatePairs = [];
  if (insertion > 0) candidatePairs.push([years[insertion - 1], years[insertion]]);
  if (insertion < years.length - 1) candidatePairs.push([years[insertion], years[insertion + 1]]);
  const pair = candidatePairs.sort((left, right) => {
    const leftDistance = Math.abs((left[0] + left[1]) / 2 - center);
    const rightDistance = Math.abs((right[0] + right[1]) / 2 - center);
    return leftDistance - rightDistance;
  })[0] || [dataMin, dataMax];

  const pairSpan = pair[1] - pair[0];
  const padding = Math.max(pairSpan * 0.04, dataSpan * 1e-9);
  xMin = Math.max(dataMin, pair[0] - padding);
  xMax = Math.min(dataMax, pair[1] + padding);
  span = xMax - xMin;

  if (span <= 0) return [dataMin, dataMax];
  return [xMin, xMax];
}

function applyXBounds(proposedMin, proposedMax) {
  [state.bounds.xMin, state.bounds.xMax] = constrainXBounds(proposedMin, proposedMax);
}

function plotBox() {
  return { left: 66, right: canvas.clientWidth - 22, top: 27, bottom: canvas.clientHeight - 42 };
}

function xToPixel(year) {
  const box = plotBox();
  return box.left + (year - state.bounds.xMin) / (state.bounds.xMax - state.bounds.xMin) * (box.right - box.left);
}

function pixelToX(pixel) {
  const box = plotBox();
  return state.bounds.xMin + (pixel - box.left) / (box.right - box.left) * (state.bounds.xMax - state.bounds.xMin);
}

function normalizedY(value) {
  if (!state.logarithmic) return (value - state.bounds.yMin) / (state.bounds.yMax - state.bounds.yMin);
  const floor = 1000;
  const minimum = Math.log10(Math.max(floor, state.bounds.yMin || floor));
  const maximum = Math.log10(Math.max(floor * 10, state.bounds.yMax));
  return (Math.log10(Math.max(floor, value)) - minimum) / (maximum - minimum);
}

function yToPixel(value) {
  const box = plotBox();
  return box.bottom - normalizedY(value) * (box.bottom - box.top);
}

function niceStep(span, target = 8) {
  const rough = span / target;
  const power = 10 ** Math.floor(Math.log10(rough));
  const fraction = rough / power;
  const nice = fraction < 1.5 ? 1 : fraction < 3 ? 2 : fraction < 7 ? 5 : 10;
  return nice * power;
}

function drawGrid() {
  const box = plotBox();
  context.save();
  context.lineWidth = 1;
  context.font = '10px "DM Mono", monospace';
  context.fillStyle = palette.axis;
  context.strokeStyle = palette.grid;

  const xStep = niceStep(state.bounds.xMax - state.bounds.xMin, 7);
  const xStart = Math.ceil(state.bounds.xMin / xStep) * xStep;
  for (let year = xStart; year <= state.bounds.xMax; year += xStep) {
    const x = xToPixel(year);
    context.beginPath(); context.moveTo(x, box.top); context.lineTo(x, box.bottom); context.stroke();
    context.textAlign = "center";
    context.fillText(formatYear(year), x, box.bottom + 22);
  }

  if (state.logarithmic) {
    const minPower = Math.floor(Math.log10(Math.max(1000, state.bounds.yMin || 1000)));
    const maxPower = Math.ceil(Math.log10(state.bounds.yMax));
    for (let power = minPower; power <= maxPower; power += 1) {
      const value = 10 ** power;
      const y = yToPixel(value);
      context.beginPath(); context.moveTo(box.left, y); context.lineTo(box.right, y); context.stroke();
      context.textAlign = "right";
      context.fillText(compactNumber(value), box.left - 10, y + 3);
    }
  } else {
    const yStep = niceStep(state.bounds.yMax - state.bounds.yMin, 6);
    const yStart = Math.max(0, Math.ceil(state.bounds.yMin / yStep) * yStep);
    for (let value = yStart; value <= state.bounds.yMax; value += yStep) {
      const y = yToPixel(value);
      context.beginPath(); context.moveTo(box.left, y); context.lineTo(box.right, y); context.stroke();
      context.textAlign = "right";
      context.fillText(compactNumber(value), box.left - 10, y + 3);
    }
  }

  context.strokeStyle = palette.axis;
  context.beginPath(); context.moveTo(box.left, box.top); context.lineTo(box.left, box.bottom); context.lineTo(box.right, box.bottom); context.stroke();
  context.restore();
}

function drawSeries(series) {
  const box = plotBox();
  const points = series.points.filter((point) => point.year >= state.bounds.xMin && point.year <= state.bounds.xMax && point.value > 0);
  if (!points.length) return;

  context.save();
  context.beginPath();
  context.rect(box.left, box.top, box.right - box.left, box.bottom - box.top);
  context.clip();
  context.strokeStyle = series.color;
  context.lineWidth = series.width;
  context.lineJoin = "round";
  context.lineCap = "round";
  context.setLineDash(series.dashed ? [7, 6] : []);
  context.beginPath();
  points.forEach((point, index) => {
    const x = xToPixel(point.year);
    const y = yToPixel(point.value);
    if (index === 0) context.moveTo(x, y); else context.lineTo(x, y);
  });
  context.stroke();

  if (series.markers) {
    context.setLineDash([]);
    context.fillStyle = "#fbfaf6";
    context.strokeStyle = series.color;
    context.lineWidth = 1.7;
    series.markers.filter((point) => point.year >= state.bounds.xMin && point.year <= state.bounds.xMax && point.value > 0).forEach((point) => {
      const x = xToPixel(point.year);
      const y = yToPixel(point.value);
      context.beginPath(); context.arc(x, y, 3.6, 0, Math.PI * 2); context.fill(); context.stroke();
    });
  }
  context.restore();
}

function nearestPoint(series, targetYear) {
  let nearest = null;
  let distance = Infinity;
  for (const point of series) {
    const current = Math.abs(point.year - targetYear);
    if (current < distance) { nearest = point; distance = current; }
  }
  return nearest;
}

function drawPointer() {
  if (!state.pointer) return;
  const box = plotBox();
  const year = pixelToX(state.pointer.x);
  if (year < state.bounds.xMin || year > state.bounds.xMax) return;
  const x = xToPixel(year);
  context.save();
  context.strokeStyle = "rgba(21,33,29,.3)";
  context.setLineDash([3, 4]);
  context.beginPath(); context.moveTo(x, box.top); context.lineTo(x, box.bottom); context.stroke();
  context.restore();

  const modelPoint = nearestPoint(selectedModel()?.points || [], year);
  const populationPoint = nearestPoint(state.population, year);
  const chosen = modelPoint && Math.abs(modelPoint.year - year) < Math.abs((populationPoint?.year ?? Infinity) - year) ? modelPoint : populationPoint;
  if (!chosen) return;
  tooltip.hidden = false;
  tooltip.style.left = `${Math.min(canvas.clientWidth - 155, Math.max(75, state.pointer.x + 13))}px`;
  tooltip.style.top = `${Math.max(12, state.pointer.y - 30)}px`;
  tooltip.innerHTML = `<strong>${formatYear(chosen.year)}</strong><br>${modelPoint ? selectedModel().name : "Population evidence"}`;
}

function render() {
  const dpr = window.devicePixelRatio || 1;
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
  }
  context.setTransform(dpr, 0, 0, dpr, 0, 0);
  context.clearRect(0, 0, width, height);
  drawGrid();
  visibleSeries().forEach(drawSeries);
  drawPointer();
}

function setBounds(xMin, xMax) {
  applyXBounds(xMin, xMax);
  state.bounds.yMin = 0;
  state.bounds.yMax = 130_000_000_000;
  render();
}

function updateReadout(point) {
  if (!point) return;
  const alive = point.population_alive;
  const born = point.cumulative_births;
  const dead = point.cumulative_deaths ?? (born != null && alive != null ? born - alive : null);
  document.querySelector("#readout-year").textContent = point.date_label || formatYear(point.year);
  document.querySelector("#alive-value").textContent = compactNumber(alive);
  document.querySelector("#born-value").textContent = compactNumber(born);
  document.querySelector("#dead-value").textContent = compactNumber(dead);
  document.querySelector("#percent-value").textContent = point.percent_dead == null ? "—" : `${point.percent_dead.toFixed(2)}%`;
  document.querySelector("#readout-note").textContent = point.derivation || `${selectedModel().name} published checkpoint`;
}

async function loadSources() {
  const response = await fetch("/api/sources");
  const sources = await response.json();
  document.querySelector("#sources-list").innerHTML = sources.map((source) => `
    <article class="source-item">
      <h3>${source.title} ${source.publication_year ? `(${source.publication_year})` : ""}</h3>
      <p>${source.authors_or_organization}</p>
      <p>${source.notes || ""}</p>
      <a href="${source.url}" target="_blank" rel="noreferrer">Open source ↗</a>
    </article>`).join("");
}

async function initialize() {
  try {
    setLoadingProgress(8, "Loading 117,000 years of humanity…");
    const [populationPayload, modelsPayload, trajectoryPayload, functionsPayload] = await Promise.all([
      fetchDataset("/api/population"),
      fetchDataset("/api/cumulative-models"),
      fetchDataset("/api/trajectory"),
      fetchDataset("/api/historical-functions"),
    ]);
    state.population = populationPayload.points;
    state.models = modelsPayload;
    state.trajectory = trajectoryPayload.points;
    state.fits = functionsPayload.fits;
    modelSelect.innerHTML = state.models.map((model) => `<option value="${model.model_id}">${model.name}</option>`).join("");
    modelSelect.value = state.modelId;
    updateReadout(state.trajectory[0]);
    setLoadingProgress(100, "Preparing the graph…");
    render();
    window.setTimeout(() => { loadingState.hidden = true; }, 220);
  } catch (error) {
    loadingState.innerHTML = `<strong>Could not load the database.</strong> ${error.message}`;
  }
}

document.querySelectorAll(".visibility-toggle").forEach((button) => {
  button.addEventListener("click", () => {
    const card = button.closest(".expression-card");
    const id = card.dataset.series;
    state.visible[id] = !state.visible[id];
    card.classList.toggle("active", state.visible[id]);
    button.setAttribute("aria-pressed", String(state.visible[id]));
    applyXBounds(state.bounds.xMin, state.bounds.xMax);
    render();
  });
});

modelSelect.addEventListener("change", () => {
  state.modelId = modelSelect.value;
  const model = selectedModel();
  updateReadout(model.points[model.points.length - 1]);
  applyXBounds(state.bounds.xMin, state.bounds.xMax);
  render();
});

document.querySelectorAll("[data-range]").forEach((button) => {
  button.addEventListener("click", () => {
    document.querySelectorAll("[data-range]").forEach((item) => item.classList.remove("selected"));
    button.classList.add("selected");
    setBounds(...presets[button.dataset.range]);
  });
});

document.querySelector("#scale-button").addEventListener("click", (event) => {
  state.logarithmic = !state.logarithmic;
  event.currentTarget.textContent = state.logarithmic ? "Log Y" : "Linear Y";
  event.currentTarget.classList.toggle("selected", state.logarithmic);
  render();
});

document.querySelector("#reset-button").addEventListener("click", () => setBounds(...presets.civilization));

canvas.addEventListener("pointerdown", (event) => {
  state.dragging = true;
  state.dragStart = { x: event.offsetX, xMin: state.bounds.xMin, xMax: state.bounds.xMax };
  canvas.classList.add("dragging");
  canvas.setPointerCapture(event.pointerId);
});

canvas.addEventListener("pointermove", (event) => {
  state.pointer = { x: event.offsetX, y: event.offsetY };
  if (state.dragging) {
    const box = plotBox();
    const yearPerPixel = (state.dragStart.xMax - state.dragStart.xMin) / (box.right - box.left);
    const shift = (event.offsetX - state.dragStart.x) * yearPerPixel;
    applyXBounds(state.dragStart.xMin - shift, state.dragStart.xMax - shift);
  }
  render();
});

canvas.addEventListener("pointerup", (event) => {
  state.dragging = false;
  canvas.classList.remove("dragging");
  canvas.releasePointerCapture(event.pointerId);
  const year = pixelToX(event.offsetX);
  const modelPoint = nearestPoint(selectedModel()?.points || [], year);
  const trajectoryPoint = state.modelId === "prb_2022" ? nearestPoint(state.trajectory, year) : null;
  const selected = trajectoryPoint && Math.abs(trajectoryPoint.year - year) < Math.abs((modelPoint?.year ?? Infinity) - year) ? trajectoryPoint : modelPoint;
  updateReadout(selected);
});

canvas.addEventListener("pointerleave", () => { if (!state.dragging) { state.pointer = null; tooltip.hidden = true; render(); } });

canvas.addEventListener("wheel", (event) => {
  event.preventDefault();
  const focus = pixelToX(event.offsetX);
  const factor = event.deltaY > 0 ? 1.18 : 0.84;
  const left = focus - state.bounds.xMin;
  const right = state.bounds.xMax - focus;
  applyXBounds(focus - left * factor, focus + right * factor);
  render();
}, { passive: false });

const sourcesDialog = document.querySelector("#sources-dialog");
document.querySelector("#sources-button").addEventListener("click", async () => { await loadSources(); sourcesDialog.showModal(); });
document.querySelector("#close-sources").addEventListener("click", () => sourcesDialog.close());
sourcesDialog.addEventListener("click", (event) => { if (event.target === sourcesDialog) sourcesDialog.close(); });

const scenarioForm = document.querySelector("#scenario-form");
const scenarioType = document.querySelector("#scenario-type");
const scenarioDuration = document.querySelector("#scenario-duration");
const scenarioList = document.querySelector("#scenario-list");
const scenarioCount = document.querySelector("#scenario-count");
const scenarioOffset = document.querySelector("#scenario-offset");
const scenarioConstraint = document.querySelector("#scenario-constraint");
const scenarioBaseYear = new Date().getFullYear();
let scenarioDrafts = [];
let scenarioDraftSequence = 0;

document.querySelector("#scenario-base-year").textContent = `From ${scenarioBaseYear}`;

function showScenarioConstraint(message = "") {
  scenarioConstraint.textContent = message;
  scenarioConstraint.hidden = !message;
}

function renderScenarioDrafts() {
  const ordered = [...scenarioDrafts].sort((left, right) => left.offset - right.offset || left.id - right.id);
  scenarioCount.textContent = `${ordered.length} ${ordered.length === 1 ? "draft" : "drafts"}`;
  if (!ordered.length) {
    scenarioList.innerHTML = '<p class="scenario-empty">No future events added.</p>';
  } else {
    scenarioList.innerHTML = ordered.map((draft) => `
      <article class="scenario-draft${draft.terminal ? " terminal" : ""}">
        <strong>${draft.label}</strong>
        <p class="scenario-start">Starts in ${(scenarioBaseYear + draft.offset).toLocaleString()} CE</p>
        <p>+${draft.offset.toLocaleString()} years · lasts ${draft.duration.toLocaleString()} ${draft.duration === 1 ? "year" : "years"}${draft.terminal ? " · timeline ends" : ""}</p>
        <button class="scenario-remove" type="button" data-draft-id="${draft.id}" aria-label="Remove ${draft.label}">×</button>
      </article>`).join("");
  }

  const extinction = scenarioDrafts.find((draft) => draft.terminal);
  scenarioOffset.max = extinction ? String(Math.max(1, extinction.offset - 1)) : "10000";
  if (extinction && Number(scenarioOffset.value) >= extinction.offset) {
    scenarioOffset.value = Math.max(1, extinction.offset - 1);
  }
}

scenarioType.addEventListener("change", () => {
  scenarioDuration.value = scenarioType.selectedOptions[0].dataset.duration;
  showScenarioConstraint();
});

scenarioForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const offset = Number(scenarioOffset.value);
  const duration = Number(scenarioDuration.value);
  const label = scenarioType.selectedOptions[0].textContent;
  const terminal = scenarioType.value === "total-extinction";
  if (!Number.isFinite(offset) || !Number.isFinite(duration) || offset < 1 || duration < 1) return;

  const extinction = scenarioDrafts.find((draft) => draft.terminal);
  if (extinction && offset >= extinction.offset) {
    showScenarioConstraint(`The timeline ends in ${(scenarioBaseYear + extinction.offset).toLocaleString()} CE. Choose an earlier start year.`);
    return;
  }
  if (terminal && scenarioDrafts.some((draft) => draft.offset >= offset)) {
    showScenarioConstraint("Move or remove events at or after this extinction year first.");
    return;
  }

  scenarioDraftSequence += 1;
  scenarioDrafts.push({ id: scenarioDraftSequence, type: scenarioType.value, label, offset, duration, terminal });
  showScenarioConstraint(terminal ? `Timeline capped at ${(scenarioBaseYear + offset).toLocaleString()} CE.` : "");
  renderScenarioDrafts();
});

scenarioOffset.addEventListener("input", () => showScenarioConstraint());

scenarioList.addEventListener("click", (event) => {
  const button = event.target.closest(".scenario-remove");
  if (!button) return;
  scenarioDrafts = scenarioDrafts.filter((draft) => draft.id !== Number(button.dataset.draftId));
  showScenarioConstraint();
  renderScenarioDrafts();
});

new ResizeObserver(render).observe(frame);
initialize();
