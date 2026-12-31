"""Routes for vehicles, prices, vehicle loads and method comparisons."""
from fastapi import APIRouter, Request

from backend.api.deps import (Catalog, find_order, find_plan, new_id, now, place, plan_boxes, plan_products, store,
                              verified_plan)
from backend.api.errors import ApiError
from backend.api.scans import camera_checks
from backend.experiments.study import make_load, new_study, run_study, summarize_study
from backend.models import (BoxType, CostSettings, Job, LoadBoxes, LoadPlan, LoadRequest, Order, Product, Shipment, Study, StudyReport,
                            StudyRequest, Vehicle)

router = APIRouter(prefix="/api")
MAX_LOADED_BOXES = 200


def find_vehicle(vehicle_id: str, request: Request) -> Vehicle:
    vehicle = store(request).get(Vehicle, vehicle_id)
    if vehicle is None:
        raise ApiError(404, "VEHICLE_NOT_FOUND", f"No vehicle with id '{vehicle_id}'.")
    return vehicle


def require_free_name(vehicle: Vehicle, request: Request) -> None:
    if any(v.id != vehicle.id and v.name.strip().casefold() == vehicle.name.strip().casefold() for v in store(request).list(Vehicle)):
        raise ApiError(409, "VEHICLE_NAME_EXISTS", f"“{vehicle.name}” is already in the list. Choose another name.")


def load_context(load: LoadPlan, request: Request) -> tuple[dict, dict, dict]:
    """The packing plans, box types and products of a load, as they were when the orders were packed."""
    plans = {i: find_plan(i, request) for i in {u.plan_id for u in [*load.units, *load.sent_before] if u.plan_id}}
    boxes, products = {b.id: b for b in load.box_types}, {}
    for plan in plans.values():
        boxes |= plan_boxes(plan, request)
        products |= plan_products(plan, request)
    return plans, boxes, products


def current_settings(request: Request) -> CostSettings:
    return store(request).get(CostSettings, "costs") or CostSettings()


@router.get("/vehicles")
def vehicles(request: Request) -> list[Vehicle]:
    return store(request).list(Vehicle)


@router.post("/vehicles", status_code=201)
def add_vehicle(vehicle: Vehicle, request: Request) -> Vehicle:
    require_free_name(vehicle, request)
    if not store(request).insert(vehicle):
        raise ApiError(409, "VEHICLE_EXISTS", f"Vehicle '{vehicle.id}' already exists.")
    return vehicle


@router.put("/vehicles/{vehicle_id}")
def change_vehicle(vehicle_id: str, vehicle: Vehicle, request: Request) -> Vehicle:
    """Saved loads keep their own copy of the vehicle, so they do not change."""
    if vehicle.id != vehicle_id:
        raise ApiError(422, "ID_MISMATCH", "The vehicle id in the address and in the body differ.")
    find_vehicle(vehicle_id, request)
    require_free_name(vehicle, request)
    store(request).replace(vehicle)
    return vehicle


@router.delete("/vehicles/{vehicle_id}")
def delete_vehicle(vehicle_id: str, request: Request) -> dict[str, str]:
    find_vehicle(vehicle_id, request)
    store(request).delete(Vehicle, vehicle_id)
    return {"deleted": vehicle_id}


@router.get("/cost-settings")
def cost_settings(request: Request) -> CostSettings:
    return current_settings(request)


@router.put("/cost-settings")
def change_cost_settings(settings: CostSettings, request: Request) -> CostSettings:
    if not store(request).insert(settings):
        store(request).replace(settings)
    return settings


def check_typed(typed: list[LoadBoxes], boxes: dict[str, BoxType]) -> None:
    stops: dict[str, int] = {}
    for t in typed:
        box = boxes.get(t.box_type_id)
        if box is None:
            raise ApiError(422, "UNKNOWN_BOX", "One of these boxes is not in your list any more. Choose it again.")
        if t.weight_g and t.weight_g <= box.tare_g:
            raise ApiError(422, "WEIGHT_TOO_LOW", f"A filled “{box.name}” weighs more than {box.tare_g / 1000:g} kg, "
                                                  "because that is the weight of the empty box.")
        if t.weight_g and t.weight_g > box.tare_g + box.max_load_g:
            raise ApiError(422, "WEIGHT_TOO_HIGH", f"“{box.name}” may hold at most {box.max_load_g / 1000:g} kg.")
        name = t.order_name.strip().casefold()
        if name and stops.setdefault(name, t.stop) != t.stop:
            raise ApiError(422, "ONE_ORDER_ONE_STOP", f"All boxes of order “{t.order_name.strip()}” must go to the same stop.")


