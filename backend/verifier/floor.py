"""Re-check cartons on the floor of a vehicle, for the page Total shipping cost."""
from collections import Counter

from backend.models import Check, Verification


def verify_floor(floor: tuple[int, int], sizes: list[tuple[int, int]], trips) -> Verification:
    """`trips`: for each trip a list of (carton number, (x, y, length, width)). `sizes`: the true size of every carton."""
    placed = [(n, i, spot) for n, trip in enumerate(trips) for i, spot in trip]
    counts = Counter(i for _, i, _ in placed)
    once = all(counts[i] == 1 for i in range(len(sizes))) and len(placed) == len(sizes)
    true_size = all(0 <= i < len(sizes) and sorted(s[2:]) == sorted(sizes[i]) for _, i, s in placed)
    inside = all(x >= 0 and y >= 0 and x + a <= floor[0] and y + b <= floor[1] for _, _, (x, y, a, b) in placed)
    apart = all(m != n or i == j or p[0] + p[2] <= q[0] or q[0] + q[2] <= p[0] or p[1] + p[3] <= q[1] or q[1] + q[3] <= p[1]
                for m, i, p in placed for n, j, q in placed)
    checks = [Check(name="all_boxes_once", passed=once), Check(name="box_sizes", passed=true_size),
              Check(name="inside_vehicle", passed=inside), Check(name="no_box_overlap", passed=apart)]
    return Verification(valid=all(c.passed for c in checks), checks=checks)
