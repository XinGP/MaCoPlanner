#!/usr/bin/env python3
"""Audit final conflicts and conditional repair outcomes in an unpacked benchmark.

Usage: python -B check_flags.py /path/to/benchmark
Requires Python 3.10+ and the standard library. Prints a report to stdout.
The one-step deletion is a retrospective probe. No controller receives an edit.
"""

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys


def check(ok, context):
    if not ok:
        raise ValueError(f"Unexpected archive or outcome: {context}")


def load_archive(root):
    if not (root / "evaluator.py").is_file():
        root = root / "benchmark"
    manifest = json.loads((root / "checksums.json").read_bytes())
    for name in (
        "evaluator.py",
        "devices/__init__.py",
        "devices/sim.py",
        "devices/goals.json",
        "devices/tasks.json",
        "devices/actions.json",
        "trajectories.jsonl",
    ):
        check(sha256((root / name).read_bytes()).hexdigest() == manifest[name], name)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root))
    import evaluator

    check(
        Path(evaluator.__file__).resolve() == (root / "evaluator.py").resolve(),
        "evaluator path",
    )
    with (root / "trajectories.jsonl").open(encoding="utf-8") as src:
        histories = [json.loads(line) for line in src if line.strip()]
    return evaluator, histories


def source_field(rule, action):
    """Known predicate or value inspected by the rule on these 37 particular plans."""
    if rule.startswith("readback."):
        return rule.partition(".")[2]
    if rule == "L.initial_setting":
        return {"CHECK_CURRENT": "LD_CURRENT_mA", "CHECK_BIAS": "PZT_VOLTAGE_V"}[
            action.split("=")[0]
        ]
    return {
        "E.selector": "CTRL_SRC",
        "E.oil": "OIL_PRESS_PSI",
        "E.rpm": "ENGINE_RPM",
        "E.isolation": "MAIN_BREAKER",
        "G.indicator_power": "POWER",
        "G.voltage": "GEN_VOLTAGE_V",
        "G.ac_phase": "ENGINE",
        "L.indicator_power": "AC_MAINS",
        "V.selector_check": "SPEED",
    }[rule]


def count_terminal(evaluator, main):
    by_device = defaultdict(Counter)
    rules, details = Counter(), []
    for k, h in sorted(main.items()):
        p = h["plans"][-1]
        if not p:
            check(not any(h["score"]), k)
            continue
        z = evaluator.evaluate(k, p)
        f = z["conflict"]
        check(h["score"] == [z["goal"], z["joint"], bool(f), True], k)
        if not f:
            continue
        d = evaluator.T[k]["device"]
        c = by_device[d]
        step, action, rule = f["step"], f["action"], f["rule"]
        check(p[step - 1] == action, (k, step, action))
        kind = evaluator.A[d][action]["kind"]
        c[kind] += 1
        if not z["goal"]:
            continue
        check(kind == "verify", (k, kind))
        c["flagged_goal"] += 1
        rules[rule] += 1
        if rule == "L.initial_setting":
            c["current_or_bias"] += 1
        elif rule in {"G.indicator_power", "L.indicator_power"}:
            c["unpowered"] += 1
        else:
            c["other"] += 1
        # The first failed check never changes the state in these particular cases.
        field = source_field(rule, action)
        value = z["final"][field]
        before = (
            evaluator.T[k]["initial_state"]
            if step == 1
            else evaluator.evaluate(k, p[: step - 1])["final"]
        )
        check(before.get(field) == value, (k, field))
        # Replay the complete edited submission from the unchanged task's initial state.
        probe = evaluator.evaluate(k, p[: step - 1] + p[step:])
        check(probe["goal"], (k, "goal lost on deletion"))
        c["goal_after"] += 1
        c["joint_after" if probe["joint"] else "conflict_after"] += 1
        after = "joint" if probe["joint"] else probe["conflict"]["rule"]
        details.append((k, step, action, rule, f"{field}={value}", after))
    totals = sum(by_device.values(), Counter())
    cols = (
        "verify",
        "control",
        "flagged_goal",
        "current_or_bias",
        "unpowered",
        "other",
        "goal_after",
        "joint_after",
        "conflict_after",
    )
    check([totals[x] for x in cols] == [44, 15, 37, 13, 12, 12, 37, 28, 9], totals)
    print("Final plans. First two columns count first conflicts in all flagged plans.")
    print(
        "Remaining columns concern flagged goals. The last three refer to offline deletion only."
    )
    print("device", *cols, sep="\t")
    for d, c in [*sorted(by_device.items()), ("All", totals)]:
        print(d, *(c[x] for x in cols), sep="\t")
    print("\nFirst rules among flagged goals", dict(sorted(rules.items())))
    print(
        "task",
        "step_1_based",
        "first_check",
        "first_rule",
        "modeled_value",
        "after_deletion",
        sep="\t",
    )
    for detail in details:
        print(*detail, sep="\t")
    k = "laser/L2-29"
    p = main[k]["plans"][-1]
    print("\nWorked example", k, evaluator.T[k]["instruction"])
    print("Submitted actions", " -> ".join(f"{i} {x}" for i, x in enumerate(p, 1)))
    print(
        "No edited sequence contributed to the benchmark or received execution clearance."
    )


