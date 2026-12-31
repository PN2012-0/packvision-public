"""Lookups shared by the route files."""
from collections import Counter
from datetime import datetime
from typing import Literal
from uuid import uuid4

from fastapi import Request, UploadFile

from backend.api.errors import ApiError
from backend.db.store import Store
from backend.models import BoxType, Order, OrderLine, PackingPlan, Product
from backend.models.strength import FLAT_TOP
from backend.vision import markers

MAX_UPLOAD = 10 * 1024 * 1024


DEMO_COOKIE = "packvision_demo"


def in_demo(request: Request) -> bool:
    return request.cookies.get(DEMO_COOKIE) == "1"


def place(request: Request):
    """Where the data is: the app itself, or the visitor's own copy on a public website (see online.py)."""
    return getattr(request.state, "visitor", None) or request.app.state


def store(request: Request) -> Store:
    """The business's own data, or the separate example data while the guided demo runs."""
    return place(request).demo_store if in_demo(request) else place(request).store


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


def now() -> str:
    return datetime.now().astimezone().isoformat()


def find_order(order_id: str, request: Request) -> Order:
    order = store(request).get(Order, order_id)
    if order is None:
        raise ApiError(404, "ORDER_NOT_FOUND", f"No order with id '{order_id}'.")
    return order


def find_plan(plan_id: str, request: Request) -> PackingPlan:
    found = store(request).get(PackingPlan, plan_id)
    if found is None:
        raise ApiError(404, "PLAN_NOT_FOUND", f"No plan with id '{plan_id}'.")
    return found


def packed_order(plan: PackingPlan, request: Request) -> Order:
    """The order as it was when this plan was made, even if it was changed or deleted since."""
    if plan.order_lines is None:
        return find_order(plan.order_id, request)
    return Order(id=plan.order_id, lines=plan.order_lines)


def plan_products(plan: PackingPlan, request: Request) -> dict[str, Product]:
    """Products as they were when this plan was made."""
    return {p.id: p for p in store(request).list(Product)} | {p.id: p for p in plan.products or []}


def plan_boxes(plan: PackingPlan, request: Request) -> dict[str, BoxType]:
    """Box types as they were when this plan was made. The boxes it uses count as in stock."""
    boxes = {b.id: b for b in store(request).list(BoxType)} | {b.id: b for b in plan.box_types or []}
    used = Counter(b.box_type_id for b in plan.boxes)
    return {i: b.model_copy(update={"stock": max(b.stock, used[i])}) for i, b in boxes.items()}


def quantities(lines: list[OrderLine]) -> dict[str, int]:
    total: dict[str, int] = {}
    for line in lines:
        total[line.product_id] = total.get(line.product_id, 0) + line.quantity
    return total


def _shape(x: Product | BoxType | None):
    """Everything that decides whether a packed box is still right. Names, colours and prices do not."""
    if isinstance(x, Product):
        return x.size_mm, x.weight_g, x.keep_upright, x.fragile, x.allow_rotation, FLAT_TOP[x.shape]
    return x and (x.inner_mm, x.outer_mm, x.tare_g, x.max_load_g, x.max_on_top_g)


class Catalog:
    """Current orders, products and boxes, read once to judge many plans."""

    def __init__(self, db: Store):
        self.orders = {o.id: o for o in db.list(Order)}
        self.products = {p.id: p for p in db.list(Product)}
        self.boxes = {b.id: b for b in db.list(BoxType)}

    def outdated(self, plan: PackingPlan) -> Literal["order_deleted", "order_changed", "catalog_changed"] | None:
        """Why the plan no longer fits what is saved now, or None if it is current."""
        order = self.orders.get(plan.order_id)
        if order is None:
            return "order_deleted"
        if plan.order_lines is not None and quantities(plan.order_lines) != quantities(order.lines):
            return "order_changed"
        used = {b.box_type_id for b in plan.boxes}
        if (any(_shape(p) != _shape(self.products.get(p.id)) for p in plan.products or [])
                or any(_shape(b) != _shape(self.boxes.get(b.id)) for b in plan.box_types or [] if b.id in used)):
            return "catalog_changed"
        return None

    def other_boxes(self, plan: PackingPlan) -> bool:
        """True if the choice of boxes or their prices changed, so another plan may now be cheaper."""
        if plan.box_types is None:
            return False
        old = {b.id: b for b in plan.box_types}
        # Boxes that were used up since do not make another choice cheaper.
        return any(b.id not in old or _shape(b) != _shape(old[b.id]) or b.price_cents != old[b.id].price_cents
                   or b.stock > old[b.id].stock for b in self.boxes.values()) or not old.keys() <= self.boxes.keys()


def complete_old_plans(request: Request) -> None:
    """Give plans from earlier versions their own copies. Call this before anything they use changes."""
    now_saved = Catalog(store(request))
    for plan in store(request).list(PackingPlan):
        order = now_saved.orders.get(plan.order_id)
        if order is None or None not in (plan.order_lines, plan.products, plan.box_types):
            continue
        lines = plan.order_lines or order.lines
        products = [now_saved.products[i] for i in quantities(lines) if i in now_saved.products]
        store(request).replace(plan.model_copy(update={
            "order_lines": lines, "products": plan.products or products,
            "box_types": plan.box_types or list(now_saved.boxes.values())}))


def verified_plan(plan_id: str, request: Request) -> PackingPlan:
    """A plan that may be used for scanning, recovery or transport."""
    plan = find_plan(plan_id, request)
    if plan.order_id is None or not plan.boxes or plan.verification is None or not plan.verification.valid:
        raise ApiError(409, "PLAN_NOT_VERIFIED", "Only a plan that passed the independent checks can be used here.")
    return plan


def read_image(image: UploadFile, color: bool = False):
    data = image.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise ApiError(413, "IMAGE_TOO_LARGE", "The image is larger than 10 MB.")
    try:
        return markers.decode_image(data, color)
    except markers.ImageError as e:
        raise ApiError(422, "INVALID_IMAGE", str(e)) from e
