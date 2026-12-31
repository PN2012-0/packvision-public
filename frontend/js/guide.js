// Work instructions for one box or one vehicle trip: one layer at a time, from the backend's saved positions.
import * as api from './api.js';
import { $, celebrate, element, guard, plural, reveal, say } from './common.js';
import { createCamera } from './scan.js';
import { orderColor } from './order-colors.js';
import { refreshJourney } from './shell.js';
import { shipLoad } from './shipment.js';
import { createViewer } from './viewer.js';

const RESULT = { correct: ['In the right place', 'ok'], misplaced: ['Wrong place', 'bad'], wrong_orientation: ['Turned wrong', 'bad'],
  missing: ['Missing', 'bad'], unexpected: ['Does not belong here', 'bad'], uncertain: ['Not certain', 'unsure'], not_visible: ['Cannot be seen', 'unsure'] };
let place = null; // { kind, id, part }
let guide = null;
let count = 1; // boxes of the plan, or trips of the load
let part = 0; // 0: prepare, 1 to n: layers, n + 1: finish
let viewer = null;
let photos = [];

const steps = () => guide.layers.flatMap((l) => l.steps);
const colorOf = (id) => guide.colors[id] ?? orderColor(guide.orders[id]);
const shapeOf = (id) => guide.shapes[id] ?? 'carton';
const list = (texts, className = 'ticks') => {
  const ul = element('ul', '', className);
  ul.append(...texts.map((t) => element('li', t)));
  return ul;
};
const word = () => (guide.kind === 'box' ? 'item' : 'box');

function tasks(layer) {
  const ol = element('ol', '', 'tasks');
  ol.append(...layer.steps.map((s) => {
    const li = element('li', '', 'task');
    li.append(element('b', String(s.number)), element('strong', s.name), element('span', `Place it ${s.where}.`), element('span', `${s.turn}. ${s.size_mm.join(' × ')} mm`));
    if (s.warning) li.append(element('em', s.warning));
    return li;
  }));
  return ol;
}

// A flat picture of one layer: a box from above, a vehicle from the door.
function map(layer) {
  const flat = guide.kind === 'box' ? [0, 1] : [1, 2];
  const [w, h] = flat.map((a) => guide.inner_mm[a]);
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', `${-w * 0.01} ${-h * 0.01} ${w * 1.02} ${h * 1.02}`);
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', guide.kind === 'box' ? 'This layer seen from above' : 'This layer seen from the door');
  const add = (tag, attributes, text = '') => {
    const e = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attributes)) e.setAttribute(k, v);
    e.textContent = text;
    svg.append(e);
  };
  const rect = (s, fill, opacity) => {
    const [x, y] = flat.map((a) => s.position_mm[a]);
    const [dx, dy] = flat.map((a) => s.size_mm[a]);
    add('rect', { x, y: h - y - dy, width: dx, height: dy, fill, 'fill-opacity': opacity });
    return [x + dx / 2, h - y - dy / 2, Math.min(dx, dy)];
  };
  add('rect', { x: 0, y: 0, width: w, height: h, fill: '#fff' });
  for (const l of guide.layers.slice(0, layer.index)) for (const s of l.steps) rect(s, '#dfe5ee', 0.6);
  for (const s of layer.steps) {
    const [x, y, size] = rect(s, colorOf(s.item_id), 0.75);
    const font = Math.max(size * 0.4, Math.min(w, h) * 0.045);
    add('text', { x, y, 'font-size': font }, String(s.number));
  }
  return svg;
}
const mapText = () => (guide.kind === 'box' ? 'Seen from above. The front side is at the bottom.' : 'Seen from the door.');

const hint = () => [element('span', ' Drag to turn, scroll to zoom.', 'for-mouse'), element('span', ' Swipe sideways to turn, pinch to zoom.', 'for-touch')];

function drawView() {
  const shown = guide.layers.slice(0, part).flatMap((l) => l.steps).length;
  const all = steps().map((s) => ({ item_id: s.item_id, position_mm: s.position_mm, size_mm: s.size_mm, orientation: s.orientation }));
  try {
    if (!viewer) {
      viewer = createViewer($('viewer'));
      viewer.show(guide.inner_mm, all, colorOf, { door: guide.kind === 'vehicle', shapeOf });
    }
    viewer.setStep(shown);
  } catch (e) {
    $('viewer-error').textContent = `The 3D view could not be shown. ${e.message}`;
    $('viewer-error').hidden = false;
  }
  $('view-text').textContent = `${plural(shown, word(), guide.kind === 'box' ? 'items' : 'boxes')} of ${all.length} in place.`;
  $('view-text').append(...hint());
}

