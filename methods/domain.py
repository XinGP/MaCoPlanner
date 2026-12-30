"""Reviewed grounded STRIPS for MaCoPlanner Task Plan baseline adaptations."""

from dataclasses import dataclass
import re

from benchmark.passages.evidence import require

ID = re.compile(r"[a-z][a-z0-9-]{0,63}")


def identifier(value):
    return isinstance(value, str) and bool(ID.fullmatch(value))


def fact_set(value, facts):
    require(
        isinstance(value, list) and all(identifier(x) and x in facts for x in value),
        "unknown fact or invalid fact list",
    )
    require(len(value) == len(set(value)), "duplicate fact")
    return set(value)


def literals(value, facts):
    require(
        isinstance(value, dict) and set(value) == {"positive", "negative"},
        "invalid literals",
    )
    pos, neg = (fact_set(value[k], facts) for k in ("positive", "negative"))
    require(not pos & neg, "contradictory literals")
    return pos, neg


def pddl_literals(pair):
    pos, neg = pair
    return (
        "(and "
        + " ".join(
            [*(f"({x})" for x in sorted(pos)), *(f"(not ({x}))" for x in sorted(neg))]
        )
        + ")"
    )


@dataclass(frozen=True)
class Action:
    description: str
    guards: tuple
    changes: tuple


class GroundedDomain:
    """Parameter-free STRIPS with negative preconditions and reviewed closed-world bindings."""

    def __init__(self, spec, initial_state):
        require(
            set(spec) == {"facts", "bindings", "actions"},
            "invalid symbolic domain keys",
        )
        require(
            isinstance(spec["facts"], list)
            and spec["facts"]
            and all(identifier(x) for x in spec["facts"]),
            "invalid fact IDs",
        )
        self.facts = set(spec["facts"])
        require(
            len(self.facts) == len(spec["facts"])
            and set(spec["bindings"]) == self.facts,
            "each fact needs a unique initial-state binding",
        )
        self.initial = set()
        for fact, binding in spec["bindings"].items():
            require(
                set(binding) == {"field", "equals", "allowed_values"},
                "invalid initial binding",
            )
            field, wanted = binding["field"], binding["equals"]
            allowed = binding["allowed_values"]
            require(
                isinstance(field, str)
                and field in initial_state
                and type(wanted) in (str, bool, int, float)
                and type(initial_state[field]) is type(wanted)
                and isinstance(allowed, list)
                and all(type(x) is type(wanted) for x in allowed)
                and wanted in allowed
                and initial_state[field] in allowed,
                "unknown or mismatched initial state",
            )
            if initial_state[field] == wanted:
                self.initial.add(fact)
        self.actions = {}
        for name, row in spec["actions"].items():
            require(
                identifier(name)
                and set(row) == {"description", "preconditions", "effects"}
                and isinstance(row["description"], str)
                and row["description"].strip(),
                "invalid action contract",
            )
            self.actions[name] = Action(
                row["description"],
                literals(row["preconditions"], self.facts),
                literals(row["effects"], self.facts),
            )
        require(bool(self.actions), "empty action contract")

    def domain_text(self):
        actions = []
        for name, a in sorted(self.actions.items()):
            actions.append(
                f"  (:action {name} :parameters () :precondition {pddl_literals(a.guards)}"
                f" :effect {pddl_literals(a.changes)})"
            )
        predicates = " ".join(f"({name})" for name in sorted(self.facts))
        return (
            "(define (domain panel)\n  (:requirements :strips :negative-preconditions)\n"
            f"  (:predicates {predicates})\n" + "\n".join(actions) + "\n)"
        )

    def problem(self, goal=None):
        known = " ".join(f"({name})" for name in sorted(self.initial))
        start = f"(define (problem panel-task) (:domain panel) (:init {known})"
        return (
            f"{start} (:goal {pddl_literals(goal)}))"
            if goal is not None
            else start + ")"
        )

    def check(self, plan, goal=None, contract=None):
        state = self.initial.copy()
        trail = [sorted(state)]
        invariants, before, after, expected = contract or ((set(), set()), {}, {}, None)
        violations = missing(state, invariants, "invariant", 0)
        for i, name in enumerate(plan):
            if violations:
                break
            a = self.actions[name]
            violations = missing(state, a.guards, "action_precondition", i, name)
            if name in before:
                violations += missing(
                    state, before[name], "generated_precondition", i, name
                )
            if violations:
                break
            add, delete = a.changes
            state = (state - delete) | add
            trail.append(sorted(state))
            violations = missing(state, invariants, "invariant", i + 1, name)
            if name in after:
                violations += missing(
                    state, after[name], "generated_postcondition", i + 1, name
                )
        if not violations:
            for label, item in (
                ("translated_goal", goal),
                ("generated_goal", expected),
            ):
                if item is not None:
                    violations += missing(state, item, label, len(plan))
        return {
            "status": "failed" if violations else "passed",
            "violations": violations,
            "trace": trail,
        }


def missing(state, pair, kind, step, action=None):
    pos, neg = pair
    need, unexpected = sorted(pos - state), sorted(state & neg)
    return (
        [
            {
                "type": kind,
                "step": step,
                "action": action,
                "missing": need,
                "unexpected": unexpected,
            }
        ]
        if need or unexpected
        else []
    )
