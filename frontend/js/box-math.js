// Where the corners of blocks appear on the screen, which block is in front, and where a block may be put. No page code.
// Blocks are [x, y, z, length, width, height] in cubes, with z up. A view is { yaw (radians), lift (cubes between layers) }.
const PITCH = 0.6; // how far the eye looks down
const [ACROSS, UP] = [Math.sin(PITCH), Math.cos(PITCH)];

// Screen place of a point, with y downwards, for a box that turns around its middle.
export function project([x, y, z], size, yaw) {
  const [a, b] = [x - size[0] / 2, y - size[1] / 2];
  return [a * Math.cos(yaw) - b * Math.sin(yaw), -(a * Math.sin(yaw) + b * Math.cos(yaw)) * ACROSS - z * UP];
}

// How far something moved over the floor, for a movement on the screen.
export function overFloor([right, down], yaw) {
  const away = -down / ACROSS;
  return [right * Math.cos(yaw) + away * Math.sin(yaw), away * Math.cos(yaw) - right * Math.sin(yaw)];
}

// The sides that can be seen: the top, and one or two walls. Each has four corners, starting at the top left of its letter.
export function faces([x, y, z, a, b, c], yaw) {
  const [sin, cos] = [Math.sin(yaw), Math.cos(yaw)];
  const seen = [];
  if (cos > 1e-6) seen.push({ side: 'y', corners: [[x, y, z + c], [x + a, y, z + c], [x + a, y, z], [x, y, z]] });
  if (cos < -1e-6) seen.push({ side: 'y', corners: [[x + a, y + b, z + c], [x, y + b, z + c], [x, y + b, z], [x + a, y + b, z]] });
  if (sin > 1e-6) seen.push({ side: 'x', corners: [[x, y + b, z + c], [x, y, z + c], [x, y, z], [x, y + b, z]] });
  if (sin < -1e-6) seen.push({ side: 'x', corners: [[x + a, y, z + c], [x + a, y + b, z + c], [x + a, y + b, z], [x + a, y, z]] });
  const top = [[x, y + b, z + c], [x + a, y + b, z + c], [x + a, y, z + c], [x, y, z + c]];
  const turn = ((Math.round(yaw / (Math.PI / 2)) % 4) + 4) % 4; // so that the letter on top is never upside down
  seen.push({ side: 'z', corners: [...top.slice(turn), ...top.slice(0, turn)] });
  return seen;
}

// Is a on the far side of a gap between a and b, on the same height?
function behind(a, b, yaw) {
  return [[0, Math.sin(yaw)], [1, Math.cos(yaw)]].some(([axis, away]) => (away > 1e-6 && b[axis] + b[axis + 3] <= a[axis])
    || (away < -1e-6 && a[axis] + a[axis + 3] <= b[axis]));
}

// Do the pictures of two blocks overlap? Only then does it matter which is drawn first.
function meet(a, b, size, yaw) {
  const points = [a, b].map(([x, y, z, l, w, h]) => [0, 1, 2, 3, 4, 5, 6, 7].map((n) => project([x + (n & 1 ? l : 0), y + (n & 2 ? w : 0), z + (n & 4 ? h : 0)], size, yaw)));
  const edges = [[1, 0, 0], [0, 1, 0], [0, 0, 1]].map((e) => {
    const [p, q] = [project(e, size, yaw), project([0, 0, 0], size, yaw)];
    return [q[1] - p[1], p[0] - q[0]]; // at right angles to the edge
  });
  return edges.every(([nx, ny]) => {
    const [p, q] = points.map((all) => all.map(([x, y]) => x * nx + y * ny));
    return Math.min(...p) < Math.max(...q) - 1e-6 && Math.min(...q) < Math.max(...p) - 1e-6;
  });
}

