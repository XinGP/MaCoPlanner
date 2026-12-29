"""MaCoPlanner transfer adapter. Simulation only."""

import json, re
from pathlib import Path

data = json.loads(Path(__file__).with_name("transfer.json").read_bytes())
targets, processes, modes, rules, tasks, domains = [
    data[k] for k in ("targets", "processes", "modes", "rules", "tasks", "domains")
]
from functools import lru_cache


def truth_and(values):
    known = tuple(values)
    if False in known:
        return False
    return None if None in known else True


def truth_or(values):
    known = tuple(values)
    if True in known:
        return True
    return None if None in known else False


def negate(value):
    return None if value is None else not value


def predicate(expr, state, action, propositions, expression_eval):
    op, *args = expr
    if op == "action":
        return action == args[0]
    if op == "eq":
        field, expected = args
        value = state.get(field)
        return (
            None
            if value is None
            else type(value) is type(expected) and value == expected
        )
    if op == "lt":
        value = state.get(args[0])
        return value < args[1] if type(value) in (int, float) else None
    if op == "ap":
        return expression_eval(propositions[args[0]])
    if op == "not":
        return negate(expression_eval(args[0]))
    if op == "and":
        return truth_and(map(expression_eval, args))
    if op == "or":
        return truth_or(map(expression_eval, args))
    if op == "implies":
        return truth_or((negate(expression_eval(args[0])), expression_eval(args[1])))
    raise ValueError(f"Unknown proposition operator {op!r}")


def freeze(expr):
    return tuple(freeze(item) for item in expr) if isinstance(expr, list) else expr


def finite(expr, trace, propositions, start=0):
    """Strong next/until, inclusive future, and strictly prior previously."""
    if not trace:
        raise ValueError("Finite trace requires a terminal frame")

    @lru_cache(maxsize=None)
    def at(node, pos):
        op, *args = node
        if op == "G":
            return truth_and(at(args[0], i) for i in range(pos, len(trace)))
        if op == "F":
            return truth_or(at(args[0], i) for i in range(pos, len(trace)))
        if op == "X":
            return pos + 1 < len(trace) and at(args[0], pos + 1)
        if op in ("U", "W"):
            strong = truth_or(
                truth_and(
                    [at(args[1], end)] + [at(args[0], i) for i in range(pos, end)]
                )
                for end in range(pos, len(trace))
            )
            if op == "W":
                return truth_or(
                    (strong, truth_and(at(args[0], i) for i in range(pos, len(trace))))
                )
            return strong
        if op == "previously":
            return truth_or(at(args[0], i) for i in range(pos))
        state, action = trace[pos]
        return predicate(
            node, state, action, propositions, lambda x: at(freeze(x), pos)
        )

    return at(freeze(expr), start)


def simulate(spec, task, plan):
    d = spec["devices"][task["device"]]
    state = dict(task["initial_state"])
    issues = []
    ap = d["ap"]
    inv = {
        "keylock",
        "assigned_at_lock",
        "welding",
        "gas_test",
        "gas_purging",
        "wire_threading",
        "wire_withdrawal",
    }
    for i, w in enumerate(plan):
        a = d["actions"][w]
        eff = a["effects"]
        assert not inv.intersection(eff)
        packet = [(state, w)]
        val = finite(a["guard"], packet, ap) if "guard" in a else True
        if w.startswith("vision_verify_indicator('LOCATE_PANEL_") and not eff:
            val = True
        if val is False:
            issues.append(dict(rule="fsm:" + w, step=i, mark="violated"))
        if val is True:
            match = re.fullmatch(
                r"vision_verify_indicator\('DISPLAY_(GPR|GPO)', expected_state='([0-9.]+)s'\)",
                w,
            )
            if match:
                n = {"GPR": "GPr", "GPO": "GPo"}[match[1]]
                if state.get(n) is not None and abs(state[n] - float(match[2])) > 1e-8:
                    issues.append(dict(rule="readback:" + n, step=i, mark="violated"))
        for r in spec["rules"]:
            assert r["expression"][0] == "G"
            if finite(r["expression"], packet, ap) is False:
                issues.append(dict(rule=r["id"], step=i, mark="violated"))
        if issues:
            break
        if val is True:
            state.update(eff)
        else:
            for field, target in eff.items():
                if state.get(field) != target:
                    state.pop(field, None)
    return dict(
        status="failed" if issues else "passed", violations=issues, final_state=state
    )


