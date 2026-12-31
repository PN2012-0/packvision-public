// Transport page: choose packed orders, load them into a vehicle and see the verified plan.
import * as api from './api.js';
import { $, at, celebrate, checkRow, element, guard, money, percent, plural, reveal, say, table } from './common.js';
import { inWords, sum, waiting } from './box-counts.js';
import { orderOf, orderColor } from './order-colors.js';
import { setupPrices } from './prices.js';
import { currentOrderId, refreshJourney } from './shell.js';
import { shipLoad } from './shipment.js';
import { createStepPlayer } from './steps.js';
import { setupTabs, showTab } from './tabs.js';
import { createViewer } from './viewer.js';

let viewer = null;
let vehicles = [];
let boxes = [];
let newest = []; // plans that can be loaded
let own = []; // the boxes the business has now
let load = null;
const planNames = new Map(); // plan id -> name of its order
const player = createStepPlayer((count, options) => viewer?.setStep(count, options));
const CHECK = {
  errors: ['mistakes found, correct it first', 'bad'], verified: ['photo check passed', 'ok'],
  uncertain: ['photo check not certain', 'unsure'], incomplete: ['photo check not finished', 'unsure'], not_started: ['', ''],
};
const kg = (g) => `${(g / 1000).toFixed(1)} kg`;

const share = (v) => (v > 0 && v < 0.01 ? 'less than 1%' : percent(v));

const unitOf = (id) => load.units.find((u) => u.id === id);
const orders = () => [...new Set(load.units.map(orderOf))];
const colorOf = (id) => orderColor(orders().indexOf(orderOf(unitOf(id))));
const orderName = (u) => (u.plan_id ? planNames.get(u.plan_id) ?? 'order without a name' : u.order_name.trim());
const severalStops = () => new Set(load.units.map((u) => u.stop)).size > 1;

function describe(p) {
  const u = unitOf(p.item_id);
  return [nameOf(p.item_id), orderName(u), severalStops() && `stop ${u.stop}`, `${p.size_mm.join(' × ')} mm`, kg(u.weight_g), `at ${at(p.position_mm)}`].filter(Boolean).join(', ');
}

function showTrip(index) {
  const { placements } = load.trips[index];
  [...$('trip-tabs').children].forEach((b, i) => b.setAttribute('aria-pressed', i === index));
  $('items').replaceChildren(...placements.map((p) => {
    const row = document.createElement('li');
    const swatch = element('span', '', 'swatch');
    swatch.style.background = colorOf(p.item_id);
    const button = element('button', `${p.step}. ${describe(p)}`, 'plain');
    button.type = 'button';
    button.addEventListener('click', () => { player.goTo(p.step); reveal(document.querySelector('.stage')); });
    row.append(swatch, button);
    return row;
  }));
  $('stage-controls').hidden = false;
  $('viewer').hidden = false;
  try {
    viewer ??= createViewer($('viewer'), (id) => {
      const row = load.trips.flatMap((t) => t.placements).find((p) => p.item_id === id);
      $('step-text').textContent = `Selected: ${describe(row)}.`;
      viewer.mark(id);
    });
    viewer.show(load.vehicle.inner_mm, placements, colorOf, { door: true, shapeOf: () => 'carton' });
    $('viewer-error').hidden = true;
  } catch (e) {
    $('viewer-error').textContent = `The 3D view could not be shown. ${e.message}`;
    $('viewer-error').hidden = false;
  }
  player.load(placements.map((p) => `${describe(p)}.`), {
    start: `Empty vehicle. ${plural(placements.length, 'box', 'boxes')} to load.`,
    done: `${plural(placements.length, 'box', 'boxes')} loaded. Press Play to watch the loading order.`,
  });
}

// What workers call a box of this load.
const nameOf = (id) => `Box ${load.units.findIndex((u) => u.id === id) + 1} (${boxName(unitOf(id))})`;
const boxName = (u) => boxes.find((b) => b.id === u.box_type_id)?.name ?? 'box';

