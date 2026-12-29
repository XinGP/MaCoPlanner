#!/usr/bin/env python3
"""Reconstruct the paired sensitivity analysis from the released benchmark.

Use python -B stability.py /path/to/benchmark [--json].
Only the standard library and the supplied frozen scorer are needed. No writes.
"""

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from importlib import import_module
import json
from math import comb
from pathlib import Path
import sys

sys.dont_write_bytecode = True
BASE = "MaCoPlanner"
COMPARATORS = ("Unified IR", "Manual context", "LLM³")
DUAL = tuple(f"r{r}_diag" for r in (1, 2, 3))
ALERT = tuple(f"r{r}_task_binary" for r in (1, 2, 3))


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def bootstrap_sums(values):
    """Multiplicity of every possible sum in an n-out-of-n iid task bootstrap."""
    freqs = Counter(values)
    sums = {0: 1}
    for _ in values:
        out = defaultdict(int)
        for old, paths in sums.items():
            for val, freq in freqs.items():
                out[old + val] += paths * freq
        sums = out
    check(sum(sums.values()) == len(values) ** len(values), "bootstrap multiplicities")
    return sums


def percentile(dist, divisor):
    total = sum(dist.values())
    bounds, cdf = [], 0
    for d in sorted(dist):
        cdf += dist[d]
        while len(bounds) < 2 and cdf * 40 >= (1, 39)[len(bounds)] * total:
            bounds.append(round(d * 100 / divisor, 6))
        if len(bounds) == 2:
            break
    return bounds


def paired(values, draws=1):
    den = len(values) * draws
    return dict(
        n_tasks=len(values),
        effect_pp=round(100 * sum(values) / den, 6),
        task_bootstrap_95_pp=percentile(bootstrap_sums(values), den),
    )


def interaction(x, y):
    """x = other tasks, y = fully ordered. Preserve each vector of three paired draws."""
    a, b = len(x), len(y)
    numerator = b * sum(x) - a * sum(y)
    ci_counts = defaultdict(int)
    sums_x, sums_y = bootstrap_sums(x), bootstrap_sums(y)
    for i, ni in sums_x.items():
        for j, nj in sums_y.items():
            ci_counts[i * b - j * a] += ni * nj
    # All C(a+b,a) assignments of the pooled task scores to groups of fixed sizes.
    ways = {(0, 0): 1}
    remaining = a + b
    for score, count in sorted(Counter(x + y).items()):
        remaining -= count
        updated = defaultdict(int)
        choices = [comb(count, i) for i in range(count + 1)]
        for (n, s), multiple in ways.items():
            for i in range(max(0, a - n - remaining), min(count, a - n) + 1):
                updated[n + i, s + i * score] += multiple * choices[i]
        ways = updated
    total, pooled = comb(a + b, a), sum(x + y)
    check(sum(ways.values()) == total, "permutation multiplicities")
    extreme = sum(
        v
        for (n, s), v in ways.items()
        if abs((a + b) * s - a * pooled) >= abs(numerator)
    )
    return dict(
        contrast="other minus fully ordered",
        effect_pp=round(100 * numerator / (3 * a * b), 6),
        task_bootstrap_95_pp=percentile(ci_counts, 3 * a * b),
        exact_label_permutation_p=extreme / total,
    )


def mcnemar(a, b, keys):
    w = sum(a[k] > b[k] for k in keys)
    l = sum(a[k] < b[k] for k in keys)
    p = min(1.0, 2 * sum(comb(w + l, i) for i in range(min(w, l) + 1)) / 2 ** (w + l))
    return dict(wins=w, losses=l, exact_p=p)


def holm(rows):
    prev = 0.0
    for i, row in enumerate(sorted(rows, key=lambda x: x["exact_p"])):
        prev = max(prev, min(1.0, (len(rows) - i) * row["exact_p"]))
        row["holm_p"] = prev


