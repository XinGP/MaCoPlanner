"""MaCoPlanner. Keep the frozen device trace; ignore only admissible preparations in task matching."""

from collections import Counter

if __package__:
    from .devices import sim
else:
    from devices import sim
T = sim.TASKS
A = sim.OPS
G = sim.GOALS


def tokens(k, seq):
    return [sim.RAW[T[k]["device"]].get(x, x) for x in seq or []]


def raw(k, seq):
    return [A[T[k]["device"]][x]["raw"] for x in tokens(k, seq)]


def optional(k, seq, readings=None):
    t = T[k]
    d = t["device"]
    st = t["initial_state"]
    out = set()
    if d == "generator" or not seq:
        return out
    required = {x for b in G[k]["branches"] for g in b for x in g}
    if d == "laser":
        f = "LD_CURRENT_SET=0_mA"
        if (
            st.get("LD_CURRENT_mA") != 0
            or f in required
            or seq.count(f) != 1
            or not any(x.startswith("DIODE_CURRENT_OFF=") for x in required)
        ):
            return out
        i = seq.index(f)
        if not any(x.startswith("DIODE_CURRENT_OFF=") for x in seq[i + 1 :]) or any(
            x.startswith(("LD_CURRENT_SET=", "DIODE_CURRENT_OFF=")) for x in seq[:i]
        ):
            return out
        choices = {f: ("LD_CURRENT_mA", 0)}
    elif d in ("engine", "vfd"):
        if (
            st.get("POWER") != "OFF"
            or st.get("MOTOR", st.get("ENGINE")) != "STOPPED"
            or not required.intersection(("START", "VFD_RUN"))
        ):
            return out
        choices = {
            "SPEED=" + st["SPEED"]: ("SPEED", st["SPEED"]),
            ("SOURCE=" if d == "vfd" else "CTRL_SRC=") + st["CTRL_SRC"]: (
                "CTRL_SRC",
                st["CTRL_SRC"],
            ),
        }
    else:
        return out
    for tok, (field, expected) in choices.items():
        if tok in required or seq.count(tok) != 1:
            continue
        i = seq.index(tok)
        if d != "laser" and (
            any(
                x in ("START", "VFD_RUN", "PANEL_OFF", "STOP", "VFD_STOP")
                or x.partition("=")[0] == tok.partition("=")[0]
                for x in seq[:i]
            )
            or not any(x in ("START", "VFD_RUN") for x in seq[i + 1 :])
        ):
            continue
        if readings and any(
            a.get(field) not in (None, expected)
            for j, a in readings.items()
            if int(j) <= i + 1
        ):
            continue
        p = sim.evaluate(k, seq[: i + 1], readings=readings)
        if not p["conflict"] and p["final"].get(field) == expected:
            out.add(i)
    if out:
        a = sim.evaluate(k, seq, readings=readings)
        b = sim.evaluate(
            k,
            [x for i, x in enumerate(seq) if i not in out],
            readings=shift(readings, out),
        )
        if a["final"] != b["final"] or any(
            (a["conflict"] or {}).get(v) != (b["conflict"] or {}).get(v)
            for v in ("rule", "action")
        ):
            return set()
    return out


def shift(readings, drop):
    if not readings:
        return None
    return {
        int(j) - sum(i < int(j) - 1 for i in drop): v
        for j, v in readings.items()
        if int(j) - 1 not in drop
    }


def evaluate(k, p, readings=None):
    r = sim.evaluate(k, p, readings=readings)
    if r["goal"] or not p or (r["conflict"] or {}).get("rule") == "scope":
        return r
    seq = tokens(k, p)
    drop = optional(k, seq, readings)
    if drop:
        q = sim.evaluate(
            k,
            [x for i, x in enumerate(seq) if i not in drop],
            readings=shift(readings, drop),
        )
        if q["goal"]:
            r = dict(r, goal=True, joint=not r["conflict"])
    return r


# Only task-alignment skips admissible preparation indices. Keep original positions and messages.


def screened(k, plan, res, skip):
    t = T[k]
    d = t["device"]
    g = sim.GOALS[k]
    reg = A[d]
    seq = [sim.RAW[d][a] for a in plan]
    n = len(plan)
    issues = []

    # Partial-order diagnosis. Target values and reference paths are never put in the messages.
    def diagnose(branch):
        groups = [Counter(b) for b in branch]
        phase = 0
        bad = []
        matches = 0
        for i, x in enumerate(seq):
            if i in skip:
                continue
            if phase < len(groups) and groups[phase][x]:
                groups[phase][x] -= 1
                matches += 1
                if not +groups[phase]:
                    phase += 1
            elif reg[x]["kind"] == "control":
                bad.append((i, x))
        missing = [x for grp in groups for x in grp.elements()]
        return (len(missing) + len(bad), -matches), bad, missing

    def add(name, i, detail, fields=()):
        issues.append(
            dict(
                rule=name,
                step=i,
                position="before_action" if i < n else "terminal",
                action=plan[i] if i < n else None,
                reason=detail,
                control_family=sorted(set(fields)),
            )
        )

    er = res["conflict"]
    if er:
        add(
            er["rule"],
            max(0, er["step"] - 1),
            "Device constraint violated. Check the pre-action state, prerequisites and timing for this operation.",
            [seq[er["step"] - 1].split("=")[0]],
        )
    if not res["goal"]:
        _, bad, missing = min((diagnose(b) for b in g["branches"]), key=lambda z: z[0])
        if missing:
            item = missing[0]
            hits = [i for i, x in enumerate(seq) if x == item]
            later = [i for i, x in bad if x not in missing]
            i = hits[-1] if hits else min(later, default=n)
            if hits:
                code, detail = (
                    "ordering",
                    "Check timing or repetition. A requested operation must occur after its prerequisites.",
                )
            elif reg[item]["kind"] == "verify":
                code, detail = (
                    "missing_check",
                    "A required verification is missing. Check its subject and timing against the instruction and evidence.",
                )
            else:
                code, detail = (
                    "missing_operation",
                    "A requested operation is absent. Recheck the instruction and its prerequisites.",
                )
            add("plan:" + code, i, detail, [item.partition("=")[0]] if hits else [])
        for i, x in bad:
            if x not in missing:
                add(
                    "plan:conflicting_control",
                    i,
                    "Unrequested or conflicting control. Check this operation against the task scope.",
                    [x.partition("=")[0]],
                )
                break
        if not bad and not missing:
            add(
                "plan:terminal_setting",
                n,
                "Review final verification timing, state at start and requested parameter settings against the task.",
            )
    return dict(candidate_plan=plan, violations=issues)


def feedback(k, p, r):
    return screened(k, raw(k, p), r, optional(k, tokens(k, p)))
