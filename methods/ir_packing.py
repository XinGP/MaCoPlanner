"""V6 candidate evidence policy. Operates on frozen V5 candidates. No generation or action dispatch."""

import json
import re
from . import ranking as v5
from benchmark.passages.evidence import require

VERSION = "E03-MAIN-T050"
KINDS = ("proc", "safe", "rel", "param")
K = v5.K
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
    ) - {"set", "indicator"}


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


def adjacent(a, b):
    return any(
        x["manual_sha256"] == y["manual_sha256"]
        and x["page"] == y["page"]
        and min(abs(x["start"] - y["end"]), abs(y["start"] - x["end"])) <= 2
        for x in a["sources"]
        for y in b["sources"]
    )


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


def gate(row, score, state, gated):
    # V5 is the sole authority on eligibility, prohibitions, missing conditions and thresholds.
    selected, a = v5.rank([dict(row, retrieval_score=score)], [], state, gated=gated)
    return (selected[0] if selected else None), a[0]


def candidate_pool(book, selection, state, vectors):
    arm = selection["arm"]
    gated = arm == "E"
    require(arm in ("D", "E"), "typed pool only")
    q = selection["queries"]
    terms = words(q["all"])
    original = selection["gate_decisions"]
    require(len({x["id"] for x in original}) == len(original) > 0, "bad saved scores")
    rows = {}
    audit = {}
    anchors = []

    def add(k, sc, route, seed=None, sim=None):
        r = book[k]
        v, g = gate(r, sc, state, gated)
        audit[k] = dict(
            g,
            routes=route,
            score_origin="v5_merged_cosine" if not seed else "one_hop_bottleneck",
            anchor=seed,
            document_cosine=sim,
            query_cosine=None if seed else sc,
        )
        if v is not None:
            rows[k] = v
        if not seed and intent(r, terms) and not unrelated(r, terms):
            anchors.append(k)
        return g

    for a in original:
        g = add(a["id"], a["cosine"], a["routes"])
        require(
            all(g[f] == a[f] for f in ("score", "cutoff", "mode", "checks", "type"))
            and (g["decision"] == "SELECTED")
            == (a["decision"] in ("TOP_K", "SELECTED")),
            "V5 eligibility mismatch",
        )
    missing = [t for t in KINDS if not q.get(t)]
    # Preserve all observed scores. Missing routes are separate one-hop channels, never fake query cosines.
    seeds = sorted(anchors, key=lambda k: (-audit[k]["cosine"], k))[:K]
    if not seeds:
        seeds = sorted(
            list(audit),
            key=lambda k: (-audit[k]["cosine"], k),
        )[:K]
    for typ in missing:
        extra = []
        reserve = []
        for k, r in book.items():
            if k in audit or r["type"] != typ or not seeds:
                continue
            common = terms & words(quote(r))
            links = [h for h in seeds if adjacent(r, book[h])]

            score, sim, seed = max(
                (
                    min(audit[h]["cosine"], float(vectors[k] @ vectors[h])),
                    float(vectors[k] @ vectors[h]),
                    h,
                )
                for h in (links or seeds)
            )
            (extra if common or links else reserve).append(
                (not bool(links), -score, k, seed, sim)
            )
        if not extra and not any(g["type"] == typ for g in audit.values()):
            extra = sorted(reserve)[:1]
        for _, neg, k, seed, sim in sorted(extra)[:40]:
            add(k, -neg, ["missing_" + typ], seed, sim)
    anchors = [k for k in anchors if k in rows]
    for k, r in rows.items():
        g = audit[k]
        linked = [a for a in anchors if a != k and adjacent(r, book[a])]
        g.update(
            off_intent=unrelated(r, terms),
            heading_match=intent(r, terms) and not unrelated(r, terms),
            overlap=sorted(terms & words(quote(r))),
            linked=linked,
            prerequisite=bool(
                linked
                and r["type"] in ("rel", "safe")
                and re.search(
                    r"\b(must|requires?|necessary|before|only if|unless|prerequisite)\b",
                    quote(r),
                    re.I,
                )
            ),
        )
        if g["anchor"]:
            g["path_strength"] = g.pop("cosine")
        if g["decision"] == "SELECTED":
            g["decision"] = "ELIGIBLE"
    for g in audit.values():
        if g["anchor"] and "cosine" in g:
            g["path_strength"] = g.pop("cosine")
    return rows, audit, missing


