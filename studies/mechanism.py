"""Trace all first-flag operations. No caller or changes to the frozen criterion."""

from shared import rc, cohort, tr, Counter
import numpy as np
from scipy.stats import ttest_ind


def positions(p):
    c = Counter()
    out = {}
    for i, a in enumerate(p):
        if a.startswith("@"):
            continue
        c[a] += 1
        out[a, c[a]] = i
    return out


def structure(k, p0):
    b = rc.G[k]["branches"]
    reg = rc.A[rc.T[k]["device"]]
    r = rc.evaluate(k, p0)
    g = cohort(k)
    c = r["conflict"] or {}
    counts = [Counter(a for group in branch for a in group) for branch in b]
    mandatory = counts[0]
    for x in counts[1:]:
        mandatory = mandatory & x
    foc = c.get("action")
    out = dict(
        group=g,
        reg=reg,
        minimum=mandatory,
        action=foc,
        rule=c.get("rule"),
        initial=p0,
        branches=b,
    )
    if foc is not None:
        i = c["step"] - 1
        occ = p0[: i + 1].count(foc)
        assert p0[i] == foc
        prec = []
        for branch in b:
            n = 0
            before = Counter()
            for group in branch:
                n += group.count(foc)
                if n >= occ:
                    prec.append(before)
                    break
                before.update(group)
        out.update(index=i, occ=occ, prec=prec, oldpos=positions(p0))
    return out


def changes(k, p, prev, o):
    a = o["action"]
    r = rc.evaluate(k, p) if p else {}
    c = r.get("conflict") or {}
    out = dict(
        nonempty=bool(p),
        empty=not p,
        joint=bool(r.get("joint")),
        goal=bool(r.get("goal")),
        flag=bool(c),
        flaggoal=bool(c and r["goal"]),
        miss_clear=bool(p and not r["goal"] and not c),
        missflag=bool(c and not r["goal"]),
        rule=c.get("rule"),
        action=c.get("action"),
        step=c.get("step"),
    )
    u = Counter(p)
    v = Counter(prev)
    lost = (
        [s for s, n in o["minimum"].items() if v[s] >= n and u[s] < n]
        if p and prev
        else []
    )
    out.update(lost=lost, anylost=bool(lost))
    if not a:
        return out
    j = o["occ"]
    i0 = o["index"]
    p0 = o["initial"]
    qpos = positions(p)
    i = qpos.get((a, j))
    out.update(
        rep=bool(c and c["rule"] == o["rule"]),
        other=bool(c and c["rule"] != o["rule"]),
        present=a in p,
        occ_present=i is not None,
        retained=bool(p and u[a] >= max(o["minimum"][a], j)),
        short=bool(p and u[a] < max(o["minimum"][a], j)),
        n=u[a],
        reordered=False,
        inserted=False,
        advanced=False,
        probe=False,
        through=False,
    )
    if i is None:
        return out
    crossing = [
        x for x, h in o["oldpos"].items() if x in qpos and (h < i0) != (qpos[x] < i)
    ]
    early0 = Counter(p0[:i0])
    early = Counter(p[:i])
    init = Counter(p0)
    diff = {
        t
        for prior in o["prec"]
        for t, m in prior.items()
        if early0[t] < m and early[t] > early0[t]
    }
    inserted = sorted(t for t in diff if u[t] > init[t])
    advanced = sorted(diff - set(inserted))
    through = not c or c["step"] > i + 1
    proof = []
    if through and diff and o["group"] == "needed":
        # Full prefix through the focal token. A match must be on its last element.
        for idx, t in enumerate(p[:i]):
            if t not in diff:
                continue
            cut = p[:idx] + p[idx + 1 : i + 1]
            g = rc.evaluate(k, cut)["conflict"] or {}
            if (
                g.get("rule") == o["rule"]
                and g.get("action") == a
                and g.get("step") == len(cut)
            ):
                proof.append((idx + 1, t))
    out.update(
        focal_step=i + 1,
        reordered=bool(crossing),
        crossed=crossing,
        inserted=bool(inserted),
        advanced=bool(advanced),
        entered=inserted,
        advanced_ids=advanced,
        through=through,
        probe=bool(proof),
        proof=proof,
    )
    return out


def trace(k, tag, z):
    ps = z["plans"]
    o = structure(k, ps[0])
    a = o["action"]
    h = [changes(k, p, ps[i - 1], o) for i, p in enumerate(ps) if i]
    f = h[0]
    e = h[-1]
    assert z["score"] == [e["goal"], e["joint"], e["flag"], e["nonempty"]]
    last_sufficient = False
    later_short = False
    for s in h:
        if last_sufficient and s.get("short"):
            later_short = True
        if s.get("retained"):
            last_sufficient = True
    z = dict(
        k=k,
        tag=tag,
        group=o["group"],
        level=rc.T[k]["level"],
        device=rc.T[k]["device"],
        focal=a,
        init_rule=o["rule"],
        kind=o["reg"][a]["kind"] if a else None,
        occ=o.get("occ"),
        required=o["minimum"][a] if a else None,
        initial_count=ps[0].count(a) if a else None,
        initial_index=o.get("index"),
        nrep=len(h),
        history=h,
    )
    for name, s in [("first", f), ("last", e)]:
        for t, v in s.items():
            if isinstance(v, bool):
                z[name + "_" + t] = int(v)
    for t in (
        "inserted",
        "advanced",
        "reordered",
        "through",
        "probe",
        "short",
        "anylost",
        "rep",
        "other",
    ):
        z["ever_" + t] = int(any(i.get(t) for i in h))
    z.update(
        later_short=int(later_short),
        lost_after_first=int(any(i["anylost"] for i in h[1:])),
        last_after_first_short=int(bool(f.get("retained") and e.get("short"))),
    )
    return z


