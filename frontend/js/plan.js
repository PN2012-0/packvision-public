// Shows one saved plan: status, verification, items and the 3D view of each box.
import * as api from './api.js';
import { $, TURNS, catalog, checkRow, element, money, percent, plural, reveal, table } from './common.js';
import { createStepPlayer } from './steps.js';
import { createViewer } from './viewer.js';

const CLAIMS = {
  proven_optimal: 'Proven: no cheaper box or combination of your boxes can hold this order under PackVision’s rules.',
  feasible: 'This arrangement works. A cheaper choice of boxes may exist.',
  proven_infeasible: 'This order cannot be packed with the boxes in stock.',
  not_found: 'No usable arrangement was found.',
};

const METHODS = { heuristic: 'fast heuristic', cpsat: 'OR-Tools CP-SAT', replan: 'replanner' };

function status(plan) {
  if (plan.standard) return ['Recommended standard box', 'ok'];
  if (plan.method === 'sample') return ['Example layout', ''];
  if (!plan.boxes.length) return ['Not packed', 'bad'];
  if (!plan.verification) return ['Not verified', 'bad'];
  return plan.verification.valid ? ['Ready to pack. Every check passed.', 'ok'] : ['This plan failed a check. Do not use it.', 'bad'];
}

const volume = (size) => size.reduce((a, b) => a * b, 1);
const litres = (mm3) => `${(mm3 / 1e6).toFixed(1)} l`;
const contents = (box) => box.placements.reduce((sum, p) => sum + volume(p.size_mm), 0);

function describe(plan) {
  const parts = [];
  if (plan.method !== 'sample') {
    if (!plan.verification || plan.verification.valid) parts.push(CLAIMS[plan.claim]);
    parts.push(...plan.notes);
    if (plan.boxes.length) parts.push(`Found by the ${METHODS[plan.method]} in ${(plan.solve_ms / 1000).toFixed(2)} s.`);
  }
  return parts.filter(Boolean).join(' ');
}

const STATUS = { fits: 'Fits', several: 'Several needed', too_small: 'Too small', not_found: 'Does not work' };

// Why these boxes, in words a customer of the business would understand.
function why(plan, nameOfBox) {
  if (plan.standard) return plan.notes.join(' ');
  if (!plan.boxes.length) return plan.notes.join(' ');
  const counts = Object.entries(Object.groupBy(plan.boxes, (b) => b.box_type_id)).map(([id, list]) => `${list.length} × ${nameOfBox(id)}`);
  const other = plan.options.filter((o) => !o.chosen && o.cost_cents !== null && o.cost_cents > plan.cost_cents && o.count);
  const next = other.sort((a, b) => a.cost_cents - b.cost_cents)[0];
  const several = plan.boxes.length > 1 && !plan.fragile_apart && !plan.options.some((o) => o.status === 'fits') ? 'No single box holds the whole order, so it is split. ' : '';
  const apart = plan.notes.filter((n) => /fragile|share/i.test(n)).map((n) => `${n} `).join('');
  return `${several}${apart}Use ${counts.join(' and ')}. ${plan.claim === 'proven_optimal' ? 'This is the cheapest choice from your boxes.' : 'This is the cheapest choice PackVision found.'}`
    + (next ? ` Using only ${nameOfBox(next.box_type_id)} would cost ${money(next.cost_cents)} instead of ${money(plan.cost_cents)}.` : '');
}

