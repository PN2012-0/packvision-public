// Estimates for a cardboard box when only its inside size is known.
export const CARTON_KG = 29; // the usual limit of a single-wall carton, 65 lb
const WALL_MM = 4;
const BOARD_G_PER_M2 = 550; // typical single-wall board

export function estimatedBox([l, w, h]) {
  const outer = [l + 2 * WALL_MM, w + 2 * WALL_MM, h + 4 * WALL_MM]; // the flaps lie double at the top and bottom
  return { outer_mm: outer, tare_g: Math.round((2 * (l + w) * (h + w) * BOARD_G_PER_M2) / 1e6) };
}
