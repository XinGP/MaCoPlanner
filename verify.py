#!/usr/bin/env python3
"""Verify manuscript checks offline from any directory, leaving the checkout unchanged."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
CHECKS = HERE / "analysis"
BENCHMARK = HERE / "benchmark"


def run(script, *args, compare=None, workdir):
    """Run each audit in a fresh process so no replay modules are shared."""
    env = dict(os.environ)
    for key in ("PYTHONPATH", "PYTHONOPTIMIZE"):
        env.pop(key, None)
    cmd = [sys.executable, "-B", "-X", "utf8", str(script), *map(str, args)]
    result = subprocess.run(
        cmd,
        check=True,
        cwd=workdir,
        env=env,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    if compare is not None and result.stdout != compare.read_text(encoding="utf-8"):
        raise ValueError(f"Recomputed output differs from {compare}")
    label = str(script.relative_to(HERE))
    if compare:
        label += " matches " + str(compare.relative_to(HERE))
    print("PASS", label, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--stats",
        action="store_true",
        help="also reproduce interval, conflict and transfer tables with NumPy and SciPy",
    )
    parser.add_argument(
        "--sources",
        action="store_true",
        help="use Poppler to rebuild the archived model requests from the PDFs and panel images",
    )
    parser.add_argument(
        "--methods",
        action="store_true",
        help="audit comparison requests, ablations and supporting evidence",
    )
    args = parser.parse_args()
    with TemporaryDirectory(prefix="macoplanner-audit-") as folder:
        out = Path(folder)

        def audit(script, *argv, compare=None):
            run(script, *argv, compare=compare, workdir=out)

        if args.sources:
            audit(HERE / "review_sources.py")
        if args.methods:
            audit(HERE / "review_methods.py")
            audit(HERE / "review_evidence.py")
        audit(BENCHMARK / "regression.py")
        audit(BENCHMARK / "test_planner.py")
        audit(BENCHMARK / "report.py", compare=BENCHMARK / "tables.md")
        for name in ("check_flags.py", "check_obligations.py", "review_checks.py"):
            audit(CHECKS / name, BENCHMARK)
        audit(CHECKS / "outcomes.py", BENCHMARK, "--out", out)
        for name in (
            "maco_tasks.csv",
            "l3_joint_failures.csv",
            "accounting.json",
            "audit.md",
        ):
            if not (out / name).stat().st_size:
                raise ValueError(f"Empty audit file: {name}")
        audit(
            CHECKS / "stability.py",
            BENCHMARK,
            "--json",
            compare=CHECKS / "stability.json",
        )
        audit(CHECKS / "stability.py", BENCHMARK, compare=CHECKS / "stability.txt")
        audit(CHECKS / "level3_audit.py", BENCHMARK, "--out", out)
        for name in ("level3_cases.csv", "level3_summary.md"):
            if (out / name).read_text(encoding="utf-8") != (CHECKS / name).read_text(
                encoding="utf-8"
            ):
                raise ValueError(f"Level 3 reconstruction differs in {name}")
            print("PASS regenerated", name, flush=True)
        if args.stats:
            audit(BENCHMARK / "intervals.py")
            audit(
                HERE / "analysis/conflicts.py", compare=HERE / "analysis/conflicts.md"
            )
            audit(
                HERE / "studies/replay.py",
                "--graph-check",
                compare=HERE / "studies/results.md",
            )
    print("All selected checks passed.")


if __name__ == "__main__":
    main()
