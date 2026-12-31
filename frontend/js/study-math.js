// Averages by order size for the analytics charts. No page code, so it can be tested alone.
export const METHODS = ['one_per_box', 'first_fit', 'packvision'];

const mean = (values) => values.reduce((a, b) => a + b, 0) / values.length;
function median(values) {
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

// Only cases that every method completed, so the averages compare the same orders.
export const completed = (cases) => cases.filter((c) => c.results.length === METHODS.length && c.results.every((r) => r.ok));

export function bySize(cases) {
  const usable = completed(cases);
  const sizes = [...new Set(usable.map((c) => c.items))].sort((a, b) => a - b);
  return sizes.map((items) => {
    const group = usable.filter((c) => c.items === items);
    const methods = Object.fromEntries(METHODS.map((m) => {
      const results = group.map((c) => c.results.find((r) => r.method === m));
      return [m, {
        boxes: mean(results.map((r) => r.boxes)),
        boxes_cents: mean(results.map((r) => r.costs.boxes_cents)),
        total_cents: mean(results.map((r) => r.costs.total_cents)),
        space_used: mean(results.map((r) => r.space_used)),
        pack_ms: median(results.map((r) => r.pack_ms)),
      }];
    }));
    return { items, cases: group.length, methods };
  });
}

export function costParts(cases, method) {
  const keys = ['boxes_cents', 'filler_cents', 'handling_cents', 'vehicle_fixed_cents', 'distance_cents'];
  const costs = completed(cases).map((c) => c.results.find((r) => r.method === method).costs);
  return Object.fromEntries(keys.map((k) => [k, costs.reduce((sum, c) => sum + c[k], 0)]));
}
