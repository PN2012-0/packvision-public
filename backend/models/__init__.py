"""Shared data contract. Existing fields stay as they are; add new ones with a default.

Units: whole millimetres, whole grams, whole cents.
Axes: x = length, y = width, z = up (right-handed), origin at the inside bottom corner.
"""
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

Id = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_#-]+$")]
Name = Annotated[str, Field(min_length=1, max_length=120)]
Code = Annotated[str, Field(max_length=60)]
Positive = Annotated[StrictInt, Field(gt=0, le=100_000_000)]
NonNegative = Annotated[StrictInt, Field(ge=0, le=100_000_000)]
Size = tuple[Positive, Positive, Positive]
Position = tuple[NonNegative, NonNegative, NonNegative]


class Contract(BaseModel):
    """Unknown fields are errors, so a misspelled field cannot pass silently."""

    model_config = ConfigDict(extra="forbid")


class Claim(StrEnum):
    """What has been proven about box price. Shown only for plans that pass verification."""

    # No cheaper box, or combination of boxes, can hold the order.
    PROVEN_OPTIMAL = "proven_optimal"
    # The plan works; a cheaper one may exist.
    FEASIBLE = "feasible"
    # At least one item fits in no box that is in stock.
    PROVEN_INFEASIBLE = "proven_infeasible"
    # No plan was found, and nothing is proven.
    NOT_FOUND = "not_found"


Shape = Literal["box", "book", "can", "tube", "bottle", "mug", "ball", "plate", "lamp", "bag"]
NAMES: dict[str, Shape] = {
    "book": "book", "books": "book", "novel": "book", "notebook": "book", "magazine": "book", "mug": "mug", "mugs": "mug",
    "cup": "mug", "lamp": "lamp", "lamps": "lamp", "bottle": "bottle", "bottles": "bottle", "wine": "bottle", "can": "can",
    "cans": "can", "jar": "can", "tin": "can", "ball": "ball", "balls": "ball", "football": "ball", "basketball": "ball",
    "plate": "plate", "plates": "plate", "bowl": "plate", "tube": "tube", "poster": "tube", "bag": "bag", "pillow": "bag",
    "cushion": "bag", "kit": "bag"}


def shape_named(name: str) -> Shape:
    """The shape that the last word of a name suggests: "Desk lamp" is a lamp."""
    return NAMES.get((name.split(",")[0].split("(")[0].split() or [""])[-1].lower(), "box")


class Product(Contract):
    id: Id
    name: Name
    size_mm: Size
    weight_g: Positive
    keep_upright: bool = False
    fragile: bool = False
    color: Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")] = "#4f7cac"
    code: Code = ""  # the business's own product number
    allow_rotation: bool = True  # False: packed exactly as measured, not even turned on its base
    max_on_top_g: NonNegative | None = None  # from earlier versions, see below
    shape: Shape = "box"  # how it is drawn. It is always packed as the block that surrounds it

    @model_validator(mode="after")
    def _limit_means_fragile(self):
        """Earlier versions had a weight limit per product. Such a product is now simply fragile."""
        if self.max_on_top_g is not None:
            self.fragile, self.max_on_top_g = True, None
        return self

    @model_validator(mode="after")
    def _shape_from_name(self):
        """Products from before version 7 have no shape. A shape that someone chose is never changed."""
        if "shape" not in self.model_fields_set:
            self.shape = shape_named(self.name)
        return self


class BoxType(Contract):
    id: Id
    name: Name
    inner_mm: Size
    outer_mm: Size
    tare_g: NonNegative
    max_load_g: Positive
    price_cents: NonNegative
    stock: NonNegative
    code: Code = ""
    max_on_top_g: NonNegative | None = None  # total weight that may stand on the closed box. None: calculated


class Vehicle(Contract):
    id: Id
    name: Name
    inner_mm: Size
    max_load_g: Positive
    fixed_cents: NonNegative
    cents_per_km: NonNegative
    code: Code = ""  # number plate or container number
    stacking: bool = True  # False: every box stands on the floor
    max_height_mm: Positive | None = None  # boxes may not reach higher than this. None: up to the roof


