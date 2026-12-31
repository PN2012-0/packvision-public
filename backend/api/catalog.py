"""Routes for products and box types. Saved plans keep their own copies, so every edit is safe."""
from fastapi import APIRouter, Request

from backend.api.deps import complete_old_plans, store
from backend.api.errors import ApiError
from backend.models import BoxType, Order, Product

router = APIRouter(prefix="/api")
MAX_PRODUCT_ID = 56  # leaves room for the unit number in ids such as mug#2


def require_new_name(record: Product | BoxType, request: Request) -> None:
    if any(x.id != record.id and x.name.strip().casefold() == record.name.strip().casefold()
           for x in store(request).list(type(record))):
        kind = "PRODUCT" if isinstance(record, Product) else "BOX"
        raise ApiError(409, f"{kind}_NAME_EXISTS", f"“{record.name}” is already in the list. Choose another name.")


@router.get("/products")
def products(request: Request) -> list[Product]:
    return store(request).list(Product)


@router.post("/products", status_code=201)
def add_product(product: Product, request: Request) -> Product:
    if "#" in product.id or len(product.id) > MAX_PRODUCT_ID:
        raise ApiError(422, "INVALID_PRODUCT_ID",
                       f"A product id cannot contain '#' and has at most {MAX_PRODUCT_ID} characters.")
    if store(request).get(Product, product.id):
        raise ApiError(409, "PRODUCT_EXISTS", f"Product '{product.id}' already exists.")
    require_new_name(product, request)
    store(request).insert(product)
    return product


def find_product(product_id: str, request: Request) -> Product:
    found = store(request).get(Product, product_id)
    if found is None:
        raise ApiError(404, "PRODUCT_NOT_FOUND", f"No product with id '{product_id}'.")
    return found


@router.put("/products/{product_id}")
def change_product(product_id: str, product: Product, request: Request) -> Product:
    """Orders use the new values. Plans made with another size, weight or rule become outdated."""
    if product.id != product_id:
        raise ApiError(422, "ID_MISMATCH", "The product id in the address and in the body differ.")
    find_product(product_id, request)
    require_new_name(product, request)
    complete_old_plans(request)
    store(request).replace(product)
    return product


@router.delete("/products/{product_id}")
def delete_product(product_id: str, request: Request) -> dict[str, str]:
    name = find_product(product_id, request).name
    users = [o.name or "an order without a name" for o in store(request).list(Order)
             if any(line.product_id == product_id for line in o.lines)]
    if users:
        raise ApiError(409, "PRODUCT_IN_USE", f"“{name}” is used in: {', '.join(users)}. "
                                              "Remove it from those orders first.")
    complete_old_plans(request)
    store(request).delete(Product, product_id)
    return {"deleted": product_id}


@router.get("/boxes")
def boxes(request: Request) -> list[BoxType]:
    return store(request).list(BoxType)


def check_box(box: BoxType, request: Request) -> None:
    if any(outer < inner for outer, inner in zip(box.outer_mm, box.inner_mm)):
        raise ApiError(422, "INVALID_BOX", "A box cannot be smaller outside than inside.")
    require_new_name(box, request)


@router.post("/boxes", status_code=201)
def add_box(box: BoxType, request: Request) -> BoxType:
    if store(request).get(BoxType, box.id):
        raise ApiError(409, "BOX_EXISTS", f"Box '{box.id}' already exists.")
    check_box(box, request)
    store(request).insert(box)
    return box


def find_box(box_id: str, request: Request) -> BoxType:
    found = store(request).get(BoxType, box_id)
    if found is None:
        raise ApiError(404, "BOX_TYPE_NOT_FOUND", f"No box type with id '{box_id}'.")
    return found


@router.put("/boxes/{box_id}")
def change_box(box_id: str, box: BoxType, request: Request) -> BoxType:
    if box.id != box_id:
        raise ApiError(422, "ID_MISMATCH", "The box id in the address and in the body differ.")
    find_box(box_id, request)
    check_box(box, request)
    complete_old_plans(request)
    store(request).replace(box)
    return box


@router.delete("/boxes/{box_id}")
def delete_box(box_id: str, request: Request) -> dict[str, str]:
    find_box(box_id, request)
    complete_old_plans(request)
    store(request).delete(BoxType, box_id)
    return {"deleted": box_id}
