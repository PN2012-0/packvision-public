// The frame around every page: navigation, page title, the current order's progress and the guided demo.
import * as api from './api.js';
import { drawAccount } from './account.js';
import { STAGES, clampStage } from './demo-stages.js';
import { icon } from './icons.js';

// key: address, title, icon, one line on what the page is for
const PAGES = {
  dashboard: ['index.html', 'Home', 'dashboard', 'What to do next, and how your packing is going.'],
  orders: ['products.html#orders', 'Orders', 'orders', 'Choose what has to be packed and how many of each.'],
  packing: ['packing.html', 'Pack', 'box', 'Find the right box for an order and see where everything goes.'],
  transport: ['transport.html', 'Load vehicle', 'truck', 'Choose what to deliver and see where each box goes.'],
  products: ['products.html#products', 'Products', 'tag', 'First add everything you sell, with its size and weight.'],
  boxes: ['products.html#boxes', 'Boxes', 'boxes', 'Then add the boxes you have and how many are left.'],
  vehicles: ['products.html#vehicles', 'Vehicles', 'truck', 'Your vans, trucks and containers.'],
  analytics: ['analytics.html', 'Cost comparison', 'chart', 'See what better packing saves compared with simpler ways of packing.'],
  about: ['about.html', 'About us', 'people', 'Who made PackVision, and why.'],
  video: ['video.html', 'Watch the video', 'play', 'What PackVision is for and how to use it, in about two minutes.'],
  challenge: ['challenge.html', '1. Judge challenge', 'puzzle', 'Someone packed this box wrong. Guess how many blocks have to come out, and see the answer.'],
  research: ['research.html', '2. Research lab', 'chart', 'PackVision’s math, tested against simpler methods.'],
  shipping: ['shipping.html', '3. Total shipping cost', 'truck', 'Choose boxes and trips together, so that the total costs the least.'],
  scan: ['scan.html', 'Check a packed box', 'scan', 'Optional: compare a photo of the open box with the plan.'],
  guide: ['guide.html', 'Work instructions', 'orders', 'Follow the steps, one layer at a time.'],
};
const GROUPS = [['', ['dashboard']], ['Set up once', ['products', 'boxes', 'vehicles']], ['Every delivery', ['orders', 'packing', 'transport']],
  ['Results', ['analytics']], ['PackVision', ['video', 'about']]];
