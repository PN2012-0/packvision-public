// Analytics page: runs comparisons and shows saved ones. All numbers come from the backend's results.
import * as api from './api.js';
import { $, guard, money, percent, say, table } from './common.js';
import { setupPrices } from './prices.js';
import { describe, grouped } from './order-state.js';
import { currentOrderId, refreshJourney } from './shell.js';
import { setupTabs, showTab } from './tabs.js';
import { METHODS, bySize, costParts } from './study-math.js';

const { Chart } = window;
Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
const NAMES = { one_per_box: 'One item per box', first_fit: 'First fit', packvision: 'PackVision' };
const COLORS = { packvision: '#257de0', first_fit: '#46586e', one_per_box: '#00a67d' };
const PARTS = [['Boxes', 'boxes_cents', '#1557d0'], ['Filler', 'filler_cents', '#7db8f7'], ['Handling', 'handling_cents', '#46586e'],
  ['Vehicle', 'vehicle_fixed_cents', '#0b8f6a'], ['Distance', 'distance_cents', '#8fdcbc']];
const CLAIMS = { proven_optimal: 'cheapest boxes proven', feasible: 'cheaper boxes not ruled out' };
const MIXES = { mixed: 'All products', one_product: 'One product', bulky: 'Larger products', 'saved order': 'Saved order' };
const charts = [];
const ms = (v) => (v < 10 ? v.toFixed(1) : v.toFixed(0));

function draw(id, config) {
  charts.push(new Chart($(id), config));
}

function bars(id, labels, datasets, { x, y, format, stacked = false, log = false }) {
  // A log axis starts at the power of ten below the smallest value, so every bar is visible.
  const smallest = Math.min(...datasets.flatMap((d) => d.data).filter((v) => v > 0));
  draw(id, {
    type: 'bar',
    data: { labels, datasets: datasets.map((d) => ({ borderColor: '#fff', borderWidth: 1, borderRadius: stacked ? 0 : 4, maxBarThickness: 40, ...d })) },
    options: {
      maintainAspectRatio: false, animation: false, interaction: { mode: 'index' },
      scales: {
        x: { stacked, title: { display: Boolean(x), text: x }, grid: { display: false } },
        y: { stacked, type: log ? 'logarithmic' : 'linear', beginAtZero: !log, ...(log && { min: 10 ** Math.floor(Math.log10(smallest * 0.99)) }), title: { display: true, text: y }, grid: { color: '#e6eaee' },
          ...(log && { afterBuildTicks: (a) => { a.ticks = a.ticks.filter((t) => Number.isInteger(Math.round(Math.log10(t.value) * 1e6) / 1e6)); } }),
          ticks: { callback: (v) => (log ? String(v) : format(v)) } },
      },
      plugins: {
        legend: { position: 'bottom' },
        tooltip: { callbacks: { label: (t) => `${t.dataset.label}: ${format(t.raw)}` } },
      },
    },
  });
}

const share = (v) => `${v >= 0 ? '' : '−'}${(100 * Math.abs(v)).toFixed(1)}%`;
const signed = (cents) => `${cents < 0 ? '−' : ''}${money(Math.abs(cents))}`;

const METHOD_COLUMNS = [
  ['Method', (m) => NAMES[m.method], true], ['Boxes', (m) => m.boxes], ['Box price', (m) => money(m.boxes_cents)],
  ['Estimated total', (m) => money(m.total_cents)], ['Saved against one per box', (m) => `${signed(m.saving_cents)} (${share(m.saving_share)})`],
  ['Box space used', (m) => percent(m.space_used)], ['Vehicle trips', (m) => m.trips],
  ['Vehicle space', (m) => share(m.vehicle_space_used)], ['Vehicle weight', (m) => share(m.vehicle_weight_used)],
  ['Median time, ms', (m) => ms(m.median_ms)], ['Slowest, ms', (m) => ms(m.slowest_ms)],
];

function headline({ study: s, methods, left_out: left }) {
  const get = (name) => methods.find((m) => m.method === name);
  const [ours, simple, single] = [get('packvision'), get('first_fit'), get('one_per_box')];
  if (!ours.cases) return `None of the ${left} orders could be completed by all three methods, so there is nothing to compare.`;
  const against = (other, name) => {
    const d = other.total_cents - ours.total_cents;
    if (!d) return `the same as ${name}`;
    return `${share(Math.abs(d) / other.total_cents)} ${d >= 0 ? 'less' : 'more'} than ${name}`;
  };
  const over = s.request.order_id ? `For ${s.order_name ? `“${s.order_name}”` : 'this order'}` : `Over ${ours.cases} order${ours.cases > 1 ? 's' : ''}`;
  return `${over}, PackVision’s estimated total cost was ${against(single, 'one item per box')} and ${against(simple, 'first fit')}.`;
}

