// The order editor. The Packing page and the Check and recover page both use it, on the same saved orders.
import * as api from './api.js';
import { $, ask, element, say } from './common.js';
import { handling } from './product-form.js';
import * as state from './order-state.js';
import { currentOrderId, trackOrder } from './shell.js';

const newId = (prefix) => `${prefix}_${crypto.randomUUID().slice(0, 8)}`;

const MARKUP = `
  <button id="order-new" type="button" class="wide-button">New order</button>
  <label class="field">Saved orders<select id="order-select"></select></label>
  <form id="order" autocomplete="off">
    <p id="order-kind" class="badge"></p>
    <label class="field">Order name or number<input id="order-name" maxlength="120" autocomplete="off"></label>
    <ul id="products" aria-label="Products in this order"></ul>
    <div class="add-line" id="add-row">
      <label>Product<select id="add-product"></select></label>
      <label>Quantity<input id="add-quantity" type="number" min="1" max="200" step="1" value="1"></label>
      <button id="add-line" type="button">Add</button>
    </div>
    <p class="quiet"><a href="products.html#products">Add another product</a> on the Products page.</p>
  </form>
  <label id="apart-row" class="check" hidden><input id="apart" type="checkbox" checked>Give fragile items their own box</label>
  <p id="order-total" class="quiet" role="status"></p>
  <div class="row">
    <button id="pack" class="primary" type="submit" form="order">Pack with my boxes</button>
    <button id="order-save" type="button">Save order</button>
    <button id="order-discard" type="button">Undo changes</button>
    <button id="order-delete" type="button" class="danger">Delete order</button>
  </div>
  <p id="order-status" role="status"></p>`;

