"""Routes for "Explore the math": Judge challenge, Research lab and Total shipping cost.

They only calculate. Nothing is read from or written to anyone's orders, plans or stock.
"""
from time import perf_counter
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import Field, StrictInt

from backend.api.errors import ApiError
from backend.explore import challenge, flat, shipping, solid, tray
from backend.models import Contract, Name, NonNegative
from backend.verifier import verify, verify_floor

router = APIRouter(prefix="/api/explore")
Cell = Annotated[StrictInt, Field(ge=0, le=50)]
Length = Annotated[StrictInt, Field(ge=1, le=1000)]


class Situation(Contract):
    puzzle: Annotated[StrictInt, Field(ge=1, le=len(challenge.PUZZLES))]
    places: Annotated[list[tuple[Cell, Cell, Cell, Cell, Cell]], Field(min_length=1, max_length=5)]  # corner and size on the floor


class CaseRequest(Contract):
    seed: Annotated[StrictInt, Field(ge=0, le=1_000_000)]
    full: Literal[60, 70, 80, 85, 90, 95]
    wrong: Literal[1, 2, 3]
    kind: Literal["random", "snug"]
    n: Annotated[StrictInt, Field(ge=0, le=999)]


class CartonInput(Contract):
    name: Name
    length: Length
    width: Length
    price_cents: NonNegative


class ShippingRequest(Contract):
    orders: Annotated[StrictInt, Field(ge=1, le=5)]
    cartons: Annotated[list[CartonInput], Field(min_length=1, max_length=3)]
    floor: tuple[Length, Length]


@router.get("/challenge")
def puzzles() -> list[dict]:
    return [{"name": p.name, "size": p.size, "names": p.case.names, "plan": p.plan, "loaded": len(p.case.loaded),
             "mixups": p.mixups} for p in challenge.PUZZLES]


@router.post("/challenge")
def solve_situation(body: Situation) -> dict:
    if len(body.places) != len(challenge.PUZZLES[body.puzzle - 1].case.loaded):
        raise ApiError(422, "WRONG_PIECES", "Put every block that belongs in the box in first.")
    case = challenge.situation(body.puzzle, body.places)
    if not solid.legal(case):
        raise ApiError(422, "NOT_ALLOWED", "The blocks must keep their size, be inside the box and not overlap.")
    answer, model = solid.solve(case), solid.Model(case)
    return {"loaded": case.loaded, "wrong": case.wrong, "moved": answer.moved, "layout": answer.layout,
            "rotated": answer.rotated, "distance": answer.distance, "ruled_out": answer.ruled_out, "no_place": solid.homeless(case),
            "methods": solid.simple_methods(case), "app_moved": solid.ask_packvision(case, verify),
            "check": model.check(answer.layout, verify)}


@router.post("/case")
def research_case(body: CaseRequest) -> dict:
    """Make one random case and give it to every method. The page asks for them one by one, so it can stop at any time."""
    name = f"{body.full}-{body.wrong}-{body.kind}-{body.n}"
    row = {"id": name, "full": body.full, "wrong": body.wrong, "kind": body.kind}
    try:
        case = tray.make_case(body.seed, body.full, body.wrong, body.kind, body.n, verify)
    except tray.TooSlow:
        return row | {"timeout": True}
    started = perf_counter()
    app = flat.ask_packvision(case, verify)
    app_ms = round(1000 * (perf_counter() - started))
    started = perf_counter()
    exact = flat.solve(case, seconds=15, shortest=False)
    exact_ms = round(1000 * (perf_counter() - started))
    methods = flat.simple_methods(case, seconds=15)
    return row | {
        "timeout": app is None or exact is None or not exact.proven or None in methods.values(),
        "plan": case.plan, "loaded": case.loaded, "wrong_items": case.wrong,
        "exact": len(exact.moved) if exact and exact.proven else None, "exact_ms": exact_ms,
        "packvision": app and len(app.moved), "proven": bool(app and app.proven), "app_ms": app_ms,
        "moved": app and app.moved, "layout": app and app.layout, "distance": app and app.distance,
        "valid": bool(app and flat.Model(case).check(app.layout, verify).valid), **methods}


@router.post("/shipping")
def compare_shipping(body: ShippingRequest) -> list[dict]:
    """Every combination of cartons with its price and the fewest trips. The page adds the price of the trips."""
    cartons = [shipping.Carton(c.name, c.length, c.width, c.price_cents) for c in body.cartons]
    result = []
    for c in shipping.combinations_of(body.orders, cartons, body.floor):
        sizes = [(cartons[i].length, cartons[i].width) for i in c.choice]
        checked = c.trips is not None and verify_floor(body.floor, sizes, c.trips).valid
        if c.trips is not None and not checked:
            raise ApiError(500, "CHECK_FAILED", "An arrangement did not pass the independent check, so nothing is shown.")
        result.append({"choice": c.choice, "cartons_cents": c.cartons_cents, "trips": c.trips, "checked": checked})
    return result
