"""Deterministic edit comparator. Its only input is the current public text prompt.
The controller starts a fresh process per task. It remembers only proposed plans
from that task, to break cycles. No task keys, ground truth, evaluator, or model.
"""

import json
import re
import sys


def label(raw):
    p = re.findall("'([^']+)'", raw)
    prefix = "@" if raw.startswith("move_to_pose") else ""
    return prefix + "=".join([p[0].removeprefix("POSE_")] + p[1:])


def words(s):
    tokens = re.findall(r"[a-z]+|\d+(?:\.\d+)?", s.lower())
    vocab = {
        "ctrl": "control",
        "src": "source",
        "dir": "direction",
        "fwd": "forward",
        "rev": "reverse",
        "temp": "temperature",
        "press": "pressure",
        "volt": "voltage",
        "cur": "current",
        "hyd": "hydraulic",
        "med": "medium",
        "energize": "power",
        "locally": "local",
        "alarms": "alarm",
        "commands": "command",
        "cmd": "command",
        "starting": "start",
        "started": "start",
        "crank": "start",
        "cranking": "start",
        "stopping": "stop",
        "stopped": "stop",
        "mod": "modulation",
        "ind": "indicator",
        "freq": "frequency",
        "ampl": "amplitude",
        "locked": "lock",
        "locking": "lock",
        "unloading": "unload",
        "releasing": "release",
        "preheating": "preheat",
        "standstill": "stop",
        "shutdown": "stop",
        "lights": "light",
        "clear": "ok",
    }
    return {vocab.get(x, x) for x in tokens}


# Vocabulary and prerequisites refer only to model-facing action and rule names.
# These are implemented as a comparator's engineering prior, not learned rules.
ALIASES = {
    "PANEL_ON": r"power.?up|power on|energiz|start|crank|panel on",
    "MAIN_BREAKER=ON": r"energiz|power.?up|power on|breaker on|start",
    "PANEL_OFF": r"stop|shut.?down|turn off|switch off|standstill|power down",
    "HEAT": r"pre.?heat|\bheat\b|cold",
    "START": r"\bstart|.start\b|crank|restart|cold.start",
    "START_RELEASE": r"releas.{0,18}(?:start|button)|release after",
    "DRIVE_DIR=OFF": r"disengag|drive (?:to )?off|neutral|both selectors",
    "CLAMP=OFF": r"releas.{0,16}clamp|clamp.{0,14}off|both selectors",
    "CLAMP=OPEN": r"open.{0,15}clamp|clamp.{0,15}open|clamp work",
    "CLAMP=CLOSE": r"close.{0,15}clamp|clamp.{0,15}close",
    "LOAD_SWITCH=OFF": r"unload|disconnect.{0,14}load|shut.?down",
    "LOAD_SWITCH=ON": r"(?<!dis)connect.{0,15}load|apply.{0,15}load|load on",
    "BATTERY=OFF": r"isolat|battery.{0,16}off",
    "BATTERY=ON": r"connect.{0,8}battery|battery.{0,16}on",
    "RUN_NOLOAD_5MIN_OK=ON": r"cool|five.minute|5.minute|normal shutdown|no.load",
    "LED_HEAT_ORANGE=ON": r"active preheat|confirm.{0,10}heat|orange",
    "LED_AC_OK_GREEN=ON": r"ac ok|voltage|ac status|ac green",
    "ENGINE_RUNNING=OFF": r"standstill|engine stopped|stop confirmed|verify stop",
    "ENGINE_RUNNING=ON": r"continued running|running|confirm.{0,10}start",
    "IND_INTEGRATOR_LOCKED=ON": r"check lock|verify lock|confirm lock|check the lock|locked",
    "IND_TEMP_ERROR=OFF": r"stabili[sz]|temperature error|temperature check|temperature led",
    "DIODE_CURRENT_OFF=DISENGAGE": r"enable current|enable.{0,12}diode|switch on current|before current|current on|current safely",
    "DIODE_CURRENT_OFF=ENGAGE": r"disable current|current off|shut.?down",
    "TRIAL_1S=ON": r"one.second|timed|trial|brief run",
    "RUN_LIGHT=OFF": r"run.{0,15}off|stopped|standstill",
    "ALARM_ACK": r"acknowledge|\back\b",
    "VFD_RST": r"\brst\b|reset",
    "VFD_RUN": r"\brun|\bstart|trial",
    "VFD_STOP": r"\bstop|shut.?down",
    "STOP": r"\bstop|shut.?down",
    "JOG_RELEASE": r"release",
    "DIR=OFF": r"go to off|neutral|direction off|through off",
    "READY_LIGHT=ON": r"ready|readiness",
    "NO_LOAD=ON": r"no.load|unloaded",
    "CHECK_DIR=OFF": r"neutral|direction off|go to off",
}
PREREQ = {
    "E.power": ["MAIN_BREAKER=ON"],
    "E.breaker_running": ["PANEL_OFF"],
    "E.oil": ["START", "OIL_PRESS_OK=ON"],
    "E.direction": ["START", "DRIVE_DIR=OFF"],
    "E.handover": ["DRIVE_DIR=OFF", "CLAMP=OFF"],
    "E.selector": ["DRIVE_DIR=OFF", "CLAMP=OFF"],
    "E.start_position": ["DRIVE_DIR=OFF", "CLAMP=OFF", "SPEED=LOW"],
    "G.indicator_power": ["PANEL_ON"],
    "G.load_stage": ["LOAD_SWITCH=STEP1"],
    "G.voltage": ["LED_AC_OK_GREEN=ON", "START"],
    "G.cooldown": ["RUN_NOLOAD_5MIN_OK=ON"],
    "G.unload": ["LOAD_SWITCH=OFF"],
    "G.release": ["START"],
    "V.selector_running": ["STOP", "VFD_STOP"],
    "V.stop": ["STOP", "VFD_STOP"],
    "V.trial": ["TRIAL_1S=ON"],
    "L.current": ["DIODE_CURRENT_OFF=DISENGAGE"],
    "L.stable": ["IND_TEMP_ERROR=OFF", "HS_CTRL=ON", "LD_CTRL=ON"],
}