// A menu button under Home that opens a list of pages.
const DROP_DOWN = { under: 'dashboard', label: 'Explore the math', glyph: 'idea', pages: ['challenge', 'research', 'shipping'] };
const STAGE_LIST = [
  ['order', 'Order', 'orders', (j) => `products.html#${j.order_id}`],
  ['pack', 'Pack', 'packing', (j) => `packing.html${j.plan_id ? `#${j.plan_id}` : ''}`],
  ['transport', 'Load', 'transport', (j) => `transport.html${j.load_id ? `#${j.load_id}` : ''}`],
  ['ship', 'Ship', 'transport', (j) => `transport.html${j.load_id ? `#${j.load_id}` : ''}`],
];
const WORDS = { done: 'done', problem: 'needs attention', todo: 'to do', not_needed: 'not needed' };
// Products, boxes, vehicles and orders share one file; the address says which one is open.
const pageNow = () => (document.body.dataset.page !== 'products' ? document.body.dataset.page
  : ['products', 'boxes', 'vehicles'].find((p) => location.hash === `#${p}`) ?? 'orders');
const COOKIE = 'packvision_demo';
export const inDemo = document.cookie.split('; ').includes(`${COOKIE}=1`); // example data instead of the business's own
const { online } = api; // the public website, not the app on one computer
document.documentElement.classList.toggle('online', online);
const ORDER = inDemo ? 'packvision.demo-order' : 'packvision.order';
const DEMO = 'packvision.demo';

const make = (tag, className = '', text = '') => Object.assign(document.createElement(tag), { className, textContent: text });
const read = (key) => { try { return localStorage.getItem(key); } catch { return null; } };
const write = (key, value) => {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch { /* the pages work without it */ }
};

export const currentOrderId = () => read(ORDER);

// Follow another order on every page. null: a new order that is not saved yet.
export function trackOrder(id) {
  if (id) write(ORDER, id);
  return drawJourney(id);
}

export const refreshJourney = () => drawJourney(currentOrderId());

let latest = 0;
const listeners = [];
// Calls back with the order's progress now and after every change, or with null when there is no order.
export const onJourney = (listener) => { listeners.push(listener); };

async function drawJourney(id) {
  const request = ++latest;
  let found = null;
  if (id) found = await api.getJourney(id).catch(() => null);
  if (request !== latest) return;
  const host = document.getElementById('journey');
  host.replaceChildren(make('p', 'journey-order', found ? `${found.name ?? 'Order without a name'}, ${found.items} item${found.items === 1 ? '' : 's'}`
    : id === null ? 'New order' : 'No order chosen'));
  const list = make('ol');
  STAGE_LIST.forEach(([key, label, target, address], n) => {
    const state = found?.stages[key] ?? 'todo';
    const item = make('li', state);
    const link = make('a');
    link.href = found ? address(found) : PAGES[target][0];
    if (target === pageNow()) link.classList.add('here');
    const dot = make('span', 'dot', state === 'done' || state === 'problem' ? '' : String(n + 1));
    if (state === 'done') dot.append(icon('check'));
    if (state === 'problem') dot.textContent = '!';
    link.append(dot, make('span', '', label), make('span', 'hidden-text', `, ${WORDS[state]}`));
    link.title = `${label}: ${WORDS[state]}`;
    item.append(link);
    list.append(item);
  });
  host.append(list);
  listeners.forEach((f) => f(found));
}

function setDemo(on) {
  document.cookie = `${COOKIE}=${on ? 1 : 0}; path=/; SameSite=Lax${on ? '' : '; Max-Age=0'}`;
  write(DEMO, on ? '0' : null);
}

export function startDemo() {
  setDemo(true);
  location.href = STAGES[0].page;
}

function leaveDemo() {
  setDemo(false);
  location.href = 'index.html';
}

function drawDemo() {
  const host = document.getElementById('demo');
  host.hidden = !inDemo;
  if (!inDemo) return;
  const n = clampStage(Number(read(DEMO)));
  const stage = STAGES[n];
  const text = make('div', 'demo-text');
  const steps = make('p', '', stage.steps);
  if (!location.pathname.endsWith(stage.page.split('#')[0])) {
    const link = make('a', '', 'Open the page for this step');
    link.href = stage.page;
    steps.prepend(link, '. ');
  }
  text.append(make('strong', '', `Demo with example data, step ${n + 1} of ${STAGES.length}: ${stage.title}`), steps, ...(online ? [] : [make('p', 'say', `Say: ${stage.say}`)]));
  const go = (to) => {
    write(DEMO, String(to));
    if (location.pathname.endsWith(STAGES[to].page)) drawDemo();
    else location.href = STAGES[to].page;
  };
  const button = (label, action, className = '') => {
    const b = make('button', className, label);
    b.type = 'button';
    b.addEventListener('click', action);
    return b;
  };
  const row = make('div', 'row');
  if (n > 0) row.append(button('Back', () => go(n - 1)));
  if (n < STAGES.length - 1) row.append(button('Next', () => go(n + 1), 'primary'));
  row.append(button('Leave the demo', leaveDemo));
  host.replaceChildren(text, row);
}

function menuLink(key, page) {
  const [href, label, glyph] = PAGES[key];
  const link = make('a', '', label);
  link.href = href;
  link.prepend(icon(glyph));
  if (key === page) link.setAttribute('aria-current', 'page');
  return link;
}

function dropDown(page) {
  const { label, glyph, pages } = DROP_DOWN;
  const button = make('button', 'nav-more');
  button.type = 'button';
  button.append(icon(glyph), make('span', '', label), icon('down'));
  const list = make('div', 'nav-list');
  list.id = 'nav-list';
  list.append(...pages.map((key) => menuLink(key, page)));
  button.setAttribute('aria-controls', list.id);
  const open = (on) => {
    list.hidden = !on;
    button.setAttribute('aria-expanded', on);
  };
  open(pages.includes(page));
  button.addEventListener('click', () => open(list.hidden));
  return [button, list];
}

function draw() {
  const page = pageNow();
  const side = make('header', 'sidebar');
  const brand = make('a', 'brand', 'PackVision');
  brand.href = 'index.html';
  brand.prepend(icon('box'));
  const menu = make('button', 'menu', 'Menu');
  menu.type = 'button';
  const open = (on) => {
    side.classList.toggle('open', on);
    menu.setAttribute('aria-expanded', on);
    menu.textContent = on ? 'Close' : 'Menu';
  };
  open(false);
  menu.addEventListener('click', () => open(!side.classList.contains('open')));
  side.addEventListener('click', (event) => { if (event.target.closest('nav a')) open(false); });
  side.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape' || !side.classList.contains('open')) return;
    open(false);
    menu.focus();
  });
  const nav = make('nav');
  nav.setAttribute('aria-label', 'Main');
  for (const [group, keys] of GROUPS) {
    if (group) nav.append(make('p', '', group));
    for (const key of keys) {
      nav.append(menuLink(key, page));
      if (key === DROP_DOWN.under) nav.append(...dropDown(page));
    }
  }
  const demoButton = make('button', 'demo-button', inDemo ? 'Leave the demo' : 'Try the demo');
  demoButton.type = 'button';
  demoButton.addEventListener('click', inDemo ? leaveDemo : startDemo);
  const health = make('p', 'health', 'Connecting…');
  health.id = 'health';
  health.setAttribute('role', 'status');
  side.append(brand, menu, nav, demoButton, health);
  if (online) drawAccount(side);

  const bar = make('div', 'bar');
  const title = make('div', 'title');
  title.append(make('h1', '', document.body.dataset.title ?? PAGES[page][1]), make('p', '', document.body.dataset.purpose ?? PAGES[page][3]));
  const journey = make('div', 'journey');
  journey.append(...(document.querySelector('.journey')?.childNodes ?? [])); // until the new one is known, so that nothing jumps
  journey.id = 'journey';
  journey.hidden = !['orders', 'packing', 'transport', 'scan', 'guide'].includes(page);
  bar.append(title, journey);
  const demo = make('section', 'demo');
  demo.id = 'demo';
  demo.hidden = true;
  demo.setAttribute('aria-label', 'Guided demo');
  document.getElementById('shell').replaceChildren(side, bar, demo);
}

async function showHealth() {
  const place = document.getElementById('health');
  try {
    const h = await api.getHealth();
    place.textContent = h.online ? `Online · v${h.version}` : `Saved on this computer · v${h.version}`;
    place.title = h.online ? 'Only you see what you enter here.'
      : `Python ${h.python}, ${h.platform}. Everything runs on this computer.`;
    place.classList.add('good');
  } catch (e) {
    place.textContent = e.message;
    place.classList.add('lost');
  }
}

draw();
drawDemo();
showHealth();
if (document.body.dataset.page === 'products') {
  addEventListener('hashchange', () => { draw(); drawDemo(); showHealth(); refreshJourney(); });
}
if (!document.getElementById('order-editor')) refreshJourney(); // the order editor chooses the order itself
