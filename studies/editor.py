"""Reissue every deterministic edit using the declared vocabulary and recorded word overlap."""

import json
from collections import Counter
import numpy as np
from scipy.stats import binomtest
import policy
from shared import D as DATA, F as P, load, rc as evaluator, first


def score(k, p):
    if not p:
        return dict(goal=False, joint=False, flag=False, plan=[], rule=None)
    t = evaluator.evaluate(k, p)
    assert not t["execution_authorized"]
    return dict(
        goal=bool(t["goal"]),
        joint=bool(t["joint"]),
        flag=bool(t["conflict"]),
        rule=(t["conflict"] or {}).get("rule"),
        plan=p,
    )


def exact(a):
    t = Counter({0: 1})
    for x in a:
        if not x:
            continue
        u = Counter()
        for y, w in t.items():
            u[x + y] += w
            u[y - x] += w
        t = u
    return sum(v for k, v in t.items() if abs(k) >= abs(sum(a))) / sum(t.values())


def paired(d, m):
    assert len(d) == len(m)
    a = [sum(ys) - 3 * x for x, ys in zip(d, m)]
    rng = np.random.default_rng(232)
    v = np.array(a) / 3
    draws = np.concatenate(
        [v[rng.integers(len(v), size=(1000, len(v)))].mean(axis=1) for _ in range(50)]
    )
    return dict(
        n=len(d),
        edit=sum(d),
        diag=sum(map(sum, m)),
        diag_runs=[sum(q) for q in zip(*m)],
        delta_pp=100 * sum(a) / (3 * len(d)),
        ci_pp=list(np.percentile(draws, [2.5, 97.5]) * 100),
        p=exact(a),
        n_diag_higher=sum(x > 0 for x in a),
        n_edit_higher=sum(x < 0 for x in a),
        ties=a.count(0),
    )


def each(rows):
    k = rows[-1]
    q = dict(
        goal=k["goal"],
        joint=k["joint"],
        flag=k["flag"],
        empty=not bool(k["plan"]),
        goal_flag=k["goal"] and k["flag"],
        miss_flag=not k["goal"] and k["flag"],
        miss_clear=bool(k["plan"]) and not k["goal"] and not k["flag"],
        repeat=bool(rows[0]["rule"] and rows[0]["rule"] == rows[1]["rule"]),
        first_flag=rows[1]["flag"],
        first_empty=not bool(rows[1]["plan"]),
        revisions=len(rows) - 1,
    )
    for i in (1, 3, 5, 7, 9):
        q["joint_" + str(i)] = rows[min(len(rows) - 1, i)]["joint"]
    return {k: int(z) for k, z in q.items()}


def exactpair(x, y):
    a = sum(v and not w for v, w in zip(y, x))
    b = sum(w and not v for v, w in zip(y, x))
    return dict(
        diag_only=a, edit_only=b, exact_p=binomtest(a, a + b).pvalue if a + b else 1.0
    )


def depth(v):
    return "L" + str(evaluator.T[v]["level"])