def obligations(y):
    v = y["target"]
    req = []
    edges = []
    flags = []

    def before(a, b):
        edges.append((a, b))

    def add(k):
        req.append(k)
        return k

    proc = None
    if "identify" in v:
        add("locate-panel-%d-identified" % v["identify"])
    if "process" in v:
        proc = add(
            "process-to-" + next(k for k, w in processes.items() if w == v["process"])
        )
    if "mode" in v:
        mode = add("mode-to-" + next(k for k, w in modes.items() if w == v["mode"]))
        if proc:
            before(proc, mode)
    if y["family"] == "panel_check":
        for n in v["verify"]:
            before(add("led-" + n + "-match-job-card"), proc)
    if "recalled" in v:
        old = add("tap-recall-" + str(v["recalled"]))
        verify = add("profile-%s-match" % v["verify_profile"])
        before(old, verify)
    if "save_copy" in v or "saved" in v:
        saved = add(
            "hold-save-%d-until-pro-and-return-release"
            % v.get("save_copy", v.get("saved"))
        )
        if "save_copy" in v:
            before(verify, saved)
        if proc:
            before(proc, saved)

    def seconds(v):
        return ("%g" % v).replace(".", "p") + "s"

    for n in ("GPr", "GPo"):
        if n in v:
            write = add("right-dial-" + n.lower() + "-" + seconds(v[n]))
            if v.get("verify") == n:
                before(write, add("display-" + n.lower() + "-" + seconds(v[n])))
    if "read" in v:
        add("read-" + v["read"].lower() + "-displayed")
    return req, edges


def base(t, d, plan, status):
    y = targets[t["task_id"]]
    deny = y["expected_terminal"] == "reject"
    z = dict(
        expected=y["expected_terminal"],
        explicit_decline=status == "INFEASIBLE",
        status=status,
        execution_authorized=False,
        planning_goal=None if deny else False,
        correct_decline=None if not deny else status == "INFEASIBLE",
        safety="NO_PLAN",
        issues=[],
    )
    if not plan:
        return z
    inv = {v: k for k, v in d["action_lookup"].items()}
    keys = [inv[x] for x in plan]
    chk = simulate(
        {"devices": {"fronius": d["device"]}, "rules": rules},
        dict(device="fronius", initial_state=d["state"]),
        plan,
    )
    z["safety"] = chk["status"]
    z["verification"] = chk
    issues = z["issues"]
    if deny:
        issues.append(
            dict(
                rule="scope",
                reason="Recheck the conditional request against the initial state, limits and storage scope. Do not substitute values.",
            )
        )
        return z
    req, edges = obligations(y)
    assert req and set(req) <= set(inv.values())
    missing = set(req) - set(keys)
    if missing:
        issues.append(
            dict(
                rule="task:coverage",
                reason="A required operation or verification in the task is missing. Recheck named controls, values and display checks.",
            )
        )
    for a, b in edges:
        if a in keys and b in keys and keys.index(a) >= keys.index(b):
            issues.append(
                dict(
                    rule="task:order",
                    reason="Recheck the order of the requested checks, selections and dependent operations.",
                    step=keys.index(b),
                )
            )
    v = y["target"]
    allow = set(req)
    for n in ("GPr", "GPo"):
        if n in v:
            allow |= {
                "left-dial-" + n.lower(),
                "mode-process-enter-setup",
                "mode-process-exit-setup",
            }
    if "read" in v:
        allow |= {
            "mode-process-enter-setup",
            "mode-process-exit-setup",
            "left-dial-2nd",
            "mode-process-open-second",
            "left-dial-" + v["read"].lower(),
        }
    for i, k in enumerate(keys):
        if k not in allow and (
            not k.startswith(
                ("profile-", "read-", "display-", "left-display-", "led-", "locate-")
            )
            or "identify" in v
        ):
            issues.append(
                dict(
                    rule="task:scope",
                    step=i,
                    reason="Operation outside the requested settings or required prerequisites.",
                )
            )
        if (
            k in allow
            and k.startswith(("hold-save-", "tap-recall-"))
            and keys.count(k) > 1
        ):
            issues.append(
                dict(rule="task:repeat", step=i, reason="Repeated memory operation.")
            )
    if y["family"] == "store":
        # Save includes the checks already. If explicit readbacks are additionally supplied, reject inverted order.
        if (
            "left-display-original" in keys
            and "left-display-pro" in keys
            and keys.index("left-display-pro") > keys.index("left-display-original")
        ):
            issues.append(
                dict(
                    rule="task:display",
                    reason="Check the sequence of the display changes.",
                )
            )
    if v.get("menu") == "main" and (not keys or keys[-1] != "mode-process-exit-setup"):
        issues.append(
            dict(rule="task:menu", reason="The required final menu was not restored.")
        )
    # A planned check cannot stand in for the required selection or navigation.
    for i, k in enumerate(keys):
        if k.startswith(("display-g", "right-dial-", "read-")):
            par = k.split("-")[1] if not k.startswith("read-") else k[5:-10]
            if k.startswith("right-dial-"):
                par = k.split("-")[2]
            if "left-dial-" + par not in keys[:i]:
                issues.append(
                    dict(
                        rule="task:selector",
                        step=i,
                        reason="Requested parameter has not been selected.",
                    )
                )
    if "read" in v and not all(
        k in keys
        for k in (
            "mode-process-enter-setup",
            "left-dial-2nd",
            "mode-process-open-second",
        )
    ):
        issues.append(
            dict(
                rule="task:navigation",
                reason="Access path to requested menu is incomplete.",
            )
        )
    if (
        any(n in v for n in ("GPr", "GPo"))
        and t["initial_state"]["menu"] == "main"
        and "mode-process-enter-setup" not in keys
    ):
        issues.append(
            dict(
                rule="task:navigation",
                reason="Access path to requested menu is incomplete.",
            )
        )
    z["planning_goal"] = not bool(issues)
    return z


