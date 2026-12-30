"""Panel-domain checks used by the LLM³ and ISR-LLM adaptations."""

import collections
import re
from collections import defaultdict
from benchmark.evaluator import T, A
from benchmark.devices import sim
from benchmark.passages.evidence import digest, require
from .domain import GroundedDomain, literals
import ast

ARGUMENTS = {
    "move_to_pose": None,
    "knob_turn_with_ag95": "target_state",
    "press_button_linear": None,
    "vision_verify_indicator": "expected_state",
}


def primitive(text):
    try:
        parsed = ast.parse(text, mode="eval").body
    except SyntaxError as exc:
        raise ValueError("invalid primitive syntax") from exc
    require(
        isinstance(parsed, ast.Call)
        and isinstance(parsed.func, ast.Name)
        and parsed.func.id in ARGUMENTS
        and len(parsed.args) == 1,
        "unknown primitive or wrong positional count",
    )
    operand = parsed.args[0]
    require(
        isinstance(operand, ast.Constant)
        and type(operand.value) is str
        and operand.value.isascii()
        and operand.value.replace("_", "").isalnum(),
        "invalid control symbol",
    )
    kw = ARGUMENTS[parsed.func.id]
    require(len(parsed.keywords) == int(kw is not None), "wrong keyword count")
    arg = None
    if kw:
        value = parsed.keywords[0]
        require(
            value.arg == kw
            and isinstance(value.value, ast.Constant)
            and type(value.value.value) is str
            and value.value.value.isascii()
            and bool(value.value.value)
            and all(c.isalnum() or c in "._-" for c in value.value.value),
            "invalid primitive argument",
        )
        arg = value.value.value
    return parsed.func.id, operand.value, arg


class Panel:
    def __init__(self, old):
        self.legacy = old
        groups = defaultdict(list)
        for key, action in old["lookup"].items():
            require(
                old["domain"]["actions"][key]["description"] == action,
                "inconsistent action",
            )
            groups[action].append(key)
        self.lookup = {min(ids): action for action, ids in groups.items()}
        inverse = {a: i for i, a in self.lookup.items()}
        self.alias = {i: inverse[a] for i, a in old["lookup"].items()}
        self.action_id = inverse
        self.branches = {inverse[action]: sorted(ids) for action, ids in groups.items()}
        self.physical = GroundedDomain(old["domain"], old["symbolic_input"])
        self.opposite = {}
        pairs = {
            (digest(r["expression"]), r["required"]): k
            for k, r in old["predicates"].items()
        }
        for k, r in old["predicates"].items():
            self.opposite[k] = pairs[digest(r["expression"]), not r["required"]]
        for ids in self.branches.values():
            assert all(
                self.physical.actions[i].changes
                == self.physical.actions[ids[0]].changes
                and not self.physical.actions[i].guards[1]
                for i in ids
            )
        self.types = {i: primitive(a) for i, a in self.lookup.items()}
        self.effect = {}
        self.selectors = defaultdict(set)
        for i, (op, name, arg) in self.types.items():
            if op == "move_to_pose":
                continue
            prefix = "check-" if op == "vision_verify_indicator" else "request-"
            self.effect[i] = prefix + i
            if op == "knob_turn_with_ag95":
                self.selectors[name].add(i)
        facts = sorted(self.effect.values())
        require(len(facts) == len(set(facts)), "event ID collision")
        self.spec = dict(
            facts=facts,
            bindings={
                k: dict(field=k, equals=True, allowed_values=[False, True])
                for k in facts
            },
            actions={},
        )
        for i, action in self.lookup.items():
            self.spec["actions"][i] = dict(
                description=action,
                preconditions=dict(positive=[], negative=[]),
                effects=dict(
                    positive=[self.effect[i]] if i in self.effect else [], negative=[]
                ),
            )
        self.domain = GroundedDomain(self.spec, {f: False for f in facts})
        self.actions = self.domain.actions
        self.facts = self.domain.facts
        self.initial = self.domain.initial
        self.public = {
            i: self.effect.get(i, "position-only") for i in sorted(self.lookup)
        }

    def export(self):
        return dict(
            version="E04-panel-intent-r2",
            task=self.legacy["task"],
            physical_domain_sha=digest(self.legacy),
            lookup=self.lookup,
            legacy_aliases=self.alias,
            event=self.public,
            domain=self.spec,
            initial_events=[],
            physical_guard_policy="Preserve source model, rule set and original task scope. Never infer observations or authorize execution.",
        )

    def canonical(self, plan):
        require(isinstance(plan, list), "PLAN_NOT_ARRAY")
        require(
            all(isinstance(x, str) and x in self.alias for x in plan),
            "UNDECLARED_ACTION",
        )
        return [self.alias[x] for x in plan]

    def parse(self, raw):
        require(isinstance(raw, dict) and set(raw) == {"plan"}, "PLAN_FIELDS")
        plan = self.canonical(raw["plan"])
        require(bool(plan), "EMPTY_PLAN")
        return plan

    def map(self, plan):
        return [self.lookup[i] for i in self.canonical(plan)]

    def goal(self, data):
        goal = literals(data, self.facts)
        require(bool(goal[0]), "NO_POSITIVE_PANEL_GOAL")
        return goal

    def guards(self, seq):
        """Independent shadow of the approved action guards, not an execution permit."""
        known = self.physical.initial.copy()
        pending = []
        for step, a in enumerate(seq):
            terms = [self.physical.actions[i].guards[0] for i in self.branches[a]]
            if any(term <= known for term in terms):
                add, delete = self.physical.actions[a].changes
                known = (known - delete) | add
                continue
            possible = [
                term
                for term in terms
                if not any(self.opposite[f] in known for f in term)
            ]
            info = dict(
                step=step,
                action=a,
                alternatives=[sorted(term - known) for term in (possible or terms)],
            )
            # A request to verify an expected value must not require that value in advance.
            if self.types[a][0] == "vision_verify_indicator":
                pending.append(dict(type="READBACK_REQUIRED", **info))
                continue
            if not possible:
                return pending, dict(type="CONTRADICTED_ACTION_GUARD", **info)
            pending.append(dict(type="UNPROVEN_GUARD", **info))
            # Do not treat uncertain physical effects as observations or keep stale facts.
            add, delete = self.physical.actions[a].changes
            known -= delete | add
        return pending, None

    def check(self, plan, goal=None, contract=None, order=()):
        """Only commitments in a proposed sequence. An event never changes any physical predicate."""
        seq = self.canonical(plan)
        result = self.domain.check(seq, goal, contract)
        pending, contradiction = self.guards(seq)
        result.update(pending_evidence=pending, execution_authorized=False)
        if contradiction:
            result["violations"].append(contradiction)
            result["violations"].sort(key=lambda v: v.get("step", len(seq)))
            result["status"] = "failed"
        if result["violations"]:
            return result
        violations = []
        wanted = goal if contract is None else contract[-1]
        if not any(i in self.effect for i in seq):
            violations.append(dict(type="NO_PANEL_OPERATION"))
        cursor = 0
        for atom in order:
            require(atom in self.facts, "UNDECLARED_ORDERED_EVENT")
            match = next(
                (k for k in range(cursor, len(seq)) if self.effect.get(seq[k]) == atom),
                None,
            )
            if match is None:
                violations.append(
                    dict(type="ORDERED_EVENT_MISSING", event=atom, after=cursor)
                )
                break
            cursor = match + 1
        if wanted:
            for field, choices in self.selectors.items():
                target = {self.effect[i] for i in choices} & wanted[0]
                seen = [self.effect[i] for i in seq if i in choices]
                if len(target) == 1 and seen and seen[-1] not in target:
                    violations.append(
                        dict(
                            type="FINAL_REQUEST_MISMATCH",
                            control=field,
                            last=seen[-1],
                            wanted=sorted(target),
                        )
                    )
        if violations:
            result.update(status="failed", violations=violations)
        return result

    def trace(self, plan):
        seq = self.canonical(plan)
        return [self.public[i] for i in seq]