function button(label, action, className = '') {
  const b = element('button', label, className);
  b.type = 'button';
  b.addEventListener('click', action);
  return b;
}

const go = (to) => { part = to; say('status', ''); draw(); document.querySelector('.side').scrollTop = 0; reveal(document.querySelector('.stage')); };

const finish = (layer, done) => guard('status', async () => {
  guide = await api.finishLayer(place, layer.index, done);
  if (done) return go(part + 1);
  draw();
})();

function draw() {
  $('title').textContent = guide.title;
  const last = guide.layers.length + 1;
  $('parts').replaceChildren(...['Prepare', ...guide.layers.map((l) => `Layer ${l.index + 1}`), 'Finish'].map((name, i) => {
    const layer = guide.layers[i - 1];
    const b = button(`${layer?.done ? '✓ ' : ''}${name}`, () => go(i), layer?.done ? 'finished' : '');
    b.setAttribute('aria-pressed', i === part);
    return b;
  }));
  drawView();
  const layer = guide.layers[part - 1];
  $('photo-row').hidden = !layer || guide.kind !== 'vehicle';
  if (!layer) {
    $('content').replaceChildren(element('h3', part ? 'When everything is in place' : 'Before you start'), list(part ? guide.finish : guide.prepare));
    if (!part) return $('buttons').replaceChildren(button('Start with layer 1', () => go(1), 'primary'));
    const open = guide.layers.filter((l) => !l.done);
    if (open.length) $('content').prepend(element('p', `Not finished yet: ${open.map((l) => `layer ${l.index + 1}`).join(', ')}.`, 'notice unsure'));
    return drawFinish();
  }
  const flat = map(layer);
  flat.id = 'map';
  $('content').replaceChildren(element('h3', `${layer.title}: ${plural(layer.steps.length, word(), guide.kind === 'box' ? 'items' : 'boxes')}`), flat,
    element('p', `${mapText()} Follow the numbers.`, 'quiet'), tasks(layer), element('h3', 'Check before you go on'), list(layer.check));
  $('buttons').replaceChildren(
    layer.done ? button(part < last - 1 ? 'Next layer' : 'Next', () => go(part + 1), 'primary') : button('Layer done', () => finish(layer, true), 'primary'));
  if (layer.done) {
    $('buttons').append(button('Not done after all', () => finish(layer, false)),
      element('span', layer.done.how === 'photo' ? 'Confirmed by photo' : 'Checked by eye', 'state ok'));
  }
  if (guide.kind === 'box') {
    const link = element('a', 'Check with a photo (optional)', 'button');
    link.href = `scan.html#${place.id}`;
    $('buttons').append(link);
  } else drawPhoto(layer);
}

function drawFinish() {
  if (place.part + 1 < count) {
    return $('buttons').replaceChildren(button(guide.kind === 'box' ? 'Next box' : 'Next trip', () => { location.hash = `${place.id}/${place.part + 1}`; }, 'primary'));
  }
  if (guide.kind === 'box') {
    const link = element('a', 'Load a vehicle', 'button primary');
    link.href = 'transport.html';
    return $('buttons').replaceChildren(link);
  }
  $('buttons').replaceChildren(button('Complete shipment', guard('status', async () => {
    if (!await shipLoad(place.id)) return;
    $('buttons').replaceChildren();
    celebrate();
    say('status', 'Shipment completed. The stock is updated and the figures on Home include it.', 'ok');
    refreshJourney();
  }), 'primary'));
}

// ---- photo check of a vehicle layer
function drawPhoto(layer) {
  const seen = photos.find((p) => p.layer === layer.index);
  const loaded = guide.layers.slice(0, part).flatMap((l) => l.steps);
  const here = loaded.filter((s) => layer.steps.includes(s));
  const nameOf = (s) => s.name.split(',')[0];
  $('mistake').replaceChildren(new Option('No mistake', ''), ...here.flatMap((s) => [['missing', 'is missing'], ['moved', 'is in the wrong place'], ['covered', 'has a covered label']]
    .map(([k, text]) => new Option(`${nameOf(s)} ${text}`, `${k} ${s.item_id}`))));
  $('correction').replaceChildren();
  $('photo-picture').hidden = true;
  $('photo-items').replaceChildren(...(seen?.items ?? []).filter((i) => i.status !== 'correct' && (i.status !== 'not_visible' || here.some((s) => s.item_id === i.unit_id))).map((i) => {
    const li = element('li');
    const [text, tone] = RESULT[i.status];
    li.append(element('strong', `${i.name}: `), element('span', text, tone), element('small', i.detail));
    return li;
  }), ...(seen?.warnings ?? []).map((w) => element('li', w)));
  say('photo-status', seen ? seen.message : '', { matches: 'ok', errors: 'bad', uncertain: 'unsure' }[seen?.status] ?? '');
  $('correct').hidden = seen?.status !== 'errors';
}

