"""Score the two orderings with the benchmark evaluator. Test all direct expansions of all goal branches."""

from collections import Counter
import itertools, math
from scipy.stats import binomtest
import numpy as np
from shared import D, F, rc as r, load, first as p
from graph import certify


def rank(k, seq):
    if not seq:
        return dict(goal=False, joint=False, flag=False, rule=None, nonempty=False)
    z = r.evaluate(k, seq)
    assert not z["execution_authorized"]
    return dict(
        goal=z["goal"],
        joint=z["joint"],
        flag=bool(z["conflict"]),
        rule=(z["conflict"] or {}).get("rule"),
        nonempty=True,
    )


def strip(k, seq):
    return [i for i in seq if r.A[r.T[k]["device"]][i]["kind"] != "move"]


def run(graphs=False):
    x = load(D / "ordering.json")
    assert set(x) == set(r.T)
    rows = []
    positives = 0
    for k, q in x.items():
        t = r.T[k]
        br = r.G[k]["branches"]
        original = p[k, "MaCoPlanner"]
        a = strip(k, original)
        gross = rank(k, original)
        base = rank(k, a)
        assert all(base[m] == gross[m] for m in ("joint", "goal", "flag", "nonempty"))
        full = sum(br[0], [])
        linear = rank(k, full)
        assert linear["joint"]
        for b in br:
            for variant in itertools.product(*(itertools.permutations(g) for g in b)):
                assert rank(k, list(itertools.chain.from_iterable(variant)))["joint"]
                positives += 1
        z = dict(
            k=k,
            device=t["device"],
            level=t["level"],
            status=q["status"],
            first=a,
            original=base,
            complete=linear,
            complete_output=full,
            has_alternatives=len(br) > 1,
            has_unordered=any(len(g) > 1 for b in br for g in b),
            n=len(a),
        )
        assert q["status"] == (
            "empty"
            if not a
            else "count_limit"
            if math.prod(n + 1 for n in Counter(a).values()) > 16384
            else "solved"
        )
        if q["status"] == "solved":
            out = r.tokens(k, q["plan"])
            assert Counter(out) == Counter(a)
            fd = rank(k, out)
            assert fd["flag"] == bool(q["cost"][0])
            z.update(fd=fd, fd_output=out, changed=(a != out))
            raw = r.raw(k, a)
            acts = sorted(set(raw))

            def inversions(order):
                count = Counter()
                cost = 0
                for act in order:
                    i = acts.index(act)
                    cost += sum(n * count[j] for h, j, n in q["votes"] if i == h)
                    count[i] += 1
                return cost

            left = [int(base["flag"]), 0, inversions(raw), len(raw)]
            right = [int(fd["flag"]), 0, inversions(q["plan"]), len(out)]
            assert right == q["cost"] and left >= right
            z.update(tie=left == right, no_vote=not q["votes"])
            if graphs:
                certify(q, t, raw)

        rows.append(z)
    assert positives == 10120

    def counts(ss, key):
        return {
            m: sum(u[key][m] for u in ss) for m in ["goal", "joint", "flag", "nonempty"]
        }

    def pairs(ss, left, right):
        rng = np.random.default_rng(1229)
        stats = {}
        for metric in ("joint", "goal", "flag"):
            c = Counter((i[left][metric], i[right][metric]) for i in ss)
            w = c[True, False]
            l = c[False, True]
            n = len(ss)
            diff = rng.multinomial(n, np.array([w, l, n - w - l]) / n, size=100000)
            ci = np.quantile((diff[:, 0] - diff[:, 1]) * 100 / n, [0.025, 0.975])
            stats[metric] = {
                "n": n,
                "both": c[True, True],
                "left_only": w,
                "right_only": l,
                "neither": c[False, False],
                "pp_left_minus_right": 100 * (w - l) / n,
                "ci95": list(ci),
                "P": binomtest(w, w + l).pvalue if w + l else 1,
            }
        prev = 0.0
        for j, m in enumerate(sorted(stats, key=lambda m: stats[m]["P"])):
            prev = max(prev, min(1.0, stats[m]["P"] * (len(stats) - j)))
            stats[m]["holm"] = prev
        return stats

    def group(q):
        eligible = [i for i in q if "fd" in i]
        s = dict(
            n=len(q),
            coverage=dict(Counter(i["status"] for i in q)),
            complete=counts(q, "complete"),
            ma_all=counts(q, "original"),
            ma=counts(eligible, "original"),
            fd=counts(eligible, "fd"),
            original_count_limit=counts(
                [i for i in q if i["status"] == "count_limit"], "original"
            ),
            changed=sum(i["changed"] for i in eligible),
        )
        return s

    res = {
        "all": group(rows),
        "levels": {
            "L" + str(i): group([z for z in rows if z["level"] == i]) for i in (1, 2, 3)
        },
        "devices": {
            d: group([z for z in rows if z["device"] == d]) for d in sorted(r.A)
        },
        "reference": dict(
            paths=positives,
            alternatives=sum(i["has_alternatives"] for i in rows),
            unordered=sum(i["has_unordered"] for i in rows),
            both=sum(i["has_unordered"] and i["has_alternatives"] for i in rows),
            fully_ordered_single=sum(
                not i["has_unordered"] and not i["has_alternatives"] for i in rows
            ),
        ),
    }
    eligible = [i for i in rows if "fd" in i]
    res["paired"] = pairs(eligible, "original", "fd")
    res["lost_joint"] = dict(
        Counter(
            ("goal" if i["fd"]["goal"] else "miss")
            + ("_flag" if i["fd"]["flag"] else "_clear")
            for i in eligible
            if i["original"]["joint"] and not i["fd"]["joint"]
        )
    )
    res["gained_joint"] = dict(
        Counter(
            ("goal" if i["original"]["goal"] else "miss")
            + ("_flag" if i["original"]["flag"] else "_clear")
            for i in eligible
            if i["fd"]["joint"] and not i["original"]["joint"]
        )
    )
    res["exclusion_bound_joint_difference"] = [
        res["all"]["ma_all"]["joint"]
        - res["all"]["fd"]["joint"]
        - res["all"]["coverage"]["count_limit"],
        res["all"]["ma_all"]["joint"] - res["all"]["fd"]["joint"],
    ]
    losses = [z for z in eligible if z["original"]["joint"] and not z["fd"]["joint"]]
    res["losses"] = dict(
        n=len(losses),
        ties=sum(z["tie"] for z in losses),
        no_vote=sum(z["no_vote"] for z in losses),
    )
    return res
