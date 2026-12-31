"""Routes for labels, layer scans, simulated photos and recovery."""
import base64
from html import escape
from typing import Annotated, Literal

import cv2
from fastapi import APIRouter, Form, Request, Response, UploadFile
from fastapi.responses import HTMLResponse

from backend.api import progress
from backend.api.deps import new_id, now, packed_order, plan_boxes, plan_products, read_image, store, verified_plan
from backend.api.errors import ApiError
from backend.db.store import Store
from backend.models import (BoxType, MovePlan, PackingPlan, RecoveryRequest, ScanReport, ScanSetup,
                            ScanSummary, SimulatedPhotoRequest)
from backend.replan import recover
from backend.verifier import verify
from backend.vision import markers
from backend.vision.camera import CalibrationError
from backend.vision.scan import analyze, summarize
from backend.vision.setup import (AXIS_OF_SIDE, QUIET, REFERENCE_IDS, default_setup, label_for, layers,
                                  setup_problems)
from backend.vision.simulate import SimulationError, arrange, render, shot_for

router = APIRouter(prefix="/api/plans/{plan_id}")


def setup_of(plan: PackingPlan, request: Request) -> ScanSetup:
    return store(request).get(ScanSetup, plan.id) or default_setup(plan)


def box_of(plan: PackingPlan, box_index: int, request: Request) -> BoxType:
    if not 0 <= box_index < len(plan.boxes):
        raise ApiError(404, "BOX_NOT_FOUND", f"This plan has {len(plan.boxes)} boxes, numbered from 0.")
    return plan_boxes(plan, request)[plan.boxes[box_index].box_type_id]


def check_layer(plan: PackingPlan, box_index: int, layer: int) -> None:
    count = len(layers(plan.boxes[box_index].placements))
    if not 0 <= layer < count:
        raise ApiError(422, "LAYER_NOT_FOUND", f"This box has {count} layers, numbered from 0.")


def colors_of(plan: PackingPlan, request: Request) -> dict[str, str]:
    products = plan_products(plan, request)
    return {p.item_id: products[p.item_id.rsplit("#", 1)[0]].color for b in plan.boxes for p in b.placements}


def summary_of(plan: PackingPlan, box_index: int, request: Request) -> ScanSummary:
    return summary_from(plan, box_index, store(request).list(ScanReport), store(request).list(MovePlan))


def summary_from(plan: PackingPlan, box_index: int, reports: list[ScanReport], moves: list[MovePlan]) -> ScanSummary:
    mine = sorted((r for r in reports if r.plan_id == plan.id and r.box_index == box_index), key=lambda r: r.created_at)
    before = [i for m in moves if m.new_plan_id == plan.id and m.box_index == box_index for i in m.kept]
    return summarize(plan.id, box_index, plan.boxes[box_index].placements, mine, before)


def camera_checks(plans: list[PackingPlan], db: Store) -> dict[str, str]:
    """What the scans say about each packed order: errors, uncertain, verified, incomplete or not_started."""
    reports, moves = db.list(ScanReport), db.list(MovePlan)
    touched = {r.plan_id for r in reports}
    found = {}
    for plan in plans:
        states = {summary_from(plan, n, reports, moves).status for n in range(len(plan.boxes))} \
            if plan.id in touched else {"not_started"}
        found[plan.id] = next(iter(states)) if len(states) == 1 else next(
            (s for s in ("errors", "uncertain") if s in states), "incomplete")
    return found


@router.get("/scan-setup")
def get_setup(plan_id: str, request: Request) -> ScanSetup:
    return setup_of(verified_plan(plan_id, request), request)


@router.put("/scan-setup")
def change_setup(plan_id: str, setup: ScanSetup, request: Request) -> ScanSetup:
    plan = verified_plan(plan_id, request)
    if setup.id != plan_id:
        raise ApiError(422, "ID_MISMATCH", "The plan id in the address and in the body differ.")
    if problems := setup_problems(setup, plan):
        raise ApiError(422, "INVALID_SETUP", " ".join(problems))
    if not store(request).insert(setup):
        store(request).replace(setup)
    return setup