async function show(id) {
  const report = await api.getStudy(id);
  const { study: s, methods } = report;
  $('report').hidden = false;
  $('no-report').hidden = true;
  $('headline').textContent = headline(report);
  $('facts').textContent = [
    s.complete ? '' : 'This comparison was stopped early.',
    report.left_out ? `${report.left_out} of ${s.cases.length} orders are left out of the totals, because a method could not complete them. They are listed under “Every case”.` : '',
    `${s.request.name}, ${new Date(s.created_at).toLocaleString()}, ${s.machine}.`,
    s.request.order_id ? `Order: ${s.order_name ?? 'one saved order'}, with its contents at that time.` : `Variation number ${s.request.seed}.`,
    `${s.vehicle.name}, ${s.request.distance_km} km. CP-SAT limit ${s.request.time_limit_s} s.`,
    `Assumed prices: filler ${s.settings.filler_cents_per_litre} c per litre, handling ${s.settings.handling_cents_per_box} c per box and ${s.settings.handling_cents_per_item} c per item, vehicle ${money(s.vehicle.fixed_cents)} per trip and ${s.vehicle.cents_per_km} c per km.`,
  ].filter(Boolean).join(' ');
  charts.splice(0).forEach((c) => c.destroy());
  table('method-table', METHOD_COLUMNS, methods);

  const sizes = bySize(s.cases);
  const labels = sizes.map((x) => x.items);
  const series = (key) => METHODS.map((m) => ({ label: NAMES[m], backgroundColor: COLORS[m], data: sizes.map((x) => x.methods[m][key]) }));
  const perSize = { x: 'Items in the order' };
  bars('cost-chart', METHODS.map((m) => NAMES[m]), PARTS.map(([label, key, color]) => ({
    label, backgroundColor: color, data: METHODS.map((m) => costParts(s.cases, m)[key]) })), { y: 'Estimated cost', format: money, stacked: true });
  bars('price-chart', labels, series('boxes_cents'), { ...perSize, y: 'Box price per order', format: money });
  bars('box-chart', labels, series('boxes'), { ...perSize, y: 'Boxes per order', format: (v) => String(Math.round(v * 10) / 10) });
  bars('space-chart', labels, series('space_used'), { ...perSize, y: 'Box space used', format: percent });
  bars('vehicle-chart', ['Space', 'Weight limit'], METHODS.map((m) => {
    const x = methods.find((y) => y.method === m);
    return { label: NAMES[m], backgroundColor: COLORS[m], data: [x.vehicle_space_used, x.vehicle_weight_used] };
  }), { y: 'Share used', format: share });
  bars('time-chart', labels, series('pack_ms'), { ...perSize, y: 'Milliseconds', format: ms, log: true });

  table('size-table', [
    ['Items', (r) => r.items], ['Orders', (r) => r.cases], ['Method', (r) => NAMES[r.method], true], ['Boxes', (r) => r.boxes.toFixed(1)],
    ['Box price', (r) => money(r.boxes_cents)], ['Estimated total', (r) => money(r.total_cents)],
    ['Box space used', (r) => percent(r.space_used)], ['Median time, ms', (r) => ms(r.pack_ms)],
  ], sizes.flatMap((x) => METHODS.map((m) => ({ items: x.items, cases: x.cases, method: m, ...x.methods[m] }))));
  const names = Object.fromEntries(s.products.map((p) => [p.id, p.name]));
  table('case-table', [
    ['Items', (r) => r.c.items], ['Mix', (r) => MIXES[r.c.mix], true], ['Seed', (r) => r.c.seed],
    ['Order', (r) => r.c.lines.map((l) => `${l.quantity} ${names[l.product_id]}`).join(', '), true], ['Method', (r) => NAMES[r.method], true],
    ['Boxes', (r) => (r.ok ? r.boxes : '–')], ['Box price', (r) => (r.ok ? money(r.costs.boxes_cents) : '–')],
    ['Estimated total', (r) => (r.ok ? money(r.costs.total_cents) : '–')], ['Time, ms', (r) => ms(r.pack_ms)],
    ['Note', (r) => (r.ok ? CLAIMS[r.claim] ?? '' : r.problem), true],
  ], s.cases.flatMap((c) => c.results.map((r) => ({ c, ...r }))));
  await compare(report);
}

