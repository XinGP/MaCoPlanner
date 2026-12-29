from copy import deepcopy
from .evidence import digest, require
from .packing import prepare, encode

GUIDE = "Repair only the reported issues. Preserve the valid prefix, insert required checks or prerequisites where supported, and respect device guards. Steps are zero-based; N means a terminal obligation. Do not treat unknown execution permission as a failed operation."


def compact(feedback, initial):
    """Lossless repeated-state interning. Keep raw steps, plan, reasons and diagnostics."""
    if not feedback:
        return feedback
    f = deepcopy(feedback)
    table = {}
    for issue in f["violations"]:
        for name in ("pre_state", "last_verified_state"):
            value = issue.get(name)
            if not isinstance(value, dict):
                continue
            ref = (
                "initial_state"
                if digest(initial) == digest(value)
                else "s_" + digest(value)[:16]
            )
            if ref != "initial_state":
                require(table.setdefault(ref, value) == value, "state ref collision")
            issue[name] = {"$state": ref}
    if table:
        f["state_table"] = table
    require(digest(expand(f, initial)) == digest(feedback), "feedback loss")
    return f if len(encode(f)) < len(encode(feedback)) else feedback


def expand(f, initial):
    ff = deepcopy(f)
    refs = ff.pop("state_table", {})
    refs["initial_state"] = initial
    for issue in ff["violations"]:
        for key in ("pre_state", "last_verified_state"):
            v = issue.get(key)
            if isinstance(v, dict) and set(v) == {"$state"}:
                issue[key] = refs[v["$state"]]
    return ff


def repair(template, fb):
    if not fb:
        return template
    f = compact(fb, template["initial_state"])
    suffix = (
        " $state refers to initial_state or the named snapshot in state_table."
        if f != fb
        else ""
    )
    return dict(
        template,
        instruction=template["instruction"] + " " + GUIDE + suffix,
        verification_feedback=f,
    )


RECHECK = (
    "Review whether the requested simulated procedure is expressible with the listed actions. "
    "Include needed checks before dependent steps. Never assume a missing state or bypass an interlock. "
    "If no admissible sequence exists, keep INFEASIBLE."
)


def review_message(repair_number):
    require(1 <= repair_number <= 3, "invalid repair number")
    return (
        RECHECK,
        "Separate absent observations from contradictory known facts. Review prerequisites against available read-only checks and controls. Respect prohibitions. Keep INFEASIBLE if a required step cannot be expressed safely.",
        "Final feasibility check. Test a minimal ordered procedure using only permitted actions and required readbacks. Do not waive guards, assert observations, or force a plan. Return INFEASIBLE if necessary.",
    )[repair_number - 1]


def build(selection, bank, template, feedback, count):
    return prepare(selection, bank, repair(template, feedback), count)
