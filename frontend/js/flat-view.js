// Draws a tray or a vehicle floor from above. Rectangles are [x, y, width, height] in squares; y counts from the top.
import { orderColor } from './order-colors.js';

const NS = 'http://www.w3.org/2000/svg';
const node = (tag, attributes, text = '') => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attributes)) e.setAttribute(k, v);
  e.textContent = text;
  return e;
};

// pieces: [{ name, rect, color (a number), from (the place it leaves, if it moves) }]
export function drawFlat({ width, height, pieces, label, grid = true }) {
  const unit = Math.max(width, height);
  const line = unit / 150;
  const pad = line * 1.5;
  const svg = node('svg', { viewBox: `${-pad} ${-pad} ${width + 2 * pad} ${height + 2 * pad}`, class: 'tray', role: 'img', 'aria-label': label });
  svg.append(node('rect', { x: 0, y: 0, width, height, class: 'floor', 'stroke-width': line * 1.5 }));
  if (grid) {
    const lines = [...Array(width - 1)].map((_, i) => `M${i + 1} 0V${height}`).concat([...Array(height - 1)].map((_, i) => `M0 ${i + 1}H${width}`));
    svg.append(node('path', { d: lines.join(''), class: 'lines', 'stroke-width': line / 1.5 }));
  }
  const gap = line;
  for (const { name, rect: [x, y, w, h], color } of pieces) {
    svg.append(node('rect', { x: x + gap / 2, y: y + gap / 2, width: w - gap, height: h - gap, rx: unit / 60, fill: orderColor(color) }));
  }
  for (const { rect, from } of pieces) {
    if (!from) continue;
    svg.append(node('rect', { x: from[0] + gap, y: from[1] + gap, width: from[2] - 2 * gap, height: from[3] - 2 * gap, rx: unit / 60, class: 'ghost',
      'stroke-width': line * 1.5, 'stroke-dasharray': `${line * 4} ${line * 3}` }));
    svg.append(...arrow(middle(from), middle(rect), letter(rect, unit) * 0.6, unit, line));
  }
  for (const { name, rect } of pieces) { // last, so that no arrow hides a letter
    const [x, y] = middle(rect);
    svg.append(node('text', { x, y, 'font-size': letter(rect, unit) }, name));
  }
  return svg;
}

const letter = ([, , w, h], unit) => Math.min(w, h, unit / 5) * 0.55;
const middle = ([x, y, w, h]) => [x + w / 2, y + h / 2];

// Stops a little before the middle of the new place, where the letter is.
function arrow([x1, y1], [toX, toY], before, unit, line) {
  const whole = Math.hypot(toX - x1, toY - y1);
  if (!whole) return []; // turned on the spot
  const [dx, dy] = [(toX - x1) / whole, (toY - y1) / whole];
  const long = Math.max(whole - before, whole / 2);
  const [x2, y2] = [x1 + dx * long, y1 + dy * long];
  const size = Math.min(unit / 22, long * 0.6);
  const back = [x2 - dx * size, y2 - dy * size];
  return [node('path', { d: `M${x1} ${y1}L${back}`, class: 'arrow', 'stroke-width': line * 2 }),
    node('path', { d: `M${x2} ${y2}L${back[0] - dy * size / 2} ${back[1] + dx * size / 2}L${back[0] + dy * size / 2} ${back[1] - dx * size / 2}z`, class: 'tip' })];
}

export function figure(caption, picture) {
  const f = document.createElement('figure');
  f.append(Object.assign(document.createElement('figcaption'), { textContent: caption }), picture);
  return f;
}

// The three pictures that explain one mistake: what is there, the plan, and the answer.
export function threeTrays({ width, height, names, loaded, plan, layout, moved, grid }) {
  const draw = (label, rects, from = () => undefined) => figure(label, drawFlat({ width, height, grid, label: `${label}: ${rects.map(([x, y], i) => `${names[i]} at column ${x + 1}, row ${y + 1}`).join('; ')}`,
    pieces: rects.map((rect, i) => ({ name: names[i], rect, color: i, from: from(i) })) }));
  return [draw('What is in the tray now', loaded), draw('The original plan', plan),
    draw(moved.length ? 'Fewest moves' : 'Nothing has to move', layout, (i) => (moved.includes(i) ? loaded[i] : undefined))];
}

export const listed = (words) => (words.length < 2 ? words.join('') : `${words.slice(0, -1).join(', ')} and ${words.at(-1)}`);