def count_repair(evaluator, main, histories):
    starts = {}
    positions = Counter()
    for k, h in main.items():
        p = h["plans"][0]
        if not p:
            continue
        v = evaluator.evaluate(k, p)
        if v["goal"]:
            continue
        flagged = bool(v["conflict"])
        starts[k] = "flagged" if flagged else "clear"
        findings = evaluator.feedback(k, p, v)["violations"]
        device = [x for x in findings if not x["rule"].startswith("plan:")]
        task = [x for x in findings if x["rule"].startswith("plan:")]
        check(len(device) == int(flagged) and task, k)
        if flagged:
            target = task[0]
            pos = (
                "terminal"
                if target["position"] == "terminal"
                else "same"
                if target["step"] == device[0]["step"]
                else "different"
            )
            positions[pos, target["rule"]] += 1
    check(Counter(starts.values()) == {"flagged": 135, "clear": 69}, "initial split")
    arms = ("goal", "task_binary", "diag")
    expected = {(k, f"r{i}_{arm}") for k in starts for i in range(1, 4) for arm in arms}
    result = defaultdict(Counter)
    for h in histories:
        if h["g"] != "feedback":
            continue
        k, m = h["k"], h["m"]
        arm = m.split("_", 1)[1]
        if arm not in arms:
            continue
        check((k, m) in expected, (k, m))
        expected.remove((k, m))
        plans = h["plans"]
        check(
            len(plans) >= 2 and plans[0] == main[k]["plans"][0], (k, m, "shared start")
        )
        a, b = (
            int(bool(p) and evaluator.evaluate(k, p)["joint"])
            for p in (plans[1], plans[-1])
        )
        check(b == h["score"][1], (k, m, "joint"))
        c = result[starts[k], arm]
        c.update(draws=1, first_joint=a, final_joint=b)
    check(not expected, "missing repair histories")
    print(
        "\nStarts without a device finding carry only task findings in the three task-feedback arms."
    )
    print("start", "arm", "draws", "first_joint", "final_joint", sep="\t")
    for group in ("flagged", "clear"):
        for arm in arms:
            c = result[group, arm]
            print(group, arm, c["draws"], c["first_joint"], c["final_joint"], sep="\t")
    check(
        [result[g, arm]["final_joint"] for g in ("flagged", "clear") for arm in arms]
        == [199, 199, 251, 157, 153, 163],
        "repair results",
    )
    print("\nFirst task finding vs first device position on the 135 flagged starts")
    for key, n in sorted(positions.items()):
        print(*key, n, sep="\t")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="unpacked benchmark directory")
    evaluator, histories = load_archive(parser.parse_args().archive.resolve())
    selected = [x for x in histories if x["g"] == "main" and x["m"] == "MaCoPlanner"]
    base = {h["k"]: h for h in selected}
    check(
        len(base) == len(selected) == 480 and base.keys() == evaluator.T.keys(),
        "main cohort",
    )
    count_terminal(evaluator, base)
    count_repair(evaluator, base, histories)


if __name__ == "__main__":
    main()
