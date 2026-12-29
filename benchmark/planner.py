"""MaCoPlanner passage planner. Supply your own licensed text, token counter and model callback."""

import json

if __package__:
    from .evaluator import T, A, evaluate, feedback
    from .passages import evidence, prompts
    from .passages.interface import template
else:
    from evaluator import T, A, evaluate, feedback
    from passages import evidence, prompts
    from passages.interface import template


def retrieve(key, bank, queries, encoder, cache=None):
    """bank is a single-device mapping from passage ID to {id, text, ...}."""
    if set(queries) - {"proc", "safe", "param", "rel", "all"}:
        raise ValueError("unrecognized query category")
    task = T[key]
    query = dict(queries, all=task["instruction"])
    ranked = evidence.rank(list(bank.values()), query, encoder, cache)
    return dict(queries=query, ranked=ranked)


def disclose(message, arm):
    """Mask only the visible feedback after evidence selection."""
    if arm not in (
        "diag",
        "goal",
        "device",
        "task_binary",
        "generic",
        "location",
        "rule",
    ):
        raise ValueError("unknown feedback condition")
    if not message or message["candidate_plan"] in ([], "INFEASIBLE") or arm == "diag":
        return message
    visible = []
    for item in message["violations"]:
        task = item["rule"].startswith("plan:")
        if (
            arm == "generic"
            or (task and arm == "device")
            or (not task and arm == "goal")
        ):
            continue
        if task or arm == "device":
            visible.append(item)
        else:
            show = {"reason": "Device constraint violated."}
            if arm == "location":
                show.update(
                    {
                        k: item[k]
                        for k in ("step", "position", "action", "control_family")
                    }
                )
            if arm == "rule":
                show.update(rule=item["rule"], reason=item["reason"])
            visible.append(show)
    return dict(
        message,
        violations=visible
        or [{"reason": "The verifier rejected the candidate. Propose a revised plan."}],
    )


def simulate(key, propose, *, selection, bank, count_tokens, arm="diag", max_repairs=9):
    """propose(prompt) attaches the panel image and returns a decoded {'plan': ...} object.
    The usage counter must include any provider and visual overhead. No actions are dispatched.
    """
    if type(max_repairs) is not int or not 0 <= max_repairs <= 9:
        raise ValueError("use passage selection and 0 to 9 repairs")
    if arm in ("location", "rule") and max_repairs > 1:
        raise ValueError("field comparisons are first-revision only")
    t = T[key]
    tmp = template(t, A)
    valid = {v for g in tmp["allowed_actions"] for v in g["ids"]}
    if selection["queries"]["all"] != t["instruction"]:
        raise ValueError("selection belongs to another instruction")
    fb = []
    hist = []
    for i in range(max_repairs + 1):
        packed = prompts.build(selection, bank, tmp, fb, count_tokens)
        msg = json.loads(packed["prompt"])
        msg["verification_feedback"] = disclose(msg["verification_feedback"], arm)
        text = prompts.encode(msg)
        if count_tokens(text) > 16000:
            raise ValueError("input budget exceeded")
        answer = propose(text)
        plan = (
            answer.get("plan")
            if type(answer) is dict and set(answer) == {"plan"}
            else None
        )
        if plan != "INFEASIBLE" and not (
            type(plan) is list and all(isinstance(x, str) and x in valid for x in plan)
        ):
            hist.append(dict(status="invalid", score=None, plan=[]))
            break
        result = evaluate(key, plan) if plan and plan != "INFEASIBLE" else None
        hist.append(
            dict(
                plan=plan,
                score=result,
                evidence=packed["ids"],
                input_tokens=count_tokens(text),
            )
        )
        if (result and result["goal"]) or i == max_repairs:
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
    return hist
