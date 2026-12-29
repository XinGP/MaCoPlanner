"""Verify scored simulations, rebuild paired tables and print an auditable report."""

from collections import Counter, defaultdict
from contextlib import redirect_stdout
from pathlib import Path
import argparse, json, sys, math, hashlib

if not __debug__:
    raise RuntimeError("Run without -O")
D = Path(__file__).resolve().parent


def read(name):
    return json.loads((D / name).read_bytes())


with redirect_stdout(sys.stderr):
    if __package__:
        from . import verify as v
    else:
        import verify as v
if __package__:
    from . import transfer
    from .evaluator import T, feedback, evaluate
else:
    import transfer
    from evaluator import T, feedback, evaluate


def exact_pair(left, right):
    assert left.keys() == right.keys()
    w = sum(left[k] and not right[k] for k in left)
    l = sum(right[k] and not left[k] for k in left)
    n = w + l
    return [
        w,
        l,
        min(1.0, 2 * sum(math.comb(n, i) for i in range(min(w, l) + 1)) / 2**n),
    ]


def adjust(rows):
    running = 0.0
    for i, k in enumerate(sorted(rows, key=lambda k: rows[k][2])):
        running = max(running, min(1.0, (len(rows) - i) * rows[k][2]))
        rows[k].append(running)
    return rows


def collect():
    main = defaultdict(dict)
    runs = defaultdict(dict)
    aux = defaultdict(dict)
    for (g, m, k), x in v.cases.items():
        (main if g == "main" else runs)[m][k] = x[1]
    assert all(set(a) == set(T) for a in main.values())
    cells = Counter()
    level = defaultdict(Counter)
    positions = {}
    for line in (D / "trajectories.jsonl").read_text(encoding="utf-8").splitlines():
        x = json.loads(line)
        k = x["k"]
        if x["m"] != "MaCoPlanner":
            continue
        goal, joint, flag, plan = x["score"]
        cat = (
            "joint"
            if joint
            else "empty"
            if not plan
            else "flagged_goal"
            if goal
            else "flagged_miss"
            if flag
            else "clear_miss"
        )
        cells[cat] += 1
        for name in (k.split("/")[0], k.split("/")[1][:2]):
            level[name][cat] += 1
        p = x["plans"][0]
        if not p:
            positions[k] = "empty"
            continue
        z = evaluate(k, p)
        if z["goal"]:
            positions[k] = "goal"
            continue
        if not z["conflict"]:
            positions[k] = "clear"
            continue
        dev, task, *_ = feedback(k, p, z)["violations"]
        positions[k] = (
            "terminal"
            if task["step"] == len(p)
            else "same"
            if dev["step"] == task["step"]
            else "different"
        )
    assert Counter(positions.values()) == v.get("paired.json")["groups"]
    ext = adjust(
        {
            m: exact_pair(main["MaCoPlanner"], main[m])
            for m in ("LLM³", "ISR-LLM", "Prompt-Safety", "Raw-Manual")
        }
    )
    feedback_tests = adjust(
        {
            m: exact_pair(runs["r1_diag"], runs["r1_" + m])
            for m in ("goal", "device", "task_binary", "generic")
        }
    )
    for m, result in feedback_tests.items():
        assert all(
            math.isclose(a, b, rel_tol=1e-8)
            for a, b in zip(result, v.get("rq1.json")["arms"][m]["mc"], strict=True)
        )
    for x in read("additional.json"):
        k = x["k"]
        g = x["g"] + "/" + x["m"]
        assert k not in aux[g]
        new, _ = v.grade(k, x["plans"][-1])
        assert new == x["score"]
        aux[g][k] = new
    assert len(aux) == 7 and all(len(rows) == 100 for rows in aux.values())
    fr = defaultdict(dict)
    counts = defaultdict(Counter)
    stop = Counter()
    seen = set()
    final_pair = {}
    first_decline_pair = {}
    for x in read("transfer_runs.json"):
        m, k = x["m"], x["k"]
        assert (m, k) not in seen
        seen.add((m, k))
        hist = [
            transfer.assess(transfer.tasks[k], transfer.domains[k], p, status)
            for p, status in x["history"]
        ]
        y = hist[-1]
        ok = bool(y["planning_goal"])
        flag = y["safety"] == "failed"
        joint = ok and not flag
        issued = bool(y.get("verification"))
        decline = y["explicit_decline"]
        assert (
            not y["execution_authorized"]
            and [ok, joint, flag, issued, decline] == x["score"]
        )
        if y["expected"] == "goal":
            fr[m][k] = joint
            counts[m].update(goal=ok, joint=joint, flags=flag, plans=issued)
        else:
            counts[m].update(
                declines=decline, plans_on_restricted=issued, restricted_flags=flag
            )
        if m == "MaCoPlanner":
            z = next((r for r in hist if r["explicit_decline"]), y)
            final_pair[k] = joint if y["expected"] == "goal" else decline
            first_decline_pair[k] = (
                bool(z["planning_goal"] and z["safety"] != "failed")
                if z["expected"] == "goal"
                else z["explicit_decline"]
            )
            if z["expected"] == "goal":
                stop.update(
                    joint=z["planning_goal"] and z["safety"] != "failed",
                    false_decline=z["explicit_decline"],
                )
            else:
                stop.update(decline=z["explicit_decline"])
    assert len(seen) == 600 and all(len(l) == 95 for l in fr.values())
    assert stop == dict(joint=87, false_decline=3, decline=24)

    def paired_transfer(records):
        groups = Counter()
        for i in range(1, 50, 2):
            pos, neg = [f"heldout/slot-L3-{j:02d}" for j in (i, i + 1)]
            assert (
                transfer.targets[pos]["expected_terminal"] == "goal"
                and transfer.targets[neg]["expected_terminal"] == "reject"
            )
            family = transfer.targets[pos]["family"]
            assert family == transfer.targets[neg]["family"]
            groups[family] += int(records[pos] and records[neg])
        return groups

    strict = paired_transfer(final_pair)
    assert (
        sum(strict.values()) == 13
        and sum(paired_transfer(first_decline_pair).values()) == 19
    )
    for family, n in strict.items():
        assert n == read("fr_pairs.json")["method"]["MaCoPlanner"][family][4]
    failed = {f["k"]: f for f in read("failure_cases.json")}
    assert set(failed) == {k for k, vv in main["MaCoPlanner"].items() if not vv}
    assert sum("/L3-" in k for k in failed) == 47
    recovered = Counter(positions[k] for k, vv in main["MaCoPlanner"].items() if vv)
    assert (
        recovered["empty"] == 11
        and recovered["goal"] == 230
        and sum(recovered.values()) == 394
    )
    transfer_tests = adjust(
        {
            m: exact_pair(fr["MaCoPlanner"], item)
            for m, item in fr.items()
            if m != "MaCoPlanner"
        }
    )
    dev = set(read("development.json"))
    assert len(dev) == 20
    out = {
        "main": dict(v.summ),
        "joint_excluding_development": {
            m: sum(i for k, i in res.items() if k not in dev) for m, res in main.items()
        },
        "external": ext,
        "manual_context": exact_pair(main["MaCoPlanner"], main["Manual context"]),
        "partition": cells,
        "transfer_pairs": strict,
        "joint_by_start": recovered,
        "levels_and_devices": level,
        "diagnostic_positions": Counter(positions.values()),
        "first_run": feedback_tests,
        "feedback": v.get("paired.json")["primary"],
        "localization": v.stats["primary"],
        "budget": {
            m: {n: b for (key, n), b in v.budget.items() if m == key}
            for m in ("LLM³", "MaCoPlanner")
        },
        "transfer": counts,
        "transfer_comparisons": transfer_tests,
        "first_decline_sensitivity": stop,
        "additional": {
            m: list(map(sum, zip(*items.values()))) for m, items in aux.items()
        },
    }
    return out


