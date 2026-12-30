"""Audit or export the model calls used by the comparison methods."""

import argparse
import base64
import gzip
import json
from functools import lru_cache
from pathlib import Path
from copy import deepcopy
from benchmark.evaluator import tokens
from benchmark.passages.evidence import digest
from review_sources import canonical, load, ROOT
from methods.panel import MainPanel, Panel

RECORDS = ROOT / "methods" / "records"


@lru_cache(maxsize=5)
def image(device):
    data = (ROOT / "manuals" / device / "panel.png").read_bytes()
    return "data:image/png;base64," + base64.b64encode(data).decode()


def unpack(call, archive):
    body = deepcopy(call["request"])

    def expand(v):
        if isinstance(v, dict) and set(v) == {"$ref"}:
            return archive["shared"][v["$ref"]]
        return v

    def text(v):
        if not isinstance(v, dict):
            return v
        fields = {k: expand(item) for k, item in v["fields"].items()}
        return (
            canonical(fields).decode()
            if v["$format"] == "canonical"
            else json.dumps(fields, ensure_ascii=False)
        )

    for msg in body["messages"]:
        if isinstance(msg["content"], list):
            for part in msg["content"]:
                if part["type"] == "text":
                    part["text"] = text(part["text"])
                elif part["type"] == "image_url":
                    part["image_url"]["url"] = image(archive["device"])
        else:
            msg["content"] = text(msg["content"])
    if "response_format" in body:
        body["response_format"] = expand(body["response_format"])
    if digest(body) != call["sha256"]:
        raise ValueError("Request fingerprint mismatch")
    return body


def trajectories():
    records = {}
    with (ROOT / "benchmark/trajectories.jsonl").open(encoding="utf-8") as f:
        rows = [*map(json.loads, f), *load(ROOT / "benchmark/additional.json")]
    for r in rows:
        if r["m"] != "MaCoPlanner":
            records[r["g"], r["m"], r["k"]] = r["plans"]
    for r in load(ROOT / "benchmark/transfer_runs.json"):
        if r["m"] != "MaCoPlanner":
            records["transfer", r["m"], r["k"]] = [
                p or [] for p, status in r["history"]
            ]
    for r in load(ROOT / "studies/data/fronius.json"):
        records["welding", r["n"], r["k"]] = [v["plan"] or [] for v in r["history"]]
    for r in load(ROOT / "benchmark/first.json"):
        records["first", f"r{r['run']}_{r['m']}", r["k"]] = [r["plan"] or []]
    return records


@lru_cache(maxsize=1)
def welding_domains():
    with gzip.open(ROOT / "methods/fronius_domains.json.gz", "rt") as f:
        return json.load(f)


@lru_cache(maxsize=600)
def action_lookup(key):
    return (
        Panel(welding_domains()[key]) if key.startswith("heldout/") else MainPanel(key)
    ).lookup


def normalized(key, method, plan):
    if not isinstance(plan, list) or not plan:
        return []
    if method in ("LLM³", "LLM3-native"):
        lookup = action_lookup(key)
        if not all(isinstance(s, str) and s in lookup for s in plan):
            return []
        plan = [lookup[s] for s in plan]
    return plan if key.startswith("heldout/") else tokens(key, plan)


def verify_case(archive, key, expected):
    m = archive["method"]
    case = archive["cases"][key]
    plans = []
    for call in case["calls"]:
        if "request" not in call:
            plans.append([])
            continue
        unpack(call, archive)
        try:
            answer = json.loads(call["answer"]) if call["answer"] else {}
        except ValueError:
            answer = {}
        plan = answer.get("plan") if isinstance(answer, dict) else None
        plans.append(normalized(key, "LLM3-native" if m == "ISR-LLM" else m, plan))
    if m == "ISR-LLM":
        plans = plans[-1:]
        if plans != [normalized(key, m, case["final_plan"])]:
            raise ValueError(f"{key}: ISR final answer differs from the scored plan")
    if plans != expected:
        raise ValueError(
            f"{archive['group']} {m} {key}: proposal trajectory mismatch ({len(plans)} vs {len(expected)})"
        )


def read_archive(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def get_case(method, key, group=None):
    if method.lower() in ("llm3", "llm³"):
        method = "LLM3-native" if key.startswith("heldout/") else "LLM³"
    if group is None:
        group = "transfer" if key.startswith("heldout/") else "main"
    device = "fronius" if key.startswith("heldout/") else key.split("/")[0]
    label = method.lower().replace("³", "3").replace(" ", "-")
    if any(not (s.isalnum() or s in "-_") for s in label + device + group):
        raise ValueError("Invalid archive selector")
    path = RECORDS / f"{group}_{label}_{device}.json.gz"
    if not path.is_file():
        raise ValueError(f"Unknown comparison archive: {group} {method} {device}")
    archive = read_archive(path)
    if key not in archive["cases"]:
        raise ValueError(f"Task outside selected cohort: {key}")
    return archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--method")
    parser.add_argument("--task")
    parser.add_argument("--group")
    parser.add_argument("--round", type=int, default=0)
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--list", action="store_true", help="list coverage counts by cohort and method"
    )
    args = parser.parse_args()
    if args.method or args.task or args.output or args.group or args.round:
        if not args.method or not args.task:
            parser.error("--method and --task are required together")
        a = get_case(args.method, args.task, args.group)
        calls = a["cases"][args.task]["calls"]
        if not 0 <= args.round < len(calls):
            parser.error(f"{len(calls)} recorded stages")
        call = calls[args.round]
        if "request" not in call:
            parser.exit(
                message="This stage terminated locally before a model request.\n"
            )
        body = unpack(call, a)
        if args.output:
            args.output.write_bytes(canonical(body))
        print(
            json.dumps(
                {k: v for k, v in call.items() if k != "request"},
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    from collections import Counter

    coverage = Counter()
    seen = set()
    expected = trajectories()
    first_wires = {
        (f"r{r['run']}_{r['m']}", r["k"]): r["wire"]
        for r in load(ROOT / "benchmark/first.json")
    }
    for path in sorted(RECORDS.glob("*.json.gz")):
        a = read_archive(path)
        g, m = a["group"], a["method"]
        for k, r in a["cases"].items():
            uid = g, m, k
            if uid in seen:
                raise ValueError(f"Duplicate task {uid}")
            seen.add(uid)
            if g == "first" and [c.get("sha256") for c in r["calls"]] != [
                first_wires[m, k]
            ]:
                raise ValueError(f"First repair fingerprint mismatch: {m} {k}")
            if not args.list:
                verify_case(a, k, expected[uid])
            coverage[g, m, "tasks"] += 1
            coverage[g, m, "requests"] += sum("request" in c for c in r["calls"])
    if seen != expected.keys():
        raise ValueError(f"Missing or extra cases: {list(seen ^ expected.keys())[:5]}")
    for g, m in sorted({(g, m) for g, m, _ in coverage}):
        print(
            f"{g:10} {m:18} {coverage[g, m, 'tasks']:4} tasks  {coverage[g, m, 'requests']:5} requests"
        )


if __name__ == "__main__":
    main()
