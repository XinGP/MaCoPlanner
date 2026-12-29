import re
import json
from .evidence import require

K = 8
CAP = 16000
HOLD = 3072
EVIDENCE = 8000


def encode(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def words(s):
    s = s.lower()
    for pat, word in [
        (
            r"\b(?:shut[ -]?down|switch(?:ing)? off|turn(?:ing)? off|power off|stop(?:ping)?)\b",
            "stop",
        ),
        (
            r"\b(?:start(?:[ -]?up|ing)?|switch(?:ing)? on|turn(?:ing)? on|power on)\b",
            "start",
        ),
        (r"\bcheck(?:ing)?\b|\bverification\b", "verify"),
        (r"\binterlocks\b", "interlock"),
    ]:
        s = re.sub(pat, word, s)
    return set(re.findall("[a-z]{2,}|[0-9]+", s)) - set(
        "the an at to of if and for using from with on off be when after then before or in is as by it this that must has are all safe only should during".split()
    )


def feedback_terms(feedback):
    v = feedback.get("violations", []) if feedback else []
    # Prefer the verifier's missing control, not the action it reported as blocked.
    controls = [f for x in v for f in x.get("control_family") or []]
    if not controls:
        controls = [
            k
            for x in v
            for k in re.findall(r"(?:POSE|IND)_([A-Z_0-9]+)", x.get("action") or "")
        ]
    aliases = {
        "ctrl": "control",
        "src": "source",
        "volt": "voltage",
        "dir": "direction",
        "temp": "temperature",
        "mod": "modulation",
        "ld": "laser diode",
        "ind": "indicator",
    }
    return words(
        " ".join(aliases.get(k, k) for k in "_".join(controls).lower().split("_"))
    ) - {
        "set",
        "indicator",
    }


def unrelated(r, terms):
    if r.get("type") != "proc":
        return False
    head = r["sources"][0]["quote"].strip().splitlines()[0].lower()
    if re.search(r"will not|won.t|fails? to|cannot|does not", head) and not terms & {
        "fault",
        "alarm",
        "failure",
        "troubleshoot",
        "reset",
    }:
        return True
    service = words(quote(r)) & {
        "bleeding",
        "troubleshooting",
        "hoses",
        "disassembly",
        "replacing",
        "repair",
        "maintenance",
        "diagnosis",
        "leakage",
        "calibration",
    }
    if service and not terms & service and not intent(r, terms):
        return True
    # Do not suggest a startup procedure during shutdown or the reverse.
    direction = terms & {"start", "stop"}
    op = (
        words(head + " " + r["fields"]["steps"][0]["action"]) & {"start", "stop"}
        if r["fields"]["steps"]
        else set()
    )
    return len(direction) == 1 and bool(op) and not direction & op


def repair_choices(candidates, rows, fb, terms):
    # One direct control reference per reported family, never use a goal or future answer.
    # Keep a repeatable choice on repeated feedback instead of cycling down the list.
    groups = [name for v in fb["violations"] for name in v.get("control_family") or []]
    picked = []
    for name in dict.fromkeys(groups or [None]):
        need = (
            feedback_terms({"violations": [{"control_family": [name]}]})
            if name
            else terms
        )
        options = []
        for k in candidates:
            r = rows[k]
            steps = r.get("fields", {}).get("steps", [])
            text = " ".join(s["action"] for s in steps) or quote(r)
            w = words(text)
            if steps and name and not any(words(z["action"]) & need for z in steps[:2]):
                continue
            hit = w & need
            if not hit or not (
                hit - {"control", "main", "laser", "drive", "diode", "panel", "power"}
                or len(hit) >= 2
            ):
                continue
            if len(steps) > 2 and len(hit) < 2:
                continue
            if w & {
                "cables",
                "cable",
                "rewire",
                "disassemble",
                "replace",
                "repair",
                "troubleshooting",
            } and not terms & w & {
                "cables",
                "cable",
                "rewire",
                "disassemble",
                "replace",
                "repair",
                "troubleshooting",
            }:
                continue
            specific = bool(name and "SET" in name)
            verb = bool(w & {"adjust", "regulate", "set", "select", "change", "turn"})
            # Match the controlled variable itself. Matching a shared device name
            # (e.g. diode) cannot substitute a temperature setting for a current setting.
            quantities = need & {
                "current",
                "voltage",
                "frequency",
                "temperature",
                "pressure",
                "speed",
                "power",
                "level",
                "amplitude",
            }
            if specific and quantities and not quantities <= w:
                continue
            if specific and (
                not w
                & {
                    "adjust",
                    "regulate",
                    "select",
                    "set",
                    "change",
                    "increase",
                    "reduce",
                    "decrease",
                }
                or not steps
            ):
                continue
            options.append(
                (
                    not bool(steps),
                    not verb if specific else False,
                    -len(hit) / max(1, len(w)) ** 0.5,
                    k,
                )
            )
        if options:
            best = min(options)[-1]
            if best not in picked:
                picked.append(best)
        if len(picked) == 2:
            break
    return picked


def quote(r):
    return " ".join(x["quote"] for x in r["sources"]) if "sources" in r else r["text"]


def intent(r, q):
    if r.get("type") != "proc":
        return False
    head = r["sources"][0]["quote"].strip().splitlines()[0]
    act = " ".join(s["action"] for s in r["fields"]["steps"])
    keys = q & {
        "start",
        "restart",
        "reset",
        "stop",
        "enable",
        "disable",
        "verify",
        "load",
        "unload",
        "open",
        "close",
        "preheat",
        "stabilization",
        "acknowledge",
    }
    return bool(keys & words(head)) or (
        len(r["fields"]["steps"]) == 1 and bool(keys & words(act))
    )


def pack(template, order, rows, count, *, initial=False, holdback=HOLD):
    budget = CAP if template["verification_feedback"] else CAP - holdback
    items = []
    skipped = []
    cuts = []

    def sizes():
        return count(encode(dict(template, evidence=items))), count(
            encode(items)
        ) - count("[]")

    def fits():
        a, b = sizes()
        return a <= budget and b <= EVIDENCE

    require(fits(), "common fields exceed budget")
    for k in order:
        if len(items) >= K:
            break
        r = rows[k]
        item = {"id": k, "text": r["text"]}
        items.append(item)
        if fits():
            continue
        items.pop()
        if initial:
            lo, hi = 0, len(r["text"])
            items.append(item)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                item["text"] = r["text"][:mid]
                if fits():
                    lo = mid
                else:
                    hi = mid - 1
            if lo:
                item["text"] = r["text"][:lo]
                cuts.append(k)
            else:
                items.pop()
            break
        skipped.append(k)
    require(fits(), "input budget exceeded")
    total, part = sizes()
    return dict(
        prompt=encode(dict(template, evidence=items)),
        ids=[t["id"] for t in items],
        skipped=skipped,
        partial=cuts,
        input_tokens=total,
        evidence_tokens=part,
        cap=budget,
    )


def prepare(selection, bank, template, count):
    rows = {**bank, **{r["id"]: r for r in selection["ranked"]}}
    order = [x["id"] for x in selection["ranked"]]
    fb = template["verification_feedback"]
    if fb:
        focus = feedback_terms(fb) or words(template["task_instruction"])
        candidates = [
            k
            for k in rows
            if k not in order
            and words(quote(rows[k])) & focus
            and not unrelated(rows[k], words(template["task_instruction"]))
        ]
        supp = (
            repair_choices(candidates, rows, fb, words(template["task_instruction"]))
            if feedback_terms(fb)
            else sorted(
                candidates,
                key=lambda k: (
                    -len(words(quote(rows[k])) & focus),
                    -len(words(quote(rows[k])) & words(template["task_instruction"])),
                    k,
                ),
            )[:2]
        )
        order = order[:1] + supp + order[1:]
    result = pack(template, order, rows, count, initial=not fb)
    require(result["ids"] or not order, "no passage fits in prompt")
    return result
