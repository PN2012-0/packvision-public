// Adds the price of the trips to each combination of boxes. No page code, so that it can be tested with Node.
// A combination: { choice, cartons_cents, trips }, where trips is a list, or null if a box is too large for the vehicle.
export const possible = (all) => all.filter((c) => c.trips);
export const total = (c, tripCents) => c.cartons_cents + c.trips.length * tripCents;

// Every combination with the lowest total.
export function cheapest(all, tripCents) {
  const lowest = Math.min(...possible(all).map((c) => total(c, tripCents)));
  return possible(all).filter((c) => total(c, tripCents) === lowest);
}

// What someone gets who first buys the cheapest boxes and only then counts the trips.
export function boxesFirst(all) {
  return possible(all).reduce((best, c) => (!best || c.cartons_cents < best.cartons_cents
    || (c.cartons_cents === best.cartons_cents && c.trips.length < best.trips.length) ? c : best), null);
}

// Which combination is best from which trip cost on. Each step up in trip cost can only make fewer trips worth more.
export function breakEvens(all) {
  let now = boxesFirst(all);
  const steps = now ? [{ from: 0, best: now }] : [];
  while (now) {
    let next = null;
    for (const c of possible(all)) {
      if (c.trips.length >= now.trips.length) continue;
      const from = (c.cartons_cents - now.cartons_cents) / (now.trips.length - c.trips.length);
      if (!next || from < next.from || (from === next.from && c.trips.length < next.best.trips.length)) next = { from, best: c };
    }
    if (next) steps.push(next);
    now = next?.best;
  }
  return steps;
}
