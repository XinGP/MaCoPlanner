"""Generate new comparison trajectories with the task's frozen retrieval inputs."""

import gzip
import json
import subprocess
from pathlib import Path
from benchmark.evaluator import T, evaluate, feedback
from benchmark.passages import prompts
from benchmark.passages.evidence import digest
from review_sources import canonical, MANUALS
from . import native, ir_packing

METHODS = (
    "MaCoPlanner",
    "LLM3",
    "ISR-LLM",
    "Raw-Manual",
    "Prompt-Safety",
    "Dense",
    "Manual context",
    "Typed IR",
    "Unified IR",
    "Fixed IR",
)


def ir_session(key, method, count):
    import numpy as np

    root = Path(__file__).with_name("ir")
    device = T[key]["device"]
    with gzip.open(root / (device + ".json.gz"), "rt") as f:
        data = json.load(f)
    book = data["book"]
    if method == "Manual context":
        pages = (
            subprocess.check_output(
                [
                    "pdftotext",
                    "-layout",
                    "-enc",
                    "UTF-8",
                    str(MANUALS / device / "manual.pdf"),
                    "-",
                ]
            )
            .decode()
            .split("\f")
        )
        ranked = []
        for ident, n, h in data["pages"]:
            text = pages[n - 1]
            if digest(text) != h:
                raise ValueError(f"{device} page {n} differs from the original")
            ranked.append(dict(id=ident, text=text))
        selection = dict(arm="A", queries={"all": T[key]["instruction"]}, ranked=ranked)
    else:
        tag = {"Dense": "Dense", "Typed IR": "D", "Unified IR": "C_auto"}[method]
        selection = data["selections"][key][tag]
        selection["ranked"] = [
            dict(book[i], retrieval_score=s) for i, s in selection["order"]
        ]
    if method == "Typed IR":
        with np.load(root / "vectors.npz", allow_pickle=False) as vectors:
            return ir_packing.prepare_evidence(
                selection, book, T[key], dict(vectors), count, holdback=ir_packing.HOLD
            )
    return ir_packing.prepare_evidence(
        selection, book, T[key], {}, count, holdback=ir_packing.HOLD
    )


def generate(key, method, send):
    from review_methods import get_case, unpack

    if method in ("LLM3", "ISR-LLM"):
        return native.run(key, method, send)
    archive = get_case(method, key)
    calls = archive["cases"][key]["calls"]
    if not calls:
        return dict(task=key, history=[], terminal="no recorded input")
    body = unpack(calls[0], archive)
    if method in ("Raw-Manual", "Prompt-Safety"):
        template = json.loads(body["messages"][-1]["content"][0]["text"])
        menu = {
            a
            for entry in template["allowed_actions"]
            for a in (entry["ids"] if "ids" in entry else [entry["id"]])
        }
        answer = send(body)
        plan = (
            answer.get("plan")
            if isinstance(answer, dict) and set(answer) == {"plan"}
            else None
        )
        if plan != "INFEASIBLE" and not (
            isinstance(plan, list)
            and all(isinstance(a, str) and a in menu for a in plan)
        ):
            return dict(
                task=key,
                history=[
                    dict(
                        answer=answer,
                        status="FORMAT_ERROR",
                        score=native.score(key, [], "FORMAT_ERROR"),
                    )
                ],
            )
        status = (
            "PLAN_PARSED"
            if isinstance(plan, list) and plan
            else ("INFEASIBLE" if plan == "INFEASIBLE" else "EMPTY_PLAN")
        )
        sc = native.score(key, plan if isinstance(plan, list) else [], status)
        return dict(task=key, history=[dict(answer=answer, status=status, score=sc)])
    import tiktoken

    tokenize = tiktoken.get_encoding("o200k_base").encode_ordinary
    overhead = (
        4096
        + 512
        + len(tokenize(body["messages"][0]["content"]))
        + len(tokenize(canonical(body["response_format"]).decode()))
    )

    def count(text):
        return overhead + len(tokenize(text))

    block = body["messages"][1]["content"][0]
    base = json.loads(block["text"])
    menu = {a for group in base["allowed_actions"] for a in group["ids"]}
    fixed = method == "Fixed IR"
    session = None if fixed else ir_session(key, method, count)
    if not fixed:
        base["evidence"] = []
    fb = []
    history = []
    for i in range(10):
        if fixed:
            msg = dict(
                base,
                verification_feedback=fb,
                instruction=base["instruction"] + (" " + prompts.GUIDE if i else ""),
            )
            text = canonical(msg).decode()
        else:
            try:
                text = session.build(prompts.repair(base, fb))["prompt"]
            except ValueError as err:
                if "budget" not in str(err) and "fits" not in str(err):
                    raise
                history.append(dict(status="input_budget_failure", reason=str(err)))
                break
        if count(text) > 16000:
            history.append(dict(status="input_budget_failure"))
            break
        block["text"] = text
        answer = send(body)
        plan = (
            answer.get("plan")
            if isinstance(answer, dict) and set(answer) == {"plan"}
            else None
        )
        if plan != "INFEASIBLE" and not (
            isinstance(plan, list)
            and all(isinstance(a, str) and a in menu for a in plan)
        ):
            history.append(dict(status="invalid", answer=answer))
            break
        result = evaluate(key, plan) if plan and plan != "INFEASIBLE" else None
        history.append(
            dict(
                plan=plan,
                score=result,
                evidence=[e["id"] for e in json.loads(text)["evidence"]],
            )
        )
        if result and result["goal"]:
            break
        fb = (
            feedback(key, plan, result)
            if result
            else dict(
                candidate_plan=plan,
                violations=[
                    dict(rule="plan:recheck", reason=prompts.review_message(i % 3 + 1))
                ],
            )
        )
    return dict(task=key, method=method, history=history)
