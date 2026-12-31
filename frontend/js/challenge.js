// Judge challenge: five boxes with a mix-up, a guess, then the solver's answer. Every answer is calculated by the backend when it is asked for.
import * as api from './api.js';
import { free, nextPlace, overFloor, rotate, rotated, steps } from './box-math.js';
import { paint, picture } from './box-view.js';
import { $, element, guard, plural, reveal, table } from './common.js';
import { figure, listed } from './flat-view.js';
import './shell.js';

const START = { yaw: -0.55, lift: 0 };
const APART = 0.9;
const TURN = Math.PI / 4;
const ARROWS = [['ArrowLeft', '←', 'left'], ['ArrowUp', '↑', 'back'], ['ArrowDown', '↓', 'forward'], ['ArrowRight', '→', 'right']];

const view = { ...START }; // all pictures turn together
const goal = { ...START }; // where the view is going
const score = { asked: 0, right: 0 };
let puzzles = [];
let number = 0; // of the open puzzle, from 1
let places = []; // the blocks in the box
let chosen = 0; // the block that the buttons move and rotate
let round = 0; // an answer that comes back after something changed is not shown
let pictures = []; // { svg, scene: () => what to draw }

const open = () => puzzles[number - 1];
const name = (i) => open().names[i];
const inBox = (lying) => lying.map(([x, y, ...way]) => [x, y, 0, ...way]); // as the backend sends them
const sent = (blocks) => blocks.map(([x, y, , ...way]) => [x, y, ...way]);
const waiting = () => open().names.slice(open().loaded);
const map = (blocks) => new Map(blocks.map((b, i) => [i, b]));

function button(label, action, className = '') {
  const b = element('button', label, className);
  b.type = 'button';
  b.addEventListener('click', action);
  return b;
}

// Pictures

function redraw() {
  pictures = pictures.filter((p) => p.svg.isConnected);
  for (const p of pictures) paint(p.svg, { size: open().size, names: open().names, view, ...p.scene() });
}

// Adds a picture that turns with the others. It is drawn at the next redraw().
function add(label, scene, turns = true) {
  const svg = picture(label);
  pictures.push({ svg, scene });
  if (turns) drag(svg);
  return svg;
}

const describe = (blocks) => blocks.map(([x, y, z, ...way], i) => `${name(i)} (${way.join(' × ')}) at column ${x + 1}, row ${y + 1}${z ? `, height ${z + 1}` : ''}`).join('; ');

// Dragging a block of the board moves it. Dragging anywhere else turns the box.
function drag(svg, onBlock = null) {
  let last = null;
  let held = null;
  const scale = () => svg.viewBox.baseVal.width / Math.min(svg.clientWidth, svg.clientHeight * (svg.viewBox.baseVal.width / svg.viewBox.baseVal.height));
  svg.addEventListener('pointerdown', (e) => {
    if (e.button) return;
    last = [e.clientX, e.clientY];
    const hit = onBlock && e.target.closest('[data-block]');
    if (hit) {
      held = { i: Number(hit.dataset.block), from: places[hit.dataset.block], at: last, moved: false };
      choose(held.i);
    }
    svg.setPointerCapture(e.pointerId);
  });
  svg.addEventListener('pointermove', (e) => {
    if (!last) return;
    if (held) {
      const [dx, dy] = overFloor([e.clientX - held.at[0], e.clientY - held.at[1]].map((v) => v * scale()), view.yaw);
      const wanted = [Math.round(held.from[0] + dx), Math.round(held.from[1] + dy)];
      if (String(wanted) !== String(places[held.i]) && free(places, held.i, wanted, open().size)) onBlock(held.i, wanted);
    } else {
      cancelAnimationFrame(frame);
      view.yaw += (e.clientX - last[0]) * 0.01;
      goal.yaw = view.yaw;
      view.lift = goal.lift;
      last = [e.clientX, e.clientY];
      redraw();
    }
  });
  for (const end of ['pointerup', 'pointercancel']) svg.addEventListener(end, () => { last = held = null; });
}

// Changes the view a little at a time, unless the visitor asked for less movement.
let frame = 0;
function glide(change) {
  Object.assign(goal, change);
  cancelAnimationFrame(frame);
  const from = { ...view };
  const to = { ...goal };
  const began = performance.now();
  const time = matchMedia('(prefers-reduced-motion: reduce)').matches ? 1 : 280;
  const tick = (now) => {
    const t = Math.min(1, Math.max(0, now - began) / time);
    for (const key of Object.keys(to)) view[key] = from[key] + (to[key] - from[key]) * (1 - (1 - t) ** 3);
    redraw();
    if (t < 1) frame = requestAnimationFrame(tick);
  };
  frame = requestAnimationFrame(tick);
}

