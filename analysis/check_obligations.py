#!/usr/bin/env python3
"""Recheck action obligations and initial evidence in the frozen MaCoPlanner archive.

Usage: python -X utf8 -B check_obligations.py /path/to/benchmark
Python 3.10+ and the standard library suffice. This script only reads the
unpacked archive and prints to stdout. It requires no model calls or hardware
and never changes official outcomes. Deletion is an offline diagnostic only.
"""

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean, median
import sys


def check(condition, context):
    """Keep checks active even if Python is run with optimization."""
    if not condition:
        raise AssertionError(f"Unexpected MaCoPlanner input or result: {context}")


def load(root):
    if not (root / "evaluator.py").is_file():
        root = root / "benchmark"
    data = (root / "checksums.json").read_bytes()
    manifest = json.loads(data)
    for name in (
        "evaluator.py",
        "devices/__init__.py",
        "devices/sim.py",
        "devices/tasks.json",
        "devices/actions.json",
        "devices/goals.json",
        "trajectories.jsonl",
        "selection.json",
        "source_spans.json",
        "costs.json",
    ):
        check(sha256((root / name).read_bytes()).hexdigest() == manifest[name], name)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root))
    import evaluator

    check(
        Path(evaluator.__file__).resolve() == (root / "evaluator.py").resolve(),
        "evaluator.py path",
    )
    cases = defaultdict(dict)
    with (root / "trajectories.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row["g"] == "main":
                method, key = row["m"], row["k"]
                check(key not in cases[method], (method, key, "duplicate"))
                cases[method][key] = row["plans"]
    check(len(evaluator.T) == 480 and len(cases) == 10, "main benchmark")
    for method, histories in cases.items():
        check(histories.keys() == evaluator.T.keys(), method)
    return root, evaluator, cases


def obligations(evaluator, histories):
    groups, short_kinds, deletion_success = Counter(), Counter(), Counter()
    nonempty_after = initial_misses = 0
    for key, history in histories.items():
        plan = history[0]
        if not plan:
            continue
        result = evaluator.evaluate(key, plan)
        if result["goal"]:
            continue
        initial_misses += 1
        conflict = result["conflict"]
        if not conflict:
            continue
        i, action = conflict["step"] - 1, conflict["action"]
        check(0 <= i < len(plan) and plan[i] == action, (key, conflict))
        # Use the complete action token, including arguments. Count multiplicity
        # inside each branch, without imposing a new order within its groups.
        required = [
            sum(group.count(action) for group in branch)
            for branch in evaluator.G[key]["branches"]
        ]
        if max(required) == 0:
            group = "absent_from_all"
        elif min(required) == 0:
            group = "some_branches"
        elif plan.count(action) - 1 >= min(required):
            group = "all_branches_count_sufficient_for_at_least_one_after_deletion"
        else:
            group = "all_branches_count_short_after_deletion"
            short_kinds[evaluator.A[evaluator.T[key]["device"]][action]["kind"]] += 1
        groups[group] += 1
        # A sufficient count alone neither establishes correct placement nor
        # permits actual deletion. Start each probe from the original state.
        edited = plan[:i] + plan[i + 1 :]
        nonempty_after += bool(edited)
        probe = evaluator.evaluate(key, edited) if edited else None
        if group == "all_branches_count_short_after_deletion":
            check(
                not probe or not probe["goal"], (key, "unexpected goal after deletion")
            )
        if probe and probe["joint"]:
            deletion_success[group] += 1

    expected = {
        "absent_from_all": 81,
        "some_branches": 1,
        "all_branches_count_sufficient_for_at_least_one_after_deletion": 14,
        "all_branches_count_short_after_deletion": 39,
    }
    check(initial_misses == 204 and sum(groups.values()) == 135, "initial cohorts")
    check(groups == expected, groups)
    check(short_kinds == {"control": 23, "verify": 16}, short_kinds)
    check(
        nonempty_after == 133 and deletion_success == {"absent_from_all": 13},
        (nonempty_after, deletion_success),
    )
    print(
        f"Initial nonempty misses: {initial_misses}. With a conflict: {sum(groups.values())}."
    )
    for name in expected:
        print(f"  {name}: {groups[name]}")
    print("Count short in every branch:", dict(sorted(short_kinds.items())))
    print(
        f"Offline deletion: {nonempty_after}/135 nonempty, {sum(deletion_success.values())}/135 joint."
    )
    print(
        "All joint outcomes after deletion came from actions absent from every branch."
    )


def example(evaluator, histories):
    key = "engine/L2-04"
    first, revised = histories[key][:2]
    initial = evaluator.evaluate(key, first)
    final = evaluator.evaluate(key, revised)
    check(
        not initial["goal"]
        and initial["conflict"]
        == {"step": 5, "action": "CTRL_SRC=PENDANT", "rule": "E.handover"},
        key,
    )
    check(
        first[8] == revised[4] == "DRIVE_DIR=OFF" and revised[7] == "CTRL_SRC=PENDANT",
        key,
    )
    check(
        final["joint"] and final["goal"] and not final["conflict"],
        (key, "first revision"),
    )
    edited = first[:4] + first[5:]
    probe = evaluator.evaluate(key, edited)
    check(
        not probe["goal"]
        and probe["conflict"]
        == {"step": 5, "action": "REMOTE_CONTROLS_ENABLED=ON", "rule": "E.selector"},
        (key, "deletion probe"),
    )
    print(f"\n{key}: {evaluator.T[key]['instruction']}")
    for label, plan, score in [
        ("Initial", first, initial),
        ("Deletion probe", edited, probe),
        ("First revision", revised, final),
    ]:
        print(label, " -> ".join(f"{i} {x}" for i, x in enumerate(plan, 1)))
        print(
            f"  goal={score['goal']} joint={score['joint']} first_conflict={score['conflict']}"
        )


def compare(root, evaluator, cases):
    dense, fixed = cases["Dense"], cases["Fixed IR"]
    matches = sum(dense[k][0] == fixed[k][0] for k in dense)
    check(matches == 480, "Dense / Fixed IR initial plans")
    scores = [evaluator.evaluate(k, ps[0]) for k, ps in dense.items() if ps[0]]
    initial = (
        len(scores),
        sum(z["goal"] for z in scores),
        sum(z["joint"] for z in scores),
    )
    check(initial == (450, 255, 236), initial)
    print(f"\nDense / Fixed IR: {matches}/480 identical initial action lists.")
    print("Both methods, initial nonempty / goal / joint:", *initial)
    totals = {}
    for method in ("Dense", "Fixed IR", "MaCoPlanner", "Unified IR"):
        totals[method] = {
            k: bool(ps[-1]) and evaluator.evaluate(k, ps[-1])["joint"]
            for k, ps in cases[method].items()
        }
    for left, right, expected in [
        ("Fixed IR", "Dense", (371, 366, 25, 20)),
        ("MaCoPlanner", "Unified IR", (394, 362, 58, 26)),
    ]:
        a, b = totals[left], totals[right]
        summary = (
            sum(a.values()),
            sum(b.values()),
            sum(a[k] and not b[k] for k in a),
            sum(b[k] and not a[k] for k in a),
        )
        check(summary == expected, (left, right, summary))
        print(f"{left} / {right}, final joint totals and discordant pairs:", *summary)
    costs = json.loads((root / "costs.json").read_bytes())
    print(
        "Answered calls minus archived proposal counts (not a timing or cost estimate):"
    )
    for method in (
        "MaCoPlanner",
        "Unified IR",
        "Typed IR",
        "Manual context",
        "Dense",
        "Fixed IR",
    ):
        gap = costs[method]["calls"] - sum(len(ps) for ps in cases[method].values())
        check(
            gap == (0 if method in ("Manual context", "Dense", "Fixed IR") else 480),
            method,
        )
        print(f"  {method}: {gap}")


def evidence(root, evaluator):
    spans = json.loads((root / "source_spans.json").read_bytes())
    selection = json.loads((root / "selection.json").read_bytes())
    expected = {
        "engine": (88, 122, 35340),
        "generator": (32, 52, 16731),
        "laser": (30, 38, 11476),
        "vfd": (60, 68, 22799),
    }
    check(
        spans.keys() == expected.keys() and selection.keys() == evaluator.T.keys(),
        "evidence coverage",
    )
    print("\nSource pages / passages / nonoverlapping body tokens:")
    source_total = 0
    for device, bank in sorted(spans.items()):
        pages = defaultdict(list)
        for ident, row in bank.items():
            start, end = row["token_start"], row["token_end"]
            check(
                row["id"] == ident
                and row["device"] == device
                and 0 < end - start <= 508,
                ident,
            )
            pages[row["page"]].append((start, end))
        count = 0
        for page, ranges in pages.items():
            ranges.sort()
            check(ranges[0][0] == 0, (device, page, "page start"))
            for (_, prev_end), (start, end) in zip(ranges, ranges[1:]):
                check(
                    prev_end - start == 64 and end > prev_end, (device, page, "overlap")
                )
            count += ranges[-1][1]
        summary = (len(pages), len(bank), count)
        check(summary == expected[device], (device, summary))
        source_total += count
        print(f"  {device}:", *summary)
    check(source_total == 86346, source_total)
    print(f"Unique source body tokens by page: {source_total}")

    lengths = []
    for key, record in selection.items():
        ids = [ident for ident, score in record["order"]]
        check(len(ids) == len(set(ids)) == 8, (key, "ranked passage count"))
        bank = spans[evaluator.T[key]["device"]]
        lengths.append(sum(bank[i]["token_end"] - bank[i]["token_start"] for i in ids))
    stats = (len(lengths), sum(lengths), median(lengths), min(lengths), max(lengths))
    check(stats == (480, 1503590, 3183, 1871, 3984), stats)
    print(f"Initial rankings: {len(lengths)} tasks x 8 distinct passages.")
    print(
        f"Body tokens: total {sum(lengths)}, mean {mean(lengths):.2f}, median {median(lengths):g}, "
        f"range {min(lengths)} to {max(lengths)}."
    )
    print(
        "Ranked bodies include overlap and exclude formatting, before prompt packing."
    )
    print("These lengths do not measure billed tokens or later revision contexts.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="unpacked benchmark directory")
    root, evaluator, cases = load(parser.parse_args().archive.resolve())
    obligations(evaluator, cases["MaCoPlanner"])
    example(evaluator, cases["MaCoPlanner"])
    compare(root, evaluator, cases)
    evidence(root, evaluator)
    print(
        "\nAll checks passed. No archived score changed. No execution was authorized."
    )


if __name__ == "__main__":
    main()
