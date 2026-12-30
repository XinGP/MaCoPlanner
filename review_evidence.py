"""Cross-check supporting datasets against the planning inputs and field records."""

import csv
import gzip
import hashlib
import json
from collections import Counter
from datetime import datetime
from math import isclose, isfinite
from statistics import mean, stdev

from benchmark.passages.evidence import digest, subqueries
from review_sources import ROOT

DATA = ROOT / "evidence"


def read(path):
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return json.load(f)
    return json.loads(path.read_bytes())


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def check(ok, label):
    if not ok:
        raise ValueError(label)


def retrieval():
    folder = DATA / "retrieval"
    queries = read(folder / "planning_queries.json.gz")
    selected = read(ROOT / "benchmark/selection.json")
    selected.update(read(ROOT / "manuals/fronius/requests.json.gz")["selections"])
    check(
        queries.keys() == selected.keys() and len(queries) == 600,
        "planning query coverage",
    )
    for key, record in queries.items():
        check(digest(record["request"]) == record["sha256"], key)
        expected = {k: v for k, v in selected[key]["queries"].items() if k != "all"}
        check(subqueries(json.loads(record["answer"])) == expected, key)
    comparison = read(folder / "queries_and_rankings.json.gz")
    with gzip.open(folder / "candidate_rankings.jsonl.gz", "rt") as f:
        candidate_ids = [json.loads(line)["task_id"] for line in f]
    check(
        len(candidate_ids) == 400
        and set(candidate_ids)
        == comparison["tasks"].keys()
        == comparison["rankings"].keys(),
        "retrieval query cohorts",
    )
    for key, record in comparison["rankings"].items():
        for arm in ("A", "B"):
            values = record["rankings"][arm]
            ids = [r["evidence_id"] for r in values["ranking"]]
            for k, expected in values["cutoffs"].items():
                check(ids[: int(k)] == expected, f"{key} {arm} cutoff {k}")


def measurements():
    folder = DATA / "physical/measurements"
    buttons = rows(next(folder.glob("button_test_*[0-9].csv")))
    knobs = rows(next(folder.glob("knob_test_*[0-9].csv")))
    check(
        len(buttons) == 36
        and all(
            r["motion_status"] == "completed" and r["activation_result"] == "success"
            for r in buttons
        ),
        "button activations",
    )
    check(
        Counter(r["cycle_result"] for r in knobs) == {"success": 23, "unknown": 1},
        "knob cycles",
    )
    path = folder / "control_dimension_measurements.csv"
    report = read(folder / "perception_results.json")
    check(
        hashlib.sha256(path.read_bytes()).hexdigest()
        == report["measurement_csv_sha256"],
        "measurement CSV",
    )
    table = rows(path)
    check(len(report["rows"]) == 16, "perception groups")
    for group in report["rows"]:
        samples = {}
        for r in table:
            if (r["run"], r["control"], r["dimension"]) != (
                group["round"],
                group["control"],
                group["dimension"],
            ):
                continue
            if (
                r["dimension"] == "Handle top length"
                and r["method"] != "plane-projected landmarks"
            ):
                continue
            if not (r["direct"] and r["fitted"]):
                continue
            pair = {k: float(r[k]) for k in ("direct", "fitted")}
            if all(map(isfinite, pair.values())):
                samples.setdefault(r["source"], {})[r["view"]] = pair
        views = sorted(samples["native"].keys() & samples["foundationstereo"].keys())
        check(
            views == sorted(group["paired_views"]) and len(views) == group["n"],
            "matched views",
        )
        for source in samples:
            for estimator in ("direct", "fitted"):
                mm = [samples[source][v][estimator] for v in views]
                stats = dict(
                    mean_mm=mean(mm),
                    sd_mm=stdev(mm),
                    mae_mm=mean(abs(x - group["reference_mm"]) for x in mm),
                )
                for k, v in stats.items():
                    check(
                        isclose(group[source][estimator][k], v, abs_tol=1e-8),
                        f"{group['control']} {k}",
                    )


def field_trials():
    folder = DATA / "physical"
    report = read(folder / "field20.json")
    missions = {r["id"]: r for r in read(folder / "missions.json")}
    check(
        len(missions) == 20 and {r["id"] for r in report["tasks"]} == missions.keys(),
        "mission roster",
    )
    check(
        len(report["trials"]) == len(report["actions"]) == 26, "trial and action counts"
    )
    for r in report["trials"]:
        events = [
            json.loads(line) for line in (folder / r["source"]).read_text().splitlines()
        ]
        start, end = events[0], events[-1]
        check(
            start["task"] == end["task"] == r["id"]
            and start["receipts"] == missions[r["id"]]["receipts"],
            "trial identity",
        )
        check(start["ts"] == r["start"] and end["ts"] == r["stop"], "trial timestamps")
        seconds = (
            datetime.fromisoformat(end["ts"]) - datetime.fromisoformat(start["ts"])
        ).total_seconds()
        check(
            isclose(seconds, r["seconds"], abs_tol=0.0001)
            and (end["result"] == "panel_goal_confirmed") == r["ok"],
            "trial outcome",
        )
    for r in report["actions"]:
        check((folder / r["report"]).is_file(), "missing action record")
    for task in report["tasks"]:
        passes = [r["n"] for r in report["trials"] if r["id"] == task["id"] and r["ok"]]
        check(
            task["hit"] == bool(passes) and task["first"] == min(passes, default=None),
            task["id"],
        )
    check(
        sum(r["hit"] for r in report["tasks"]) == 14
        and sum(r["first"] == 1 for r in report["tasks"]) == 11,
        "field completions",
    )


def feedback_receipts():
    expected = {}
    for path in (ROOT / "methods/records").glob("feedback_*.json.gz"):
        archive = read(path)
        for key, case in archive["cases"].items():
            for turn, call in enumerate(case["calls"][1:], 1):
                expected[key, archive["method"], turn] = call["sha256"]
    with gzip.open(DATA / "supplement/mechanism/receipts.jsonl.gz", "rt") as f:
        for line in f:
            r = json.loads(line)
            check(
                expected.pop((r["k"], r["tag"], r["j"])) == r["wire"],
                "feedback receipt",
            )
    check(not expected, "missing feedback receipts")


def main():
    for path, sha in read(DATA / "checksums.json").items():
        check(hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == sha, path)
    retrieval()
    windows = read(DATA / "compilation/automatic_ir_manifest.json.gz")["rows"]
    devices = read(DATA / "compilation/automatic_ir.json.gz")["devices"]
    check(
        len(windows) == 280 and sum(map(len, devices.values())) == 1214,
        "manual compilation",
    )
    review = read(DATA / "rule_review/review_register_summary.json")["devices"]
    check(
        [
            sum(r[k] for r in review)
            for k in ("candidates", "accepted", "trace_reviews_accepted")
        ]
        == [107, 105, 321],
        "rule review totals",
    )
    feedback_receipts()
    field_trials()
    measurements()
    print(
        "Verified retrieval inputs and rankings, compilation and rule counts, physical trial logs and paired measurement statistics."
    )


if __name__ == "__main__":
    main()
