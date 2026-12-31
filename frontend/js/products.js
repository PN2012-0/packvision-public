// Products and Orders page: every order, product, box and vehicle can be created, changed and deleted here.
import * as api from './api.js';
import { $, element, guard, money, reveal, say } from './common.js';
import { setupOrder } from './order.js';
import { addProductFields, handling, productFromForm, productToForm } from './product-form.js';
import { CARTON_KG, estimatedBox } from './boxes.js';
import { describe, grouped, total } from './order-state.js';
import { setupRecords } from './records.js';
import { SHAPES } from './shape-names.js';
import { setupTabs, showTab } from './tabs.js';

const COLORS = ['#e0564f', '#1fa0a8', '#e8a321', '#7ea13a', '#c45fa0', '#4f6fd6', '#f07f3c', '#8a5fc7', '#3f9b63', '#9a6b4a', '#6fb7e6', '#d98cb3'];
const newId = (prefix) => `${prefix}_${crypto.randomUUID().slice(0, 8)}`;
const size = (mm) => mm.join(' × ');
let editor = null;
let orders = [];
let drawn = 0;

async function orderStates() {
  const plans = await api.getPlans();
  return (order) => {
    const mine = plans.filter((p) => p.order_id === order.id);
    const now = mine.find((p) => p.current);
    if (now) return now.valid ? ['Packed', 'ok'] : ['Cannot be packed', 'bad'];
    return mine.length ? ['Changed since packing', 'unsure'] : ['Not packed', ''];
  };
}

async function drawOrders() {
  const request = ++drawn;
  const [stateOf, products] = await Promise.all([orderStates(), api.getProducts()]);
  if (request !== drawn) return;
  const chosen = editor?.current()?.id;
  if (!orders.length) return $('order-list').replaceChildren(element('p', 'No orders yet. Press “New order” to start.', 'empty'));
  $('order-list').replaceChildren(...grouped(orders).flatMap(([label, list]) => [element('h3', label), ...list.map((o) => {
    const button = element('button', '', 'order-row');
    button.type = 'button';
    button.dataset.order = o.id;
    button.setAttribute('aria-pressed', o.id === chosen);
    const [state, tone] = stateOf(o);
    button.append(element('strong', o.name ?? 'No name yet'), element('span', state, `state ${tone}`),
      element('small', `${total(o.lines)} items: ${describe(o.lines, products)}`));
    button.addEventListener('click', guard('order-status', async () => {
      if (o.id !== editor.current()?.id && await editor.mayLeave()) await editor.open(o.id);
      reveal($('order-editor'));
    }));
    return button;
  })]));
}

async function openAddress() {
  const id = decodeURIComponent(location.hash.slice(1));
  const panel = ['products', 'boxes', 'vehicles'].includes(id) ? id : 'orders';
  showTab(`${panel}-panel`);
  if (id === 'new') {
    await editor.open('new');
    return $('order-name').focus();
  }
  if (panel === 'orders') await editor.open(orders.some((o) => o.id === id) ? id : undefined);
}

setupTabs();
addProductFields($('product-form').querySelector('.product-fields'));
$('new-order').addEventListener('click', () => $('order-new').click()); // it moves to the name field
guard('order-status', async () => {
  editor = await setupOrder($('order-editor'), {
    onList: (list) => { orders = list; drawOrders().catch((e) => say('order-status', e.message, 'bad')); },
    onSelect: drawOrders,
    onEdit: () => {},
    onPacked: (planId) => { location.href = `packing.html#${planId}`; },
  });
  await openAddress();
  addEventListener('hashchange', openAddress);
})();

const products = setupRecords({
  prefix: 'product', word: 'product',
  columns: [['Name', (p) => p.name, true], ['Code', (p) => p.code || '–', true], ['Looks like', (p) => SHAPES.find(([id]) => id === p.shape)[1], true], ['Size, mm', (p) => size(p.size_mm), true], ['Weight, g', (p) => p.weight_g],
    ['Handling', (p) => handling(p) || '–', true]],
  toForm: productToForm,
  fromForm: (f, old) => ({ id: old?.id ?? newId('product'), ...productFromForm(f) }),
  list: async () => {
    const found = await api.getProducts();
    found.sort((a, b) => a.name.localeCompare(b.name));
    $('product-form').elements.color.defaultValue = COLORS[found.length % COLORS.length];
    return found;
  },
  add: api.addProduct, save: api.saveProduct, remove: api.deleteProduct, onChange: () => editor?.refresh(),
});
guard('product-status', products.refresh)();

