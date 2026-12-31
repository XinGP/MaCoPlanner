"""Generate and score a panel planning trajectory for a benchmark method."""

import argparse
import ast
import json
import os
from pathlib import Path

from benchmark import planner, transfer
from benchmark.passages import evidence, prompts
from review_sources import MANUALS, ROOT, canonical, load, read_sources, rebuild


def welding_session(key, propose, selection, bank, template, count_tokens):
    task, domain = transfer.tasks[key], transfer.domains[key]
    allowed = set(domain["action_lookup"].values())
    history = []
    feedback = []
    for index in range(10):
        packed = prompts.build(selection, bank, template, feedback, count_tokens)
        answer = propose(packed["prompt"])
        plan = (
            answer.get("plan")
            if isinstance(answer, dict) and set(answer) == {"plan"}
            else None
        )
        if plan == "INFEASIBLE":
            status = "INFEASIBLE"
        elif isinstance(plan, list) and all(
            isinstance(a, str) and a in allowed for a in plan
        ):
            status = "PLAN_PARSED" if plan else "EMPTY_PLAN"
        else:
            history.append({"status": "invalid", "score": None})
            break
        score = transfer.assess(
            task, domain, plan if isinstance(plan, list) else [], status
        )
        history.append(
            dict(plan=plan, score=score, evidence=packed["ids"], status=status)
        )
        if score["planning_goal"] or index == 9:
            break
        issues = []
        if status == "PLAN_PARSED":
            for item in score["verification"]["violations"]:
                if item["mark"] == "violated":
                    issues.append(
                        (
                            item["rule"],
                            item["step"],
                            "Device constraint violated. "
                            "Check the pre-action state, prerequisites and timing for this operation.",
                        )
                    )
                    break
            for item in score["issues"]:
                issues.append(
                    (
                        "plan:" + item["rule"].removeprefix("task:"),
                        item.get("step"),
                        item["reason"],
                    )
                )
        violations = []
        for rule, step, reason in issues:
            step = len(plan) if step is None else step
            action = plan[step] if step < len(plan) else None
            family = (
                [ast.literal_eval(ast.parse(action, mode="eval").body.args[0])]
                if action
                else []
            )
            violations.append(
                dict(
                    rule=rule,
                    step=step,
                    position="before_action" if action else "terminal",
                    action=action,
                    reason=reason,
                    control_family=family,
                )
            )
        feedback = dict(
            candidate_plan=plan,
            violations=violations
            or [
                dict(rule="plan:recheck", reason=prompts.review_message(index % 3 + 1))
            ],
        )
    return history