// The mix-up

function choose(i) {
  chosen = i;
  [...$('blocks').children].forEach((b, n) => b.setAttribute('aria-pressed', n === i));
  sameAgain();
  redraw();
}

// Rotating a square side on the floor changes nothing, so that button is off.
function sameAgain() {
  const way = places[chosen]?.slice(3);
  if (way) $('flat').disabled = String(rotated(way, 'flat')) === String(way);
}

// Puts the blocks somewhere else and asks again.
function setPlaces(blocks) {
  places = blocks;
  sameAgain();
  [...$('mixups').children].forEach((b, n) => b.setAttribute('aria-pressed', String(open().mixups[n]) === String(sent(places))));
  $('board').firstChild.setAttribute('aria-label', `In the box now: ${describe(places)}`);
  askGuess();
  redraw();
}

const move = (i, [x, y]) => setPlaces(places.with(i, [x, y, 0, ...places[i].slice(3)]));

function push(key) {
  const place = nextPlace(places, chosen, key, open().size, view.yaw);
  if (place) move(chosen, place);
  else warn(`${name(chosen)} has no free place in that direction.`);
}

function turnBlock(how) {
  const block = rotate(places, chosen, how, open().size);
  if (block) setPlaces(places.with(chosen, block));
  else warn(`There is no room on the floor to put ${name(chosen)} that way round.`);
}

function warn(text) {
  $('move-status').textContent = text;
}

function askGuess() {
  round += 1;
  warn('');
  $('answer').hidden = true;
  $('status').className = 'quiet';
  $('status').textContent = 'Press a number to see the answer.';
  $('guess').replaceChildren(...[...Array(open().loaded + 1).keys()].map((n) => button(String(n), guard('status', () => answer(n)))));
}

async function answer(guess) {
  const mine = round;
  const buttons = [...$('guess').children];
  buttons.forEach((b, n) => { b.disabled = true; b.setAttribute('aria-pressed', n === guess); });
  $('status').textContent = 'Calculating…';
  let found;
  try {
    found = await api.solvePuzzle(number, sent(places));
  } catch (e) {
    if (mine !== round) return;
    buttons.forEach((b) => { b.disabled = false; });
    throw e;
  }
  if (mine !== round) return;
  const right = found.moved.length === guess;
  score.asked += 1;
  score.right += right;
  if (right) $('puzzles').children[number - 1].classList.add('solved');
  $('status').textContent = `Your guesses so far: ${score.right} of ${score.asked} right.`;
  show(found, right);
}

// The answer

function why(r) {
  const plan = open().plan;
  const rest = listed(waiting());
  const n = r.moved.length;
  if (!r.wrong.length) return `Everything in the box is already as the plan wants it, so ${rest} go in without rotating anything.`;
  const spin = r.rotated.length ? ` ${listed(r.rotated.map(name))} ${r.rotated.length === 1 ? 'goes' : 'go'} in rotated.` : ' Nothing has to be rotated.';
  const fixed = r.methods.no_rotation;
  const without = fixed > n ? ` If every block had to go in the way the plan shows it, ${plural(fixed, 'block')} would have to come out.` : '';
  if (!n) return `${listed(r.wrong.map(name))} ${r.wrong.length === 1 ? 'is' : 'are'} not as the plan says, but ${rest} still fit around and above what is there. Only the plan has to change.${spin}${without}`;
  const stuck = r.no_place.map((i) => `${name(i)} (${plan[i].slice(3).join(' × ')})`);
  const reason = stuck.length ? `If nothing comes out, no free space is left for ${listed(stuck)}, however you rotate ${stuck.length === 1 ? 'it' : 'them'}.` : 'If nothing comes out, each waiting block has a free place, but they do not all fit at the same time, however you rotate them.';
  const smaller = n > 1 ? ` Lifting out fewer was ruled out too: the solver tried all ${r.ruled_out} smaller choices.` : '';
  const fine = r.moved.filter((i) => !r.wrong.includes(i));
  const surprise = fine.length ? ` ${listed(fine.map(name))} ${fine.length === 1 ? 'was' : 'were'} as planned, but no choice of ${plural(n, 'block')} works without ${fine.length === 1 ? 'it' : 'them'}.` : '';
  return `${reason}${smaller} Lifting out ${listed(r.moved.map(name))} makes room for everything.${spin}${surprise}${without}`;
}

