// Benchmark page: runs, saved results, charts and tables. All numbers come from the backend.
import * as api from './api.js';

const $ = (id) => document.getElementById(id);
const { Chart } = window;
Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
const CPSAT = '#257de0';
const HEURISTIC = '#00a67d';
const charts = [];

const OUTCOMES = {
  proven_optimal: 'Cheapest box proven', proven_infeasible: 'Proven that no box fits',
  feasible: 'Feasible only', timed_out: 'Timed out',
};
const COMPARISONS = {
  cpsat_cheaper: 'CP-SAT cheaper', same_price: 'Same price',
  heuristic_cheaper: 'Heuristic cheaper', neither: 'Neither found a box',
};

const seconds = (s) => (s < 0.01 ? s.toFixed(4) : s < 1 ? s.toFixed(3) : s.toFixed(2));

function table(id, columns, rows) {
  const head = document.createElement('tr');
  head.append(...columns.map(([name, , left]) => cell('th', name, left)));
  const body = rows.map((row) => {
    const tr = document.createElement('tr');
    tr.append(...columns.map(([, value, left]) => cell('td', value(row) ?? '–', left)));
    return tr;
  });
  const [thead, tbody] = [document.createElement('thead'), document.createElement('tbody')];
  thead.append(head);
  tbody.append(...body);
  $(id).replaceChildren(thead, tbody);
}

function cell(tag, text, left) {
  const e = document.createElement(tag);
  e.textContent = text;
  if (left) e.className = 'left';
  return e;
}

const axis = (text, extra = {}) => ({ title: { display: true, text }, grid: { color: '#e6eaee' }, ...extra });

function draw(id, config) {
  charts.push(new Chart($(id), config));
}

function drawTimes(sizes, runs) {
  const line = (label, key, color, shape) => ({
    type: 'line', label, data: sizes.map((s) => ({ x: s.items, y: s[key] })),
    borderColor: color, backgroundColor: color, borderWidth: 2, pointRadius: 5, pointStyle: shape,
  });
  const dots = (label, key, color, shift, shape) => ({
    type: 'scatter', label, data: runs.map((r) => ({ x: r.settings.items + shift, y: r.results[key], run: r })),
    backgroundColor: `${color}55`, borderWidth: 0, pointRadius: 4, pointStyle: shape,
  });
  const limit = runs[0].time_limit_s;
  draw('time-chart', {
    data: { datasets: [
      line('CP-SAT median', 'cpsat_median_s', CPSAT, 'circle'),
      line('Heuristic median', 'heuristic_median_s', HEURISTIC, 'rect'),
      dots('CP-SAT case', 'cpsat_s', CPSAT, 0.15, 'circle'),
      dots('Heuristic case', 'heuristic_s', HEURISTIC, -0.15, 'rect'),
    ] },
    options: {
      maintainAspectRatio: false, animation: false,
      scales: {
        x: axis('Items in the order', { type: 'linear', min: sizes[0].items - 1, max: sizes.at(-1).items + 1,
          afterBuildTicks: (a) => { a.ticks = sizes.map((s) => ({ value: s.items })); } }),
        y: axis(`Seconds (limit ${limit} s)`, { type: 'logarithmic',
          afterBuildTicks: (a) => { a.ticks = a.ticks.filter((t) => Number.isInteger(Math.round(Math.log10(t.value) * 1e6) / 1e6)); },
          ticks: { callback: (v) => String(v) } }),
      },
      plugins: {
        legend: { position: 'bottom', labels: { usePointStyle: true } },
        tooltip: { callbacks: {
          title: () => '',
          label: ({ raw, dataset }) => (raw.run
            ? `${dataset.label}: ${raw.run.settings.items} items, ${raw.run.settings.family}, ${seconds(raw.y)} s`
            : `${dataset.label}: ${raw.x} items, ${seconds(raw.y)} s`),
        } },
      },
    },
  });
}

function drawStack(id, sizes, series) {
  draw(id, {
    type: 'bar',
    data: {
      labels: sizes.map((s) => s.items),
      datasets: series.map(([label, key, color]) => ({
        label, data: sizes.map((s) => s[key]), backgroundColor: color,
        borderColor: '#fff', borderWidth: 1, maxBarThickness: 44,
      })),
    },
    options: {
      maintainAspectRatio: false, animation: false,
      interaction: { mode: 'index' },
      scales: {
        x: axis('Items in the order', { stacked: true, grid: { display: false } }),
        y: axis('Cases', { stacked: true, ticks: { precision: 0 } }),
      },
      plugins: {
        legend: { position: 'bottom' },
        tooltip: { callbacks: { title: ([t]) => `${t.label} items` } },
      },
    },
  });
}

