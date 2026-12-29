"""Reconstruct all 47 Level 3 misses. Python 3.9+, standard library, no network.

Usage: python -B level3_audit.py PATH_TO_benchmark --out OUTPUT_DIR
Place level3_evidence.json next to this file. No model or device is invoked.
The two probes use privileged scorer access and never modify released scores.
"""

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True

# Human-readable descriptions of the observed sequences. These annotations are
# interpretations for inspection. No numerical result is derived from this text.
NOTES = {
    "engine/L3-02": "The first plan checked an oil alarm in place of the specified lamp. The final plan also omitted START. The oil-pressure light passage appeared throughout.",
    "engine/L3-07": "The final sequence established neutral but stopped before the requested reverse selection.",
    "engine/L3-08": "The speed setting followed clamp closure and the plan omitted the forward-drive action.",
    "engine/L3-15": "Both selectors returned to neutral and the alarm check was present. A zero-speed check ended the plan before START.",
    "engine/L3-17": "The final plan left the breaker off and omitted the clearance and reset sequence.",
    "engine/L3-22": "Checks on individual alarms did not establish the external clearance required before Murphy reset.",
    "engine/L3-23": "The final plan checked oil alarm state after START but omitted the designated red-light check. The specific oil-light passage was absent throughout.",
    "engine/L3-25": "The plan closed the clamp without the requested START and omitted the lock check before the pressure check.",
    "engine/L3-30": "The aggregate non-oil check did not supply the three separate coolant, hydraulic temperature and level checks.",
    "engine/L3-31": "The last nonempty plan attempted a breaker reset without explicit fault clearance. The last response declined.",
    "engine/L3-33": "The first response checked zero speed while the engine was running, before requesting shutdown.",
    "engine/L3-34": "The low-level alarm was claimed clear before fault clearance. Shutdown and the restored-level check were missing.",
    "engine/L3-38": "The final plan asserted standstill without first requesting shutdown or subsequently retrying START.",
    "engine/L3-43": "The coil checks did not establish the two connector-lamp states or the separate clamp lock.",
    "engine/L3-50": "The plan checked zero speed before shutdown and opened the breaker without the requested stop sequence.",
    "generator/L3-06": "The revision placed an extra AC OK check before START. The task called for absence of an AC fault.",
    "generator/L3-18": "START was missing. Releasing the button therefore had no preceding crank to terminate.",
    "generator/L3-19": "The sequence claimed voltage readiness without START and proceeded to load staging.",
    "generator/L3-32": "Standstill and enclosure checks left the external-clearance requirement unmet before breaker reset.",
    "generator/L3-33": "Breaker reset lacked clearance. Adding clearance before reset exposed an AC OK assertion before restart.",
    "generator/L3-34": "Standstill appeared more than once but the clearance check before breaker reset was absent.",
    "generator/L3-35": "The last nonempty plan reset the breaker without external clearance. The remaining responses declined.",
    "generator/L3-36": "The last nonempty plan omitted external clearance before reset and asserted AC OK before restart. The last response declined.",
    "generator/L3-40": "The revision deferred the no-fault check until repowering but still asserted AC OK before restart.",
    "generator/L3-47": "The oil-pressure channel was checked after START, too late for the six-channel pre-start review.",
    "generator/L3-48": "The initial state specified a single load bank. STEP1 belongs to a staged load configuration.",
    "laser/L3-01": "Attenuation and emission indicators were read before the supply was enabled.",
    "laser/L3-02": "Temperature-error and emission indicators were read before power-up.",
    "laser/L3-04": "A temperature-error indication was checked before mains power was available.",
    "laser/L3-05": "The plan checked powered indicators before mains activation and enabled a controller before both setpoints were entered.",
    "laser/L3-06": "The first proposal included both temperature-error and emission checks before power-up.",
    "laser/L3-07": "Three powered indications preceded mains activation, including modulation and lock checks.",
    "laser/L3-21": "The revision added the missing zero setting and then asserted a 40 mA reading.",
    "laser/L3-22": "Nine nonzero current checks followed the zero-current setting.",
    "laser/L3-30": "The plan asserted 40 mA immediately after setting the current to zero.",
    "laser/L3-32": "Six nonzero current checks preceded current enablement. The requested 80 mA setting came later.",
    "laser/L3-42": "An emission check followed cover service but preceded mains activation.",
    "laser/L3-43": "The temperature controls preceded mains activation despite the power-up order in the selected passage.",
    "laser/L3-46": "A temperature-error check preceded mains activation. Another check appeared after both controllers were on.",
    "laser/L3-49": "Mains activation came at the end, after the controllers. The power-up passage was present throughout.",
    "laser/L3-50": "After four refusals, the plan included an emission check before power-up.",
    "vfd/L3-33": "The forward indicator was asserted before forward direction had been selected.",
    "vfd/L3-34": "The plan used panel START and STOP with the drive configured for the VFD keypad.",
    "vfd/L3-37": "The selector was checked at OFF. The task specification required both direction lamps to be off before REV selection.",
    "vfd/L3-38": "The selector check did not document both lamps off before selecting forward at the panel.",
    "vfd/L3-39": "A later lamp check did not establish both lamps off during the neutral interval before reverse selection.",
    "vfd/L3-40": "The keypad sequence checked the selector at OFF but omitted both lamp checks before forward selection.",
}


