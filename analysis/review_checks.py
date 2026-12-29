"""Reconstruct task-level counts for the article."""

from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
import argparse
import json
import math
import sys


def verify(root):
    if not __debug__:
        raise RuntimeError("Enable Python assertions.")

    def read(name):
        return json.loads((root / name).read_bytes())

    for name, digest in read("checksums.json").items():
        assert sha256((root / name).read_bytes()).hexdigest() == digest, name
    sys.path.insert(0, str(root))
    import evaluator

    spans = defaultdict(list)
    for device, index in read("source_spans.json").items():
        for row in index.values():
            spans[device, row["page"]].append((row["token_start"], row["token_end"]))
    gross = overlaps = 0
    for page in spans.values():
        page.sort()
        gross += sum(b - a for a, b in page)
        for previous, following in zip(page, page[1:]):
            assert previous[1] - following[0] == 64
            overlaps += 1
    assert (len(spans), gross, overlaps) == (210, 90826, 70)
    assert gross - 64 * overlaps == 86346
    assert sum(bool(g.get("ramp")) for g in evaluator.G.values()) == 41
    assert sum(bool(g.get("last_check")) for g in evaluator.G.values()) == 10
    print("Index: 210 pages, 90,826 tokens less 70 overlaps of 64 = 86,346.")
    print("Laser: 41 ramp specifications, 10 terminal-check specifications.")

    scored = defaultdict(dict)
    calls = Counter()
    task_findings = Counter()
    failures = Counter()
    levels = defaultdict(Counter)
    with (root / "trajectories.jsonl").open(encoding="utf-8") as f:
        for record in map(json.loads, f):
            model, k = record["m"], record["k"]
            if record["g"] != "main" or model not in (
                "MaCoPlanner",
                "Unified IR",
                "Manual context",
            ):
                continue
            assert k not in scored[model]
            plans = record["plans"]
            final = plans[-1]
            result = evaluator.evaluate(k, final) if final else {}
            joint = bool(result.get("joint"))
            assert joint == bool(record["score"][1])
            scored[model][k] = joint
            if model != "MaCoPlanner":
                continue
            level = int(k.split("/L")[1][0])
            device = k.split("/")[0]
            calls["all"] += len(plans)
            calls["nonempty"] += sum(bool(plan) for plan in plans)
            levels[level]["initial_no_plan"] += not plans[0]
            levels[level]["at_limit"] += len(plans) == 10
            levels[level]["joint_at_limit"] += len(plans) == 10 and joint
            if plans[0]:
                first = evaluator.evaluate(k, plans[0])
                if not first["goal"]:
                    issues = evaluator.feedback(k, plans[0], first)["violations"]
                    count = sum(i["rule"].startswith("plan:") for i in issues)
                    task_findings[count, bool(first["conflict"])] += 1
            if k == "generator/L2-02":
                assert result["goal"] and not joint
                assert result["conflict"]["rule"] == "G.indicator_power"
                assert result["conflict"]["step"] == 4
            if level == 3 and not joint:
                key = (
                    "no_plan"
                    if not final
                    else "flagged_goal"
                    if result["goal"]
                    else "flagged_miss"
                    if result["conflict"]
                    else "clear_miss"
                )
                failures[device, key] += 1
                if (
                    key == "flagged_goal"
                    and result["conflict"]["rule"] == "L.indicator_power"
                ):
                    calls["indicator"] += 1

    assert calls == {"all": 1385, "nonempty": 1251, "indicator": 8}
    assert [
        tuple(levels[i][k] for k in ("initial_no_plan", "at_limit", "joint_at_limit"))
        for i in range(1, 4)
    ] == [(1, 1, 0), (4, 18, 1), (16, 33, 2)]
    assert sum(task_findings.values()) == 204
    assert (task_findings[2, True], task_findings[2, False]) == (48, 8)
    assert sum(failures.values()) == 47
    assert (
        failures["laser", "flagged_goal"] == 12
        and failures["engine", "clear_miss"] == 9
    )
    print(
        "Initial no plan / at limit / joint at limit by level: 1/1/0, 4/18/1, 16/33/2."
    )
    print(
        "1,385 proposal responses, 1,251 with a plan. Two task findings on 56 of 204 starts."
    )
    print("Generator L2-02: G.indicator_power at step 4 in the final model proposal.")
    print(
        "Level 3: 47 joint misses, 12 flagged goals on laser (8 indicator-power), 9 clear misses on engine."
    )
    base = scored["MaCoPlanner"]
    assert len(base) == 480
    for name, expected in (("Unified IR", (58, 26)), ("Manual context", (48, 39))):
        other = scored[name]
        assert base.keys() == other.keys()
        diff = Counter(int(base[k]) - int(other[k]) for k in base)
        w, l = diff[1], diff[-1]
        assert (w, l) == expected
        n = w + l
        p = min(1.0, 2 * sum(math.comb(n, i) for i in range(min(w, l) + 1)) / 2**n)
        print(
            f"Passages vs {name}: {w} wins, {l} losses, exact two-sided unadjusted p = {p:.9f}."
        )

    models = defaultdict(dict)
    repeats = defaultdict(dict)
    for row in read("additional.json"):
        target = models if row["g"] == "model" else repeats
        target[row["m"]][row["k"]] = row["score"][1]
    sample = models["Luna"].keys()
    keys = repeats["run2"].keys()
    assert len(sample) == len(keys) == 100 and len(sample & keys) == 19
    for model, expected in (("Luna", 81), ("Terra", 81), ("Sol", 87)):
        assert (
            models[model].keys() == sample and sum(models[model].values()) == expected
        )
        print(f"{model}: {expected} joint passes on 100 tasks.")
    assert all(run.keys() == keys for run in repeats.values())
    domains = read("transfer.json")["domains"]
    traces = read("fr_traces.json")["MaCoPlanner"]
    for i in range(21, 31):
        k = f"heldout/slot-L3-{i}"
        locked = domains[k]["state"]["keylock"]
        final = traces[k][-1]
        assert locked == (i % 2 == 0)
        assert final["plan"] and not final["decline"] and not final["flag"]
        assert final["save"] == final["joint"] == (not locked)
    print(
        "Archived Fronius storage pairs: 5 unlocked passes, 0 locked saves, 0 locked declines."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "root",
        nargs="?",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "benchmark",
    )
    verify(parser.parse_args().root.resolve())
