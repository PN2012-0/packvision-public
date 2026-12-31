// Words for what was not checked before a shipment leaves. No page code, so it is tested with Node.
export const SHOWN = 5; // rows in the warning

const RANK = { mistakes: 0, not_checked: 1, partly_checked: 2, practice_only: 3 };

export const sortParts = (parts) => parts.toSorted((a, b) => RANK[a.problem] - RANK[b.problem]);

export function problemOf(part) {
  if (part.problem === 'mistakes') return 'A photo found a mistake';
  if (part.problem === 'practice_only') return 'Only checked with a practice photo';
  if (part.problem === 'partly_checked') return `${part.layers_done} of ${part.layers} layers checked`;
  return 'Not checked';
}

export function summaryOf({ unchecked }) {
  const boxes = unchecked.filter((p) => p.kind === 'box').length;
  const trips = unchecked.length - boxes;
  const what = [boxes && (boxes === 1 ? 'the packing of 1 box' : `the packing of ${boxes} boxes`),
    trips && (trips === 1 ? 'the loading of the vehicle' : `the loading of ${trips} trips`)].filter(Boolean).join(' and ');
  return `Nobody has fully confirmed ${what}.`;
}
