// Turns research cases into the figures on the page. No page code, so that it can be tested with Node.
export const METHODS = ['empty', 'follow_plan', 'keep_or_undo', 'one_by_one', 'packvision', 'exact'];

// 95% confidence interval for a share (Wilson's method). It stays between 0 and 1, also with few cases.
export function interval(count, n) {
  const z = 1.96;
  const p = count / n;
  const d = 1 + z * z / n;
  const mid = (p + z * z / (2 * n)) / d;
  const half = z * Math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d;
  return [Math.max(0, mid - half), Math.min(1, mid + half)];
}

// One row for each fullness. Cases where time ran out are counted but not averaged.
export function summarise(cases) {
  return [...new Set(cases.map((c) => c.full))].sort((a, b) => a - b).map((full) => {
    const all = cases.filter((c) => c.full === full);
    const done = all.filter((c) => !c.timeout);
    const n = done.length;
    const row = { full, n, timeouts: all.length - n };
    if (!n) return row;
    row.stay = done.filter((c) => c.packvision === 0).length;
    row.interval = interval(row.stay, n);
    for (const m of METHODS) row[m] = done.reduce((sum, c) => sum + c[m], 0) / n;
    row.ties = done.filter((c) => c.one_by_one === c.packvision).length;
    row.simple_better = done.filter((c) => c.one_by_one < c.packvision).length;
    row.not_fewest = done.filter((c) => c.packvision !== c.exact).length;
    return row;
  });
}

// Mixes the kinds of mistake evenly: 1, 2 or 3 wrong items, at random places or pushed against something.
export function schedule(seed, perFullness, levels) {
  const jobs = [];
  for (let k = 0; k < perFullness; k += 1) {
    for (const full of levels) jobs.push({ seed, full, wrong: (k % 3) + 1, kind: k % 6 < 3 ? 'random' : 'snug', n: Math.floor(k / 6) });
  }
  return jobs;
}

export function toCsv(cases) {
  const columns = ['id', 'full', 'wrong', 'kind', 'timeout', ...METHODS, 'proven', 'valid', 'distance', 'app_ms', 'exact_ms', 'plan', 'loaded', 'layout'];
  const cell = (v) => (v === undefined || v === null ? '' : Array.isArray(v) ? v.flat().join(' ') : String(v));
  return [columns.join(','), ...cases.map((c) => columns.map((k) => cell(c[k])).join(','))].join('\n').concat('\n');
}
