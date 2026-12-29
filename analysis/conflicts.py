"""Rebuild exploratory RQ2 results from the archived benchmark actions, without model calls."""

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
# The standalone replay archive has rq2/ inside its root.
D = HERE.parent / "benchmark"
sys.path.insert(0, str(D))
from evaluator import A, T, evaluate  # noqa: E402


def read(name):
    return json.loads((D / name).read_bytes())


def ev(k, p):
    if not p:
        return dict(out="empty", rule=None, action=None, step=None, joint=0, goal=0)
    r = evaluate(k, p)
    c = r["conflict"] or {}
    return dict(
        out="flag" if c else ("joint" if r["joint"] else "miss"),
        rule=c.get("rule"),
        action=c.get("action"),
        step=c.get("step"),
        joint=int(r["joint"]),
        goal=int(r["goal"]),
    )


def sig(c):
    return (c["rule"], c["action"])


def classify(o, q):
    return ("repeat" if q["rule"] == o["rule"] else "other") if q["rule"] else q["out"]


def evidence(k, p, q, o, t):
    assert (
        o["action"]
        and t["action"]
        and p[o["step"] - 1] == o["action"]
        and q[t["step"] - 1] == t["action"]
    )
    i = o["step"] - 1
    cut = p[:i] + p[i + 1 :]
    v = ev(k, cut)
    kind = A[T[k]["device"]][o["action"]]["kind"]
    matched = sig(v) == sig(t)
    if matched:
        assert v["step"] > i
    equal = matched and cut[: v["step"]] == q[: t["step"]]
    if t["action"] not in p:
        cat = "new_action"
    elif equal:
        cat = "same_prefix"
    elif matched:
        cat = "same_pair"
    else:
        cat = "changed_context"
    return dict(
        category=cat,
        removed_kind=kind,
        cut_result=v,
        original_positions=[j + 1 for j, a in enumerate(p) if a == t["action"]],
        new_kind=A[T[k]["device"]][t["action"]]["kind"],
    )


def cnt(rows, *fs):
    return dict(Counter("|".join(str(x[f]) for f in fs) for x in rows).most_common())


def roll(a, n):
    s = a["history"][min(n, a["repairs"])]
    return classify(a["initial"], s)


def measures(a):
    u = a["first"]
    v = a["last"]
    s = a["history"]
    o = s[0]
    return dict(
        repeat=u == "repeat",
        exact_repeat=u == "repeat" and sig(o) == sig(s[1]),
        other=u == "other",
        empty=u == "empty",
        any=u in ("repeat", "other"),
        clear=u in ("joint", "miss"),
        joint=u == "joint",
        final_joint=v == "joint",
        final_flag=v in ("repeat", "other"),
        final_empty=v == "empty",
        final_repeat=v == "repeat",
        final_clear_miss=v == "miss",
        returned=any(t["rule"] == o["rule"] for t in s[2:]) and u == "other",
        goal_flagged=(v in ("repeat", "other") and bool(s[-1]["goal"])),
        ever_repeat=any(t["rule"] == o["rule"] for t in s[1:]),
        adjacent=sum(
            bool(t["rule"]) and t["rule"] == y["rule"]
            for t, y in zip(s, s[1:], strict=False)
        ),
        other_events=sum(
            bool(t["rule"] and y["rule"]) and t["rule"] != y["rule"]
            for t, y in zip(s, s[1:], strict=False)
        ),
        opportunities=sum(bool(t["rule"]) for t in s[:-1]),
    )


def totals(rows):
    return (
        dict(Counter({n: sum(measures(x)[n] for x in rows) for n in measures(rows[0])}))
        if rows
        else {}
    )


def subset(rows, f):
    return {
        key: totals([a for a in rows if a[f] == key])
        for key in sorted(set(a[f] for a in rows))
    }


def exact(v):
    c = Counter({0: 1})
    for u in v:
        if not u:
            continue
        t = Counter()
        for i, n in c.items():
            t[i + u] += n
            t[i - u] += n
        c = t
    return sum(n for i, n in c.items() if abs(i) >= abs(sum(v))) / sum(c.values())


