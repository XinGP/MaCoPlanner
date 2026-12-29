#!/usr/bin/env python3
"""Replay the archived four-device benchmark. Use python -B outcomes.py [benchmark_dir].
Outputs default to the script directory. Use --out to select another directory.
"""

import argparse
import csv
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

if not __debug__:
    raise RuntimeError("Run with assertions enabled.")
sys.dont_write_bytecode = True
here = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument(
    "benchmark_dir", nargs="?", type=Path, help="benchmark"
)
parser.add_argument(
    "--out", type=Path, default=here, help="destination for the four audit reports"
)
args = parser.parse_args()
if args.benchmark_dir is not None:
    root = args.benchmark_dir.resolve()
else:
    root = here.parent / "benchmark"
if root is None or not (root / "checksums.json").is_file():
    parser.error("Supply the path to the benchmark directory.")
out = args.out.resolve()
out.mkdir(parents=True, exist_ok=True)
read = lambda path: json.loads((root / path).read_bytes())
digest = lambda path: hashlib.sha256((root / path).read_bytes()).hexdigest()
for file, sha in read("checksums.json").items():
    assert digest(file) == sha, file
sys.path.insert(0, str(root))
import evaluator


def grade(k, p):
    if not p:
        return (0, 0, 0, 0), None
    s = evaluator.evaluate(k, p)
    assert not s["execution_authorized"]
    return (int(s["goal"]), int(s["joint"]), int(bool(s["conflict"])), 1), (
        s["conflict"] or {}
    ).get("rule")


def pct(num, den):
    return round(num * 100 / den, 2) if den else None


def wilson(s, n):
    z = 1.959963984540054
    mid = (s + z * z / 2) / (n + z * z)
    half = z * math.sqrt(s * (1 - s / n) + z * z / 4) / (n + z * z)
    return [round(100 * x, 2) for x in (mid - half, mid + half)]


def save_csv(name, rows):
    with (out / name).open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def save_json(name, data):
    (out / name).write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def category(g, j, v, p):
    if j:
        return "joint"
    if not p:
        return "no_plan"
    if g:
        return "goal_with_conflict"
    return "miss_with_conflict" if v else "clear_miss"


def summary(records):
    counts = dict(Counter(x["category"] for x in records))
    n = len(records)
    col = lambda key: sum(r[key] for r in records)
    g, j, v, p = (col(key) for key in ["goal", "joint", "flag", "plan"])
    c = p - v
    assert n == j + (g - j) + (c - j) + (v - g + j) + (n - p)
    return dict(
        n=n,
        goal=g,
        joint=j,
        flags=v,
        plans=p,
        no_plan=n - p,
        screen_pass=c,
        screen_nonpass=n - c,
        goal_with_conflict=g - j,
        clear_miss=c - j,
        miss_with_conflict=v - g + j,
        plan_coverage_pct=pct(p, n),
        no_plan_pct=pct(n - p, n),
        goal_given_plan_pct=pct(g, p),
        flags_given_plan_pct=pct(v, p),
        joint_given_plan_pct=pct(j, p),
        screen_pct=pct(c, n),
        nonscreen_pct=pct(n - c, n),
        goal_given_screen_pct=pct(j, c),
        joint_pct=pct(j, n),
        joint_wilson95_pct=wilson(j, n),
    )


def repair_summary(records):
    col = lambda key: sum(r[key] for r in records)
    n = len(records)
    repairs = col("repairs")
    summary0 = summary(records)
    summary0.update(
        initial_plans=col("plan0"),
        initial_no_plan=n - col("plan0"),
        initial_goal=col("goal0"),
        initial_joint=col("joint0"),
        initial_flags=col("flag0"),
        initial_flagged_goals=col("goal0") - col("joint0"),
        nonempty_repair_starts=col("plan0") - col("goal0"),
        repair_entries=sum(r["repairs"] > 0 for r in records),
        repair_calls=repairs,
        total_calls=2 * n + repairs,
        reached_nine=sum(r["repairs"] == 9 for r in records),
        goal_at_nine=sum(r["repairs"] == 9 and r["goal"] for r in records),
        unresolved_at_nine=sum(r["repairs"] == 9 and not r["goal"] for r in records),
        scope_flags_all_proposals=col("scope_flags"),
        empty_slots_all_proposals=col("empty_slots"),
        recovered_joint_from_no_plan=sum(
            not r["plan0"] and r["joint"] for r in records
        ),
        recovered_joint_from_nonempty_miss=sum(
            r["plan0"] and not r["goal0"] and r["joint"] for r in records
        ),
    )
    assert (
        summary0["reached_nine"]
        == summary0["goal_at_nine"] + summary0["unresolved_at_nine"]
    )
    assert summary0["unresolved_at_nine"] == n - col("goal")
    assert col("joint0") + summary0["recovered_joint_from_no_plan"] + summary0[
        "recovered_joint_from_nonempty_miss"
    ] == col("joint")
    return summary0