class OrderLine(Contract):
    product_id: Id
    quantity: Annotated[StrictInt, Field(gt=0, le=500)]


class Order(Contract):
    id: Id
    lines: Annotated[list[OrderLine], Field(min_length=1)]
    stop: NonNegative = 0
    distance_km: NonNegative = 0
    name: Name | None = None  # None: saved before orders had names
    sample: bool = False  # built-in example: cannot be changed or deleted
    version: Positive = 1  # goes up with every saved change
    created_at: str | None = None
    updated_at: str | None = None


class Placement(Contract):
    item_id: Id
    position_mm: Position
    size_mm: Size  # size along x, y, z after rotation
    orientation: Literal["lwh", "lhw", "wlh", "whl", "hlw", "hwl"]
    step: Positive


class Check(Contract):
    name: Name
    passed: bool
    item_ids: list[Id] = []
    detail: str = ""


class Verification(Contract):
    valid: bool
    checks: list[Check]


class BoxOption(Contract):
    """What happens if the whole order goes into one kind of box."""

    box_type_id: Id
    status: Literal["fits", "several", "too_small", "not_found"]
    count: NonNegative = 0  # boxes of this kind needed
    in_stock: NonNegative | None = None  # None: a standard size, not a box the business owns
    space_used: float = 0  # items' volume over the boxes' inside volume
    cost_cents: NonNegative | None = None
    chosen: bool = False
    reason: str


class Shortage(Contract):
    box_type_id: Id
    needed: Positive
    in_stock: NonNegative


class PackedBox(Contract):
    box_type_id: Id
    placements: list[Placement]


class PackingPlan(Contract):
    id: Id
    order_id: Id | None = None
    parent_plan_id: Id | None = None
    boxes: list[PackedBox]
    method: Literal["sample", "heuristic", "cpsat", "replan"]
    claim: Claim | None = None  # None: nothing is claimed about this plan
    solve_ms: NonNegative | None = None
    cost_cents: NonNegative | None = None
    verification: Verification | None = None  # None: not checked
    notes: list[str] = []  # plain explanations for people, never used by code
    # Copies from the moment of packing, so later edits do not change this plan. None: a plan from an
    # earlier version, and nothing it uses has changed since.
    order_lines: list[OrderLine] | None = None
    products: list[Product] | None = None  # the products in the order
    box_types: list[BoxType] | None = None  # every box type that could be chosen
    created_at: str | None = None
    options: list[BoxOption] = []  # the box kinds that were compared
    shortage: list[Shortage] = []  # boxes that would have to be bought to pack this order
    fragile_apart: bool = False  # True: fragile items do not share a box with other items


class StandardBox(Contract):
    """A common carton size that suppliers sell."""

    id: Id
    name: Name
    inches: tuple[float, float, float]
    inner_mm: Size


class RecommendationRequest(Contract):
    order_id: Id


class Recommendation(Contract):
    """Which standard carton suits an order, before the business has chosen its own boxes."""

    order_id: Id
    boxes: list[StandardBox]
    options: list[BoxOption]
    chosen: StandardBox | None = None
    count: NonNegative = 0
    packed: list[PackedBox] = []
    products: list[Product] = []
    message: str


class PackingRequest(Contract):
    order_id: Id
    time_limit_s: Annotated[float, Field(ge=0, le=60)] = 10  # for the CP-SAT stage
    fragile_apart: bool = True  # give fragile items their own box when there are enough boxes


class Job(Contract):
    id: Id
    state: Literal["queued", "running", "done", "failed"]
    result_id: Id | None = None
    error: str | None = None
    progress: str | None = None


class MarkerMap(Contract):
    """One printed marker stuck to the middle of one side of an item."""

    marker_id: Annotated[StrictInt, Field(ge=0, le=249)]
    item_id: Id
    # The side it is on, in the item's own axes: x = length, y = width, z = height.
    face: Literal["+x", "-x", "+y", "-y", "+z", "-z"]
    top_edge: Literal["l", "w", "h"]  # the item side that the marker's top edge points along


