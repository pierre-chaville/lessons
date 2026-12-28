import { createApp, reactive, computed, watch, ref, onMounted } from "/vendor/vue.js";
import { marked } from "/vendor/marked.js";

// --------------------------------------------------------------------------- //
// Helpers
// --------------------------------------------------------------------------- //

async function api(path, method = "GET", body = undefined) {
  const options = { method };
  if (body !== undefined) Object.assign(options, { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const response = await fetch(`/api${path}`, options);
  if (!response.ok) {
    let detail = response.statusText;
    try { detail = (await response.json()).detail || detail; } catch { /* not JSON */ }
    throw new Error(`${response.status} ${detail}`);
  }
  return response.json();
}

const enc = encodeURIComponent;

function fmt(value, column) {
  if (value === null || value === undefined) return "–";
  if (column && column.percent) return `${(value * 100).toFixed(column.digits <= 1 ? 1 : 2)} %`;
  const digits = column ? column.digits : 3;
  return Number.isInteger(value) && digits <= 1 ? String(value) : value.toFixed(digits);
}
/** Markers of a global score cell: ✗ gate failed, * partial (components without value). */
function globalMarks(cell) {
  if (!cell) return { text: "", title: "" };
  const failed = cell.gates_failed || [];
  const missing = cell.missing || [];
  const title = [failed.length ? `gate failed: ${failed.join(", ")}` : "", missing.length ? `without value (left out): ${missing.join(", ")}` : ""].filter(Boolean).join(" · ");
  return { text: (failed.length ? " ✗" : "") + (missing.length ? " *" : ""), title };
}
/** Value used to pick the best: none for a candidate failing a gate. */
const bestCandidate = (cell) => (cell && cell.gates_failed && cell.gates_failed.length ? null : cell?.value ?? null);
const usd = (v) => (v === null || v === undefined ? "–" : `$${v.toFixed(v < 0.1 ? 4 : 2)}`);
const arrow = (c) => (c.higher_is_better === true ? " ↑" : c.higher_is_better === false ? " ↓" : "");
const title = (c) => (c.higher_is_better === true ? "higher is better" : c.higher_is_better === false ? "lower is better" : "no better direction");

/** Index of the best value per column (null when fewer than 2 values or no direction). */
function bestValues(columns, rows) {
  return columns.map((c, i) => {
    const values = rows.map((r) => r[i]).filter((v) => v !== null && v !== undefined);
    if (values.length < 2 || c.higher_is_better === null) return null;
    return c.higher_is_better ? Math.max(...values) : Math.min(...values);
  });
}

const percent = (v) => (v === null || v === undefined ? "–" : `${(v * 100).toFixed(1)} %`);
const localTime = (iso) => new Date(iso).toLocaleString("sv-SE").slice(0, 16); // YYYY-MM-DD HH:MM

function markdown(text) {
  return marked.parse(text || "", { gfm: true, breaks: false });
}

// --------------------------------------------------------------------------- //
// Router (hash): #/  #/c/<campaign>  #/c/<campaign>/s/<step>  #/c/<campaign>/s/<step>/l/<lesson>?m=a,b&r=0
//                #/y/<synthesis>  #/y/<synthesis>/n/<section number>
// --------------------------------------------------------------------------- //

const route = reactive({ name: "list", params: {}, query: {} });

function parseHash() {
  const [path, search] = location.hash.replace(/^#/, "").split("?");
  const parts = (path || "/").split("/").filter(Boolean).map(decodeURIComponent);
  const query = Object.fromEntries(new URLSearchParams(search || ""));
  const params = {};
  for (let i = 0; i + 1 < parts.length; i += 2) params[parts[i]] = parts[i + 1];
  route.params = params;
  route.query = query;
  route.name = params.y ? (params.n ? "synthesis-section" : "synthesis") : params.l ? "lesson" : params.s ? "step" : params.c ? "campaign" : "list";
}
window.addEventListener("hashchange", parseHash);
parseHash();

function go(params, query) {
  let hash = "#/";
  for (const key of ["c", "s", "l", "y", "n"]) if (params[key]) hash += `${key}/${enc(params[key])}/`;
  const search = new URLSearchParams(Object.entries(query || {}).filter(([, v]) => v !== undefined && v !== null && v !== "")).toString();
  location.hash = hash.replace(/\/$/, "") + (search ? `?${search}` : "");
}

// Selected candidates per campaign/step, kept between views and sessions.
function storedSelection(stem, step) {
  try { return JSON.parse(localStorage.getItem(`bench:${stem}:${step}`)); } catch { return null; }
}
function storeSelection(stem, step, keys) {
  localStorage.setItem(`bench:${stem}:${step}`, JSON.stringify(keys));
}

// --------------------------------------------------------------------------- //
// Components
// --------------------------------------------------------------------------- //

/** Short definition of a report column (metric or detail), for its tooltip. */
const metricTooltip = (c) => [c.summary, c.unit ? "Unit: " + c.unit : null, title(c) + (c.judge ? " – LLM judge" : ""),
  "Click for how it is measured."].filter(Boolean).join("\n");

/** Modal with the definition of a report column: summary, unit, direction, options, how it is measured (metric docstring). */
const MetricInfo = {
  props: ["column"],
  emits: ["close"],
  setup(props, { emit }) {
    const box = ref(null);
    onMounted(() => box.value?.focus());
    const options = computed(() => {
      const parsed = JSON.parse(props.column.options || "{}");
      return Object.keys(parsed).length ? JSON.stringify(parsed) : null;
    });
    return { box, options, title, close: () => emit("close") };
  },
  template: `
  <div class="modal-backdrop" @mousedown.self="close" @keydown.esc="close">
    <div class="modal metric-info" role="dialog" aria-modal="true" tabindex="-1" ref="box">
      <header>
        <span class="name">{{ column.detail ? column.metric + ' › ' + column.label : (column.title || column.metric) }}</span>
        <span v-if="column.judge" class="muted small"> · LLM judge</span>
      </header>
      <p v-if="column.summary">{{ column.summary }}</p>
      <dl>
        <dt>Unit</dt><dd>{{ column.unit || (column.percent ? '%' : 'number') }}</dd>
        <dt>Direction</dt><dd>{{ title(column) }}</dd>
        <dt v-if="options">Options</dt><dd v-if="options"><code>{{ options }}</code></dd>
        <dt v-if="column.detail">Detail of</dt><dd v-if="column.detail"><code>{{ column.metric }}</code> (described below)</dd>
      </dl>
      <h4>How it is measured</h4>
      <pre class="metric-doc">{{ column.doc || 'No description.' }}</pre>
      <p v-if="column.global" class="small muted">Defined by <code>global_score</code> in the campaign file (see <code>bench/global_score.py</code>).</p>
      <p v-else class="small muted">Scores are averaged over the lessons (each lesson: mean over its repeats). From <code>bench/metrics/{{ column.metric }}.py</code>.</p>
      <div style="text-align:right"><button @click="close">Close</button></div>
    </div>
  </div>`,
};

/** Metrics as rows, models (candidates) as columns: there are many more metrics than models. */
const SummaryTable = {
  components: { MetricInfo },
  props: ["step", "selectable", "selected"],
  emits: ["toggle"],
  setup(props) {
    const best = computed(() => bestValues(props.step.columns, props.step.rows.map((r) => r.cells.map(bestCandidate))));
    const severalPrompts = computed(() => new Set(props.step.rows.map((r) => r.prompt)).size > 1);
    const costRows = [
      { label: "calls ok", value: (r) => `${r.calls_ok}/${r.calls}` },
      { label: "lessons", value: (r) => r.lessons },
      { label: "USD / call", value: (r) => usd(r.cost_per_call) },
      { label: "s / call", value: (r) => (r.latency === null ? "–" : r.latency.toFixed(1)) },
      { label: "total USD", value: (r) => usd(r.cost) },
      { label: "judge USD", value: (r) => (r.judge_cost ? usd(r.judge_cost) : "–") },
    ];
    const info = ref(null);  // column whose definition is shown
    return { best, severalPrompts, costRows, fmt, usd, arrow, title, info, metricTooltip, globalMarks, bestCandidate };
  },
  template: `
  <div class="scroll"><table class="summary">
    <thead><tr>
      <th class="l">metric</th>
      <th v-for="row in step.rows" :key="row.key">
        <label v-if="selectable" class="pick"><input type="checkbox" :checked="selected.includes(row.key)" @change="$emit('toggle', row.key)"> {{ row.model }}</label>
        <template v-else>{{ row.model }}</template>
        <div v-if="severalPrompts" class="muted small">{{ row.prompt }}</div>
      </th>
      <th v-if="step.baseline" class="baseline-col">{{ step.baseline.label }}</th>
    </tr></thead>
    <tbody>
      <tr v-for="(c, i) in step.columns" :class="{ detail: c.detail, 'metric-start': !c.detail && i > 0, 'global-row': c.global }">
        <td class="l metric-name" :title="metricTooltip(c)" @click="info = c">
          <template v-if="c.detail">› {{ c.label }}</template><b v-else>{{ c.title || c.metric }}</b>{{ c.percent ? ' %' : '' }}{{ arrow(c) }}</td>
        <td v-for="row in step.rows" :key="row.key" :class="{ best: bestCandidate(row.cells[i]) !== null && row.cells[i].value === best[i], gated: c.global && globalMarks(row.cells[i]).text.includes('✗') }" :title="c.global ? globalMarks(row.cells[i]).title : null">
          {{ fmt(row.cells[i].value, c) }}<span v-if="c.global" class="marks">{{ globalMarks(row.cells[i]).text }}</span><span v-if="row.cells[i].spread !== null" class="spread">± {{ fmt(row.cells[i].spread, c) }}</span>
        </td>
        <td v-if="step.baseline" class="baseline-col" :title="c.global ? globalMarks(step.baseline.cells[i]).title : null">{{ fmt(step.baseline.cells[i].value, c) }}<span v-if="c.global" class="marks">{{ globalMarks(step.baseline.cells[i]).text }}</span></td>
      </tr>
      <tr v-for="(r, k) in costRows" class="cost" :class="{ 'metric-start': k === 0 }">
        <td class="l">{{ r.label }}</td>
        <td v-for="row in step.rows" :key="row.key">{{ r.value(row) }}</td>
        <td v-if="step.baseline" class="baseline-col"></td>
      </tr>
    </tbody>
  </table></div>
  <MetricInfo v-if="info" :column="info" @close="info = null" />
  <p v-for="w in step.warnings || []" class="warning small">⚠ {{ w }}</p>
  <details v-if="step.failures.length" class="small" style="margin-top:.5rem">
    <summary>{{ step.failures.length }} call(s) without output</summary>
    <ul><li v-for="f in step.failures"><code>{{ f.label }}</code>: <span class="muted">{{ f.error }}</span></li></ul>
  </details>`,
};

// --------------------------------------------------------------------------- //
// Scatter chart of a step: one point per candidate (model x prompt), two selectable axes
// (metric columns, metric details, costs). Default: global score (or the first metric) vs USD / call.
// --------------------------------------------------------------------------- //

/** Cost / operational measures of a summary row (lower is better). */
const COST_AXES = [
  { key: "cost:per_call", label: "USD / call", value: (r) => r.cost_per_call, money: true },
  { key: "cost:per_call_judge", label: "USD / call incl. judge", value: (r) => (r.calls_ok ? (r.cost + (r.judge_cost || 0)) / r.calls_ok : null), money: true },
  { key: "cost:total", label: "total USD", value: (r) => r.cost, money: true },
  { key: "cost:judge", label: "judge USD", value: (r) => r.judge_cost || null, money: true },
  { key: "cost:latency", label: "s / call", value: (r) => r.latency, seconds: true },
];

/** About 5 round ticks covering [lo, hi]. */
function niceTicks(lo, hi, count = 5) {
  if (lo === hi) { const d = Math.abs(lo) * 0.1 || 1; lo -= d; hi += d; }
  const raw = (hi - lo) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw);
  const ticks = [];  // from the round value below lo to the round value above hi: the data stays inside
  const end = Math.ceil(hi / step - 1e-9) * step;
  for (let t = Math.floor(lo / step + 1e-9) * step; t <= end + step * 1e-9; t += step) ticks.push(+t.toPrecision(12));
  return ticks;
}

const ScatterChart = {
  props: ["step", "campaign"],
  setup(props) {
    const storeKey = () => `bench-chart:${props.campaign}:${props.step.name}`;
    const axes = computed(() => [
      ...props.step.columns.map((c, i) => ({
        key: `col:${c.metric}:${c.label}`, label: c.detail ? `${c.metric} › ${c.label}` : (c.title || c.metric),
        column: c, higher: c.higher_is_better,
        value: (r) => r.cells[i]?.value ?? null, baseline: () => props.step.baseline?.cells[i]?.value ?? null,
      })),
      ...COST_AXES.map((a) => ({ ...a, higher: false, baseline: () => null })),
    ]);
    const defaults = () => {
      const first = props.step.columns.findIndex((c) => !c.detail);
      return { x: "cost:per_call", y: first >= 0 ? axes.value[first].key : axes.value[0]?.key };
    };
    const stored = JSON.parse(localStorage.getItem(storeKey()) || "null");
    const keys = new Set(axes.value.map((a) => a.key));
    const sel = reactive(stored && keys.has(stored.x) && keys.has(stored.y) ? stored : defaults());
    watch(sel, () => localStorage.setItem(storeKey(), JSON.stringify(sel)));
    const reset = () => Object.assign(sel, defaults());
    const xAxis = computed(() => axes.value.find((a) => a.key === sel.x));
    const yAxis = computed(() => axes.value.find((a) => a.key === sel.y));

    const W = 720, H = 380, M = { l: 64, r: 24, t: 16, b: 48 };
    const severalPrompts = computed(() => new Set(props.step.rows.map((r) => r.prompt)).size > 1);
    const globalIndex = computed(() => props.step.columns.findIndex((c) => c.global));

    const points = computed(() => {
      const list = props.step.rows.map((r) => {
        const g = globalIndex.value >= 0 ? r.cells[globalIndex.value] : null;
        return {
          key: r.key, name: r.model + (severalPrompts.value ? ` / ${r.prompt}` : ""), x: xAxis.value.value(r), y: yAxis.value.value(r),
          gated: !!(g && g.gates_failed && g.gates_failed.length), gates: g?.gates_failed || [], missing: g?.missing || [], baseline: false,
        };
      });
      if (props.step.baseline) {
        const b = props.step.baseline;
        list.push({ key: "baseline", name: b.label, x: xAxis.value.baseline(), y: yAxis.value.baseline(), baseline: true, gated: false, gates: [], missing: [] });
      }
      return list.filter((p) => typeof p.x === "number" && typeof p.y === "number");
    });
    const hidden = computed(() => props.step.rows.length - points.value.filter((p) => !p.baseline).length);

    const scale = (values, lo, hi, axis) => {
      let min = Math.min(...values), max = Math.max(...values);
      if (axis.money || axis.seconds) min = 0;  // costs read from zero
      const pad = (max - min) * 0.08 || Math.abs(max) * 0.1 || 1;
      let lo0 = min - (min === 0 ? 0 : pad), hi0 = max + pad;
      if (axis.column?.percent) { lo0 = Math.max(0, lo0); hi0 = Math.min(1, hi0); }
      const ticks = niceTicks(lo0, hi0);
      const d0 = ticks[0], d1 = ticks[ticks.length - 1];
      return { ticks, map: (v) => lo + ((v - d0) / (d1 - d0 || 1)) * (hi - lo) };
    };
    const geo = computed(() => {
      if (!points.value.length) return null;
      const sx = scale(points.value.map((p) => p.x), M.l, W - M.r, xAxis.value);
      const sy = scale(points.value.map((p) => p.y), H - M.b, M.t, yAxis.value);
      const placed = points.value.map((p) => ({ ...p, px: sx.map(p.x), py: sy.map(p.y) }));
      // Labels: right of the point (left near the right edge), pushed down when they overlap.
      const boxes = [];
      for (const p of [...placed].sort((a, b) => a.py - b.py)) {
        const label = p.name + (p.gated ? " ✗" : "");
        const w = label.length * 6.6;
        const left = p.px + 10 + w > W - M.r;
        let ly = p.py + 4;
        const x0 = left ? p.px - 10 - w : p.px + 10;
        while (boxes.some((b) => x0 < b.x1 && x0 + w > b.x0 && Math.abs(ly - b.y) < 13)) ly += 13;
        boxes.push({ x0, x1: x0 + w, y: ly });
        Object.assign(p, { label, lx: left ? p.px - 10 : p.px + 10, ly, anchor: left ? "end" : "start" });
      }
      // Pareto frontier of the candidates passing the gates (both axes need a direction).
      let frontier = [];
      const hx = xAxis.value.higher, hy = yAxis.value.higher;
      if (hx !== null && hx !== undefined && hy !== null && hy !== undefined) {
        const better = (a, b, higher) => (higher ? a >= b : a <= b);
        const pool = placed.filter((p) => !p.baseline && !p.gated);
        frontier = pool.filter((p) => !pool.some((q) => q !== p && better(q.x, p.x, hx) && better(q.y, p.y, hy) && (q.x !== p.x || q.y !== p.y)))
          .sort((a, b) => a.px - b.px);
      }
      return { sx, sy, placed, frontier: frontier.length >= 2 ? frontier.map((p) => `${p.px},${p.py}`).join(" ") : null };
    });

    const fmtAxis = (axis, v) => (axis.money ? usd(v) : axis.seconds ? `${v.toFixed(1)} s` : fmt(v, axis.column));
    const tickText = (axis, v) => (axis.money ? `$${+v.toPrecision(3)}` : axis.seconds ? `${+v.toPrecision(3)} s`
      : axis.column?.percent ? `${+(v * 100).toPrecision(3)} %` : String(+v.toPrecision(4)));
    const direction = (axis, horizontal) => (axis.higher === true ? (horizontal ? "better →" : "↑ better") : axis.higher === false ? (horizontal ? "← better" : "↓ better") : "");

    const hover = ref(null);
    return { sel, axes, xAxis, yAxis, reset, W, H, M, geo, hidden, hover, fmtAxis, tickText, direction };
  },
  template: `
  <div class="chart">
    <div class="toolbar chart-controls">
      <label>y <select v-model="sel.y"><option v-for="a in axes" :value="a.key">{{ a.label }}</option></select></label>
      <label>x <select v-model="sel.x"><option v-for="a in axes" :value="a.key">{{ a.label }}</option></select></label>
      <button class="small" @click="reset">default</button>
      <span v-if="hidden" class="muted small">{{ hidden }} candidate(s) without value on these axes</span>
    </div>
    <div v-if="!geo" class="muted small">No candidate has a value on both axes.</div>
    <div v-else class="chart-box">
      <svg :viewBox="'0 0 ' + W + ' ' + H" role="img" :aria-label="yAxis.label + ' vs ' + xAxis.label + ', one point per model'">
        <g class="grid">
          <line v-for="t in geo.sy.ticks" :x1="M.l" :x2="W - M.r" :y1="geo.sy.map(t)" :y2="geo.sy.map(t)" />
        </g>
        <line class="axis" :x1="M.l" :x2="W - M.r" :y1="H - M.b" :y2="H - M.b" />
        <g class="ticks">
          <text v-for="t in geo.sx.ticks" :x="geo.sx.map(t)" :y="H - M.b + 16" text-anchor="middle">{{ tickText(xAxis, t) }}</text>
          <text v-for="t in geo.sy.ticks" :x="M.l - 8" :y="geo.sy.map(t) + 4" text-anchor="end">{{ tickText(yAxis, t) }}</text>
        </g>
        <text class="axis-title" :x="(M.l + W - M.r) / 2" :y="H - 8" text-anchor="middle">{{ xAxis.label }} <tspan class="dir">{{ direction(xAxis, true) }}</tspan></text>
        <text class="axis-title" :transform="'translate(14,' + (M.t + H - M.b) / 2 + ') rotate(-90)'" text-anchor="middle">{{ yAxis.label }} <tspan class="dir">{{ direction(yAxis, false) }}</tspan></text>
        <polyline v-if="geo.frontier" class="frontier" :points="geo.frontier" />
        <g v-for="p in geo.placed" :key="p.key" class="pt" :class="{ gated: p.gated, base: p.baseline, on: hover && hover.key === p.key }"
           @mouseenter="hover = p" @mouseleave="hover = null">
          <circle class="hit" :cx="p.px" :cy="p.py" r="13" />
          <circle class="mark" :cx="p.px" :cy="p.py" r="5.5" />
          <text class="lbl" :x="p.lx" :y="p.ly" :text-anchor="p.anchor">{{ p.label }}</text>
        </g>
      </svg>
      <div v-if="hover" class="chart-tip" :style="{ left: (hover.px / W * 100) + '%', top: (hover.py / H * 100) + '%' }">
        <b>{{ hover.name }}</b>
        <div>{{ yAxis.label }}: {{ fmtAxis(yAxis, hover.y) }}</div>
        <div>{{ xAxis.label }}: {{ fmtAxis(xAxis, hover.x) }}</div>
        <div v-if="hover.gates.length" class="warn-text">✗ gate failed: {{ hover.gates.join(', ') }}</div>
        <div v-if="hover.missing.length" class="muted">* without value: {{ hover.missing.join(', ') }}</div>
      </div>
    </div>
    <p class="muted small chart-note">One point per model<template v-if="geo && geo.placed.some(p => p.baseline)">; grey: {{ step.baseline.label }}</template>.
      <template v-if="geo && geo.frontier">Dashed line: best trade-offs (no other candidate is better on both axes; candidates failing a gate left out).</template>
      Hollow ✗: fails a gate of the global score. Values: table below.</p>
  </div>`,
};

const CampaignList = {
  setup() {
    const state = reactive({ campaigns: null, syntheses: [], error: null });
    api("/campaigns").then((c) => (state.campaigns = c)).catch((e) => (state.error = e.message));
    api("/syntheses").then((s) => (state.syntheses = s)).catch((e) => (state.error = e.message));
    return { state, go, usd, percent, localTime };
  },
  template: `
  <div v-if="state.error" class="error">{{ state.error }}</div>
  <div v-else-if="!state.campaigns" class="loading">Loading…</div>
  <template v-else>
    <h1>Campaigns</h1>
    <p class="muted">Campaign files of <code>bench/configs</code>, most recently modified first.</p>
    <div class="cards">
      <div v-for="c in state.campaigns" class="card" @click="go({ c: c.stem })">
        <h2>{{ c.name }}</h2>
        <div class="muted small"><code>{{ c.stem }}</code> – dataset {{ c.dataset_version || '?' }} – {{ c.lessons }} lesson(s)</div>
        <p class="small">{{ c.description }}</p>
        <div><span v-for="s in c.steps" class="tag">{{ s.name }} · {{ s.models }} models</span></div>
        <div class="small muted" style="margin-top:.4rem">
          <template v-if="c.last_run">last run #{{ c.last_run.id }} <span :class="'tag status-' + c.last_run.status">{{ c.last_run.status }}</span>
            {{ c.last_run.started_at?.slice(0, 16).replace('T', ' ') }} – {{ usd(c.last_run.actual_usd) }}</template>
          <template v-else>never run</template>
        </div>
      </div>
    </div>
    <template v-if="state.syntheses.length">
      <h1 style="margin-top:1.5rem">Synthesis faithfulness</h1>
      <p class="muted">Multi-document syntheses checked with <code>python -m bench.synthesis</code>, most recent first.</p>
      <div class="cards">
        <div v-for="s in state.syntheses" class="card" @click="go({ y: s.name })">
          <h2>{{ s.name }} – {{ percent(s.value) }}</h2>
          <div class="muted small">{{ s.campaign }} (<code>{{ s.config }}</code>) – judge {{ s.judge.model }}</div>
          <p class="small">{{ s.sections }} section(s), {{ s.claims }} claims: {{ s.penalized }} penalized,
            {{ s.misplaced }} misplaced citation(s), {{ s.uncited }} uncited</p>
          <div class="small muted">{{ localTime(s.updated_at) }}</div>
        </div>
      </div>
    </template>
  </template>`,
};

const CampaignDashboard = {
  components: { SummaryTable, ScatterChart },
  setup() {
    const state = reactive({ data: null, error: null });
    const load = () => {
      state.data = null; state.error = null;
      api(`/campaigns/${enc(route.params.c)}`).then((d) => (state.data = d)).catch((e) => (state.error = e.message));
    };
    watch(() => route.params.c, load, { immediate: true });
    return { state, go, usd, route };
  },
  template: `
  <div v-if="state.error" class="error">{{ state.error }}</div>
  <div v-else-if="!state.data" class="loading">Loading campaign…</div>
  <template v-else>
    <h1>{{ state.data.name }}</h1>
    <div class="muted">{{ state.data.description }}</div>
    <div class="muted small"><code>{{ state.data.file }}</code> – dataset {{ state.data.dataset_version || '?' }}
      <template v-if="state.data.judge"> – judge {{ state.data.judge.model }} ({{ state.data.judge.provider }})</template></div>
    <div class="kpis">
      <div class="kpi"><div class="v">{{ state.data.lessons.length }}</div><div class="l">lessons</div></div>
      <div class="kpi"><div class="v">{{ Object.keys(state.data.models).length }}</div><div class="l">models</div></div>
      <div class="kpi"><div class="v">{{ state.data.steps.length }}</div><div class="l">steps</div></div>
      <div class="kpi"><div class="v">{{ usd(state.data.cost) }}</div><div class="l">generation cost</div></div>
      <div class="kpi"><div class="v">{{ usd(state.data.judge_cost) }}</div><div class="l">judge cost</div></div>
      <div class="kpi"><div class="v">{{ state.data.runs.length }}</div><div class="l">runs</div></div>
    </div>
    <div v-for="step in state.data.steps" class="panel">
      <h2><a @click="go({ c: route.params.c, s: step.name })">{{ step.name }}</a> <span class="muted small">({{ step.task }})</span>
        <button style="float:right" @click="go({ c: route.params.c, s: step.name })">Details by lesson →</button></h2>
      <ScatterChart v-if="step.rows.length" :step="step" :campaign="route.params.c" :key="route.params.c + step.name" />
      <SummaryTable :step="step" />
    </div>
    <div class="panel">
      <h2>Lessons</h2>
      <span v-for="l in state.data.lessons" class="tag">{{ l.id }} <span class="muted">({{ l.kind }})</span></span>
    </div>
    <div class="panel">
      <h2>Models</h2>
      <table><thead><tr><th class="l">alias</th><th class="l">id</th><th class="l">provider</th><th class="l">params</th></tr></thead>
        <tbody><tr v-for="(m, alias) in state.data.models"><td class="l">{{ alias }}</td><td class="l">{{ m.id }}</td>
          <td class="l">{{ m.provider }}</td><td class="l"><code>{{ JSON.stringify(m.params) }}</code></td></tr></tbody></table>
    </div>
    <div class="panel" v-if="state.data.runs.length">
      <h2>Runs</h2>
      <table><thead><tr><th>#</th><th class="l">status</th><th class="l">started</th><th class="l">dataset</th><th class="l">commit</th><th>estimated</th><th>actual</th></tr></thead>
        <tbody><tr v-for="r in state.data.runs"><td>{{ r.id }}</td><td class="l"><span :class="'tag status-' + r.status">{{ r.status }}</span></td>
          <td class="l">{{ r.started_at?.slice(0, 19).replace('T', ' ') }}</td><td class="l">{{ r.dataset_version }}</td>
          <td class="l"><code>{{ (r.git_commit || '').slice(0, 8) }}</code></td><td>{{ usd(r.estimated_usd) }}</td><td>{{ usd(r.actual_usd) }}</td></tr></tbody></table>
    </div>
  </template>`,
};

const StepView = {
  components: { SummaryTable },
  setup() {
    const state = reactive({ data: null, error: null, selected: [], metric: 0 });
    const load = () => {
      state.data = null; state.error = null;
      api(`/campaigns/${enc(route.params.c)}/steps/${enc(route.params.s)}`).then((d) => {
        const keys = d.candidates.map((c) => c.key);
        const stored = (storedSelection(route.params.c, route.params.s) || []).filter((k) => keys.includes(k));
        state.selected = stored.length ? stored : keys;
        state.metric = Math.max(0, d.columns.findIndex((c) => !c.detail));  // the global score when defined
        state.data = d;
      }).catch((e) => (state.error = e.message));
    };
    watch(() => [route.params.c, route.params.s], load, { immediate: true });
    const toggle = (key) => {
      state.selected = state.selected.includes(key) ? state.selected.filter((k) => k !== key) : [...state.selected, key];
      storeSelection(route.params.c, route.params.s, state.selected);
    };
    const shown = computed(() => (state.data ? state.data.candidates.filter((c) => state.selected.includes(c.key)) : []));
    const column = computed(() => state.data?.columns[state.metric]);
    const lessonValue = (lesson, key) => {
      const v = lesson.values[key];
      if (!v) return null;
      if (column.value?.global && v.global?.gates_failed?.length) return null;  // a gated candidate is never the best
      return v.cells[state.metric];
    };
    const lessonBest = (lesson) => {
      const values = shown.value.map((c) => lessonValue(lesson, c.key)).filter((v) => v !== null && v !== undefined);
      if (values.length < 2 || !column.value || column.value.higher_is_better === null) return null;
      return column.value.higher_is_better ? Math.max(...values) : Math.min(...values);
    };
    const open = (lesson) => go({ c: route.params.c, s: route.params.s, l: lesson }, { m: state.selected.join(",") });
    return { state, toggle, shown, column, lessonBest, lessonValue, open, fmt, arrow, route, go, globalMarks };
  },
  template: `
  <div v-if="state.error" class="error">{{ state.error }}</div>
  <div v-else-if="!state.data" class="loading">Loading step…</div>
  <template v-else>
    <h1>{{ state.data.name }} <span class="muted small">({{ state.data.task }}) – {{ state.data.campaign }}</span></h1>
    <div class="panel">
      <h2>Summary</h2>
      <p class="muted small">Mean over lessons of the mean over repeats; ± = spread between repeats. Tick the models to compare below.</p>
      <SummaryTable :step="state.data" selectable="1" :selected="state.selected" @toggle="toggle" />
    </div>
    <div class="panel">
      <div class="toolbar">
        <h2 style="margin:0">By lesson</h2>
        <label>metric <select v-model.number="state.metric">
          <option v-for="(c, i) in state.data.columns" :value="i">{{ c.detail ? '  ' + c.metric + ' › ' : '' }}{{ c.title || c.label }}{{ arrow(c) }}</option>
        </select></label>
        <div class="chips"><span v-for="c in state.data.candidates" class="chip" :class="{ on: state.selected.includes(c.key) }" @click="toggle(c.key)">{{ c.model }}<span v-if="new Set(state.data.candidates.map(x => x.prompt)).size > 1"> / {{ c.prompt }}</span></span></div>
      </div>
      <div class="tablewrap"><table>
        <thead><tr><th class="l">lesson</th><th v-for="c in shown">{{ c.model }}<div class="muted small">{{ c.prompt }}</div></th></tr></thead>
        <tbody>
          <tr v-for="lesson in state.data.lessons" class="clickable" @click="open(lesson.id)" title="Open gold vs outputs">
            <td class="l"><a>{{ lesson.id }}</a></td>
            <td v-for="c in shown" :class="{ best: lessonValue(lesson, c.key) != null && lessonValue(lesson, c.key) === lessonBest(lesson), gated: column.global && lesson.values[c.key]?.global?.gates_failed?.length }" :title="column.global ? globalMarks(lesson.values[c.key]?.global).title : null">
              <template v-if="!lesson.values[c.key]">–</template>
              <template v-else-if="!lesson.values[c.key].ok"><span class="error small">no output</span></template>
              <template v-else>{{ fmt(lesson.values[c.key].cells[state.metric], column) }}<span v-if="column.global" class="marks">{{ globalMarks(lesson.values[c.key].global).text }}</span></template>
            </td>
          </tr>
        </tbody>
      </table></div>
    </div>
  </template>`,
};

const ScoresTable = {
  props: ["data"],
  setup(props) {
    const outputs = computed(() => props.data.outputs.filter((o) => o.output !== null));
    const value = (o, c) => {
      const score = o.scores.find((s) => s.metric === c.metric && JSON.stringify(sortKeys(s.options)) === JSON.stringify(sortKeys(JSON.parse(c.options))));
      if (!score) return null;
      return c.detail ? score.details[c.label] : score.value;
    };
    const best = computed(() => bestValues(
      props.data.columns,
      outputs.value.map((o) => props.data.columns.map((c) => (typeof value(o, c) === "number" ? value(o, c) : null))),
    ));
    return { outputs, value, best, fmt, arrow, usd };
  },
  template: `
  <div class="scroll"><table>
    <thead><tr><th class="l">metric</th><th v-for="o in outputs">{{ o.model }}<div class="muted small">{{ o.prompt }} · r{{ o.repeat }}</div></th></tr></thead>
    <tbody>
      <tr v-for="(c, i) in data.columns" :class="{ muted: c.detail }">
        <td class="l">{{ c.detail ? '› ' + c.label : c.metric }}{{ arrow(c) }}</td>
        <td v-for="o in outputs" :class="{ best: value(o, c) !== null && value(o, c) === best[i] }">{{ typeof value(o, c) === 'number' ? fmt(value(o, c), c) : (value(o, c) ?? '–') }}</td>
      </tr>
      <tr class="baseline"><td class="l">cost / tokens in·out / s</td>
        <td v-for="o in outputs">{{ usd(o.cost_usd) }} · {{ o.tokens_in }}/{{ o.tokens_out }} · {{ o.latency_s?.toFixed(1) }}</td></tr>
    </tbody>
  </table></div>
  <h3>Details</h3>
  <details v-for="o in outputs"><summary>{{ o.model }} / {{ o.prompt }} · r{{ o.repeat }}</summary>
    <details v-for="s in o.scores" style="margin-left:1rem"><summary>{{ s.metric }} = {{ s.value }}</summary>
      <pre class="json">{{ JSON.stringify(s.details, null, 2) }}</pre></details>
  </details>`,
};

function sortKeys(obj) {
  if (Array.isArray(obj)) return obj.map(sortKeys);
  if (obj && typeof obj === "object") return Object.fromEntries(Object.keys(obj).sort().map((k) => [k, sortKeys(obj[k])]));
  return obj;
}

/** One piece of a segment text (backend review_app/segment_view.py): a category maps to CSS classes.
 * `judged`: colors after the judge (level `p.j`; a red / purple difference without verdict keeps its color). */
const Piece = {
  props: ["p", "judged"],
  setup(props) {
    const classes = computed(() => {
      const p = props.p;
      const afterJudge = props.judged && p.j && p.j !== "unjudged";
      return ["tok", "tok--" + p.c, afterJudge ? "jl--" + p.j : "sev--" + p.s,
        { "tok--gap": p.gap, "tok--unjudged": props.judged && p.j === "unjudged", "tok--suspect": props.judged && p.gs }];
    });
    const title = computed(() => (props.judged && props.p.jh ? props.p.h + "\n\n" + props.p.jh : props.p.h));
    return { classes, title };
  },
  template: `<span v-if="p.c" :class="classes" :title="title">{{ p.t }}</span><template v-else>{{ p.t }}</template>`,
};

/** Pieces of a segment text; each Hebrew passage is isolated in <bdi dir="rtl"> (punctuation around it stays outside). */
const Pieces = {
  components: { Piece },
  props: ["items", "judged"],
  template: `<template v-for="(it, i) in items" :key="i"><bdi v-if="it.rtl" dir="rtl"><Piece v-for="(p, j) in it.rtl" :key="j" :p="p" :judged="judged" /></bdi><Piece v-else :p="it" :judged="judged" /></template>`,
};

/** The lesson audio (backend /audio, served with HTTP Range): one player per page, `playSpan` plays [start, end]. */
const player = reactive({ el: null, src: null, stopAt: null, span: null });

function playSpan(start, end) {
  const el = player.el;
  if (!el) return;
  if (player.span === `${start}-${end}` && !el.paused) { el.pause(); return; }  // second click: stop
  player.stopAt = end;
  player.span = `${start}-${end}`;
  el.currentTime = start;
  el.play().catch(() => {});
}

const AudioBar = {
  props: ["data"],
  setup(props) {
    const audio = ref(null);
    const src = computed(() => `/api/campaigns/${enc(route.params.c)}/steps/${enc(route.params.s)}/lessons/${enc(props.data.lesson)}/audio`);
    const error = ref(null);
    onMounted(() => { player.el = audio.value; });
    const tick = () => {
      if (player.stopAt !== null && audio.value.currentTime >= player.stopAt) {
        audio.value.pause();
        player.stopAt = null;
      }
    };
    const paused = () => { if (player.stopAt === null) player.span = null; };
    return { audio, src, error, tick, paused };
  },
  template: `
  <div class="audiobar">
    <audio ref="audio" :src="src" controls preload="metadata" @timeupdate="tick" @pause="paused" @error="error = 'audio not available'"></audio>
    <span class="muted small">▶ on a row plays its span (click again to stop) · audio as the step uses it ([0, audio_end])</span>
    <span v-if="error" class="error small">{{ error }}</span>
  </div>`,
};

const PlayButton = {
  props: ["start", "end"],
  setup(props) {
    const on = computed(() => player.span === `${props.start}-${props.end}`);
    return { on, play: () => playSpan(props.start, props.end) };
  },
  template: `<button class="play" :class="{ on }" :title="on ? 'stop' : 'play this span'" @click.stop="play">{{ on ? "■" : "▶" }}</button>`,
};

/** Modal to edit the gold text of one segment, with the texts of the initial transcript and of the models to copy from. */
const GoldEditor = {
  components: { Pieces, PlayButton },
  props: ["data", "row"],
  emits: ["close", "saved"],
  setup(props, { emit }) {
    const draft = ref(props.row.gold_raw);  // as written: doubt tags are kept
    const box = ref(null);
    onMounted(() => box.value?.focus());
    const state = reactive({ saving: false, error: null });
    const sources = computed(() => [
      { key: "initial", name: "initial", detail: "initial.md", text: props.row.initial.text, raw: props.row.initial.raw, html: props.row.initial.html,
        severity: props.row.initial.severity, pieces: props.row.initial.pieces, same: props.row.initial.changed === 0,
        plain: props.row.plain_sources },
      ...props.data.outputs.map((o) => {
        const cell = props.row.cells[o.key];
        const missing = !cell || cell.missing;
        return { key: o.key, name: o.model, detail: `${o.prompt} · r${o.repeat}`, text: missing ? null : cell.text, raw: missing ? null : cell.raw,
                 html: cell?.html ?? null, severity: cell?.severity ?? null, pieces: cell?.pieces ?? null, worst: cell?.worst ?? null,
                 same: cell?.pieces ? !cell.worst : !cell?.severity, plain: props.row.plain_sources };
      }),
    ]);
    const changed = computed(() => draft.value.split(/\s+/).join(" ").trim() !== props.row.gold_raw);
    const save = async () => {
      if (!changed.value || state.saving) return;
      state.saving = true; state.error = null;
      try {
        await api(`/campaigns/${enc(route.params.c)}/steps/${enc(route.params.s)}/lessons/${enc(props.data.lesson)}/gold-segment`, "PUT",
                  { start: props.row.start, end: props.row.end, previous: props.row.gold_raw, text: draft.value });
        emit("saved");
      } catch (e) {
        state.error = e.message;
      } finally {
        state.saving = false;
      }
    };
    const close = () => {
      if (!changed.value || confirm("Discard the changes of this segment?")) emit("close");
    };
    return { draft, box, state, sources, changed, save, close };
  },
  template: `
  <div class="modal-backdrop" @mousedown.self="close" @keydown.esc="close">
    <div class="modal" role="dialog" aria-modal="true">
      <header><PlayButton v-if="data.audio" :start="row.start" :end="row.end" /> <span class="name">corrected (gold)</span> <span class="muted small">{{ row.time }} · {{ data.gold_file }}</span></header>
      <p v-if="row.plain_sources" class="muted small" style="margin:.2rem 0">One segment of the audio chunk {{ row.chunk_time }}: the model texts below are the whole chunk.</p>
      <textarea ref="box" v-model="draft" rows="4" @keydown.ctrl.enter="save" @keydown.meta.enter="save"></textarea>
      <div class="toolbar" style="margin:.4rem 0 .8rem">
        <button class="primary" :disabled="!changed || state.saving" @click="save">{{ state.saving ? "Saving…" : "Save" }}</button>
        <button @click="close">Cancel</button>
        <button :disabled="!changed" @click="draft = row.gold_raw">Reset</button>
        <span class="muted small">Ctrl+Enter to save · Esc to cancel</span>
        <span v-if="state.error" class="error small">{{ state.error }}</span>
      </div>
      <div class="muted small" style="margin-bottom:.3rem">Copy the text of another transcript into the gold, doubt tags included (marks: differences with the saved gold, tags ignored):</div>
      <div class="sources">
        <div v-for="src in sources" :key="src.key" class="source" :class="src.text === null ? 'na' : (src.worst ? 'worst--' + src.worst : (src.severity ? 'sev-' + src.severity : ''))">
          <button :disabled="src.text === null" @click="draft = src.raw" :title="'Copy into the gold'">{{ src.name }}</button>
          <span class="muted small">{{ src.detail }}</span>
          <div class="text">
            <em v-if="src.text === null" class="muted">no segment</em>
            <span v-else-if="src.plain">{{ src.text }}</span>
            <span v-else-if="src.pieces" class="seg-text"><Pieces :items="src.pieces" /><span v-if="src.same" class="muted small"> (= gold)</span></span>
            <span v-else-if="src.html" v-html="src.html"></span>
            <span v-else>{{ src.text }} <span class="muted small">(= gold)</span></span>
          </div>
        </div>
      </div>
    </div>
  </div>`,
};

const CorrectionSegments = {
  components: { GoldEditor },
  props: ["data"],
  emits: ["changed"],
  setup(props, { emit }) {
    const onlyDiff = ref(true);
    const editing = ref(null);
    const saved = () => { editing.value = null; emit("changed"); };
    const outputs = computed(() => props.data.outputs);
    const rows = computed(() => props.data.segments.filter((r) => !onlyDiff.value || r.initial.severity || Object.values(r.cells).some((c) => c.severity)));
    const counts = computed(() => {
      const result = { initial: { fold: 0, norm: 0, minor: 0 } };
      for (const o of outputs.value) result[o.key] = { fold: 0, norm: 0, minor: 0 };
      for (const r of props.data.segments) {
        if (r.initial.severity) result.initial[r.initial.severity]++;
        for (const [key, cell] of Object.entries(r.cells)) if (cell.severity) result[key][cell.severity]++;
      }
      return result;
    });
    const total = (c) => c.fold + c.norm + c.minor;
    return { onlyDiff, rows, outputs, counts, total, editing, saved };
  },
  template: `
  <div class="toolbar">
    <label><input type="checkbox" v-model="onlyDiff"> only segments with a difference</label>
    <span class="small muted">{{ rows.length }} / {{ data.segments.length }} segments</span>
    <span class="small"><mark class="fold">real error</mark> (wer_fold) · <mark class="norm">transliteration variant</mark> (wer_norm only) · <mark class="minor">minor</mark> (case, accents, apostrophes, hyphens) · ‸ missing words</span>
  </div>
  <table style="margin-bottom:1rem">
    <thead><tr><th class="l">segments different from corrected</th><th>initial</th><th v-for="o in outputs">{{ o.model }}</th></tr></thead>
    <tbody><tr><td class="l">count <span class="n fold">fold</span><span class="n norm">norm</span><span class="n minor">minor</span></td>
      <td>{{ total(counts.initial) }}<span class="n fold">{{ counts.initial.fold }}</span><span class="n norm">{{ counts.initial.norm }}</span><span class="n minor">{{ counts.initial.minor }}</span></td>
      <td v-for="o in outputs"><template v-if="o.output === null">–</template><template v-else>{{ total(counts[o.key]) }}<span class="n fold">{{ counts[o.key].fold }}</span><span class="n norm">{{ counts[o.key].norm }}</span><span class="n minor">{{ counts[o.key].minor }}</span></template></td>
    </tr></tbody>
  </table>
  <div class="tablewrap"><table class="segments">
    <thead><tr><th class="l">time</th><th class="l">initial</th><th class="l">corrected (gold)</th><th class="l" v-for="o in outputs">{{ o.model }}<div class="muted small">{{ o.prompt }} · r{{ o.repeat }}</div></th></tr></thead>
    <tbody>
      <tr v-for="r in rows" :key="r.start">
        <td class="ts">{{ r.time }}</td>
        <td :class="r.initial.severity ? 'sev-' + r.initial.severity : ''"><span v-if="r.initial.html" v-html="r.initial.html"></span><span v-else>{{ r.initial.text }}</span></td>
        <td class="gold editable" title="Click to edit the gold" @click="editing = r">{{ r.gold }}</td>
        <td v-for="o in outputs" :class="o.output === null ? 'na' : (r.cells[o.key]?.severity ? 'sev-' + r.cells[o.key].severity : '')">
          <template v-if="o.output !== null && r.cells[o.key]?.severity"><span v-html="r.cells[o.key].html"></span></template>
        </td>
      </tr>
    </tbody>
  </table></div>
  <p class="small muted">Model cells: empty = same words as corrected.md; grey = no output. Click a gold cell to edit corrected.md.</p>
  <GoldEditor v-if="editing" :data="data" :row="editing" @close="editing = null" @saved="saved" />`,
};

/** Segments of a correction in Hebrew script: colors and counters from the categories of the metrics
 * (backend metrics/hebrew.py compare_unit), so they match hebrew_identification / wer_french. */
const HebrewSegments = {
  components: { GoldEditor, Pieces, AudioBar, PlayButton },
  props: ["data"],
  emits: ["changed"],
  setup(props, { emit }) {
    const minimum = ref("any");
    const editing = ref(null);
    const saved = () => { editing.value = null; emit("changed"); };
    const outputs = computed(() => props.data.outputs);
    const judge = computed(() => props.data.judge || null);
    // "after": colors and counters after the judge (critical / significant / minor / none).
    const view = ref(props.data.judge && Object.values(props.data.judge.judged).some(Boolean) ? "after" : "before");
    const judged = computed(() => view.value === "after" && judge.value !== null);
    watch(view, () => { minimum.value = "any"; });
    // Levels of the current view, from the most to the least serious: {key, label, parts: [{key, label}]}.
    const levels = computed(() => (judged.value
      ? judge.value.legend.map((l) => ({ key: l.level, label: l.label, parts: l.parts, css: l.level === "unjudged" ? "sev--error tok--unjudged" : "jl--" + l.level }))
      : props.data.segment_legend.map((s) => ({ key: s.severity, label: s.label, css: "sev--" + s.severity,
        parts: s.categories.map((c) => ({ key: c.category, label: c.label })) }))));
    const rank = (level) => { const i = levels.value.findIndex((l) => l.key === level); return i < 0 ? Infinity : i; };
    const cellWorst = (cell) => (judged.value ? cell.judge_worst : cell.worst);
    const cellClass = (cell) => {
      const worst = cellWorst(cell);
      if (!worst) return "seg-text";
      if (!judged.value) return "seg-text worst--" + worst;
      return "seg-text " + (worst === "unjudged" ? "worst--" + cell.worst : "jworst--" + worst);
    };
    // Transcription: one row per audio chunk (several gold segments), the ASR column for comparison only.
    const chunks = props.data.row_unit === "chunk";
    const unit = chunks ? "audio chunks" : "segments";
    // The ASR column is only for comparison in transcription: hidden by default (always shown in correction).
    const showAsr = ref(!chunks);
    const rows = computed(() => props.data.segments.filter((r) => {
      const worst = Math.min(...Object.values(r.cells).map((c) => (c.missing ? 0 : rank(cellWorst(c)))));
      if (minimum.value === "all") return true;
      if (minimum.value === "any") return worst < Infinity || (!chunks && r.initial.changed > 0) || r.doubts > 0;
      return worst <= rank(minimum.value);
    }));
    /** Editor row of one gold segment of a chunk: its ASR segment and the chunk texts of the models as sources. */
    const editSegment = (r, g) => {
      editing.value = {
        start: g.start, end: g.end, time: g.time, gold_raw: g.raw, plain_sources: true, chunk_time: r.time,
        initial: { text: g.initial, raw: g.initial, changed: null },
        cells: Object.fromEntries(Object.entries(r.cells).filter(([, c]) => c.text).map(([k, c]) => [k, { text: c.text, raw: c.raw }])),
      };
    };
    const totals = props.data.segment_totals;
    const countsOf = (key) => (judged.value ? judge.value.totals[key] : totals.models[key]) || {};
    const count = (key, level) => level.parts.reduce((n, p) => n + (countsOf(key)[p.key] || 0), 0);
    const breakdown = (key, level) => level.parts.map((p) => `${p.label}: ${countsOf(key)[p.key] || 0}`).join("\n");
    const partsOf = (level) => level.parts.map((p) => p.label).join(", ");
    const visibleLevels = computed(() => levels.value.filter((l) => l.key !== "unjudged" || outputs.value.some((o) => count(o.key, l) > 0)));
    const suspects = (key) => countsOf(key).gold_suspect || 0;
    const acceptable = (key) => countsOf(key).both_acceptable || 0;
    const notJudged = computed(() => (judge.value ? outputs.value.filter((o) => o.output !== null && !judge.value.judged[o.key]).map((o) => o.model) : []));
    return { minimum, editing, saved, outputs, judge, view, judged, levels, visibleLevels, rows, totals, count, breakdown,
      partsOf, cellClass, cellWorst, suspects, acceptable, notJudged, chunks, unit, editSegment, showAsr };
  },
  template: `
  <AudioBar v-if="data.audio" :data="data" />
  <div class="toolbar">
    <span v-if="judge" class="seg-toggle" title="Colors and counters before / after the judge (correction_judge)">
      <button :class="{ on: view === 'before' }" @click="view = 'before'">before judge</button><button :class="{ on: view === 'after' }" @click="view = 'after'">after judge</button>
    </span>
    <label>show <select v-model="minimum">
      <option value="any">{{ unit }} with a difference</option>
      <option v-for="l in visibleLevels" :value="l.key">{{ l.label }} or worse</option>
      <option value="all">all {{ unit }}</option>
    </select></label>
    <span class="small muted">{{ rows.length }} / {{ data.segments.length }} {{ unit }}</span>
    <span class="small"><span class="tok tok--gold_doubt sev--doubt">questionable gold (&lt;d&gt;)</span>: {{ totals.gold_doubts }}</span>
    <label v-if="chunks" class="small" title="Raw ASR transcript (initial.md) of the same span, for comparison"><input type="checkbox" v-model="showAsr"> show ASR (initial.md)</label>
    <span v-if="showAsr" class="small"><span class="tok tok--gold_changed sev--cosmetic">{{ chunks ? 'differs from the gold' : 'changed by the gold' }}</span> ({{ chunks ? 'ASR' : 'initial' }}): {{ totals.initial_changes }}</span>
    <span class="small muted">glossary: {{ totals.glossary_entries }} entries</span>
  </div>
  <p v-if="judged && notJudged.length" class="small muted">Not judged yet: {{ notJudged.join(", ") }} (run the scoring with the judge: <code>python -m bench.run &lt;campaign&gt; --only score</code>).</p>
  <table style="margin-bottom:1rem">
    <thead><tr><th class="l">{{ judged ? 'impact after the judge' : 'differences with corrected.md' }}</th><th v-for="o in outputs">{{ o.model }}</th></tr></thead>
    <tbody>
      <tr v-for="l in visibleLevels" :key="l.key">
        <td class="l" :title="partsOf(l)"><span :class="['tok', l.css]">{{ l.label }}</span> <span class="muted small">{{ partsOf(l) }}</span></td>
        <td v-for="o in outputs" :title="breakdown(o.key, l)"><template v-if="o.output === null">–</template><template v-else>{{ count(o.key, l) }}</template></td>
      </tr>
      <tr v-if="judged">
        <td class="l"><span class="tok tok--suspect jl--none">gold suspects</span> <span class="muted small">the judge says the output is right, not the gold (review corrected.md)</span></td>
        <td v-for="o in outputs" :title="'both acceptable: ' + acceptable(o.key)"><template v-if="o.output === null">–</template><template v-else>{{ suspects(o.key) }}</template></td>
      </tr>
    </tbody>
  </table>
  <div class="tablewrap"><table class="segments">
    <thead><tr><th class="l">{{ chunks ? 'audio chunk' : 'time' }}</th><th v-if="showAsr" class="l">{{ chunks ? 'ASR (initial.md)' : 'initial' }}</th><th class="l">corrected (gold)</th><th class="l" v-for="o in outputs">{{ o.model }}<div class="muted small">{{ o.prompt }} · r{{ o.repeat }}</div></th></tr></thead>
    <tbody>
      <tr v-for="r in rows" :key="r.start + '-' + r.end">
        <td class="ts"><PlayButton v-if="data.audio" :start="r.start" :end="r.end" /> {{ r.time }}<div v-if="chunks && !r.chunk" class="muted small">no chunk</div></td>
        <td v-if="showAsr" class="seg-text"><Pieces :items="r.initial.pieces" /></td>
        <td v-if="chunks" class="gold seg-text">
          <span v-for="g in r.gold_segments" :key="g.start + '-' + g.end" class="gold-seg" :title="g.time + ' · click to edit this segment of the gold'" @click="editSegment(r, g)"><Pieces :items="g.pieces" /></span>
        </td>
        <td v-else class="gold editable seg-text" title="Click to edit the gold" @click="editing = r"><Pieces :items="r.gold_pieces" /></td>
        <td v-for="o in outputs" :class="o.output === null || !r.cells[o.key] || r.cells[o.key].other_chunk ? 'na' : (r.cells[o.key].missing ? 'worst--error' : cellClass(r.cells[o.key]))">
          <em v-if="r.cells[o.key]?.missing" class="muted">missing segment</em>
          <em v-else-if="r.cells[o.key]?.other_chunk" class="muted">cut into other chunks</em>
          <template v-else>
            <em v-if="r.cells[o.key]?.no_text" class="muted">no text for this chunk (NONE or skipped) </em>
            <Pieces v-if="r.cells[o.key]?.worst" :items="r.cells[o.key].pieces" :judged="judged" />
          </template>
        </td>
      </tr>
    </tbody>
  </table></div>
  <p class="small muted">Model cells: empty = same words as corrected.md; grey = no output. Hover a marked word for its category, the gold form and the rendering of both forms<template v-if="judged">, and the verdict of the judge (blue outline: gold suspect; red / purple with a "?" : not judged)</template>. <template v-if="chunks">One row per audio chunk of the models (the gold segments whose middle falls in it, as the metrics); the ASR column ("show ASR") is the raw transcript of the same span, for comparison. Click a gold segment to edit it in corrected.md.</template><template v-else>Click a gold cell to edit corrected.md.</template></p>
  <GoldEditor v-if="editing" :data="data" :row="editing" @close="editing = null" @saved="saved" />`,
};

const SideBySide = {
  props: ["data"],
  setup(props) {
    const raw = ref(false);
    const showInput = ref(false);
    const columns = computed(() => {
      const cols = [];
      if (showInput.value) cols.push({ key: "input", name: `input (${props.data.input_file})`, text: props.data.input, css: "" });
      if (props.data.gold_file) cols.push({ key: "gold", name: `gold (${props.data.gold_file})`, text: props.data.gold, css: "gold" });
      for (const o of props.data.outputs) {
        cols.push({ key: o.key, name: o.model, sub: `${o.prompt} · r${o.repeat}`, text: o.output, error: o.error, css: "", output: o });
      }
      return cols;
    });
    const words = (t) => (t || "").split(/\s+/).filter(Boolean).length;
    return { raw, showInput, columns, markdown, words };
  },
  template: `
  <div class="toolbar">
    <label><input type="checkbox" v-model="raw"> raw markdown</label>
    <label><input type="checkbox" v-model="showInput"> show the input ({{ data.input_file }})</label>
  </div>
  <div class="columns" :style="{ gridTemplateColumns: 'repeat(' + columns.length + ', minmax(320px, 1fr))' }">
    <div v-for="c in columns" class="textcol" :class="c.css">
      <header><span class="name">{{ c.name }}</span> <span class="muted small">{{ c.sub }} · {{ words(c.text) }} words</span></header>
      <div v-if="c.error" class="body error">{{ c.error }}</div>
      <div v-else-if="raw || c.key === 'input'" class="body raw">{{ c.text }}</div>
      <div v-else class="body markdown" v-html="markdown(c.text)"></div>
    </div>
  </div>`,
};

const ELEMENT_MARKS = { present: "●", implicit: "◐", distorted: "◇", missing: "○" };

const IdeasMatrix = {
  props: ["data"],
  setup(props) {
    const open = ref(new Set());
    const onlyNotPresent = ref(false);
    const outputs = computed(() => props.data.outputs.filter((o) => o.output !== null));
    const score = (o) => o.scores.find((s) => s.metric === "idea_coverage");
    const verdict = (o, id) => score(o)?.details?.verdicts?.find((v) => v.id === id) || null;
    const ideas = computed(() => (props.data.ideas || []).filter((idea) =>
      !onlyNotPresent.value || outputs.value.some((o) => verdict(o, idea.id) && verdict(o, idea.id).verdict !== "present")));
    const toggle = (id) => {
      const next = new Set(open.value);
      next.has(id) ? next.delete(id) : next.add(id);
      open.value = next;
    };
    const note = (v) => (v.judge_verdict && v.judge_verdict !== v.verdict
      ? (v.verdict === "absent" ? "judge: " + v.judge_verdict + ", no quote found in the output" : "judge: present, but not every element is")
      : "");
    const pct = (d, key) => (d && d[key] != null ? Math.round(d[key] * 100) : 0);
    return { open, onlyNotPresent, outputs, score, verdict, ideas, toggle, note, pct, ELEMENT_MARKS };
  },
  template: `
  <p class="small muted">Rule given to the judge: <b>present</b> = all essential elements explicitly stated; <b>partial</b> = at least one essential element missing, only implied or distorted;
    <b>absent</b> = the idea is no longer recognizable. Applied again by code: a present verdict with an element that is not present counts as partial (↓), a verdict without any quote found in the output counts as absent (✗).
    Elements: ● present ◐ implicit ◇ distorted ○ missing. Click an idea for the elements and the quotes.</p>
  <div class="toolbar"><label><input type="checkbox" v-model="onlyNotPresent"> only ideas not present for some model</label></div>
  <div class="tablewrap"><table class="ideas">
    <thead><tr><th>#</th><th class="l">idea</th><th class="l">importance</th>
      <th v-for="o in outputs" class="l">{{ o.model }}
        <div v-if="score(o)" class="small muted">{{ (score(o).value * 100).toFixed(1) }} %</div>
        <div v-if="score(o) && score(o).details.present_rate != null" class="distribution" :title="score(o).details.present + ' present, ' + score(o).details.partial + ' partial, ' + score(o).details.absent + ' absent'">
          <span class="v-present" :style="{ width: pct(score(o).details, 'present_rate') + '%' }"></span><span class="v-partial" :style="{ width: pct(score(o).details, 'partial_rate') + '%' }"></span><span class="v-absent" :style="{ width: pct(score(o).details, 'absent_rate') + '%' }"></span>
        </div>
        <div v-if="score(o) && score(o).details.present_rate != null" class="small muted">{{ score(o).details.present }} / {{ score(o).details.partial }} / {{ score(o).details.absent }}</div>
        <div v-else-if="!score(o)" class="small muted">not judged</div></th></tr></thead>
    <tbody>
      <template v-for="idea in ideas" :key="idea.id">
        <tr class="clickable" @click="toggle(idea.id)">
          <td>{{ idea.id }}</td><td class="idea">{{ idea.text }}</td><td class="l">{{ idea.importance }}</td>
          <td v-for="o in outputs" class="cellv">
            <template v-if="verdict(o, idea.id)">
              <span class="verdict" :class="'v-' + verdict(o, idea.id).verdict" :title="note(verdict(o, idea.id))">{{ verdict(o, idea.id).verdict }}<template v-if="note(verdict(o, idea.id))"> {{ verdict(o, idea.id).verdict === 'absent' ? '✗' : '↓' }}</template></span>
              <span class="elements" :title="(verdict(o, idea.id).elements || []).map(e => e.status + ': ' + e.element).join('\\n')"><span v-for="e in verdict(o, idea.id).elements || []" :class="'e-' + e.status">{{ ELEMENT_MARKS[e.status] }}</span></span>
              <div v-if="verdict(o, idea.id).missing" class="small muted">{{ verdict(o, idea.id).missing }}</div>
            </template>
            <span v-else class="muted">–</span>
          </td>
        </tr>
        <tr v-if="open.has(idea.id)" class="expanded">
          <td></td><td colspan="2" class="small muted">elements: {{ verdict(outputs[0], idea.id)?.elements_source === 'dataset' ? 'from the dataset' : 'broken down by the judge' }}</td>
          <td v-for="o in outputs" class="small">
            <template v-if="verdict(o, idea.id)">
              <div v-for="e in verdict(o, idea.id).elements || []"><span :class="'e-' + e.status">{{ ELEMENT_MARKS[e.status] }}</span> {{ e.element }} <span class="muted">({{ e.status }})</span></div>
              <div v-for="q in verdict(o, idea.id).quotes || []" class="quote"><em>« {{ q.text }} »</em> <span :title="q.found ? 'found in the output' : 'not found in the output'">{{ q.found ? '✓' : '✗' }}</span></div>
            </template>
          </td>
        </tr>
      </template>
    </tbody>
  </table></div>`,
};

const CATEGORIES = ["wrong_reference", "contradicted", "model_error", "content_added", "extrapolation", "unverified",
  "speaker_corrected", "quote_added", "reference_added", "missing"];

function escapeHtml(text) {
  return text.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

/** Output text with quotes highlighted, sorted by start (overlapping quotes: the first one wins).
 * A highlight is a claim ({id, category, penalized}) or carries its own {id, cls, title}. */
function highlightOutput(text, highlights, prefix) {
  let html = "", position = 0;
  for (const h of highlights || []) {
    if (h.start < position) continue;
    const cls = h.cls || `claim c-${h.category}${h.penalized ? " penalized" : ""}`;
    const title = h.title || `#${h.id} ${h.category}`;
    html += escapeHtml(text.slice(position, h.start));
    html += `<mark id="${prefix}-${h.id}" class="${cls}" title="${escapeHtml(title)}">${escapeHtml(text.slice(h.start, h.end))}</mark>`;
    position = h.end;
  }
  return html + escapeHtml(text.slice(position));
}

const ClaimsView = {
  props: ["data"],
  setup(props) {
    const onlyPenalized = ref(false);
    const showText = ref(true);
    const outputs = computed(() => props.data.outputs.filter((o) => o.output !== null));
    const score = (o) => o.scores.find((s) => s.metric === "faithfulness");
    const issues = (o) => (score(o)?.details.issues || []).filter((i) => !onlyPenalized.value || i.penalized);
    const prefix = (o) => `claim-${o.key.replace(/[^\w-]/g, "_")}`;
    const reveal = (o, issue) => {
      const mark = document.getElementById(`${prefix(o)}-${issue.id}`);
      if (!mark) return;
      mark.scrollIntoView({ behavior: "smooth", block: "center" });
      mark.classList.add("flash");
      setTimeout(() => mark.classList.remove("flash"), 1200);
    };
    const sefariaUrl = (r) => (r?.slug ? `https://www.sefaria.org/${encodeURIComponent(r.slug)}` : null);
    const refStatus = (r) => (!r ? "" : !r.found ? "not found on Sefaria" : r.match ? r.match : "not checked");
    return { onlyPenalized, showText, outputs, score, issues, prefix, reveal, sefariaUrl, refStatus, highlightOutput, CATEGORIES };
  },
  template: `
  <p class="small muted">Claims of each output checked against the lesson ({{ data.input_file }}); supported claims are not listed.
    <b>Penalized</b> categories (campaign <code>penalize</code>) lower the score, the others are only reported.
    Click a claim to show its passage in the output. Source quote ✗ = not found in the transcript (the judge may have invented it).</p>
  <div class="toolbar">
    <label><input type="checkbox" v-model="onlyPenalized"> only penalized claims</label>
    <label><input type="checkbox" v-model="showText"> show the output with the claims highlighted</label>
  </div>
  <div v-for="o in outputs" class="panel">
    <h3 style="margin-top:0">{{ o.model }} <span class="muted small">{{ o.prompt }} · r{{ o.repeat }}</span>
      <template v-if="score(o)"> – {{ (score(o).value * 100).toFixed(1) }} % ({{ score(o).details.claims }} claims,
        {{ score(o).details.penalized ?? '?' }} penalized, {{ score(o).details.reported ?? '?' }} reported, {{ score(o).details.major ?? '?' }} major)</template></h3>
    <div v-if="!score(o)" class="muted">Not judged.</div>
    <template v-else>
      <div style="margin-bottom:.5rem"><span v-for="k in CATEGORIES" v-show="score(o).details[k]" class="verdict" :class="'c-' + k" style="margin-right:.3rem">{{ k }}: {{ score(o).details[k] }}</span></div>
      <div :style="{ display: 'grid', gridTemplateColumns: showText ? 'minmax(0, 3fr) minmax(0, 2fr)' : '1fr', gap: '.75rem', alignItems: 'start' }">
        <div class="tablewrap">
          <table class="ideas claims">
            <thead><tr><th>#</th><th class="l">category</th><th class="l">claim / explanation</th><th class="l">output</th><th class="l">source</th><th class="l">reference</th></tr></thead>
            <tbody>
              <tr v-for="i in issues(o)" class="clickable" @click="reveal(o, i)">
                <td>{{ i.id }}</td>
                <td class="l"><span class="verdict" :class="'c-' + (i.category || i.verdict)">{{ i.category || i.verdict }}</span>
                  <div class="small muted">{{ i.severity }}{{ i.penalized ? ' · penalized' : '' }}</div>
                  <div v-if="i.believes" class="small muted" title="who the judge believes is right">believes: {{ i.believes }}</div></td>
                <td class="idea">{{ i.claim }}<div v-if="i.explanation" class="small" style="margin-top:.25rem">{{ i.explanation }}</div></td>
                <td class="idea small"><em>{{ i.output_quote }}</em> <span :title="i.output_found ? 'found in the output' : 'not found in the output'">{{ i.output_found ? '✓' : '✗' }}</span></td>
                <td class="idea small">
                  <template v-if="i.source_quote"><span v-if="i.source_time" class="tag">{{ i.source_time }}</span>
                    <em>{{ i.source_quote }}</em> <span :title="i.source_found ? 'found in the transcript' : 'not found in the transcript'">{{ i.source_found ? '✓' : '✗' }}</span></template>
                  <span v-else-if="i.quote !== undefined"><em>{{ i.quote }}</em></span>
                  <span v-else class="muted">nothing related in the lesson</span></td>
                <td class="idea small"><template v-if="i.reference">
                  <a v-if="sefariaUrl(i.reference)" :href="sefariaUrl(i.reference)" target="_blank" @click.stop>{{ i.reference.sefaria_ref || i.reference.reference }}</a>
                  <span v-else>{{ i.reference.reference }}</span>
                  <div><span class="verdict" :class="i.reference.found && i.reference.match !== 'differs' ? 'c-speaker_corrected' : 'c-wrong_reference'">{{ refStatus(i.reference) }}</span></div>
                  <div v-if="i.reference.explanation" class="muted">{{ i.reference.explanation }}</div></template></td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="showText" class="textcol"><header><span class="name">output</span> <span class="muted small">quotes highlighted by category</span></header>
          <div class="body raw" v-html="highlightOutput(o.output, score(o).details.highlights, prefix(o))"></div></div>
      </div>
    </template>
  </div>`,
};

const IdeasView = {
  props: ["data"],
  setup(props) {
    const onlyNotPresent = ref(true);
    const showText = ref(true);
    const outputs = computed(() => props.data.outputs.filter((o) => o.output !== null));
    const score = (o) => o.scores.find((s) => s.metric === "idea_coverage");
    const verdicts = (o) => (score(o)?.details.verdicts || []).filter((v) => !onlyNotPresent.value || v.verdict !== "present");
    const prefix = (o) => `idea-${o.key.replace(/[^\w-]/g, "_")}`;
    const highlights = (o) => (score(o)?.details.verdicts || [])
      .flatMap((v) => (v.quotes || []).map((q, k) => ({ ...q, v, k })))
      .filter((q) => q.found && q.start != null)
      .sort((a, b) => a.start - b.start)
      .map((q) => ({ id: `${q.v.id}-${q.k}`, start: q.start, end: q.end, cls: `claim v-${q.v.verdict}`,
                     title: `idea ${q.v.id} (${q.v.verdict}): ${q.v.idea}` }));
    const reveal = (o, v, k) => {
      const index = k ?? (v.quotes || []).findIndex((q) => q.found);
      const mark = index >= 0 && document.getElementById(`${prefix(o)}-${v.id}-${index}`);
      if (!mark) return;
      mark.scrollIntoView({ behavior: "smooth", block: "center" });
      mark.classList.add("flash");
      setTimeout(() => mark.classList.remove("flash"), 1200);
    };
    const note = (v) => (!v.judge_verdict ? "no verdict from the judge"
      : v.judge_verdict === v.verdict ? ""
      : v.verdict === "absent" ? `judge: ${v.judge_verdict}, but no quote found in the output`
      : "judge: present, but not every element is present");
    const pct = (x) => (x != null ? (x * 100).toFixed(0) + " %" : "?");
    return { onlyNotPresent, showText, outputs, score, verdicts, prefix, highlights, reveal, note, pct, highlightOutput, ELEMENT_MARKS };
  },
  template: `
  <p class="small muted">Verdicts of the judge per output. <b>present</b> = all essential elements explicitly stated; <b>partial</b> = at least one essential element missing, only implied or distorted;
    <b>absent</b> = the idea is no longer recognizable. Click an idea (or a quote) to show its passage in the output. Quote ✗ = not found in the output (the judge may have invented it).</p>
  <div class="toolbar">
    <label><input type="checkbox" v-model="onlyNotPresent"> only ideas not present</label>
    <label><input type="checkbox" v-model="showText"> show the output with the quotes highlighted</label>
  </div>
  <div v-for="o in outputs" class="panel">
    <h3 style="margin-top:0">{{ o.model }} <span class="muted small">{{ o.prompt }} · r{{ o.repeat }}</span>
      <template v-if="score(o)"> – {{ (score(o).value * 100).toFixed(1) }} % ({{ score(o).details.ideas }} ideas)</template></h3>
    <div v-if="!score(o)" class="muted">Not judged.</div>
    <template v-else>
      <div style="margin-bottom:.5rem">
        <span class="verdict v-present" style="margin-right:.3rem">present: {{ score(o).details.present }} ({{ pct(score(o).details.present_rate) }})</span>
        <span class="verdict v-partial" style="margin-right:.3rem">partial: {{ score(o).details.partial }} ({{ pct(score(o).details.partial_rate) }})</span>
        <span class="verdict v-absent" style="margin-right:.3rem">absent: {{ score(o).details.absent }} ({{ pct(score(o).details.absent_rate) }})</span>
        <span v-if="score(o).details.elements" class="small muted">elements:
          <template v-for="(n, s) in score(o).details.elements"><span :class="'e-' + s">{{ ELEMENT_MARKS[s] }}</span> {{ s }} {{ n }}&nbsp; </template></span>
        <span v-if="score(o).details.missed_high" class="verdict v-absent">{{ score(o).details.missed_high }} high-importance idea(s) missed</span>
      </div>
      <div :style="{ display: 'grid', gridTemplateColumns: showText ? 'minmax(0, 3fr) minmax(0, 2fr)' : '1fr', gap: '.75rem', alignItems: 'start' }">
        <div class="tablewrap">
          <table class="ideas claims">
            <thead><tr><th>#</th><th class="l">verdict</th><th class="l">idea / what is missing</th><th class="l">essential elements</th><th class="l">quotes of the output</th></tr></thead>
            <tbody>
              <tr v-if="!verdicts(o).length"><td colspan="5" class="muted">Every idea is present.</td></tr>
              <tr v-for="v in verdicts(o)" class="clickable" @click="reveal(o, v)">
                <td>{{ v.id }}</td>
                <td class="l"><span class="verdict" :class="'v-' + v.verdict">{{ v.verdict }}</span>
                  <div class="small muted">{{ v.importance }}</div>
                  <div v-if="note(v)" class="small warning" style="margin:0">{{ note(v) }}</div></td>
                <td class="idea">{{ v.idea }}<div v-if="v.missing" class="small" style="margin-top:.25rem">{{ v.missing }}</div></td>
                <td class="idea small">
                  <div v-for="e in v.elements || []"><span :class="'e-' + e.status">{{ ELEMENT_MARKS[e.status] }}</span> {{ e.element }}
                    <span v-if="e.status !== 'present'" class="muted">({{ e.status }})</span></div>
                  <div class="muted" style="margin-top:.2rem">{{ v.elements_source === 'dataset' ? 'from the dataset' : 'broken down by the judge' }}</div></td>
                <td class="idea small">
                  <div v-for="(q, k) in v.quotes || []" class="quote" @click.stop="reveal(o, v, k)"><em>« {{ q.text }} »</em>
                    <span :title="q.found ? 'found in the output' : 'not found in the output'">{{ q.found ? '✓' : '✗' }}</span></div>
                  <span v-if="!(v.quotes || []).length" class="muted">no quote</span></td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="showText" class="textcol"><header><span class="name">output</span> <span class="muted small">quotes highlighted by verdict</span></header>
          <div class="body raw" v-html="highlightOutput(o.output, highlights(o), prefix(o))"></div></div>
      </div>
    </template>
  </div>`,
};

const HebrewExpressionsView = {
  props: ["data"],
  setup(props) {
    const onlyProblems = ref(true);
    const showText = ref(true);
    const outputs = computed(() => props.data.outputs.filter((o) => o.output !== null));
    const score = (o) => o.scores.find((s) => s.metric === "hebrew_expression_format");
    const items = (o) => (score(o)?.details.items || []).map((item, index) => ({ ...item, index }))
      .filter((item) => !onlyProblems.value || !item.compliant);
    const prefix = (o) => `hebexpr-${o.key.replace(/[^\w-]/g, "_")}`;
    const verdictOf = (item, form) => (form === "full" ? "present" : item.compliant ? "present" : form === "no_translation" ? "partial" : "absent");
    const highlights = (o) => (score(o)?.details.items || [])
      .flatMap((item, index) => (item.spans || []).map((s, k) => ({ ...s, item, index, k })))
      .sort((a, b) => a.start - b.start)
      .map((s) => ({ id: `${s.index}-${s.k}`, start: s.start, end: s.end, cls: `claim v-${verdictOf(s.item, s.form)}`,
                     title: `${s.item.expression}: ${s.form === "full" ? "full form" : s.item.problem || "introduced in full form elsewhere"}` }));
    const reveal = (o, item) => {
      const mark = document.getElementById(`${prefix(o)}-${item.index}-0`);
      if (!mark) return;
      mark.scrollIntoView({ behavior: "smooth", block: "center" });
      mark.classList.add("flash");
      setTimeout(() => mark.classList.remove("flash"), 1200);
    };
    const pct = (x) => (x != null ? (x * 100).toFixed(0) + " %" : "?");
    return { onlyProblems, showText, outputs, score, items, prefix, highlights, reveal, pct, highlightOutput };
  },
  template: `
  <p class="small muted">Rule 2: a Hebrew expression of several words is written at least once (normally at its first occurrence) as Hebrew + transliteration + translation,
    e.g. וְאָהַבְתָּ לְרֵעֲךָ כָּמוֹךָ (<em>Ve'ahavta lere'akha kamokha</em>, "tu aimeras ton prochain comme toi-même"), then transliteration only.
    Expressions are runs of words not in the French dictionary, italic transliterations and Hebrew script. Highlights: green = full form or compliant expression, orange = no translation, red = other problems. Click an expression to show its first occurrence.</p>
  <div class="toolbar">
    <label><input type="checkbox" v-model="onlyProblems"> only non-compliant expressions</label>
    <label><input type="checkbox" v-model="showText"> show the output with the expressions highlighted</label>
  </div>
  <div v-for="o in outputs" class="panel">
    <h3 style="margin-top:0">{{ o.model }} <span class="muted small">{{ o.prompt }} · r{{ o.repeat }}</span>
      <template v-if="score(o) && score(o).value != null"> – {{ (score(o).value * 100).toFixed(1) }} % ({{ score(o).details.compliant }} / {{ score(o).details.expressions }} expressions)</template></h3>
    <div v-if="!score(o)" class="muted">Not scored.</div>
    <div v-else-if="!score(o).details.expressions" class="muted">No Hebrew expression found.</div>
    <template v-else>
      <div style="margin-bottom:.5rem">
        <span class="verdict v-present" style="margin-right:.3rem">compliant: {{ score(o).details.compliant }}</span>
        <span class="verdict v-partial" style="margin-right:.3rem">no translation: {{ score(o).details.no_translation }}</span>
        <span class="verdict v-absent" style="margin-right:.3rem">no Hebrew: {{ score(o).details.no_hebrew }}</span>
        <span class="verdict v-absent" style="margin-right:.3rem">no transliteration: {{ score(o).details.no_transliteration }}</span>
        <span class="small muted">full form at the first occurrence: {{ pct(score(o).details.first_occurrence_rate) }}<template v-if="score(o).details.translation_after">
          · {{ score(o).details.translation_after }} translation(s) given just after the parenthesis</template></span>
      </div>
      <div :style="{ display: 'grid', gridTemplateColumns: showText ? 'minmax(0, 2fr) minmax(0, 3fr)' : '1fr', gap: '.75rem', alignItems: 'start' }">
        <div class="tablewrap">
          <table class="ideas claims">
            <thead><tr><th class="l">expression (first occurrence)</th><th class="l">status</th><th>occurrences</th><th title="full form at the first occurrence">first</th></tr></thead>
            <tbody>
              <tr v-if="!items(o).length"><td colspan="4" class="muted">Every expression complies.</td></tr>
              <tr v-for="item in items(o)" class="clickable" @click="reveal(o, item)">
                <td class="idea"><em>{{ item.expression }}</em></td>
                <td class="l"><span class="verdict" :class="item.compliant ? 'v-present' : item.problem === 'no translation' ? 'v-partial' : 'v-absent'">{{ item.compliant ? 'compliant' : item.problem }}</span></td>
                <td>{{ item.occurrences }}</td>
                <td>{{ item.first_occurrence ? '✓' : '✗' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="showText" class="textcol"><header><span class="name">output</span> <span class="muted small">expressions highlighted</span></header>
          <div class="body raw" v-html="highlightOutput(o.output, highlights(o), prefix(o))"></div></div>
      </div>
    </template>
  </div>`,
};

const SUPPORT_VERDICTS = ["supported", "misplaced", "unverified", "extrapolation", "contradicted", "invented", "missing"];

/** Task `ideas`: each extracted idea checked against the paragraphs of the lesson. */
const IdeaSupportView = {
  props: ["data"],
  setup(props) {
    const onlyProblems = ref(true);
    const open = ref(new Set());
    const outputs = computed(() => props.data.outputs.filter((o) => o.output !== null));
    const score = (o) => o.scores.find((s) => s.metric === "idea_support");
    const hasProblem = (r) => r.verdict !== "supported" || r.expected_type || !r.idea_type || !r.verbatim_found;
    const rows = (o) => (score(o)?.details.rows || []).filter((r) => !onlyProblems.value || hasProblem(r));
    const key = (o, r) => `${o.key}#${r.id}`;
    const toggle = (o, r) => {
      const next = new Set(open.value);
      if (!next.delete(key(o, r))) next.add(key(o, r));
      open.value = next;
    };
    /** Cited paragraphs, then the ones where the evidence was found. */
    const paragraphs = (r) => [...new Set([...r.paragraph_ids, ...r.evidence])]
      .map((id) => ({ id, cited: r.paragraph_ids.includes(id), evidence: r.evidence.includes(id), text: props.data.paragraphs?.[id] || "" }));
    return { onlyProblems, open, outputs, score, rows, key, toggle, paragraphs, percent, SUPPORT_VERDICTS };
  },
  template: `
  <p class="small muted">Title and summary of each extracted idea checked against the paragraphs it cites. <b>misplaced</b> = said in the lesson, but not (or only partly) in the cited paragraphs (counts for half);
    <b>unverified</b> = judged supported, but the quote of the judge is not in the lesson. Click an idea to read its paragraphs.</p>
  <div class="toolbar"><label><input type="checkbox" v-model="onlyProblems"> only ideas with a problem (verdict, type or verbatim)</label></div>
  <div v-for="o in outputs" class="panel">
    <h3 style="margin-top:0">{{ o.model }} <span class="muted small">{{ o.prompt }} · r{{ o.repeat }}</span>
      <template v-if="score(o)"> – {{ percent(score(o).value) }} <span class="muted small">(right types: {{ percent(score(o).details.type_accuracy) }})</span></template></h3>
    <div v-if="!score(o)" class="muted">Not judged.</div>
    <template v-else>
      <div style="margin-bottom:.5rem"><span v-for="v in SUPPORT_VERDICTS" v-show="score(o).details[v]" class="verdict" :class="'s-' + v" style="margin-right:.3rem">{{ v }}: {{ score(o).details[v] }}</span></div>
      <p v-if="!rows(o).length" class="muted">No problem found.</p>
      <div v-else class="tablewrap"><table class="ideas">
        <thead><tr><th>#</th><th class="l">verdict</th><th class="l">idea / explanation</th><th class="l">type</th><th class="l">paragraphs</th><th class="l">passage found by the judge</th></tr></thead>
        <tbody><template v-for="r in rows(o)" :key="r.id">
          <tr class="clickable" @click="toggle(o, r)">
            <td>{{ r.id }}</td>
            <td class="l"><span class="verdict" :class="'s-' + r.verdict">{{ r.verdict }}</span>
              <div v-if="r.judge_verdict && r.judge_verdict !== r.verdict" class="small muted">judge: {{ r.judge_verdict }}</div></td>
            <td class="idea"><b>{{ r.title }}</b><div>{{ r.summary }}</div>
              <div v-if="r.explanation" class="small warning" style="margin:.25rem 0 0">{{ r.explanation }}</div></td>
            <td class="l small">{{ r.idea_type || 'unknown type' }}<div v-if="r.expected_type" class="warning" style="margin:0">rather: {{ r.expected_type }}</div></td>
            <td class="l small">{{ r.paragraph_ids.join(', ') }}<div v-if="r.verdict === 'misplaced' && r.evidence.length" class="warning" style="margin:0">found in: {{ r.evidence.join(', ') }}</div></td>
            <td class="idea small"><em v-if="r.source_quote">« {{ r.source_quote }} »</em><span v-else class="muted">none</span>
              <template v-if="r.source_quote"> {{ r.evidence.length ? '✓' : '✗' }}</template></td>
          </tr>
          <tr v-if="open.has(key(o, r))" class="expanded"><td></td><td colspan="5">
            <div class="small" style="margin-bottom:.35rem">verbatim {{ r.verbatim_found ? '✓' : '✗ (not in the cited paragraphs)' }}: <em>« {{ r.verbatim }} »</em></div>
            <div class="sources"><div v-for="p in paragraphs(r)" class="source"><b>[{{ p.id }}]</b>
              <span class="muted small">{{ p.cited ? 'cited' : 'not cited' }}{{ p.evidence ? ' · passage found here' : '' }}</span><div class="text">{{ p.text }}</div></div></div></td></tr>
        </template></tbody>
      </table></div>
    </template>
  </div>`,
};

const RubricView = {
  props: ["data"],
  setup(props) {
    const outputs = computed(() => props.data.outputs.filter((o) => o.output !== null));
    const scoresOf = (o) => o.scores.filter((s) => s.metric === "judge_rubric");
    const rubrics = computed(() => {
      const byName = new Map();
      for (const o of outputs.value) for (const s of scoresOf(o)) {
        const name = s.details.rubric || "rubric";
        if (!byName.has(name)) byName.set(name, { name, version: s.details.rubric_version, scale: s.details.scale, criteria: s.details.criteria || [] });
      }
      return [...byName.values()];
    });
    const score = (o, rubric) => scoresOf(o).find((s) => (s.details.rubric || "rubric") === rubric.name);
    const cell = (o, rubric, cid) => score(o, rubric)?.details.criteria?.find((c) => c.criterion === cid) || null;
    const best = (rubric, cid) => {
      const values = outputs.value.map((o) => cell(o, rubric, cid)?.score).filter((v) => v != null);
      return values.length >= 2 ? Math.max(...values) : null;
    };
    const num = (v, digits = 1) => (v == null ? "–" : Number.isInteger(v) ? String(v) : v.toFixed(digits));
    return { outputs, rubrics, score, cell, best, num };
  },
  template: `
  <p class="small muted">Style grades of the LLM judge. Anchored criteria: score given by the judge after its justification; checklist criteria: score computed from the yes/no checks passed.
    The judge is warned against generous grades and against preferring longer texts: compare with <b>length ratio</b> (words of the output / words of the input).</p>
  <div v-for="rubric in rubrics" class="panel">
    <h3 style="margin-top:0">{{ rubric.name }} <span class="muted small">v{{ rubric.version }} · scale {{ rubric.scale?.join('–') }}</span></h3>
    <div class="tablewrap"><table class="ideas rubric">
      <thead><tr><th class="l">criterion</th>
        <th v-for="o in outputs" class="l">{{ o.model }}<div class="muted small">{{ o.prompt }} · r{{ o.repeat }}</div></th></tr></thead>
      <tbody>
        <tr class="total"><td class="l"><b>weighted grade</b></td>
          <td v-for="o in outputs"><b>{{ num(score(o, rubric)?.value, 2) }}</b>
            <span class="muted small"> · length ratio {{ num(score(o, rubric)?.details.length_ratio, 2) }} · {{ score(o, rubric)?.details.words ?? '–' }} words</span></td></tr>
        <tr v-for="c in rubric.criteria">
          <td class="idea"><b>{{ c.criterion }}</b> <span class="muted small">× {{ c.weight }} · {{ c.source === 'checks' ? 'checklist' : 'anchors' }}</span>
            <div class="small muted">{{ c.definition }}</div></td>
          <td v-for="o in outputs" class="cellv" :class="{ best: cell(o, rubric, c.criterion)?.score != null && cell(o, rubric, c.criterion)?.score === best(rubric, c.criterion) }">
            <template v-if="cell(o, rubric, c.criterion)">
              <span class="grade">{{ num(cell(o, rubric, c.criterion).score) }}</span>
              <div v-if="cell(o, rubric, c.criterion).justification" class="small">{{ cell(o, rubric, c.criterion).justification }}</div>
              <div v-for="k in cell(o, rubric, c.criterion).checks || []" class="small" :title="k.evidence || ''">
                <span :class="k.passed ? 'e-present' : 'e-missing'">{{ k.passed === null ? '?' : k.passed ? '✓' : '✗' }}</span> {{ k.question }}
                <em v-if="k.evidence && !k.passed" class="muted">« {{ k.evidence }} »</em></div>
            </template>
            <span v-else class="muted">not judged</span>
          </td>
        </tr>
      </tbody>
    </table></div>
  </div>`,
};

const LessonView = {
  components: { CorrectionSegments, HebrewSegments, SideBySide, IdeasMatrix, IdeasView, IdeaSupportView, ClaimsView, HebrewExpressionsView, RubricView, ScoresTable },
  setup() {
    const state = reactive({ data: null, error: null, loading: false, tab: null });
    const selected = computed(() => (route.query.m ? route.query.m.split(",").filter(Boolean) : null));
    const load = () => {
      state.error = null; state.loading = true;
      const params = new URLSearchParams();
      const keys = selected.value || storedSelection(route.params.c, route.params.s);
      if (keys && keys.length) params.set("candidates", keys.join(","));
      if (route.query.r !== undefined && route.query.r !== "") params.set("repeat", route.query.r);
      api(`/campaigns/${enc(route.params.c)}/steps/${enc(route.params.s)}/lessons/${enc(route.params.l)}?${params}`)
        .then((d) => {
          state.data = d;
          const tabs = tabsOf(d).map((t) => t.id);
          if (!tabs.includes(state.tab)) state.tab = tabs[0];
        })
        .catch((e) => (state.error = e.message))
        .finally(() => (state.loading = false));
    };
    watch(() => [route.params.c, route.params.s, route.params.l, route.query.m, route.query.r], load, { immediate: true });

    const tabsOf = (d) => {
      const has = (metric) => d.outputs.some((o) => o.scores.some((s) => s.metric === metric)) || d.columns.some((c) => c.metric === metric);
      if (d.task === "correction") return [{ id: "segments", label: "Segments" }, { id: "texts", label: "Full texts" }, { id: "scores", label: "Scores" }];
      if (d.task === "transcription") return [{ id: "segments", label: "Audio chunks" }, { id: "texts", label: "Full texts" }, { id: "scores", label: "Scores" }];
      const tabs = [{ id: "texts", label: "Gold vs outputs" }];
      if (d.ideas?.length && has("idea_coverage")) {
        tabs.push({ id: "ideas", label: "Ideas (matrix)" }, { id: "idea_details", label: "Ideas (details)" });
      }
      if (has("idea_support")) tabs.push({ id: "support", label: "Support" });
      if (has("faithfulness")) tabs.push({ id: "claims", label: "Claims" });
      if (has("hebrew_expression_format")) tabs.push({ id: "hebrew", label: "Hebrew expressions" });
      if (has("judge_rubric")) tabs.push({ id: "rubric", label: d.task === "ideas" ? "Quality" : "Style" });
      tabs.push({ id: "scores", label: "Scores" });
      return tabs;
    };
    const tabs = computed(() => (state.data ? tabsOf(state.data) : []));
    const navigate = (changes) => {
      const query = { m: route.query.m, r: route.query.r, ...(changes.query || {}) };
      go({ c: route.params.c, s: route.params.s, l: changes.lesson || route.params.l }, query);
    };
    const toggle = (key) => {
      const current = state.data.selected;
      const next = current.includes(key) ? current.filter((k) => k !== key) : [...state.data.candidates.map((c) => c.key).filter((k) => current.includes(k) || k === key)];
      storeSelection(route.params.c, route.params.s, next);
      navigate({ query: { m: next.join(",") } });
    };
    const shift = (delta) => {
      const lessons = state.data.lessons;
      const index = lessons.indexOf(state.data.lesson);
      navigate({ lesson: lessons[(index + delta + lessons.length) % lessons.length] });
    };
    return { state, tabs, navigate, toggle, shift, route, go, load };
  },
  template: `
  <div v-if="state.error" class="error">{{ state.error }}</div>
  <div v-else-if="!state.data" class="loading">Loading lesson…</div>
  <template v-else>
    <div class="toolbar">
      <h1 style="margin:0">{{ state.data.lesson }}</h1>
      <span class="muted">{{ state.data.step }} ({{ state.data.task }})</span>
      <button @click="shift(-1)" title="previous lesson">‹</button>
      <select :value="state.data.lesson" @change="navigate({ lesson: $event.target.value })">
        <option v-for="l in state.data.lessons" :value="l">{{ l }}</option>
      </select>
      <button @click="shift(1)" title="next lesson">›</button>
      <label v-if="state.data.repeats.length > 1">repeat
        <select :value="route.query.r ?? ''" @change="navigate({ query: { r: $event.target.value } })">
          <option value="">first OK</option><option v-for="r in state.data.repeats" :value="r">r{{ r }}</option>
        </select></label>
      <span v-if="state.loading" class="muted small">loading…</span>
    </div>
    <div class="toolbar">
      <span class="muted small">models</span>
      <div class="chips"><span v-for="c in state.data.candidates" class="chip" :class="{ on: state.data.selected.includes(c.key) }" @click="toggle(c.key)">{{ c.model }}<span v-if="new Set(state.data.candidates.map(x => x.prompt)).size > 1"> / {{ c.prompt }}</span></span></div>
    </div>
    <div v-if="state.data.meta" class="muted small" style="margin-bottom:.6rem">
      <template v-for="k in ['lesson', 'speaker', 'topic', 'audio_quality']"><span v-if="state.data.meta[k]" class="tag">{{ k }}: {{ state.data.meta[k] }}</span></template>
    </div>
    <nav class="tabs" role="tablist"><a v-for="t in tabs" role="tab" tabindex="0" :class="{ on: state.tab === t.id }" @click="state.tab = t.id" @keydown.enter="state.tab = t.id">{{ t.label }}</a></nav>
    <HebrewSegments v-if="state.tab === 'segments' && state.data.segment_view === 'hebrew'" :data="state.data" @changed="load" />
    <CorrectionSegments v-else-if="state.tab === 'segments'" :data="state.data" @changed="load" />
    <SideBySide v-else-if="state.tab === 'texts'" :data="state.data" />
    <IdeasMatrix v-else-if="state.tab === 'ideas'" :data="state.data" />
    <IdeaSupportView v-else-if="state.tab === 'support'" :data="state.data" />
    <IdeasView v-else-if="state.tab === 'idea_details'" :data="state.data" />
    <ClaimsView v-else-if="state.tab === 'claims'" :data="state.data" />
    <HebrewExpressionsView v-else-if="state.tab === 'hebrew'" :data="state.data" />
    <RubricView v-else-if="state.tab === 'rubric'" :data="state.data" />
    <ScoresTable v-else-if="state.tab === 'scores'" :data="state.data" />
  </template>`,
};

// --------------------------------------------------------------------------- //
// App shell
// --------------------------------------------------------------------------- //

// --------------------------------------------------------------------------- //
// Faithfulness of a multi-document synthesis
// --------------------------------------------------------------------------- //

const SECTION_COLUMNS = [
  { key: "claims", label: "claims", help: "Atomic claims the judge split the section into" },
  { key: "value", label: "faithfulness", help: "Share of the claims that are not penalized" },
  { key: "penalized", label: "penalized", help: "Claims not supported by the cited paragraphs" },
  { key: "misplaced", label: "misplaced citations", help: "Supported claims whose evidence is in another paragraph than the cited one (does not change the value)" },
  { key: "uncited", label: "uncited claims", help: "Supported claims without citation after them in their paragraph (does not change the value)" },
];
const sectionNumber = (section, key) => (Array.isArray(section[key]) ? section[key].length : section[key]);
const SECTION_STATUS = { no_source: "no source", not_judged: "not judged" };

/** Loads the synthesis of the route; kept when only the section changes. */
function useSynthesis() {
  const state = reactive({ data: null, error: null });
  watch(() => route.params.y, (name) => {
    state.data = null; state.error = null;
    if (!name) return;
    api(`/syntheses/${enc(name)}`)
      .then((d) => { if (route.params.y === name) state.data = d; })
      .catch((e) => { if (route.params.y === name) state.error = e.message; });
  }, { immediate: true });
  return state;
}

const SynthesisDashboard = {
  setup() {
    const state = useSynthesis();
    const sort = ref(null); // null: order of the synthesis; else a column, worst first
    const rows = computed(() => {
      const list = state.data.sections.map((section, i) => ({ section, number: i + 1 }));
      const key = sort.value;
      if (!key) return list;
      const rank = ({ section }) => (key === "value" ? -(section.value ?? 2) : sectionNumber(section, key));
      return list.sort((a, b) => rank(b) - rank(a) || a.number - b.number);
    });
    return { state, sort, rows, go, percent, localTime, sectionNumber, SECTION_COLUMNS, SECTION_STATUS };
  },
  template: `
  <div v-if="state.error" class="error">{{ state.error }}</div>
  <div v-else-if="!state.data" class="loading">Loading synthesis…</div>
  <template v-else>
    <h1>{{ state.data.summary.name }}</h1>
    <div class="muted">{{ state.data.summary.campaign }}</div>
    <div class="muted small"><code>configs/{{ state.data.summary.config }}</code> – judge {{ state.data.summary.judge.model }}
      ({{ state.data.summary.judge.provider }}) – {{ localTime(state.data.summary.updated_at) }}</div>
    <p v-if="state.data.summary.sections < state.data.summary.sections_total" class="warning">
      Partial run: {{ state.data.summary.sections }} of {{ state.data.summary.sections_total }} sections (<code>--limit</code>).</p>
    <p v-if="state.data.summary.not_judged" class="warning">{{ state.data.summary.not_judged }} section(s) not judged: run the command again.</p>
    <div class="kpis">
      <div class="kpi"><div class="v">{{ percent(state.data.summary.value) }}</div><div class="l">faithfulness</div></div>
      <div class="kpi"><div class="v">{{ state.data.summary.sections }}</div><div class="l">sections</div></div>
      <div class="kpi"><div class="v">{{ state.data.summary.claims }}</div><div class="l">claims</div></div>
      <div class="kpi"><div class="v">{{ state.data.summary.penalized }}</div><div class="l">penalized</div></div>
      <div class="kpi"><div class="v">{{ state.data.summary.misplaced }}</div><div class="l">misplaced citations</div></div>
      <div class="kpi"><div class="v">{{ state.data.summary.uncited }}</div><div class="l">uncited claims</div></div>
    </div>
    <div class="panel">
      <h2>Sections</h2>
      <p class="small muted">Click a column to put the worst sections first, a section to read its findings.</p>
      <div class="scroll"><table>
        <thead><tr>
          <th><a @click="sort = null">#</a></th><th class="l">section</th>
          <th v-for="c in SECTION_COLUMNS" :title="c.help"><a @click="sort = c.key">{{ c.label }}{{ sort === c.key ? (c.key === 'value' ? ' ↑' : ' ↓') : '' }}</a></th>
        </tr></thead>
        <tbody><tr v-for="r in rows" :key="r.number" class="clickable" @click="go({ y: state.data.summary.name, n: r.number })">
          <td>{{ r.number }}</td><td class="l"><bdi dir="ltr">{{ r.section.title }}</bdi></td>
          <td v-for="c in SECTION_COLUMNS">
            <template v-if="c.key === 'value'">{{ SECTION_STATUS[r.section.status] || percent(r.section.value) }}</template>
            <template v-else>{{ r.section.status === 'not_judged' ? '–' : sectionNumber(r.section, c.key) }}</template></td>
        </tr></tbody>
      </table></div>
    </div>
  </template>`,
};

/** Findings of a section, in one list: penalized / reported claims, then the citations to check. */
function sectionFindings(section) {
  const citations = (entries, category, explanation) =>
    entries.map((e) => ({ ...e, category, explanation, penalized: false, output_found: true, source_found: true }));
  return [
    ...section.issues.map((i) => ({ ...i, cited: null })),
    ...citations(section.misplaced, "misplaced_citation", "Supported, but by another paragraph than the cited one."),
    ...citations(section.uncited, "uncited", "Supported, but no citation follows the claim in its paragraph."),
  ];
}

/** Text of a section cut into [{ text, finding } | { number }]: findings highlighted, citations at their place.
 * Overlapping findings: the first one of the text wins. In the template, &lrm; keeps the citations in
 * order between two Hebrew words. */
function sectionPieces(section, findings) {
  const byId = new Map(findings.map((f) => [f.id, f]));
  const marks = [...section.highlights, ...section.misplaced, ...section.uncited]
    .filter((h) => byId.has(h.id)).sort((a, b) => a.start - b.start);
  const pieces = [];
  let position = 0, next = 0;
  const push = (end, finding) => {
    let first = true;
    const add = (stop) => {
      if (stop > position) { pieces.push({ text: section.text.slice(position, stop), finding, first }); first = false; }
      position = stop;
    };
    while (next < section.citations.length && section.citations[next].position <= end) {
      add(section.citations[next].position);
      pieces.push({ number: section.citations[next].number });
      next += 1;
    }
    add(end);
  };
  for (const mark of marks) {
    if (mark.start < position) continue;
    push(mark.start, null);
    push(mark.end, byId.get(mark.id));
  }
  push(section.text.length, null);
  return pieces;
}

const SynthesisSection = {
  setup() {
    const state = useSynthesis();
    const onlyPenalized = ref(false);
    const number = computed(() => Number(route.params.n));
    const section = computed(() => state.data?.sections[number.value - 1] || null);
    const findings = computed(() => (section.value ? sectionFindings(section.value) : []).filter((f) => !onlyPenalized.value || f.penalized));
    const pieces = computed(() => (section.value ? sectionPieces(section.value, findings.value) : []));
    const sourceText = computed(() => Object.fromEntries((section.value?.sources || []).map((s) => [s.number, `${s.label}\n${s.text}`])));
    const move = (delta) => go({ y: route.params.y, n: number.value + delta });
    const reveal = (id) => {
      const element = document.getElementById(id);
      if (!element) return;
      element.scrollIntoView({ behavior: "smooth", block: "center" });
      element.classList.add("flash");
      setTimeout(() => element.classList.remove("flash"), 1200);
    };
    const sefariaUrl = (r) => (r?.slug ? `https://www.sefaria.org/${enc(r.slug)}` : null);
    const refStatus = (r) => (!r.found ? "not found on Sefaria" : r.match || "not checked");
    return { state, onlyPenalized, number, section, findings, pieces, sourceText, move, reveal, sefariaUrl, refStatus, percent, SECTION_STATUS };
  },
  template: `
  <div v-if="state.error" class="error">{{ state.error }}</div>
  <div v-else-if="!state.data" class="loading">Loading synthesis…</div>
  <div v-else-if="!section" class="error">Unknown section.</div>
  <template v-else>
    <h1><bdi dir="ltr">{{ section.title }}</bdi></h1>
    <div class="toolbar">
      <button :disabled="number <= 1" @click="move(-1)">← previous</button>
      <span class="muted">section {{ number }} / {{ state.data.sections.length }}</span>
      <button :disabled="number >= state.data.sections.length" @click="move(1)">next →</button>
      <b>{{ SECTION_STATUS[section.status] || percent(section.value) }}</b>
      <span class="muted">{{ section.claims }} claims, {{ section.penalized }} penalized, {{ section.misplaced.length }} misplaced, {{ section.uncited.length }} uncited</span>
      <label><input type="checkbox" v-model="onlyPenalized"> only penalized claims</label>
    </div>
    <p v-if="section.status === 'no_source'" class="warning">This section cites no paragraph: there is nothing to check it against.</p>
    <p v-else-if="section.status === 'not_judged'" class="warning">The judge failed on this section: run the command again.</p>
    <div class="columns synthesis-columns">
      <div class="textcol"><header><span class="name">section</span> <span class="muted small">click a citation to show its paragraph</span></header>
        <div class="body prose"><template v-for="(p, i) in pieces" :key="i"><template v-if="p.number">&lrm;<bdi dir="ltr"><sup><a :title="sourceText[p.number]" @click="reveal('source-' + p.number)">[{{ p.number }}]</a></sup></bdi>&lrm;</template><mark
          v-else-if="p.finding" :id="p.first ? 'finding-' + p.finding.id : null" class="claim" :class="['c-' + p.finding.category, { penalized: p.finding.penalized }]"
          :title="'#' + p.finding.id + ' ' + p.finding.category + '\\n' + p.finding.explanation">{{ p.text }}</mark><template v-else>{{ p.text }}</template></template></div></div>
      <div class="textcol"><header><span class="name">cited paragraphs</span></header>
        <div class="body sources" style="padding-top:.7rem"><div v-for="s in section.sources" :key="s.number" :id="'source-' + s.number" class="source">
          <b>[{{ s.number }}]</b> <span class="muted small"><bdi dir="ltr">{{ s.label }}</bdi></span><div class="text">{{ s.text }}</div></div>
          <span v-if="!section.sources.length" class="muted">none</span></div></div>
    </div>
    <div class="panel" style="margin-top:1rem">
      <h2>Findings</h2>
      <p class="small muted">Supported claims with the right citation are not listed. Only penalized claims lower the value; misplaced
        and uncited ones are to be checked by a person (two lessons can say the same thing). Click a claim to show it in the text.
        ✗ = quote not found (the judge may have invented it).</p>
      <p v-if="!findings.length" class="muted">No finding.</p>
      <div v-else class="scroll"><table class="ideas claims">
        <thead><tr><th>#</th><th class="l">category</th><th class="l">claim / explanation</th><th class="l">section</th><th class="l">source</th><th class="l">reference</th></tr></thead>
        <tbody><tr v-for="f in findings" :key="f.category + f.id" class="clickable" @click="reveal('finding-' + f.id)">
          <td>{{ f.id }}</td>
          <td><span class="verdict" :class="'c-' + f.category">{{ f.category }}</span>
            <div v-if="f.severity" class="small muted">{{ f.severity }}{{ f.penalized ? ' · penalized' : '' }}</div>
            <div v-if="f.believes" class="small muted" title="who the judge believes is right">believes: {{ f.believes }}</div></td>
          <td class="idea">{{ f.claim }}<div v-if="f.explanation" class="small" style="margin-top:.25rem">{{ f.explanation }}</div></td>
          <td class="idea small"><em>{{ f.output_quote }}</em> {{ f.output_found ? '' : '✗' }}</td>
          <td class="idea small">
            <div v-if="f.cited">cited: <template v-if="f.cited.length"><a v-for="n in f.cited" @click.stop="reveal('source-' + n)">[{{ n }}]</a></template><template v-else>none</template></div>
            <div v-if="f.evidence.length">found in: <a v-for="n in f.evidence" @click.stop="reveal('source-' + n)">[{{ n }}]</a></div>
            <template v-if="f.source_quote"><em>{{ f.source_quote }}</em> {{ f.source_found ? '' : '✗' }}</template>
            <span v-else class="muted">nothing related in the cited paragraphs</span></td>
          <td class="idea small"><template v-if="f.reference">
            <a v-if="sefariaUrl(f.reference)" :href="sefariaUrl(f.reference)" target="_blank" rel="noopener" @click.stop>{{ f.reference.sefaria_ref || f.reference.reference }}</a>
            <span v-else>{{ f.reference.reference }}</span>
            <div><span class="verdict" :class="f.reference.found && f.reference.match !== 'differs' ? 'c-speaker_corrected' : 'c-wrong_reference'">{{ refStatus(f.reference) }}</span></div>
            <div v-if="f.reference.explanation" class="muted">{{ f.reference.explanation }}</div></template></td>
        </tr></tbody>
      </table></div>
    </div>
  </template>`,
};

const App = {
  components: { CampaignList, CampaignDashboard, StepView, LessonView, SynthesisDashboard, SynthesisSection },
  setup() {
    const campaigns = ref([]);
    const syntheses = ref([]);
    api("/campaigns").then((c) => (campaigns.value = c)).catch(() => {});
    api("/syntheses").then((s) => (syntheses.value = s)).catch(() => {});
    // The options of the selector are routes: a campaign (c) or a synthesis (y).
    const selected = computed(() => (route.params.y ? `y/${route.params.y}` : route.params.c ? `c/${route.params.c}` : ""));
    const select = (value) => go({ [value[0]]: value.slice(2) });
    const steps = computed(() => campaigns.value.find((c) => c.stem === route.params.c)?.steps || []);
    return { route, go, campaigns, syntheses, selected, select, steps };
  },
  template: `
  <header class="top">
    <a class="brand" @click="go({})">Bench review</a>
    <div class="crumbs">
      <select :value="selected" @change="select($event.target.value)">
        <option value="" disabled>Select a campaign…</option>
        <optgroup label="Campaigns"><option v-for="c in campaigns" :value="'c/' + c.stem">{{ c.name }} ({{ c.stem }})</option></optgroup>
        <optgroup v-if="syntheses.length" label="Synthesis faithfulness"><option v-for="s in syntheses" :value="'y/' + s.name">{{ s.name }}</option></optgroup>
      </select>
      <template v-if="route.params.c">
        <span class="sep">›</span><a @click="go({ c: route.params.c })">dashboard</a>
        <template v-for="s in steps"><span class="sep">·</span>
          <a @click="go({ c: route.params.c, s: s.name })" :style="{ fontWeight: route.params.s === s.name ? 700 : 400 }">{{ s.name }}</a></template>
      </template>
      <template v-if="route.params.l"><span class="sep">›</span><span>{{ route.params.l }}</span></template>
      <template v-if="route.params.y">
        <span class="sep">›</span><a @click="go({ y: route.params.y })">sections</a>
        <template v-if="route.params.n"><span class="sep">›</span><span>{{ route.params.n }}</span></template>
      </template>
    </div>
  </header>
  <main>
    <CampaignList v-if="route.name === 'list'" />
    <CampaignDashboard v-else-if="route.name === 'campaign'" />
    <StepView v-else-if="route.name === 'step'" />
    <LessonView v-else-if="route.name === 'lesson'" />
    <SynthesisDashboard v-else-if="route.name === 'synthesis'" />
    <SynthesisSection v-else-if="route.name === 'synthesis-section'" />
  </main>`,
};

createApp(App).mount("#app");