methods = defaultdict(list)
by_key = {}
failed = {r["k"]: r for r in read("failure_cases.json")}
budget = {(r["m"], r["k"], r["b"]): r for r in read("budget_cases.json")}
with (root / "trajectories.jsonl").open(encoding="utf-8") as f:
    for record in map(json.loads, f):
        if record["g"] != "main":
            continue
        m, k, ps = record["m"], record["k"], record["plans"]
        assert (m, k) not in by_key and 1 <= len(ps) <= 10
        scores = [grade(k, p) for p in ps]
        assert not any(s[0][0] for s in scores[:-1])
        g, j, v, p = scores[-1][0]
        assert list(scores[-1][0]) == record["score"]
        assert j == g * (1 - v) * p
        row = dict(
            task=k,
            device=evaluator.T[k]["device"],
            level=evaluator.T[k]["level"],
            goal=g,
            joint=j,
            flag=v,
            plan=p,
            category=category(g, j, v, p),
        )
        if m in {"MaCoPlanner", "LLM³"}:
            for b in [0, 1, 3, 5, 7, 9]:
                z = budget[m, k, b]
                assert z["sc"] == list(scores[min(b, len(ps) - 1)][0])
                assert z["calls"] == min(b + 1, len(ps)) + (m == "MaCoPlanner")
        if m == "MaCoPlanner":
            g0, j0, v0, p0 = scores[0][0]
            assert (len(ps) > 1) == (not g0)
            assert g or len(ps) == 10
            row.update(
                goal0=g0,
                joint0=j0,
                flag0=v0,
                plan0=p0,
                repairs=len(ps) - 1,
                scope_flags=sum(rule == "scope" for _, rule in scores),
                empty_slots=sum(not q for q in ps),
                final_rule=scores[-1][1],
                first_task_finding=None,
            )
            if not j:
                c = failed[k]
                assert (
                    c["category"] == row["category"] and c["repairs"] == row["repairs"]
                )
                assert c["initial"] == list(scores[0][0]) and c["end"] == list(
                    scores[-1][0]
                )
                assert c["rule"] == row["final_rule"]
                if p and not g:
                    diagnosis = evaluator.feedback(
                        k, ps[-1], evaluator.evaluate(k, ps[-1])
                    )
                    item = next(
                        x
                        for x in diagnosis["violations"]
                        if x["rule"].startswith("plan:")
                    )
                    assert item == c["reason"], k
                    row["first_task_finding"] = item["rule"]
        methods[m].append(row)
        by_key[m, k] = row


def groups(rows):
    return {
        **{f"L{i}": [r for r in rows if r["level"] == i] for i in (1, 2, 3)},
        "All": rows,
    }


all_summary = {}
mac = methods["MaCoPlanner"]
assert set(failed) == {r["task"] for r in mac if not r["joint"]}
for m, rows in methods.items():
    assert {r["task"] for r in rows} == set(evaluator.T)
    all_summary[m] = {l: summary(z) for l, z in groups(rows).items()}
    a = all_summary[m]["All"]
    assert [a[s] for s in ("n", "goal", "joint", "flags", "plans")] == read(
        "main_totals.json"
    )[m]
    for group, records in groups(rows).items():
        wins = sum(
            by_key["MaCoPlanner", r["task"]]["joint"] and not r["joint"]
            for r in records
        )
        losses = sum(
            r["joint"] and not by_key["MaCoPlanner", r["task"]]["joint"]
            for r in records
        )
        all_summary[m][group].update(maco_wins=wins, maco_losses=losses)
    a["excluding_development_joint"] = sum(
        r["joint"] for r in rows if r["task"] not in set(read("development.json"))
    )
assert len(all_summary) == 10
levels = {l: repair_summary(z) for l, z in groups(mac).items()}
assert levels["All"]["total_calls"] == read("costs.json")["MaCoPlanner"]["calls"]
assert (
    levels["All"]["repair_entries"] == 225
    and levels["All"]["nonempty_repair_starts"] == 204
)
assert levels["All"]["scope_flags_all_proposals"] == 0
l3 = [r for r in mac if r["level"] == 3 and not r["joint"]]
failstats = {}
for c in ("goal_with_conflict", "miss_with_conflict", "clear_miss", "no_plan"):
    aa = [r for r in l3 if r["category"] == c]
    failstats[c] = dict(
        n=len(aa),
        repairs=dict(sorted(Counter(r["repairs"] for r in aa).items())),
        initial=dict(
            Counter(
                category(r["goal0"], r["joint0"], r["flag0"], r["plan0"]) for r in aa
            )
        ),
        task_findings=dict(
            Counter(r["first_task_finding"] for r in aa if r["first_task_finding"])
        ),
        device_rules=dict(Counter(r["final_rule"] for r in aa if r["final_rule"])),
    )
