"""Application factory: API under /api, frontend files at /."""
import os
import platform
import sqlite3
from contextlib import asynccontextmanager
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from fastapi import APIRouter, FastAPI, Request, UploadFile
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from backend import __version__
from backend.api import business, catalog, errors, explore, orders, overview, scans, transport, work
from backend.api.deps import find_order, find_plan, place, read_image, store
from backend.api.errors import ApiError
from backend.api.jobs import JobRunner
from backend.api.orders import MAX_ITEMS
from backend.db.store import Store
from backend.experiments.benchmark import PRESETS, load_all, summarize
from backend.models import (BenchmarkReport, BenchmarkRequest, BoxType, Job, PackingPlan, PackingRequest,
                            Product, Verification)
from backend.verifier import verify
from backend.vision import markers

ROOT = Path(__file__).resolve().parents[2]
LIBRARIES = ("fastapi", "numpy", "ortools", "opencv-python")
router = APIRouter(prefix="/api")


def _version(name: str) -> str:
    try:
        return version(name)
    except PackageNotFoundError:  # a server uses opencv-python-headless instead
        return version(f"{name}-headless")


@router.get("/health")
def health(request: Request):
    try:
        store(request).ping()
    except sqlite3.Error as e:
        raise ApiError(503, "DATABASE_UNAVAILABLE", f"Database check failed: {e}") from e
    return {"status": "ok", "version": __version__, "database": "ok",
            "online": getattr(request.app.state, "online", False), "python": platform.python_version(),
            "platform": f"{platform.system()} {platform.machine()}",
            "libraries": {name: _version(name) for name in LIBRARIES}}


@router.post("/packing-jobs", status_code=202)
def start_packing(body: PackingRequest, request: Request) -> Job:
    return place(request).jobs.submit(store(request), find_order(body.order_id, request), body.time_limit_s,
                                      body.fragile_apart)


@router.get("/jobs/{job_id}")
def job(job_id: str, request: Request) -> Job:
    found = place(request).jobs.get(job_id)
    if found is None:
        raise ApiError(404, "JOB_NOT_FOUND", f"No job with id '{job_id}'. Jobs are forgotten on restart.")
    return found


@router.get("/experiments")
def experiments(request: Request) -> dict:
    """Saved benchmarks, newest first, and the one running now."""
    return {"running": place(request).jobs.running_benchmark(),
            "saved": [{"id": b.id, "created_at": b.created_at, "complete": b.complete,
                       "machine": b.machine, "cases": len(b.runs)}
                      for b in load_all(request.app.state.benchmark_folder)]}


@router.post("/experiments", status_code=202)
def start_experiment(body: BenchmarkRequest, request: Request) -> Job:
    started = place(request).jobs.start_benchmark(PRESETS[body.preset])
    if started is None:
        raise ApiError(409, "BENCHMARK_RUNNING", "A benchmark is already running.")
    return started


@router.post("/experiments/stop", status_code=202)
def stop_experiment(request: Request) -> dict[str, bool]:
    """Stop the running benchmark. Finished cases are kept."""
    place(request).jobs.stop_benchmark()
    return {"stopping": True}


@router.get("/experiments/{experiment_id}")
def experiment(experiment_id: str, request: Request) -> BenchmarkReport:
    for benchmark in load_all(request.app.state.benchmark_folder):
        if benchmark.id == experiment_id:
            return summarize(benchmark)
    raise ApiError(404, "EXPERIMENT_NOT_FOUND", f"No benchmark with id '{experiment_id}'.")


@router.post("/verify")
def verify_plan(plan: PackingPlan, request: Request) -> Verification:
    """Check any plan against its order, including a deliberately broken one."""
    if plan.order_id is None:
        raise ApiError(422, "ORDER_REQUIRED", "The plan needs an order_id to be checked against.")
    if sum(len(b.placements) for b in plan.boxes) > 2 * MAX_ITEMS:
        raise ApiError(422, "TOO_MANY_ITEMS", f"A plan can have at most {2 * MAX_ITEMS} placements.")
    return verify(plan, find_order(plan.order_id, request), {p.id: p for p in store(request).list(Product)},
                  {b.id: b for b in store(request).list(BoxType)})


@router.get("/plans/{plan_id}")
def plan(plan_id: str, request: Request) -> PackingPlan:
    return find_plan(plan_id, request)


@router.post("/vision/markers")
def read_markers(image: UploadFile):
    """Camera check: which printed markers are visible in one photo."""
    picture = read_image(image)
    height, width = picture.shape
    return {"width_px": width, "height_px": height, "markers": markers.detect(picture)}


def home(request: Request) -> RedirectResponse:
    """Home has one address, "/". Search engines treat a second one as a different page."""
    query = f"?{request.url.query}" if request.url.query else ""
    return RedirectResponse(f"/{query}", status_code=301, headers={"Cache-Control": "no-cache"})


class Pages(StaticFiles):
    """Browsers ask whether a file changed before they use their copy, so an update never mixes old and new files."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(db_path: Path | None = None, benchmark_folder: Path | None = None, demo_path: Path | None = None,
               more_routes: tuple[APIRouter, ...] = ()) -> FastAPI:
    path = db_path or Path(os.environ.get("PACKVISION_DB", ROOT / "data" / "packvision.db"))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.store = Store(path)
        app.state.store.initialize(samples=False)
        app.state.store.remove_samples()
        app.state.demo_store = Store(demo_path or path.with_name(f"{path.stem}-demo.db"))
        app.state.demo_store.initialize()
        app.state.benchmark_folder = benchmark_folder or ROOT / "benchmarks"
        app.state.jobs = JobRunner(app.state.benchmark_folder)
        yield
        app.state.jobs.close()

    app = FastAPI(title="PackVision", version=__version__, lifespan=lifespan)
    errors.install(app)
    app.include_router(router)
    app.include_router(catalog.router)
    app.include_router(orders.router)
    app.include_router(overview.router)
    app.include_router(scans.router)
    app.include_router(transport.router)
    app.include_router(work.router)
    app.include_router(business.router)
    app.include_router(explore.router)
    for more in more_routes:
        app.include_router(more)
    app.add_api_route("/index.html", home, methods=["GET", "HEAD"], include_in_schema=False)
    app.mount("/", Pages(directory=ROOT / "frontend", html=True), name="frontend")
    return app