@router.post("/loads", status_code=201)
def add_load(body: LoadRequest, request: Request) -> LoadPlan:
    """Load the boxes of packed orders, and boxes that were only counted, into a vehicle."""
    if not (body.sources or body.boxes):
        raise ApiError(422, "NOTHING_TO_LOAD", "Choose a packed order, or enter how many boxes there are.")
    vehicle = find_vehicle(body.vehicle_id, request)
    if len({s.plan_id for s in body.sources}) < len(body.sources):
        raise ApiError(422, "DUPLICATE_PLAN", "Each packed order can be loaded only once.")
    sources = [(verified_plan(s.plan_id, request), s.stop) for s in body.sources]
    if len({p.order_id for p, _ in sources}) < len(sources):
        raise ApiError(422, "DUPLICATE_ORDER", "Two of these plans pack the same order. Choose one of them.")
    saved = Catalog(store(request))
    if any(saved.outdated(p) for p, _ in sources):
        raise ApiError(409, "PLAN_OUTDATED", "An order, or a product or box in it, was changed or deleted after "
                                             "packing. Pack the order again before loading it.")
    if "errors" in camera_checks([p for p, _ in sources], store(request)).values():
        raise ApiError(409, "BOX_HAS_ERRORS", "The camera check found confirmed mistakes in one of these boxes. "
                                              "Plan its recovery on Check and Recover before loading it.")
    check_typed(body.boxes, saved.boxes)
    if sum(len(p.boxes) for p, _ in sources) + sum(b.count for b in body.boxes) > MAX_LOADED_BOXES:
        raise ApiError(422, "TOO_MANY_BOXES", f"A delivery can have at most {MAX_LOADED_BOXES} boxes.")
    sent = {(u.plan_id, u.box_index) for s in store(request).list(Shipment) for u in s.units if u.plan_id}
    if sources and all((p.id, n) in sent for p, _ in sources for n in range(len(p.boxes))):
        raise ApiError(409, "ALREADY_SHIPPED", "Every box of these orders was already shipped.")
    load = make_load(new_id("load"), now(), sources, {b.id: b for b in store(request).list(BoxType)},
                     {p.id: p for p in store(request).list(Product)}, vehicle, body.distance_km,
                     current_settings(request), body.one_trip, body.accept_left_out, sent, body.boxes)
    store(request).insert(load)
    return load


@router.get("/loads")
def loads(request: Request) -> list[dict]:
    return [{"id": x.id, "created_at": x.created_at, "vehicle": x.vehicle.name, "boxes": len(x.units),
             "trips": len(x.trips), "valid": bool(x.verification and x.verification.valid),
             "total_cents": x.costs.total_cents if x.costs else None}
            for x in store(request).list(LoadPlan, newest=True)]


@router.get("/loads/{load_id}")
def load(load_id: str, request: Request) -> LoadPlan:
    found = store(request).get(LoadPlan, load_id)
    if found is None:
        raise ApiError(404, "LOAD_NOT_FOUND", f"No vehicle load with id '{load_id}'.")
    return found


@router.get("/studies")
def studies(request: Request) -> dict:
    """Saved comparisons, newest first, and the one running now."""
    return {"running": place(request).jobs.running_study(),
            "saved": [{"id": s.id, "name": s.request.name, "created_at": s.created_at, "complete": s.complete,
                       "cases": len(s.cases)} for s in store(request).list(Study, newest=True)]}


@router.get("/studies/{study_id}")
def study(study_id: str, request: Request) -> StudyReport:
    return summarize_study(find_study(study_id, request))


def find_study(study_id: str, request: Request) -> Study:
    found = store(request).get(Study, study_id)
    if found is None:
        raise ApiError(404, "STUDY_NOT_FOUND", f"No comparison with id '{study_id}'.")
    return found


def start(made: Study, request: Request) -> Job:
    job = place(request).jobs.start_study(store(request), made)
    if job is None:
        raise ApiError(409, "BENCHMARK_RUNNING", "A comparison or benchmark is already running. Wait or stop it first.")
    return job


@router.post("/studies", status_code=202)
def start_study(body: StudyRequest, request: Request) -> Job:
    if body.order_id is None and not (body.sizes and body.mixes):
        raise ApiError(422, "NOTHING_TO_TEST", "Choose at least one order size and one product mix.")
    order = find_order(body.order_id, request) if body.order_id else None
    return start(new_study(new_id("study"), now(), body, store(request).list(Product), store(request).list(BoxType),
                           find_vehicle(body.vehicle_id, request), current_settings(request), order), request)


@router.post("/studies/{study_id}/repeat", status_code=202)
def repeat_study(study_id: str, request: Request) -> Job:
    """Run a saved comparison again with its own copies of the order, products, boxes, vehicle and prices."""
    old = find_study(study_id, request)
    order = (Order(id=old.request.order_id, name=old.order_name, lines=old.cases[0].lines)
             if old.request.order_id else None)
    return start(new_study(new_id("study"), now(), old.request, old.products, old.boxes, old.vehicle, old.settings,
                           order), request)


@router.post("/studies/stop", status_code=202)
def stop_study(request: Request) -> dict[str, bool]:
    """Stop the running comparison. Finished cases are kept."""
    place(request).jobs.stop_benchmark()
    return {"stopping": True}