def cycles(a):
    h = a["history"]
    ps = a["plans"]
    tri = [
        i
        for i in range(len(h) - 2)
        if h[i]["rule"] and h[i + 1]["rule"] and h[i]["rule"] != h[i + 1]["rule"]
    ]
    aba = [i for i in tri if h[i]["rule"] == h[i + 2]["rule"]]
    return dict(
        adjacent=any(
            x["rule"] and x["rule"] == y["rule"] for x, y in zip(h, h[1:], strict=False)
        ),
        aba=bool(aba),
        exact_aba=any(ps[i] == ps[i + 2] for i in aba),
        sustained=any(i + 1 in aba for i in aba),
        either=bool(aba or measures(a)["adjacent"]),
        any_revisit=len([x for x in h if x["rule"]])
        > len({x["rule"] for x in h if x["rule"]}),
        eligible=bool(tri),
        events=len(aba),
        opps=len(tri),
        initial_aba=0 in aba,
    )


def cycrows(rows):
    return {k: sum(cycles(x)[k] for x in rows) for k in cycles(rows[0])}


def contrast(arrays, weights, boot):
    """Exchange all three draws of each task together, then resample whole tasks."""
    mat = np.array(arrays, dtype=int).reshape(len(arrays), 135, 3).sum(axis=2)
    diff = np.array(weights) @ mat
    den = 405 * sum(v for v in weights if v > 0)
    return dict(
        counts=mat.sum(axis=1).tolist(),
        pp=100 * int(diff.sum()) / den,
        ci=np.percentile((boot @ diff) * 100 / den, [2.5, 97.5]).tolist(),
        p=exact(diff.tolist()),
    )


def holm(terms):
    largest = 0
    for j, t in enumerate(sorted(terms.values(), key=lambda t: t["p"])):
        largest = max(largest, min(1, t["p"] * (len(terms) - j)))
        t["adjusted"] = largest
    return terms


