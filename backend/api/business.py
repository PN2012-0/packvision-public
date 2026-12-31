"""Routes for standard cartons, photo measurement, shipments and the business's own figures."""
import base64
import json
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from threading import Lock
from typing import Annotated

import cv2
from fastapi import APIRouter, Form, Request, UploadFile
from fastapi.responses import HTMLResponse
from pydantic import TypeAdapter, ValidationError

import backend.packing
from backend.api import progress
from backend.api.deps import find_order, new_id, now, read_image, store
from backend.api.errors import ApiError
from backend.api.scans import summary_from
from backend.api.transport import load as find_load
from backend.api.transport import load_context
from backend.api.work import box_names
from backend.guide import unit_names
from backend.models import (BoxType, Contract, Id, LoadPlan, LoadScan, Measurement, MovePlan, Order, PackingPlan, Product,
                            Progress, Recommendation, RecommendationRequest, ScanReport, Shipment, ShipmentCheck, StandardBox, UncheckedPart)
from backend.packing import recommend
from backend.vision import markers
from backend.vision.measure import QUIET, SHEETS, MeasureError, measure
from backend.vision.scan import ERRORS
from backend.vision.setup import layers

router = APIRouter(prefix="/api")
STANDARD = [StandardBox.model_validate_json(json.dumps(b)) for b in json.loads(
    (Path(backend.packing.__file__).parent / "standard_boxes.json").read_text(encoding="utf-8"))]
CORNERS = TypeAdapter(list[tuple[float, float]])
stock_lock = Lock()


class ShipmentRequest(Contract):
    load_id: Id


@router.get("/standard-boxes")
def standard_boxes() -> list[StandardBox]:
    return STANDARD


@router.post("/recommendations")
def recommendation(body: RecommendationRequest, request: Request) -> Recommendation:
    """Which common carton size suits this order, whatever boxes the business owns."""
    order = find_order(body.order_id, request)
    products = {p.id: p for p in store(request).list(Product)}
    return recommend(order, {line.product_id: products[line.product_id] for line in order.lines}, STANDARD)


@router.post("/vision/measure")
def measure_photo(image: UploadFile, corners: Annotated[str | None, Form()] = None) -> Measurement:
    """Length and width of one flat side, from a photo with a printed measuring card on it."""
    try:
        marked = CORNERS.validate_json(corners) if corners else None
    except ValidationError as e:
        raise ApiError(422, "INVALID_INPUT", "Give four corners as [[x, y], …] in pixels.") from e
    try:
        return measure(read_image(image, color=True), marked)
    except MeasureError as e:
        raise ApiError(422, "CANNOT_MEASURE", str(e)) from e


@router.get("/vision/measuring-cards", response_class=HTMLResponse)
def measuring_cards() -> str:
    def card(marker_id: int, side: int) -> str:
        png = base64.b64encode(cv2.imencode(".png", markers.draw(marker_id, 800))[1]).decode()
        return (f'<figure><img alt="Marker {marker_id}" src="data:image/png;base64,{png}" style="width:{side * QUIET}mm">'
                f"<figcaption>The black square must measure {side} mm</figcaption></figure>")
    return (
        "<!doctype html><html lang=en><meta charset=utf-8><title>PackVision measuring cards</title><style>"
        "body{font:13px system-ui,sans-serif;margin:8mm}figure{display:inline-block;margin:0 4mm 4mm 0;text-align:center;"
        "border:1px dashed #999;break-inside:avoid}img{display:block}</style><h1>Measuring cards</h1>"
        "<p>Print at 100% scale and check one black square with a ruler. Cut out the cards along the dashed lines. "
        "Use the largest card that fits on the product and lay it flat.</p>"
        f"{''.join(card(i, s) for i, s in SHEETS.items())}</html>")