async function showLoad(found) {
  player.stop();
  load = found;
  $('result').hidden = false;
  $('no-result').hidden = true;
  $('viewer-empty').hidden = load.trips.length > 0;
  document.querySelector('.stage').classList.toggle('bare', !load.trips.length);
  $('load-title').textContent = load.vehicle.name;
  const valid = load.verification?.valid;
  say('load-verdict', valid ? (load.partial ? 'Ready to load, without the boxes below.' : 'Ready to load. Every box has a place and every check passed.') : load.not_loaded.length
    ? 'Not everything fits in this vehicle.' : 'This plan failed a check. Do not use it.', valid ? 'ok' : 'bad');
  const weight = load.units.reduce((sum, u) => sum + (load.not_loaded.includes(u.id) ? 0 : u.weight_g), 0);
  const tile = (value, label) => {
    const e = element('div', '', 'tile');
    e.append(element('strong', value), element('span', label));
    return e;
  };
  const mean = (key) => load.trips.reduce((sum, t) => sum + t[key], 0) / load.trips.length;
  $('load-tiles').replaceChildren(...(load.trips.length ? [
    tile(`${load.units.length - load.not_loaded.length} of ${load.units.length}`, 'boxes have a place'), tile(kg(weight), `of ${load.vehicle.max_load_g / 1000} kg allowed per trip`),
    tile(share(mean('space_used')), load.trips.length > 1 ? 'of the space used per trip' : 'of the space used'), tile(plural(load.trips.length, 'trip'), 'needed')] : []));
  $('load-facts').textContent = load.notes.join(' ');
  $('left-row').hidden = !load.not_loaded.length;
  $('left-text').textContent = `${plural(load.not_loaded.length, 'box stays', 'boxes stay')} behind:`;
  $('left-list').replaceChildren(...(load.left_out.length ? load.left_out : load.not_loaded.map((id) => ({ unit_id: id, reason: '' })))
    .map((x) => element('li', `${nameOf(x.unit_id)}: ${x.reason}`)));
  $('without').hidden = load.partial || !load.trips.length;
  $('load-next').hidden = !valid;
  $('guide-link').href = `guide.html#${load.id}/0`;
  say('ship-status', '');
  $('ship').hidden = (await api.getBusiness()).recent.some((s) => s.load_id === load.id);
  const c = load.costs;
  $('cost-total').textContent = c ? money(c.total_cents) : '–';
  table('costs', [['Cost', (r) => r[0], true], ['Basis', (r) => r[2], true], ['Amount', (r) => r[1]]], c ? [
    ['Boxes', money(c.boxes_cents), 'box prices'],
    ['Filler', money(c.filler_cents), `${c.filler_litres} l empty × ${load.settings.filler_cents_per_litre} c${load.typed.length ? ', without the boxes you typed in' : ''}`],
    ['Handling', money(c.handling_cents), `${load.settings.handling_cents_per_box} c per box, ${load.settings.handling_cents_per_item} c per item`],
    ['Vehicle', money(c.vehicle_fixed_cents), `${load.trips.length} × ${money(load.vehicle.fixed_cents)}`],
    ['Distance', money(c.distance_cents), `${load.trips.length} × ${load.distance_km} km × ${load.vehicle.cents_per_km} c`],
    ['Estimated total', money(c.total_cents), ''],
  ] : [['No total, because the load is not complete', '–', '']]);
  const checks = load.verification?.checks ?? [];
  $('checks').replaceChildren(...checks.map(checkRow));
  $('checks-title').textContent = `Independent checks: ${checks.filter((x) => x.passed).length} of ${checks.length} passed`;
  $('stop-key').replaceChildren(...orders().map((group, n) => {
    const mine = load.units.filter((u) => orderOf(u) === group);
    const row = element('li', `${[orderName(mine[0]) || 'Without an order name', severalStops() && `stop ${mine[0].stop}`].filter(Boolean).join(', ')}: ${plural(mine.length, 'box', 'boxes')}`);
    const swatch = element('span', '', 'swatch');
    swatch.style.background = orderColor(n);
    row.prepend(swatch);
    return row;
  }));
  $('trip-tabs').replaceChildren(...(load.trips.length > 1 ? load.trips : []).map((_, i) => {
    const button = element('button', `Trip ${i + 1}`);
    button.type = 'button';
    button.addEventListener('click', () => showTrip(i));
    return button;
  }));
  if (load.trips.length) return showTrip(0);
  $('stage-controls').hidden = $('viewer').hidden = true;
  $('viewer-empty').textContent = 'No box fits in this vehicle.';
  $('items').replaceChildren();
}

async function fillSaved(select) {
  const saved = await api.getLoads();
  $('saved-row').hidden = !saved.length;
  $('saved').replaceChildren(...saved.map((s) => new Option(
    `${new Date(s.created_at).toLocaleString()}, ${s.vehicle}, ${plural(s.boxes, 'box', 'boxes')}${s.valid ? '' : ', not complete'}`, s.id)));
  if (select) $('saved').value = select;
  return saved;
}

