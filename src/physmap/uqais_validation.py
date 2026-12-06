"""UQAIS validation runner: the measured model error of a trained Gaussian-process surrogate.

The system under test is physmap.pipeline.surrogate.Surrogate: a scikit-learn Gaussian
process (Matern 5/2 with constant and white-noise terms, normalize_y=True, 3 optimizer
restarts, random_state=20260605). It is trained on NACA TN-1451 Fig. 10 rows with inputs
(Re, Pr), fed to the process as (log10 Re, Pr), exactly as PhysMAP's NACA vehicle and its
architecture axis feed them. It never sees x/D.

The reference data are the 85 two-reader rows of Fig. 10 (Boelter, Young and Iversen,
1948; public domain). They are written out below rather than read from a file, so the
SHA-256 that uqais pins for this file covers the reference values too. The checkout copy,
data/naca/cross_validated_fig10.csv, stays checkout-only; a test holds the two equal.

Two reference sets (contexts):

- ``entrance``: train once on every fully developed row (x/D >= 10, 40 rows) and predict
  every held-out entrance row (x/D < 10, 45 rows).
- ``fully-developed``: leave one group out over the 40 fully developed rows. A group is
  every row sharing one (Re, Pr) value, so duplicates never leak between training and test.
  Five refits, each predicting the 8 rows of its held-out group.

run() refuses to fit if a reference row, or for leave-one-group-out its group, is in its
own training set. Each receipt carries the measured value, its two uncertainties, the
prediction and its posterior standard deviation, the training row IDs and the library
versions. uqais recomputes the metric from receipts alone. Retraining may differ in
floating point across machines or library versions, so it is re-performance only.

Contract: uqais-validation@1. Deterministic on one machine. Needs no checkout data.
"""

from __future__ import annotations

import math
import platform

CONTRACT = "uqais-validation@1"
FAMILY = "physmap-naca-gp@1"
QOI = {
    "quantity": "Model error of the Gaussian-process surrogate's Nusselt-number prediction against "
                "independent measurements",
    "unit": "Nu (Nusselt number), and percent of the measured value",
    "reference": "NACA TN-1451 (Boelter, Young and Iversen, 1948), Fig. 10, bellmouth entrance, "
                 "two-reader digitisation",
    "statistic": "area validation metric for a point prediction (mean absolute difference), the u-pooling "
                 "area for the predictive distribution, and the count of points inside the combined "
                 "measurement uncertainty",
}
#: PhysMAP's locked NACA split: fully developed rows train, entrance rows are held out.
X_OVER_D_CUTOFF = 10.0
#: The digitisation's declared noise model, the same for every row (percent of Nu_meas).
UNC_PAPER_PCT = 3.0
UNC_DIGITIZATION_PCT = 5.0
SURROGATE = {"class": "physmap.pipeline.surrogate.Surrogate", "kernel": "matern_5_2", "n_restarts": 3,
             "random_state": 20260605, "normalize_y": True, "inputs": ["log10_Re", "Pr"]}
CONTEXTS = {
    "entrance": {"scheme": "holdout",
                 "description": "Train on every fully developed row (x/D >= 10); predict every entrance "
                                "row (x/D < 10)."},
    "fully-developed": {"scheme": "leave-one-group-out",
                        "description": "Leave one (Re, Pr) group of fully developed rows out at a time; "
                                       "predict the held-out group."},
}