async function checkPhoto(blob, source) {
  const layer = guide.layers[part - 1];
  say('photo-status', 'Checking the photo…');
  $('photo-items').replaceChildren();
  $('correct').hidden = true;
  $('correction').replaceChildren();
  const seen = await api.checkTripPhoto(place, layer.index, blob, source);
  photos = [...photos.filter((p) => p.layer !== layer.index), seen];
  guide = await api.getGuide(place);
  draw();
  $('photo-picture').src = URL.createObjectURL(blob);
  $('photo-picture').hidden = false;
}

createCamera({ video: 'video', start: 'camera', capture: 'capture', photo: 'photo' }, guard('photo-status', checkPhoto), (text) => say('photo-status', text, 'bad'));
$('practice').addEventListener('click', guard('photo-status', async () => {
  const [change, item_id] = $('mistake').value.split(' ');
  say('photo-status', 'Drawing the photo…');
  await checkPhoto(await api.practiceTripPhoto(place, part - 1, change ? [{ item_id, change }] : []), 'simulated');
}));
$('correct').addEventListener('click', guard('photo-status', async () => {
  const layer = part;
  const fix = await api.correctTrip(place);
  const box = [element('h3', 'How to correct it'), element('p', fix.message), list(fix.steps, ''), ...fix.notes.map((n) => element('p', n, 'quiet'))];
  if (fix.load_id === place.id) {
    box.push(element('p', 'Then take a new photo, or press “Layer done”.'));
    return $('correction').replaceChildren(...box);
  }
  // The rest of the load follows a new plan from here.
  place = { ...place, id: fix.load_id };
  history.replaceState(null, '', `#${place.id}/${place.part}`);
  await open(layer);
  $('correction').replaceChildren(...box, element('p', 'These instructions already follow the corrected plan.', 'ok'));
  refreshJourney();
}));
$('photo-setup').addEventListener('submit', guard('photo-status', async (event) => {
  event.preventDefault();
  const f = event.target.elements;
  await api.savePhotoSetup({ id: place.id, ...Object.fromEntries(['camera_mm', 'marker_mm', 'corner_gap_mm', 'tolerance_mm'].map((n) => [n, f[n].valueAsNumber])) });
  say('photo-status', 'Saved.', 'ok');
}));

$('print').addEventListener('click', () => {
  const part1 = [element('h1', guide.title), element('h2', 'Before you start'), list(guide.prepare)];
  $('sheet').replaceChildren(...part1, ...guide.layers.map((l) => {
    const section = element('section');
    const flat = map(l);
    flat.style.cssText = 'width:100%;max-height:70mm';
    section.append(element('h2', l.title), flat, element('p', mapText(), 'quiet'), tasks(l), list(l.check.map((c) => `☐ ${c}`), ''));
    return section;
  }), element('h2', 'When everything is in place'), list(guide.finish));
  print();
});

async function open(at = null) {
  viewer?.show([1, 1, 1], [], () => '#000');
  guide = await api.getGuide(place);
  if (place.kind === 'vehicle') {
    const [load, setup, seen] = await Promise.all([api.getLoad(place.id), api.getPhotoSetup(place.id), api.getTripPhotos(place)]);
    count = load.trips.length;
    photos = seen;
    $('labels').href = api.loadLabelsAddress(place.id);
    for (const [k, v] of Object.entries(setup)) if (k !== 'id') $('photo-setup').elements[k].value = v;
  } else count = (await api.getPlan(place.id)).boxes.length;
  $('units').replaceChildren(...(count > 1 ? Array.from({ length: count }, (_, i) => {
    const b = button(`${place.kind === 'box' ? 'Box' : 'Trip'} ${i + 1}`, () => { location.hash = `${place.id}/${i}`; });
    b.setAttribute('aria-pressed', i === place.part);
    return b;
  }) : []));
  const next = guide.layers.findIndex((l) => !l.done);
  part = at ?? (next < 0 ? guide.layers.length + 1 : next === 0 ? 0 : next + 1);
  viewer?.show(guide.inner_mm, steps(), colorOf, { door: guide.kind === 'vehicle', shapeOf });
  draw();
}

const openAddress = guard('status', async () => {
  const [id, n] = decodeURIComponent(location.hash.slice(1)).split('/');
  if (!id) return say('status', 'Open the instructions from Pack or Load vehicle.');
  place = { kind: id.startsWith('load_') ? 'vehicle' : 'box', id, part: Number(n) || 0 };
  await open();
});
addEventListener('hashchange', openAddress);
openAddress();
