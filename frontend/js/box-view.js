// Draws a small box with blocks in 3D as a picture (SVG). It turns without the large 3D library, so that a page can have many.
import { faces, project, pulledApart, slices } from './box-math.js';
import { orderColor } from './order-colors.js';

const LETTER = 0.46; // height, in cubes
const PAD = 0.12;

function mix(color, white) {
  const to = white > 0 ? 255 : 0;
  return `#${[1, 3, 5].map((i) => Math.round(parseInt(color.slice(i, i + 2), 16) * (1 - Math.abs(white)) + to * Math.abs(white)).toString(16).padStart(2, '0')).join('')}`;
}
const SHADE = { z: 0.24, y: 0, x: -0.2 };

// blocks: Map of a block's number to [x, y, z, length, width, height]. marked: numbers that get a thick outline.
// room: blocks that the picture must have space for, if they are not all there yet. view: { yaw, lift }. walls: false for a block without a box around it.
export function paint(svg, { size, blocks, names, view: { yaw, lift }, marked = [], walls = true, room = [...blocks.values()] }) {
  const at = (p) => project(p, size, yaw).map((v) => v.toFixed(3));
  const area = (corners, look) => `<path d="M${corners.map((c) => at(c).join(' ')).join('L')}z" ${look}/>`;
  const lines = (pairs, look) => `<path d="${pairs.map(([a, b]) => `M${at(a).join(' ')}L${at(b).join(' ')}`).join('')}" ${look}/>`;
  const [l, w, h] = size;
  const numbers = [...blocks.keys()];
  const placed = pulledApart([...blocks.values()], lift);

  const round = Math.hypot(l, w) / 2;
  const high = Math.max(h, ...pulledApart(room, lift).map((b) => b[2] + b[5]));
  const top = -project([l / 2, w / 2, high], size, 0)[1];
  const deep = -project([l / 2, w / 2 - round, 0], size, 0)[1];
  svg.setAttribute('viewBox', [-round - PAD, -top + deep - PAD, 2 * (round + PAD), top - 2 * deep + 2 * PAD].map((v) => v.toFixed(3)).join(' '));

  let out = '';
  const whole = [0, 0, 0, l, w, h];
  if (walls) {
    const far = faces(whole, yaw + Math.PI).filter((f) => f.side !== 'z');
    out += far.map((f) => area(f.corners, 'class="wall"')).join('');
    out += area([[0, 0, 0], [l, 0, 0], [l, w, 0], [0, w, 0]], 'class="floor"');
    out += lines([...Array(l - 1)].map((_, i) => [[i + 1, 0, 0], [i + 1, w, 0]]).concat([...Array(w - 1)].map((_, i) => [[0, i + 1, 0], [l, i + 1, 0]])), 'class="lines"');
  }
  for (const s of slices(placed, size, yaw)) {
    const i = numbers[s.whole];
    let block = '';
    for (const { side, corners } of faces(s.block, yaw)) {
      if (side === 'z' && !s.last) continue;
      const color = mix(orderColor(i), SHADE[side]);
      block += area(corners, `fill="${color}" stroke="${color}" stroke-width=".015"`); // the line closes the gap to the next slice
      const [a, b, c, d] = corners;
      const edge = marked.includes(i) ? 'class="edge marked"' : 'class="edge"';
      block += lines(side === 'z' ? [[a, b], [b, c], [c, d], [d, a]] : [[a, d], [b, c], ...(s.first ? [[c, d]] : []), ...(s.last ? [[a, b]] : [])], edge);
      if (side === 'z' || s.letter) block += letter(names[i], corners, size, yaw);
    }
    out += `<g data-block="${i}">${block}</g>`;
  }
  if (walls) {
    const near = faces(whole, yaw);
    out += near.map((f) => area(f.corners, 'class="glass"')).join('');
  }
  svg.innerHTML = out;
}

// Lies on its side of the block, as if it was printed there.
function letter(name, corners, size, yaw) {
  const [a, b, c, d] = corners.map((p) => project(p, size, yaw));
  const long = (p, q) => Math.hypot(...p.map((v, n) => v - q[n]));
  const unit = (to, length) => [0, 1].map((n) => (to[n] - a[n]) / length);
  const [across, down] = [long(corners[0], corners[1]), long(corners[0], corners[3])];
  const matrix = [...unit(b, across), ...unit(d, down), (a[0] + c[0]) / 2, (a[1] + c[1]) / 2].map((v) => v.toFixed(4)).join(' ');
  const scale = Math.min(1, down / 0.8);
  return `<g transform="matrix(${matrix}) scale(${scale})"><rect x="-.34" y="-.34" width=".68" height=".68" rx=".16" class="tile-back"/><text font-size="${LETTER}">${name}</text></g>`;
}

export function picture(label) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('class', 'solid');
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', label);
  return svg;
}