@router.get("/loads/{load_id}/shipment-check")
def shipment_check(load_id: str, request: Request) -> ShipmentCheck:
    """Which boxes and trips nobody has confirmed yet. It only informs: completing the shipment stays possible."""
    db = store(request)
    load: LoadPlan = find_load(load_id, request)
    names, left = unit_names(load, box_names(load, request)), set(load.not_loaded)
    units = [u for u in load.units if u.id not in left]
    planned = [u for u in units if u.plan_id]
    plans = load_context(load, request)[0]
    order_names = {o.id: o.name for o in db.list(Order)}
    reports, moves = db.list(ScanReport), db.list(MovePlan)
    photos = [s for s in db.list(LoadScan, newest=True) if s.load_id == load_id]
    unchecked = []

    def judge(done: Progress, count: int, mistakes: bool, sources: dict[int, set[str]], **part) -> None:
        kept = [d for d in done.done if d.layer < count]
        practice = any(d.how == "photo" and sources.get(d.layer) == {"simulated"} for d in kept)
        problem = ("mistakes" if mistakes else "not_checked" if not kept else "partly_checked" if len(kept) < count
                   else "practice_only" if practice else None)
        if problem:
            unchecked.append(UncheckedPart(problem=problem, layers=count, layers_done=len(kept), **part))

    for u in planned:
        plan, n = plans[u.plan_id], u.box_index
        seen = [r for r in reports if r.plan_id == plan.id and r.box_index == n]
        judge(progress.read(progress.box_key(plan.id, n), request), len(layers(plan.boxes[n].placements)),
              bool(seen) and summary_from(plan, n, seen, moves).status == "errors", _sources(seen),
              kind="box", id=plan.id, part=n, name=names[u.id], order_name=order_names.get(plan.order_id) or "")
    for n, trip in enumerate(load.trips):
        mine = [s for s in photos if s.trip == n]
        done = progress.read(progress.trip_key(load_id, n), request)
        finished = {d.layer for d in done.done}
        newest: dict[int, LoadScan] = {}
        for s in mine:
            newest.setdefault(s.layer, s)
        # Someone who presses "Layer done" after a photo with mistakes has put them right.
        judge(done, max(1, len(trip.layers)), any(s.status == "errors" and i not in finished for i, s in newest.items()),
              _sources(s for s in mine if s.status == "matches"), kind="trip", id=load_id, part=n,
              name=f"Trip {n + 1}" if len(load.trips) > 1 else load.vehicle.name)
    return ShipmentCheck(load_id=load_id, parts=len(planned) + len(load.trips), unchecked=unchecked,
                         typed_boxes=len(units) - len(planned))


@router.get("/shipments")
def shipments(request: Request) -> list[Shipment]:
    return store(request).list(Shipment, newest=True)


@router.post("/shipments", status_code=201)
def complete_shipment(body: ShipmentRequest, request: Request) -> Shipment:
    """The vehicle has left: take the used boxes out of stock and keep the figures."""
    db = store(request)
    load: LoadPlan = find_load(body.load_id, request)
    if not load.verification or not load.verification.valid:
        raise ApiError(409, "LOAD_NOT_VERIFIED", "Only a load that passed every check can be completed.")
    left = set(load.not_loaded)
    units = [u for u in load.units if u.id not in left]
    plans, box_of, products = load_context(load, request)
    with stock_lock:
        planned = [u for u in units if u.plan_id]
        gone = {(u.plan_id, u.box_index) for s in db.list(Shipment) for u in s.units if u.plan_id}
        gone_orders = {o for s in db.list(Shipment) for o in s.orders}
        if any((u.plan_id, u.box_index) in gone for u in planned) or any(
                plans[u.plan_id].order_id in gone_orders and not load.sent_before for u in planned):
            raise ApiError(409, "ALREADY_SHIPPED", "This order was already shipped. Undo that shipment first if it was a mistake.")
        used = Counter(u.box_type_id for u in units)
        owned = {b.id: b for b in db.list(BoxType)}
        short = [f"{n} × {box_of[i].name} needed, {owned[i].stock} in stock" for i, n in used.items() if i in owned and owned[i].stock < n]
        if short:
            raise ApiError(409, "NOT_ENOUGH_BOXES", f"Your stock is too low: {'; '.join(short)}. Update the stock under Boxes first.")
        packed = [plans[u.plan_id].boxes[u.box_index] for u in planned]
        inside = sum(_volume(box_of[u.box_type_id].inner_mm) for u in planned)
        orders = list(dict.fromkeys(plans[u.plan_id].order_id for u in planned))
        typed = list(dict.fromkeys(u.order_name.strip() for u in units if not u.plan_id))
        names = {o.id: o.name for o in db.list(Order)}
        eye, photo = 0, 0
        keys = [progress.trip_key(load.id, n) for n in range(len(load.trips))] + [progress.box_key(u.plan_id, u.box_index) for u in planned]
        for key in keys:
            for d in progress.read(key, request).done:
                eye, photo = eye + (d.how == "by_eye"), photo + (d.how == "photo")
        made = Shipment(
            id=new_id("shipment"), load_id=load.id, created_at=now(), vehicle=load.vehicle.name, orders=orders,
            order_names=[names.get(i) or "Order without a name" for i in orders] + [i or "Boxes entered by hand" for i in typed], trips=len(load.trips), units=units,
            left_out=len(left), boxes=dict(used), box_names={i: box_of[i].name for i in used},
            items=sum(len(b.placements) for b in packed), boxes_cents=load.costs.boxes_cents, total_cents=load.costs.total_cents,
            box_space_used=round(sum(_volume(p.size_mm) for b in packed for p in b.placements) / inside, 4) if inside else None,
            vehicle_space_used=round(sum(t.space_used for t in load.trips) / len(load.trips), 4),
            vehicle_weight_used=round(sum(t.weight_used for t in load.trips) / len(load.trips), 4),
            single_type_cents=None if left or load.sent_before or typed else _one_kind(list(plans.values())),
            layers_by_eye=eye, layers_by_photo=photo)
        for i, n in used.items():
            if i in owned:
                db.replace(owned[i].model_copy(update={"stock": owned[i].stock - n}))
        db.insert(made)
    return made