async function fillPlans() {
  const [plans, saved] = await Promise.all([api.getPlans(), api.getOrders()]);
  for (const p of plans) planNames.set(p.id, p.order_name ?? 'order without a name');
  newest = waiting(plans); // a changed order must be packed again first
  const mine = newest.find((p) => p.order_id === currentOrderId() && p.camera_check !== 'errors') ?? newest.find((p) => p.camera_check !== 'errors');
  $('plans').replaceChildren(...(newest.length ? newest.map((p) => {
    const row = document.createElement('li');
    const label = element('label');
    const box = document.createElement('input');
    Object.assign(box, { type: 'checkbox', value: p.id, checked: p === mine, disabled: p.camera_check === 'errors' });
    const text = element('span', p.order_name ?? p.text);
    text.append(element('small', `${p.text}. Boxes: ${inWords(p.box_counts)}`));
    const [note, tone] = CHECK[p.camera_check];
    if (p.camera_check !== 'not_started') text.append(element('span', note, `state ${tone}`));
    if (p.camera_check === 'errors') {
      const link = element('a', ' Correct it');
      link.href = `scan.html#${p.id}`;
      text.append(link);
    }
    label.append(box, text);
    const stop = document.createElement('input');
    Object.assign(stop, { type: 'number', min: 1, max: 99, step: 1, value: 1, required: true });
    stop.setAttribute('aria-label', `Stop for ${p.order_name ?? p.text}`);
    const stopLabel = element('label', 'Stop ', 'stop');
    stopLabel.hidden = !$('stops').checked;
    stopLabel.title = 'Stop 1 is delivered first, so its boxes go in last.';
    stopLabel.append(stop);
    row.append(label, stopLabel);
    return row;
  }) : [element('li', 'No packed order is waiting.', 'quiet')]));
  drawTotal();
  const others = saved.filter((o) => !o.sample && !newest.some((p) => p.order_id === o.id)).map((o) => `“${o.name ?? 'Order without a name'}”`);
  $('not-packed').textContent = others.length ? `Not packed yet, changed, or already shipped: ${others.join(', ')}.` : '';
}

async function fillVehicles(chosen) {
  vehicles = await api.getVehicles();
  $('vehicle').replaceChildren(...vehicles.map((v) => new Option(v.name, v.id)));
  if (chosen) $('vehicle').value = chosen;
  $('vehicle-row').hidden = !vehicles.length;
  openVehicleForm(!vehicles.length);
  $('vehicle-cancel').hidden = !vehicles.length;
  drawVehicle();
}

function drawVehicle() {
  const v = vehicles.find((x) => x.id === $('vehicle').value);
  $('vehicle-size').textContent = v ? `Inside ${v.inner_mm.join(' × ')} mm, carries ${v.max_load_g / 1000} kg.` : 'Enter your van, truck or container first.';
}

function openVehicleForm(open) {
  $('new-vehicle').hidden = !open;
  $('vehicle-open').hidden = open;
}

// One line for boxes that someone counted instead of planned here.
function typedRow() {
  const row = element('li', '', 'inset');
  const fields = element('div', '', 'fields');
  const field = (label, input, className = '') => {
    const l = element('label', label, className);
    l.append(input);
    fields.append(l);
    return input;
  };
  const input = (attributes) => Object.assign(document.createElement('input'), attributes);
  const kind = field('Box', document.createElement('select'), 'two');
  kind.name = 'box';
  kind.append(...own.map((b) => new Option(`${b.name} (${b.inner_mm.join(' × ')} mm)`, b.id)));
  field('How many', input({ name: 'count', type: 'number', min: 1, max: 200, step: 1, value: 1, required: true }));
  field('Order name', input({ name: 'order', maxLength: 120, placeholder: 'Optional' }), 'two');
  field('Filled weight, kg', input({ name: 'kg', type: 'number', min: 0.001, max: 100000, step: 0.001, placeholder: 'Heaviest' }));
  const stop = field('Stop', input({ name: 'stop', type: 'number', min: 1, max: 99, step: 1, value: 1, required: true }), 'stop');
  stop.parentElement.hidden = !$('stops').checked;
  const fragile = input({ name: 'fragile', type: 'checkbox' });
  const check = element('label', '', 'check two');
  check.append(fragile, 'Fragile inside');
  const remove = element('button', 'Remove');
  remove.type = 'button';
  remove.addEventListener('click', () => { row.remove(); drawTotal(); });
  fields.append(check, remove);
  row.append(fields);
  return row;
}

const typedBoxes = () => [...document.querySelectorAll('#typed li')].map((row) => {
  const f = (name) => row.querySelector(`[name=${name}]`);
  return { box_type_id: f('box').value, count: f('count').valueAsNumber || 0, order_name: f('order').value.trim(), stop: $('stops').checked ? f('stop').valueAsNumber : 1,
    weight_g: f('kg').value ? Math.round(f('kg').valueAsNumber * 1000) : null, fragile: f('fragile').checked };
});

const chosenPlans = () => [...document.querySelectorAll('#plans li')].filter((r) => r.querySelector('[type=checkbox]')?.checked)
  .map((r) => ({ plan_id: r.querySelector('[type=checkbox]').value, stop: $('stops').checked ? r.querySelector('[type=number]').valueAsNumber : 1 }));