def rebuild():
    if not __debug__:
        raise RuntimeError("Assertions must be enabled. Omit -O.")
    for fn, digest in read("checksums.json").items():
        assert hashlib.sha256((D / fn).read_bytes()).hexdigest() == digest, fn
    arms = ["task_binary", "diag", "goal"]
    records = {}
    initial = {}
    data = []
    for x in map(json.loads, (D / "trajectories.jsonl").read_bytes().splitlines()):
        if x["g"] != "feedback":
            continue
        m = x["m"][3:]
        r = int(x["m"][1])
        k = x["k"]
        ps = x["plans"]
        if m not in arms:
            continue
        assert initial.setdefault(k, ps[0]) == ps[0]
        assert 2 <= len(ps) <= 10
        ss = [ev(k, p) for p in ps]
        o, u, z = ss[0], ss[1], ss[-1]
        assert x["score"] == [
            z["goal"],
            z["joint"],
            int(bool(z["rule"])),
            int(bool(ps[-1])),
        ]
        assert not any(t["goal"] for t in ss[:-1])
        if not o["rule"]:
            continue
        first = classify(o, u)
        last = classify(o, z)
        device = k.split("/")[0]
        rec = dict(
            task=k,
            run=r,
            method=m,
            device=device,
            level=k.split("/")[1][:2],
            first=first,
            last=last,
            initial=o,
            revision=u,
            final=z,
            repairs=len(ps) - 1,
            history=ss,
        )
        if first == "other":
            rec.update(evidence(k, *ps[:2], o, u))
            j = u["step"] - 1
            reverse = ev(k, ps[1][:j] + ps[1][j + 1 :])
            rec["backcheck"] = reverse
            rec["old_pair_after_cut"] = sig(reverse) == sig(o)
            rec["original_action_retained"] = o["action"] in ps[1]
            rec["return_original"] = any(t["rule"] == o["rule"] for t in ss[2:])
        rec.update(plans=ps)
        records[k, r, m] = rec
        data.append(rec)
    assert len(records) == len(data) == 1215 and len(initial) == 204
    keys = sorted(set(k for k, r, m in records))
    assert len(keys) == 135
    idx = [(k, r) for k in keys for r in (1, 2, 3)]
    for item in read("first.json"):
        if item["code"] not in ("00", "11"):
            continue
        a = records[item["k"], item["run"], item["m"]]
        assert (
            item["plan"] == a["plans"][1] and item["conflict"] == a["revision"]["rule"]
        )

    def pool(m):
        return [records[k, r, m] for k, r in idx]

    summary = {}
    for m in arms:
        rows = pool(m)
        sw = [a for a in rows if a["first"] == "other"]
        summary[m] = dict(
            totals=totals(rows),
            by_run=subset(rows, "run"),
            by_device=subset(rows, "device"),
            by_level=subset(rows, "level"),
            by_first=subset(rows, "first"),
            switched_tasks=len({a["task"] for a in sw}),
            switch_cat=cnt(sw, "category", "removed_kind"),
            switches=cnt(sw, "category"),
            reverse_matches=sum(a["old_pair_after_cut"] for a in sw),
            reverse_then_return=sum(
                a["old_pair_after_cut"] and a["return_original"] for a in sw
            ),
            return_then_joint=sum(
                a["return_original"] and a["final"]["joint"] for a in sw
            ),
            switch_final=subset(sw, "category"),
            switch_device=cnt(sw, "device", "category"),
            rule_pairs=Counter(
                a["initial"]["rule"] + " → " + a["revision"]["rule"] for a in sw
            ).most_common(),
            budget={
                n: dict(Counter(roll(a, n) for a in rows)) for n in (1, 2, 3, 5, 7, 9)
            },
        )
    b, d, g = map(pool, arms)
    for rows, expected in [(b, [178, 34, 106, 71]), (d, [126, 100, 51, 93])]:
        assert [
            totals(rows)[f] for f in ["repeat", "other", "empty", "joint"]
        ] == expected
    pairs = list(zip(b, d, strict=True))
    both = [(x, y) for x, y in pairs if "empty" not in (x["first"], y["first"])]
    summary["paired"] = dict(
        matrix=dict(Counter(x["first"] + " → " + y["first"] for x, y in pairs)),
        both=[len(both), *[totals(col) for col in zip(*both, strict=True)]],
        switched_from=cnt([x for x, y in pairs if y["first"] == "other"], "first"),
        switched_to=cnt([y for x, y in pairs if x["first"] == "other"], "first"),
    )
    for m in arms:
        rows = pool(m)
        for f in ("repeat", "other"):
            z = [a for a in rows if a["first"] == f]
            summary[m][f + "_next"] = dict(
                Counter(
                    "stopped"
                    if len(a["history"]) < 3
                    else classify(a["revision"], a["history"][2])
                    for a in z
                )
            )
            summary[m][f + "_final"] = dict(
                Counter(classify(a["revision"], a["final"]) for a in z)
            )

    cy = {}
    for m in arms:
        rows = pool(m)
        cy[m] = cycrows(rows)
        cy[m]["outcome_aba"] = cnt([x for x in rows if cycles(x)["aba"]], "last")
        cy[m]["outcome_sustained"] = cnt(
            [x for x in rows if cycles(x)["sustained"]], "last"
        )
        cy[m]["by_run"] = [
            cycrows([x for x in rows if x["run"] == r]) for r in (1, 2, 3)
        ]
        cy[m]["by_device"] = {
            k: cycrows([x for x in rows if x["device"] == k])
            for k in ("engine", "generator", "laser", "vfd")
        }
        cy[m]["tasks"] = len(set(x["task"] for x in rows if cycles(x)["aba"]))
        cy[m]["high_frequency"] = Counter(
            x["task"] for x in rows if cycles(x)["sustained"]
        ).most_common()
    # Reuse the two diagonal conditions, never count them as new draws.
    fac = {}
    for x in read("first.json"):
        k, r, code = x["k"], x["run"], x["code"]
        p = initial[k]
        q = x["plan"]
        o = ev(k, p)
        t = ev(k, q)
        f = classify(o, t)
        cat = evidence(k, p, q, o, t)["category"] if f == "other" else None
        fac[k, r, code] = dict(
            repeat=f == "repeat",
            other=f == "other",
            empty=f == "empty",
            any=bool(t["rule"]),
            clear=bool(q) and not t["rule"],
            joint=t["joint"],
            cut=cat in ["same_prefix", "same_pair"],
            new_action=cat == "new_action",
            context=cat == "changed_context",
        )

    assert len(fac) == 1620
    boot = np.random.default_rng(12282026).multinomial(
        135, np.full(135, 1 / 135), size=30000
    )
    response = (
        "repeat",
        "exact_repeat",
        "other",
        "empty",
        "any",
        "clear",
        "joint",
        "final_joint",
        "final_flag",
        "final_empty",
        "final_repeat",
        "ever_repeat",
    )
    patterns = ("adjacent", "aba", "exact_aba", "sustained", "either", "any_revisit")
    families = {}
    for label, metric, fields in [
        ("Response", measures, response),
        ("History", cycles, patterns),
    ]:
        values = [[metric(a) for a in rows] for rows in (b, d)]
        families[label] = holm(
            {
                f: contrast(
                    [[item[f] for item in group] for group in values], [-1, 1], boot
                )
                for f in fields
            }
        )
    families["Location"] = holm(
        {
            f: contrast(
                [[fac[k, r, c][f] for k, r in idx] for c in ("00", "10", "01", "11")],
                [-1, 1, -1, 1],
                boot,
            )
            for f in fac[keys[0], 1, "00"]
        }
    )
    summary["patterns"] = cy
    summary["tests"] = families
    # Cross-check the manuscript's paired denominators and the two worked examples.
    assert [len(both), *[totals(col)["repeat"] for col in zip(*both, strict=True)]] == [
        267,
        156,
        92,
    ]
    assert [len(both), *[totals(col)["any"] for col in zip(*both, strict=True)]] == [
        267,
        190,
        162,
    ]
    assert summary["diag"]["switches"] == dict(
        same_prefix=37, same_pair=25, changed_context=23, new_action=15
    )
    assert [
        summary["diag"][f]
        for f in ("reverse_matches", "reverse_then_return", "return_then_joint")
    ] == [25, 19, 11]
    assert [t["rule"] for t in records["engine/L3-38", 1, "diag"]["history"]] == [
        "common.engine_phase",
        "E.rpm",
    ] * 5
    assert [t["out"] for t in records["generator/L2-28", 1, "diag"]["history"]] == [
        "flag",
        "flag",
        "joint",
    ]
    assert records["generator/L3-19", 1, "diag"]["old_pair_after_cut"]
    for a in data:
        a["patterns"] = cycles(a)
    return summary, data