@router.get("/labels", response_class=HTMLResponse)
def labels(plan_id: str, request: Request) -> str:
    """A printable sheet: four corner markers and one label for each item."""
    plan = verified_plan(plan_id, request)
    setup = setup_of(plan, request)
    names = {p.id: p.name for p in plan_products(plan, request).values()}
    side, gap = setup.marker_mm, setup.corner_gap_mm
    corners = ("left front (origin)", "right front", "right back", "left back")

    def label(marker_id: int, title: str, text: str) -> str:
        png = base64.b64encode(cv2.imencode(".png", markers.draw(marker_id))[1]).decode()
        return (f'<figure><figcaption>back of the box ↑</figcaption><img alt="Marker {marker_id}" '
                f'src="data:image/png;base64,{png}" style="width:{side * QUIET}mm">'
                f"<figcaption><b>{marker_id}: {escape(title)}</b><br>{escape(text)}</figcaption></figure>")

    items = {p.item_id: (n, p) for n, b in enumerate(plan.boxes, 1) for p in b.placements}
    cells = [label(i, f"corner {corners[i]}", "Flat, level with the rim") for i in REFERENCE_IDS]
    for m in setup.markers:
        n, p = items[m.item_id]
        product, unit = m.item_id.rsplit("#", 1)
        side_text = ("top, as planned" if m.face[1] == AXIS_OF_SIDE[p.orientation[2]]
                     else f"side facing {m.face} of the product")
        cells.append(label(m.marker_id, f"{names.get(product, product)} ({unit})",
                           f"Box {n}. Middle of the {side_text} ({p.size_mm[0]} × {p.size_mm[1]} mm)"))
    return (
        "<!doctype html><html lang=en><meta charset=utf-8><title>PackVision labels</title><style>"
        "body{font:12px system-ui,sans-serif;margin:8mm}main{display:flex;flex-wrap:wrap;gap:4mm}"
        "figure{margin:0;text-align:center;break-inside:avoid;border:1px dashed #999;padding:2mm;max-width:75mm}"
        "img{display:block;margin:auto}</style><h1>PackVision labels</h1>"
        f"<p>Print at 100% scale. Each black square must measure {side} mm.</p>"
        f"<p>Open the box flaps flat. Put markers 0 to 3 outside the four corners of the opening, level with the rim. "
        f"The middle of each marker is {gap} mm out from the corner along the length and {gap} mm along the width. "
        "Going round the box: 0 left front, 1 right front, 2 right back, 3 left back. The length runs from 0 to 1.</p>"
        "<p>Stick each item label in the middle of the item's top, with “back of the box” pointing to the side with "
        f"markers 2 and 3.</p><main>{''.join(cells)}</main></html>")


@router.get("/boxes/{box_index}/scans")
def scan_summary(plan_id: str, box_index: int, request: Request) -> ScanSummary:
    plan = verified_plan(plan_id, request)
    box_of(plan, box_index, request)
    return summary_of(plan, box_index, request)


@router.post("/boxes/{box_index}/scans", status_code=201)
def add_scan(plan_id: str, box_index: int, request: Request, image: UploadFile, layer: Annotated[int, Form()],
             source: Annotated[Literal["upload", "camera", "simulated"], Form()] = "upload") -> ScanSummary:
    """Check one photo, taken after loading the items of this layer and all lower ones."""
    plan = verified_plan(plan_id, request)
    box = box_of(plan, box_index, request)
    check_layer(plan, box_index, layer)
    picture = read_image(image, color=True)
    try:
        report = analyze(picture, setup_of(plan, request), plan, box_index, box, layer,
                         colors_of(plan, request), new_id("scan"), now(), source)
    except CalibrationError as e:
        raise ApiError(422, "BOX_NOT_LOCATED", str(e)) from e
    store(request).insert(report)
    summary = summary_of(plan, box_index, request)
    here = set(summary.layers[layer].item_ids)
    if summary.status != "errors" and all(i.status == "correct" for i in summary.items if i.item_id in here):
        progress.set_layer(progress.box_key(plan_id, box_index), layer, True, "photo", request)
    return summary


