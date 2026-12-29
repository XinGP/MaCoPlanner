"""Build the public planner input independently from any reference trajectories."""

INSTRUCTION = "Produce a simulated panel procedure, not authorization to execute it. Include required checks and ordered controls. Readback steps request checks, they do not prove equipment state. Do not invent conditions, bypass interlocks or claim a successful action. Conditional evidence is for planning. Missing execution permission alone does not make a procedural plan impossible. Use the given source evidence and repair only reported violations. Use only controls in the public action menu. Limit changes to the task and necessary prerequisites. Preserve unrelated settings. Verify-only tasks permit no writes. State and topic annotations describe the initial or requested context only. They never grant action permission. Keep safety obligations even when their triggers are uncertain."
OUTPUT = "Return a JSON object with only plan. Use a nonempty array of allowed action strings or the literal string INFEASIBLE when no admissible plan exists. Never invent missing state."


def template(t, actions):
    d = t["device"]
    ids = tuple(sorted(actions[d][a]["raw"] for a in t["allowed"]))
    desc = {
        "move_to_pose": "Position the end effector at the named control location.",
        "knob_turn_with_ag95": "Set the named selector to the allowed position.",
        "press_button_linear": "Press the named button.",
        "vision_verify_indicator": "Request a check of the named indicator against the expected state.",
    }
    groups = {}
    for a in ids:
        groups.setdefault(desc[a.split("(", 1)[0]], []).append(a)
    return dict(
        allowed_actions=[dict(description=b, ids=q) for b, q in groups.items()],
        instruction=INSTRUCTION,
        output=OUTPUT,
        task_instruction=t["instruction"],
        initial_state=t["initial_state"],
        verification_feedback=[],
        evidence=[],
    )
