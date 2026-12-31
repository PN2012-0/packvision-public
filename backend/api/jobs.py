"""Runs packing and benchmarks in the background."""
import logging
from collections import OrderedDict
from concurrent.futures import Executor, ThreadPoolExecutor
from datetime import datetime
from functools import partial
from pathlib import Path
from threading import Event, Lock
from uuid import uuid4

from backend.db.store import Store
from backend.experiments.benchmark import Settings, run_benchmark
from backend.experiments.study import run_study
from backend.models import BoxType, Claim, Job, Order, PackingPlan, Product, Study
from backend.packing import pack_order
from backend.verifier import verify

log = logging.getLogger("packvision")
KEEP = 200  # finished jobs remembered; plans themselves are in the database


class JobRunner:
    """One packing job at a time, because the solver already uses several processor cores.

    Benchmarks and studies share a second queue, so packing still works while one runs.
    """

    def __init__(self, benchmark_folder: Path, pools: tuple[Executor, Executor] | None = None,
                 most_seconds: float | None = None):
        """`pools` (packing, measuring) can be shared by several runners. `most_seconds` limits every solver search."""
        self._most_seconds = most_seconds
        self._folder = benchmark_folder
        self._benchmark_id: str | None = None
        self._is_study = False
        self._stop_benchmark = Event()
        self._pool, self._benchmark_pool = pools or (
            ThreadPoolExecutor(max_workers=1, thread_name_prefix="packing"),
            ThreadPoolExecutor(max_workers=1, thread_name_prefix="benchmark"))
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._lock = Lock()

    def submit(self, store: Store, order: Order, time_limit_s: float, fragile_apart: bool = True) -> Job:
        with self._lock:
            job = self._new_job()
        if self._most_seconds is not None:
            time_limit_s = min(time_limit_s, self._most_seconds)
        self._pool.submit(self._run, job.id, store, order, time_limit_s, fragile_apart)
        return job

    def _new_job(self) -> Job:
        job = Job(id=f"job_{uuid4().hex[:12]}", state="queued")
        self._jobs[job.id] = job
        for old in [j.id for j in self._jobs.values() if j.state in ("done", "failed")][:-KEEP]:
            del self._jobs[old]
        return job

    def start_benchmark(self, settings: Settings) -> Job | None:
        """Returns None if a benchmark or study is already running."""
        return self._start_measuring(self._benchmark, settings, is_study=False)

    def start_study(self, store: Store, study: Study) -> Job | None:
        """Returns None if a benchmark or study is already running."""
        return self._start_measuring(partial(self._study, store), study, is_study=True)

    def _start_measuring(self, run, what, is_study: bool) -> Job | None:
        with self._lock:
            if self._benchmark_id:
                return None
            job = self._new_job()
            self._benchmark_id, self._is_study = job.id, is_study
            self._stop_benchmark.clear()
        self._benchmark_pool.submit(run, job.id, what)
        return job

    def running_benchmark(self) -> Job | None:
        with self._lock:
            return self._jobs.get(self._benchmark_id) if self._benchmark_id and not self._is_study else None

    def running_study(self) -> Job | None:
        with self._lock:
            return self._jobs.get(self._benchmark_id) if self._benchmark_id and self._is_study else None

    def stop_benchmark(self) -> None:
        self._stop_benchmark.set()

    def _benchmark(self, job_id: str, settings: Settings) -> None:
        self._set(job_id, state="running")
        end = {"state": "failed", "error": "The benchmark stopped because of an error. See the server log."}
        try:
            done = run_benchmark(
                settings, self._folder,
                lambda n, total, text: self._set(job_id, progress=f"Case {n + 1} of {total}: {text}"),
                self._stop_benchmark.is_set)
            end = {"state": "done", "result_id": done.id} if done else {
                "state": "failed", "error": "The benchmark was stopped before any case finished."}
        except Exception:
            log.exception("Benchmark %s failed", job_id)
        self._finish_measuring(job_id, end)

    def _study(self, store: Store, job_id: str, study: Study) -> None:
        self._set(job_id, state="running")
        end = {"state": "failed", "error": "The comparison stopped because of an error. See the server log."}
        try:
            done = run_study(study, lambda text: self._set(job_id, progress=text), self._stop_benchmark.is_set)
            if done.cases:
                store.insert(done)
                end = {"state": "done", "result_id": done.id}
            else:
                end = {"state": "failed", "error": "The comparison was stopped before any case finished."}
        except Exception:
            log.exception("Study %s failed", job_id)
        self._finish_measuring(job_id, end)

    def _finish_measuring(self, job_id: str, end: dict) -> None:
        with self._lock:
            self._jobs[job_id] = self._jobs[job_id].model_copy(update=end)
            self._benchmark_id = None

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def close(self) -> None:
        self.stop_benchmark()
        self._pool.shutdown(wait=True, cancel_futures=True)
        self._benchmark_pool.shutdown(wait=True)

    def _set(self, job_id: str, **change) -> None:
        with self._lock:
            self._jobs[job_id] = self._jobs[job_id].model_copy(update=change)

    def _run(self, job_id: str, store: Store, order: Order, time_limit_s: float, fragile_apart: bool) -> None:
        self._set(job_id, state="running")
        try:
            plan = self._pack(store, order, time_limit_s, fragile_apart)
            store.insert(plan)
            self._set(job_id, state="done", result_id=plan.id)
        except Exception:
            log.exception("Packing job %s failed", job_id)
            self._set(job_id, state="failed", error="Packing stopped because of an internal error. See the server log.")

    def _pack(self, store: Store, order: Order, time_limit_s: float, fragile_apart: bool) -> PackingPlan:
        used = {line.product_id for line in order.lines}
        products = {p.id: p for p in store.list(Product) if p.id in used}
        boxes = store.list(BoxType)
        plan = pack_order(f"plan_{uuid4().hex[:12]}", order, products, boxes, time_limit_s, fragile_apart)
        plan = plan.model_copy(update={"order_lines": order.lines, "products": list(products.values()),
                                       "box_types": boxes, "created_at": datetime.now().astimezone().isoformat()})
        if not plan.boxes:
            return plan  # nothing was packed, so there is nothing to verify
        result = verify(plan, order, products, {b.id: b for b in boxes})
        if result.valid:
            return plan.model_copy(update={"verification": result})
        log.error("Plan %s failed verification: %s", plan.id, result)
        return plan.model_copy(update={
            "verification": result, "claim": Claim.NOT_FOUND,
            "notes": ["The packer produced a layout that failed independent verification. Do not use it."]})