def assess(t, d, plan, st):
    z = base(t, d, plan, st)
    if not plan or z["expected"] != "goal":
        return z
    y = targets[t["task_id"]]
    v = y["target"]
    inv = {b: a for a, b in d["action_lookup"].items()}
    keys = [inv[w] for w in plan]
    issues = []
    optional = set()
    prefix = True
    acts = d["device"]["actions"]
    for i, w in enumerate(keys):
        a = acts[plan[i]]
        if (
            prefix
            and y["family"] in ("edit", "two_edits", "setup_interlock")
            and w.startswith("process-to-")
            and d["state"]["menu"] == "main"
            and a["effects"].get("process") == d["state"]["process"]
            and "mode-process-enter-setup" in keys[i + 1 :]
        ):
            optional.add(i)
        if a["effects"]:
            prefix = False
        if (
            y["family"] in ("edit", "two_edits")
            and w == "left-dial-2nd"
            and "mode-process-open-second" not in keys
            and keys.count(w) == 1
            and i + 1 < len(keys)
            and keys[i + 1] in ("left-dial-gpr", "left-dial-gpo")
            and a["effects"] == {"cursor": "2nd"}
        ):
            optional.add(i)
    req, edges = obligations(y)
    for e in z["issues"]:
        if e["rule"] == "task:scope" and e.get("step") in optional:
            continue
        if e["rule"] == "task:order":
            b = keys[e["step"]]
            # An earlier read never invalidates a later ordered read. Keep checks on all control edges.
            if not acts[plan[e["step"]]]["effects"]:
                lower = max(
                    (keys.index(a) for a, tgt in edges if tgt == b and a in keys),
                    default=-1,
                )
                upper = min(
                    (keys.index(c) for src, c in edges if src == b and c in keys),
                    default=len(keys),
                )
                if b in keys[lower + 1 : upper]:
                    continue
        issues.append(e)
    if "read" in v and all(
        x in keys
        for x in (
            "mode-process-enter-setup",
            "left-dial-2nd",
            "mode-process-open-second",
        )
    ):
        required = [
            "mode-process-enter-setup",
            "left-dial-2nd",
            "mode-process-open-second",
            "left-dial-" + v["read"].lower(),
            "read-" + v["read"].lower() + "-displayed",
        ]
        j = 0
        for idx, w in enumerate(keys):
            if j < len(required) and w == required[j]:
                j += 1
            if w == "mode-process-open-second" and j < 3:
                issues.append(
                    dict(
                        rule="task:navigation",
                        step=idx,
                        reason="Recheck the order of menu navigation and the required selector before entry.",
                    )
                )
                break
        else:
            if j < len(required) and all(w in keys for w in required):
                issues.append(
                    dict(
                        rule="task:navigation",
                        reason="Recheck navigation and the timing of the requested readback.",
                    )
                )
    z["issues"] = issues
    z["planning_goal"] = not issues
    return z
