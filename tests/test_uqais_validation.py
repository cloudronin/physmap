"""The UQAIS validation runner: honest splits, byte-identical receipts, shipped data only.

The test that makes the measured model error believable is the contamination test: no
reference row is ever in the training set of the surrogate that predicts it, and for
leave-one-group-out no row's (Re, Pr) group is either. It must fail loudly, so one test
puts a reference row into training on purpose and expects run() to refuse.
"""
import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest

from physmap import uqais_validation as v

REPO = Path(__file__).resolve().parents[1]
CSV = REPO / "data" / "naca" / "cross_validated_fig10.csv"
RECEIPT_FIELDS = {"family", "context", "refit", "group", "row_id", "Re", "Pr", "x_over_D", "nu_measured",
                  "unc_paper_pct", "unc_digitization_pct", "nu_predicted", "nu_predicted_std", "train_row_ids",
                  "surrogate", "versions"}


@pytest.fixture(scope="module")
def receipts():
    return {c["id"]: v.run(c["id"]) for c in v.contexts()}


def test_the_split_counts():
    assert [c["id"] for c in v.contexts()] == ["entrance", "fully-developed"]
    entrance = v.train_ids("entrance")
    assert list(entrance) == ["holdout"] and len(entrance["holdout"]) == 40
    assert len(v.reference("entrance")) == 45
    developed = v.train_ids("fully-developed")
    assert len(developed) == 5 and all(len(ids) == 32 for ids in developed.values())
    assert len(v.reference("fully-developed")) == 40
    assert len({v.group(r) for r in v.rows() if r["x_over_D"] >= v.X_OVER_D_CUTOFF}) == 5


@pytest.mark.skipif(not CSV.is_file(), reason="needs the repository checkout")
def test_embedded_rows_equal_the_checkout_csv():
    lines = [line for line in CSV.read_text().splitlines() if not line.startswith("#")]
    table = list(csv.DictReader(lines))
    assert len(table) == len(v.ROWS) == 85
    for row, (i, re, pr, xd, nu) in zip(table, v.ROWS):
        assert (int(row["row"]), float(row["Re"]), float(row["Pr"]), float(row["x_over_D"]),
                float(row["Nu_meas"])) == (i, re, pr, xd, nu)
        # The CSV stores the two uncertainties as fractions of Nu_meas.
        assert float(row["Nu_unc_paper_pct"]) * 100 == pytest.approx(v.UNC_PAPER_PCT)
        assert float(row["Nu_unc_digitization_pct"]) * 100 == pytest.approx(v.UNC_DIGITIZATION_PCT)


@pytest.mark.skipif(not CSV.is_file(), reason="needs the repository checkout")
def test_split_and_inputs_match_the_naca_vehicle():
    from physmap.pipeline.detectors import extract_features_batch
    from physmap.pipeline.vehicle_spec import NACA_X_OVER_D_CUTOFF, vehicle_spec
    from physmap.substrate.engine import build_substrate
    from physmap.substrate.vehicle_config import load_named_vehicle

    assert v.X_OVER_D_CUTOFF == NACA_X_OVER_D_CUTOFF
    cfg = load_named_vehicle("naca_tn1451")
    table, _ref, _meta = build_substrate(cfg)
    spec = vehicle_spec(cfg)
    assert tuple(spec.baseline_feature_names) == tuple(v.SURROGATE["inputs"])
    train = [r for r in table if spec.split.train_predicate(r.meta)]
    test = [r for r in table if spec.split.test_predicate(r.meta)]
    key = lambda r: (r.meta["Re"], r.meta["Pr"], r.meta["x_over_D"], r.cfd_truth)  # noqa: E731
    mine = {(r["Re"], r["Pr"], r["x_over_D"], r["nu_measured"]): r["row_id"] for r in v.rows()}
    assert sorted(mine[key(r)] for r in train) == sorted(v.train_ids("entrance")["holdout"])
    assert sorted(mine[key(r)] for r in test) == [r["row_id"] for r in v.reference("entrance")]
    by_id = {r["row_id"]: r for r in v.rows()}
    features = extract_features_batch([r.meta for r in train], list(spec.baseline_feature_names))
    # The vehicle takes numpy's log10 and the runner math.log10. They can differ in the last
    # bit on some platforms (seen on Linux CI), so compare to 1e-12, not bit for bit.
    assert features == pytest.approx(v._features([by_id[mine[key(r)]] for r in train]), rel=1e-12, abs=0)


def test_receipts_regenerate_byte_for_byte(receipts):
    for name, first in receipts.items():
        assert json.dumps(v.run(name), sort_keys=True) == json.dumps(first, sort_keys=True), name


def test_receipts_are_complete_and_match_the_reference(receipts):
    for name, recs in receipts.items():
        assert [{k: r[k] for k in (*v.rows()[0], "refit")} for r in recs] == v.reference(name)
        for r in recs:
            assert set(r) == RECEIPT_FIELDS
            assert r["train_row_ids"] == v.train_ids(name)[r["refit"]]
            assert r["nu_predicted_std"] > 0
            assert set(r["versions"]) == {"physmap", "python", "numpy", "scipy", "scikit-learn"}


def test_no_reference_row_is_ever_in_its_own_training_set(receipts):
    by_id = {r["row_id"]: r for r in v.rows()}
    for r in receipts["entrance"]:
        assert r["row_id"] not in r["train_row_ids"]
        assert r["x_over_D"] < v.X_OVER_D_CUTOFF
        assert all(by_id[i]["x_over_D"] >= v.X_OVER_D_CUTOFF for i in r["train_row_ids"])
    for r in receipts["fully-developed"]:
        assert r["row_id"] not in r["train_row_ids"]
        assert r["group"] not in {v.group(by_id[i]) for i in r["train_row_ids"]}


def test_a_reference_row_put_into_training_on_purpose_is_refused(monkeypatch):
    real = v._refits

    def leak_row(context):
        refit, train, ref = real(context)[0]
        return [(refit, train + [ref[0]], ref)]

    monkeypatch.setattr(v, "_refits", leak_row)
    for context in ("entrance", "fully-developed"):
        with pytest.raises(v.Contamination, match="in their own training set"):
            v.run(context)

    def leak_group(context):
        # A different row of the held-out group: no row ID is shared, but the surrogate has seen the input.
        refit, train, ref = real(context)[0]
        sibling = next(r["row_id"] for r in v.rows()
                       if v.group(r) == refit and r["row_id"] not in ref)
        return [(refit, train + [sibling], ref)]

    monkeypatch.setattr(v, "_refits", leak_group)
    with pytest.raises(v.Contamination, match="in both training and reference rows"):
        v.run("fully-developed")


def test_unknown_context_is_refused():
    with pytest.raises(ValueError, match="unknown context"):
        v.run("made-up")


def test_the_runner_reads_only_shipped_package_data(tmp_path):
    """Every file the runner opens is checked: none may come from the checkout's data trees."""
    script = f"""
import json, sys
opened = []
sys.addaudithook(lambda event, args: opened.append(str(args[0])) if event == "open" and args else None)
from physmap import uqais_validation as v
for c in v.contexts():
    v.run(c["id"])
print(json.dumps(opened))
"""
    out = subprocess.run([sys.executable, "-c", script], cwd=tmp_path, capture_output=True, text=True,
                         check=True)
    opened = json.loads(out.stdout.strip().splitlines()[-1])
    forbidden = [p for p in opened
                 if any(str(REPO / d) in p for d in ("data", "results", "cfd", "protocols"))]
    assert forbidden == []
