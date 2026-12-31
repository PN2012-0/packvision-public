"""Run benchmark cases one after another, save them all, and summarize what was measured."""
import json
import os
import platform
import statistics
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from importlib.metadata import version
from pathlib import Path

from backend import __version__
from backend.experiments.case import FAMILIES
from backend.models import Benchmark, BenchmarkReport, ExperimentRun, SizeSummary
from backend.packing.cpsat import WORKERS
from backend.packing.selector import CPSAT_ITEM_LIMIT

ROOT = Path(__file__).resolve().parents[2]
PROVEN = ("proven_optimal", "proven_infeasible")
PROVEN_SHARE = 0.9  # a size is practical if at least this share of its cases ends with a proof


@dataclass(frozen=True)
class Settings:
    sizes: tuple[int, ...]
    seeds: int
    limit_s: float

    @property
    def cases(self) -> list[tuple[int, str, int]]:
        return [(n, f, s) for n in self.sizes for f in FAMILIES for s in range(self.seeds)]


PRESETS = {
    "quick": Settings((4, 6, 8), 2, 5),
    "full": Settings((4, 6, 8, 10, 12, 14, 16, 20), 5, 10),
}


def run_benchmark(settings: Settings, folder: Path,
                  on_progress: Callable[[int, int, str], None] = lambda *_: None,
                  cancelled: Callable[[], bool] = lambda: False) -> Benchmark | None:
    """Returns the saved benchmark, or None if it was cancelled before any case finished."""
    now = datetime.now().astimezone()
    benchmark = Benchmark(
        id=f"bench_{now:%Y%m%d-%H%M%S}", created_at=now.isoformat(timespec="seconds"), complete=False,
        machine=machine(), python=platform.python_version(), ortools=version("ortools"),
        workers=WORKERS, time_limit_s=settings.limit_s, app_item_limit=CPSAT_ITEM_LIMIT, runs=[])
    cases = settings.cases
    try:
        for n, (count, family, seed) in enumerate(cases):
            on_progress(n, len(cases), f"{count} items, {family}")
            result = _run_case(family, count, seed, settings.limit_s, cancelled)
            if result is None:
                break
            benchmark.runs.append(ExperimentRun(
                id=f"{family}-{count}-{seed}", seed=seed, method="cpsat",
                settings={"family": family, "items": count}, time_limit_s=settings.limit_s,
                results=result, machine=benchmark.machine, code_version=__version__))
        benchmark.complete = len(benchmark.runs) == len(cases)
    finally:
        if benchmark.runs:  # keep what was measured, even after an error
            save(benchmark, folder)
    return benchmark if benchmark.runs else None


def _run_case(family: str, count: int, seed: int, limit_s: float, cancelled) -> dict | None:
    process = subprocess.Popen(
        [sys.executable, "-m", "backend.experiments.case", family, str(count), str(seed), str(limit_s)],
        cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    waited = 0.0
    try:
        while True:
            if cancelled():
                return None
            try:
                out, err = process.communicate(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                waited += 0.5
                if waited > 3 * limit_s + 60:
                    raise RuntimeError(f"Case {family}-{count}-{seed} did not stop at its time limit.") from None
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    if process.returncode:
        raise RuntimeError(f"Case {family}-{count}-{seed} failed: {err.strip().splitlines()[-1:]}")
    return json.loads(out)


def save(benchmark: Benchmark, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{benchmark.id}.json").write_text(benchmark.model_dump_json(indent=1), encoding="utf-8")
    (folder / f"{benchmark.id}.md").write_text(to_markdown(summarize(benchmark)), encoding="utf-8")


def load_all(folder: Path) -> list[Benchmark]:
    """Newest first. Files that are not valid benchmarks are skipped."""
    found = []
    for path in sorted(folder.glob("bench_*.json"), reverse=True):
        try:
            found.append(Benchmark.model_validate_json(path.read_text(encoding="utf-8")))
        except ValueError:
            continue
    return found


def summarize(benchmark: Benchmark) -> BenchmarkReport:
    sizes = []
    for count in sorted({r.settings["items"] for r in benchmark.runs}):
        group = [r.results for r in benchmark.runs if r.settings["items"] == count]
        outcomes = [g["outcome"] for g in group]
        prices = [g["comparison"] for g in group]
        memory = [g["peak_memory_mb"] for g in group if g["peak_memory_mb"] is not None]
        sizes.append(SizeSummary(
            items=count, cases=len(group), proven=sum(o in PROVEN for o in outcomes),
            feasible=outcomes.count("feasible"), timed_out=outcomes.count("timed_out"),
            cpsat_median_s=statistics.median(g["cpsat_s"] for g in group),
            cpsat_slowest_s=max(g["cpsat_s"] for g in group),
            heuristic_median_s=statistics.median(g["heuristic_s"] for g in group),
            cpsat_cheaper=prices.count("cpsat_cheaper"), same_price=prices.count("same_price"),
            heuristic_cheaper=prices.count("heuristic_cheaper"),
            peak_memory_mb=max(memory, default=None)))
    limit = None
    for size in sizes:
        if size.proven < PROVEN_SHARE * size.cases:
            break
        limit = size.items
    return BenchmarkReport(benchmark=benchmark, sizes=sizes, practical_limit=limit)


def to_markdown(report: BenchmarkReport) -> str:
    b = report.benchmark
    lines = [
        f"# CP-SAT benchmark {b.id}", "",
        f"- Measured {b.created_at} on {b.machine}",
        f"- Python {b.python}, OR-Tools {b.ortools}, {b.workers} solver workers, {b.time_limit_s:g} s per case",
        f"- {'Complete' if b.complete else 'Stopped early'}: {len(b.runs)} cases",
        f"- Practical limit: {report.practical_limit or 'below the smallest size tested'} items "
        f"(at least {PROVEN_SHARE:.0%} of cases proven, at this and every smaller size)", "",
        "| Items | Cases | Proven | Feasible only | Timed out | CP-SAT median s | CP-SAT slowest s | "
        "Heuristic median s | CP-SAT cheaper | Same price | Heuristic cheaper | Peak memory MB |",
        "|" + " --- |" * 12]
    lines += [f"| {s.items} | {s.cases} | {s.proven} | {s.feasible} | {s.timed_out} | {s.cpsat_median_s:.3f} | "
              f"{s.cpsat_slowest_s:.3f} | {s.heuristic_median_s:.3f} | {s.cpsat_cheaper} | {s.same_price} | "
              f"{s.heuristic_cheaper} | {s.peak_memory_mb or 'not measured'} |" for s in report.sizes]
    return "\n".join(lines) + "\n"


def machine() -> str:
    chip, system = platform.processor() or platform.machine(), platform.system()
    if system == "Darwin":
        chip = subprocess.run(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"],
                              capture_output=True, text=True).stdout.strip() or chip
        system = f"macOS {platform.mac_ver()[0]}"
    return f"{chip}, {os.cpu_count()} cores, {system}"