#: (row, Re, Pr, x/D, Nu_meas) from data/naca/cross_validated_fig10.csv.
ROWS = (
    (1, 55570.0, 0.71, 1.0, 161.07),
    (2, 55570.0, 0.71, 2.0, 137.38),
    (3, 55570.0, 0.71, 3.0, 118.43),
    (4, 55570.0, 0.71, 4.0, 113.69),
    (5, 55570.0, 0.71, 5.0, 113.69),
    (6, 55570.0, 0.71, 6.0, 108.96),
    (7, 55570.0, 0.71, 7.0, 108.96),
    (8, 55570.0, 0.71, 8.0, 108.96),
    (9, 55570.0, 0.71, 9.0, 108.96),
    (10, 55570.0, 0.71, 10.0, 104.22),
    (11, 55570.0, 0.71, 11.0, 104.22),
    (12, 55570.0, 0.71, 12.0, 104.22),
    (13, 55570.0, 0.71, 13.0, 104.22),
    (14, 55570.0, 0.71, 14.0, 104.22),
    (15, 55570.0, 0.71, 15.0, 104.22),
    (16, 55570.0, 0.71, 16.0, 104.22),
    (17, 55570.0, 0.71, 17.0, 104.22),
    (18, 50600.0, 0.71, 1.0, 151.6),
    (19, 50600.0, 0.71, 2.0, 123.18),
    (20, 50600.0, 0.71, 3.0, 108.96),
    (21, 50600.0, 0.71, 4.0, 99.49),
    (22, 50600.0, 0.71, 5.0, 99.49),
    (23, 50600.0, 0.71, 6.0, 99.49),
    (24, 50600.0, 0.71, 7.0, 99.49),
    (25, 50600.0, 0.71, 8.0, 99.49),
    (26, 50600.0, 0.71, 9.0, 99.49),
    (27, 50600.0, 0.71, 10.0, 94.75),
    (28, 50600.0, 0.71, 11.0, 94.75),
    (29, 50600.0, 0.71, 12.0, 94.75),
    (30, 50600.0, 0.71, 13.0, 94.75),
    (31, 50600.0, 0.71, 14.0, 94.75),
    (32, 50600.0, 0.71, 15.0, 94.75),
    (33, 50600.0, 0.71, 16.0, 94.75),
    (34, 50600.0, 0.71, 17.0, 94.75),
    (35, 41800.0, 0.71, 1.0, 123.18),
    (36, 41800.0, 0.71, 2.0, 104.22),
    (37, 41800.0, 0.71, 3.0, 90.01),
    (38, 41800.0, 0.71, 4.0, 85.27),
    (39, 41800.0, 0.71, 5.0, 82.91),
    (40, 41800.0, 0.71, 6.0, 80.54),
    (41, 41800.0, 0.71, 7.0, 80.54),
    (42, 41800.0, 0.71, 8.0, 80.54),
    (43, 41800.0, 0.71, 9.0, 80.54),
    (44, 41800.0, 0.71, 10.0, 80.54),
    (45, 41800.0, 0.71, 11.0, 80.54),
    (46, 41800.0, 0.71, 12.0, 80.54),
    (47, 41800.0, 0.71, 13.0, 80.54),
    (48, 41800.0, 0.71, 14.0, 80.54),
    (49, 41800.0, 0.71, 15.0, 80.54),
    (50, 41800.0, 0.71, 16.0, 80.54),
    (51, 41800.0, 0.71, 17.0, 80.54),
    (52, 36500.0, 0.71, 1.0, 104.22),
    (53, 36500.0, 0.71, 2.0, 85.27),
    (54, 36500.0, 0.71, 3.0, 71.07),
    (55, 36500.0, 0.71, 4.0, 66.32),
    (56, 36500.0, 0.71, 5.0, 71.07),
    (57, 36500.0, 0.71, 6.0, 71.07),
    (58, 36500.0, 0.71, 7.0, 71.07),
    (59, 36500.0, 0.71, 8.0, 71.07),
    (60, 36500.0, 0.71, 9.0, 73.91),
    (61, 36500.0, 0.71, 10.0, 73.91),
    (62, 36500.0, 0.71, 11.0, 73.91),
    (63, 36500.0, 0.71, 12.0, 73.91),
    (64, 36500.0, 0.71, 13.0, 73.91),
    (65, 36500.0, 0.71, 14.0, 73.91),
    (66, 36500.0, 0.71, 15.0, 73.91),
    (67, 36500.0, 0.71, 16.0, 73.91),
    (68, 36500.0, 0.71, 17.0, 73.91),
    (69, 26400.0, 0.71, 1.0, 104.22),
    (70, 26400.0, 0.71, 2.0, 75.8),
    (71, 26400.0, 0.71, 3.0, 47.37),
    (72, 26400.0, 0.71, 4.0, 47.37),
    (73, 26400.0, 0.71, 5.0, 52.11),
    (74, 26400.0, 0.71, 6.0, 56.85),
    (75, 26400.0, 0.71, 7.0, 56.85),
    (76, 26400.0, 0.71, 8.0, 56.85),
    (77, 26400.0, 0.71, 9.0, 56.85),
    (78, 26400.0, 0.71, 10.0, 56.85),
    (79, 26400.0, 0.71, 11.0, 56.85),
    (80, 26400.0, 0.71, 12.0, 56.85),
    (81, 26400.0, 0.71, 13.0, 56.85),
    (82, 26400.0, 0.71, 14.0, 56.85),
    (83, 26400.0, 0.71, 15.0, 56.85),
    (84, 26400.0, 0.71, 16.0, 56.85),
    (85, 26400.0, 0.71, 17.0, 56.85),
)


class Contamination(ValueError):
    """A reference row, or its group, would be in the training set of the surrogate it tests."""