function headline({ benchmark, sizes, practical_limit: limit }) {
  const largest = sizes.at(-1).items;
  if (!limit) return `Even at ${sizes[0].items} items, fewer than 90% of cases ended with a proof within ${benchmark.time_limit_s} seconds.`;
  const more = limit === largest ? ' That was the largest size tested, so the real limit may be higher.' : '';
  return `Practical limit here: ${limit} items. At this and every smaller size tested, at least 90% of cases ended with a proof within ${benchmark.time_limit_s} seconds.${more}`;
}

async function show(id) {
  const report = await api.getExperiment(id);
  const { benchmark: b, sizes } = report;
  $('report').hidden = false;
  $('headline').textContent = headline(report);
  $('facts').textContent = [
    b.complete ? '' : 'This benchmark was stopped early, so some sizes may be missing cases.',
    `${b.runs.length} cases on ${b.machine}, ${new Date(b.created_at).toLocaleString()}.`,
    `OR-Tools ${b.ortools}, ${b.workers} solver workers, Python ${b.python}.`,
    `The app currently uses CP-SAT for up to ${b.app_item_limit} items.`,
    'The cases have no weight, upright or fragile rules, and other orders can be easier or harder.',
  ].filter(Boolean).join(' ');

  charts.splice(0).forEach((c) => c.destroy());
  drawTimes(sizes, b.runs);
  drawStack('outcome-chart', sizes, [
    ['Proven', 'proven', '#0e3d7e'], ['Feasible only', 'feasible', '#338ced'], ['Timed out', 'timed_out', '#84b9f3']]);
  drawStack('price-chart', sizes, [
    ['CP-SAT cheaper', 'cpsat_cheaper', CPSAT], ['Same price', 'same_price', '#c3cad1'],
    ['Heuristic cheaper', 'heuristic_cheaper', HEURISTIC]]);

  table('size-table', [
    ['Items', (s) => s.items], ['Cases', (s) => s.cases], ['Proven', (s) => s.proven],
    ['Feasible only', (s) => s.feasible], ['Timed out', (s) => s.timed_out],
    ['CP-SAT median, s', (s) => seconds(s.cpsat_median_s)], ['CP-SAT slowest, s', (s) => seconds(s.cpsat_slowest_s)],
    ['Heuristic median, s', (s) => seconds(s.heuristic_median_s)],
    ['CP-SAT cheaper', (s) => s.cpsat_cheaper], ['Same price', (s) => s.same_price],
    ['Heuristic cheaper', (s) => s.heuristic_cheaper], ['Peak memory, MB', (s) => s.peak_memory_mb?.toFixed(0)],
  ], sizes);
  table('case-table', [
    ['Items', (r) => r.settings.items], ['Type', (r) => r.settings.family, true], ['Seed', (r) => r.seed],
    ['CP-SAT result', (r) => OUTCOMES[r.results.outcome], true], ['CP-SAT, s', (r) => seconds(r.results.cpsat_s)],
    ['Heuristic, s', (r) => seconds(r.results.heuristic_s)], ['Price', (r) => COMPARISONS[r.results.comparison], true],
    ['Solver status for each box', (r) => r.results.solver_calls, true],
  ], b.runs);
}

async function refresh(select) {
  const { running, saved } = await api.getExperiments();
  $('saved').replaceChildren(...saved.map((s) => new Option(
    `${new Date(s.created_at).toLocaleString()}, ${s.cases} cases${s.complete ? '' : ', stopped early'}`, s.id)));
  $('saved-row').hidden = !saved.length;
  if (saved.length) {
    $('saved').value = select ?? saved[0].id;
    await show($('saved').value);
  }
  return running;
}

async function follow(job) {
  $('run-full').disabled = $('run-quick').disabled = true;
  $('stop').hidden = false;
  try {
    while (job.state === 'queued' || job.state === 'running') {
      $('run-status').textContent = job.progress ?? 'Starting…';
      await new Promise((resolve) => setTimeout(resolve, 700));
      job = await api.getJob(job.id);
    }
    if (job.state === 'failed') throw new Error(job.error);
    await refresh(job.result_id);
    $('run-status').textContent = 'Finished. The results are saved in the benchmarks folder.';
  } finally {
    $('run-full').disabled = $('run-quick').disabled = false;
    $('stop').hidden = true;
  }
}

const guard = (action) => async (...args) => {
  try {
    await action(...args);
  } catch (e) {
    $('run-status').textContent = e.message;
  }
};

$('run-full').addEventListener('click', guard(async () => follow(await api.startExperiment('full'))));
$('run-quick').addEventListener('click', guard(async () => follow(await api.startExperiment('quick'))));
$('stop').addEventListener('click', guard(async () => {
  await api.stopExperiment();
  $('run-status').textContent = 'Stopping…';
}));
$('saved').addEventListener('change', guard(() => show($('saved').value)));
guard(async () => {
  const running = await refresh();
  if (running) await follow(running);
})();