class ScanSetup(Contract):
    """How the box and its items are labelled. One per plan, saved under the plan's id."""

    id: Id
    marker_mm: Annotated[StrictInt, Field(ge=20, le=130)] = 40  # printed black square
    corner_gap_mm: Annotated[StrictInt, Field(ge=10, le=300)] = 40  # opening corner to marker centre, along x and y
    camera_height_mm: Annotated[StrictInt, Field(ge=200, le=5000)] | None = None  # lens above the rim
    tolerance_mm: Annotated[StrictInt, Field(ge=5, le=100)] = 20
    camera_error: Annotated[float, Field(ge=0.01, le=0.2)] = 0.05  # how exactly the camera height was measured
    markers: Annotated[list[MarkerMap], Field(max_length=246)]


class ScanItem(Contract):
    item_id: Id
    # Confirmed errors: misplaced, wrong_orientation, missing, unexpected.
    # Not enough evidence: uncertain, not_visible, wrong_level_suspected.
    status: Literal[
        "correct", "misplaced", "wrong_orientation", "missing", "unexpected",
        "uncertain", "not_visible", "wrong_level_suspected",
    ]
    marker_id: int | None = None
    expected_mm: tuple[float, float] | None = None  # centre of the item, seen from above
    seen_mm: tuple[float, float] | None = None  # x and y only: height is not measured
    offset_mm: float | None = None
    uncertainty_mm: float | None = None
    turned: bool | None = None  # True: length and width are swapped compared with the plan
    angle_deg: float | None = None  # away from the plan; half a turn counts as none
    level_ok: bool | None = None  # False: the marker's size does not match the planned height
    confidence: Annotated[float, Field(ge=0, le=1)]  # rule-based score, not a probability
    detail: str = ""


class ScanReport(Contract):
    id: Id
    plan_id: Id
    box_index: NonNegative
    layer: NonNegative
    items: list[ScanItem]
    created_at: str
    source: Literal["upload", "camera", "simulated"]
    markers_seen: list[int]
    reference_seen: list[int]
    fit_error_mm: float  # how well the reference markers match their expected places
    camera_height_mm: tuple[float, float]  # range used, lens above the rim
    warnings: list[str] = []


class ScanLayer(Contract):
    index: NonNegative
    z_mm: NonNegative  # height of the surface these items stand on
    item_ids: list[Id]
    scanned: bool


class ScanSummary(Contract):
    """Everything known about one box from all its scans."""

    plan_id: Id
    box_index: NonNegative
    status: Literal["not_started", "incomplete", "errors", "uncertain", "verified"]
    message: str
    layers: list[ScanLayer]
    items: list[ScanItem]
    latest: ScanReport | None = None


class SimulatedChange(Contract):
    """A deliberate difference between the plan and a simulated photo."""

    item_id: Id
    change: Literal["missing", "moved", "turned", "covered", "wrong_marker"]


class SimulatedPhotoRequest(Contract):
    layer: NonNegative
    changes: Annotated[list[SimulatedChange], Field(max_length=20)] = []
    seed: Annotated[StrictInt, Field(ge=0, le=1_000_000)] = 0


class RecoveryRequest(Contract):
    locked: list[Id] = []  # items that must stay where they are
    unavailable: list[Id] = []  # items that are lost or broken


class Move(Contract):
    item_id: Id
    action: Literal["remove", "place"]
    from_mm: Position | None = None  # None: not in the box, or its place is unknown
    to_mm: Position | None = None
    size_mm: Size | None = None  # after rotation, at the destination (or before removal)
    orientation: str | None = None
    reason: str


class MovePlan(Contract):
    """Recovery of one box. Saved under its own id."""

    id: Id
    old_plan_id: Id
    box_index: NonNegative
    new_plan_id: Id | None  # None: no valid recovery was found
    outcome: Literal["nothing_to_do", "recovered", "impossible", "not_found"]
    message: str
    physical: list[Placement]  # where the loaded items are now, as far as the scans show
    kept: list[Id]  # seen by a scan and left where they are
    assumed: list[Id] = []  # not confirmed by any scan, taken to be where the plan says
    moves: list[Move]
    items_moved: NonNegative  # loaded items that must be lifted out
    fewest_proven: bool  # every way of moving fewer items was ruled out
    notes: list[str] = []