export function createPlanView() {
  let viewer = null;
  let latest = 0;
  let inspect = () => {};
  const player = createStepPlayer((count, options) => viewer?.setStep(count, options));

  function draw(...args) {
    $('viewer').hidden = false;
    document.querySelector('.stage').classList.remove('bare');
    try {
      viewer ??= createViewer($('viewer'), (id) => inspect(id));
      viewer.show(...args);
      $('viewer-error').hidden = true;
    } catch (e) {
      $('viewer-error').textContent = `The 3D view could not be shown. ${e.message}`;
      $('viewer-error').hidden = false;
    }
  }

  function clear(message) {
    latest += 1;
    empty(message);
    $('result').hidden = true;
    $('no-result').hidden = false;
  }

  function empty(message) {
    player.stop();
    $('stage-controls').hidden = true;
    $('viewer').hidden = true;
    document.querySelector('.stage').classList.add('bare');
    $('viewer-empty').textContent = message;
    $('viewer-empty').hidden = false;
    $('box-tabs').replaceChildren();
  }

  // `row` is the plan's line in the list of plans, which knows whether prices changed since.
  // `id` can also be a plan that is not saved, such as a recommendation.
  async function show(id, row = null) {
    const request = ++latest;
    player.stop();
    const [plan, products, boxes] = await Promise.all([typeof id === 'string' ? api.getPlan(id) : id, api.getProducts(), api.getBoxes()]);
    // The plan's own copies come first: products and boxes may have been edited or deleted since.
    const known = [...(plan.products ?? []), ...products];
    const boxOf = (packed) => [...(plan.box_types ?? []), ...boxes].find((b) => b.id === packed.box_type_id);
    if (request !== latest) return; // a newer plan was asked for meanwhile

    const { nameOf, colorOf, shapeOf } = catalog(known);

    function showBox(index) {
      const packed = plan.boxes[index];
      const placements = packed.placements.toSorted((a, b) => a.step - b.step);
      const box = boxOf(packed);
      $('inspect').hidden = true;
      const prefix = plan.boxes.length > 1 ? `Box ${index + 1} of ${plan.boxes.length}: ` : '';
      $('plan-title').textContent = `${prefix}${box.name}`;
      $('guide-link').href = `guide.html#${encodeURIComponent(plan.id)}/${index}`;
      [...$('box-tabs').children].forEach((b, i) => b.setAttribute('aria-pressed', i === index));
      $('items').replaceChildren(...placements.map((p) => {
        const row = document.createElement('li');
        const swatch = element('span', '', 'swatch');
        swatch.style.background = colorOf(p.item_id);
        const button = element('button', `${p.step}. ${nameOf(p.item_id)}`, 'plain');
        button.type = 'button';
        button.addEventListener('click', () => { inspect(p.item_id); reveal(document.querySelector('.stage')); });
        row.append(swatch, button,
          element('small', `${p.size_mm.join(' × ')} mm`),
          element('div', `At x ${p.position_mm[0]}, y ${p.position_mm[1]}, z ${p.position_mm[2]} mm, ${TURNS[p.orientation]}`));
        return row;
      }));
      const weightOf = (p) => known.find((x) => x.id === p.item_id.split('#')[0])?.weight_g ?? 0;
      inspect = (itemId) => {
        const p = placements.find((x) => x.item_id === itemId);
        const span = ['x', 'y', 'z'].map((axis, i) => `${axis} ${p.position_mm[i]} to ${p.position_mm[i] + p.size_mm[i]}`).join(', ');
        $('inspect').textContent = `${nameOf(itemId)}, step ${p.step}: ${span} mm. It is ${TURNS[p.orientation]}, takes ${litres(volume(p.size_mm))} and weighs ${weightOf(p)} g.`;
        $('inspect').hidden = false;
        viewer?.mark(itemId);
      };
      const inside = volume(box.inner_mm);
      const load = placements.reduce((sum, p) => sum + weightOf(p), 0);
      const tile = (value, label) => {
        const e = element('div', '', 'tile');
        e.append(element('strong', value), element('span', label));
        return e;
      };
      $('facts').replaceChildren(
        tile(percent(contents(packed) / inside), 'of this box is filled'),
        ...(plan.cost_cents === null ? [] : [tile(money(plan.cost_cents), plan.boxes.length > 1 ? `for ${plan.boxes.length} boxes` : 'box price')]),
        tile(`${(load / 1000).toFixed(1)} kg`, `of ${box.max_load_g / 1000} kg allowed`),
        tile(plural(placements.length, 'item'), plan.boxes.length > 1 ? 'in this box' : 'in the box'));
      $('space-math').textContent = `Space used. The items take ${litres(contents(packed))} and the box holds ${box.inner_mm.join(' × ')} mm = ${litres(inside)}, so ${litres(contents(packed))} ÷ ${litres(inside)} = ${percent(contents(packed) / inside)}. The rest is empty space or filler.`;
      $('stage-controls').hidden = false; // before drawing, because it changes the size of the view
      draw(box.inner_mm, placements, colorOf, { shapeOf });
      player.load(placements.map((p) => {
        const [x, y, z] = p.position_mm;
        return `${nameOf(p.item_id)}, ${p.size_mm.join(' × ')} mm, ${TURNS[p.orientation]}, at x ${x}, y ${y}, z ${z} mm.`;
      }));
    }

    $('result').hidden = false;
    $('no-result').hidden = true;
    $('plan-prices').hidden = !row?.other_boxes || !row.current;
    $('facts').replaceChildren();
    $('space-math').textContent = '';
    const [text, tone] = status(plan);
    $('plan-status').textContent = text;
    $('plan-status').className = tone;
    const nameOfBox = (id) => [...(plan.box_types ?? []), ...boxes].find((b) => b.id === id)?.name ?? id;
    $('plan-why').textContent = why(plan, nameOfBox);
    $('plan-note').textContent = describe(plan);
    $('shortage').replaceChildren(...plan.shortage.map((x) => element('li', `You need ${x.needed} × ${nameOfBox(x.box_type_id)} and have ${x.in_stock}. Get ${x.needed - x.in_stock} more.`)));
    $('options-row').hidden = !plan.options.length;
    table('options', [['Box', (o) => `${o.chosen ? '✓ ' : ''}${nameOfBox(o.box_type_id)}`, true], ['Result', (o) => `${STATUS[o.status]}. ${o.reason}${o.in_stock !== null && o.count > o.in_stock ? ` You have ${o.in_stock}.` : ''}`, 'left reason'],
      ['Filled', (o) => (o.count && !(o.chosen && plan.boxes.length !== o.count) ? percent(o.space_used) : '–')], ...(plan.standard ? [] : [['Price', (o) => (o.cost_cents === null ? '–' : money(o.cost_cents))]])], plan.options);
    [...$('options').querySelectorAll('tbody tr')].forEach((tr, i) => tr.classList.toggle('chosen', plan.options[i].chosen));
    $('add-standard').hidden = !plan.standard || !plan.boxes.length;
    const checks = plan.verification?.checks ?? [];
    $('checks-title').textContent = checks.length ? `Independent checks: ${checks.filter((c) => c.passed).length} of ${checks.length} passed` : 'Independent checks';
    $('checks').replaceChildren(...(plan.verification?.checks.map(checkRow)
      ?? [element('li', plan.boxes.length ? 'This plan has not been checked.' : 'There is no arrangement to check.')]));
    $('next-links').hidden = !plan.order_id || !plan.verification?.valid;
    $('guide-link').href = `guide.html#${encodeURIComponent(plan.id)}/0`;
    $('items').replaceChildren();
    $('box-list').hidden = true;

    if (!plan.boxes.length) {
      $('plan-title').textContent = 'This order cannot be packed yet';
      empty('There is nothing to show yet. The result says why.');
      return;
    }
    $('viewer-empty').hidden = true;
    $('box-list').hidden = plan.boxes.length < 2;
    $('box-list').replaceChildren(...plan.boxes.map((b, i) => {
      const row = element('li');
      const open = element('button', `Box ${i + 1}: ${boxOf(b).name}`, 'plain');
      open.type = 'button';
      open.addEventListener('click', () => { showBox(i); reveal(document.querySelector('.stage')); });
      const inside = Object.entries(Object.groupBy(b.placements, (p) => p.item_id.split('#')[0])).map(([id, list]) => `${list.length} × ${known.find((x) => x.id === id)?.name ?? id}`);
      row.append(open, element('span', `${boxOf(b).inner_mm.join(' × ')} mm`, 'quiet'), element('small', inside.join(', ')));
      return row;
    }));
    $('box-tabs').replaceChildren(...(plan.boxes.length > 1 ? plan.boxes : []).map((_, i) => {
      const button = element('button', `Box ${i + 1}: ${boxOf(plan.boxes[i]).name}`);
      button.type = 'button';
      button.addEventListener('click', () => showBox(i));
      return button;
    }));
    showBox(0);
  }

  // The order was edited after this plan: say so, and do not lead people on to pack or load it.
  function setOutdated(outdated) {
    $('plan-outdated').hidden = !outdated;
    $('next-links').classList.toggle('off', outdated);
  }

  return { show, clear, setOutdated };
}
