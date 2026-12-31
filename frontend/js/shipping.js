// Total shipping cost: the backend finds the fewest trips for every combination of boxes, this page adds the trip price.
import * as api from './api.js';
import { $, element, guard, money, plural, say, table } from './common.js';
import { drawFlat, figure } from './flat-view.js';
import './shell.js';
import { boxesFirst, breakEvens, cheapest, possible, total } from './shipping-math.js';

const { Chart } = window;
Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
const LETTERS = ['X', 'Y', 'Z'];
const START = [[6, 3, 1], [5, 4, 1.5], [4, 4, 2]]; // length, width, price
const f = $('inputs').elements;
let asked; // the numbers the result belongs to
let all = [];
let chart;
let latest = 0;

const dollars = (cents) => `$${money(cents)}`;
const nameOf = (c) => c.choice.map((i) => LETTERS[i]).join(' + ');
const tripCents = () => $('trip-cost').valueAsNumber;

function drawCartons() {
  const before = readCartons();
  $('cartons').replaceChildren(...LETTERS.slice(0, Number(f.kinds.value)).map((letter, i) => {
    const [length, width, price] = before[i] ?? START[i];
    const row = element('div', '', 'carton');
    const field = (label, key, value, min, max, step) => {
      const box = element('label', label);
      const input = Object.assign(document.createElement('input'), { type: 'number', name: `${key}${i}`, value, min, max, step, required: true });
      input.setAttribute('aria-label', `Box ${letter}: ${label.toLowerCase()}`);
      box.append(input);
      return box;
    };
    row.append(element('b', letter), field('Length', 'length', length, 1, 1000, 1), field('Width', 'width', width, 1, 1000, 1), field('Price, $', 'price', price.toFixed(2), 0, 10000, 0.01));
    return row;
  }));
}

function readCartons() {
  const found = [];
  for (let i = 0; f[`length${i}`]; i += 1) found.push(['length', 'width', 'price'].map((k) => f[`${k}${i}`].valueAsNumber));
  return found;
}

async function calculate() {
  if (!$('inputs').checkValidity()) {
    latest += 1; // an answer to earlier numbers must not remove the message
    say('status', 'Fill in whole numbers for all lengths.', 'bad');
    return;
  }
  const request = ++latest;
  const body = {
    orders: f.orders.valueAsNumber, floor: [f.floor_length.valueAsNumber, f.floor_width.valueAsNumber],
    cartons: readCartons().map(([length, width, price], i) => ({ name: LETTERS[i], length, width, price_cents: Math.round(price * 100) })),
  };
  const found = await api.compareShipping(body);
  if (request !== latest) return;
  [asked, all] = [body, found];
  say('status', '');
  draw();
}

function floorPictures(c) {
  const [width, height] = asked.floor;
  return c.trips.map((trip, n) => figure(`Trip ${n + 1}`, drawFlat({ width, height, grid: width <= 30 && height <= 30, label: `Trip ${n + 1}: ${trip.map(([order]) => `order ${order + 1} in box ${LETTERS[c.choice[order]]}`).join(', ')}`,
    pieces: trip.map(([order, rect]) => ({ name: LETTERS[c.choice[order]], rect, color: c.choice[order] })) })));
}

function side(heading, c, cost, best) {
  const box = element('div', '', best ? 'best' : '');
  box.append(element('span', heading), element('strong', dollars(total(c, cost))),
    element('span', `${nameOf(c)}: boxes ${dollars(c.cartons_cents)} + ${plural(c.trips.length, 'trip')} ${dollars(c.trips.length * cost)}`), ...floorPictures(c));
  return box;
}

