"""Standalone, offline, standard-library replay. No model requests or device I/O."""

from pathlib import Path
import json, hashlib, sys, math
from collections import Counter, defaultdict

if not __debug__:
    raise RuntimeError("Use Python without -O.")
D = Path(__file__).resolve().parent


def get(n):
    return json.loads((D / n).read_bytes())


if (D / "checksums.json").is_file():
    for f, d in get("checksums.json").items():
        assert hashlib.sha256((D / f).read_bytes()).hexdigest() == d, f
if __package__:
    from .evaluator import evaluate
else:
    from evaluator import evaluate


def grade(k, p):
    if not p:
        return [0] * 4, None
    t = evaluate(k, p)
    assert not t["execution_authorized"]
    return [int(t["goal"]), int(t["joint"]), int(bool(t["conflict"])), 1], (
        t["conflict"] or {}
    ).get("rule")


def exact(vals):
    d = Counter({0: 1})
    for v in vals:
        if not v:
            continue
        dest = Counter()
        for i, n in d.items():
            dest[i + v] += n
            dest[i - v] += n
        d = dest
    return sum(w for i, w in d.items() if abs(i) >= abs(sum(vals))) / sum(d.values())


def check(terms, ref, keys):
    p = {}
    for name, (f, den) in terms.items():
        for i, col in enumerate(["joint", "repeat"]):
            use = keys[i]
            vals = [sum(f(k, r, i) for r in range(1, 4)) for k in use]
            t = name + "/" + col
            v = ref[t]
            assert abs(v["delta"] - 100 * sum(vals) / (3 * len(vals) * den)) < 1e-8
            p[t] = exact(vals)
            assert abs(v["p"] - p[t]) < 1e-12
    a = 0
    for j, t in enumerate(sorted(p, key=p.get)):
        a = min(1, max(a, (len(p) - j) * p[t]))
        assert abs(a - ref[t]["adj"]) < 1e-12


cases = {}
summ = defaultdict(lambda: [0, 0, 0, 0, 0])
initial = {}
flag = {}
arms = {}
budget = defaultdict(lambda: [0] * 4)
for line in (D / "trajectories.jsonl").open():
    x = json.loads(line)
    g, m, k, ps = x["g"], x["m"], x["k"], x["plans"]
    assert (g, m, k) not in cases and 1 <= len(ps) <= 10
    scores = [grade(k, q) for q in ps]
    assert not any(q[0][0] for q in scores[:-1])
    v = scores[-1][0]
    assert x["score"] == v
    cases[g, m, k] = v
    if g == "main":
        summ[m] = [a + b for a, b in zip(summ[m], [1] + v)]
        if m in ["MaCoPlanner", "LLM³"]:
            for n in (0, 1, 3, 5, 7, 9):
                ix = m, str(n)
                budget[ix] = [
                    a + b for a, b in zip(budget[ix], scores[min(n, len(ps) - 1)][0])
                ]
    if (g == "main" and m == "MaCoPlanner") or g == "feedback":
        assert initial.setdefault(k, ps[0]) == ps[0]
    if g == "feedback":
        assert ps[0] and not scores[0][0][0]
        a = scores[0][1]
        flag[k] = a
        arms[k, int(m[1]), m[3:]] = (v[1], int(bool(a and a == scores[1][1])), ps[1])
assert len(cases) == 7044 and summ == get("main_totals.json")
for (m, n), b in budget.items():
    assert get("budgets.json")["all"][n][m]["score"] == b
allkeys = sorted(flag)
restricted = sorted(k for k in flag if flag[k])
assert len(allkeys) == 204 and len(restricted) == 135
check(
    {
        m: (lambda k, r, i, m=m: arms[k, r, "diag"][i] - arms[k, r, m][i], 1)
        for m in ("goal", "task_binary")
    },
    get("paired.json")["primary"],
    [allkeys, restricted],
)
print(
    "Verified 10 x 480 final scores, six budget prefixes, 2,244 repair trajectories and four original paired tests."
)
if "partial" in sys.argv:
    sys.exit()
get_manifest = get("manifest.json")
out = {}
stats = get("stats.json")
seen = set()
groups = defaultdict(list)
for x in get("first.json"):
    k, r, m, c = x["k"], x["run"], x["m"], x["code"]
    assert (k, r, c) not in out and x["id_sha"] not in seen
    seen.add(x["id_sha"])
    sc, u = grade(k, x["plan"])
    assert flag[k] and x["initial"] == flag[k] and x["conflict"] == u
    assert x["values"] == [
        sc[1],
        int(u == flag[k]),
        sc[3],
        sc[3] - sc[2],
        int(bool(u and u != flag[k])),
        sc[0],
    ]
    if m in ("diag", "task_binary"):
        assert x["plan"] == arms[k, r, m][2]
    assert x["wire"] == get_manifest["wires"][k]["binary" if c == "00" else m]
    out[k, r, c] = x["values"]
    groups[c].append(x["values"])
assert len(out) == 1620
for c, v in groups.items():
    assert list(map(sum, zip(*v))) == stats["cells"][c]["total"]


def expr(coeff):
    return lambda k, r, i: sum(
        u * out[k, r, c][i] for u, c in zip(coeff, ("00", "10", "01", "11"))
    )


check(
    {"P": (expr([-1, 1, -1, 1]), 2), "R": (expr([-1, -1, 1, 1]), 2)},
    stats["primary"],
    [restricted] * 2,
)
check(
    {
        n: (expr(co), 1)
        for n, co in [
            ("P0", [-1, 1, 0, 0]),
            ("P1", [0, 0, -1, 1]),
            ("R0", [-1, 0, 1, 0]),
            ("R1", [0, -1, 0, 1]),
            ("PxR", [1, -1, -1, 1]),
        ]
    },
    stats["secondary"],
    [restricted] * 2,
)
print(
    "Verified 1,620 factorial first repairs, 4 primary and 10 secondary paired tests including Holm corrections."
)
