// Check and recover page: scans of one box, the comparison with its plan, and the way back.
import * as api from './api.js';
import { $, TURNS, at, catalog, checkRow, element, guard, plural, say } from './common.js';
import { setupOrder } from './order.js';
import { boxAfter } from './recovery-state.js';
import { createCamera, setupMarkerTest } from './scan.js';
import { refreshJourney } from './shell.js';
import { createStepPlayer } from './steps.js';
import { currentTab, enableTabs, setupTabs, showTab } from './tabs.js';
import { createViewer } from './viewer.js';

const STATUS = {
  correct: ['Correct', 'ok', '#4c9a6a'],
  missing: ['Missing', 'bad', '#c0392f'],
  misplaced: ['Wrong place', 'bad', '#c0392f'],
  wrong_orientation: ['Turned wrong', 'bad', '#c0392f'],
  unexpected: ['Does not belong here', 'bad', '#c0392f'],
  uncertain: ['Not certain', 'unsure', '#d9a441'],
  not_visible: ['Cannot be seen', 'unsure', '#d9a441'],
  wrong_level_suspected: ['Height looks wrong', 'unsure', '#d9a441'],
};
const VERDICT = {
  not_started: ['Not checked yet', ''], incomplete: ['Not finished', 'unsure'], errors: ['Mistakes found', 'bad'],
  uncertain: ['Not certain', 'unsure'], verified: ['Matches the plan', 'ok'],
};
const CHANGES = {
  missing: 'is missing', moved: 'is in another place', turned: 'is turned a quarter turn',
  covered: 'has a half-covered label', wrong_marker: 'has the wrong label',
};
const KEYS = {
  plan: 'The planned arrangement.',
  scan: 'Green: seen in place. Red: confirmed difference. Yellow: not certain. Grey: not loaded yet. Pink outline: where the camera saw it.',
  revised: 'Green: stays where it is. Yellow: assumed in place. Blue: goes in while correcting.',
  moves: 'Green: stays where it is. Yellow: assumed in place. Red: still wrong. Blue: placed. Pink outline: the item in this step.',
};
const GREY = '#c3cad1';
const PINK = '#d6006c';
const BLUE = '#3b7dd8';

let viewer = null;
let plan = null;
let revised = null; // the recovery's new plan
let recovery = null;
let scans = null;
let boxes = [];
let names = null;
let boxIndex = 0;
let layer = 0;
let view = 'plan';
let photoAddress = null;
let editor = null;
let latest = 0;