// The last picture can be followed step by step, as a person would do it.
function solution(r) {
  const list = steps(r);
  let step = list.length - 1;
  const text = element('p', '', 'step-text');
  text.setAttribute('role', 'status');
  const svg = add(`The answer: ${describe(r.layout)}`, () => ({ blocks: list[step].blocks, room: r.layout, marked: [...r.moved, ...(step < list.length - 1 && 'in' in list[step] ? [list[step].in] : [])] }));
  const go = (to) => {
    step = Math.max(0, Math.min(list.length - 1, to));
    const { out, in: into } = list[step];
    const what = !step ? 'Start: the mix-up.' : out !== undefined ? `Lift out ${name(out)}.` : `Put in ${name(into)}${r.rotated.includes(into) ? ', rotated' : ''}.`;
    text.textContent = `Step ${step} of ${list.length - 1}. ${what}${step === list.length - 1 ? ' Everything fits.' : ''}`;
    [first, back].forEach((b) => { b.disabled = !step; });
    next.disabled = step === list.length - 1;
    redraw();
  };
  const first = button('Start', () => go(0));
  const back = button('Back', () => go(step - 1));
  const next = button('Next step', () => go(step + 1));
  const row = element('div', '', 'row controls');
  row.append(first, back, next);
  const f = figure(r.moved.length ? 'Fewest blocks out' : 'Nothing has to come out', svg);
  f.append(row, text);
  return { figure: f, go: () => go(step) };
}

function show(r, right) {
  const host = $('answer');
  const n = r.moved.length;
  const result = element('div', '', `verdict ${right ? 'right' : 'wrong'}`);
  result.append(element('p', `${right ? '✓ You were right.' : '✗ Not quite.'} ${n ? `${plural(n, 'block')} must come out: ${listed(r.moved.map(name))}.` : 'Nothing has to come out.'}`, `result ${right ? 'ok' : 'bad'}`),
    element('p', why(r)));
  const last = solution(r);
  const trays = element('div', '', 'trays');
  trays.append(figure('In the box now', add(`In the box now: ${describe(r.loaded)}`, () => ({ blocks: map(r.loaded), marked: r.moved }))),
    figure('The original plan', add(`The original plan: ${describe(open().plan)}`, () => ({ blocks: map(open().plan) }))), last.figure);
  const facts = element('dl', '', 'facts');
  const fact = (label, value, tone = '') => {
    const tile = element('div');
    tile.append(element('dt', label), element('dd', value, tone));
    facts.append(tile);
  };
  fact('Fewest blocks to lift out', `${n}, proven`);
  fact('Blocks that go in rotated', r.rotated.length ? listed(r.rotated.map(name)) : 'None');
  fact('Shortest way for them', plural(r.distance, 'cube'));
  fact('Independent checker', r.check.valid ? '✓ Everything fits, nothing overlaps' : '✗ The checker found a problem', r.check.valid ? 'ok' : 'bad');
  fact('PackVision’s feature for real boxes', r.app_moved === n ? `Also ${n}` : r.app_moved === null ? 'No answer in time' : r.app_moved < n ? `${r.app_moved}, with a block that sticks out over a gap` : `${r.app_moved}: not the same`, r.app_moved === null || r.app_moved > n ? 'bad' : '');
  const methods = element('table');
  methods.id = 'methods';
  const scroll = element('div', '', 'scroll methods-table');
  scroll.append(methods);
  host.replaceChildren(element('h2', '3. The answer'), result, trays, ...(n ? [element('p', 'The blocks that come out have a thick outline.', 'quiet')] : []), facts,
    element('h3', 'What simpler methods would lift out'), scroll);
  table('methods', [['Method', (m) => m[0], true], ['Blocks', (m) => m[1]], ['', (m) => (m[0] === 'PackVision' ? '' : m[1] > n ? `${m[1] - n} too many` : 'Same as PackVision'), true]], [
    ['Never rotate: every block goes in the way the plan shows it', r.methods.no_rotation], ['Start over: empty the box', r.methods.empty], ['Follow the original plan', r.methods.follow_plan],
    ['One by one: smallest wrong block first, until the rest fits', r.methods.one_by_one], ['PackVision', n]]);
  host.hidden = false;
  last.go();
  reveal(host);
}

