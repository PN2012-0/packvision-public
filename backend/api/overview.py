"""Routes that connect the pages: saved plans, one order's progress, and the dashboard's numbers."""
from collections import Counter

from fastapi import APIRouter, Request

from backend.api.deps import Catalog, find_order, quantities, store
from backend.api.scans import camera_checks
from backend.experiments.study import summarize_study
from backend.models import BoxType, LoadPlan, Order, PackingPlan, Product, Shipment, Study

router = APIRouter(prefix="/api")


def is_valid(plan: PackingPlan) -> bool:
    return bool(plan.boxes and plan.verification and plan.verification.valid)


def box_counts(plan: PackingPlan, saved: Catalog) -> list[dict]:
    """How many boxes of each kind the plan uses, largest kind first."""
    kinds = saved.boxes | {b.id: b for b in plan.box_types or []}
    used = Counter(b.box_type_id for b in plan.boxes)
    return [{"id": i, "name": kinds[i].name, "inner_mm": kinds[i].inner_mm, "outer_mm": kinds[i].outer_mm, "count": n}
            for i, n in sorted(used.items(), key=lambda e: -kinds[e[0]].inner_mm[0] * kinds[e[0]].inner_mm[1] * kinds[e[0]].inner_mm[2])
            if i in kinds]


@router.get("/plans")
def plans(request: Request) -> list[dict]:
    """Every packed order, newest first, with a short description and what is known about it now."""
    saved = Catalog(store(request))
    packed = [p for p in store(request).list(PackingPlan, newest=True) if p.order_id]
    checks = camera_checks(packed, store(request))
    sent = {(u.plan_id, u.box_index) for s in store(request).list(Shipment) for u in s.units if u.plan_id}
    found = []
    for p in packed:
        order, why = saved.orders.get(p.order_id), saved.outdated(p)
        names = {i: x.name for i, x in saved.products.items()} | {x.id: x.name for x in p.products or []}
        counts = Counter(i.item_id.rsplit("#", 1)[0] for b in p.boxes for i in b.placements)
        found.append({
            "id": p.id, "order_id": p.order_id, "order_name": order.name if order else None,
            "sample": bool(order and order.sample), "created_at": p.created_at,
            "current": why is None, "outdated": why, "other_boxes": saved.other_boxes(p), "camera_check": checks[p.id],
            "parent_plan_id": p.parent_plan_id, "method": p.method, "claim": p.claim,
            "boxes": len(p.boxes), "box_counts": box_counts(p, saved), "fragile_apart": p.fragile_apart, "items": counts.total(), "shipped": bool(p.boxes) and all((p.id, n) in sent for n in range(len(p.boxes))),
            "cost_cents": p.cost_cents, "valid": is_valid(p),
            "text": ", ".join(f"{n} {names.get(i, i)}" for i, n in counts.items()) or "Not packed"})
    return found


def is_study_of(study: Study, order: Order) -> bool:
    return study.request.order_id == order.id and bool(study.cases) \
        and quantities(study.cases[0].lines) == quantities(order.lines)


@router.get("/orders/{order_id}/journey")
def journey(order_id: str, request: Request) -> dict:
    """How far the order's current contents have come. Work on earlier contents does not count."""
    order = find_order(order_id, request)
    saved = Catalog(store(request))
    mine = [p for p in store(request).list(PackingPlan, newest=True) if p.order_id == order_id]
    plan = next((p for p in mine if is_valid(p) and not saved.outdated(p)), None)
    check = camera_checks([plan], store(request))[plan.id] if plan else "not_started"
    loads = [x for x in store(request).list(LoadPlan, newest=True)
             if plan and x.verification and x.verification.valid and any(u.plan_id == plan.id for u in x.units)]
    studies = [s for s in store(request).list(Study, newest=True) if is_study_of(s, order)]
    failed = bool(mine) and not saved.outdated(mine[0]) and not is_valid(mine[0])
    shipped = [s for s in store(request).list(Shipment, newest=True) if plan and any(u.plan_id == plan.id for u in s.units)]
    recovered = bool(plan and plan.method == "replan")
    return {
        "order_id": order.id, "name": order.name, "sample": order.sample,
        "items": sum(line.quantity for line in order.lines), "plan_id": plan.id if plan else None,
        "camera_check": check, "load_id": loads[0].id if loads else None, "study_id": studies[0].id if studies else None,
        # done, problem, todo, or not_needed
        "stages": {
            "order": "done",
            "pack": "done" if plan else "problem" if failed else "todo",
            "verify": {"verified": "done", "errors": "problem"}.get(check, "todo"),
            "recover": ("todo" if check == "errors" else "done" if recovered
                        else "not_needed" if check == "verified" else "todo"),
            "transport": "done" if loads else "todo",
            "ship": "done" if shipped else "todo",
            "analyze": "done" if studies else "todo",
        }}


@router.get("/overview")
def overview(request: Request) -> dict:
    """Counts of what is really saved in this database, and the latest results."""
    db = store(request)
    orders = db.list(Order)
    made = [p for p in db.list(PackingPlan) if p.order_id]
    loads, studies = db.list(LoadPlan), db.list(Study, newest=True)
    latest = summarize_study(studies[0]) if studies else None
    return {
        "own_orders": sum(not o.sample for o in orders), "sample_orders": sum(o.sample for o in orders),
        "products": len(db.list(Product)), "box_types": len(db.list(BoxType)),
        "plans": len(made), "verified_plans": sum(map(is_valid, made)),
        "proven_plans": sum(p.claim == "proven_optimal" for p in made if is_valid(p)),
        "orders_packed": len({p.order_id for p in made if is_valid(p)}),
        "loads": len(loads), "verified_loads": sum(bool(x.verification and x.verification.valid) for x in loads),
        "studies": len(studies),
        "latest_study": latest and {
            "id": latest.study.id, "name": latest.study.request.name, "order_name": latest.study.order_name,
            "created_at": latest.study.created_at, "orders": latest.methods[0].cases,
            "totals_cents": {m.method: m.total_cents for m in latest.methods}}}