class LoadUnit(Contract):
    """One packed box as the vehicle sees it."""

    id: Id
    plan_id: Id | None  # None: someone typed how many boxes there are
    box_type_id: Id
    size_mm: Size  # outside size, as packed: boxes stay upright
    weight_g: Positive  # box and contents
    stop: NonNegative
    box_index: NonNegative | None = None  # position in its packing plan, from 0
    max_on_top_g: NonNegative | None = None
    fragile: bool = False  # something fragile is inside
    order_name: Annotated[str, Field(max_length=120)] = ""  # for typed boxes

    @property
    def group(self) -> str:
        """Boxes of one group belong to one order and must travel together."""
        return self.plan_id or (f"order {self.order_name.strip().casefold()}" if self.order_name.strip() else self.id)


class LeftOut(Contract):
    unit_id: Id
    reason: str


class LoadSource(Contract):
    plan_id: Id
    stop: Annotated[StrictInt, Field(ge=1, le=99)] = 1


class LoadBoxes(Contract):
    """Closed boxes of one kind, typed in by hand instead of taken from a packing plan."""

    box_type_id: Id
    count: Annotated[StrictInt, Field(ge=1, le=200)]
    weight_g: Positive | None = None  # one box with its contents. None: as heavy as the box allows
    order_name: Annotated[str, Field(max_length=120)] = ""  # boxes with the same name travel together
    stop: Annotated[StrictInt, Field(ge=1, le=99)] = 1
    fragile: bool = False


class LoadRequest(Contract):
    vehicle_id: Id
    sources: Annotated[list[LoadSource], Field(max_length=50)] = []
    boxes: Annotated[list[LoadBoxes], Field(max_length=50)] = []
    distance_km: NonNegative = 0
    one_trip: bool = False  # False: as many trips as needed
    accept_left_out: bool = False  # True: go ahead without the boxes that do not fit


class CostSettings(Contract):
    """Assumptions entered by people. None of them is measured."""

    id: Literal["costs"] = "costs"
    filler_cents_per_litre: Annotated[float, Field(ge=0, le=10_000)] = 2.0
    handling_cents_per_box: NonNegative = 50
    handling_cents_per_item: NonNegative = 10


class CostBreakdown(Contract):
    boxes_cents: NonNegative
    filler_cents: NonNegative
    handling_cents: NonNegative
    vehicle_fixed_cents: NonNegative
    distance_cents: NonNegative
    total_cents: NonNegative
    filler_litres: float  # empty space in the boxes, calculated from the plan


class VehicleLoad(Contract):
    """Boxes in one vehicle trip, in loading order. The door is at the far end of x."""

    placements: list[Placement]
    space_used: float  # share of the vehicle's volume
    weight_used: float  # share of its weight limit
    layers: list[list[Id]] = []  # boxes from the front wall to the door, one wall of boxes at a time
    centre_mm: tuple[float, float, float] | None = None  # centre of gravity of the boxes


class LoadPlan(Contract):
    id: Id
    created_at: str
    vehicle: Vehicle  # a copy, so later edits do not change this plan
    units: list[LoadUnit]
    trips: list[VehicleLoad]
    not_loaded: list[Id] = []
    distance_km: NonNegative
    settings: CostSettings
    costs: CostBreakdown | None = None  # None: not everything could be loaded
    solve_ms: NonNegative
    verification: Verification | None = None
    notes: list[str] = []
    left_out: list[LeftOut] = []  # why each box in not_loaded stays behind
    partial: bool = False  # someone chose to go ahead without the boxes in not_loaded
    sent_before: list[LoadUnit] = []  # boxes of these orders that already left with another shipment
    parent_load_id: Id | None = None  # the load this one corrects
    typed: list[LoadBoxes] = []  # boxes that were typed in
    box_types: list[BoxType] = []  # copies of the kinds of box used by `typed`


class LayerDone(Contract):
    layer: NonNegative
    how: Literal["by_eye", "photo"]
    at: str


class Progress(Contract):
    """Which layers a worker has finished, in one box of a plan or one trip of a load."""

    id: Id
    done: list[LayerDone] = []