def audit(root):
    manifest = json.loads((root / "checksums.json").read_text(encoding="utf8"))
    for name, digest in manifest.items():
        check(
            sha256((root / name).read_bytes()).hexdigest() == digest,
            f"checksum mismatch: {name}",
        )
    sys.path.insert(0, str(root))
    scorer = import_module("evaluator")
    check(Path(scorer.__file__).resolve().parent == root, "wrong replay module")
    final, initial = defaultdict(dict), defaultdict(dict)
    tracked = {BASE, *COMPARATORS, *DUAL, *ALERT}
    with (root / "trajectories.jsonl").open(encoding="utf8") as f:
        for r in map(json.loads, f):
            m, k, plans = r["m"], r["k"], r["plans"]
            if m not in tracked or r["g"] != (
                "feedback" if m in DUAL + ALERT else "main"
            ):
                continue
            check(
                k not in final[m] and 1 <= len(plans) <= 10,
                f"duplicate or invalid {m}/{k}",
            )
            initial[m][k] = plans[0]
            s = scorer.evaluate(k, plans[-1]) if plans[-1] else {}
            values = [
                bool(s.get("goal")),
                bool(s.get("joint")),
                bool(s.get("conflict")),
                bool(plans[-1]),
            ]
            check(values == r["score"], f"replay mismatch {m}/{k}")
            final[m][k] = int(values[1])
    keys = sorted(final[BASE])
    check(
        len(keys) == 480 and all(sorted(final[m]) == keys for m in COMPARATORS),
        "benchmark task set",
    )
    first = {k: scorer.evaluate(k, p) if p else {} for k, p in initial[BASE].items()}
    empty = [k for k in keys if not first[k]]
    goal = [k for k in keys if first[k].get("goal")]
    starts = [k for k in keys if first[k] and not first[k]["goal"]]
    check((len(empty), len(goal), len(starts)) == (21, 255, 204), "partition")
    for m in DUAL + ALERT:
        check(sorted(final[m]) == starts, f"unmatched tasks in {m}")
        check(
            all(initial[m][k] == initial[BASE][k] for k in starts),
            f"unmatched initial plans in {m}",
        )
    base = final[BASE]
    check(all(base[k] == int(first[k]["joint"]) for k in goal), "initial goal outcomes")
    fixed = dict(
        initial_goals=len(goal),
        initial_joint=sum(base[k] for k in goal),
        initial_no_plan=len(empty),
        recovered_no_plan=sum(base[k] for k in empty),
    )
    models = (BASE,) + DUAL
    rows = []
    for m in models:
        sub = {**base, **final[m]}
        cmp = {c: mcnemar(sub, final[c], keys) for c in COMPARATORS}
        rows.append(
            dict(
                history=m,
                joint_204=sum(sub[k] for k in starts),
                joint_480=sum(sub.values()),
                comparisons=cmp,
            )
        )
    holm([col for row in rows for col in row["comparisons"].values()])
    direct = {r: mcnemar(base, final[r], starts) for r in DUAL}
    holm(list(direct.values()))
    original_diff = [3 * base[k] - sum(final[m][k] for m in DUAL) for k in starts]
    devices = {}
    for device in sorted({scorer.T[k]["device"] for k in starts}):
        sub = [k for k in starts if scorer.T[k]["device"] == device]
        devices[device] = dict(
            n=len(sub), joint=[sum(final[m][k] for k in sub) for m in models]
        )

    def ordered(k):
        branches = scorer.G[k]["branches"]
        return len(branches) == 1 and all(len(group) == 1 for group in branches[0])

    scores, groups = {}, {}
    for label, single in (("fully_ordered", True), ("other", False)):
        subset = [k for k in starts if ordered(k) == single]
        d = [sum(final[m][k] for m in DUAL) for k in subset]
        w = [sum(final[m][k] for m in ALERT) for k in subset]
        scores[label] = [i - j for i, j in zip(d, w)]
        groups[label] = dict(
            benchmark_n=sum(ordered(k) == single for k in keys),
            dual=sum(d),
            warning=sum(w),
            draws=3 * len(subset),
            **paired(scores[label], 3),
        )
    groups["interaction"] = interaction(scores["other"], scores["fully_ordered"])
    check([r["joint_480"] for r in rows] == [394, 380, 377, 380], "substitution totals")
    check(
        groups["fully_ordered"]["benchmark_n"] == 282
        and groups["fully_ordered"]["n_tasks"] == 104,
        "work order strata",
    )
    return dict(
        fixed_276=fixed,
        comparison_joint_480={m: sum(final[m].values()) for m in COMPARATORS},
        histories=rows,
        original_vs_fresh_204=direct,
        original_minus_three_run_mean_204=paired(original_diff, 3),
        by_device=devices,
        dual_minus_warning_by_specification=groups,
    )


def render(a):
    print("Conditional repair sensitivity")
    print("Fixed tasks:", a["fixed_276"])
    print("Joint comparator counts:", a["comparison_joint_480"])
    print("Archive and substitutions, wins/losses, raw and Holm p (12 contrasts)")
    for r in a["histories"]:
        print(f"{r['history']}: {r['joint_204']}/204, {r['joint_480']}/480")
        for name, c in r["comparisons"].items():
            print(
                f"  {name}: {c['wins']}/{c['losses']}, {c['exact_p']:.6g}, {c['holm_p']:.6g}"
            )
    print("Archive versus each fresh repair, raw and Holm p (three contrasts)")
    for name, c in a["original_vs_fresh_204"].items():
        print(
            f"  {name}: {c['wins']}/{c['losses']}, {c['exact_p']:.6g}, {c['holm_p']:.6g}"
        )
    print("Archive minus fresh mean:", a["original_minus_three_run_mean_204"])
    print("Joint recoveries in archive, fresh 1, 2, 3")
    for d, counts in a["by_device"].items():
        print(" ", d, counts)
    print("Dual minus task feedback with a binary warning")
    for label, row in a["dual_minus_warning_by_specification"].items():
        print(" ", label, row)
    print(
        "Only 204 repair histories vary. The substitutions are not full benchmark reruns."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replay", type=Path)
    parser.add_argument(
        "--json", action="store_true", help="write JSON instead of a short report"
    )
    args = parser.parse_args()
    result = audit(args.replay.resolve())
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        render(result)
