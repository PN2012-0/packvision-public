"""Which layers a worker has finished. Used by the instructions and by both photo checks."""
from typing import Literal

from fastapi import Request

from backend.api.deps import now, store
from backend.models import LayerDone, Progress


def box_key(plan_id: str, box: int) -> str:
    return f"{plan_id}-box{box}"


def trip_key(load_id: str, trip: int) -> str:
    return f"{load_id}-trip{trip}"


def read(key: str, request: Request) -> Progress:
    return store(request).get(Progress, key) or Progress(id=key)


def set_layer(key: str, layer: int, done: bool, how: Literal["by_eye", "photo"], request: Request) -> Progress:
    """Finishing a layer finishes the ones before it. Undoing a layer undoes the ones after it."""
    old = {d.layer: d for d in read(key, request).done}
    if done:
        for n in range(layer + 1):
            if n not in old or n == layer and how == "photo":
                old[n] = LayerDone(layer=n, how=how if n == layer else "by_eye", at=now())
    else:
        old = {n: d for n, d in old.items() if n < layer}
    made = Progress(id=key, done=[old[n] for n in sorted(old)])
    if not store(request).insert(made):
        store(request).replace(made)
    return made
