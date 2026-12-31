// Small helpers and words shared by the pages.
export const $ = (id) => document.getElementById(id);

export const TURNS = {
  lwh: 'not turned', wlh: 'turned on its base', lhw: 'on its long side', hlw: 'on its long side, turned',
  whl: 'on its end', hwl: 'on its end, turned',
};

const CHECKS = {
  known_boxes: 'Boxes exist and are in stock',
  all_items_once: 'Every item is packed exactly once',
  dimensions: 'Item sizes match the products',
  allowed_rotation: 'Nothing is turned that must not be',
  inside_box: 'Everything is inside its box',
  no_overlap: 'No items overlap',
  supported: 'Every item is supported',
  stacking_limit: 'No item carries too much weight',
  stacking_rules: 'Stacking and height limits are kept',
  nothing_on_fragile: 'Nothing rests on fragile items',
  weight_limit: 'Boxes are within their weight limit',
  loading_order: 'Items can be loaded in this order',
  all_boxes_once: 'Every box is loaded exactly once',
  box_sizes: 'Box sizes match the packing plan',
  boxes_upright: 'Boxes stay upright',
  inside_vehicle: 'Everything is inside the vehicle',
  no_box_overlap: 'No boxes overlap',
  boxes_supported: 'Every box is supported',
  vehicle_weight: 'The vehicle is within its weight limit',
  door_access: 'Each box can be loaded from the door in this order',
  stop_order: 'No stop is blocked by boxes for a later stop',
  orders_together: 'All boxes of one order travel together',
};

export function element(tag, text = '', className = '') {
  const e = document.createElement(tag);
  e.textContent = text;
  if (className) e.className = className;
  return e;
}

export function checkRow(check) {
  const row = element('li', `${check.passed ? '✓ Pass' : '✗ Fail'}: `, check.passed ? 'ok' : 'bad');
  row.append(element('span', `${CHECKS[check.name] ?? check.name}. ${check.detail}`));
  return row;
}

export const plural = (n, word, many = `${word}s`) => `${n} ${n === 1 ? word : many}`;
export const money = (cents) => (cents / 100).toFixed(2);
export const percent = (share) => `${(100 * share).toFixed(0)}%`;
export const at = ([x, y, z]) => `x ${x}, y ${y}, z ${z} mm`;

// Item ids look like mug#2: the product, then the unit.
export function catalog(products) {
  const productOf = (itemId) => products.find((p) => p.id === itemId.split('#')[0]);
  return {
    nameOf: (itemId) => (productOf(itemId) ? `${productOf(itemId).name} (${itemId.split('#')[1]})` : itemId.replace('_', ' ')),
    colorOf: (itemId) => productOf(itemId)?.color ?? '#888888',
    shapeOf: (itemId) => productOf(itemId)?.shape ?? 'box',
  };
}

// Brings a part of the page into sight after someone's own action, where the page is one long column.
export function reveal(target) {
  const { top } = target.getBoundingClientRect();
  if (top >= 0 && top < innerHeight * 0.5) return;
  target.scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
}

// A short burst of paper for a finished shipment. Nothing moves for people who asked for less movement.
export function celebrate() {
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const colors = ['#1557d0', '#4da3ff', '#a5d3ff', '#0a7d62', '#34d399', '#5eead4'];
  const host = element('div', '', 'confetti');
  host.setAttribute('aria-hidden', 'true');
  host.append(...Array.from({ length: 36 }, (_, i) => {
    const piece = document.createElement('i');
    piece.style.background = colors[i % colors.length];
    piece.style.setProperty('--x', `${(Math.random() - 0.5) * innerWidth * 0.9}px`);
    piece.style.setProperty('--y', `${innerHeight * (0.65 + Math.random() * 0.3)}px`);
    piece.style.setProperty('--turn', `${Math.random() * 900 - 450}deg`);
    return piece;
  }));
  document.body.append(host);
  setTimeout(() => host.remove(), 1700);
}

// columns: [heading, value(row), alignLeft]
export function table(id, columns, rows) {
  const line = (tag, values) => {
    const tr = document.createElement('tr');
    tr.append(...values.map((v, i) => {
      const cell = element(tag, v ?? '–', columns[i][2] === true ? 'left' : columns[i][2] || '');
      cell.dataset.label = columns[i][0]; // shown beside the value on phones
      return cell;
    }));
    return tr;
  };
  const [thead, tbody] = [document.createElement('thead'), document.createElement('tbody')];
  thead.append(line('th', columns.map((c) => c[0])));
  tbody.append(...rows.map((row) => line('td', columns.map((c) => c[1](row)))));
  $(id).replaceChildren(thead, tbody);
}


// Asks in a small window. Resolves with true only if the "yes" button is pressed; Escape means no.
// `content` is a sentence, or a list of elements that starts with a heading.
export function ask(content, yes, no, tone = 'danger') {
  const box = element('dialog');
  const buttons = element('div', '', 'row');
  const make = (label, value, className) => {
    const b = element('button', label, className);
    b.type = 'button';
    b.addEventListener('click', () => box.close(value));
    return b;
  };
  buttons.append(make(no, ''), make(yes, 'yes', tone));
  box.append(...(typeof content === 'string' ? [element('p', content)] : content), buttons);
  const heading = box.querySelector('h2');
  if (heading) {
    heading.id = 'ask-title';
    box.setAttribute('aria-labelledby', heading.id);
    buttons.firstElementChild.autofocus = true; // not a link in the text
  }
  document.body.append(box);
  return new Promise((resolve) => {
    box.addEventListener('close', () => { box.remove(); resolve(box.returnValue === 'yes'); });
    box.showModal();
  });
}

// Runs an action and shows any error in the element with this id.
export const guard = (id, action) => async (...args) => {
  try {
    await action(...args);
  } catch (e) {
    $(id).textContent = e.message;
    $(id).className = 'bad';
  }
};

export function say(id, text, tone = '') {
  $(id).textContent = text;
  $(id).className = tone;
}