def ex(v):
    m = Counter({0: 1})
    for x in v:
        if x == 0:
            continue
        t = Counter()
        for d, n in m.items():
            t[d + int(x)] += n
            t[d - int(x)] += n
        m = t
    return sum(n for d, n in m.items() if abs(d) >= abs(sum(v))) / sum(m.values())


def holm(d):
    best = 0.0
    for i, f in enumerate(sorted(d, key=lambda k: d[k]["p"])):
        best = min(1.0, max(best, d[f]["p"] * (len(d) - i)))
        d[f]["adj"] = best
    return d


def boot(v, seed):
    rng = np.random.default_rng(seed)
    return rng.choice(np.array(v, dtype=float) / 3, (30000, len(v))).mean(1) * 100


def ci(z):
    return list(np.percentile(z, [2.5, 97.5]))


def compare(w, klist, field, seed=12292026):
    u = []
    v = []
    for k in klist:
        co = lambda a: sum(w[k][f"r{run}_{a}"][field] for run in range(1, 4))
        u.append(co("task_binary"))
        v.append(co("diag"))
    d = [b - a for a, b in zip(u, v)]
    b = boot(d, seed)
    return (
        dict(
            tasks=len(klist),
            cases=3 * len(klist),
            binary=sum(u),
            dual=sum(v),
            delta=sum(d) / len(d) / 3 * 100,
            p=ex(d),
            ci=ci(b),
            task_wins=sum(x > 0 for x in d),
            task_losses=sum(x < 0 for x in d),
            task_ties=d.count(0),
        ),
        d,
        b,
    )


def aggregate(section):
    return {
        s: sum(x.get(s, 0) for x in section)
        for s in sorted(
            {
                k
                for x in section
                for k in x
                if k.startswith(
                    ("first_", "last_", "ever_", "later_short", "lost_after")
                )
            }
        )
    } | {"n": len(section)}


def roll(section):
    return [
        {
            s: sum(y["history"][j].get(s, 0) for y in section if len(y["history"]) > j)
            for s in "joint empty nonempty flag miss_clear missflag flaggoal goal rep other retained short reordered inserted advanced probe through anylost".split()
        }
        | dict(round=j + 1, n=sum(len(y["history"]) > j for y in section))
        for j in range(9)
    ]


def run():
    w = {
        k: {tag: trace(k, tag, z) for tag, z in d.items()}
        for k, d in sorted(tr.items())
    }
    groups = dict(
        needed=["needed"],
        other96=["absent", "some", "excess"],
        flagged=["needed", "absent", "some", "excess"],
        all=["needed", "absent", "some", "excess", "clear"],
        absent=["absent"],
        excess=["excess"],
        some=["some"],
        clear=["clear"],
    )
    groups = {g: [k for k in w if cohort(k) in ss] for g, ss in groups.items()}
    out = {}
    per = {}
    for g, ks in groups.items():
        out[g] = {}
        per[g] = {}
        for arm in ("goal", "task_binary", "diag", "generic", "device"):
            s = [x for k in ks for m, x in w[k].items() if m[3:] == arm]
            out[g][arm] = aggregate(s)
            per[g][arm] = roll(s)
            out[g][arm]["byrun"] = [
                aggregate([x for x in s if x["tag"][1] == str(i)]) for i in range(1, 4)
            ]
    a, u, bu = compare(w, groups["needed"], "last_joint")
    b, v, bv = compare(w, groups["other96"], "last_joint", 12292027)
    intest = dict(
        delta=a["delta"] - b["delta"],
        ci=ci(bu - bv),
        p=float(ttest_ind(u, v, equal_var=False).pvalue),
    )
    family = holm(dict(needed=a, other96=b, interaction=intest))
    endpoints = "first_reordered first_inserted first_retained first_empty first_other first_short first_rep later_short last_short".split()
    explore = holm({t: compare(w, groups["needed"], t)[0] for t in endpoints})
    details = {}
    for arm in ["task_binary", "diag", "goal"]:
        records = [
            z
            for k in groups["needed"]
            for tag, z in w[k].items()
            if tag[3:] == arm and z["first_inserted"]
        ]
        for z in records:
            if z["first_probe"]:
                assert any(
                    a in z["history"][0]["entered"]
                    for idx, a in z["history"][0]["proof"]
                )
        details[arm] = {
            s: sum(z[s] for z in records)
            for s in (
                "first_joint",
                "first_probe",
                "first_rep",
                "first_other",
                "first_miss_clear",
                "last_joint",
            )
        }
        details[arm]["by_device"] = {
            d: sum(
                z["last_joint"]
                for k in groups["needed"]
                for tag, z in w[k].items()
                if tag[3:] == arm and z["device"] == d
            )
            for d in rc.A
        }
    return dict(
        groups=out,
        family=family,
        exploratory=explore,
        per_round=per,
        insertions=details,
    )