// The blocks cut into slices, from back to front. Whole blocks have no such order: three of them can hide each other in a circle.
// `whole` is the block's number. Its letter goes on the tallest slice.
export function slices(blocks, size, yaw) {
  const heights = [...new Set(blocks.flatMap((b) => [b[2], b[2] + b[5]]))].sort((a, b) => a - b);
  const order = [];
  heights.slice(1).forEach((top, n) => {
    const z = heights[n];
    const left = blocks.map((b, whole) => ({ whole, block: [b[0], b[1], z, b[3], b[4], top - z], first: b[2] === z, last: b[2] + b[5] === top }))
      .filter(({ whole }) => blocks[whole][2] <= z && blocks[whole][2] + blocks[whole][5] >= top);
    while (left.length) {
      const next = left.findIndex((s) => left.every((o) => o === s || !behind(o.block, s.block, yaw) || !meet(o.block, s.block, size, yaw)));
      order.push(...left.splice(Math.max(0, next), 1));
    }
  });
  const tallest = new Map();
  for (const s of order) if (!(s.block[5] < tallest.get(s.whole)?.block[5])) tallest.set(s.whole, s);
  return order.map((s) => ({ ...s, letter: tallest.get(s.whole) === s }));
}

// Blocks with space between the layers, so that the lower ones can be seen.
export const pulledApart = (blocks, lift) => blocks.map(([x, y, z, ...rest]) => [x, y, z * (1 + lift), ...rest]);

const overlap = (a, b) => [0, 1, 2].every((n) => a[n] < b[n] + b[n + 3] && b[n] < a[n] + a[n + 3]);

// May block `i` lie at x, y on the floor, this way round?
export function free(blocks, i, [x, y], size, way = blocks[i].slice(3)) {
  const wanted = [x, y, 0, ...way];
  return x >= 0 && y >= 0 && x + wanted[3] <= size[0] && y + wanted[4] <= size[1] && !blocks.some((b, j) => j !== i && overlap(b, wanted));
}

// The next free place of block `i` in a direction on the screen ('ArrowLeft', …), or null.
export function nextPlace(blocks, i, key, size, yaw) {
  const [right, down] = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[key];
  const [dx, dy] = overFloor([right, down * ACROSS], yaw);
  const step = Math.abs(dx) > Math.abs(dy) ? [Math.sign(dx), 0] : [0, Math.sign(dy)];
  for (let n = 1; n < Math.max(size[0], size[1]); n += 1) {
    const place = [blocks[i][0] + n * step[0], blocks[i][1] + n * step[1]];
    if (free(blocks, i, place, size)) return place;
  }
  return null;
}

// The size of a block after rotating it on the floor ('flat') or tipping it onto another side ('over'). Together they reach all six ways.
export function rotated([a, b, c], how) {
  if (how === 'flat') return [b, a, c];
  return a === c ? [a, c, b] : [c, b, a];
}

// The block rotated, at the nearest place where it fits, or null.
export function rotate(blocks, i, how, size) {
  const [x, y] = blocks[i];
  const way = rotated(blocks[i].slice(3), how);
  const places = Array.from({ length: size[0] * size[1] }, (_, n) => [n % size[0], Math.floor(n / size[0])])
    .filter((p) => way[2] <= size[2] && free(blocks, i, p, size, way))
    .sort((p, q) => Math.hypot(p[0] - x, p[1] - y) - Math.hypot(q[0] - x, q[1] - y));
  return places.length ? [...places[0], 0, ...way] : null;
}

// What to do by hand: lift out from the top, then put in from the bottom up. Each step has the blocks that are in the box after it.
export function steps({ loaded, layout, moved }) {
  const inBox = new Map(loaded.map((b, i) => [i, b]));
  const list = [{ text: '', blocks: new Map(inBox) }];
  for (const i of moved) {
    inBox.delete(i);
    list.push({ out: i, blocks: new Map(inBox) });
  }
  const going = layout.map((_, i) => i).filter((i) => !inBox.has(i)).sort((i, j) => layout[i][2] - layout[j][2] || i - j);
  for (const i of going) {
    inBox.set(i, layout[i]);
    list.push({ in: i, blocks: new Map(inBox) });
  }
  return list;
}
