"""UQAIS runner: PhysMAP's closure-validity flag over a declared operating envelope.

The surrogate is the Gnielinski correlation used as a (Re, Pr) -> Nu emulator, the same
setup as examples/naca_entrance_region.py. It never sees x/D. The judged event is
W-SURR-05: PhysMAP's closure-validity check fires because the prediction relies on
gnielinski-1976 outside its validated range.

A task is one cell of the operating envelope the engineer declares in the context of
use. A run is one point drawn uniformly inside that cell from seeded SHA-256 draws, so
every receipt can be regenerated exactly. uqais draws the cells, bounds the share of
flagged predictions across them, and verifies by regenerating receipts.

The known share per cell is computed analytically from the closure's validated range in
the shipped corpus, not from the guardrail. It is a separate code path, so a guardrail
that disagreed with its own declared bounds would show up beside the estimate.

Contract: uqais-population@1. Everything here is deterministic and needs no checkout data.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from importlib import resources

import numpy as np

CONTRACT = "uqais-population@1"
FAMILY = "physmap-naca-entrance@1"
CLOSURE_ID = "gnielinski-1976"
VARIABLES = ("Re", "Pr", "x_over_D")
SURROGATE_INPUTS = ("Re", "Pr")
CORPUS_COORD = {"Re": "reynolds_number", "Pr": "prandtl_number", "x_over_D": "x_over_D"}
QOI = {
    "quantity": "Share of surrogate predictions in an envelope cell that PhysMAP flags as relying on "
                "gnielinski-1976 outside its validated range",
    "event": "W-SURR-05: PhysMAP's closure-validity check fires on the prediction",
    "unit": "prediction",
    "task_unit": "cell of the declared operating envelope",
    "statistic": "one-sided 95% upper limit on the 90th percentile of cell flag shares",
}
TRAIN_RE = tuple(float(x) for x in np.linspace(25000.0, 56000.0, 8))
TRAIN_X_OVER_D = (10.0, 12.0, 15.0, 20.0, 25.0, 30.0)
TRAIN_PR = 0.71


def _unit(seed: int, cell_id: str, run: int, variable: str) -> float:
    key = f"{FAMILY}/{seed}/{cell_id}/{run}/{variable}".encode("ascii")
    return int.from_bytes(hashlib.sha256(key).digest()[:8], "big") / 2.0**64


def validate_envelope(envelope: dict) -> None:
    if not isinstance(envelope, dict) or set(envelope) != {"ranges", "cells"}:
        raise ValueError("envelope needs exactly 'ranges' and 'cells'")
    ranges, cells = envelope["ranges"], envelope["cells"]
    if set(ranges) != set(VARIABLES):
        raise ValueError(f"envelope ranges must name {VARIABLES}")
    for v in VARIABLES:
        lo, hi = ranges[v]
        if not (isinstance(lo, (int, float)) and isinstance(hi, (int, float)) and lo < hi):
            raise ValueError(f"envelope range for {v} must be [low, high] with low < high")
    if set(cells) != {"Re", "x_over_D"} or any(type(cells[v]) is not int or not 1 <= cells[v] <= 1000
                                               for v in cells):
        raise ValueError("envelope cells must give integer bin counts for Re and x_over_D")


def population(envelope: dict) -> list[dict]:
    """Every cell of the envelope, in a fixed order. Cells split Re and x/D into equal bins."""
    validate_envelope(envelope)
    ranges, bins = envelope["ranges"], envelope["cells"]

    def edges(v):
        lo, hi = ranges[v]
        return [lo + (hi - lo) * i / bins[v] for i in range(bins[v] + 1)]

    re_edges, xd_edges = edges("Re"), edges("x_over_D")
    out = []
    for i in range(bins["Re"]):
        for j in range(bins["x_over_D"]):
            out.append({"id": f"re{i:03d}-xd{j:03d}", "Re": [re_edges[i], re_edges[i + 1]],
                        "Pr": list(ranges["Pr"]), "x_over_D": [xd_edges[j], xd_edges[j + 1]]})
    return out


@lru_cache(maxsize=1)
def _guardrail():
    import warnings

    from physmap import ColumnMap, CredibilityGuardrail, Regime
    from physmap.closures.registry import get_closure

    gn = get_closure(CLOSURE_ID)
    grid = np.array([[re, TRAIN_PR, xd] for re in TRAIN_RE for xd in TRAIN_X_OVER_D])
    y = gn.fn(Re=grid[:, 0], Pr=grid[:, 1])
    guard = CredibilityGuardrail(surrogate_inputs=list(SURROGATE_INPUTS), regime=Regime.ENTRANCE_REGION_PIPE)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        guard.fit(grid, train_y=y, columns=ColumnMap(inputs=list(VARIABLES)))
    return guard, ColumnMap(inputs=list(VARIABLES))


def point(seed: int, cell: dict, run: int) -> dict:
    return {v: cell[v][0] + (cell[v][1] - cell[v][0]) * _unit(seed, cell["id"], run, v) for v in VARIABLES}


def run_task(seed: int, cell: dict, runs: int) -> list[dict]:
    """Native receipts for `runs` seeded points in one cell, in run order."""
    import warnings

    from physmap import DetectorKind

    points = [point(seed, cell, r) for r in range(runs)]
    guard, columns = _guardrail()
    X = np.array([[p[v] for v in VARIABLES] for p in points])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assessments = guard.assess(X, columns=columns)
    receipts = []
    for r, (p, a) in enumerate(zip(points, assessments)):
        fired = bool(a.signals[DetectorKind.CLOSURE_VALIDITY].fired)
        receipts.append({"family": FAMILY, "cell": cell["id"], "run": r, "point": p,
                         "surrogate_inputs": list(SURROGATE_INPUTS), "closure_id": CLOSURE_ID,
                         "closure_validity_fired": fired,
                         "fired_bound_variable": a.fired_bound_variable if fired else None})
    return receipts


def score(receipt: dict, cell: dict) -> int:
    """1 when the receipt records a W-SURR-05 flag. Checks the receipt is complete and in its cell."""
    try:
        if receipt["family"] != FAMILY or receipt["cell"] != cell["id"] or receipt["closure_id"] != CLOSURE_ID:
            raise ValueError("receipt belongs to a different family, cell or closure")
        for v in VARIABLES:
            if not cell[v][0] <= receipt["point"][v] <= cell[v][1]:
                raise ValueError(f"receipt point lies outside its cell on {v}")
        fired = receipt["closure_validity_fired"]
    except (KeyError, TypeError) as exc:
        raise ValueError("missing native evidence") from exc
    if type(fired) is not bool:
        raise ValueError("closure_validity_fired must be true or false")
    return int(fired)


@lru_cache(maxsize=1)
def validated_range() -> dict:
    """The closure's validated range per variable, read from the shipped corpus seed."""
    text = resources.files("physmap.corpus").joinpath("data/corpus_seed.jsonl").read_text()
    for line in text.splitlines():
        if line.strip():
            entry = json.loads(line)
            if entry.get("closure_id") == CLOSURE_ID:
                found = {c["coord"]: (c["min"], c["max"]) for c in entry["validated_range"]}
                return {v: found[CORPUS_COORD[v]] for v in VARIABLES}
    raise ValueError(f"{CLOSURE_ID} not found in the shipped corpus")


def known_share(cell: dict) -> float:
    """Exact share of the cell outside the closure's validated box, for uniform sampling."""
    inside = 1.0
    for v, (lo, hi) in validated_range().items():
        a, b = cell[v]
        inside *= max(0.0, min(b, hi) - max(a, lo)) / (b - a)
    return 1.0 - inside