def rows() -> list[dict]:
    """Every reference row, with its declared uncertainties in percent."""
    return [{"row_id": i, "Re": re, "Pr": pr, "x_over_D": xd, "nu_measured": nu,
             "unc_paper_pct": UNC_PAPER_PCT, "unc_digitization_pct": UNC_DIGITIZATION_PCT}
            for i, re, pr, xd, nu in ROWS]


def group(row: dict) -> str:
    """The surrogate sees only (Re, Pr), so rows sharing both are one input to it."""
    return f"Re={row['Re']:g},Pr={row['Pr']:g}"


def contexts() -> list[dict]:
    return [{"id": name, **spec} for name, spec in CONTEXTS.items()]


def _refits(context: str) -> list[tuple[str, list[int], list[int]]]:
    """(refit id, training row IDs, reference row IDs) for every fit in the context."""
    if context not in CONTEXTS:
        raise ValueError(f"unknown context {context!r}; known: {', '.join(CONTEXTS)}")
    table = rows()
    developed = [r for r in table if r["x_over_D"] >= X_OVER_D_CUTOFF]
    if context == "entrance":
        entrance = [r for r in table if r["x_over_D"] < X_OVER_D_CUTOFF]
        return [("holdout", [r["row_id"] for r in developed], [r["row_id"] for r in entrance])]
    groups = sorted({group(r) for r in developed}, key=lambda g: [float(v.split("=")[1]) for v in g.split(",")])
    return [(g, [r["row_id"] for r in developed if group(r) != g],
             [r["row_id"] for r in developed if group(r) == g]) for g in groups]


def check_clean(context: str, train: list[int], reference: list[int]) -> None:
    """Refuse a fit whose training set holds a reference row, or for leave-one-group-out its group."""
    leaked = sorted(set(train) & set(reference))
    if leaked:
        raise Contamination(f"{context}: reference rows {leaked} are in their own training set")
    if CONTEXTS[context]["scheme"] == "leave-one-group-out":
        by_id = {r["row_id"]: r for r in rows()}
        shared = sorted({group(by_id[i]) for i in train} & {group(by_id[i]) for i in reference})
        if shared:
            raise Contamination(f"{context}: groups {shared} are in both training and reference rows")


def reference(context: str) -> list[dict]:
    """The reference rows of a context, in row order, each with the refit that predicts it."""
    by_id = {r["row_id"]: r for r in rows()}
    out = [{**by_id[i], "refit": refit} for refit, _train, ref in _refits(context) for i in ref]
    return sorted(out, key=lambda r: r["row_id"])


def train_ids(context: str) -> dict[str, list[int]]:
    """The training row IDs of every refit, so uqais can check for contamination."""
    return {refit: train for refit, train, _ref in _refits(context)}


def _features(selected: list[dict]):
    import numpy as np

    return np.array([[math.log10(r["Re"]), r["Pr"]] for r in selected], dtype=float)


def versions() -> dict:
    import numpy
    import scipy
    import sklearn

    import physmap

    return {"physmap": physmap.__version__, "python": platform.python_version(), "numpy": numpy.__version__,
            "scipy": scipy.__version__, "scikit-learn": sklearn.__version__}


def run(context: str) -> list[dict]:
    """One receipt per reference point, in row order. Refuses a contaminated fit before training."""
    import warnings

    import numpy as np

    from physmap.pipeline.surrogate import Surrogate

    by_id = {r["row_id"]: r for r in rows()}
    env = versions()
    receipts = []
    for refit, train, ref in _refits(context):
        check_clean(context, train, ref)
        fit_rows, ref_rows = [by_id[i] for i in train], [by_id[i] for i in ref]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = Surrogate(training_X=_features(fit_rows),
                              training_y=np.array([r["nu_measured"] for r in fit_rows], dtype=float),
                              kernel_name=SURROGATE["kernel"], n_restarts=SURROGATE["n_restarts"],
                              random_state=SURROGATE["random_state"])
            mean = model.predict(_features(ref_rows))
            std = model.predict_variance(_features(ref_rows))
        fitted = str(model.fitted_kernel)
        for row, mu, sd in zip(ref_rows, mean, std):
            receipts.append({"family": FAMILY, "context": context, "refit": refit, "group": group(row), **row,
                             "nu_predicted": float(mu), "nu_predicted_std": float(sd),
                             "train_row_ids": list(train), "surrogate": {**SURROGATE, "fitted_kernel": fitted},
                             "versions": env})
    return sorted(receipts, key=lambda r: r["row_id"])