const player = createStepPlayer((count, { animate }) => {
  if (view === 'moves' && recovery) drawMoves(count, animate);
});
const placements = () => plan.boxes[boxIndex].placements.toSorted((a, b) => a.step - b.step);
const boxType = () => [...(plan.box_types ?? []), ...boxes].find((b) => b.id === plan.boxes[boxIndex].box_type_id);
const inner = () => boxType().inner_mm;
const resultOf = (id) => scans.items.find((i) => i.item_id === id);
// The backend writes item ids; people read product names.
const named = (text) => text.replace(/[A-Za-z0-9_-]+#\d+/g, (id) => names.nameOf(id));

function show(list, styles, options) {
  try {
    viewer ??= createViewer($('viewer'));
    for (const [id, style] of Object.entries(styles)) style.shape = names.shapeOf(id);
    viewer.showState(inner(), list, styles, options);
    $('viewer-error').hidden = true;
  } catch (e) {
    $('viewer-error').textContent = `The 3D view could not be shown. ${e.message}`;
    $('viewer-error').hidden = false;
  }
}

function styleKept(id, otherwise) {
  return recovery.kept.includes(id) ? '#4c9a6a' : recovery.assumed.includes(id) ? '#d9a441' : otherwise;
}

function drawMoves(count, animate) {
  const move = recovery.moves[count - 1];
  const leaving = move?.action === 'remove';
  const known = move && recovery.physical.some((p) => p.item_id === move.item_id);
  const animated = animate && move && (!leaving || known);
  // While an item is on its way out, it is still drawn.
  const list = boxAfter(recovery.physical, recovery.moves, animated && leaving ? count - 1 : count);
  const placed = new Set(recovery.moves.slice(0, count).filter((m) => m.action === 'place').map((m) => m.item_id));
  const styles = Object.fromEntries(list.map((p) => [p.item_id, {
    color: styleKept(p.item_id, placed.has(p.item_id) ? BLUE : '#c0392f'),
    outline: p.item_id === move?.item_id ? PINK : null,
  }]));
  show(list, styles, { keepView: true, move: animated ? { id: move.item_id, leaving } : null });
}

// Where the camera saw an item that is not in its planned place, at the planned height.
function measured(p) {
  const r = resultOf(p.item_id);
  if (!r.seen_mm || r.status === 'correct') return p;
  const size = r.turned ? [p.size_mm[1], p.size_mm[0], p.size_mm[2]] : p.size_mm;
  return { ...p, size_mm: size, position_mm: [r.seen_mm[0] - size[0] / 2, r.seen_mm[1] - size[1] / 2, p.position_mm[2]] };
}

function draw(keepView = false) {
  document.querySelectorAll('#views button').forEach((b) => {
    b.setAttribute('aria-pressed', b.dataset.view === view);
    b.hidden = (b.dataset.view === 'revised' || b.dataset.view === 'moves') && !revised;
  });
  $('steps').hidden = view !== 'moves';
  $('view-key').textContent = `${KEYS[view]} ${boxType().name}, ${inner().join(' × ')} mm inside.`;
  if (view === 'plan') {
    show(placements(), Object.fromEntries(placements().map((p) => [p.item_id, { color: names.colorOf(p.item_id) }])), { keepView });
  } else if (view === 'scan') {
    const list = placements().filter((p) => resultOf(p.item_id).status !== 'missing').map(measured);
    show(list, Object.fromEntries(list.map((p) => {
      const r = resultOf(p.item_id);
      const later = r.status === 'uncertain' && !scans.layers.find((l) => l.item_ids.includes(p.item_id)).scanned;
      return [p.item_id, { color: later ? GREY : STATUS[r.status][2], outline: r.seen_mm && r.status !== 'correct' ? PINK : null }];
    })), { keepView });
  } else if (view === 'revised') {
    const list = revised.boxes[boxIndex].placements;
    show(list, Object.fromEntries(list.map((p) => [p.item_id, { color: styleKept(p.item_id, BLUE) }])), { keepView });
  } else {
    show(recovery.physical, Object.fromEntries(recovery.physical.map((p) => [p.item_id, { color: styleKept(p.item_id, '#c0392f') }])), { keepView });
    player.load(recovery.moves.map((m) => m.text), {
      start: 'The box as it is now.', done: 'The box after every step. Press Play to watch the correction.',
    });
  }
}

function select(name) {
  player.stop();
  view = name;
  draw(true);
}

function drawLayers() {
  $('layers').replaceChildren(...scans.layers.map((l) => {
    const button = element('button', `${l.scanned ? '✓ ' : ''}Layer ${l.index + 1}`);
    button.type = 'button';
    button.setAttribute('aria-pressed', l.index === layer);
    button.addEventListener('click', () => { layer = l.index; $('changes').replaceChildren(); drawLayers(); });
    return button;
  }));
  $('layer-items').textContent = `Layer ${layer + 1} stands ${scans.layers[layer].z_mm} mm above the floor: ${
    scans.layers[layer].item_ids.map(names.nameOf).join(', ')}.`;
}

function itemRow(r) {
  const [label, tone] = STATUS[r.status];
  const row = document.createElement('li');
  row.append(element('strong', label, tone), element('span', names.nameOf(r.item_id)));
  const facts = [named(r.detail)];
  if (r.offset_mm !== null && r.status === 'correct') facts.push(`${r.offset_mm.toFixed(0)} mm from its planned place.`);
  if (r.uncertainty_mm !== null) facts.push(`Position ± ${r.uncertainty_mm.toFixed(0)} mm.`);
  if (r.confidence > 0) facts.push(`Confidence ${r.confidence.toFixed(2)}.`);
  row.append(element('small', facts.filter(Boolean).join(' ')));
  return row;
}

function drawResult() {
  const [title, tone] = VERDICT[scans.status];
  say('verdict', `${title}. ${scans.message}`, tone);
  const count = (...states) => scans.items.filter((i) => states.includes(i.status)).length;
  const expected = scans.layers.flatMap((l) => l.item_ids).length;
  $('verdict-facts').textContent = scans.status === 'not_started' ? '' : [
    `Expected ${expected}`, `seen in place ${count('correct')}`, `missing ${count('missing')}`,
    `misplaced ${count('misplaced')}`, `wrong orientation ${count('wrong_orientation')}`,
    `not expected ${count('unexpected')}`, `not certain ${count('uncertain', 'not_visible', 'wrong_level_suspected')}`,
  ].join(', ') + '. ';
  const last = scans.latest;
  $('warnings').replaceChildren(...(last?.warnings ?? []).map((w) => element('li', w, 'unsure')));
  const order = Object.keys(STATUS);
  const rank = (i) => (STATUS[i.status][1] === 'bad' ? 0 : STATUS[i.status][1] === 'unsure' ? 1 : 2);
  $('scan-items').replaceChildren(...(scans.status === 'not_started' ? [] : scans.items
    .toSorted((a, b) => rank(a) - rank(b) || order.indexOf(a.status) - order.indexOf(b.status)).map(itemRow)));
  $('clear').hidden = !last;
  enableTabs(['recover-panel'], scans.status === 'errors' || Boolean(recovery));
  $('to-recover-row').hidden = scans.status !== 'errors';
  $('next-links').hidden = scans.status !== 'verified';
}

function moveText(m) {
  const name = names.nameOf(m.item_id);
  if (m.action === 'remove') return `Take out ${name}${m.from_mm ? `, now at about ${at(m.from_mm)}` : ''}. ${named(m.reason)}`;
  return `Place ${name} at ${at(m.to_mm)}, ${TURNS[m.orientation]}, ${m.size_mm.join(' × ')} mm. ${named(m.reason)}`;
}

async function setRecovery(found) {
  recovery = found;
  revised = found?.new_plan_id ? await api.getPlan(found.new_plan_id) : null;
  $('recovery-result').hidden = !revised;
  if (!found) return say('recovery-status', '');
  const tones = { recovered: 'ok', impossible: 'bad', not_found: 'bad', nothing_to_do: '' };
  say('recovery-status', named(found.message) + (found.outcome === 'recovered' && found.fewest_proven && found.items_moved
    ? ' Moving fewer was ruled out.' : ''), tones[found.outcome]);
  if (!revised) return;
  recovery.moves.forEach((m) => { m.text = moveText(m); });
  $('recovery-notes').textContent = named(found.notes.join(' '));
  $('items').replaceChildren(...recovery.moves.map((m, i) => {
    const row = document.createElement('li');
    const swatch = element('span', '', 'swatch');
    swatch.style.background = m.action === 'remove' ? '#c0392f' : BLUE;
    row.append(swatch, element('span', `${i + 1}. ${m.text}`));
    return row;
  }));
  $('checks').replaceChildren(...revised.verification.checks.map(checkRow));
}

async function openBox(index) {
  player.stop();
  boxIndex = index;
  scans = await api.getScans(plan.id, index);
  await setRecovery(scans.status === 'not_started' ? null : await api.getRecovery(plan.id, index));
  layer = scans.layers.find((l) => !l.scanned)?.index ?? scans.layers.length - 1;
  [...$('box-tabs').children].forEach((b, i) => b.setAttribute('aria-pressed', i === index));
  $('changes').replaceChildren();
  $('picture').hidden = true;
  say('scan-status', '');
  $('limits').replaceChildren(...placements().map((p) => {
    const row = element('label', `${names.nameOf(p.item_id)} `, 'field');
    const choice = document.createElement('select');
    choice.dataset.item = p.item_id;
    choice.append(new Option('No limit', ''), new Option('Must stay where it is', 'locked'), new Option('Lost or broken', 'unavailable'));
    row.append(choice);
    return row;
  }));
  drawLayers();
  drawResult();
  view = scans.status === 'not_started' ? 'plan' : 'scan';
  draw();
}

async function openPlan(id) {
  plan = await api.getPlan(id);
  names = catalog([...(plan.products ?? []), ...editor.products()]);
  $('plans').value = id;
  $('viewer').hidden = $('stage-controls').hidden = $('plan-section').hidden = false;
  document.querySelector('.stage').classList.remove('bare');
  enableTabs(['setup-panel', 'scan-panel'], true);
  $('viewer-empty').hidden = true;
  say('work-note', '');
  $('labels').href = api.labelsAddress(id);
  const setup = await api.getScanSetup(id);
  for (const key of ['marker_mm', 'corner_gap_mm', 'camera_height_mm', 'tolerance_mm']) $('setup').elements[key].value = setup[key] ?? '';
  $('marker-list').replaceChildren(...setup.markers.map((m) => {
    const label = element('label', names.nameOf(m.item_id));
    const input = document.createElement('input');
    Object.assign(input, { type: 'number', min: 4, max: 249, required: true, value: m.marker_id });
    input.map = m;
    label.append(input);
    return label;
  }));
  say('setup-status', '');
  $('box-tabs').replaceChildren(...(plan.boxes.length > 1 ? plan.boxes : []).map((_, i) => {
    const button = element('button', `Box ${i + 1}`);
    button.type = 'button';
    button.addEventListener('click', guard('scan-status', () => openBox(i)));
    return button;
  }));
  await openBox(0);
}

// The photo belongs to the layer that was chosen when it was taken, even if another one is chosen meanwhile.
const target = () => ({ planId: plan.id, box: boxIndex, checked: layer });
const check = guard('scan-status', async (picture, source, { planId, box, checked } = target()) => {
  say('scan-status', 'Checking the photo…');
  const found = await api.addScan(planId, box, checked, picture, source);
  if (plan?.id !== planId || boxIndex !== box) return; // another box is on screen now; the scan is saved
  scans = found;
  layer = checked;
  URL.revokeObjectURL(photoAddress);
  photoAddress = URL.createObjectURL(picture);
  $('picture-image').src = photoAddress;
  const { latest } = scans;
  $('picture-text').textContent = `${source === 'simulated' ? 'Practice photo, drawn by PackVision. ' : ''}Layer ${checked + 1}. ${
    plural(latest.markers_seen.length, 'marker')} read, ${latest.reference_seen.length} of 4 at the corners. Corner fit error ${latest.fit_error_mm} mm.`;
  $('picture').hidden = false;
  await setRecovery(null); // a new scan makes an earlier recovery out of date
  say('scan-status', `Layer ${checked + 1} was checked.`);
  if (scans.status !== 'errors' && layer < scans.layers.length - 1) layer += 1;
  $('changes').replaceChildren();
  drawLayers();
  drawResult();
  select('scan');
  refreshJourney();
});

function addChange() {
  const loaded = scans.layers.slice(0, layer + 1).flatMap((l) => l.item_ids);
  const row = element('div', '', 'row');
  const [item, kind] = [document.createElement('select'), document.createElement('select')];
  item.setAttribute('aria-label', 'Item');
  kind.setAttribute('aria-label', 'Mistake');
  item.append(...loaded.map((id) => new Option(names.nameOf(id), id)));
  const used = [...document.querySelectorAll('#changes .row')].map((r) => r.children[0].value);
  item.value = loaded.find((id) => !used.includes(id)) ?? loaded[0];
  kind.append(...Object.entries(CHANGES).map(([value, text]) => new Option(text, value)));
  const remove = element('button', 'Remove');
  remove.type = 'button';
  remove.addEventListener('click', () => row.remove());
  row.append(item, kind, remove);
  $('changes').append(row);
}

function busy(id, action) {
  $(id).addEventListener('click', async () => {
    $(id).disabled = true;
    await action();
    $(id).disabled = false;
  });
}

setupTabs();
setupMarkerTest();
document.querySelectorAll('#views button').forEach((b) => b.addEventListener('click', () => select(b.dataset.view)));
$('plans').addEventListener('change', guard('scan-status', () => showOrder(editor.current(), $('plans').value)));
$('add-change').addEventListener('click', addChange);
$('to-scan').addEventListener('click', () => showTab('scan-panel'));
$('to-recover').addEventListener('click', () => showTab('recover-panel'));
createCamera({ video: 'video', start: 'camera', capture: 'capture', photo: 'photo' }, check, (text) => say('scan-status', text));
busy('simulate', guard('scan-status', async () => {
  say('scan-status', 'Drawing the photo…');
  const at = target();
  const changes = [...document.querySelectorAll('#changes .row')]
    .map((r) => ({ item_id: r.children[0].value, change: r.children[1].value }));
  await check(await api.simulatePhoto(at.planId, at.box, at.checked, changes), 'simulated', at);
}));
busy('clear', guard('scan-status', async () => {
  if ($('clear').textContent !== 'Press again to delete') {
    $('clear').textContent = 'Press again to delete';
    setTimeout(() => { $('clear').textContent = 'Delete this box’s photo checks'; }, 4000);
    return;
  }
  await api.clearScans(plan.id, boxIndex);
  $('clear').textContent = 'Delete this box’s photo checks';
  await openBox(boxIndex);
  refreshJourney();
}));
busy('recover', guard('recovery-status', async () => {
  say('recovery-status', 'Looking for the fewest moves…');
  const chosen = (kind) => [...document.querySelectorAll('#limits select')].filter((s) => s.value === kind).map((s) => s.dataset.item);
  await setRecovery(await api.planRecovery(plan.id, boxIndex, { locked: chosen('locked'), unavailable: chosen('unavailable') }));
  select(revised ? 'moves' : 'scan');
  refreshJourney();
}));
$('continue').addEventListener('click', guard('recovery-status', async () => {
  await showOrder(editor.current(), recovery.new_plan_id);
  showTab('scan-panel');
  refreshJourney();
}));
$('setup').addEventListener('submit', guard('setup-status', async (event) => {
  event.preventDefault();
  const value = (name) => { const v = $('setup').elements[name].valueAsNumber; return Number.isNaN(v) ? null : v; };
  await api.saveScanSetup({
    id: plan.id, marker_mm: value('marker_mm'), corner_gap_mm: value('corner_gap_mm'),
    camera_height_mm: value('camera_height_mm'), tolerance_mm: value('tolerance_mm'),
    markers: [...document.querySelectorAll('#marker-list input')].map((i) => ({ ...i.map, marker_id: i.valueAsNumber })),
  });
  say('setup-status', 'Saved. Print the labels again if you changed sizes or numbers.', 'ok');
}));

function showNothing(text) {
  player.stop();
  plan = null;
  $('viewer').hidden = $('stage-controls').hidden = $('plan-section').hidden = true;
  document.querySelector('.stage').classList.add('bare');
  enableTabs(['setup-panel', 'scan-panel', 'recover-panel'], false);
  $('viewer-empty').textContent = text;
  $('viewer-empty').hidden = false;
  say('work-note', '');
}

const remember = (planId) => history.replaceState(null, '', planId ? `#${encodeURIComponent(planId)}` : location.pathname);

// Opens the asked plan of this order, or the newest one that matches the order's saved contents.
async function showOrder(order, wanted) {
  const request = ++latest;
  if (!order) {
    remember(null);
    return showNothing('Add products to the new order, then press “Pack with my boxes”.');
  }
  const plans = (await api.getPlans()).filter((p) => p.order_id === order.id && p.valid);
  if (request !== latest) return; // another order was chosen meanwhile
  const row = plans.find((p) => p.id === wanted) ?? plans.find((p) => p.current);
  $('plans').replaceChildren(...plans.map((p, i) => new Option([
    `Plan ${plans.length - i}`, i === 0 && p.current && plans.length > 1 && 'newest', p.method === 'replan' && 'corrected after a photo check',
    plural(p.items, 'item'), `${p.boxes} box${p.boxes > 1 ? 'es' : ''}`, !p.current && 'before the order changed'].filter(Boolean).join(', '), p.id)));
  $('plan-old').hidden = !row || row.current;
  remember(row?.id);
  if (row) return openPlan(row.id);
  showNothing(plans.length ? 'This order changed after it was packed. Press “Pack with my boxes” to make a new plan.'
    : 'This order is not packed yet. Press “Pack with my boxes”.');
}

const openAddress = guard('work-note', async () => {
  const id = decodeURIComponent(location.hash.slice(1));
  const row = id && (await api.getPlans()).find((p) => p.id === id);
  if (editor.hasUnsaved() && !await editor.mayLeave()) return;
  await editor.open(row?.order_id);
  if (row && editor.current()?.id === row.order_id) {
    await showOrder(editor.current(), id);
    if (plan && currentTab() === 'order-panel') showTab(scans.status === 'errors' && recovery ? 'recover-panel' : 'scan-panel');
  }
  else if (id) say('work-note', 'The plan in the address was not found, or its order was deleted.', 'bad');
});

guard('work-note', async () => {
  boxes = await api.getBoxes();
  editor = await setupOrder($('order-editor'), {
    onSelect: (order) => showOrder(order),
    onEdit: (changed) => {
      if (!plan) return;
      player.stop();
      enableTabs(['setup-panel', 'scan-panel'], !changed);
      enableTabs(['recover-panel'], !changed && (scans.status === 'errors' || Boolean(recovery)));
      $('plan-section').hidden = changed;
      say('work-note', changed ? 'You changed this order. Pack it again, or undo the changes to go back to the photo checks.' : '');
    },
    onPacked: async (planId, order) => {
      await showOrder(order, planId);
      if (plan?.id !== planId) return showNothing('No usable plan was found for this order. The Pack page shows why.');
      showTab('scan-panel');
    },
  });
  await openAddress();
  addEventListener('hashchange', openAddress);
})();