// onSelect(order or null) runs when another order, or new saved contents, are shown.
// onEdit(changed) runs after every edit and says whether the contents differ from the saved order.
// onPacked(planId, order) runs when the packing engine has finished. onList(orders) runs when the list was read.
export async function setupOrder(place, { onSelect, onEdit, onPacked, onList = () => {} }) {
  place.classList.add('loading'); // hidden until draw() has something to show, so that nothing below it jumps
  place.innerHTML = MARKUP;
  let orders = [];
  let products = [];
  let draft = null;
  let saved = null; // the draft's saved version, or null for a new order
  let working = false;

  const changed = () => state.isChanged(draft, saved);
  // An empty new order holds nothing that could be lost.
  const wouldLose = () => draft && (saved ? changed() : draft.lines.length > 0);
  const productOf = (id) => products.find((p) => p.id === id);
  const labelOf = (o) => (o.name ? `${o.name} (${state.total(o.lines)} items)` : state.describe(o.lines, products));

  async function load() {
    [orders, products] = await Promise.all([api.getOrders(), api.getProducts()]);
    onList(orders);
  }

  function lineRow({ product_id: id, quantity }) {
    const product = productOf(id);
    const row = document.createElement('li');
    row.dataset.product = id;
    const swatch = element('span', '', 'swatch');
    swatch.style.background = product.color;
    const text = element('span', product.name);
    text.append(element('small', [`${product.size_mm.join(' × ')} mm`, `${product.weight_g} g`, handling(product)].filter(Boolean).join(', ')));
    const button = (label, title, action) => {
      const b = element('button', label);
      Object.assign(b, { type: 'button', title });
      b.setAttribute('aria-label', title);
      b.addEventListener('click', action);
      return b;
    };
    const input = document.createElement('input');
    Object.assign(input, { type: 'number', min: 1, max: state.MAX_ITEMS, step: 1, value: quantity });
    input.dataset.product = id;
    input.setAttribute('aria-label', `Quantity of ${product.name}`);
    // Typing never redraws the rows, because that would swallow a click on a button beside the field.
    const now = () => draft.lines.find((l) => l.product_id === id).quantity;
    input.addEventListener('input', () => {
      if (input.value) edit(state.setQuantity(draft, id, input.valueAsNumber), false);
    });
    input.addEventListener('change', () => { input.value = now(); });
    const controls = element('div', '', 'quantity');
    controls.append(
      button('−', `One ${product.name} less`, () => edit(state.setQuantity(draft, id, now() - 1))),
      input,
      button('+', `One ${product.name} more`, () => edit(state.setQuantity(draft, id, now() + 1))),
      button('Remove', `Remove ${product.name} from the order`, () => edit(state.removeProduct(draft, id))),
    );
    row.append(swatch, text, controls);
    return row;
  }

  function drawMenu() {
    const groups = state.grouped(orders).map(([label, list]) => {
      const group = document.createElement('optgroup');
      group.label = label;
      group.append(...list.map((o) => new Option(labelOf(o), o.id)));
      return group;
    });
    $('order-select').replaceChildren(...(saved ? [] : [new Option('New order, not saved yet', '')]), ...groups);
    $('order-select').value = saved?.id ?? '';
  }

  // What the buttons and notes say. Does not touch the name field, so typing is never interrupted.
  function drawState() {
    const sample = saved?.sample;
    const isDirty = changed();
    $('order-kind').textContent = !saved ? 'New order' : sample ? 'Example order' : 'Saved order';
    $('order-kind').classList.toggle('sample', Boolean(sample));
    const n = state.total(draft.lines);
    const note = !draft.lines.length ? products.length ? 'Choose a product and press Add.' : 'First add what you sell on the Products page.'
      : !saved ? 'Not saved yet. Packing also saves it.'
        : !isDirty ? '' : sample ? 'Your changes are saved as a new order.' : 'Changes are not saved yet. Packing also saves them.';
    $('order-total').textContent = `${n} item${n === 1 ? '' : 's'}. ${note}`;
    $('order-save').textContent = sample ? 'Save as new order' : 'Save order';
    $('order-save').disabled = working || (Boolean(saved) && !sample && !isDirty);
    $('order-discard').hidden = !saved || !isDirty;
    $('order-delete').hidden = !saved || sample;
    for (const id of ['pack', 'order-new', 'order-select', 'order-delete', 'order-discard', 'add-line']) $(id).disabled = working;
    $('order-name').disabled = working;
    const fragile = draft.lines.filter((l) => productOf(l.product_id)?.fragile).length;
    $('apart-row').hidden = !fragile || fragile === draft.lines.length;
    $('products').querySelectorAll('button, input').forEach((b) => { if (working) b.disabled = true; });
  }

  function draw() {
    place.classList.remove('loading');
    drawMenu();
    $('order-name').value = draft.name;
    drawLines();
  }

  function drawLines() {
    // Keep the keyboard focus on the same control when the rows are drawn again.
    const label = $('products').contains(document.activeElement) ? document.activeElement.getAttribute('aria-label') : null;
    $('products').replaceChildren(...draft.lines.map(lineRow));
    if (label) [...$('products').querySelectorAll('[aria-label]')].find((e) => e.getAttribute('aria-label') === label)?.focus();
    const chosen = $('add-product').value;
    $('add-product').replaceChildren(...state.groupedProducts(products, orders).map(([label, list]) => {
      const group = document.createElement('optgroup');
      group.label = label;
      group.append(...list.map((p) => new Option(p.name, p.id)));
      return group;
    }));
    if (productOf(chosen)) $('add-product').value = chosen;
    $('add-row').hidden = !products.length;
    drawState();
  }

  const contentsChanged = () => !saved || !state.sameContents(draft, saved);

  function edit(next, redraw = true) {
    draft = next;
    if (saved?.sample && changed() && draft.name === saved.name) {
      draft.name = state.freeName(`My ${saved.name}`, orders);
      $('order-name').value = draft.name;
    }
    say('order-status', '');
    if (redraw) drawLines();
    else drawState();
    onEdit(contentsChanged());
  }

  async function show(order) {
    saved = order;
    draft = state.draftOf(order);
    trackOrder(order.id);
    say('order-status', '');
    draw();
    await onSelect(order);
  }

  async function showNew() {
    saved = null;
    draft = { id: newId('order'), name: state.freeName('My order', orders), lines: [] };
    say('order-status', '');
    draw();
    trackOrder(null);
    await onSelect(null);
  }

  const mayLeave = async () => !wouldLose()
    || ask(`“${draft.name || 'This order'}” has changes that are not saved.`, 'Discard changes', 'Keep editing');

  // Saves the draft if needed and returns the saved order. A changed sample becomes a new order.
  async function save(always = false) {
    if (saved && !changed() && !always) return saved;
    let next = draft;
    if (saved?.sample) {
      const sameName = next.name.trim().toLowerCase() === saved.name.toLowerCase();
      next = { id: newId('order'), name: sameName ? state.freeName(`My ${saved.name}`, orders) : next.name, lines: next.lines };
    }
    const wrong = state.problem(next);
    if (wrong) throw new Error(wrong);
    const done = await (saved && !saved.sample ? api.saveOrder(next) : api.addOrder(next));
    saved = done;
    draft = state.draftOf(done);
    trackOrder(done.id);
    await load();
    draw();
    return done;
  }

  // Runs one action at a time and shows its error, if any.
  const run = (action) => async (event) => {
    event?.preventDefault();
    if (working) return;
    working = true;
    drawState();
    try {
      await action();
    } catch (e) {
      say('order-status', e.message, 'bad');
    } finally {
      working = false;
      drawLines();
    }
  };

  const startNew = run(async () => { if (await mayLeave()) await showNew(); });
  $('order-new').addEventListener('click', async () => {
    await startNew();
    if (saved) return;
    $('order-name').focus();
    $('order-name').select();
  });
  $('order-select').addEventListener('change', run(async () => {
    const wanted = $('order-select').value;
    if (!await mayLeave()) return drawMenu();
    await load(); // always the latest contents
    const found = orders.find((o) => o.id === wanted);
    if (!found) throw new Error('This order was deleted in another window.');
    await show(found);
  }));
  $('order-name').addEventListener('input', () => {
    draft = { ...draft, name: $('order-name').value };
    drawState();
  });
  $('add-line').addEventListener('click', () => {
    const quantity = $('add-quantity').valueAsNumber;
    if (!Number.isInteger(quantity) || quantity < 1) return say('order-status', 'Enter a whole quantity of at least 1.', 'bad');
    edit(state.addProduct(draft, $('add-product').value, quantity));
    $('add-quantity').value = 1;
  });
  $('add-quantity').addEventListener('keydown', (event) => {
    if (event.key !== 'Enter') return;
    event.preventDefault(); // Enter here adds the product; it must not start packing
    $('add-line').click();
  });
  $('order-name').addEventListener('keydown', (event) => { if (event.key === 'Enter') event.preventDefault(); });
  $('products').addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && event.target.tagName === 'INPUT') { event.preventDefault(); event.target.blur(); }
  });
  $('order-save').addEventListener('click', run(async () => {
    const newContents = saved?.sample || contentsChanged();
    const done = await save(true);
    if (newContents) await onSelect(done);
    else onEdit(false);
    say('order-status', `“${done.name}” was saved.`, 'ok');
  }));
  $('order-discard').addEventListener('click', run(async () => {
    await load();
    const latest = orders.find((o) => o.id === saved.id);
    if (!latest) throw new Error('This order was deleted in another window.');
    await show(latest);
  }));
  $('order-delete').addEventListener('click', run(async () => {
    const name = saved.name ?? labelOf(saved);
    if (!await ask(`Delete “${name}”? This cannot be undone. Shipments and loads you already saved stay.`, 'Delete order', 'Cancel')) return;
    await api.deleteOrder(saved.id);
    await load();
    await (orders.length ? show(state.grouped(orders)[0][1][0]) : showNew());
    say('order-status', `“${name}” was deleted.`, 'ok');
  }));
  $('order').addEventListener('submit', run(async () => {
    say('order-status', 'Packing…');
    const order = await save();
    const planId = await api.packOrder(order.id, (now) => say(
      'order-status', now === 'queued' ? 'Waiting for the packing engine…' : 'Packing…'), $('apart').checked);
    say('order-status', '');
    trackOrder(order.id);
    await onPacked(planId, order);
  }));
  // Another page or window may have changed the orders.
  async function refresh() {
    if (working || document.querySelector('dialog[open]')) return;
    try {
      if (!draft) return await load(); // no order is open yet
      const before = JSON.stringify([orders, products]);
      await load();
      if (working || JSON.stringify([orders, products]) === before) return;
      const latest = saved && orders.find((o) => o.id === saved.id);
      if (saved && !latest) {
        saved = null; // deleted elsewhere: what is on screen can still be saved as a new order
        draft = { ...draft, id: newId('order') };
        draw();
        await onSelect(null);
        return say('order-status', 'This order was deleted in another window. You can save it again.', 'bad');
      }
      if (latest && latest.version !== saved.version && !changed()) return await show(latest);
      drawMenu();
      drawLines();
    } catch { /* the next action reports a lost connection */ }
  }
  addEventListener('focus', refresh);
  addEventListener('pageshow', (event) => { if (event.persisted) refresh(); });
  addEventListener('beforeunload', (event) => { if (wouldLose()) event.preventDefault(); });

  try {
    await load();
  } catch (e) {
    place.classList.remove('loading'); // the caller writes the reason in it
    throw e;
  }

  return {
    // Shows the order with this id, else the last one used, else the first one.
    async open(id) {
      if (id === 'new') return await mayLeave() && showNew();
      if (id && id === saved?.id) return;
      const pick = [id, currentOrderId()].map((x) => orders.find((o) => o.id === x)).find(Boolean)
        ?? orders.find((o) => o.sample) ?? orders[0];
      await (pick ? show(pick) : showNew());
    },
    current: () => saved,
    products: () => products,
    refresh,
    hasUnsaved: wouldLose,
    mayLeave,
  };
}