const boxes = setupRecords({
  prefix: 'box', word: 'box',
  columns: [['Name', (b) => b.name, true], ['Inside, mm', (b) => size(b.inner_mm), true], ['In stock', (b) => b.stock], ['Price', (b) => money(b.price_cents)],
    ['Holds, kg', (b) => b.max_load_g / 1000]],
  toForm: (b) => ({ standard: '', name: b.name, code: b.code, il: b.inner_mm[0], iw: b.inner_mm[1], ih: b.inner_mm[2], ol: b.outer_mm[0], ow: b.outer_mm[1], oh: b.outer_mm[2],
    tare: b.tare_g, load: b.max_load_g / 1000, price: money(b.price_cents), stock: b.stock, top_kg: b.max_on_top_g === null ? '' : b.max_on_top_g / 1000 }),
  fromForm: (f, old) => ({
    id: old?.id ?? newId('box'), name: f.name.value.trim(), code: f.code.value.trim(), inner_mm: ['il', 'iw', 'ih'].map((n) => f[n].valueAsNumber),
    outer_mm: ['ol', 'ow', 'oh'].map((n) => f[n].valueAsNumber), tare_g: f.tare.valueAsNumber,
    max_load_g: Math.round(f.load.valueAsNumber * 1000), price_cents: Math.round(f.price.valueAsNumber * 100), stock: f.stock.valueAsNumber,
    max_on_top_g: f.top_kg.value === '' ? null : Math.round(f.top_kg.valueAsNumber * 1000) }),
  list: api.getBoxes, add: api.addBox, save: api.saveBox, remove: api.deleteBox, onChange: () => editor?.refresh(),
});
guard('box-status', async () => {
  await boxes.refresh();
  const standard = await api.getStandardBoxes();
  const f = $('box-form').elements;
  f.standard.replaceChildren(new Option('Own size', ''), ...standard.map((s) => new Option(`${s.name} (${size(s.inner_mm)} mm)`, s.id)));
  // Outside size and empty weight follow the inside size until someone changes them.
  const estimate = () => {
    const inside = ['il', 'iw', 'ih'].map((n) => f[n].valueAsNumber);
    if (inside.some((v) => !(v > 0))) return;
    const box = estimatedBox(inside);
    ['ol', 'ow', 'oh'].forEach((n, i) => { f[n].value = box.outer_mm[i]; });
    f.tare.value = box.tare_g;
  };
  for (const n of ['il', 'iw', 'ih']) f[n].addEventListener('input', estimate);
  f.standard.addEventListener('change', () => {
    const s = standard.find((x) => x.id === f.standard.value);
    if (!s) return;
    f.name.value = s.name;
    ['il', 'iw', 'ih'].forEach((n, i) => { f[n].value = s.inner_mm[i]; });
    f.load.value = CARTON_KG;
    estimate();
  });
})();

// Smallest inside sizes and highest payloads that DHL Global Forwarding lists. A real container's plate decides.
const CONTAINERS = [
  { name: '20 ft container', inner: [5867, 2330, 2350], kg: 28230 },
  { name: '40 ft high cube container', inner: [11998, 2330, 2655], kg: 26330 },
];
const vehicles = setupRecords({
  prefix: 'vehicle', word: 'vehicle',
  columns: [['Name', (v) => v.name, true], ['Number', (v) => v.code || '–', true], ['Inside, mm', (v) => size(v.inner_mm), true], ['Carries, kg', (v) => v.max_load_g / 1000],
    ['Rules', (v) => [!v.stacking && 'no stacking', v.max_height_mm && `up to ${v.max_height_mm} mm high`].filter(Boolean).join(', ') || '–', true]],
  toForm: (v) => ({ template: '', name: v.name, code: v.code, l: v.inner_mm[0], w: v.inner_mm[1], h: v.inner_mm[2], kg: v.max_load_g / 1000,
    fixed: money(v.fixed_cents), per_km: money(v.cents_per_km), max_height: v.max_height_mm ?? '', stacking: v.stacking }),
  fromForm: (f, old) => ({
    id: old?.id ?? newId('vehicle'), name: f.name.value.trim(), code: f.code.value.trim(), inner_mm: ['l', 'w', 'h'].map((n) => f[n].valueAsNumber),
    max_load_g: Math.round(f.kg.valueAsNumber * 1000), fixed_cents: Math.round(f.fixed.valueAsNumber * 100), cents_per_km: Math.round(f.per_km.valueAsNumber * 100),
    max_height_mm: f.max_height.value === '' ? null : f.max_height.valueAsNumber, stacking: f.stacking.checked }),
  list: api.getVehicles, add: api.addVehicle, save: api.saveVehicle, remove: api.deleteVehicle,
});
guard('vehicle-status', async () => {
  await vehicles.refresh();
  const f = $('vehicle-form').elements;
  f.template.replaceChildren(new Option('Own vehicle', ''), ...CONTAINERS.map((c, i) => new Option(c.name, i)));
  f.template.addEventListener('change', () => {
    const c = CONTAINERS[f.template.value];
    if (!c) return;
    f.name.value = c.name;
    ['l', 'w', 'h'].forEach((n, i) => { f[n].value = c.inner[i]; });
    f.kg.value = c.kg;
    say('vehicle-status', 'Typical values. Check them against the plate on your container.');
  });
})();
