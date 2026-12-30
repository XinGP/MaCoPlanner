from math import isfinite
from benchmark.passages.evidence import require


def applicability_decision(item, state):
    """Keep logical uncertainty separate from a known mismatch and from authorization."""
    predicates = item.get("predicates", [])
    if not predicates:
        return {
            "status": "Applicable",
            "score": 1.0,
            "hard_mismatch": False,
            "hard_unknown": False,
            "checks": [],
        }
    checks = []
    for p in predicates:
        require(
            set(p) == {"field", "expected", "hard"} and type(p["hard"]) is bool,
            "bad evidence predicate",
        )
        actual = state.get(p["field"])
        if actual is None or type(actual) is not type(p["expected"]):
            status = "Unknown"
        else:
            status = "Applicable" if actual == p["expected"] else "Inapplicable"
        checks.append({**p, "actual": actual, "status": status})
    hard_mismatch = any(p["hard"] and p["status"] == "Inapplicable" for p in checks)
    hard_unknown = any(p["hard"] and p["status"] == "Unknown" for p in checks)
    states = {p["status"] for p in checks}
    status = (
        "Inapplicable"
        if hard_mismatch
        else "Unknown"
        if hard_unknown
        else "Inapplicable"
        if "Inapplicable" in states
        else "Unknown"
        if "Unknown" in states
        else "Applicable"
    )
    return {
        "status": status,
        "score": sum(p["status"] == "Applicable" for p in checks) / len(checks),
        "hard_mismatch": hard_mismatch,
        "hard_unknown": hard_unknown,
        "checks": checks,
    }


def prohibition(row):
    fields = row.get("fields", {})
    return row.get("type") == "safe" and all(
        isinstance(fields.get(key), str) and fields[key].strip()
        for key in ("trigger", "forbidden")
    )


ALPHA = 0.70
TAU = 0.5
K = 8


def condition(row, state):
    a = applicability_decision(row, state)
    checks = []
    for p in a["checks"]:
        key = p["field"]
        status = {"Applicable": "MATCH", "Inapplicable": "MISMATCH"}.get(p["status"])
        if status is None:
            status = (
                "MISSING_FIELD"
                if key not in state
                else "NO_VALUE"
                if state[key] is None
                else "TYPE_CONFLICT"
            )
        checks.append({**p, "status": status})
    missing = [p for p in checks if p["status"] not in ("MATCH", "MISMATCH")]
    mode = (
        "EXCLUDE"
        if any(p["status"] == "MISMATCH" for p in checks)
        else "CONDITIONAL"
        if missing
        else "APPLICABLE"
    )
    if row.get("retain_prohibition"):
        require(prohibition(row), "malformed prohibition")
        if mode == "EXCLUDE":
            mode = "PROHIBITION_ONLY"
    return mode, checks


def rank(typed, unified, state, *, gated, alpha=ALPHA, tau=TAU):
    """Deduplicate by ID, add the unified top eight as a cross-type fallback.
    An unobserved predicate contributes neither a positive match nor negative evidence.
    The missing weight is not transferred to authorization or to a positive score.
    """
    require(0 < alpha <= 1 and 0 <= tau <= 1 and len(unified) <= K, "ranking bounds")
    pool = {}
    branches = {}
    for route, rows in [("typed", typed), ("unified", unified)]:
        for x in rows:
            k = x["id"]
            sim = x["retrieval_score"]
            require(isfinite(sim) and -1.001 <= sim <= 1.001, "not a cosine")
            branches.setdefault(k, []).append(route)
            if k in pool:
                for key in ("text", "type", "predicates", "source"):
                    require(
                        x.get(key) == pool[k].get(key), "evidence identity mismatch"
                    )
            if k not in pool or sim > pool[k]["retrieval_score"]:
                pool[k] = x
    eligible = []
    audit = {}
    for k, row in pool.items():
        cosine = row["retrieval_score"]
        mode, checks = condition(row, state)
        known = [c for c in checks if c["status"] in ("MATCH", "MISMATCH")]
        weight = len(known) / max(1, len(checks)) if checks else 1
        matched = (
            sum(c["status"] == "MATCH" for c in known) / len(known)
            if known
            else int(not checks)
        )
        score = (
            cosine
            if not gated or weight == 0
            else (alpha * cosine + (1 - alpha) * weight * matched)
            / (alpha + (1 - alpha) * weight)
        )
        cutoff = round(tau / alpha, 12) if not known and checks else tau
        blocked = gated and mode == "EXCLUDE"
        protected = gated and mode == "PROHIBITION_ONLY"
        decision = (
            "INAPPLICABLE"
            if blocked
            else "BELOW_THRESHOLD"
            if gated and not protected and score < cutoff
            else "ELIGIBLE"
        )
        audit[k] = dict(
            id=k,
            type=row["type"],
            routes=branches[k],
            cosine=cosine,
            score=score,
            cutoff=cutoff if gated else None,
            mode=mode,
            checks=checks,
            decision=decision,
        )
        if decision != "ELIGIBLE":
            continue
        item = {**row, "retrieval_score": score}
        if gated:
            gate = dict(
                version="V5",
                status=mode,
                usage={
                    "APPLICABLE": "planning_evidence",
                    "CONDITIONAL": "conditional_context_only",
                    "PROHIBITION_ONLY": "scoped_prohibition_only",
                }[mode],
                action_authorization=False,
            )
            if mode != "APPLICABLE":
                gate["applicability_checks"] = checks
            if protected:
                gate["prohibition"] = {
                    f: row["fields"][f] for f in ("trigger", "forbidden")
                }
            item["evidence_gate"] = gate
        eligible.append(item)
    eligible.sort(
        key=lambda x: (
            gated and audit[x["id"]]["mode"] != "PROHIBITION_ONLY",
            -x["retrieval_score"],
            x["id"],
        )
    )
    # A single source can support multiple obligations. Deprioritize repeats, never
    # collapse distinct prohibitions or treat a matching source as equal semantics.
    used = set()
    primary = []
    repeat = []
    for row in eligible:
        spans = row["source"].get("spans", [row["source"]])
        sig = tuple(
            sorted((p["manual_sha256"], p["page"], p["start"], p["end"]) for p in spans)
        )
        (repeat if sig in used and row["type"] != "safe" else primary).append(row)
        used.add(sig)
    ordered = primary + repeat
    # Reserve one slot per available type on both typed arms. Preserve prohibitions first.
    priority = [
        x for x in ordered if gated and audit[x["id"]]["mode"] == "PROHIBITION_ONLY"
    ]
    require(len(priority) <= K, "too many scoped prohibitions for budget")
    for kind in ("proc", "safe", "param", "rel"):
        if any(x["type"] == kind for x in priority):
            continue
        first = next((x for x in ordered if x["type"] == kind), None)
        if first:
            priority.append(first)
    ids = list(dict.fromkeys(x["id"] for x in priority + ordered))[:K]
    selected = [x for x in ordered if x["id"] in ids]
    for x in ordered:
        k = x["id"]
        audit[k]["decision"] = "SELECTED" if k in ids else "TOP_K"
    return selected, list(audit.values())
