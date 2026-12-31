// Research lab: the saved run, one case at a time, and new runs with another seed.
import * as api from './api.js';
import { $, guard, percent, plural, say, table } from './common.js';
import { listed, threeTrays } from './flat-view.js';
import { schedule, summarise, toCsv } from './research-math.js';
import './shell.js';

const { Chart } = window;
Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
const NAMES = [...'ABCDEFGH'];
const BLUE = '#1557d0';
const GREEN = '#0a7d62';
let saved;
let own = null; // { seed, cases }
let chart;
let stopping = false;

const average = (v) => v.toFixed(2);
const shown = () => ($('source').value === 'own' && own ? own : saved);
const summary = (run) => run.summary ?? summarise(run.cases);

function drawChart() {
  const line = (label, color, rows, band) => [
    { label, data: rows.map((r) => ({ x: r.full, y: 100 * r.stay / r.n, row: r })), borderColor: color, backgroundColor: color, borderWidth: 2, pointRadius: 4, pointHoverRadius: 6, clip: 8 },
    ...[1, 0].map((side) => ({ label: '', band: true, data: rows.map((r) => ({ x: r.full, y: 100 * r.interval[side] })), borderWidth: 0, pointRadius: 0, pointHitRadius: 0,
      backgroundColor: band, fill: side ? '+1' : false })),
  ];
  const datasets = line(`Saved run, ${saved.count.toLocaleString('en-US')} cases`, BLUE, saved.summary, 'rgb(21 87 208 / .14)');
  const mine = own ? summarise(own.cases).filter((r) => r.n) : [];
  if (mine.length) datasets.push(...line(`Your run, seed ${own.seed}, ${own.cases.length} cases`, GREEN, mine, 'rgb(10 125 98 / .14)'));
  chart?.destroy();
  chart = new Chart($('stay-chart'), {
    type: 'line',
    data: { datasets },
    options: {
      maintainAspectRatio: false, animation: false, interaction: { mode: 'nearest', axis: 'x', intersect: false },
      scales: {
        x: { type: 'linear', min: 58, max: 97, title: { display: true, text: 'How full the tray will be' }, grid: { display: false },
          afterBuildTicks: (a) => { a.ticks = saved.summary.map((r) => ({ value: r.full })); }, ticks: { callback: (v) => `${v}%` } },
        y: { min: 0, max: 100, title: { display: true, text: 'Mistakes that can stay' }, grid: { color: '#e6eaee' }, ticks: { callback: (v) => `${v}%` } },
      },
      plugins: {
        legend: { display: mine.length > 0, position: 'bottom', labels: { filter: (item) => item.text !== '' } },
        tooltip: { filter: (t) => !t.dataset.band, callbacks: {
          title: ([t]) => (t ? `${t.parsed.x}% full` : ''),
          label: (t) => `${t.dataset.label}: ${t.raw.row.stay} of ${t.raw.row.n} can stay (${percent(t.raw.row.stay / t.raw.row.n)})` } },
      },
    },
  });
}

function drawTable() {
  const run = shown();
  const rows = summary(run).filter((r) => r.n);
  const add = (key) => rows.reduce((sum, r) => sum + r[key], 0);
  const n = add('n');
  $('ties').textContent = n ? [
    `The careful simple method, one by one, moves as few items as PackVision in ${percent(add('ties') / n)} of the ${n.toLocaleString('en-US')} cases.`,
    add('simple_better') ? `It moves fewer in ${add('simple_better')}.` : 'It never moves fewer.',
    add('not_fewest') ? `PackVision missed the true fewest in ${plural(add('not_fewest'), 'case')}.` : 'PackVision found the true fewest every time.',
    add('timeouts') ? `${plural(add('timeouts'), 'case')} ran out of time and ${add('timeouts') === 1 ? 'is' : 'are'} left out.` : '',
  ].filter(Boolean).join(' ') : 'No case is finished.';
  table('method-table', [
    ['How full', (r) => `${r.full}%`, true], ['Cases', (r) => r.n], ['Can stay', (r) => percent(r.stay / r.n)], ['Start over', (r) => average(r.empty)],
    ['Follow the plan', (r) => average(r.follow_plan)], ['Keep or undo', (r) => average(r.keep_or_undo)], ['One by one', (r) => average(r.one_by_one)],
    ['PackVision', (r) => average(r.packvision)], ['True fewest', (r) => average(r.exact)], ['One by one ties PackVision', (r) => `${r.ties} of ${r.n}`],
  ], rows);
}

function fillCases() {
  const usable = shown().cases.filter((c) => c.layout);
  const levels = [...new Set(usable.map((c) => c.full))].sort((a, b) => a - b);
  const wanted = Number($('case-full').value) || 90;
  $('case-full').replaceChildren(...levels.map((f) => new Option(`${f}%`, f)));
  if (levels.includes(wanted)) $('case-full').value = wanted;
  listCases();
}

