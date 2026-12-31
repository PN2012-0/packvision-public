"""Exact search for one box with OR-Tools CP-SAT. Meant for small orders.

find_layout uses rules a little stricter than the verifier's, so what it finds is valid.
prove_impossible drops the support and stacking rules, so when even that simpler problem has
no solution, no valid plan can exist. The two are kept apart because "the strict rules have
no solution" would not prove that the verifier would reject every layout.
"""
import os
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import combinations
from time import perf_counter

from ortools.sat.python import cp_model

from backend.models import BoxType
from backend.packing.geometry import Item, Placed

WORKERS = min(8, os.cpu_count() or 1)


@dataclass(frozen=True)
class SolverCall:
    """What one solver run reported. UNKNOWN means it ran out of time."""

    box_id: str
    stage: str  # "find" or "prove"
    status: str
    seconds: float


def find_layout(items: list[Item], box: BoxType, seconds: float, log: list[SolverCall] | None = None,
                fixed: Sequence[Placed] = ()) -> list[Placed] | None:
    """Items in `fixed` are already in the box. They stay in place and nothing goes in under them."""
    items = [p.item for p in fixed] + items
    solver, status, variables = _solve(items, box, seconds, True, log, fixed)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    placed = []
    for item, (at, _, chosen) in zip(items, variables):
        k = next(k for k, c in enumerate(chosen) if solver.boolean_value(c))
        orientation, size = item.options[k]
        placed.append(Placed(item, orientation, tuple(solver.value(v) for v in at), size))
    return placed


def prove_impossible(items: list[Item], box: BoxType, seconds: float, log: list[SolverCall] | None = None,
                     fixed: Sequence[Placed] = ()) -> bool:
    """True only for a completed proof. Running out of time returns False."""
    return _solve([p.item for p in fixed] + items, box, seconds, False, log, fixed)[1] == cp_model.INFEASIBLE


def _solve(items: list[Item], box: BoxType, seconds: float, strict: bool, log,
           fixed: Sequence[Placed] = ()):
    m = cp_model.CpModel()
    variables = []
    for item in items:
        chosen = [m.new_bool_var("") for _ in item.options]
        m.add_exactly_one(chosen)
        at = [m.new_int_var(0, limit, "") for limit in box.inner_mm]
        size = [sum(s[axis] * c for (_, s), c in zip(item.options, chosen)) for axis in range(3)]
        for axis in range(3):
            m.add(at[axis] + size[axis] <= box.inner_mm[axis])
        variables.append((at, size, chosen))
    for p, (at, _, chosen) in zip(fixed, variables):
        for v, value in zip(at, p.at):
            m.add(v == value)
        m.add(chosen[p.item.options.index((p.orientation, p.size))] == 1)

    # With stacking limits, every item adds its full weight, and all that it carries, to each item below it.
    # They are left out when every item could carry all the others: that keeps the search small.
    total = sum(i.weight for i in items)
    bound = [[i.limit_for(s) for _, s in i.options] for i in items]
    limits = strict and any(b is not None and b < total - i.weight for i, of in zip(items, bound) for b in of)
    most = 4 * total
    carried = [m.new_int_var(0, most, "") for _ in items] if limits else []
    for load, of, (_, _, chosen) in zip(carried, bound, variables):
        m.add(load <= sum((most if b is None else min(most, b)) * c for b, c in zip(of, chosen)))
    passed_on: list[list] = [[] for _ in items]
    for i, j in combinations(range(len(items)), 2):
        apart = []
        for axis in range(3):
            for a, b in ((i, j), (j, i)):
                if strict and axis == 2 and items[a].limit is not None \
                        and items[a].limit < items[b].weight:
                    continue  # never put anything above an item that cannot carry it
                if axis == 2 and a >= len(fixed) > b:
                    continue  # an item cannot be loaded under one that stays in the box
                before = m.new_bool_var("")
                m.add(variables[a][0][axis] + variables[a][1][axis]
                      <= variables[b][0][axis]).only_enforce_if(before)
                apart.append(before)
                if limits and axis == 2:
                    adds = m.new_int_var(0, most, "")
                    m.add(adds >= items[b].weight + carried[b]).only_enforce_if(before)
                    passed_on[a].append(adds)
        m.add_bool_or(apart)
    for load, parts in zip(carried, passed_on):
        m.add(load == sum(parts))

    # Units of one product are interchangeable, so fix their order to shrink the search.
    x_size, y_size, z_size = (limit + 1 for limit in box.inner_mm)
    last: dict = {}
    for n, item in enumerate(items):
        if n < len(fixed):
            continue
        kind = (item.options, item.weight, item.limit)
        if kind in last:
            keys = [at[0] * y_size * z_size + at[1] * z_size + at[2]
                    for at in (variables[last[kind]][0], variables[n][0])]
            m.add(keys[0] <= keys[1])
        last[kind] = n

    if strict:
        for i, (at, size, _) in enumerate(variables):
            floor = m.new_bool_var("")
            m.add(at[2] == 0).only_enforce_if(floor)
            supports = [floor]
            for j, (base, base_size, _) in enumerate(variables):
                if i == j or items[j].limit == 0:
                    continue
                on = m.new_bool_var("")
                m.add(at[2] == base[2] + base_size[2]).only_enforce_if(on)
                for axis in (0, 1):  # the centre must be strictly over the supporting item
                    centre = 2 * at[axis] + size[axis]
                    m.add(centre >= 2 * base[axis] + 1).only_enforce_if(on)
                    m.add(centre <= 2 * base[axis] + 2 * base_size[axis] - 1).only_enforce_if(on)
                supports.append(on)
            m.add_bool_or(supports)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(0.01, seconds)
    solver.parameters.num_workers = WORKERS
    started = perf_counter()
    status = solver.solve(m)
    if log is not None:
        log.append(SolverCall(box.id, "find" if strict else "prove", solver.status_name(status),
                              perf_counter() - started))
    return solver, status, variables