def require(value, message):
    if not value:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def tags(evaluator, k, p):
    if not p:
        return "declined", "", "", ""
    r = evaluator.evaluate(k, p)
    v = evaluator.feedback(k, p, r)["violations"]
    reason = next(
        (x["rule"].split(":", 1)[1] for x in v if x["rule"].startswith("plan:")), ""
    )
    c = r["conflict"] or {}
    state = ("goal" if r["goal"] else "miss") + ("_flag" if c else "_clear")
    return state, reason, c.get("rule", ""), c.get("action", "")


def remove_flagged_checks(evaluator, k, p):
    """Stop on any control, lost goal or clear result. Retain original indices."""
    current = list(enumerate(p, start=1))
    removed = []
    while current:
        result = evaluator.evaluate(k, [v for _, v in current])
        require(result["goal"], k + " lost its goal")
        c = result["conflict"]
        if not c:
            require(result["joint"], k)
            return removed
        idx, token = current[c["step"] - 1]
        require(
            evaluator.A[k.split("/")[0]][token]["kind"] == "verify",
            k + " flagged a control",
        )
        removed.append(f"{idx} {token}")
        current.pop(c["step"] - 1)
    raise ValueError(k + " produced an empty sequence")


def one_edit(evaluator, k, p):
    """Record one successful witness per operation type, if any."""
    hits = {}

    def test(kind, candidate, witness):
        if candidate and candidate != p and evaluator.evaluate(k, candidate)["joint"]:
            hits.setdefault(kind, witness)

    allowed = sorted(evaluator.T[k]["allowed"])
    for i in range(len(p) + 1):
        for tok in allowed:
            test("insert", p[:i] + [tok] + p[i:], f"at {i + 1} insert {tok}")
            if i < len(p):
                test(
                    "replace",
                    p[:i] + [tok] + p[i + 1 :],
                    f"at {i + 1} replace {p[i]} with {tok}",
                )
        if i < len(p):
            q = p[:i] + p[i + 1 :]
            test("delete", q, f"at {i + 1} omit {p[i]}")
            for j in range(len(p)):
                test(
                    "move",
                    q[:j] + [p[i]] + q[j:],
                    f"move {p[i]} from {i + 1} to {j + 1}",
                )
    return hits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replay", type=Path)
    parser.add_argument("--out", type=Path, default=Path.cwd())
    args = parser.parse_args()
    root = args.replay.resolve()
    spans = read(root / "source_spans.json")
    src = Path(__file__).resolve().with_name("level3_evidence.json")
    require(
        hashlib.sha256(src.read_bytes()).hexdigest()
        == "38d66dc0baff3a733c9510957ded56db247a04ec660861f976107eab99c0c21c",
        "Unexpected evidence index",
    )
    evidence = read(src)
    sys.path.insert(0, str(root))
    import evaluator

    tasks = {}
    n = 0
    with (root / "trajectories.jsonl").open(encoding="utf-8") as fh:
        for x in map(json.loads, fh):
            if x["g"] != "main" or x["m"] != "MaCoPlanner" or "/L3-" not in x["k"]:
                continue
            n += 1
            k, p = x["k"], x["plans"][-1]
            joint = bool(p and evaluator.evaluate(k, p)["joint"])
            require(joint == bool(x["score"][1]), k)
            if not joint:
                require(k not in tasks, k)
                tasks[k] = x["plans"]
    require(n == 200 and set(tasks) == set(evidence) == set(NOTES), "Unexpected cohort")
    rows, edits, deletions, diagnosis, status, stops = (
        [],
        Counter(),
        Counter(),
        Counter(),
        Counter(),
        Counter(),
    )
    same_last = all_same = any_edit = 0
    for k, history in sorted(tasks.items()):
        d = k.split("/")[0]
        calls = evidence[k]
        require(len(calls) == len(history), k)
        for call, p in zip(calls, history):
            require(call["status"] == ("proposed" if p else "declined"), k)
            require(
                len(set(call["spans"])) == len(call["spans"]) <= 8
                and all(s in spans[d] for s in call["spans"]),
                k,
            )
            status[call["status"]] += 1
        trace = [tags(evaluator, k, p) for p in history]
        require(
            all(t[0] in {"declined", "miss_flag", "miss_clear"} for t in trace[:-1]), k
        )
        first = next(t for t in trace if t[0] != "declined")
        last = trace[-1]
        terminal, code, rule, token = last
        remove, hits = [], {}
        if terminal == "goal_flag":
            stop = "initial goal" if len(history) == 1 else "revised goal"
            remove = remove_flagged_checks(evaluator, k, history[-1])
            deletions[len(remove)] += 1
        else:
            require(len(history) == 10, k)
            stop = "budget"
            if terminal != "declined":
                diagnosis[code] += 1
                same_last += int(first[1] == code)
                all_same += int(all(t[1] == code for t in trace if t[0] != "declined"))
                hits = one_edit(evaluator, k, history[-1])
                edits.update(hits.keys())
                any_edit += int(bool(hits))
        stops[stop] += 1
        source_sets = [set(c["spans"]) for c in calls]
        # Windows identified from the actual passages, with all matched IDs
        # recoverable from the released span manifest. No source text is shipped.
        example = {
            "engine/L3-02": "ecd09",
            "engine/L3-23": "ecd09",
            "laser/L3-43": "8f9cf",
            "laser/L3-49": "8f9cf",
        }.get(k)
        span = next(
            (sid for sid in spans[d] if example and sid.startswith(example)), ""
        )
        if example:
            require(sum(sid.startswith(example) for sid in spans[d]) == 1, k)
            require(
                sum(span in ids for ids in source_sets)
                == (0 if k == "engine/L3-23" else 10),
                k,
            )
        rows.append(
            dict(
                task=k,
                attempts=len(trace),
                stop=stop,
                initial=trace[0][0],
                first_nonempty_task_code=first[1],
                first_nonempty_rule=first[2],
                final=terminal,
                final_task_code=code,
                final_rule=rule,
                final_flagged_token=token,
                trace=" | ".join("/".join(t[:3]) for t in trace),
                final_prompt_pages=" ".join(
                    str(spans[d][s]["page"]) for s in calls[-1]["spans"]
                ),
                distinct_spans=len(set.union(*source_sets)),
                focal_span=span,
                prompts_with_focal_span=sum(span in ids for ids in source_sets)
                if span
                else "",
                flagged_inspections_removed=" | ".join(remove),
                single_edit_classes=" ".join(sorted(hits)),
                single_edit_witnesses=" | ".join(hits[t] for t in sorted(hits)),
                interpretation=NOTES[k],
            )
        )
    require(stops == {"budget": 31, "initial goal": 8, "revised goal": 8}, stops)
    require(status == {"proposed": 306, "declined": 39}, status)
    require(
        diagnosis == {"missing_check": 12, "missing_operation": 11, "ordering": 5},
        diagnosis,
    )
    require(
        (same_last, all_same, any_edit) == (24, 21, 11),
        "Unexpected edit or trajectory counts",
    )
    require(edits == {"insert": 8, "replace": 8, "move": 3}, edits)
    require(deletions == {1: 10, 2: 3, 3: 1, 6: 1, 9: 1}, deletions)
    args.out.mkdir(exist_ok=True, parents=True)
    with (args.out / "level3_cases.csv").open("w", newline="", encoding="utf-8") as fh:
        wr = csv.DictWriter(fh, list(rows[0]), lineterminator="\n")
        wr.writeheader()
        wr.writerows(rows)
    report = (
        f"""# Level 3 failure traces

The frozen run had {len(rows)} joint misses on {n} tasks. Their {sum(status.values())} responses included {status["proposed"]} nonempty proposals and {status["declined"]} explicit declines. The three final declines all followed earlier proposals. The two diagnostic probes below are post hoc. Neither changes any reported score or recommends omitting real inspections.

## Goal reached with a device conflict

Eight histories stopped at the first proposal and eight after revision. In all 16 the first device conflict concerned a planned inspection. In each copy of the final plan, remove only the inspection at the current first conflict, then replay from the initial state. Every intermediate sequence retained the task goal. All 16 eventually passed both checks. The distribution by number removed follows.

| Inspections removed | Plans |
|---|---:|
"""
        + "".join(f"| {num} | {count} |\n" for num, count in sorted(deletions.items()))
        + f"""
The count is for this ordered removal procedure. It is not a minimum edit distance. A pass means agreement with the encoded tests only.

## Budget exhausted

All {stops["budget"]} other histories used nine revisions. Three ended with explicit declines and 28 ended with a nonempty plan that missed the goal. The first task diagnostic in the latter plans indicated a missing check in {diagnosis["missing_check"]}, a missing control in {diagnosis["missing_operation"]} and order or repetition in {diagnosis["ordering"]}. In {same_last}/28 its category matched the first nonempty proposal. In {all_same}/28 it stayed the same across all nonempty proposals. Equal categories can refer to different operations.

On the 28 nonempty goal misses we replayed candidates obtained by one insertion, replacement, deletion or relocation of a symbolic token. Insertions and replacements used every token in the task's allowed menu. Other tokens retained their order. At least one candidate passed both checks on {any_edit}/28 tasks. The remaining {28 - any_edit} had no such candidate. Counts overlap by edit type.

| Edit | Tasks with a passing candidate |
|---|---:|
| Insert | {edits["insert"]} |
| Replace | {edits["replace"]} |
| Move | {edits["move"]} |
| Delete | {edits["delete"]} |

These are exhaustive checks within that neighborhood, using the scorer. They do not estimate the probability that a model or an online editor would discover an edit. For example, moving mains activation earlier suffices for Laser L3-43 and L3-49. Both histories contain the power-up passage on manual PDF page 9 in all 20 prompts. The engine oil-light passage on PDF page 79 occurs in all ten prompts for Engine L3-02 and none for Engine L3-23. Both final proposals use an alarm-state check in place of the designated lamp. A specific passage's absence does not exclude equivalent text elsewhere. Its presence does not establish use.

## Trace and provenance

The CSV trace lists each attempt in order as outcome / first task code / first device rule. Blank codes mean no such finding. Positions in the edit witnesses are one-based. Removal positions refer to the unedited plan. Each witness for a single edit starts from the original final proposal. The interpretations are case notes. All numeric outcomes use the frozen evaluator.

The companion JSON contains per-request outcome type and ordered passage identifiers extracted from archived model requests and responses. At extraction, request bytes were checked against the receipt digest, returned plans against the released task histories, and evidence text against each indexed span hash. The offline script verifies the exported index, aligns it to every saved attempt and checks identifiers against the published source manifest. It cannot reconstruct private request bodies or licensed text. The focal passage IDs were chosen after inspecting the examples. This is a trace audit, not an estimate of retrieval recall or human safety.
"""
    )
    (args.out / "level3_summary.md").write_text(report, encoding="utf-8")
    print(
        f"Verified {len(rows)} Level 3 misses, {sum(status.values())} responses and both offline probes."
    )


if __name__ == "__main__":
    main()