class MainPanel(Panel):
    def __init__(self, k):
        t = T[k]
        d = t["device"]
        self.legacy = {"task": k}
        self.lookup = {}
        self.selectors = collections.defaultdict(set)
        self.effect = {}
        for a in t["allowed"]:
            op, name, val = primitive(A[d][a]["raw"])
            i = re.sub(
                "[^a-z0-9]+",
                "-",
                (
                    dict(
                        move_to_pose="move",
                        knob_turn_with_ag95="set",
                        press_button_linear="press",
                        vision_verify_indicator="read",
                    )[op]
                    + "-"
                    + name
                    + ("-" + val if val else "")
                ).lower(),
            ).strip("-")
            assert i not in self.lookup
            self.lookup[i] = A[d][a]["raw"]
            if op != "move_to_pose":
                self.effect[i] = (
                    "check-" if op == "vision_verify_indicator" else "request-"
                ) + i
            if op == "knob_turn_with_ag95":
                self.selectors[name].add(i)
        self.alias = {i: i for i in self.lookup}
        self.action_id = {v: i for i, v in self.lookup.items()}
        facts = sorted(self.effect.values())
        self.spec = dict(
            facts=facts,
            bindings={
                f: dict(field=f, equals=True, allowed_values=[False, True])
                for f in facts
            },
            actions={
                i: dict(
                    description=a,
                    preconditions=dict(positive=[], negative=[]),
                    effects=dict(
                        positive=[self.effect[i]] if i in self.effect else [],
                        negative=[],
                    ),
                )
                for i, a in self.lookup.items()
            },
        )
        self.domain = GroundedDomain(self.spec, {f: False for f in facts})
        self.actions, self.facts, self.initial = (
            self.domain.actions,
            self.domain.facts,
            self.domain.initial,
        )
        self.public = {
            i: self.effect.get(i, "position-only") for i in sorted(self.lookup)
        }

    def guards(self, seq):
        # Deliberately disable all task goals. Only the device simulation is used.
        r = sim.evaluate(self.legacy["task"], self.map(seq), goal={"branches": []})
        er = r["conflict"]
        if not er or er["rule"] in ("empty_plan", "G.reopen_before_end"):
            return [], None
        i = er["step"] - 1
        return [], dict(
            type="CONTRADICTED_ACTION_GUARD",
            step=i,
            action=seq[i],
            constraint=er["rule"],
        )
