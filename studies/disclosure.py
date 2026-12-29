"""Verify reported operation references against preceding proposals, then tabulate masked rankings."""

from collections import Counter, defaultdict
from shared import load, D, rc, tr, alignment, cohort


def mask(f, m):
    if m == "diag":
        return f
    v = f["violations"]
    if m == "task_binary":
        shown = [
            x
            if x["rule"].startswith("plan:")
            else dict(reason="Device constraint violated.")
            for x in v
        ]
    else:
        shown = [
            x
            for x in v
            if (m == "goal" and x["rule"].startswith("plan:"))
            or (m == "device" and not x["rule"].startswith("plan:"))
        ]
    return dict(
        f,
        violations=shown
        or [
            dict(reason="The verifier rejected the candidate. Propose a revised plan.")
        ],
    )


def run():
    used = set()
    contexts = defaultdict(set)
    count = Counter()
    changes = set()
    ranks = load(D / "rankings.json")
    assert set(ranks) == set(tr)
    refs_by_task = {}
    observed = Counter()
    for r in load(D / "feedback.json"):
        k, t, j = r["k"], r["tag"], r["j"]
        p = tr[k][t]["plans"]
        u = p[j - 1]
        q = p[j]
        assert (k, t, j) not in used and j > 0
        used.add((k, t, j))
        if j == 1:
            contexts[k].add(r["context_sha"])
        assert bool(q) == (r["status"] == "PLAN_PARSED")
        count[r["status"]] += 1
        if r["evidence_changed"]:
            changes.add(k)
            count["changed"] += 1
        if not u:
            assert (
                r["labels"] == ["plan:recheck"]
                and not r["actions"]
                and not r["families"]
            )
            continue
        score = rc.evaluate(k, u)
        assert not score["goal"]
        v = mask(rc.feedback(k, u, score), t[3:])["violations"]
        ref = []
        fam = []
        labels = []
        for x in v:
            labels.append(
                x.get(
                    "rule",
                    "binary"
                    if x["reason"] == "Device constraint violated."
                    else "generic",
                )
            )
            if "action" not in x:
                continue
            i = x["step"]
            assert 0 <= i <= len(u)
            token = u[i] if i < len(u) else None
            assert x["action"] == (rc.raw(k, [token])[0] if token is not None else None)
            if token is not None:
                ref.append(token)
            for name in x["control_family"]:
                assert token and token.partition("=")[0] == name
                fam.append(name)
        assert ref == r["actions"] and fam == r["families"] and labels == r["labels"]
        count["action_references"] += len(ref)
        count["family_references"] += len(fam)
        if set(labels) & {"plan:missing_check", "plan:missing_operation"}:
            miss = alignment(k, u, score)
            count["missing_notices"] += 1
            count["named_missing"] += int(miss in ref)
        if t == "r1_diag" and j == 1:
            refs_by_task[k] = ref
    assert (
        len(used)
        == sum(len(v["plans"]) - 1 for g in tr.values() for v in g.values())
        == 10736
    )
    assert len(contexts) == 204 and all(len(g) == 1 for g in contexts.values())
    count["changed_tasks"] = len(changes)
    count["repairs"] = len(used)
    for k, group in tr.items():
        p = group["r1_diag"]["plans"][0]
        miss = alignment(k, p, rc.evaluate(k, p))
        if not miss:
            observed["no_unmatched"] += 1
            continue
        if miss in p:
            observed["present"] += 1
            assert miss in refs_by_task[k]
            continue
        assert miss in rc.T[k]["allowed"]
        observed["absent"] += 1
        observed["directly_named"] += int(miss in refs_by_task[k])
        if "=" in miss:
            observed["with_parameter"] += 1
            options = {
                v
                for v in rc.T[k]["allowed"]
                if v.partition("=")[0] == miss.partition("=")[0]
            }
            remaining = options - set(refs_by_task[k])
            assert miss in remaining
            observed["singleton_menu"] += int(len(options) == 1)
            observed["other_parameter_named"] += int(len(options) > len(remaining))
            observed["sole_remaining"] += int(len(options) > 1 and len(remaining) == 1)
        for t, row in group.items():
            observed[t[3:] + "_added"] += int(miss in row["plans"][1])
    rankings = {}
    for arm in ("initial", "task_binary", "goal", "device", "generic"):
        changed = [k for k, q in ranks.items() if q["diag"] != q[arm]]
        rankings[arm] = dict(
            changed=len(changed),
            by_set=sum(set(ranks[k][arm]) != set(ranks[k]["diag"]) for k in changed),
            groups=Counter(cohort(k) for k in changed),
        )
    return dict(requests=count, shared_starts=observed, rankings=rankings)