function draw() {
  const cost = tripCents();
  $('trip-shown').textContent = dollars(cost);
  const usable = possible(all);
  if (!usable.length) {
    $('headline').textContent = 'None of these boxes fits in the vehicle. Make the vehicle longer or a box smaller.';
    $('compare').replaceChildren();
    $('break-even').textContent = '';
    chart?.destroy();
    chart = null;
  } else {
    const first = boxesFirst(all);
    const best = cheapest(all, cost);
    const chosen = best.includes(first) ? first : best[0];
    const saves = total(first, cost) - total(chosen, cost);
    $('headline').textContent = saves ? `Choosing boxes and trips together saves ${dollars(saves)}. The boxes cost ${dollars(chosen.cartons_cents - first.cartons_cents)} more, but ${plural(first.trips.length - chosen.trips.length, 'trip')} fewer ${first.trips.length - chosen.trips.length === 1 ? 'is' : 'are'} needed.`
      : best.some((c) => c.trips.length < first.trips.length) ? 'This is the break-even point: both ways cost the same.'
        : 'Here the cheapest boxes are also the best choice, so choosing together saves nothing.';
    $('compare').replaceChildren(side('Cheapest boxes first', first, cost, false), side('Boxes and trips together', chosen, cost, true));
    drawBreakEven(first, cost);
  }
  const best = new Set(usable.length ? cheapest(all, cost) : []);
  const order = all.map((c, i) => [c, i]).sort(([a, i], [b, j]) => (a.trips ? total(a, cost) : Infinity) - (b.trips ? total(b, cost) : Infinity) || i - j).map(([c]) => c);
  const rows = asked.orders > 2 ? order : all;
  table('combinations', [
    ['Boxes', nameOf, true], ['Boxes cost', (c) => dollars(c.cartons_cents)], ['Trips', (c) => (c.trips ? c.trips.length : 'Does not fit')],
    ['Trips cost', (c) => (c.trips ? dollars(c.trips.length * cost) : '–')], ['Total', (c) => (c.trips ? dollars(total(c, cost)) : '–')],
    ['', (c) => (best.has(c) ? '✓ Lowest' : '')], ['Checker', (c) => (c.checked ? '✓ Passed' : '–')],
  ], rows);
  [...$('combinations').tBodies[0].rows].forEach((r, i) => r.classList.toggle('chosen', best.has(rows[i])));
}

function drawBreakEven(first, cost) {
  const steps = breakEvens(all);
  const exact = (cents) => (Number.isInteger(cents) ? dollars(cents) : `about ${dollars(cents)}`);
  $('break-even').textContent = steps.length === 1 ? `${nameOf(steps[0].best)} is best at every trip cost.`
    : `${steps.slice(1).map((s) => `When a trip costs more than ${exact(s.from)}, ${nameOf(s.best)} with ${plural(s.best.trips.length, 'trip')} is best.`).join(' ')} Below ${exact(steps[1].from)}, ${nameOf(steps[0].best)} is best.`;
  const max = Number($('trip-cost').max);
  const xs = [...new Set([0, ...steps.map((s) => s.from), cost, max])].filter((x) => x <= max).sort((a, b) => a - b);
  const line = (label, color, value) => ({ label, data: xs.map((x) => ({ x: x / 100, y: value(x) / 100 })), borderColor: color, backgroundColor: color, borderWidth: 2,
    pointRadius: xs.map((x) => (x === cost ? 5 : 0)), pointHoverRadius: 5 });
  const datasets = [line('Cheapest boxes first', '#46586e', (x) => total(first, x)), line('Boxes and trips together', '#1557d0', (x) => total(cheapest(all, x)[0], x))];
  if (chart) {
    chart.data.datasets = datasets;
    chart.update();
    return;
  }
  const price = (v) => dollars(100 * v);
  chart = new Chart($('cost-chart'), {
    type: 'line', data: { datasets },
    options: {
      maintainAspectRatio: false, animation: false, interaction: { mode: 'nearest', axis: 'x', intersect: false },
      scales: {
        x: { type: 'linear', min: 0, max: max / 100, title: { display: true, text: 'Cost of one trip' }, grid: { display: false }, ticks: { callback: price } },
        y: { beginAtZero: true, title: { display: true, text: 'Boxes and trips' }, grid: { color: '#e6eaee' }, ticks: { callback: price } },
      },
      plugins: { legend: { position: 'bottom' }, tooltip: { callbacks: { title: ([t]) => (t ? `A trip costs ${price(t.parsed.x)}` : ''), label: (t) => `${t.dataset.label}: ${price(t.parsed.y)}` } } },
    },
  });
}

let waiting;
const recalculate = guard('status', calculate);
$('inputs').addEventListener('submit', (event) => { event.preventDefault(); recalculate(); });
$('inputs').addEventListener('input', (event) => {
  if (event.target === f.kinds) drawCartons();
  clearTimeout(waiting);
  waiting = setTimeout(recalculate, 250);
});
$('trip-cost').addEventListener('input', () => { if (asked) draw(); });
$('example').addEventListener('click', () => {
  $('cartons').replaceChildren();
  $('inputs').reset();
  $('trip-cost').value = 1000;
  drawCartons();
  recalculate();
});
drawCartons();
recalculate();
