// Rules for editing an order, without any page code. A draft is changed only through these functions.
export const MAX_ITEMS = 200;

export const draftOf = (order) => ({ ...order, name: order.name ?? '', lines: order.lines.map((l) => ({ ...l })) });
export const total = (lines) => lines.reduce((sum, l) => sum + l.quantity, 0);
const counts = (lines) => Object.fromEntries(lines.map((l) => [l.product_id, l.quantity]).sort());
export const sameContents = (a, b) => JSON.stringify(counts(a.lines)) === JSON.stringify(counts(b.lines));
const tidy = (name) => (name ?? '').trim().replace(/\s+/g, ' ');

// An order without a saved version is a new one, so there is always something to save.
export const isChanged = (draft, saved) => !saved || tidy(draft.name) !== tidy(saved.name) || !sameContents(draft, saved);

export function setQuantity(draft, productId, quantity) {
  const wanted = Math.max(1, Math.min(MAX_ITEMS, Math.round(quantity) || 1));
  return { ...draft, lines: draft.lines.map((l) => (l.product_id === productId ? { ...l, quantity: wanted } : l)) };
}

// A product that is already in the order gets a larger quantity, not a second line.
export function addProduct(draft, productId, quantity) {
  const there = draft.lines.find((l) => l.product_id === productId);
  if (there) return setQuantity(draft, productId, there.quantity + quantity);
  return setQuantity({ ...draft, lines: [...draft.lines, { product_id: productId, quantity }] }, productId, quantity);
}

export const removeProduct = (draft, productId) => ({ ...draft, lines: draft.lines.filter((l) => l.product_id !== productId) });

// "My order", or "My order 2" when that name is taken.
export function freeName(wanted, orders) {
  const used = new Set(orders.map((o) => tidy(o.name).toLowerCase()));
  const base = tidy(wanted).slice(0, 110);
  let name = base;
  for (let n = 2; used.has(name.toLowerCase()); n += 1) name = `${base} ${n}`;
  return name;
}

// Why the draft cannot be saved, or an empty text.
export function problem(draft) {
  if (!tidy(draft.name)) return 'Give the order a name first.';
  if (!draft.lines.length) return 'Add at least one product first.';
  if (total(draft.lines) > MAX_ITEMS) return `An order can have at most ${MAX_ITEMS} items. This one has ${total(draft.lines)}.`;
  return '';
}

export function describe(lines, products) {
  return lines.map((l) => `${l.quantity} ${products.find((p) => p.id === l.product_id)?.name ?? l.product_id}`).join(', ');
}

// The list for a menu: own orders, then unnamed ones from earlier versions, then samples.
export function grouped(orders) {
  const own = orders.filter((o) => !o.sample);
  const byName = (a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' });
  return [
    ['Orders', own.filter((o) => o.name).sort(byName)],
    ['Orders without a name', own.filter((o) => !o.name)],
    ['Example orders', orders.filter((o) => o.sample)],
  ].filter(([, list]) => list.length);
}

// Sample orders cannot be changed, so a product they use is one of the samples PackVision comes with.
export const isSample = (productId, orders) => orders.some((o) => o.sample && o.lines.some((l) => l.product_id === productId));

// The list for the product menu: own products first, then the samples.
export function groupedProducts(products, orders) {
  const byName = (a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' });
  const pick = (sample) => products.filter((p) => isSample(p.id, orders) === sample).sort(byName);
  return [['Products', pick(false)], ['Example products', pick(true)]].filter(([, list]) => list.length);
}