def prioritized(rows, audit, original, feedback, prior, terms, gated):
    # Pin original safety entries on both typed arms. Preserve all scoped prohibitions in E.
    protect = [r["id"] for r in original if r["type"] == "safe"]
    protect += sorted(
        k for k in rows if gated and audit[k]["mode"] == "PROHIBITION_ONLY"
    )
    protect = list(dict.fromkeys(protect))
    require(set(protect) <= rows.keys() and len(protect) <= K, "unpackable safety set")

    def key(k):
        g = audit[k]
        r = rows[k]
        n = len(r["fields"].get("steps", []))
        return (
            g["off_intent"],
            -int(g["heading_match"] and n > 1),
            -int(g["prerequisite"]),
            -int(g["heading_match"]),
            -len(g["overlap"]),
            -g["score"],
            k,
        )

    order = sorted(rows, key=key)

    # Strict-subset fragments from the same manual cannot displace the longer complete relation.
    def fragment(k):
        x = rows[k]
        if x["type"] != "rel" or len(x["sources"]) != 1:
            return False
        a = x["sources"][0]
        return any(
            y["type"] == "rel"
            and len(y["sources"]) == 1
            and a["manual_sha256"] == b["manual_sha256"]
            and a["page"] == b["page"]
            and a["start"] == b["start"]
            and a["end"] < b["end"]
            for y in rows.values()
            for b in y["sources"][:1]
        )

    order.sort(key=fragment)
    core = [k for k in order if audit[k]["heading_match"]][:1] + [
        k for k in order if audit[k]["prerequisite"] and not fragment(k)
    ][:1]
    core = list(
        dict.fromkeys(
            core
            + [h for k in core if audit[k]["prerequisite"] for h in audit[k]["linked"]][
                :1
            ]
        )
    )
    focus = feedback_terms(feedback)
    fresh = [
        k
        for k in order
        if k not in core + protect
        and not audit[k]["off_intent"]
        and not fragment(k)
        and (not gated or audit[k]["mode"] != "PROHIBITION_ONLY")
    ]
    repair = []
    if feedback:
        matched = repair_choices(fresh, rows, feedback, terms)
        repair = (
            matched
            if focus
            else [
                k
                for k in fresh
                if k not in prior
                and (
                    audit[k]["linked"]
                    or (
                        audit[k]["overlap"]
                        and rows[k]["type"] == "proc"
                        and len(rows[k]["fields"]["steps"]) <= 2
                    )
                )
            ]
        )[:2]
    chosen = list(dict.fromkeys(protect + core + repair))
    types = {rows[k]["type"] for k in chosen}
    for typ in KINDS:
        if typ in types:
            continue
        matches = [
            k
            for k in order
            if not audit[k]["off_intent"]
            and rows[k]["type"] == typ
            and (audit[k]["overlap"] or audit[k]["linked"])
            and not fragment(k)
        ]
        if matches:
            chosen.append(matches[0])
    return list(dict.fromkeys(chosen + order)), protect, core, repair


def render(r):
    item = {"id": r["id"], "text": r["text"]}
    if "evidence_gate" in r:
        g = r["evidence_gate"]
        require(g["action_authorization"] is False, "gate authorization")
        item["evidence_gate"] = g
        if g["usage"] == "scoped_prohibition_only":
            del item["text"]
        # One document hash per entry instead of per span. Preserve all IDs, pages and offsets.
        ss = r["sources"]
        hashes = {x["manual_sha256"] for x in ss}
        require(len(hashes) == 1, "mixed manuals")
        item.update(
            manual_sha256=ss[0]["manual_sha256"],
            source_spans=[
                {f: x[f] for f in ("id", "page", "start", "end")} for x in ss
            ],
        )
    return item


def pack(template, order, rows, pinned, count, *, raw=False, holdback=HOLD):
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
        if not raw and len(items) >= K:
            break
        r = rows[k]
        item = render(r)
        items.append(item)
        if fits():
            continue
        items.pop()
        require(k not in pinned, "mandatory safety evidence exceeds budget")
        if raw:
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
    require(
        set(pinned) <= {t["id"] for t in items} and fits(), "lost mandatory evidence"
    )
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


