"""Routes for workers: instructions, finished layers, photo checks of a vehicle and their correction."""
import base64
from html import escape
from typing import Annotated, Literal

import cv2
from fastapi import APIRouter, Form, Request, Response, UploadFile
from fastapi.responses import HTMLResponse

from backend.api import progress
from backend.api.deps import new_id, now, plan_boxes, plan_products, read_image, store, verified_plan
from backend.api.errors import ApiError
from backend.api.transport import load as find_load
from backend.api.transport import load_context
from backend.guide import box_guide, trip_guide, unit_names
from backend.models import (BoxType, Contract, Guide, LoadCorrection, LoadPlan, LoadScan, LoadScanSetup, Order,
                            PackingPlan, SimulatedPhotoRequest)
from backend.replan.vehicle import correct_load
from backend.verifier import verify_load
from backend.vision import markers
from backend.vision.camera import CalibrationError
from backend.vision.setup import QUIET, layers
from backend.vision.simulate import SimulationError
from backend.vision.vehicle import check_photo, marker_numbers, simulated_photo

router = APIRouter(prefix="/api")


class LayerState(Contract):
    done: bool


def usable_load(load_id: str, trip: int, request: Request) -> LoadPlan:
    found = find_load(load_id, request)
    if not found.verification or not found.verification.valid:
        raise ApiError(409, "LOAD_NOT_VERIFIED", "This load did not pass every check, so there are no instructions for it.")
    if not 0 <= trip < len(found.trips):
        raise ApiError(404, "TRIP_NOT_FOUND", f"This load has {len(found.trips)} trips.")
    if not found.trips[trip].layers:
        raise ApiError(409, "LOAD_FROM_EARLIER_VERSION", "This load was made by an earlier version. Load the vehicle again to get instructions.")
    return found


def check_index(layer: int, count: int) -> None:
    if not 0 <= layer < count:
        raise ApiError(422, "LAYER_NOT_FOUND", f"There are {count} layers.")


def box_names(load: LoadPlan, request: Request) -> dict[str, str]:
    names = {b.id: b.name for b in store(request).list(BoxType)}
    names |= {b.id: b.name for b in load.box_types}
    for plan_id in {u.plan_id for u in load.units if u.plan_id}:
        plan = store(request).get(PackingPlan, plan_id)
        names = {b.id: b.name for b in (plan.box_types if plan else None) or []} | names
    return names


@router.get("/plans/{plan_id}/boxes/{box_index}/guide")
def packing_guide(plan_id: str, box_index: int, request: Request) -> Guide:
    plan = verified_plan(plan_id, request)
    if not 0 <= box_index < len(plan.boxes):
        raise ApiError(404, "BOX_NOT_FOUND", f"This plan has {len(plan.boxes)} boxes.")
    packed = plan.boxes[box_index]
    return box_guide(box_index + 1, len(plan.boxes), packed, plan_boxes(plan, request)[packed.box_type_id],
                     plan_products(plan, request), progress.read(progress.box_key(plan_id, box_index), request))


@router.put("/plans/{plan_id}/boxes/{box_index}/layers/{layer}")
def finish_box_layer(plan_id: str, box_index: int, layer: int, body: LayerState, request: Request) -> Guide:
    """A worker checked a layer by eye. No photo is needed."""
    packing_guide(plan_id, box_index, request)
    check_index(layer, len(layers(verified_plan(plan_id, request).boxes[box_index].placements)))
    progress.set_layer(progress.box_key(plan_id, box_index), layer, body.done, "by_eye", request)
    return packing_guide(plan_id, box_index, request)


@router.get("/loads/{load_id}/trips/{trip}/guide")
def loading_guide(load_id: str, trip: int, request: Request) -> Guide:
    load = usable_load(load_id, trip, request)
    orders = {o.id: o.name for o in store(request).list(Order)}
    plans = {i: store(request).get(PackingPlan, i) for i in {u.plan_id for u in load.units if u.plan_id}}
    return trip_guide(load, trip, box_names(load, request),
                      {i: orders.get(p.order_id) or "order" for i, p in plans.items() if p},
                      progress.read(progress.trip_key(load_id, trip), request))


@router.put("/loads/{load_id}/trips/{trip}/layers/{layer}")
def finish_trip_layer(load_id: str, trip: int, layer: int, body: LayerState, request: Request) -> Guide:
    load = usable_load(load_id, trip, request)
    check_index(layer, len(load.trips[trip].layers))
    progress.set_layer(progress.trip_key(load_id, trip), layer, body.done, "by_eye", request)
    return loading_guide(load_id, trip, request)


def setup_of(load_id: str, request: Request) -> LoadScanSetup:
    return store(request).get(LoadScanSetup, load_id) or LoadScanSetup(id=load_id)


@router.get("/loads/{load_id}/photo-setup")
def photo_setup(load_id: str, request: Request) -> LoadScanSetup:
    find_load(load_id, request)
    return setup_of(load_id, request)


@router.put("/loads/{load_id}/photo-setup")
def change_photo_setup(load_id: str, setup: LoadScanSetup, request: Request) -> LoadScanSetup:
    find_load(load_id, request)
    if setup.id != load_id:
        raise ApiError(422, "ID_MISMATCH", "The load id in the address and in the body differ.")
    if not store(request).insert(setup):
        store(request).replace(setup)
    return setup