class GuideStep(Contract):
    number: Positive
    item_id: Id
    name: str
    size_mm: Size
    position_mm: Position
    where: str
    turn: str
    warning: str = ""
    orientation: str = "lwh"


class GuideLayer(Contract):
    index: NonNegative
    title: str
    steps: list[GuideStep]
    check: list[str]
    done: LayerDone | None = None


class Guide(Contract):
    """Instructions for a worker, written from the saved positions."""

    kind: Literal["box", "vehicle"]
    title: str
    inner_mm: Size
    prepare: list[str]
    layers: list[GuideLayer]
    finish: list[str]
    colors: dict[str, str] = {}
    shapes: dict[str, Shape] = {}  # of the items in a box
    orders: dict[str, NonNegative] = {}  # vehicle: which order of the load each box belongs to, from 0


class LoadScanItem(Contract):
    unit_id: Id
    name: str
    status: Literal["correct", "misplaced", "wrong_orientation", "missing", "unexpected", "uncertain", "not_visible"]
    detail: str
    seen_mm: tuple[float, float] | None = None  # across from the left wall, up from the floor: middle of the box
    uncertainty_mm: float | None = None
    marker_id: int | None = None


class LoadScanSetup(Contract):
    """Markers on the door frame and on the boxes. One per vehicle load."""

    id: Id
    marker_mm: Annotated[StrictInt, Field(ge=40, le=130)] = 100
    corner_gap_mm: Annotated[StrictInt, Field(ge=10, le=300)] = 80
    camera_mm: Annotated[StrictInt, Field(ge=500, le=5000)] = 2000  # lens to the door opening
    tolerance_mm: Annotated[StrictInt, Field(ge=20, le=100)] = 80


class LoadScan(Contract):
    """One photo from the door, compared with the plan."""

    id: Id
    load_id: Id
    trip: NonNegative
    layer: NonNegative
    created_at: str
    source: Literal["upload", "camera", "simulated"]
    status: Literal["matches", "errors", "uncertain"]
    message: str
    items: list[LoadScanItem]
    warnings: list[str] = []


class LoadCorrection(Contract):
    outcome: Literal["nothing_to_do", "put_back", "new_plan"]
    message: str
    steps: list[str]
    moved: NonNegative  # loaded boxes that have to be lifted
    load_id: Id  # the plan to follow from here
    notes: list[str] = []


class Shipment(Contract):
    """A vehicle load that has left. Holds everything the business figures need."""

    id: Id
    load_id: Id
    created_at: str
    vehicle: str
    orders: list[Id]
    order_names: list[str]
    trips: NonNegative
    units: list[LoadUnit]
    left_out: NonNegative = 0
    boxes: dict[str, int]  # box type id -> boxes used
    box_names: dict[str, str]
    items: NonNegative
    boxes_cents: NonNegative
    total_cents: NonNegative
    box_space_used: float | None  # None: nobody entered what is in the boxes
    vehicle_space_used: float
    vehicle_weight_used: float
    single_type_cents: NonNegative | None = None  # estimate: the same orders using only one kind of box
    layers_by_eye: NonNegative = 0
    layers_by_photo: NonNegative = 0


class UncheckedPart(Contract):
    """A box or a vehicle trip that nobody has confirmed completely."""

    kind: Literal["box", "trip"]
    id: Id  # the plan of the box, or the load of the trip
    part: NonNegative  # position of the box in its plan, or of the trip in the load, from 0
    name: str
    order_name: str = ""
    problem: Literal["not_checked", "partly_checked", "practice_only", "mistakes"]
    layers: Positive
    layers_done: NonNegative


class ShipmentCheck(Contract):
    """What was confirmed, by eye or by photo, before a load leaves."""

    load_id: Id
    parts: NonNegative  # boxes and trips that can be checked
    unchecked: list[UncheckedPart]
    typed_boxes: NonNegative  # entered by hand, so there is no packing plan to check them against


