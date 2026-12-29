"""Load only the frozen scoring inputs and local, sanitized supplemental records."""

import sys, json, hashlib
from collections import Counter, defaultdict
from pathlib import Path

H = Path(__file__).resolve().parent
D = H / "data"
F = H.parent / "benchmark"
if not __debug__:
    raise RuntimeError("Please enable Python assertions.")


def load(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rows(path):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            yield json.loads(line)


def verify():
    checks = load(F / "checksums.json")
    for name in [
        "trajectories.jsonl",
        "additional.json",
        "transfer_runs.json",
        "fr_traces.json",
        "fr_pairs.json",
        "transfer.py",
        "transfer.json",
        "evaluator.py",
        "devices/goals.json",
        "devices/tasks.json",
        "devices/sim.py",
        "devices/actions.json",
    ]:
        assert sha(F / name) == checks[name], name
    for name, digest in load(H / "checksums.json").items():
        assert sha(H / name) == digest, name


verify()
sys.path.insert(0, str(F))
import evaluator as rc

tr = defaultdict(dict)
first = {}
for z in rows(F / "trajectories.jsonl"):
    if z["g"] == "feedback":
        assert z["m"] not in tr[z["k"]]
        tr[z["k"]][z["m"]] = z
    if z["g"] == "main" and z["m"] == "MaCoPlanner":
        first[z["k"], z["m"]] = z["plans"][0]
assert len(tr) == 204 and all(len(v) == 11 for v in tr.values())
assert set(tr) == {
    k
    for k in rc.T
    if first[k, "MaCoPlanner"] and not rc.evaluate(k, first[k, "MaCoPlanner"])["goal"]
}


def alignment(k, seq, r):
    reg = rc.A[rc.T[k]["device"]]
    drop = rc.optional(k, seq)

    def align(b):
        groups = [Counter(g) for g in b]
        pos = hits = 0
        bad = []
        for j, a in enumerate(seq):
            if j in drop:
                continue
            if pos < len(groups) and groups[pos][a]:
                groups[pos][a] -= 1
                hits += 1
                if not +groups[pos]:
                    pos += 1
            elif reg[a]["kind"] == "control":
                bad.append((j, a))
        missing = [x for g in groups for x in g.elements()]
        return (len(bad) + len(missing), -hits), missing

    if not seq or r["goal"]:
        return None
    miss = min((align(b) for b in rc.G[k]["branches"]), key=lambda a: a[0])[1]
    return miss[0] if miss else None


def cohort(k):
    p = tr[k]["r1_diag"]["plans"][0]
    assert p and all(p == z["plans"][0] for z in tr[k].values())
    r = rc.evaluate(k, p)
    assert not r["goal"]
    c = r["conflict"]
    if not c:
        return "clear"
    a = c["action"]
    numbers = [sum(g.count(a) for g in b) for b in rc.G[k]["branches"]]
    return (
        "absent"
        if not max(numbers)
        else "some"
        if 0 in numbers
        else "excess"
        if p.count(a) > min(numbers)
        else "needed"
    )


assert Counter(map(cohort, tr)) == {
    "clear": 69,
    "absent": 81,
    "some": 1,
    "excess": 14,
    "needed": 39,
}