@router.delete("/shipments/{shipment_id}")
def undo_shipment(shipment_id: str, request: Request) -> dict[str, str]:
    """It did not leave after all: put the boxes back into stock."""
    db = store(request)
    with stock_lock:
        found = db.get(Shipment, shipment_id)
        if found is None:
            raise ApiError(404, "SHIPMENT_NOT_FOUND", "This shipment is not in the list any more.")
        for i, n in found.boxes.items():
            if box := db.get(BoxType, i):
                db.replace(box.model_copy(update={"stock": box.stock + n}))
        db.delete(Shipment, shipment_id)
    return {"undone": shipment_id}


def _sources(photos: Iterable[ScanReport | LoadScan]) -> dict[int, set[str]]:
    """Where the photos of each layer came from."""
    found: dict[int, set[str]] = {}
    for p in photos:
        found.setdefault(p.layer, set()).add(p.source)
    return found


def _volume(size) -> int:
    x, y, z = size
    return x * y * z


def _one_kind(plans: list[PackingPlan]) -> int | None:
    """Box price if every order used only the largest box kind that was compared."""
    total = 0
    for plan in plans:
        usable = [o for o in plan.options if o.count and o.cost_cents is not None and (not o.chosen or o.status == "fits"
                                                                                       or len({b.box_type_id for b in plan.boxes}) == 1)]
        if not usable:
            return None
        total += usable[-1].cost_cents
    return total


@router.get("/business")
def business(request: Request) -> dict:
    """Figures from completed shipments, plus the orders and photo checks that need attention."""
    db = store(request)
    done = db.list(Shipment, newest=True)
    orders = {o.id: o for o in db.list(Order)}
    boxes: Counter[str] = Counter()
    names: dict[str, str] = {}
    for s in done:
        boxes.update(s.boxes)
        names |= s.box_names
    trips, count = sum(s.trips for s in done), sum(len(s.units) for s in done)
    planned = [(s, sum(bool(u.plan_id) for u in s.units)) for s in done if s.box_space_used is not None]
    known = [s for s in done if s.single_type_cents is not None]
    newest: dict[str, PackingPlan] = {}
    for p in db.list(PackingPlan, newest=True):
        if p.order_id in orders:
            newest.setdefault(p.order_id, p)
    # Practice photos drawn by the computer are no result of real work.
    photos = [s for s in db.list(LoadScan) if s.source != "simulated"]
    scans = [r for r in db.list(ScanReport) if r.source != "simulated"]
    box_results = Counter("errors" if any(i.status in ERRORS for i in r.items)
                          else "matches" if all(i.status == "correct" for i in r.items) else "uncertain" for r in scans)
    low = [{"name": b.name, "stock": b.stock} for b in db.list(BoxType) if b.stock <= 5]
    return {
        "shipments": len(done), "orders_shipped": len({o for s in done for o in s.orders}),
        "boxes_used": count, "items": sum(s.items for s in done), "trips": trips,
        "boxes_by_type": [{"name": names[i], "count": n} for i, n in boxes.most_common()],
        "box_space_used": round(sum(s.box_space_used * n for s, n in planned) / sum(n for _, n in planned), 4) if planned else None,
        "vehicle_space_used": round(sum(s.vehicle_space_used * s.trips for s in done) / trips, 4) if trips else None,
        "boxes_cents": sum(s.boxes_cents for s in done), "total_cents": sum(s.total_cents for s in done),
        "saving": {"shipments": len(known), "chosen_cents": sum(s.boxes_cents for s in known),
                   "one_kind_cents": sum(s.single_type_cents for s in known)} if known else None,
        "failed_orders": [{"id": i, "name": orders[i].name or "Order without a name", "why": p.notes[0] if p.notes else ""}
                          for i, p in newest.items() if not p.boxes],
        "photo_checks": dict(box_results + Counter(s.status for s in photos)),
        "layers": {"by_eye": sum(s.layers_by_eye for s in done), "by_photo": sum(s.layers_by_photo for s in done)},
        "low_stock": low,
        "recent": [{"id": s.id, "load_id": s.load_id, "created_at": s.created_at, "vehicle": s.vehicle,
                    "orders": s.order_names, "boxes": len(s.units), "total_cents": s.total_cents} for s in done[:8]]}