def generate(key, send, e5=None):
    import tiktoken

    device = "fronius" if key.startswith("heldout/") else key.partition("/")[0]
    tasks = transfer.tasks if device == "fronius" else planner.T
    if key not in tasks:
        raise ValueError(f"Unknown task: {key}")
    task = tasks[key]
    bank, image, archive = read_sources(device)
    first = archive["cases"][key][0]
    body = rebuild(first, archive["templates"], bank, image)
    template = json.loads(body["messages"][1]["content"][0]["text"])
    template.update(evidence=[], verification_feedback=[])
    if e5:
        model = evidence.LocalE5(e5, load(MANUALS / "e5.json")["hashes"])
        question = dict(
            body,
            response_format={"type": "json_object"},
            messages=[
                body["messages"][0],
                {"role": "user", "content": evidence.decomposition_prompt(task)},
            ],
        )
        queries = dict(evidence.subqueries(send(question)), all=task["instruction"])
        ranked = evidence.rank(list(bank.values()), queries, model)
        selection = dict(queries=queries, ranked=ranked)
    else:
        selections = (
            archive["selections"]
            if device == "fronius"
            else load(ROOT / "benchmark/selection.json")
        )
        entry = selections[key]
        selection = dict(
            queries=entry["queries"],
            ranked=[
                dict(bank[k], retrieval_score=score) for k, score in entry["order"]
            ],
        )

    tokenize = tiktoken.get_encoding("o200k_base").encode_ordinary
    overhead = (
        4096
        + 512
        + len(tokenize(body["messages"][0]["content"]))
        + len(tokenize(canonical(body["response_format"]).decode()))
    )

    def count_tokens(text):
        return overhead + len(tokenize(text))

    def propose(text):
        body["messages"][1]["content"][0]["text"] = text
        return send(body)

    if device == "fronius":
        history = welding_session(key, propose, selection, bank, template, count_tokens)
    else:
        history = planner.simulate(
            key, propose, selection=selection, bank=bank, count_tokens=count_tokens
        )
    return dict(
        task=key,
        model=body["model"],
        queries=selection["queries"],
        ranking=[r["id"] for r in selection["ranked"]],
        history=history,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--task", required=True, help="e.g. engine/L1-02 or heldout/slot-L1-01"
    )
    parser.add_argument(
        "--e5",
        type=Path,
        help="frozen E5 snapshot for fresh decomposition and retrieval",
    )
    from methods.comparison import METHODS, generate as compare

    parser.add_argument(
        "--method",
        type=lambda v: "LLM3" if v == "LLM³" else v,
        choices=METHODS,
        default="MaCoPlanner",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--live",
        action="store_true",
        help="call the configured Chat Completions endpoint (default)",
    )
    parser.add_argument(
        "--base-url",
        help="API base URL including /v1 (default: OPENAI_BASE_URL or https://api.openai.com/v1)",
    )
    parser.add_argument(
        "--model",
        help="model ID for live calls (default: OPENAI_MODEL or the archived model)",
    )
    parser.add_argument(
        "--service-tier",
        help="override the service tier or use 'omit' for the provider default",
    )
    parser.add_argument(
        "--reasoning-effort",
        help="override reasoning effort or use 'omit' for the provider default",
    )
    mode.add_argument(
        "--recorded",
        action="store_true",
        help="drive the comparison controller with archived responses and check every generated request",
    )
    args = parser.parse_args()
    os.environ.setdefault("TIKTOKEN_CACHE_DIR", str(ROOT / "methods/tokenizer"))
    secret = os.environ.get("OPENAI_API_KEY")
    if args.e5 and args.method != "MaCoPlanner":
        parser.error("--e5 is available for MaCoPlanner")
    if args.task.startswith("heldout/") and args.method not in {
        "MaCoPlanner",
        "LLM3",
        "ISR-LLM",
        "Raw-Manual",
        "Prompt-Safety",
    }:
        parser.error(f"{args.method} was evaluated on the four-device benchmark only")
    if args.task not in planner.T and args.task not in transfer.tasks:
        parser.error(f"Unknown benchmark task: {args.task}")
    if args.recorded:
        if any((args.base_url, args.model, args.service_tier, args.reasoning_effort)):
            parser.error("API configuration options apply to live runs")
        if args.method == "MaCoPlanner":
            parser.error("use review_sources.py for archived MaCoPlanner inputs")
        from review_methods import get_case
        from benchmark.passages.evidence import digest

        archive = get_case(args.method, args.task)
        calls = [c for c in archive["cases"][args.task]["calls"] if "request" in c]
        index = 0

        def replay(body):
            nonlocal index
            if index >= len(calls) or digest(body) != calls[index]["sha256"]:
                raise ValueError(f"Generated request differs at call {index}")
            raw = calls[index]["answer"]
            index += 1
            try:
                return json.loads(raw) if raw else None
            except ValueError:
                return None

        result = compare(args.task, args.method, replay)
        if index != len(calls):
            raise ValueError(f"Used {index} of {len(calls)} calls")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if not secret:
        parser.error("set OPENAI_API_KEY for fresh model generation")

    from methods.api import APIError, ChatCompletions

    try:
        send = ChatCompletions(
            args.base_url
            or os.getenv("OPENAI_BASE_URL")
            or "https://api.openai.com/v1",
            secret,
            model=args.model or os.getenv("OPENAI_MODEL"),
            service_tier=args.service_tier,
            reasoning_effort=args.reasoning_effort,
        )
    except ValueError as err:
        parser.error(str(err))
    try:
        result = (
            generate(args.task, send, args.e5)
            if args.method == "MaCoPlanner"
            else compare(args.task, args.method, send)
        )
    except APIError as err:
        parser.exit(1, f"{args.method} {args.task}: {err}\n")
    result.update(task=args.task, method=args.method, mode="live", api_calls=send.calls)
    if send.calls:
        result["model"] = send.calls[0]["requested_model"]
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