async function compare(report) {
  const id = $('other').value;
  $('other-section').hidden = !id;
  if (!id) return;
  const other = await api.getStudy(id);
  const same = JSON.stringify(report.study.cases.map((c) => c.lines)) === JSON.stringify(other.study.cases.map((c) => c.lines));
  $('other-note').textContent = same ? 'Both comparisons packed exactly the same orders.'
    : 'The two comparisons packed different orders, so compare shares rather than totals.';
  table('other-table', [['Comparison', (m) => m.from, true], ...METHOD_COLUMNS], METHODS.flatMap((name) => [report, other].map((r, i) => ({
    from: `${i ? 'Other' : 'This one'}: ${r.study.request.name}`, ...r.methods.find((m) => m.method === name) }))));
}

async function refresh(select) {
  const { running, saved } = await api.getStudies();
  const options = () => saved.map((s) => new Option(`${s.name}, ${new Date(s.created_at).toLocaleString()}, ${s.cases} order${s.cases === 1 ? '' : 's'}${s.complete ? '' : ', stopped early'}`, s.id));
  const other = $('other').value;
  $('saved').replaceChildren(...options());
  $('other').replaceChildren(new Option('Nothing', ''), ...options());
  if (saved.some((s) => s.id === other)) $('other').value = other;
  $('saved-row').hidden = !saved.length;
  if (saved.length) {
    $('saved').value = saved.some((s) => s.id === select) ? select : saved[0].id;
    await show($('saved').value);
  }
  return running;
}

async function follow(job) {
  $('run').disabled = $('repeat').disabled = true;
  $('stop').hidden = false;
  try {
    while (job.state === 'queued' || job.state === 'running') {
      say('run-status', job.progress ?? 'Starting…');
      await new Promise((resolve) => setTimeout(resolve, 400));
      job = await api.getJob(job.id);
    }
    if (job.state === 'failed') throw new Error(job.error);
    await refresh(job.result_id);
    history.replaceState(null, '', `#${job.result_id}`);
    showTab('summary-panel');
    refreshJourney();
    say('run-status', 'Finished and saved.', 'ok');
  } finally {
    $('run').disabled = $('repeat').disabled = false;
    $('stop').hidden = true;
  }
}

function toggleGenerated() {
  const one = Boolean($('experiment').elements.order.value);
  document.querySelectorAll('.generated').forEach((e) => { e.hidden = one; });
}

setupTabs();
$('experiment').elements.order.addEventListener('change', toggleGenerated);
$('experiment').addEventListener('submit', guard('run-status', async (event) => {
  event.preventDefault();
  const f = $('experiment').elements;
  const sizes = f.sizes.value.split(/[\s,]+/).filter(Boolean).map(Number);
  if (!f.order.value && (!sizes.length || sizes.length > 8 || sizes.some((n) => !Number.isInteger(n) || n < 1 || n > 60))) {
    throw new Error('Enter up to eight order sizes from 1 to 60, separated by commas.');
  }
  const mixes = [...document.querySelectorAll('[name=mix]:checked')].map((m) => m.value);
  await follow(await api.startStudy({
    name: f.name.value.trim() || 'Comparison', order_id: f.order.value || null, sizes: f.order.value ? [] : sizes, mixes,
    repeats: f.repeats.valueAsNumber, seed: f.seed.valueAsNumber, vehicle_id: f.vehicle.value,
    distance_km: f.distance_km.valueAsNumber, time_limit_s: f.time_limit_s.valueAsNumber,
  }));
}));
$('stop').addEventListener('click', guard('run-status', async () => {
  await api.stopStudy();
  say('run-status', 'Stopping after this method…');
}));
$('repeat').addEventListener('click', guard('run-status', async () => follow(await api.repeatStudy($('saved').value))));
$('saved').addEventListener('change', guard('run-status', () => show($('saved').value)));
$('other').addEventListener('change', guard('run-status', () => show($('saved').value)));

guard('run-status', async () => {
  const [vehicles, orders, products] = await Promise.all([api.getVehicles(), api.getOrders(), api.getProducts(), setupPrices()]);
  $('experiment').elements.vehicle.replaceChildren(...vehicles.map((v) => new Option(v.name, v.id)));
  $('experiment').elements.order.append(...grouped(orders).map(([label, list]) => {
    const group = document.createElement('optgroup');
    group.label = label;
    group.append(...list.map((o) => new Option(o.name ? `${o.name}: ${describe(o.lines, products)}` : describe(o.lines, products), o.id)));
    return group;
  }));
  if (orders.some((o) => o.id === currentOrderId())) $('experiment').elements.order.value = currentOrderId();
  toggleGenerated();
  const wanted = location.hash.slice(1);
  const running = await refresh(wanted.startsWith('study_') ? wanted : undefined);
  if (running) await follow(running);
})();