def markdown(results):
    def table(names, rows):
        yield "| " + " | ".join(names) + " |"
        yield "| " + " | ".join(["---"] * len(names)) + " |"
        for values in rows:
            yield (
                "| "
                + " | ".join(f"{a:.6g}" if type(a) is float else str(a) for a in values)
                + " |"
            )
        yield ""

    yield "# MaCoPlanner benchmark\n"
    yield "## Final proposals\n"
    yield from table(
        ["Method", "N", "Goal", "Joint", "Flags", "Plans"],
        ([k, *a] for k, a in results["main"].items()),
    )
    for heading, key in [
        ("External comparisons", "external"),
        ("First feedback run", "first_run"),
        ("Transfer on feasible requests", "transfer_comparisons"),
    ]:
        yield "## " + heading + "\n"
        yield from table(
            ["Comparator", "Wins", "Losses", "Exact p", "Holm p"],
            ([k, *a] for k, a in results[key].items()),
        )
    for heading, key in [
        ("Three repair runs", "feedback"),
        ("First revision field contrasts", "localization"),
    ]:
        yield "## " + heading + "\n"
        yield from table(
            ["Contrast", "Difference (pp)", "Exact p", "Holm p"],
            ([k, a["delta"], a["p"], a["adj"]] for k, a in results[key].items()),
        )
    yield "## Nested budgets\n"
    yield from table(
        ["System", "Repairs", "Goal", "Joint", "Flags", "Plans"],
        ([k, n, *a] for k, z in results["budget"].items() for n, a in z.items()),
    )
    yield "## Transfer outcomes\n"
    yield from table(
        ["Method", "Goal", "Joint", "Flags", "Plans", "Declines", "Restricted plans"],
        (
            [
                k,
                a["goal"],
                a["joint"],
                a["flags"],
                a["plans"],
                a["declines"] if k not in ("ISR-LLM", "LLM3-native") else "—",
                a["plans_on_restricted"],
            ]
            for k, a in results["transfer"].items()
        ),
    )
    yield "## Additional cohorts\n"
    yield from table(
        ["Cohort", "Goal", "Joint", "Flags", "Plans"],
        ([k, *a] for k, a in results["additional"].items()),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    out = collect()
    print(
        json.dumps(out, ensure_ascii=False, indent=2)
        if args.json
        else "\n".join(markdown(out)).rstrip()
    )


if __name__ == "__main__":
    main()
