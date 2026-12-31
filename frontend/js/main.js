// Packing page: the order editor beside the plan that the packing engine made from it.
import * as api from './api.js';
import { CARTON_KG, estimatedBox } from './boxes.js';
import { $, element, guard, reveal, say } from './common.js';
import { drawCounts, waiting } from './box-counts.js';
import { setupOrder } from './order.js';
import { createPlanView } from './plan.js';

const planView = createPlanView();

async function drawNeeded() {
  const [plans, boxes] = await Promise.all([api.getPlans(), api.getBoxes()]);
  const mine = waiting(plans);
  $('needed').hidden = !mine.length;
  if (mine.length) drawCounts($('needed-table'), mine);
  $('need-boxes').hidden = boxes.length > 0;
}

const NO_PLAN = 'This order is not packed yet. Press “Pack with my boxes”.';
const NEW_ORDER = 'Add products to the new order, then press “Pack with my boxes”.';
let editor = null;
let old = false; // the plan on screen was made before the order's last saved change

// The address remembers the plan, so a reload shows it again.
const remember = (planId) => history.replaceState(null, '', planId ? `#${encodeURIComponent(planId)}` : location.pathname);

// Shows the newest plan that matches the order's saved contents.
async function showPlanOf(order) {
  old = false;
  planView.setOutdated(false);
  if (!order) {
    remember(null);
    return planView.clear(NEW_ORDER);
  }
  const plan = (await api.getPlans()).find((p) => p.order_id === order.id && p.current);
  if (editor.current()?.id !== order.id) return; // another order was chosen meanwhile
  remember(plan?.id);
  if (plan) await planView.show(plan.id, plan);
  else planView.clear(NO_PLAN);
}

// Opens the plan named in the address with its order. Try #sample for the hand-written layout.
const openAddress = guard('order-status', async () => {
  const id = decodeURIComponent(location.hash.slice(1));
  if (!id) return editor.open();
  let plan;
  try {
    plan = await api.getPlan(id);
  } catch (e) {
    await editor.open();
    throw e;
  }
  const row = (await api.getPlans()).find((p) => p.id === id);
  if (editor.hasUnsaved() && !await editor.mayLeave()) return;
  await editor.open(plan.order_id);
  remember(id);
  await planView.show(id, row);
  old = Boolean(row && !row.current && row.order_id === editor.current()?.id);
  planView.setOutdated(old);
});

guard('order-status', async () => {
  editor = await setupOrder($('order-editor'), {
    onSelect: showPlanOf,
    onEdit: (changed) => planView.setOutdated(old || changed),
    onPacked: async (planId) => {
      remember(planId);
      await planView.show(planId);
      reveal(document.querySelector('.stage'));
      old = false;
      planView.setOutdated(false);
      await drawNeeded();
    },
  });
  await openAddress();
  await drawNeeded();
  addEventListener('hashchange', openAddress);
})();

let advice = null;

$('standard').addEventListener('click', guard('standard-status', async () => {
  const order = editor.current();
  if (!order || editor.hasUnsaved()) return say('standard-status', 'Save the order first.', 'bad');
  $('standard').disabled = true;
  say('standard-status', 'Comparing standard boxes…');
  try {
    advice = await api.recommend(order.id);
    if (editor.current()?.id !== order.id) return say('standard-status', '');
    remember(null);
    old = false;
    planView.setOutdated(false);
    await planView.show({
      id: 'standard', standard: true, order_id: null, method: 'sample', boxes: advice.packed, options: advice.options, shortage: [], notes: [advice.message],
      cost_cents: null, claim: null, verification: null, products: advice.products,
      box_types: advice.boxes.map((b) => ({ ...b, max_load_g: CARTON_KG * 1000 })),
    });
    reveal(document.querySelector('.stage'));
    say('standard-status', '');
  } finally {
    $('standard').disabled = false;
  }
}));

// Turns the recommended size into one of the business's own boxes.
$('own-it').addEventListener('click', () => {
  const box = element('dialog');
  box.innerHTML = `<form method="dialog"><h2>Add to my boxes</h2><p></p>
    <div class="grid"><label>How many you have<input name="stock" type="number" min="1" max="100000" step="1" required></label>
    <label>Price per box<input name="price" type="number" min="0" max="100000" step="0.01" required></label></div>
    <p class="quiet">Outside size and empty weight are estimated. You can change them under Boxes.</p><p id="own-status" role="status"></p>
    <div class="row"><button type="button">Cancel</button><button class="primary" type="submit">Add</button></div></form>`;
  box.querySelector('p').textContent = advice.chosen.name;
  const form = box.querySelector('form');
  form.elements.stock.value = advice.count;
  box.querySelector('[type=button]').addEventListener('click', () => box.close());
  box.addEventListener('close', () => box.remove());
  form.addEventListener('submit', guard('own-status', async (event) => {
    event.preventDefault();
    await api.addBox({
      id: `box_${crypto.randomUUID().slice(0, 8)}`, name: advice.chosen.name, inner_mm: advice.chosen.inner_mm, ...estimatedBox(advice.chosen.inner_mm),
      max_load_g: CARTON_KG * 1000, price_cents: Math.round(form.elements.price.valueAsNumber * 100), stock: form.elements.stock.valueAsNumber });
    box.close();
    await drawNeeded();
    say('standard-status', `${advice.chosen.name} is now one of your boxes. Press “Pack with my boxes”.`, 'ok');
  }));
  document.body.append(box);
  box.showModal();
});
