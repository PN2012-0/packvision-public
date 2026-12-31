"""Routes for sample orders and people's own orders. Every page uses this one list."""
from threading import Lock

from fastapi import APIRouter, Request

from backend.api.deps import complete_old_plans, find_order, now, quantities, store
from backend.api.errors import ApiError
from backend.models import Order, OrderLine, Product

router = APIRouter(prefix="/api/orders")
MAX_ITEMS = 200  # physical units in one order
changing = Lock()  # a check and the save that follows it must not mix with another change


def cleaned(order: Order, request: Request) -> Order:
    """Merge repeated products, tidy the name, and refuse contents that cannot be packed."""
    if order.sample:
        raise ApiError(422, "SAMPLE_NOT_ALLOWED", "Only PackVision's own examples can be sample orders.")
    counts = quantities(order.lines)
    unknown = sorted(counts.keys() - {p.id for p in store(request).list(Product)})
    if unknown:
        raise ApiError(422, "UNKNOWN_PRODUCT", f"Unknown products: {', '.join(unknown)}.", unknown)
    if sum(counts.values()) > MAX_ITEMS:
        raise ApiError(422, "TOO_MANY_ITEMS", f"An order can have at most {MAX_ITEMS} items.")
    name = order.name
    if name is not None:
        name = " ".join(name.split())
        if not name:
            raise ApiError(422, "ORDER_NAME_REQUIRED", "Give the order a name.")
        if any(o.id != order.id and o.name and o.name.casefold() == name.casefold()
               for o in store(request).list(Order)):
            raise ApiError(409, "ORDER_NAME_EXISTS", f"There is already an order named “{name}”. Choose another name.")
    return order.model_copy(update={
        "name": name, "lines": [OrderLine(product_id=i, quantity=n) for i, n in counts.items()]})


def own_order(order_id: str, request: Request) -> Order:
    order = find_order(order_id, request)
    if order.sample:
        raise ApiError(409, "SAMPLE_PROTECTED",
                       "Sample orders cannot be changed or deleted. Save a copy under your own name instead.")
    return order


@router.get("")
def orders(request: Request) -> list[Order]:
    return store(request).list(Order)


@router.get("/{order_id}")
def one_order(order_id: str, request: Request) -> Order:
    return find_order(order_id, request)


@router.post("", status_code=201)
def add_order(order: Order, request: Request) -> Order:
    with changing:
        if store(request).get(Order, order.id):
            raise ApiError(409, "ORDER_EXISTS", f"Order '{order.id}' already exists.")
        time = now()
        order = cleaned(order, request).model_copy(update={"version": 1, "created_at": time, "updated_at": time})
        store(request).insert(order)
    return order


@router.put("/{order_id}")
def change_order(order_id: str, order: Order, request: Request) -> Order:
    """Save new contents or a new name. The version must be the one that was read, so no change is lost."""
    if order.id != order_id:
        raise ApiError(422, "ID_MISMATCH", "The order id in the address and in the body differ.")
    with changing:
        saved = own_order(order_id, request)
        if order.version != saved.version:
            raise ApiError(409, "ORDER_CHANGED",
                           "This order was changed in another window. Press “Undo changes” to load the latest version, then make your change.")
        if order.name is None:
            raise ApiError(422, "ORDER_NAME_REQUIRED", "Give the order a name.")
        order = cleaned(order, request).model_copy(update={
            "version": saved.version + 1, "created_at": saved.created_at, "updated_at": now()})
        complete_old_plans(request)
        store(request).replace(order)
    return order


@router.delete("/{order_id}")
def delete_order(order_id: str, request: Request) -> dict[str, str]:
    """Delete one of the person's own orders. Its packing plans, scans and loads stay in the database."""
    with changing:
        own_order(order_id, request)
        complete_old_plans(request)
        store(request).delete(Order, order_id)
    return {"deleted": order_id}