@router.get("/loads/{load_id}/labels", response_class=HTMLResponse)
def load_labels(load_id: str, request: Request) -> str:
    """A printable sheet: four markers for the door frame and one label for each box."""
    load = find_load(load_id, request)
    setup = setup_of(load_id, request)
    names, number = unit_names(load, box_names(load, request)), marker_numbers(load)
    side, gap = setup.marker_mm, setup.corner_gap_mm

    def label(marker_id: int, title: str, text: str) -> str:
        png = base64.b64encode(cv2.imencode(".png", markers.draw(marker_id))[1]).decode()
        return (f'<figure><figcaption>this way up ↑</figcaption><img alt="Marker {marker_id}" src="data:image/png;base64,{png}" '
                f'style="width:{side * QUIET}mm"><figcaption><b>{marker_id}: {escape(title)}</b><br>{escape(text)}</figcaption></figure>')

    corners = ("bottom left", "bottom right", "top right", "top left")
    cells = [label(n, f"door frame, {c}", "Flat, level with the door opening") for n, c in enumerate(corners)]
    for t in load.trips:
        cells += [label(number[p.item_id], names[p.item_id],
                        f"Middle of the side that faces the door ({p.size_mm[1]} × {p.size_mm[2]} mm)") for p in t.placements]
    return (
        "<!doctype html><html lang=en><meta charset=utf-8><title>PackVision vehicle labels</title><style>"
        "body{font:12px system-ui,sans-serif;margin:8mm}main{display:flex;flex-wrap:wrap;gap:4mm}"
        "figure{margin:0;text-align:center;break-inside:avoid;border:1px dashed #999;padding:2mm;max-width:200mm}"
        "img{display:block;margin:auto}</style><h1>Labels for photo checks of a vehicle</h1>"
        f"<p>Print at 100% scale. Each black square must measure {side} mm.</p>"
        f"<p>Put markers 0 to 3 on the door frame. The middle of each is {gap} mm outside the opening, sideways and up or down.</p>"
        "<p>Stick each box label upright in the middle of the side that will face the door.</p>"
        f"<main>{''.join(cells)}</main></html>")


@router.get("/loads/{load_id}/trips/{trip}/photos")
def trip_photos(load_id: str, trip: int, request: Request) -> list[LoadScan]:
    """The newest result for each layer."""
    latest: dict[int, LoadScan] = {}
    for s in store(request).list(LoadScan, newest=True):
        if s.load_id == load_id and s.trip == trip:
            latest.setdefault(s.layer, s)
    return [latest[n] for n in sorted(latest)]


@router.post("/loads/{load_id}/trips/{trip}/photos", status_code=201)
def check_trip_photo(load_id: str, trip: int, request: Request, image: UploadFile, layer: Annotated[int, Form()],
                     source: Annotated[Literal["upload", "camera", "simulated"], Form()] = "upload") -> LoadScan:
    load = usable_load(load_id, trip, request)
    check_index(layer, len(load.trips[trip].layers))
    picture = read_image(image, color=True)
    try:
        scan = check_photo(picture, load, trip, layer, setup_of(load_id, request), unit_names(load, box_names(load, request)),
                           new_id("photo"), now(), source)
    except CalibrationError as e:
        raise ApiError(422, "DOOR_NOT_LOCATED", str(e).replace("The box could not be located: corner", "The door could not be located: door")
                       .replace("above the box", "in front of the door").replace("rim of the box", "door opening")
                       .replace("camera height", "camera distance").replace("corner markers", "door markers")) from e
    store(request).insert(scan)
    if scan.status == "matches":
        progress.set_layer(progress.trip_key(load_id, trip), layer, True, "photo", request)
    elif scan.status == "errors":
        progress.set_layer(progress.trip_key(load_id, trip), layer, False, "photo", request)
    return scan


@router.post("/loads/{load_id}/trips/{trip}/practice-photo", response_class=Response)
def practice_photo(load_id: str, trip: int, body: SimulatedPhotoRequest, request: Request) -> Response:
    """A computer-drawn photo for trying the check without a vehicle. It is not saved."""
    load = usable_load(load_id, trip, request)
    check_index(body.layer, len(load.trips[trip].layers))
    try:
        picture = simulated_photo(load, trip, body.layer, setup_of(load_id, request), body.changes)
    except SimulationError as e:
        raise ApiError(422, "SIMULATION_NOT_POSSIBLE", str(e)) from e
    return Response(cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes(), media_type="image/jpeg")


@router.post("/loads/{load_id}/trips/{trip}/correction", status_code=201)
def correct_trip(load_id: str, trip: int, request: Request) -> LoadCorrection:
    """How to put the last checked layer right. Saves a new load plan only if it passes every check."""
    load = usable_load(load_id, trip, request)
    scan = next((s for s in store(request).list(LoadScan, newest=True) if s.load_id == load_id and s.trip == trip), None)
    if scan is None:
        raise ApiError(409, "PHOTO_NEEDED", "Check a photo of the layer first.")
    plans, boxes, products = load_context(load, request)
    outcome, message, steps, moved, new, notes = correct_load(
        load, scan, unit_names(load, box_names(load, request)), setup_of(load_id, request).tolerance_mm, new_id("load"),
        lambda x: verify_load(x, plans, boxes, products))
    if new.id != load.id:
        store(request).insert(new.model_copy(update={
            "created_at": now(), "verification": verify_load(new, plans, boxes, products)}))
        store(request).insert(setup_of(load_id, request).model_copy(update={"id": new.id}))
        for n in range(len(load.trips)):
            old = progress.read(progress.trip_key(load_id, n), request)
            if n != trip and old.done:
                store(request).insert(old.model_copy(update={"id": progress.trip_key(new.id, n)}))
        if outcome == "new_plan" and moved == 0 and not any(i.status in ("missing", "unexpected") for i in scan.items):
            progress.set_layer(progress.trip_key(new.id, trip), scan.layer, True, "photo", request)
        elif scan.layer:
            progress.set_layer(progress.trip_key(new.id, trip), scan.layer - 1, True, "by_eye", request)
    return LoadCorrection(outcome=outcome, message=message, steps=steps, moved=moved, load_id=new.id, notes=notes)
