"""Recompute task-clustered percentile intervals and location interaction analyses."""

from collections import defaultdict
import numpy as np
from scipy.stats import t
import verify as v
from evaluator import evaluate, feedback
import json


def ci(d):
    rng = np.random.default_rng(232)
    draws = [
        d[rng.integers(len(d), size=(1000, len(d)))].mean(axis=1) for _ in range(50)
    ]
    return np.percentile(draws, [2.5, 97.5]) * 100


def check(values, expected):
    np.testing.assert_allclose(values, expected, atol=1e-8)


def position(k):
    p = v.initial[k]
    d, q, *_ = feedback(k, p, evaluate(k, p))["violations"]
    return q["position"] != "terminal" and d["step"] != q["step"]


def interaction(d, group, reference):
    a = d[group]
    b = d[~group]
    x = a.var(ddof=1) / len(a)
    y = b.var(ddof=1) / len(b)
    df = (x + y) ** 2 / (x * x / (len(a) - 1) + y * y / (len(b) - 1))
    p = 2 * t.sf(abs(a.mean() - b.mean()) / np.sqrt(x + y), df)
    check([100 * (a.mean() - b.mean()), p], [reference["delta"], reference["p"]])
    rng = np.random.default_rng(453)
    draws = [
        a[rng.integers(len(a), size=(1000, len(a)))].mean(axis=1)
        - b[rng.integers(len(b), size=(1000, len(b)))].mean(axis=1)
        for _ in range(50)
    ]
    check(np.percentile(draws, [2.5, 97.5]) * 100, reference["ci"])


group = np.array([position(k) for k in v.restricted])
assert group.sum() == 53
paired = v.get("paired.json")
for m in ("goal", "task_binary"):
    for i, key in enumerate(("joint", "repeat")):

        def diff(k):
            return (
                sum(v.arms[k, j, "diag"][i] - v.arms[k, j, m][i] for j in range(1, 4))
                / 3
            )

        label = m + "/" + key
        check(
            ci(np.array([diff(k) for k in (v.restricted if i else v.allkeys)])),
            paired["primary"][label]["ci"],
        )
        interaction(
            np.array([diff(k) for k in v.restricted]),
            group,
            paired["interaction"][label],
        )
cells = np.array(
    [
        [[v.out[k, j, c][:2] for j in range(1, 4)] for k in v.restricted]
        for c in ["00", "10", "01", "11"]
    ]
)
x, p, r, b = cells
for name, term in {
    "P": (p + b - r - x) / 2,
    "R": (r + b - p - x) / 2,
    "P0": p - x,
    "P1": b - r,
    "R0": r - x,
    "R1": b - p,
    "PxR": b + x - r - p,
}.items():
    for i, key in enumerate(("joint", "repeat")):
        ref = v.stats["primary" if len(name) == 1 else "secondary"][name + "/" + key]
        check(ci(term[:, :, i].mean(axis=1)), ref["ci"])
print("Verified primary and field intervals and four position interactions.")