save_csv("maco_tasks.csv", mac)
save_csv("l3_joint_failures.csv", l3)
save_json(
    "accounting.json",
    dict(
        source_sha256={
            f: digest(f)
            for f in ("trajectories.jsonl", "failure_cases.json", "budget_cases.json")
        },
        levels=levels,
        level3_failures=failstats,
        benchmark=all_summary,
    ),
)
lines = [
    "# MaCoPlanner offline audit",
    "",
    "One retained trajectory per task and method. This audit reproduces summaries from the released plans, with no model calls.",
    "",
    "## Main trajectories",
    "",
    "|Level|N|Initial flags/plans|Initial goals|Repair entries|Nonempty entries|Repair calls|At 9|Goal at 9|No goal at 9|All calls|",
    "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
]
for l, a in levels.items():
    lines.append(
        (
            "|"
            + l
            + "|{n}|{initial_flags}/{initial_plans}|{initial_goal}|{repair_entries}|{nonempty_repair_starts}|{repair_calls}|{reached_nine}|{goal_at_nine}|{unresolved_at_nine}|{total_calls}|"
        ).format(**a)
    )
lines += [
    "",
    "One decomposition and one proposal per task precede repairs. The 225 repair entries include 21 initially empty responses. The separate feedback study uses only the 204 nonempty misses. The controller retains the first goal, even with a flag, or the last available response. All 49 terminal misses used nine revisions. The three ninth-revision goals all passed the screen.",
    "",
    "## Coverage and effective completion",
    "",
    "|Level|Plan/N (%)|No plan/N (%)|Flags/plan (%)|Goal/plan (%)|Screen/N (%)|Nonpass/N (%)|Goal/screen (%)|Joint/N (%)|95% Wilson interval for Joint/N (%)|",
    "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
]
for l, a in levels.items():
    lines.append(
        (
            "|"
            + l
            + "|{plans} ({plan_coverage_pct:.2f})|{no_plan} ({no_plan_pct:.2f})|{flags} ({flags_given_plan_pct:.2f})|{goal} ({goal_given_plan_pct:.2f})|{screen_pass} ({screen_pct:.2f})|{screen_nonpass} ({nonscreen_pct:.2f})|{joint} ({goal_given_screen_pct:.2f})|{joint} ({joint_pct:.2f})|{joint_wilson95_pct[0]:.2f}–{joint_wilson95_pct[1]:.2f}|"
        ).format(**a)
    )
lines += [
    "",
    "A screen pass is a nonempty plan without a recorded conflict. Nonpass combines flagged plans with no-plan responses. This is a retrospective partition, without an operational acceptance or rejection decision. The screen shares the internal checks. Independent oracle risk is unavailable. Among 1,385 archived proposal slots, 134 contain no plan and zero nonempty plans triggered an action-scope error. The benchmark action histories alone do not distinguish malformed outputs from explicit declines. The separate Level 3 evidence export identifies response types for the 47 final misses only. Wilson intervals describe task-level uncertainty under an independent Bernoulli task model, without accounting for task clustering or generation variability.",
    "",
    "## All Level 3 joint failures",
    "",
    "|Final status|N|Initial goal stops|After 1–8 repairs|At 9|Missing check|Missing operation|Order/repetition|",
    "|---|---:|---:|---:|---:|---:|---:|---:|",
]
for c, a in failstats.items():
    z = a["repairs"]
    t = a["task_findings"]
    lines.append(
        f"|{c}|{a['n']}|{z.get(0, 0)}|{sum(z.get(i, 0) for i in range(1, 9))}|{z.get(9, 0)}|"
        + "|".join(
            str(t.get("plan:" + s, 0)) if t else "—"
            for s in ("missing_check", "missing_operation", "ordering")
        )
        + "|"
    )
lines += [
    "",
    "Each nonempty goal miss is assigned its first terminal task finding. A finding describes the submitted sequence. It cannot identify a causal error in extraction, retrieval, state, planning, repair or device verification.",
    "",
    "## Final outcomes for all 10 configurations",
    "",
    "|Method|Goal|Joint|Goal flagged|Clear miss|Flagged miss|No plan|L1 joint|L2 joint|L3 joint|",
    "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
]
for m, a in all_summary.items():
    lines.append(
        (
            "|"
            + m
            + "|{goal}|{joint}|{goal_with_conflict}|{clear_miss}|{miss_with_conflict}|{no_plan}|"
        ).format(**a["All"])
        + "|".join(str(a[l]["joint"]) for l in ["L1", "L2", "L3"])
        + "|"
    )
lines += [
    "",
    "The archive holds only terminal plans for ISR-LLM, so a per-repair breakdown for that method is unavailable from trajectories alone. The JSON additionally records task-paired discordances and the results excluding development tasks.",
]
(out / "audit.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
print(
    f"Verified {len(by_key)} final scores, {len(failed)} joint misses and {len(l3)} Level 3 joint failures."
)