def markdown(summary):
    print("# RQ2 exploratory replay\n")
    print(
        "Each condition contains three draws on 135 flagged starts. "
        "The original primary contrasts retain their own correction families.\n"
    )
    print("## First revision pairs\n")
    order = ("repeat", "other", "empty", "miss", "joint")
    print("|Warning vs dual|" + "|".join(order) + "|")
    print("|---|" + "---:|" * 5)
    for row in order:
        print(
            "|"
            + row
            + "|"
            + "|".join(
                str(summary["paired"]["matrix"].get(row + " → " + col, 0))
                for col in order
            )
            + "|"
        )
    print("\n## Switches and history patterns\n")
    print(
        "|Condition|Same prefix|Other match|Existing action, no match|New action|"
        "AA|ABA|ABAB|Any recurrence|Final joint|Final flag|"
    )
    print("|---|" + "---:|" * 10)
    for arm in ["goal", "task_binary", "diag"]:
        t = summary[arm]
        c = summary["patterns"][arm]
        values = [
            t["switches"][f]
            for f in ("same_prefix", "same_pair", "changed_context", "new_action")
        ]
        values.extend(c[f] for f in ("adjacent", "aba", "sustained", "any_revisit"))
        values.extend(t["totals"][f] for f in ("final_joint", "final_flag"))
        print("|" + arm + "|" + "|".join(map(str, values)) + "|")
    for name, terms in summary["tests"].items():
        print("\n## " + name + "\n")
        print(
            "|Endpoint|Counts in contrast order|Change (pp)|95% interval|Raw p|Holm p|"
        )
        print("|---|---|---:|---|---:|---:|")
        for field, t in terms.items():
            ns = " / ".join(map(str, t["counts"]))
            lo, hi = t["ci"]
            print(
                f"|{field}|{ns}|{t['pp']:+.2f}|[{lo:.2f}, {hi:.2f}]|"
                f"{t['p']:.6g}|{t['adjusted']:.6g}|"
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, help="Optional folder for JSON and per-history traces"
    )
    args = parser.parse_args()
    results, details = rebuild()
    if args.output:
        args.output.mkdir(parents=True, exist_ok=True)
        (args.output / "conflicts.json").write_text(
            json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        with (args.output / "histories.jsonl").open("w", encoding="utf-8") as handle:
            for entry in details:
                print(json.dumps(entry, ensure_ascii=False), file=handle)
    markdown(results)
