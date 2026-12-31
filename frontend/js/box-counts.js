// How many boxes of each kind the packed orders use.
import { element } from './common.js';

const size = (b) => b.inner_mm.join(' × ');

// The newest plan of every order that is packed, up to date and not shipped yet.
export function waiting(plans) {
  const seen = new Set();
  return plans.filter((p) => p.valid && p.current && !p.shipped && !seen.has(p.order_id) && seen.add(p.order_id));
}

// [{ id, name, inner_mm, count }], for the boxes of all these plans together.
export function sum(lists) {
  const all = new Map();
  for (const b of lists.flat()) all.set(b.id, { ...b, count: (all.get(b.id)?.count ?? 0) + b.count });
  return [...all.values()].sort((a, b) => b.inner_mm.reduce((x, y) => x * y) - a.inner_mm.reduce((x, y) => x * y));
}

export const inWords = (counts) => counts.map((b) => `${b.count} × ${b.name}`).join(', ');

// One row per order, one column per kind of box, and a total.
export function drawCounts(table, plans) {
  const total = sum(plans.map((p) => p.box_counts));
  const row = (tag, name, cells) => {
    const tr = element('tr');
    tr.append(element(tag, name, 'left'), ...cells.map((c) => element(tag, String(c))));
    return tr;
  };
  const head = element('thead');
  const titles = row('th', 'Order', total.map((b) => b.name));
  total.forEach((b, i) => titles.cells[i + 1].append(element('small', `${size(b)} mm`)));
  head.append(titles);
  const body = element('tbody');
  body.append(...plans.map((p) => row('td', p.order_name ?? 'Order without a name', total.map((b) => p.box_counts.find((x) => x.id === b.id)?.count ?? '–'))));
  const last = row('td', 'Total', total.map((b) => b.count));
  last.className = 'chosen total';
  body.append(last);
  table.replaceChildren(head, body);
}