def run():
    z = load(DATA / "editor.json")
    allkeys = [x["k"] for x in z]
    assert len(set(allkeys)) == len(z) == 204
    D = {}
    M = {}
    S = {}
    W = {}
    edits = Counter()
    audit = Counter()
    for item in z:
        k = item["k"]
        rows = item["rows"]
        assert (
            rows[0]["plan"]
            and len(rows) <= 10
            and (rows[-1]["goal"] or len(rows) == 10)
        )
        assert first[k, "MaCoPlanner"] == rows[0]["plan"]
        t = evaluator.T[k]
        seen = set()
        policy_seen = set()
        for i, row in enumerate(rows):
            if i:
                prev = rows[i - 1]["plan"]
                fb = evaluator.feedback(k, prev, evaluator.evaluate(k, prev))
                msg = dict(
                    verification_feedback=fb,
                    task_instruction=t["instruction"],
                    initial_state=t["initial_state"],
                    allowed_actions=[dict(ids=evaluator.raw(k, t["allowed"]))],
                    evidence=[dict(text=" ".join(row["features"]))],
                )
                proposal = policy.attempt(msg, policy_seen)
                assert (
                    evaluator.tokens(k, proposal["plan"]) == row["plan"]
                    and proposal["edit"] == row["edit"]
                ), (k, i)
            assert (
                row["i"] == i
                and row["input_tokens"] <= 16000
                and row["output_tokens"] <= 1200
            )
            assert row["plan"] and set(row["plan"]) <= set(evaluator.T[k]["allowed"])
            assert all(row[a] == b for a, b in score(k, row["plan"]).items())
            if i:
                pr = rows[i - 1]["plan"]
                assert not rows[i - 1]["goal"]
                assert msg["verification_feedback"] == evaluator.feedback(
                    k, pr, evaluator.evaluate(k, pr)
                )
                edits[row["edit"]] += 1
                if rows[i - 1]["evidence_sha"] != row["evidence_sha"]:
                    audit["evidence_changed_after_submission"] += 1
                if row["edit"] == "no_fresh_supported_edit":
                    assert pr == row["plan"]
                else:
                    assert tuple(row["plan"]) not in seen
            seen.add(tuple(row["plan"]))
        D[k] = each(rows)
        S[k] = rows[0]["plan"]
        W[k] = rows[0]["flag"]
        audit["cases_with_repeated_unchanged"] += any(
            x["edit"] == "no_fresh_supported_edit" for x in rows
        )
        audit["cases_evidence_changed_across_repairs"] += (
            len({tuple(x["evidence_sha"]) for x in rows[1:]}) > 1
        )
        audit["max_output_tokens"] = max(
            audit["max_output_tokens"], max(x["output_tokens"] for x in rows)
        )
        audit["max_input_tokens"] = max(
            audit["max_input_tokens"], max(x["input_tokens"] for x in rows)
        )
    for line in (P / "trajectories.jsonl").open():
        r = json.loads(line)
        if r["g"] != "feedback" or r["m"] not in ("r1_diag", "r2_diag", "r3_diag"):
            continue
        k = r["k"]
        ps = r["plans"]
        assert ps[0] == S[k]
        rows = [score(k, p) for p in ps]
        assert not any(x["goal"] for x in rows[:-1])
        o = each(rows)
        assert r["score"] == [o["goal"], o["joint"], o["flag"], 1 - o["empty"]]
        j = int(r["m"][1])
        assert (k, j) not in M
        M[k, j] = o
    assert len(M) == 612

    def keys(ks):
        return [k for k in allkeys if ks(k)]

    def get(ks, a):
        return [D[k][a] for k in ks], [[M[k, j][a] for j in [1, 2, 3]] for k in ks]

    obj = {
        a: paired(*get(keys(lambda k: W[k]) if a == "repeat" else allkeys, a))
        for a in D[allkeys[0]]
    }
    obj["revisions"]["delta_mean"] = obj["revisions"].pop("delta_pp") / 100
    obj["revisions"]["ci_mean"] = [x / 100 for x in obj["revisions"].pop("ci_pp")]
    assert (
        obj["joint"]["diag_runs"] == [139, 136, 139]
        and obj["repeat"]["diag"] == 126
        and obj["flag"]["diag"] == 118
    )
    subgroups = {}
    for f in (
        lambda k: evaluator.T[k]["device"],
        depth,
        lambda k: "initial_flag" if W[k] else "initial_clear",
    ):
        for g in sorted(set(map(f, allkeys))):
            ks = keys(lambda k: f(k) == g)
            d, ms = get(ks, "joint")
            subgroups[g] = dict(
                n=len(ks),
                edit=sum(d),
                diag=sum(map(sum, ms)),
                diag_runs=[sum(y) for y in zip(*ms)],
                delta_pp=100 * (sum(map(sum, ms)) / 3 - sum(d)) / len(ks),
            )
    x, y = get(allkeys, "joint")
    rpt = [exactpair(x, list(yy)) for yy in zip(*y)]
    cross = Counter(f"{a}:{sum(b)}" for a, b in zip(x, y))
    return dict(
        metrics=obj,
        groups=subgroups,
        by_run_joint_mcnemar=rpt,
        cross=cross,
        edits=edits,
        audit=audit,
    )
