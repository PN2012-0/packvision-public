// Measures a product from two photos with a printed card. The person can move the corners and always has the last word.
import * as api from './api.js';
import { element } from './common.js';

const TONE = { good: 'ok', rough: 'unsure', insufficient: 'bad' };
const NAME = { good: 'Good', rough: 'Rough', insufficient: 'Not reliable' };

// One photo: shows it, draws the outline and measures again whenever a corner is moved.
function shot(title, help, describe, onResult) {
  const place = element('section');
  const input = Object.assign(document.createElement('input'), { type: 'file', accept: 'image/*' });
  const pick = element('label', 'Choose or take a photo', 'button');
  pick.append(input);
  const canvas = element('canvas');
  canvas.hidden = true;
  const status = element('p');
  status.setAttribute('role', 'status');
  place.append(element('h3', title), element('p', help, 'quiet'), pick, canvas, status);
  let photo = null;
  let picture = null;
  let corners = null;
  let held = -1;
  let asked = 0;

  function draw() {
    const c = canvas.getContext('2d');
    c.drawImage(picture, 0, 0, canvas.width, canvas.height);
    const k = canvas.width / picture.width;
    c.strokeStyle = '#d6006c';
    c.fillStyle = 'rgb(214 0 108 / .75)';
    c.lineWidth = 2;
    c.beginPath();
    corners.forEach(([x, y], i) => c[i ? 'lineTo' : 'moveTo'](x * k, y * k));
    c.closePath();
    c.stroke();
    corners.forEach(([x, y]) => { c.beginPath(); c.arc(x * k, y * k, 7, 0, 7); c.fill(); });
  }

  async function read(marked) {
    const request = ++asked;
    status.textContent = 'Measuring…';
    status.className = '';
    onResult(null);
    try {
      const r = await api.measurePhoto(photo, marked);
      if (request !== asked) return;
      const [w, h] = [picture.width, picture.height];
      corners = r.corners_px ?? [[w * 0.25, h * 0.25], [w * 0.75, h * 0.25], [w * 0.75, h * 0.75], [w * 0.25, h * 0.75]];
      draw();
      status.textContent = `${r.sides_mm ? `${NAME[r.confidence]}: ${describe(r)}. ` : ''}${r.message}${r.sides_mm ? ' Drag a pink corner if the outline is wrong.' : ''}`;
      status.className = TONE[r.confidence];
      if (r.confidence !== 'insufficient') onResult(r);
    } catch (e) {
      if (request !== asked) return;
      status.textContent = e.message;
      status.className = 'bad';
    }
  }

  input.addEventListener('change', async () => {
    const [file] = input.files;
    input.value = '';
    if (!file) return;
    try {
      picture = await createImageBitmap(file);
    } catch {
      status.textContent = 'This file is not a photo the browser can open. Use JPEG or PNG.';
      status.className = 'bad';
      return;
    }
    // Send the picture as it is shown, so the corners match on both sides.
    const copy = document.createElement('canvas');
    const k = Math.min(1, 2600 / Math.max(picture.width, picture.height));
    [copy.width, copy.height] = [Math.round(picture.width * k), Math.round(picture.height * k)];
    copy.getContext('2d').drawImage(picture, 0, 0, copy.width, copy.height);
    photo = await new Promise((resolve) => { copy.toBlob(resolve, 'image/jpeg', 0.95); });
    picture = copy;
    canvas.width = 640;
    canvas.height = Math.round((640 * copy.height) / copy.width);
    canvas.hidden = false;
    corners = [];
    draw();
    await read(null);
  });
  const where = (e) => {
    const area = canvas.getBoundingClientRect();
    return [((e.clientX - area.left) / area.width) * picture.width, ((e.clientY - area.top) / area.height) * picture.height];
  };
  canvas.addEventListener('pointerdown', (e) => {
    if (corners?.length !== 4) return;
    const at = where(e);
    const far = corners.map(([x, y]) => Math.hypot(x - at[0], y - at[1]));
    held = far.indexOf(Math.min(...far));
    canvas.setPointerCapture(e.pointerId);
  });
  canvas.addEventListener('pointermove', (e) => { if (held >= 0) { corners[held] = where(e); draw(); } });
  canvas.addEventListener('pointerup', () => { if (held >= 0) { held = -1; read(corners); } });
  return place;
}

// Resolves with { l, w, h } in whole millimetres, rounded up by the possible error, or null.
export function measureProduct() {
  const box = element('dialog', '', 'measure');
  const found = {};
  const use = element('button', 'Use these sizes', 'primary');
  const cancel = element('button', 'Cancel');
  use.type = cancel.type = 'button';
  const total = element('p');
  const update = () => {
    use.disabled = !Object.keys(found).length;
    total.textContent = use.disabled ? '' : `Will be filled in: ${[['l', 'length'], ['w', 'width'], ['h', 'height']].filter(([k]) => found[k])
      .map(([k, n]) => `${n} ${found[k]} mm`).join(', ')}. The possible error is added, so the product will really fit. You can still change every number.`;
  };
  const up = (mm, error) => Math.ceil(mm + error);
  const size = (r, i) => `${Math.round(r.sides_mm[i])} mm, give or take ${Math.ceil(r.error_mm[i])}`;
  const intro = element('p', 'Put a printed measuring card flat on the side you photograph. Without a card of known size, no photo can show how large something is. ');
  const link = element('a', 'Print the measuring cards');
  Object.assign(link, { href: '/api/vision/measuring-cards', target: '_blank', rel: 'noopener' });
  intro.append(link);
  const shots = element('div', '', 'shots');
  shots.append(
    shot('1. From above', 'Shows length and width. Hold the camera straight above the product.', (r) => `${size(r, 0)}, by ${size(r, 1)}`, (r) => {
      delete found.l; delete found.w;
      if (r) {
        const both = r.sides_mm.map((s, i) => up(s, r.error_mm[i])).sort((a, b) => b - a);
        [found.l, found.w] = both;
      }
      update();
    }),
    shot('2. From the side', 'Shows the height. Tape the card to that side and hold the camera upright.', (r) => `height ${size(r, 1)}`, (r) => {
      delete found.h;
      if (r) found.h = up(r.sides_mm[1], r.error_mm[1]);
      update();
    }));
  const row = element('div', '', 'row');
  row.append(cancel, use);
  box.append(element('h2', 'Measure from photos'), intro, shots,
    element('p', 'Works for products with flat, rectangular sides. Weigh the product separately.', 'quiet'), total, row);
  document.body.append(box);
  update();
  return new Promise((resolve) => {
    cancel.addEventListener('click', () => box.close());
    use.addEventListener('click', () => box.close('use'));
    box.addEventListener('close', () => { box.remove(); resolve(box.returnValue === 'use' ? found : null); });
    box.showModal();
  });
}
