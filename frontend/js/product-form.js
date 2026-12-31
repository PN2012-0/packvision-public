// The fields of a product on the Products page.
import { element } from './common.js';
import { measureProduct } from './measure.js';
import { SHAPES } from './shape-names.js';
import { createViewer } from './viewer.js';

const MARKUP = `
  <label class="two">Product name<input name="name" required maxlength="120"></label>
  <label>Product code<input name="code" maxlength="60" placeholder="Optional"></label>
  <div class="all"><button type="button" class="measure-open">Measure from photos</button> <span class="quiet">or type the size:</span></div>
  <label>Length, mm<input name="l" type="number" min="1" max="100000" step="1" required></label>
  <label>Width, mm<input name="w" type="number" min="1" max="100000" step="1" required></label>
  <label>Height, mm<input name="h" type="number" min="1" max="100000" step="1" required></label>
  <label>Weight, g<input name="weight" type="number" min="1" max="1000000" step="1" required></label>
  <label class="two">How may it be turned?<select name="turn">
    <option value="any">Any way</option><option value="upright">Must stay upright</option><option value="fixed">Not at all</option></select></label>
  <label>Colour in pictures<input name="color" type="color"></label>
  <label class="all">What does it look like?<select name="shape"></select></label>
  <div class="all preview" hidden></div>
  <label class="check all"><input name="fragile" type="checkbox">Fragile</label>
  <p class="quiet all">A fragile product gets its own box when possible, and only light things are put on top of it.</p>`;

export const handling = (p) => [
  !p.allow_rotation ? 'do not turn' : p.keep_upright && 'keep upright',
  p.fragile && 'fragile',
].filter(Boolean).join(', ');

export function addProductFields(place) {
  const box = element('div', '', 'fields');
  box.innerHTML = MARKUP;
  place.replaceWith(box);
  const field = (name) => box.querySelector(`[name=${name}]`);
  field('shape').append(...SHAPES.map(([id, label]) => new Option(label, id)));
  const preview = box.querySelector('.preview');
  let viewer = null;
  const draw = () => {
    const size = ['l', 'w', 'h'].map((n) => field(n).valueAsNumber);
    preview.hidden = size.some((s) => !(s > 0));
    if (preview.hidden) return;
    try {
      viewer ??= createViewer(preview);
      viewer.show(size, [{ item_id: 'x', position_mm: [0, 0, 0], size_mm: size, orientation: 'lwh', step: 1 }],
        () => field('color').value, { shapeOf: () => field('shape').value });
    } catch { preview.hidden = true; } // no 3D on this computer: the form works without the picture
  };
  const later = () => setTimeout(draw); // after the fields were filled in
  const form = box.closest('form');
  form.addEventListener('input', draw);
  form.addEventListener('change', draw);
  form.addEventListener('reset', later);
  box.querySelector('.measure-open').addEventListener('click', async () => {
    const found = await measureProduct();
    for (const [name, value] of Object.entries(found ?? {})) field(name).value = value;
    draw();
  });
}

export const productToForm = (p) => ({
  name: p.name, code: p.code, l: p.size_mm[0], w: p.size_mm[1], h: p.size_mm[2], weight: p.weight_g,
  turn: !p.allow_rotation ? 'fixed' : p.keep_upright ? 'upright' : 'any',
  fragile: p.fragile, shape: p.shape, color: p.color,
});

export const productFromForm = (f) => ({
  name: f.name.value.trim(), code: f.code.value.trim(), size_mm: ['l', 'w', 'h'].map((n) => f[n].valueAsNumber), weight_g: f.weight.valueAsNumber,
  keep_upright: f.turn.value !== 'any', allow_rotation: f.turn.value !== 'fixed', fragile: f.fragile.checked,
  shape: f.shape.value, color: f.color.value,
});