function listCases() {
  const list = shown().cases.filter((c) => c.layout && c.full === Number($('case-full').value));
  $('case-pick').replaceChildren(...list.map((c, i) => new Option(`${i + 1}: ${c.wrong} wrong, ${c.packvision ? `${c.packvision} must move` : 'all can stay'}`, c.id)));
  const telling = list.find((c) => c.packvision && c.packvision < c.wrong); // the most interesting to start with
  if (telling) $('case-pick').value = telling.id;
  drawCase();
}

function drawCase() {
  const c = shown().cases.find((x) => x.id === $('case-pick').value && x.layout);
  $('case-trays').replaceChildren();
  $('case-text').textContent = '';
  $('case-note').textContent = '';
  if (!c) return;
  const words = (list) => listed(list.map((i) => NAMES[i]));
  const correct = c.moved.filter((i) => !c.wrong_items.includes(i));
  $('case-text').textContent = [`${words(c.wrong_items)} ${c.wrong_items.length === 1 ? 'is' : 'are'} in the wrong place. F, G and H still have to go in.`,
    c.moved.length ? `PackVision lifts out ${words(c.moved)}.` : 'PackVision leaves everything where it is.',
    correct.length ? `${words(correct)} was in its right place, but has to make room.` : '',
    c.timeout ? 'Time ran out for one of the methods.' : `One by one lifts ${c.one_by_one}, following the plan lifts ${c.follow_plan}.`].filter(Boolean).join(' ');
  $('case-trays').replaceChildren(...threeTrays({ width: 30, height: 20, grid: false, names: NAMES, plan: c.plan, loaded: c.loaded, layout: c.layout, moved: c.moved }));
  $('case-note').textContent = `Case ${c.id}, ${shown() === saved ? `one of the ${saved.cases.length} saved cases with pictures: the first 6 of every kind, not picked by result` : `seed ${own.seed}`}. ${c.valid ? 'The independent checker passed the answer.' : 'The independent checker did not pass the answer.'}`;
}

function drawAll() {
  $('source-row').hidden = !own;
  $('own-csv').hidden = $('own-json').hidden = !own;
  drawChart();
  drawTable();
  fillCases();
}

function download(name, text, type) {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([text], { type }));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

$('run').addEventListener('submit', guard('run-status', async (event) => {
  event.preventDefault();
  const f = $('run').elements;
  const seed = f.seed.valueAsNumber;
  const jobs = schedule(seed, Number(f.count.value), saved.summary.map((r) => r.full));
  const cases = [];
  stopping = false;
  $('run-start').disabled = true;
  $('run-stop').hidden = $('run-progress').hidden = false;
  const started = performance.now();
  try {
    for (const job of jobs) {
      if (stopping) break;
      const left = cases.length ? Math.ceil((performance.now() - started) / cases.length * (jobs.length - cases.length) / 1000) : null;
      say('run-status', `Case ${cases.length + 1} of ${jobs.length}${left ? `, about ${left < 90 ? `${left} seconds` : `${Math.round(left / 60)} minutes`} left` : ''}`);
      $('run-progress').value = cases.length / jobs.length;
      cases.push(await api.runResearchCase(job));
    }
  } finally {
    $('run-start').disabled = false;
    $('run-stop').hidden = $('run-progress').hidden = true;
    if (cases.length) { // also after an error: finished cases are kept
      own = { seed, cases };
      $('source').value = 'own';
      drawAll();
    }
  }
  say('run-status', `${stopping ? 'Stopped' : 'Finished'}: ${plural(cases.length, 'case')}. Your run is in the graph, the table and the cases above. Download it to keep it: this page forgets it when you leave.`, 'ok');
}));
$('run-stop').addEventListener('click', () => { stopping = true; });
$('source').addEventListener('change', () => { drawTable(); fillCases(); });
$('case-full').addEventListener('change', listCases);
$('case-pick').addEventListener('change', drawCase);
$('own-csv').addEventListener('click', () => download(`packvision-seed-${own.seed}.csv`, toCsv(own.cases), 'text/csv'));
$('own-json').addEventListener('click', () => download(`packvision-seed-${own.seed}.json`, JSON.stringify(own, null, 1), 'application/json'));

guard('finding', async () => {
  const response = await fetch('research/saved-run.json');
  if (!response.ok) throw new Error('The saved run could not be loaded. Reload the page.');
  saved = await response.json();
  const at = (full) => { const r = saved.summary.find((x) => x.full === full); return percent(r.stay / r.n); };
  $('finding').textContent = `At 70% full, ${at(70)} of the mistakes could stay where they were. At 85% it was ${at(85)}, and at 95% only ${at(95)}. So there is a tipping point: this is from ${saved.count.toLocaleString('en-US')} simulated mistakes in a flat tray.`;
  drawAll();
})();