// One puzzle

function openPuzzle(n) {
  number = n;
  const { size, plan, loaded, mixups, names } = open();
  [...$('puzzles').children].forEach((b, i) => { b.setAttribute('aria-selected', i === n - 1); b.tabIndex = i === n - 1 ? 0 : -1; });
  cancelAnimationFrame(frame);
  Object.assign(view, START);
  Object.assign(goal, START);
  $('apart').setAttribute('aria-pressed', false);
  $('story').textContent = `${listed(names.slice(0, loaded))} lie in this ${size.join(' × ')} box, maybe in the wrong places. ${listed(waiting())} still have to go in, on the floor or on top. Blocks that go in may be rotated any way. Blocks that stay in keep lying as they are. Nothing may hang over an empty space.`;
  $('question').textContent = `What is the fewest blocks that have to come out of the box, so that all ${names.length} fit?`;

  const board = add('', () => ({ blocks: map(places), marked: [chosen] }), false);
  drag(board, move);
  $('board').replaceChildren(board);
  $('plan').replaceChildren(add(`The original plan: ${describe(plan)}`, () => ({ blocks: map(plan) })));
  $('outside').replaceChildren(...plan.slice(loaded).map((b, i) => {
    const block = [0, 0, 0, ...b.slice(3)];
    const f = figure(b.slice(3).join(' × '), add(`${names[loaded + i]}: ${b.slice(3).join(' × ')} cubes`, () => ({ size: b.slice(3), blocks: new Map([[loaded + i, block]]), walls: false }), false));
    f.style.setProperty('--wide', Math.hypot(b[3], b[4]) + 0.24);
    return f;
  }));
  $('mixups').classList.toggle('many', mixups.length > 3);
  $('mixups').replaceChildren(...mixups.map((lying, i) => {
    const b = button('', () => setPlaces(inBox(lying)));
    b.append(element('span', `Mix-up ${i + 1}`), add(describe(inBox(lying)), () => ({ blocks: map(inBox(lying)) }), false));
    return b;
  }));
  $('blocks').replaceChildren(...names.slice(0, loaded).map((label, i) => button(label, () => choose(i))));
  $('all').replaceChildren();
  $('all-status').textContent = '';
  setPlaces(inBox(mixups[0]));
  choose(0);
}

[...$('puzzles').children].forEach((b, i, all) => {
  b.addEventListener('click', () => puzzles.length && openPuzzle(i + 1));
  b.addEventListener('keydown', (e) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (!step) return;
    const next = all[(i + step + all.length) % all.length];
    next.focus();
    next.click();
  });
});
$('turn-left').addEventListener('click', () => glide({ yaw: goal.yaw - TURN }));
$('turn-right').addEventListener('click', () => glide({ yaw: goal.yaw + TURN }));
for (const how of ['flat', 'over']) $(how).addEventListener('click', () => puzzles.length && turnBlock(how));
$('apart').addEventListener('click', () => {
  const on = $('apart').getAttribute('aria-pressed') !== 'true';
  $('apart').setAttribute('aria-pressed', on);
  glide({ lift: on ? APART : 0 });
});
$('arrows').append(...ARROWS.map(([key, sign, word]) => {
  const b = button(sign, () => push(key));
  b.setAttribute('aria-label', `Move the block ${word}`);
  return b;
}));

$('all-run').addEventListener('click', guard('all-status', async () => {
  const asked = number;
  $('all-run').disabled = true;
  $('all-status').className = '';
  $('all-status').textContent = 'Calculating…';
  try {
    const all = await Promise.all(open().mixups.map((lying) => api.solvePuzzle(asked, lying)));
    if (asked !== number) return;
    $('all').replaceChildren(...all.map((r, i) => {
      const item = element('li');
      item.append(add(`Mix-up ${i + 1}, solved: ${describe(r.layout)}`, () => ({ blocks: map(r.layout), marked: r.moved })),
        element('p', `Mix-up ${i + 1}: ${r.moved.length ? `${listed(r.moved.map(name))} must come out` : 'nothing comes out'}. ${r.check.valid ? '✓ Checked' : '✗ Check failed'}`));
      return item;
    }));
    $('all-status').textContent = `Blocks that must come out: ${all.map((r) => r.moved.length).join(', ')}.`;
    redraw();
  } finally {
    $('all-run').disabled = false;
  }
}));

guard('status', async () => {
  puzzles = await api.getPuzzles();
  openPuzzle(1);
})();