class Measurement(Contract):
    """Two sides of a flat rectangle, measured in one photo next to a printed marker."""

    marker_mm: Positive
    corners_px: list[tuple[float, float]] | None  # None: the outline was not found, so a person marks it
    outline: Literal["automatic", "by_hand", "not_found"]
    sides_mm: tuple[float, float] | None = None
    error_mm: tuple[float, float] | None = None
    confidence: Literal["good", "rough", "insufficient"]
    message: str


class StudyRequest(Contract):
    """Compare three packing methods, on one saved order or on generated orders."""

    name: Name = "Experiment"
    order_id: Id | None = None
    sizes: Annotated[list[Annotated[StrictInt, Field(ge=1, le=60)]], Field(max_length=8)] = [4, 8, 16, 30]
    mixes: Annotated[list[Literal["mixed", "one_product", "bulky"]], Field(max_length=3)] = ["mixed", "bulky"]
    repeats: Annotated[StrictInt, Field(ge=1, le=5)] = 2
    seed: Annotated[StrictInt, Field(ge=0, le=1_000_000)] = 1
    vehicle_id: Id
    distance_km: NonNegative = 100
    time_limit_s: Annotated[float, Field(ge=0, le=30)] = 3


class MethodResult(Contract):
    method: Literal["one_per_box", "first_fit", "packvision"]
    ok: bool  # packed, verified and loaded
    problem: str = ""
    boxes: NonNegative = 0
    trips: NonNegative = 0
    costs: CostBreakdown | None = None
    space_used: float = 0  # items' volume over the boxes' inside volume
    vehicle_space_used: float = 0
    vehicle_weight_used: float = 0
    pack_ms: float = 0  # measured on this computer
    claim: Claim | None = None


class StudyCase(Contract):
    id: Id
    items: Positive
    mix: str
    seed: NonNegative
    lines: list[OrderLine]
    results: list[MethodResult]


class Study(Contract):
    """One saved experiment, with copies of everything needed to repeat it."""

    id: Id
    created_at: str
    complete: bool
    request: StudyRequest
    products: list[Product]
    boxes: list[BoxType]
    vehicle: Vehicle
    settings: CostSettings
    machine: str
    code_version: str
    cases: list[StudyCase]
    order_name: Name | None = None  # when one saved order was compared


class MethodSummary(Contract):
    method: Literal["one_per_box", "first_fit", "packvision"]
    cases: NonNegative  # cases that every method completed, so totals are comparable
    boxes: NonNegative
    trips: NonNegative
    boxes_cents: NonNegative
    total_cents: NonNegative
    space_used: float
    vehicle_space_used: float
    vehicle_weight_used: float
    median_ms: float
    slowest_ms: float
    saving_cents: int  # against one item per box; negative means dearer
    saving_share: float


class StudyReport(Contract):
    study: Study
    methods: list[MethodSummary]
    left_out: NonNegative  # cases some method could not complete


class ExperimentRun(Contract):
    id: Id
    seed: StrictInt
    settings: dict[str, int | float | str | bool]
    method: Name
    time_limit_s: Annotated[float, Field(gt=0)]
    results: dict[str, int | float | str | bool | None]
    machine: str
    code_version: str


class BenchmarkRequest(Contract):
    preset: Literal["quick", "full"] = "quick"


class Benchmark(Contract):
    """One saved benchmark: every case, including those that ran out of time."""

    id: Id
    created_at: str
    complete: bool  # False if it was stopped early
    machine: str
    python: str
    ortools: str
    workers: Positive
    time_limit_s: Annotated[float, Field(gt=0)]
    app_item_limit: Positive
    runs: list[ExperimentRun]


class SizeSummary(Contract):
    items: Positive
    cases: Positive
    proven: NonNegative  # cheapest box proven, or no box proven able to hold the order
    feasible: NonNegative  # a layout was found, but a cheaper box was not ruled out
    timed_out: NonNegative  # neither a layout nor a proof
    cpsat_median_s: float
    cpsat_slowest_s: float
    heuristic_median_s: float
    cpsat_cheaper: NonNegative
    same_price: NonNegative
    heuristic_cheaper: NonNegative
    peak_memory_mb: float | None = None


class BenchmarkReport(Contract):
    benchmark: Benchmark
    sizes: list[SizeSummary]
    practical_limit: Positive | None = None  # None: even the smallest size fell short
