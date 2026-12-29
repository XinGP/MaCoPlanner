"""Rebuild MaCoPlanner request bodies from the reviewer archive and source PDFs."""

import argparse
import base64
import gzip
import hashlib
import json
import shutil
import subprocess
from copy import deepcopy
from pathlib import Path

from benchmark.evaluator import tokens
from benchmark.passages.evidence import digest

ROOT = Path(__file__).resolve().parent
MANUALS = ROOT / "manuals"


def load(path):
    return json.loads(path.read_bytes())


def canonical(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()


def read_sources(device):
    folder = MANUALS / device
    assets = load(MANUALS / "manifest.json")[device]
    pdf = folder / "manual.pdf"
    panel = (folder / "panel.png").read_bytes()
    if (
        hashlib.sha256(pdf.read_bytes()).hexdigest() != assets["manual_sha256"]
        or hashlib.sha256(panel).hexdigest() != assets["panel_sha256"]
    ):
        raise ValueError(f"{device}: source PDF or panel checksum mismatch")
    if not shutil.which("pdftotext"):
        raise SystemExit(
            "Install Poppler (pdftotext) to reconstruct the manual passages."
        )
    pages = (
        subprocess.check_output(
            ["pdftotext", "-layout", "-enc", "UTF-8", str(pdf), "-"]
        )
        .decode("utf-8")
        .split("\f")
    )
    if device == "fronius":
        bank = load(folder / "source_spans.json")
    else:
        bank = load(ROOT / "benchmark/source_spans.json")[device]
    for passage in bank.values():
        page = pages[passage["page"] - 1]
        text = page[passage["start"] : passage["end"]]
        if (
            passage["manual_sha256"] != assets["manual_sha256"]
            or digest(page) != passage["text_sha256"]
            or digest(text) != passage["span_sha256"]
        ):
            raise ValueError(
                f"{device} page {passage['page']}: text differs from the archive"
            )
        passage["text"] = text
    image = "data:image/png;base64," + base64.b64encode(panel).decode("ascii")
    with gzip.open(folder / "requests.json.gz", "rt", encoding="utf-8") as file:
        archive = json.load(file)
    return bank, image, archive


def rebuild(row, templates, bank, image):
    body = deepcopy(templates[row["envelope"]])
    prompt = dict(templates[row["prompt"]], verification_feedback=row["feedback"])
    prompt["evidence"] = [
        {"id": key, "text": bank[key]["text"][:length]}
        for key, length in row["evidence"]
    ]
    content = body["messages"][1]["content"]
    content[0]["text"] = canonical(prompt).decode()
    content[1]["image_url"]["url"] = image
    if digest(body) != row["sha256"]:
        raise ValueError(
            "Reconstructed model request differs from the recorded SHA-256"
        )
    return body


def recorded_plans():
    result = {}
    with (ROOT / "benchmark/trajectories.jsonl").open(encoding="utf-8") as file:
        for record in map(json.loads, file):
            if record["g"] == "main" and record["m"] == "MaCoPlanner":
                result[record["k"]] = record["plans"]
    for record in load(ROOT / "benchmark/transfer_runs.json"):
        if record["m"] == "MaCoPlanner":
            result[record["k"]] = [
                "INFEASIBLE" if status == "INFEASIBLE" else plan
                for plan, status in record["history"]
            ]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--task", help="task ID, e.g. engine/L1-02 or heldout/slot-L1-01"
    )
    parser.add_argument(
        "--round", type=int, default=0, help="zero-based archived proposal"
    )
    parser.add_argument(
        "--output", type=Path, help="write the exact chat completions JSON request"
    )
    args = parser.parse_args()
    if args.round < 0 or (not args.task and (args.output or args.round)):
        parser.error("select a task for output or a particular round (0 or higher)")
    manifest = load(MANUALS / "manifest.json")
    devices = list(manifest)
    if args.task:
        prefix = args.task.partition("/")[0]
        devices = ["fronius" if prefix == "heldout" else prefix]
        if devices[0] not in manifest:
            parser.error(f"unknown device in {args.task}")
    expected = recorded_plans()
    for device in devices:
        bank, image, archive = read_sources(device)
        cases = archive["cases"]
        if args.task:
            rounds = cases.get(args.task, [])
            if args.round >= len(rounds):
                parser.error(f"{args.task} has {len(rounds)} archived requests")
            body = rebuild(rounds[args.round], archive["templates"], bank, image)
            if args.output:
                args.output.write_bytes(canonical(body))
            print(f"{args.task} round {args.round} verified")
        else:
            prefix = "heldout/" if device == "fronius" else device + "/"
            if set(cases) != {key for key in expected if key.startswith(prefix)}:
                raise ValueError(f"{device}: request and trajectory task sets differ")
            for key, rounds in cases.items():
                for row, plan in zip(rounds, expected[key], strict=True):
                    answer = row["answer"]["plan"]
                    if device != "fronius":
                        answer = [] if answer == "INFEASIBLE" else tokens(key, answer)
                    if answer != plan:
                        raise ValueError(
                            f"{key}: recorded answer differs from the scored trajectory"
                        )
                    rebuild(row, archive["templates"], bank, image)
            print(
                f"{device}: {len(bank)} passages, {len(cases)} tasks, "
                f"{sum(map(len, cases.values()))} verified requests",
                flush=True,
            )


if __name__ == "__main__":
    main()