function drawTotal() {
  const planned = chosenPlans().map((s) => newest.find((p) => p.id === s.plan_id).box_counts);
  const typed = typedBoxes().filter((t) => t.count > 0).map((t) => ({ ...own.find((b) => b.id === t.box_type_id), count: t.count }));
  const total = sum([...planned, typed]);
  $('total').textContent = total.length ? `In total: ${inWords(total)}.` : '';
}

async function arrange(body) {
  const made = await api.addLoad(body);
  await fillSaved(made.id);
  await showLoad(made);
  history.replaceState(null, '', `#${made.id}`);
  showTab('result-panel');
  reveal(document.querySelector('.stage'));
  refreshJourney();
}

setupTabs();
$('delivery').addEventListener('submit', guard('load-status', async (event) => {
  event.preventDefault();
  const [sources, typed] = [chosenPlans(), typedBoxes()];
  if (!vehicles.length) return say('load-status', 'Add a vehicle first.', 'bad');
  if (!sources.length && !typed.length) return say('load-status', 'Choose a packed order, or enter how many boxes there are.', 'bad');
  $('load').disabled = true;
  say('load-status', 'Arranging…');
  try {
    await arrange({ vehicle_id: $('vehicle').value, sources, boxes: typed, distance_km: $('distance').valueAsNumber, one_trip: $('one-trip').checked });
    say('load-status', '');
  } finally {
    $('load').disabled = false;
  }
}));
$('vehicle').addEventListener('change', drawVehicle);
$('vehicle-open').addEventListener('click', () => { openVehicleForm(true); $('new-vehicle').elements.name.focus(); });
$('vehicle-cancel').addEventListener('click', () => openVehicleForm(false));
$('new-vehicle').addEventListener('submit', guard('vehicle-status', async (event) => {
  event.preventDefault();
  const f = event.target.elements;
  const made = await api.addVehicle({
    id: `vehicle_${crypto.randomUUID().slice(0, 8)}`, name: f.name.value.trim(), inner_mm: ['l', 'w', 'h'].map((n) => f[n].valueAsNumber),
    max_load_g: Math.round(f.kg.valueAsNumber * 1000), fixed_cents: 0, cents_per_km: 0 });
  event.target.reset();
  await fillVehicles(made.id);
  say('vehicle-status', `${made.name} was added.`, 'ok');
}));
$('typed-add').addEventListener('click', () => {
  if (!own.length) return say('load-status', 'Add the boxes you own first, on the Boxes page.', 'bad');
  $('typed').append(typedRow());
  $('typed').lastElementChild.querySelector('[name=count]').focus();
  drawTotal();
});
$('stops').addEventListener('change', () => document.querySelectorAll('#delivery .stop').forEach((e) => { e.hidden = !$('stops').checked; }));
for (const kind of ['input', 'change']) $('delivery').addEventListener(kind, drawTotal);
$('saved').addEventListener('change', guard('load-status', async () => {
  showLoad(await api.getLoad($('saved').value));
  showTab('result-panel');
}));
$('without').addEventListener('click', guard('load-status', async () => {
  const sources = [...new Map(load.units.filter((u) => u.plan_id).map((u) => [u.plan_id, { plan_id: u.plan_id, stop: u.stop }])).values()];
  await arrange({ vehicle_id: load.vehicle.id, sources, boxes: load.typed, distance_km: load.distance_km, one_trip: load.trips.length === 1, accept_left_out: true });
}));
$('ship').addEventListener('click', guard('ship-status', async () => {
  if (!await shipLoad(load.id)) return;
  $('ship').hidden = true;
  celebrate();
  say('ship-status', 'Shipment completed. The stock is updated and the figures on Home include it.', 'ok');
  refreshJourney();
  await fillPlans();
}));

guard('load-status', async () => {
  own = await api.getBoxes();
  boxes = [...own];
  for (const p of await Promise.all((await api.getPlans()).filter((x) => x.valid).map((x) => api.getPlan(x.id)))) {
    boxes.push(...(p.box_types ?? []).filter((b) => !boxes.some((x) => x.id === b.id))); // names of boxes that were deleted since
  }
  await Promise.all([fillPlans(), fillVehicles(), setupPrices()]);
  const saved = await fillSaved();
  const wanted = saved.find((s) => `#${s.id}` === location.hash);
  if (wanted) $('saved').value = wanted.id;
  document.querySelector('.stage').classList.toggle('bare', !saved.length);
  try { localStorage.setItem('packvision.loaded', saved.length ? '1' : ''); } catch { /* it works without */ } // so that the next visit does not jump
  if (saved.length) await showLoad(await api.getLoad((wanted ?? saved[0]).id));
  if (wanted) showTab('result-panel');
})();
