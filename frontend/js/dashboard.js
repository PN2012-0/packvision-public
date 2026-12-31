// Home: the next step, and figures from completed shipments.
import * as api from './api.js';
import { $, ask, element, guard, money, percent, plural, say } from './common.js';
import { icon } from './icons.js';
import { inDemo, onJourney, startDemo, trackOrder } from './shell.js';

const FLOW = [
  ['order', 'orders', 'Order', 'Choose the products and how many of each.', (j) => `products.html${j ? `#${j.order_id}` : ''}`],
  ['pack', 'box', 'Pack', 'Find the right boxes and follow the packing steps.', (j) => `packing.html${j?.plan_id ? `#${j.plan_id}` : ''}`],
  ['transport', 'truck', 'Load', 'Arrange the boxes in your vehicle, layer by layer.', (j) => `transport.html${j?.load_id ? `#${j.load_id}` : ''}`],
  ['ship', 'check', 'Ship', 'Complete the shipment and update your stock.', (j) => `transport.html${j?.load_id ? `#${j.load_id}` : ''}`],
];
const SETUP = [
  ['tag', 'Products', 'What do you sell? Add each product with its size and weight.', 'products.html#products', api.getProducts, 'product'],
  ['boxes', 'Boxes', 'Which boxes do you have? Add each size and how many.', 'products.html#boxes', api.getBoxes, 'box'],
  ['truck', 'Vehicle', 'What do you deliver with? Add its inside size and weight limit.', 'products.html#vehicles', api.getVehicles, 'vehicle'],
];
const STATE = { done: ['Done', 'ok'], problem: ['Needs attention', 'bad'], todo: ['To do', ''] };

function card(glyph, title, text, href, state = null) {
  const item = document.createElement('li');
  const link = element('a');
  link.href = href;
  link.append(icon(glyph), element('strong', title), element('span', text));
  if (state) link.append(element('span', state[0], `state ${state[1]}`));
  item.append(link);
  return item;
}

// Shown until there is at least one product, one box and one vehicle.
const SET_UP = 'packvision.set-up'; // remembered, so that the section does not appear and vanish again
const remembered = () => { try { return localStorage.getItem(SET_UP); } catch { return null; } };
async function drawSetup() {
  const counts = await Promise.all(SETUP.map(async ([, , , , list]) => (await list()).length));
  const ready = counts.every(Boolean);
  $('setup').hidden = inDemo || ready;
  if (!inDemo) try { localStorage.setItem(SET_UP, ready ? '1' : ''); } catch { /* it works without */ }
  $('setup-steps').replaceChildren(...SETUP.map(([glyph, name, text, href, , word], n) => card(glyph, `${n + 1}. ${name}`, text, href,
    counts[n] ? [plural(counts[n], word, word === 'box' ? 'boxes' : undefined), 'ok'] : ['To do', ''])));
}

function drawFlow(journey) {
  $('flow').replaceChildren(...FLOW.map(([key, glyph, name, text, href], n) => card(
    glyph, `${n + 1}. ${name}`, text, href(journey), journey && STATE[journey.stages[key] ?? 'todo'])));
  $('flow-order').textContent = journey ? `Your order “${journey.name ?? 'without a name'}”` : 'From order to shipment';
}

function drawBusiness(b) {
  const tile = (value, label) => {
    const box = element('div', '', 'tile');
    box.append(element('strong', String(value)), element('span', label));
    return box;
  };
  $('no-shipments').hidden = b.shipments > 0;
  $('business').hidden = !b.shipments;
  if (b.shipments) {
    const checks = b.photo_checks;
    const photos = Object.values(checks).reduce((sum, n) => sum + n, 0);
    $('numbers').replaceChildren(
      tile(b.orders_shipped, 'orders shipped'),
      tile(b.boxes_used, `boxes used: ${b.boxes_by_type.map((x) => `${x.count} × ${x.name}`).join(', ')}`),
      ...(b.box_space_used === null ? [] : [tile(percent(b.box_space_used), 'of the box space filled')]),
      tile(percent(b.vehicle_space_used), 'of the vehicle space filled'),
      tile(money(b.boxes_cents), 'spent on boxes'),
      tile(money(b.total_cents), 'total cost, estimated'),
      ...(photos ? [tile(`${checks.matches ?? 0} of ${photos}`, `photo checks matched, ${checks.errors ?? 0} found mistakes`)] : []));
    const s = b.saving;
    $('saving').textContent = s && s.one_kind_cents > s.chosen_cents
      ? `Estimated saving on boxes: ${money(s.one_kind_cents - s.chosen_cents)}. Using only your largest suitable box for ${plural(s.shipments, 'shipment')} would have cost ${money(s.one_kind_cents)} instead of ${money(s.chosen_cents)}.` : '';
  }
  const notes = [
    ...b.failed_orders.map((o) => [`Order “${o.name}” cannot be packed yet. ${o.why}`, `packing.html`, 'Open', o.id]),
    ...b.low_stock.map((x) => [`Only ${x.stock} × ${x.name} left.`, 'products.html#boxes', 'Update stock'])];
  $('attention').hidden = !notes.length;
  $('attention-list').replaceChildren(...notes.map(([text, href, label, order]) => {
    const row = element('li', `${text} `);
    const link = element('a', label);
    link.href = href;
    if (order) link.addEventListener('click', () => { trackOrder(order); });
    row.append(link);
    return row;
  }));
  $('no-recent').hidden = b.recent.length > 0;
  $('recent').replaceChildren(...b.recent.map((s) => {
    const row = element('li');
    const link = element('a', s.orders.join(', '));
    link.href = `transport.html#${s.load_id}`;
    const undo = element('button', 'Undo', 'plain');
    undo.type = 'button';
    undo.addEventListener('click', guard('dashboard-status', async () => {
      if (!await ask('Undo this shipment? Its boxes go back into your stock.', 'Undo shipment', 'Keep it')) return;
      await api.undoShipment(s.id);
      await refresh();
      say('dashboard-status', 'The shipment was undone and the boxes are back in stock.', 'ok');
    }));
    row.append(link, undo, element('small', `${plural(s.boxes, 'box', 'boxes')} in ${s.vehicle}, ${new Date(s.created_at).toLocaleString()}`));
    return row;
  }));
}

function drawPacked(plans) {
  const mine = plans.filter((p) => p.valid && p.outdated !== 'order_deleted').slice(0, 5);
  $('no-packed').hidden = mine.length > 0;
  $('packed').replaceChildren(...mine.map((p) => {
    const row = element('li');
    const link = element('a', p.order_name ?? 'Order without a name');
    link.href = `packing.html#${p.id}`;
    const [state, tone] = p.shipped ? ['Shipped', 'ok'] : p.current ? ['Ready', 'ok'] : ['Changed since packing', 'unsure'];
    row.append(link, element('span', state, `state ${tone}`), element('small', `${plural(p.items, 'item')} in ${plural(p.boxes, 'box', 'boxes')}, ${money(p.cost_cents)}`));
    return row;
  }));
}

async function refresh() {
  const [business, plans] = await Promise.all([api.getBusiness(), api.getPlans()]);
  drawBusiness(business);
  drawPacked(plans);
}

if (/^#(plan_|sample)/.test(location.hash)) location.replace(`packing.html${location.hash}`); // addresses from earlier versions
$('new-shipment').addEventListener('click', () => { location.href = 'products.html#new'; });
$('setup').hidden = inDemo || Boolean(remembered());
drawFlow(null);
onJourney(drawFlow);
$('example').addEventListener('click', startDemo);
guard('dashboard-status', async () => { await Promise.all([refresh(), drawSetup()]); })();
