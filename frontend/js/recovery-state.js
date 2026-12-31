// What is in the box after the first `count` recovery moves. No page code, so it can be tested alone.
export function boxAfter(physical, moves, count) {
  const inside = new Map(physical.map((p) => [p.item_id, p]));
  for (const m of moves.slice(0, count)) {
    if (m.action === 'remove') inside.delete(m.item_id);
    else inside.set(m.item_id, { item_id: m.item_id, position_mm: m.to_mm, size_mm: m.size_mm, orientation: m.orientation });
  }
  return [...inside.values()];
}
