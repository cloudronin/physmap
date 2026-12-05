"""The UQAIS runner: deterministic receipts, flags that match the declared bound, and complete scoring."""
import copy

import pytest

from physmap import uqais_runner as r

ENVELOPE = {"ranges": {"Re": [25000, 56000], "Pr": [0.70, 0.72], "x_over_D": [1, 31]},
            "cells": {"Re": 2, "x_over_D": 12}}


def test_population_is_a_fixed_grid():
    cells = r.population(ENVELOPE)
    assert len(cells) == 24
    assert cells[0]["id"] == "re000-xd000" and cells[0]["x_over_D"] == [1.0, 3.5]
    assert r.population(ENVELOPE) == cells


def test_receipts_regenerate_exactly():
    cell = r.population(ENVELOPE)[3]
    assert r.run_task(11, cell, 20) == r.run_task(11, cell, 20)
    assert r.run_task(11, cell, 20) != r.run_task(12, cell, 20)


def test_flags_agree_with_the_declared_bound_on_every_point():
    """The null: the guardrail's flag and the corpus bound are separate code paths and must agree."""
    lo = r.validated_range()["x_over_D"][0]
    assert lo == 10.0
    for cell in r.population(ENVELOPE):
        for rec in r.run_task(3, cell, 40):
            assert rec["closure_validity_fired"] == (rec["point"]["x_over_D"] < lo)


def test_known_share_is_exact_for_a_straddling_cell():
    straddle = r.population(ENVELOPE)[3]
    assert straddle["x_over_D"] == [8.5, 11.0]
    assert r.known_share(straddle) == pytest.approx(0.6)


def test_score_rejects_incomplete_or_misplaced_receipts():
    cell = r.population(ENVELOPE)[0]
    rec = r.run_task(1, cell, 1)[0]
    assert r.score(rec, cell) == 1
    for field in ("closure_validity_fired", "point", "cell"):
        broken = copy.deepcopy(rec)
        del broken[field]
        with pytest.raises(ValueError):
            r.score(broken, cell)
    moved = copy.deepcopy(rec)
    moved["point"]["x_over_D"] = 20.0
    with pytest.raises(ValueError):
        r.score(moved, cell)