class Session:
    """One task/arm. Inputs are signed rows and the original selection, never a goal or plan label."""

    def __init__(self, selection, bank, state, vectors, count, *, holdback):
        require(holdback in (0, HOLD), "unsupported holdback")
        self.holdback = holdback
        self.arm = a = selection["arm"]
        self.initial = selection["ranked"]
        self.count = count
        self.history = set()
        self.first = None
        self.state = state
        self.queries = selection["queries"]
        self.audit = {}
        self.missing = []
        if a in ("D", "E"):
            self.rows, self.audit, self.missing = candidate_pool(
                bank, selection, state, vectors
            )
        else:
            self.rows = {r["id"]: r for r in self.initial}
            if a != "A":
                for k, r in bank.items():
                    self.rows.setdefault(k, r)
            require(a in ("A", "B", "C_auto"), "arm")

    def build(self, template):
        fb = template["verification_feedback"]
        a = self.arm
        require(
            template["initial_state"] == self.state
            and template["task_instruction"] == self.queries["all"],
            "state or task changed",
        )
        pins = []
        core = []
        supp = []
        if a in ("D", "E"):
            order, pins, core, supp = prioritized(
                self.rows,
                self.audit,
                self.initial,
                fb,
                self.history,
                words(self.queries["all"]),
                gated=a == "E",
            )
            # RC3 retains the heading and prerequisite when the linked third
            # record would overflow a full eight-record safety selection.
            protected = list(dict.fromkeys(pins + core[:2]))
            if (
                len(core) == 3
                and K == len(protected) == 8
                and len(set(pins + core)) == 9
                and order[:K] == protected
                and self.audit[core[0]]["heading_match"]
                and self.audit[core[1]]["prerequisite"]
                and core[2] in self.audit[core[1]]["linked"]
            ):
                core = core[:2]
        else:
            order = [x["id"] for x in self.initial]
            if a != "A" and fb:
                focus = feedback_terms(fb) or words(template["task_instruction"])
                candidates = [
                    k
                    for k in self.rows
                    if k not in order
                    and words(quote(self.rows[k])) & focus
                    and not unrelated(self.rows[k], words(template["task_instruction"]))
                ]
                supp = (
                    repair_choices(
                        candidates, self.rows, fb, words(template["task_instruction"])
                    )
                    if feedback_terms(fb)
                    else sorted(
                        candidates,
                        key=lambda k: (
                            -len(words(quote(self.rows[k])) & focus),
                            -len(
                                words(quote(self.rows[k]))
                                & words(template["task_instruction"])
                            ),
                            k,
                        ),
                    )[:2]
                )
                # Keep manual and unified retrieval separate. No alignment with reference answers.
                order = order[:1] + supp + order[1:]
        rows = self.rows
        if a == "A" and fb:
            require(self.first is not None, "no initial evidence")
            rows = {e["id"]: e for e in self.first}
            order = list(rows)
        out = pack(
            template,
            order,
            rows,
            pins,
            self.count,
            raw=a == "A" or (a == "B" and not fb),
            holdback=self.holdback,
        )
        if not fb:
            self.first = json.loads(out["prompt"])["evidence"]
        if a == "E":
            require(
                all(
                    self.audit[k]["decision"] == "ELIGIBLE"
                    and self.rows[k]["evidence_gate"]["action_authorization"] is False
                    for k in out["ids"]
                ),
                "unsafe evidence",
            )
        if a in ("D", "E"):
            require(set(core) <= set(out["ids"]), "core evidence budget exceeded")
        keys = out["ids"]
        require(keys or not order, "nonempty candidate pool but no whole evidence fits")
        out.update(
            pinned=pins,
            core=core,
            supplement_candidates=supp,
            supplement_sent=[k for k in supp if k in keys],
            new_ids=[k for k in keys if k not in self.history],
            feedback_terms=sorted(feedback_terms(fb)),
            version=VERSION,
        )
        self.history.update(keys)
        return out


def prepare_evidence(selection, bank, task, vectors, count, *, holdback):
    """Use one unchanged shared decomposition and the existing V5 scorer's ranked rows and audit.
    Returns an input-only session. No API submission, verifier mutation, or grant of permission.
    """
    require(
        task["instruction"] == selection["queries"]["all"], "query identity mismatch"
    )
    require(
        all(
            r["id"] in bank and bank[r["id"]]["text"] == r["text"]
            for r in selection["ranked"]
        )
        or selection["arm"] == "A",
        "corpus mismatch",
    )
    return Session(
        selection, bank, task["initial_state"], vectors, count, holdback=holdback
    )
