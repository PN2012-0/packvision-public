// One colour per order, for the boxes in a vehicle.
const COLORS = ['#2f55d4', '#f47230', '#00a886', '#f2b600', '#ee7fac', '#008a17', '#8d5be8', '#ec4647'];

// After eight orders the colours come back in a darker shade, then a lighter one.
export function orderColor(n) {
  const base = COLORS[n % COLORS.length];
  const round = Math.floor(n / COLORS.length) % 3;
  if (!round) return base;
  const to = round === 1 ? 0 : 255;
  return `#${[1, 3, 5].map((i) => Math.round(parseInt(base.slice(i, i + 2), 16) * 0.6 + to * 0.4).toString(16).padStart(2, '0')).join('')}`;
}

// Boxes of one order. Boxes that were entered without an order name share one colour.
export const orderOf = (u) => u.plan_id ?? `order ${u.order_name.trim().toLowerCase()}`;