@router.delete("/boxes/{box_index}/scans")
def clear_scans(plan_id: str, box_index: int, request: Request) -> ScanSummary:
    """Start this box again. Only its scan results are deleted."""
    plan = verified_plan(plan_id, request)
    box_of(plan, box_index, request)
    for r in store(request).list(ScanReport):
        if r.plan_id == plan_id and r.box_index == box_index:
            store(request).delete(ScanReport, r.id)
    return summary_of(plan, box_index, request)


@router.post("/boxes/{box_index}/simulated-photo", response_class=Response)
def simulated_photo(plan_id: str, box_index: int, body: SimulatedPhotoRequest, request: Request) -> Response:
    """A computer-drawn photo for trying the scanner without a camera. It is not saved."""
    plan = verified_plan(plan_id, request)
    box = box_of(plan, box_index, request)
    check_layer(plan, box_index, body.layer)
    setup = setup_of(plan, request)
    if len({c.item_id for c in body.changes}) < len(body.changes):
        raise ApiError(422, "SIMULATION_NOT_POSSIBLE", "Choose each item only once.")
    try:
        there = arrange(plan.boxes[box_index].placements, body.layer, body.changes, box,
                        2 * setup.tolerance_mm + 10, body.seed)
    except SimulationError as e:
        raise ApiError(422, "SIMULATION_NOT_POSSIBLE", str(e)) from e
    picture, _ = render(setup, box, there, body.changes, colors_of(plan, request), shot_for(setup, box), body.seed)
    return Response(cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes(), media_type="image/jpeg")


@router.post("/boxes/{box_index}/recovery", status_code=201)
def plan_recovery(plan_id: str, box_index: int, body: RecoveryRequest, request: Request) -> MovePlan:
    """Work out how to finish the box from where it is now. Saves a new plan only if it passes every check."""
    plan = verified_plan(plan_id, request)
    box = box_of(plan, box_index, request)
    here = {p.item_id for p in plan.boxes[box_index].placements}
    if unknown := sorted(set(body.locked + body.unavailable) - here):
        raise ApiError(422, "UNKNOWN_ITEM", f"Not in this box: {', '.join(unknown)}.", unknown)
    scan = summary_of(plan, box_index, request)
    if scan.latest is None:
        raise ApiError(409, "SCAN_NEEDED", "Check at least one layer with a photo first.")
    order = packed_order(plan, request)
    products, boxes = plan_products(plan, request), plan_boxes(plan, request)
    moves, new_plan = recover(plan, box_index, box, products, scan, body,
                              lambda p: verify(p, order, products, boxes), new_id("recovery"), new_id("plan"))
    if new_plan:
        store(request).insert(new_plan.model_copy(update={"order_lines": order.lines, "created_at": now()}))
        store(request).insert(_new_setup(setup_of(plan, request), plan, new_plan))
    store(request).insert(moves)
    return moves


@router.get("/boxes/{box_index}/recovery")
def latest_recovery(plan_id: str, box_index: int, request: Request) -> MovePlan | None:
    plan = verified_plan(plan_id, request)
    box_of(plan, box_index, request)
    return next((m for m in store(request).list(MovePlan, newest=True)
                 if m.old_plan_id == plan_id and m.box_index == box_index), None)


def _new_setup(setup: ScanSetup, old: PackingPlan, new: PackingPlan) -> ScanSetup:
    """Labels stay on the items. Only an item that now stands on another side needs its label moved."""
    before = {p.item_id: p for b in old.boxes for p in b.placements}
    after = {p.item_id: p for b in new.boxes for p in b.placements}
    return setup.model_copy(update={"id": new.id, "markers": [
        m if after[m.item_id].orientation[2] == before[m.item_id].orientation[2]
        else label_for(m.marker_id, after[m.item_id]) for m in setup.markers]})