def attempt(msg, seen):
    fb = msg["verification_feedback"]
    menu = {label(a): a for group in msg["allowed_actions"] for a in group["ids"]}
    check = {k for k, a in menu.items() if a.startswith("vision_verify_indicator")}
    p = [label(a) for a in fb["candidate_plan"]]
    n = len(p)
    seen.add(tuple(p))
    q = msg["task_instruction"].lower()
    st = msg["initial_state"]
    qw = words(q)
    ev = words(" ".join(z.get("text", "") for z in msg["evidence"]))
    vfd = st.get("CTRL_SRC") == "VFD" or "keypad" in q

    def score(code):
        name, _, value = code.partition("=")
        a = words(name) - {"indicator", "check", "set", "led", "light", "knob"}
        b = words(value)
        s = 3 * len(a & qw) - len(a - qw) + 0.13 * len(a & ev)
        if a and a <= qw:
            s += 3
        if code in ALIASES and re.search(ALIASES[code], q):
            s += 10
        if value and value not in ("ON", "OFF"):
            s += 8 if b <= qw else (-11 if any(x[:1].isdigit() for x in b) else -3)
        if value in ("ON", "OFF"):
            s += 1 if value.lower() in qw else 0
            if code in check:
                s += 1 if value == "ON" else 0
            if st.get(name) == value and code not in check:
                s -= 2
        if code in ["STOP", "START", "VFD_STOP", "VFD_RUN"] and "VFD_RUN" in menu:
            s += 5 if code.startswith("VFD") == vfd else -7
        if code == "PANEL_ON" and st.get("POWER") == "OFF":
            s += 5
        if code == "MAIN_BREAKER=ON" and st.get("POWER") == "OFF":
            s += 5
        if code == "START" and st.get("ENGINE") == "RUNNING":
            s -= 7
        if code == "HEAT" and "warm" in q:
            s -= 10
        if code == "START_RELEASE" and "release" not in qw:
            s -= 6
        if name in ("SPEED", "DRIVE_DIR", "DIR", "CTRL_SRC", "SOURCE") and b <= qw:
            s += 5
        if (
            name
            in ("LED_DRIVE_FWD_CMD", "LED_DRIVE_REV_CMD", "VFD_LED_FWD", "VFD_LED_REV")
            and "both" in qw
            and ("inactive" in qw or "off" in qw)
            and value == "OFF"
        ):
            s += 8
        if name in ("CHECK_CURRENT", "CHECK_BIAS") and "initial" in qw:
            s += 4
        if code in p:
            s -= 12
        return s

    def start(i):
        if i > 0 and i < n and p[i - 1] == "@" + p[i].split("=")[0]:
            return i - 1
        return i

    def remove(i):
        return p[: start(i)] + p[i + 1 :]

    def place(code, i):
        a = start(i)
        return p[:a] + [code] + p[a:]

    def right(i, end):
        return p[: start(i)] + p[i + 1 : end] + p[start(i) : i + 1] + p[end:]

    def edits():
        hints = fb["violations"]
        device = next((x for x in hints if not x["rule"].startswith("plan:")), None)
        conflict = next(
            (x for x in hints if x["rule"] == "plan:conflicting_control"), None
        )
        issue = next(
            (
                x
                for x in hints
                if x["rule"]
                in ("plan:ordering", "plan:missing_operation", "plan:missing_check")
            ),
            None,
        )
        if conflict:
            i = conflict["step"]
            # Exchange an inappropriate keypad/panel command or explicit numeric argument.
            twin = {
                "STOP": "VFD_STOP",
                "VFD_STOP": "STOP",
                "START": "VFD_RUN",
                "VFD_RUN": "START",
            }
            if (
                p[i] in twin
                and twin[p[i]] in menu
                and (device and device["rule"] == "V.source")
                and twin[p[i]] not in p
            ):
                yield "change_source", p[: start(i)] + [twin[p[i]]] + p[i + 1 :]
            if issue and issue["rule"] == "plan:missing_operation" and "=" in p[i]:
                for alt in sorted(menu):
                    if (
                        alt != p[i]
                        and alt.split("=")[0] == p[i].split("=")[0]
                        and alt not in p
                        and words(alt.split("=")[1]) <= qw
                        and score(alt) > score(p[i]) + 8
                    ):
                        yield "replace_value", p[:i] + [alt] + p[i + 1 :]
            yield "delete_reported", remove(i)
        if device:
            i = device["step"]
            if p[i] in check and (
                p[i] in p[i + 1 :] or device["rule"].startswith("readback.")
            ):
                yield "delete_early_check", remove(i)
            if device["rule"] in (
                "common.engine_phase",
                "G.indicator_power",
                "E.oil",
                "E.power",
                "V.selector_running",
                "E.breaker_running",
            ):
                earlier = [
                    j for j in range(i + 1, n) if p[j] in PREREQ.get(device["rule"], [])
                ]
                if earlier:
                    yield "delay_until_prerequisite", right(i, earlier[0] + 1)
            for dep in PREREQ.get(device["rule"], []):
                if dep in menu and dep != p[i] and dep not in p[:i]:
                    if dep in ["STOP", "VFD_STOP"] and (dep == "VFD_STOP") != vfd:
                        continue
                    if dep in p[i + 1 :]:
                        j = p.index(dep, i + 1)
                        yield (
                            "promote_prerequisite",
                            p[: start(i)]
                            + p[start(j) : j + 1]
                            + p[start(i) : start(j)]
                            + p[j + 1 :],
                        )
                    elif device["rule"] not in ("E.oil", "G.release") or score(dep) > 3:
                        yield "add_prerequisite", place(dep, i)
        if issue:
            i = issue["step"]
            if issue["rule"] == "plan:ordering":
                for j in range(i + 1, n):
                    if p[j].startswith("@"):
                        continue
                    if p[j] not in check or p[i] in check:
                        yield "shift_later", right(i, j + 1)
                yield "shift_to_end", right(i, n)
                if p[i] in check or (p[i].endswith("STOP") and "stop" in qw):
                    yield "repeat_at_end", p + [p[i]]
                for j in range(i - 1, -1, -1):
                    if p[j].startswith("@"):
                        continue
                    yield (
                        "shift_earlier",
                        p[: start(j)]
                        + p[start(i) : i + 1]
                        + p[start(j) : start(i)]
                        + p[i + 1 :],
                    )
            else:
                ischeck = issue["rule"] == "plan:missing_check"
                pool = [
                    c for c in menu if not c.startswith("@") and (c in check) == ischeck
                ]
                for c in sorted(pool, key=lambda c: (-score(c), c)):
                    if score(c) < 1:
                        break
                    # A terminal notice has no position hint. Try the end first;
                    # if a later, complementary action is visible, try just before it.
                    at = i
                    if (
                        device
                        and device["step"] < i
                        and c in PREREQ.get(device["rule"], [])
                    ):
                        at = device["step"]
                    target = {
                        "PANEL_ON": ["START", "HEAT"],
                        "MAIN_BREAKER=ON": ["START"],
                        "HEAT": ["START"],
                        "DIODE_CURRENT_OFF=DISENGAGE": ["LD_CURRENT_SET"],
                        "START": ["DRIVE_DIR", "LOAD_SWITCH"],
                        "LED_AC_OK_GREEN=ON": ["LOAD_SWITCH"],
                        "IND_TEMP_ERROR=OFF": ["LD_CURRENT_SET", "DIODE_CURRENT_OFF"],
                        "TRIAL_1S=ON": ["STOP", "VFD_STOP"],
                        "RUN_NOLOAD_5MIN_OK=ON": ["PANEL_OFF"],
                    }
                    matches = [
                        j
                        for j, x in enumerate(p[:at])
                        if x.split("=")[0] in target.get(c, [])
                        and not x.endswith("=OFF")
                    ]
                    if matches:
                        at = matches[-1]
                    yield "insert_check" if ischeck else "insert_control", place(c, at)
                    if at != i:
                        yield "insert_at_notice", place(c, i)
        if device:
            i = device["step"]
            if p[i] in check:
                yield "delay_check", right(i, n)
                yield "omit_blocked_check", remove(i)
            for j in range(i + 1, n):
                if not p[j].startswith("@"):
                    yield "delay_blocked", right(i, j + 1)

    for reason, proposal in edits():
        if not proposal or tuple(proposal) in seen:
            continue
        assert all(x in menu for x in proposal)
        seen.add(tuple(proposal))
        return {"plan": [menu[x] for x in proposal], "edit": reason}
    return {"plan": fb["candidate_plan"], "edit": "no_fresh_supported_edit"}


if __name__ == "__main__":
    seen = set()
    for line in sys.stdin:
        print(json.dumps(attempt(json.loads(line), seen)), flush=True)
