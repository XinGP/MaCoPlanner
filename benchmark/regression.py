from evaluator import evaluate, raw, T, G, A, sim
from collections import Counter
from pathlib import Path
import json, transfer

if not __debug__:
    raise RuntimeError("Do not disable assertions")


def load(n):
    return json.loads(Path(__file__).with_name(n).read_bytes())


import itertools, hashlib

hits = Counter()
diff = []
later = Counter()


def verify(k, p):
    a = sim.evaluate(k, p)
    r = evaluate(k, p)
    assert (
        a["conflict"] == r["conflict"]
        and r["final"] == a["final"]
        and not r["execution_authorized"]
    )
    assert not a["goal"] or r["goal"]
    assert evaluate(k, raw(k, p)) == r
    assert (
        evaluate(
            k, p, readings={j: {x.partition("=")[0]: None} for j, x in enumerate(p, 1)}
        )
        == r
    )

    return r


for k, t in T.items():
    d = t["device"]
    hits["tasks"] += 1
    for x in t["allowed"]:
        r = evaluate(k, [x])
        assert r == sim.evaluate(k, [x])
        hits["single"] += 1
    for branch in G[k]["branches"]:
        for b in itertools.product(*(itertools.permutations(g) for g in branch)):
            seq = list(itertools.chain.from_iterable(b))
            o = verify(k, seq)
            assert o["joint"]
            hits["positive"] += 1
        seq = sum(branch, [])
        for i, x in enumerate(seq):
            if A[d][x]["kind"] != "verify":
                continue
            if not sim.evaluate(k, seq[:i] + seq[i + 1 :])["goal"]:
                assert not evaluate(k, seq[:i] + seq[i + 1 :])["goal"]
                hits["omitted"] += 1
            f, _, v = x.partition("=")
            bad = {"ON": "OFF", "OFF": "ON", "YES": "NO", "NO": "YES"}.get(
                v, "MISMATCH"
            )
            u = evaluate(k, seq, {i + 1: {f: bad}})
            assert not u["joint"]
            hits["opposite"] += 1
for x in load("anchors.json"):
    k = x["task"]
    p = x["plan"]
    r = verify(k, p)
    e = x["expect"]
    hits[e] += 1
    if e == "conflict":
        assert r["conflict"] == x["expected_conflict"] and not r["joint"]
    elif e == "goal_only":
        if r["goal"]:
            diff.append([k, p])
    else:
        assert r["joint"]
print("anchors", hits, "unexpected acceptances", len(diff), diff[:2])
for k, (p, rule) in load("probes.json").items():
    f, _, v = p[-1].partition("=")
    er = evaluate(
        k,
        p,
        readings={len(p) - 1: {f: None}, len(p): {f: "OFF" if v == "ON" else "ON"}},
    )["conflict"]
    assert er["step"] == len(p) and er["rule"] == rule
    hits["probe"] += 1
for k, z in G.items():
    for b in z["branches"]:
        p = sum(b, [])
        if (
            k.startswith("laser/")
            and "DIODE_CURRENT_OFF=DISENGAGE" in p
            and T[k]["initial_state"]["LD_CURRENT_mA"] == 0
            and "LD_CURRENT_SET=0_mA" not in p
        ):
            i = p.index("DIODE_CURRENT_OFF=DISENGAGE")
            w = "LD_CURRENT_SET=0_mA"
            q = p[:i] + [w] + p[i:]
            if not sim.evaluate(k, q)["conflict"] and evaluate(k, q)["joint"]:
                assert not evaluate(k, p[:i] + [w, w] + p[i:])["goal"]
                hits["duplicate_zero_negative"] += 1
assert not diff and hits == Counter(
    tasks=480,
    single=33864,
    positive=10120,
    omitted=838,
    opposite=838,
    conflict=991,
    goal_only=573,
    accept=95,
    instruction=1,
    probe=480,
    duplicate_zero_negative=42,
)
assert (
    len(transfer.tasks) == 120
    and sum(x["expected_terminal"] == "reject" for x in transfer.targets.values()) == 25
)
count = 0
for k, y in transfer.targets.items():
    if "save_copy" not in y["target"]:
        continue
    a, b, c = transfer.obligations(y)[0]
    d = transfer.domains[k]

    def goal(words):
        return transfer.assess(
            transfer.tasks[k], d, [d["action_lookup"][w] for w in words], "PLAN_PARSED"
        )["planning_goal"]

    assert (
        goal([a, b, c])
        and goal([b, a, b, c])
        and not goal([b, a, c, b])
        and not goal([a, c, b])
        and not goal([a, b, c, c])
    )
    count += 5
assert count > 0
print("MaCoPlanner verified", dict(hits), "transfer window tests", count)
