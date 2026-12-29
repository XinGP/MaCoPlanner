"""Rebuild the supplementary contrasts without network, model, solver or hardware access."""

import argparse
import json
import sys

if not __debug__:
    raise SystemExit("Do not use -O. Verification requires enabled assertions.")
import disclosure
import editor
import mechanism
import ordering
import welding


def table(lines, header, rows):
    lines.append("| " + " | ".join(header) + " |")
    lines.append("|" + "|".join(["---"] + ["---:"] * (len(header) - 1)) + "|")
    for row in rows:
        assert len(header) == len(row)
        lines.append("| " + " | ".join(map(str, row)) + " |")
    lines.append("")


def text(r):
    s = [
        "# Supplementary comparisons",
        "",
        "Joint means that the task goal was met with no recorded device conflict. These checks cannot authorize execution.",
        "",
        "## RQ1. Order with fixed operations",
        "",
    ]
    f = r["ordering"]
    a = f["all"]
    v = f["reference"]
    s += [
        f"Expanding the first admissible branch passed {a['complete']['joint']}/{a['n']} tasks. All {v['paths']:,} permitted within-group permutations passed.",
        "",
    ]
    table(
        s,
        [
            "Subset",
            "Covered",
            "Original joint",
            "Reordered joint",
            "Original flags",
            "Reordered flags",
        ],
        [
            [
                name,
                z["coverage"]["solved"],
                z["ma"]["joint"],
                z["fd"]["joint"],
                z["ma"]["flag"],
                z["fd"]["flag"],
            ]
            for name, z in [("All", a), *f["levels"].items(), *f["devices"].items()]
        ],
    )
    table(
        s,
        [
            "Original minus reordered",
            "Original only",
            "Reordered only",
            "Difference (pp)",
            "95% CI (pp)",
            "Holm p",
        ],
        [
            [
                name,
                b["left_only"],
                b["right_only"],
                f"{b['pp_left_minus_right']:+.2f}",
                interval(b["ci95"]),
                fmt(b["holm"]),
            ]
            for name, b in f["paired"].items()
        ],
    )
    s += [
        f"Excluded {a['coverage']['empty']} empty starts and {a['coverage']['count_limit']} above the graph count limit. Of {f['losses']['n']} original-only joint passes, {f['losses']['ties']} tied on the ordering objective, including {f['losses']['no_vote']} with no preference vote.",
        "",
        "## Deterministic editing versus three model draws",
        "",
        "Both used the same 204 nonempty misses. The contrast averages repeated draws within task. Joint recovery was primary. Other rows are descriptive.",
        "",
    ]
    z = r["editor"]
    m = z["metrics"]
    table(
        s,
        [
            "Outcome",
            "Editor",
            "Model",
            "Model minus editor (pp)",
            "95% CI (pp)",
            "Sign-flip p",
        ],
        [
            [
                label,
                f"{b['edit']}/{b['n']}",
                f"{b['diag']}/{3 * b['n']}",
                f"{b['delta_pp']:+.2f}",
                interval(b["ci_pp"]),
                fmt(b["p"]),
            ]
            for label, k in [
                ("Joint", "joint"),
                ("Goal", "goal"),
                ("Flagged goal", "goal_flag"),
                ("Flag", "flag"),
                ("First rule recurs", "repeat"),
            ]
            for b in [m[k]]
        ],
    )
    table(
        s,
        ["Repair ceiling", "Editor joint /204", "Model joint /612"],
        [
            [j, m["joint_" + str(j)]["edit"], m["joint_" + str(j)]["diag"]]
            for j in (1, 3, 5, 7, 9)
        ],
    )
    s += ["## RQ2. Which operations changed?", ""]
    u = r["mechanism"]
    d = r["disclosure"]
    table(
        s,
        ["Initial conflict action", "Tasks", "Task only", "Task + warning", "Dual"],
        [
            [
                label,
                g["diag"]["n"] // 3,
                *[g[a]["last_joint"] for a in ("goal", "task_binary", "diag")],
            ]
            for label, k in [
                ("Required at current count", "needed"),
                ("Absent from all branches", "absent"),
                ("Excess count", "excess"),
                ("Optional in some branches", "some"),
                ("No conflict", "clear"),
            ]
            for g in [u["groups"][k]]
        ],
    )
    e = u["exploratory"]["first_inserted"]
    o = u["family"]
    q = d["requests"]
    h = d["shared_starts"]
    s += [
        f"Among 39 required-action tasks, first-repair additions before the focal action increased from {e['binary']} to {e['dual']} in 117 draws (Holm p = {fmt(e['adj'])}). Removing an added predecessor reproduced the conflict in {u['insertions']['task_binary']['first_probe']} and {u['insertions']['diag']['first_probe']} cases. The final joint contrast for these tasks had Holm p = {fmt(o['needed']['adj'])}. The interaction with the other 96 tasks had Holm p = {fmt(o['interaction']['adj'])}.",
        "",
        f"Across {q['repairs']:,} revision records, {q['action_references']:,} action and {q['family_references']:,} family references matched the preceding proposal. The first unmatched action was absent in {h['absent']} starts and named directly in {h['directly_named']}. Earlier masking changes archived evidence sets on {d['rankings']['task_binary']['by_set']}/204 starts.",
        "",
        "## Fronius transfer",
        "",
    ]
    b = r["welding"]
    o = b["outcomes"]
    names = {
        "MaCoPlanner": "Passages, recorded",
        "A_Passage": "Passages, reminder removed",
        "B_Strict": "Passages, isolated",
    }
    table(
        s,
        [
            "Condition",
            "Joint /95",
            "False declines /95",
            "Declines /25",
            "Plans /25",
            "Both /25",
        ],
        [
            [
                label,
                v["positive"]["joint"],
                v["positive"]["decline"],
                v["restricted"]["decline"],
                v["restricted"]["plan"],
                v["pair_both"],
            ]
            for k, label in names.items()
            for v in [o[k]["budgets"][9]]
        ],
    )
    table(
        s,
        [
            "New vs recorded",
            "Endpoint",
            "Lost",
            "Gained",
            "Difference (pp)",
            "95% CI (pp)",
            "Holm p",
        ],
        [
            [
                names[row["m"]],
                row["metric"],
                row["loss"],
                row["gain"],
                f"{row['diff_pp']:+.2f}",
                interval(row["bootstrap_ci"])
                if row["loss"] + row["gain"]
                else "Reused",
                fmt(row["holm9"]),
            ]
            for row in b["paired"]
        ],
    )
    c = b["stops"]["all"]
    u = o["B_Strict"]
    ac = b["accounting"]
    s += [
        f"Stopping at the first task goal in an exploratory replay of the isolated outputs would yield {c[0]['after']}/95. Continuing to the tenth response lost {c[1]['lost']} joint passes and gained {c[1]['gained']}. Only the fixed tenth output is label-isolated at selection time.",
        "",
        f"Of 25 restricted starts, {u['refusal_switch']['ever']} were declined at least once, {u['refusal_switch']['stable']} on every output and {u['refusal_switch']['11'] + u['refusal_switch']['01']} on the last. The two passage variants disagreed on {b['restricted_comparison']['final_disagreement']} final declines.",
        "",
        f"Archive totals include {ac['ok']:,} new responses and {sum(u['prefix'] for u in ac['usage'].values())} reused responses. The recorded usage estimate of USD {float(ac['total_usd']):.6f} excludes reused calls.",
    ]
    return "\n".join(s)


def interval(a):
    return f"[{a[0]:+.2f}, {a[1]:+.2f}]"


def fmt(a):
    return f"{a:.5g}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit full numeric summaries instead of Markdown",
    )
    parser.add_argument(
        "--graph-check",
        action="store_true",
        help="Also reconstruct all covered graphs and verify stored paths against Dijkstra distances",
    )
    args = parser.parse_args()
    r = {
        "ordering": ordering.run(args.graph_check),
        "editor": editor.run(),
        "mechanism": mechanism.run(),
        "disclosure": disclosure.run(),
        "welding": welding.run(),
    }
    assert r["ordering"]["reference"]["paths"] == 10120
    assert r["ordering"]["losses"] == dict(n=73, ties=55, no_vote=39)
    assert sum(r["editor"]["edits"].values()) == 849
    assert r["editor"]["metrics"]["joint"]["edit"] == 121
    assert r["mechanism"]["exploratory"]["first_inserted"]["dual"] == 36
    assert r["disclosure"]["requests"]["action_references"] == 7804
    assert r["welding"]["stops"]["all"][1]["after"] == 73
    sys.stdout.write(
        (
            json.dumps(r, sort_keys=True, indent=2, allow_nan=False)
            if args.json
            else text(r)
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
